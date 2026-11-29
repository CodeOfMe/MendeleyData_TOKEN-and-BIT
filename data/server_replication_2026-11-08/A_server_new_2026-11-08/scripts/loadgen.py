#!/usr/bin/env python3
"""Streaming load generator for an OpenAI-compatible chat endpoint.

Two modes
---------
closed  N workers loop as fast as the server answers.  Use for the capacity
        curve.  It under-reports tail latency (coordinated omission).
open    Poisson arrivals at a fixed rate.  Use for queueing / SLO / overload.
        The gap between intended and actual send time is recorded; if its p95
        exceeds --max-send-lag-ms the client is the bottleneck and the point is
        flagged invalid in meta.json.

Three output regimes
--------------------
fixed_tokens  min_tokens = max_tokens = N, ignore_eos -> pure decode work.
fixed_bytes   stream and disconnect once N payload bytes have arrived; records
              time_to_target_bytes_ms.  This is the operational regime.
natural       free generation with a token cap; use only for BPT/length stats.

Only payload bytes (UTF-8 of retained text) count as output. Response-body
bytes exclude HTTP headers/framing: they are NOT wire bytes. Chunk timing is
client-observed and is NOT engine ITL. Tokens come only from server usage.

Usage
-----
    python3 loadgen.py --config config.json --point sweep_c8 --out runs/2026-11-05/sweep_c8
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import uuid
import random
import statistics
import sys
import time
from pathlib import Path
from zlib import crc32

from loadtest_support import (append_event, fingerprint, identity, new_directory,
                              object_fingerprint, phase_event, prepare_config, write_json)

try:
    import aiohttp
except ImportError:  # pragma: no cover
    sys.exit("aiohttp is required: pip install aiohttp")


# --------------------------------------------------------------------------- #
# config / manifests
# --------------------------------------------------------------------------- #
def load_json(path: Path):
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def resolve(base: Path, p: str) -> Path:
    q = Path(p)
    return q if q.is_absolute() else (base / q).resolve()


def load_manifest(path: Path, langs: set[str], length: str) -> list[dict]:
    items = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            item = json.loads(line)
            if item["length"] != length or item["lang"] not in langs:
                continue
            items.append(item)
    if not items:
        sys.exit(f"manifest {path} yielded no items for langs={sorted(langs)} length={length}")
    return items


class Feeder:
    """Infinite, language-interleaved, per-round reshuffled item stream.

    Every round shuffles the blocks and then the language order inside each
    block.  This is the Latin-square-ish rotation that keeps thermal drift from
    aligning with one language.
    """

    def __init__(self, items: list[dict], seed: int):
        self.blocks: dict[str, list[dict]] = {}
        for it in items:
            self.blocks.setdefault(it["sentence_id"], []).append(it)
        self.block_ids = list(self.blocks)
        self.rng = random.Random(seed)
        self.round = -1
        self.queue: list[dict] = []

    def _refill(self) -> None:
        self.round += 1
        ids = self.block_ids[:]
        self.rng.shuffle(ids)
        q: list[dict] = []
        for sid in ids:
            block = self.blocks[sid][:]
            self.rng.shuffle(block)
            q.extend(block)
        self.queue = q

    def next(self) -> dict:
        if not self.queue:
            self._refill()
        return self.queue.pop()


# --------------------------------------------------------------------------- #
# request
# --------------------------------------------------------------------------- #
def build_payload(item: dict, point: dict, cfg: dict, nonce: str | None = None) -> dict:
    req = dict(cfg.get("request", {}))
    # Per-cell overrides (e.g. thinking on/off ablation) without mutating the
    # shared request block.  ``nonce`` is a load-generator switch, never sent.
    req.update({k: v for k, v in (point.get("request") or {}).items() if k != "nonce"})
    req.pop("nonce", None)
    req.setdefault("stream", True)
    if req["stream"]:
        req["stream_options"] = {**req.get("stream_options", {}), "include_usage": True}
    if req.get("n", 1) != 1:
        raise ValueError("only single-choice requests are supported")
    req["model"] = cfg["model"]
    user_content = item["prompt"]
    if nonce:
        # A fixed-length ASCII prefix defeats prompt/prefix caching without
        # changing the language-specific part of the prompt.
        user_content = f"[n:{nonce}]\n" + user_content
    req["messages"] = [
        {"role": "system", "content": item.get("system") or cfg.get("system", "You are a helpful assistant.")},
        {"role": "user", "content": user_content},
    ]
    regime = point["regime"]
    spec = cfg["regimes"][regime]

    if regime == "fixed_tokens":
        n = int(spec["n_tokens"])
        req.update(
            max_tokens=n,
            min_tokens=n,
            ignore_eos=bool(spec.get("ignore_eos", True)),
        )
    elif regime == "fixed_bytes":
        req.update(
            max_tokens=int(spec.get("max_tokens", 4096)),
            ignore_eos=bool(spec.get("ignore_eos", True)),
        )
    elif regime == "natural":
        req.update(
            max_tokens=int(spec.get("max_tokens", 1024)),
            ignore_eos=bool(spec.get("ignore_eos", False)),
        )
    elif regime.startswith("capped"):
        # Engines that do not honour min_tokens/ignore_eos (e.g. Strata) can
        # still be measured with a hard cap and actual usage as a covariate.
        req.update(
            max_tokens=int(spec.get("max_tokens", 256)),
            ignore_eos=False,
        )
    else:
        raise ValueError(f"unknown regime: {regime}")
    return req


def target_bytes(point: dict, cfg: dict) -> int | None:
    if point["regime"] != "fixed_bytes":
        return None
    return int(cfg["regimes"]["fixed_bytes"]["n_bytes"])


class ProtocolError(Exception):
    def __init__(self, status, reason):
        self.status, self.reason = status, reason


def token_count(value):
    return value if type(value) is int and value >= 0 else None


def account_usage(rec):
    usage = rec['usage'] or {}
    total = token_count(usage.get('completion_tokens'))
    details = usage.get('completion_tokens_details') or {}
    reasoning = token_count(details.get('reasoning_tokens')) if isinstance(details, dict) else None
    if reasoning is None:
        reasoning = token_count(usage.get('reasoning_tokens'))
    rec.update(n_out=total, completion_tokens_total=total, reasoning_tokens=reasoning,
               prompt_tokens=token_count(usage.get('prompt_tokens')),
               token_source='server_usage' if total is not None else 'unavailable',
               token_scope='completion_including_reasoning' if total is not None else None)
    if total is None:
        rec['visible_tokens_reason'] = 'missing_server_completion_tokens'
    elif rec['client_truncated']:
        rec['visible_tokens_reason'] = 'client_truncated_usage_not_aligned_with_retained_text'
    elif reasoning is not None and reasoning <= total:
        rec['visible_tokens'] = total - reasoning
        rec['visible_tokens_source'] = 'server_usage_explicit_reasoning_split'
    elif reasoning is not None:
        rec['visible_tokens_reason'] = 'inconsistent_reasoning_usage'
    elif rec['reasoning_text']:
        rec['visible_tokens_reason'] = 'reasoning_present_without_token_breakdown'
    else:
        rec['visible_tokens'] = total
        rec['visible_tokens_source'] = 'server_usage_no_reasoning_stream_assumption'
        rec['visible_tokens_assumption'] = 'No reasoning stream observed; assume server completion usage counts visible content only.'


async def one_request(session, url, headers, item, point, cfg, timeout_s,
                      t_intended, rec_start, target_b, save_itl=False):
    nonce = None
    if cfg.get("request", {}).get("nonce"):
        nonce = f"{random.randrange(10 ** 6):06d}"
    payload = build_payload(item, point, cfg, nonce=nonce)
    phase_state = cfg.get('_phase_state', {})
    phase = phase_state.get('phase', point.get('phase', 'active'))
    rid = uuid.uuid4().hex
    rec = dict(identity(cfg, point, lang=item['lang'], phase=phase, request_id=rid),
        point=point['name'], item_id=item['item_id'], sentence_id=item['sentence_id'],
        nonce=nonce,
        length=item['length'], regime=point['regime'], experiment_round=point.get('experiment_round'),
        status='pending', validity='pending', invalid_reason=None, error=None, http_status=None,
        content_text='', reasoning_text='', payload_bytes=0, char_count=0,
        reasoning_bytes=0, reasoning_chars=0, received_content_text='', received_payload_bytes=0,
        content_events=[], n_deltas=0, response_body_bytes=0, usage=None,
        finish_reason=None, sse_done=False, client_truncated=False,
        target_bytes=target_b, target_overshoot_bytes=None, token_length_valid=None,
        n_out=None, visible_tokens=None, visible_tokens_source=None, visible_tokens_reason=None,
        completion_tokens_total=None, reasoning_tokens=None, prompt_tokens=None,
        ttft_ms=None, ttft_source='client_observed_first_content' if payload['stream'] else 'unavailable_nonstream',
        tpot_ms=None, tpot_source='client_observed_proxy', tpot_client_observed_proxy_ms=None,
        itl_ms=None, itl_reason='true_token_timestamps_unavailable', chunk_intervals_ms=[],
        first_content_epoch=None, last_content_epoch=None, first_content_monotonic=None,
        last_content_monotonic=None, time_to_target_bytes_ms=None,
        input_chars=sum(len(m['content']) for m in payload['messages']),
        input_bytes=sum(len(m['content'].encode('utf-8')) for m in payload['messages']),
        input_text_scope='system_and_user_content_excludes_chat_template',
        input_user_chars=len(item['prompt']), input_user_bytes=len(item['prompt'].encode('utf-8')))
    send = time.perf_counter()
    rec.update(epoch_send=time.time(), monotonic_send=send, t_send=send-rec_start,
               t_intend=t_intended-rec_start, client_lag_ms=(send-t_intended)*1000)

    def event(kind, epoch=None, **fields):
        append_event(cfg.get('_events_path'), dict(event=kind, epoch=epoch or time.time(),
            **identity(cfg, point, lang=item['lang'], phase=phase_state.get('phase', phase), request_id=rid),
            request_phase=phase, **fields))

    event('request_start', epoch=rec['epoch_send'], input_chars=rec['input_chars'], input_bytes=rec['input_bytes'])

    def receive_text(text, reasoning, streamed):
        if not isinstance(text, str) or not isinstance(reasoning, str):
            raise ProtocolError('invalid_protocol', 'non_string_content')
        try:
            nbytes, rbytes = len(text.encode('utf-8')), len(reasoning.encode('utf-8'))
        except UnicodeEncodeError:
            raise ProtocolError('invalid_json', 'invalid_unicode') from None
        if not text and not reasoning:
            return
        now, epoch = time.perf_counter(), time.time()
        event('delta', epoch=epoch, payload_bytes_delta=nbytes, char_count_delta=len(text),
              content_delta=text, reasoning_delta=reasoning, reasoning_bytes_delta=rbytes,
              reasoning_chars_delta=len(reasoning), token_delta=None, delivery='stream' if streamed else 'nonstream')
        rec['reasoning_text'] += reasoning
        rec['reasoning_bytes'] += rbytes
        rec['reasoning_chars'] += len(reasoning)
        if not text:
            return
        rec['received_content_text'] += text
        rec['received_payload_bytes'] += nbytes
        retained = text
        if target_b is not None:
            size, chars = rec['payload_bytes'], []
            for char in text:
                chars.append(char)
                size += len(char.encode('utf-8'))
                if size >= target_b:
                    rec['client_truncated'] = True
                    rec['time_to_target_bytes_ms'] = (now-send)*1000
                    break
            retained = ''.join(chars)
        rec['content_text'] += retained
        rec['payload_bytes'] += len(retained.encode('utf-8'))
        rec['char_count'] += len(retained)
        rec['n_deltas'] += 1
        rec['content_events'].append({'epoch': epoch, 'bytes': nbytes, 'chars': len(text)})
        if streamed:
            if rec['first_content_monotonic'] is None:
                rec['first_content_monotonic'] = now
                rec['first_content_epoch'] = epoch
                rec['ttft_ms'] = (now-send)*1000
            else:
                rec['chunk_intervals_ms'].append((now-rec['last_content_monotonic'])*1000)
            rec['last_content_monotonic'] = now
            rec['last_content_epoch'] = epoch

    def consume(obj, streamed):
        if not isinstance(obj, dict):
            raise ProtocolError('invalid_protocol', 'non_object_response')
        if 'error' in obj:
            raise ProtocolError('api_error', 'server_error_object')
        if obj.get('usage') is not None:
            if not isinstance(obj['usage'], dict):
                raise ProtocolError('invalid_protocol', 'invalid_usage')
            rec['usage'] = obj['usage']
        choices = obj.get('choices')
        if not isinstance(choices, list) or len(choices) > 1:
            raise ProtocolError('invalid_protocol', 'invalid_or_multiple_choices')
        for choice in choices:
            if not isinstance(choice, dict) or choice.get('index', 0) != 0:
                raise ProtocolError('invalid_protocol', 'invalid_choice')
            content = choice.get('delta' if streamed else 'message') or {}
            if not isinstance(content, dict):
                raise ProtocolError('invalid_protocol', 'invalid_delta')
            text = content.get('content') or ''
            reasoning = content.get('reasoning_content') or content.get('reasoning') or ''
            if rec['finish_reason'] is not None and (text or reasoning):
                raise ProtocolError('invalid_protocol', 'content_after_finish')
            receive_text(text, reasoning, streamed)
            finish = choice.get('finish_reason')
            if finish is not None:
                if not isinstance(finish, str) or not finish:
                    raise ProtocolError('invalid_protocol', 'invalid_finish_reason')
                rec['finish_reason'] = finish

    def consume_data(data):
        if data == b'[DONE]':
            rec['sse_done'] = True
            return
        try:
            obj = json.loads(data)
        except (ValueError, UnicodeDecodeError):
            raise ProtocolError('invalid_json', 'malformed_response_json') from None
        consume(obj, True)

    try:
        async with session.post(
                url, json=payload, headers=headers, allow_redirects=False,
                timeout=aiohttp.ClientTimeout(total=timeout_s, connect=10.0,
                                              sock_read=timeout_s)) as resp:
            rec['http_status'] = resp.status
            if resp.status != 200:
                # Never log error bodies, request URLs or exception messages.
                rec.update(status='http_error', validity='http_error', error='HTTP response not 200')
            elif not payload['stream'] or 'text/event-stream' not in resp.headers.get('Content-Type', '').lower():
                body = bytearray()
                async for chunk in resp.content.iter_any():
                    rec['response_body_bytes'] += len(chunk)
                    body.extend(chunk)
                try:
                    obj = json.loads(body)
                except (ValueError, UnicodeDecodeError):
                    raise ProtocolError('invalid_json', 'malformed_response_json') from None
                consume(obj, False)
                if payload['stream']:
                    raise ProtocolError('invalid_protocol', 'expected_sse_response')
            else:
                buf, data_lines = b'', []
                async for chunk in resp.content.iter_any():
                    rec['response_body_bytes'] += len(chunk)
                    buf += chunk
                    while b'\n' in buf:
                        line, buf = buf.split(b'\n', 1)
                        line = line.rstrip(b'\r')
                        if not line:
                            if data_lines:
                                consume_data(b'\n'.join(data_lines))
                                data_lines = []
                        elif line.startswith(b'data:'):
                            value = line[5:]
                            data_lines.append(value[1:] if value.startswith(b' ') else value)
                        if rec['sse_done'] or rec['client_truncated']:
                            break
                    if rec['sse_done'] or rec['client_truncated']:
                        break
                if not rec['sse_done'] and not rec['client_truncated'] and (buf or data_lines):
                    raise ProtocolError('incomplete_stream', 'unterminated_sse_frame')
    except ProtocolError as exc:
        rec.update(status=exc.status, validity='invalid_protocol', invalid_reason=exc.reason)
    except asyncio.TimeoutError:
        rec.update(status='timeout', validity='timeout', error='request_timeout')
    except aiohttp.ClientPayloadError:
        rec.update(status='disconnected', validity='transport_error', error='response_disconnected')
    except aiohttp.ClientConnectionError:
        rec.update(status='disconnected', validity='transport_error', error='connection_failed_or_disconnected')
    except aiohttp.ClientError:
        rec.update(status='client_error', validity='transport_error', error='client_transport_error')
    except asyncio.CancelledError:
        rec.update(status='cancelled', validity='cancelled', error='client_cancelled')
        raise
    finally:
        end = time.perf_counter()
        rec.update(epoch_end=time.time(), monotonic_end=end, elapsed_ms=(end-send)*1000,
                   e2e_ms=(end-send)*1000, end_phase=phase_state.get('phase', phase))
        account_usage(rec)
        if rec['status'] == 'pending':
            if rec['client_truncated']:
                rec.update(status='target_reached', validity='valid', token_length_valid=False,
                           target_overshoot_bytes=rec['payload_bytes']-target_b)
            elif not rec['content_text']:
                rec.update(status='empty', validity='empty', invalid_reason='no_visible_content')
            elif not rec['finish_reason'] or (payload['stream'] and not rec['sse_done']):
                rec.update(status='incomplete_stream', validity='invalid_protocol', invalid_reason='missing_finish_or_done')
            elif target_b is not None:
                rec.update(status='invalid_length', validity='invalid_protocol', invalid_reason='byte_target_not_reached')
            elif point['regime'] == 'fixed_tokens' and rec['n_out'] != int(cfg['regimes']['fixed_tokens']['n_tokens']):
                rec.update(status='invalid_length', validity='invalid_protocol', invalid_reason='completion_token_length_unverified_or_mismatch', token_length_valid=False)
            else:
                rec.update(status='ok', validity='valid', token_length_valid=True if point['regime'] == 'fixed_tokens' else None)
        visible = rec['visible_tokens']
        if visible is not None and visible > 1 and rec['first_content_monotonic'] is not None and rec['validity'] == 'valid':
            rec['tpot_ms'] = (rec['last_content_monotonic']-rec['first_content_monotonic'])*1000/(visible-1)
            rec['tpot_client_observed_proxy_ms'] = rec['tpot_ms']
        rec['successful_payload_bytes'] = rec['payload_bytes'] if rec['validity'] == 'valid' else 0
        event('request_end', epoch=rec['epoch_end'], status=rec['status'], validity=rec['validity'],
              payload_bytes=rec['payload_bytes'], successful_payload_bytes=rec['successful_payload_bytes'],
              visible_tokens=visible, completion_tokens_total=rec['completion_tokens_total'],
              reasoning_tokens=rec['reasoning_tokens'], token_source=rec['token_source'])
    return rec


async def _run(args, cfg, point, items, url, headers, out_path, meta, *, open_loop=False):
    duration, warmup = float(point['duration_s']), float(point.get('warmup_s', 60))
    limit = int(point.get('max_inflight', 2048) if open_loop else point.get('concurrency', 1))
    if limit < 1 or duration < 0 or warmup < 0:
        raise ValueError('invalid load dimensions')
    rate = float(point.get('rate', 1))
    if open_loop and rate <= 0:
        raise ValueError('rate must be positive')
    seed = args.seed + crc32(point['name'].encode()) % 10_000
    feeder, arrivals = Feeder(items, seed), random.Random(seed)
    state = {'phase': point.get('phase', 'active')}
    cfg = {**cfg, '_phase_state': state}
    phase_point = {**point, 'lang': point.get('lang') or (items[0]['lang'] if len({i['lang'] for i in items}) == 1 else None)}
    meta.update(server_queue_state='unknown', inflight_peak=0, dropped_arrivals=0,
                warmup_invalid=0, warmup_total=0)
    with out_path.open('x', encoding='utf-8') as fh:
        # A fresh connection per request avoids the 60 s stalls seen when a
        # Cloudflare/keep-alive connection goes stale between blocks.  The
        # extra connect/TLS time is recorded implicitly in TTFT; server-side
        # compute is unaffected.
        connector = aiohttp.TCPConnector(limit=limit, force_close=True,
                                         enable_cleanup_closed=True)
        async with aiohttp.ClientSession(connector=connector) as session:
            async def run_phase(phase, seconds):
                state['phase'] = phase
                start = time.perf_counter()
                epoch = phase_event(cfg, phase_point, phase, active_languages=sorted({it['lang'] for it in items}))
                meta[phase+'_start_epoch'] = epoch
                if phase == 'active':
                    meta.update(rec_start=start, rec_start_epoch=epoch)
                stop_at = start + seconds
                tasks = set()

                async def fire(intended):
                    if time.perf_counter() >= stop_at:
                        return
                    item = feeder.next()
                    feed_round = feeder.round
                    rec = await one_request(session, url, headers, item, point, cfg, float(args.timeout),
                                            intended, start, target_bytes(point, cfg), save_itl=args.itl_full)
                    rec.update(tag=args.tag, feeder_round=feed_round)
                    fh.write(json.dumps(rec, ensure_ascii=False, allow_nan=False)+'\n')
                    fh.flush()
                    if phase == 'warmup':
                        meta['warmup_total'] += 1
                        if rec['validity'] != 'valid':
                            meta['warmup_invalid'] += 1
                            # A WAN endpoint can lose a stream mid-response;
                            # tolerate a few transport failures instead of
                            # aborting the whole run on the first one.
                            if meta['warmup_invalid'] >= 3:
                                raise RuntimeError('warmup request failed')

                async def worker():
                    while time.perf_counter() < stop_at:
                        await fire(time.perf_counter())

                async def finish_task_set(done):
                    for task in done:
                        tasks.remove(task)
                        await task

                try:
                    if open_loop:
                        intended = start
                        while intended < stop_at:
                            await asyncio.sleep(max(0, min(intended, stop_at)-time.perf_counter()))
                            if time.perf_counter() >= stop_at:
                                break
                            await finish_task_set({t for t in tasks if t.done()})
                            if len(tasks) < limit:
                                tasks.add(asyncio.create_task(fire(intended)))
                                meta['inflight_peak'] = max(meta['inflight_peak'], len(tasks))
                            else:
                                meta['dropped_arrivals'] += 1
                            intended += arrivals.expovariate(rate)
                        await asyncio.sleep(max(0, stop_at-time.perf_counter()))
                    else:
                        tasks = {asyncio.create_task(worker()) for _ in range(limit)}
                        meta['inflight_peak'] = limit
                        done, _ = await asyncio.wait(tasks, timeout=max(0, stop_at-time.perf_counter()), return_when=asyncio.FIRST_EXCEPTION)
                        await finish_task_set(done)
                    state['phase'] = 'draining'
                    meta[phase+'_end_epoch'] = phase_event(cfg, phase_point, 'draining', draining_phase=phase)
                    if tasks:
                        await asyncio.gather(*tasks)
                except BaseException:
                    for task in tasks:
                        task.cancel()
                    await asyncio.gather(*tasks, return_exceptions=True)
                    raise
                meta[phase+'_drained_epoch'] = time.time()

            if warmup > 0:
                await run_phase('warmup', warmup)
            if duration > 0:
                await run_phase(point.get('phase', 'active'), duration)
            meta['rec_end_epoch'] = meta['client_drained_epoch'] = time.time()
            phase_event(cfg, phase_point, 'end', scope='block', client_drained=True)
    return duration


async def run_closed(args, cfg, point, items, url, headers, out_path, meta):
    return await _run(args, cfg, point, items, url, headers, out_path, meta)


async def run_open(args, cfg, point, items, url, headers, out_path, meta):
    return await _run(args, cfg, point, items, url, headers, out_path, meta, open_loop=True)


async def main_async(args):
    cfg = load_json(args.config)
    if os.environ.get('LOADTEST_RUNTIME_CONFIG'):
        cfg = json.loads(os.environ['LOADTEST_RUNTIME_CONFIG'])
    cfg, env = prepare_config(cfg)
    point = next((p for p in cfg["points"] if p["name"] == args.point), None)
    if point is None:
        sys.exit(f"point {args.point!r} not in {args.config}")
    if args.endpoint:
        point = {**point, "endpoint": args.endpoint}

    base = args.config.parent
    langs = set(args.langs.split(",")) if args.langs else set(point.get("langs") or cfg["languages"])
    length = args.length or point.get("length", "short")
    manifest_dir = args.workload or (base / "workload")
    manifest = manifest_dir / f"manifest_{length}.jsonl"
    if not manifest.exists():
        sys.exit(f"missing manifest {manifest}; run workload_build.py first")

    items = load_manifest(manifest, langs, length)
    if point.get("sentences"):
        keep = set(sorted({it["sentence_id"] for it in items})[: int(point["sentences"])])
        items = [it for it in items if it["sentence_id"] in keep]
    if not items:
        sys.exit("sentence filter removed every item")
    url = point.get("endpoint") or cfg["endpoint"]
    key_name = cfg.get('api_key_env')
    api_key = env.get(key_name) if key_name else None
    if key_name and api_key is None:
        raise ValueError('api_key_env is unset')
    headers = {"Content-Type": "application/json", "Accept": "text/event-stream",
               "User-Agent": cfg.get("request_user_agent") or "zhongyitang-loadtest/1.0"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    new_directory(args.out)
    cfg.setdefault('_run_id', uuid.uuid4().hex)
    if not cfg.get('_events_path'):
        cfg['_events_path'] = str(args.out / 'events.jsonl')
        Path(cfg['_events_path']).touch(exist_ok=False)
    write_json(args.out / 'config_used.json', cfg)
    import hashlib
    manifest_sha = hashlib.sha256(manifest.read_bytes()).hexdigest()
    meta = {
        "point": point,
        "run_id": cfg['_run_id'],
        "model_sha256": object_fingerprint(cfg['model']),
        "config_sha256": fingerprint(args.config),
        "code_sha256": {p.name: fingerprint(p) for p in (Path(__file__), Path(__file__).with_name('loadtest_support.py'))},
        "seed": args.seed,
        "endpoint": url,
        "model": cfg["model"],
        "manifest": str(manifest),
        "manifest_sha256": manifest_sha,
        "langs": sorted(langs),
        "length": length,
        "regime": point["regime"],
        "tag": args.tag,
        "started_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "rec_start": None,
        "duration_s": None,
        "warmup_s": point.get("warmup_s", 60),
        "invalid_reason": None,
    }
    if args.duration is not None:
        point = {**point, "duration_s": args.duration}
    if args.warmup is not None:
        point = {**point, "warmup_s": args.warmup}
    if args.concurrency:
        point = {**point, "concurrency": args.concurrency}
    if args.rate:
        point = {**point, "rate": args.rate}
    meta["point"] = point

    out_path = args.out / "records.jsonl"
    t0 = time.perf_counter()
    try:
        if point['mode'] == 'closed':
            await run_closed(args, cfg, point, items, url, headers, out_path, meta)
        elif point['mode'] == 'open':
            await run_open(args, cfg, point, items, url, headers, out_path, meta)
        else:
            raise ValueError('unknown load mode')
    except BaseException as exc:
        meta.update(invalid_reason=type(exc).__name__, finished_epoch=time.time())
        write_json(args.out / 'meta.json', meta)
        raise

    meta["duration_s"] = time.perf_counter() - t0
    meta["n_items"] = len(items)
    meta["finished_at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")

    # coordiinated-omission guard: client-side send lag
    lags = []
    with out_path.open("r", encoding="utf-8") as fh:
        for line in fh:
            rec = json.loads(line)
            if rec.get('phase') == 'active' and rec.get("client_lag_ms") is not None:
                lags.append(rec["client_lag_ms"])
    if lags:
        meta["send_lag_p95_ms"] = round(statistics.quantiles(lags, n=20)[18], 3) if len(lags) >= 20 else max(lags)
        if meta["send_lag_p95_ms"] > args.max_send_lag_ms:
            meta["invalid_reason"] = (
                f"client send lag p95={meta['send_lag_p95_ms']:.1f}ms > "
                f"{args.max_send_lag_ms}ms; client is the bottleneck"
            )
    if meta.get('dropped_arrivals'):
        meta['invalid_reason'] = meta['invalid_reason'] or 'open_loop_client_capacity_exceeded'
    write_json(args.out / 'meta.json', meta)
    print(f"[{point['name']}] wrote {out_path}  ({meta['duration_s']:.1f}s)")
    if meta.get("invalid_reason"):
        print(f"WARNING: {meta['invalid_reason']}", file=sys.stderr)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", type=Path, default=Path(__file__).with_name("config.json"))
    ap.add_argument("--point", required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--workload", type=Path)
    ap.add_argument("--endpoint")
    ap.add_argument("--langs", help="comma separated override")
    ap.add_argument("--length", choices=["short", "mid", "long"])
    ap.add_argument("--duration", type=float)
    ap.add_argument("--warmup", type=float)
    ap.add_argument("--concurrency", type=int)
    ap.add_argument("--rate", type=float)
    ap.add_argument("--timeout", type=float, default=600.0)
    ap.add_argument("--max-send-lag-ms", type=float, default=5.0)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--tag", default="", help="label written into meta and every record")
    ap.add_argument("--itl-full", action="store_true",
                    help="store every inter-token interval (large files; off by default)")
    args = ap.parse_args()
    if not args.config.exists():
        sys.exit(f"config not found: {args.config}")
    try:
        asyncio.run(main_async(args))
    except Exception as exc:
        sys.exit(f'load aborted: {type(exc).__name__}')


if __name__ == "__main__":
    main()
