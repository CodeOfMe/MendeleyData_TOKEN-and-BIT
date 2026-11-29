"""Small shared persistence/security helpers for the load-test executables."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import time
from urllib.parse import urlsplit, urlunsplit


def safe_url(value: str) -> str:
    try:
        parts = urlsplit(value)
        host = parts.hostname or ''
        if ':' in host:
            host = '[' + host + ']'
        if parts.port:
            host += ':' + str(parts.port)
        return urlunsplit((parts.scheme, host, parts.path, '', ''))
    except ValueError:
        return '[invalid URL]'


def redact(value):
    if isinstance(value, dict):
        result = {}
        for key, val in value.items():
            if key.lower() in {'api_key', 'authorization', 'password', 'access_token', 'secret'}:
                continue
            if key in {'_phase_state'}:
                continue
            result[key] = redact(val)
        return result
    if isinstance(value, (list, tuple)):
        return [redact(v) for v in value]
    if isinstance(value, str) and value.startswith(('http://', 'https://')):
        return safe_url(value)
    return value


def prepare_config(cfg: dict):
    """Keep credentials/credentialed endpoints in memory and child environment only."""
    cfg = json.loads(json.dumps(cfg))
    env = dict(os.environ)
    key = cfg.pop('api_key', None)
    if key is not None:
        name = cfg.get('api_key_env') or 'LOADTEST_API_KEY'
        env[name] = str(key)
        cfg['api_key_env'] = name
    env['LOADTEST_RUNTIME_CONFIG'] = json.dumps(cfg, ensure_ascii=False)
    return cfg, env


def new_directory(path: Path):
    if path.exists() and (not path.is_dir() or any(path.iterdir())):
        raise FileExistsError('output directory is not empty')
    path.mkdir(parents=True, exist_ok=True)


def write_json(path: Path, obj, *, exclusive=True):
    with path.open('x' if exclusive else 'w', encoding='utf-8') as f:
        json.dump(redact(obj), f, ensure_ascii=False, indent=2, allow_nan=False)
        f.write('\n')
        f.flush()


def fingerprint(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def object_fingerprint(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def append_event(path, event):
    if not path:
        return
    data = (json.dumps(event, ensure_ascii=False, allow_nan=False) + '\n').encode('utf-8')
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        # A single append syscall: no buffered writes interleaving with other processes.
        if os.write(fd, data) != len(data):
            raise OSError('short event write')
    finally:
        os.close(fd)


def identity(cfg, point, *, lang=None, phase=None, request_id=None):
    return dict(run_id=cfg.get('_run_id', ''), cell=point.get('cell'),
                round=point.get('experiment_round', point.get('round')),
                block_id=point.get('block_id', point.get('name')),
                lang=lang if lang is not None else point.get('lang'),
                phase=phase or point.get('phase', 'active'), request_id=request_id)


def phase_event(cfg, point, phase, **extra):
    event = dict(event='phase', epoch=time.time(), **identity(cfg, point, phase=phase))
    event.update(server_queue_state='unknown', **extra)
    append_event(cfg.get('_events_path'), event)
    return event['epoch']
