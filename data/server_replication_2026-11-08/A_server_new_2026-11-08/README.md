# A_server_new_2026-11-08

2026-11-08 新跑的 **A cell 完整数据**，只包含这一轮新实验及其对应的服务端 monitor。
旧 A / C / D / B / 旧 monitor / 旧+新合并数据都**没有**复制进来。

> 2026-11-10：本目录移入 `fuwuqi-date/`；README 与两个分析脚本内的绝对路径已同步更新，
> `SHA256SUMS` 中 README 的校验和随之重算（其余文件的校验和不变，全部通过）。

## 1. 数据集一句话

- 服务器：Tesla V100-SXM2-16GB ×1，Xeon E5-2699 v3，64 GB RAM
- 引擎：Strata 0.1.47，`qwen3.8-flash-next-IQ2_XS`，context 131072，kv `k8v4`
- cell：`A_rerun_capped256_c1`，capped256，c=1，short，50 sentences，180 s/block
- 时间：2026-11-08 **12:01:57–15:47** 左右（Asia/Shanghai）
- 规模：**8 轮 × 8 语 = 64 block**
- 客户端请求：**2,695**（ok 2,690 / timeout 3 / http_error 2）
- 服务端 `/metrics`：1 Hz，5,935 行
- 服务端 monitor：`11.8.new.A`，V100 1 Hz + 整机功耗 + KV + 15 s 探针

## 2. 目录

```
A_server_new_2026-11-08/
├── README.md
├── MANIFEST.json                 # 机器可读的元数据/清单
├── SHA256SUMS                    # 所有文件校验和
├── client_run/                   # 客户端逐请求账本 + 时间线 + 64 个 block
├── server_metrics/               # 服务端 /metrics JSONL + meta
├── server_monitor/               # 服务端 11.8.new.A 的 7 个 CSV
├── analysis/                     # 分析结果 + 验收 + monitor 联表
├── logs/                         # 运行日志 + 长请求 watchdog
└── scripts/                      # 配置、运行脚本、分析脚本（代码指纹见 run_meta）
```

### client_run/

- `timeline.csv`：64 个 block 的起止、状态、n_ok、超时、tokens、bytes
- `timeline.md`：人读版本
- `plan.json`：64 块计划
- `config_used.json` / `run_meta.json`：实际配置、代码/ manifest 哈希
- `events.jsonl`：逐请求事件（约 100 MB）
- `markers.csv`：阶段标记
- `blocks/<tag>/records.jsonl`：每个请求的完整账本
- `warmup/`：120 s warmup 账本
- `analysis/`：`block_summary.csv/json` 副本（便于 `join_monitor.py` 从本文件夹直接复跑）

### server_metrics/

- `metrics.jsonl`：1 Hz `/metrics` 原始快照
- `meta.json`：引擎指纹、硬件静态信息、counts

### server_monitor/

来自 `fuwuqi-date/token-bit/11.8.new.A/`：

- `hardware_1s_2026-11-08.csv`：V100 + P100 的 util/clock/power/temp/throttle
- `power_1s_2026-11-08.csv`：GPU 实测 + CPU 估算 + 整机估算
- `kv_1s_2026-11-08.csv`：live state/queued、KV、VRAM、累计请求
- `requests_2026-11-08.csv`：15 s 探针的 queue/TTFT/ITL
- `summary_1m_2026-11-08.csv`：分钟汇总
- `itl_hist_2026-11-08.csv`、`itl_samples_2026-11-08.csv`：探针 ITL 分布

### analysis/

- `block_summary.csv` / `block_summary.json`：`/metrics` + 客户端逐块汇总
- `validation.json`：64 块完整性/干净性验收，`ok: true`
- `monitor_block_summary.csv`：64 块 monitor 联表
- `monitor_language_summary.csv`：每语中位数
- `monitor_join_summary.json`：覆盖、交叉检查、旧新对比
- `MONITOR_JOIN_NEW_ONLY.md`：monitor 联表完整报告

### logs/

- `A_full_20261108-115650.log`：preflight + 运行 + 分析 + 验收日志
- `watch.jsonl`：只读 watchdog；全程 0 条长请求告警

### scripts/

- `config.blocks.strata.A.rerun.json`：8 轮 A 配置
- `config_run.json`：本次实际使用的配置副本
- `run_A_full.sh` / `launch_A_full.sh`：运行/后台启动
- `preflight_strata.py`：起跑前空闲/指纹检查
- `watch_strata.py`：长请求 watchdog
- `validate_A_run.py`：跑后验收
- `join_monitor.py`：monitor 联表
- `block_runner.py` / `loadgen.py` / `loadtest_support.py` / `server_probe.py` /
  `strata_metrics_poller.py` / `analyze_strata.py`：本次运行所用代码

## 3. 验收结果

`analysis/validation.json`：

- 64/64 block，8 轮 × 8 语，全部齐全
- `ok: true`，`problems: []`
- 全程 `totals.since = 1794039983.932`，**引擎未重启**
- 运行窗口内 **0 条 >2000 token 请求**
- GPU 最高温度 **56 °C**
- 客户端失败：2,690 ok / 2,695，3 timeout + 2 http_error（0.19%），
  全部为孤立网络/网关失败，没有 block 超过 5% 失败率
- monitor：**0 个 throttle 样本**，`metrics_age` 最大 1.46 s，
  `live_queued` 最大 1

## 4. 主要结果（新 A，monitor 口径）

| 语言 | s/MB | BPT | V100 kJ/MB | 整机 kJ/MB | util% | V100 W | 整机 W |
|---|---:|---:|---:|---:|---:|---:|---:|
| deu | 5538.6 | 4.79 | 1066.5 | 2388.4 | 63.1 | 111.2 | 250.6 |
| eng | 6349.4 | 5.80 | 1307.4 | 3084.3 | 49.9 | 96.5 | 228.3 |
| fra | 5830.8 | 4.88 | 1172.0 | 2678.4 | 58.4 | 104.9 | 241.4 |
| jpn | 5449.6 | 5.19 | 1120.3 | 2583.7 | 54.4 | 103.4 | 236.4 |
| kor | 5706.0 | 5.08 | 1138.8 | 2633.9 | 55.5 | 103.5 | 239.1 |
| rus | 4801.0 | 7.88 | 986.5 | 2289.2 | 52.1 | 100.1 | 232.3 |
| spa | 6077.8 | 4.92 | 1180.8 | 2741.6 | 57.3 | 103.2 | 237.1 |
| zho | 6403.8 | 5.19 | 1322.7 | 3109.0 | 48.4 | 96.6 | 226.6 |

- 每 MB 最便宜：**俄语**；最贵：**中文/英语**。
- 德语 util/功率最高，但 BPT 低，每 MB 仍居中。
- 整机功耗约为 V100 的 **2.3 倍**；CPU 26–34%。
- 探针 queue p95 1.4–2.7 s，ITL p50 20–23 ms（c=1 下探针等待，不是实验请求的逐 token ITL）。

## 5. 旧数据（已归档/清理，不在本文件夹）

旧数据已统一移动到 `../archive/`。2026-11-08 清理时，变量未控好的旧 A/C/D/B
及依赖它的派生合并数据已**永久删除**；剩余旧数据仅留档：

- `../archive/TOKENBIT_2026-11-07_legacy-server-monitor_v1/`（旧服务端 monitor）
- `../archive/TOKENBIT_2026-11-07_to_2026-11-08_server-monitor-pretopup_v1/`（top-up 前 monitor）
- `../archive/TOKENBIT_2026-11-07_preliminary-pilot_v0/`（预实验/pilot）
- `../archive/TOKENBIT_2026-10-31_locked-q8-capacity_v0/`（2026-10-31 旧分析）
- `../archive/legacy-docs/`（过期报告与旧规划）

已删除：`TOKENBIT_2026-11-07_legacy-main_A-C-D-B_v1/`（旧 A 长请求污染）、
`TOKENBIT_2026-11-08_A-legacy-plus-rerun_merged_v1/`（依赖旧 A 的派生数据）。

归档清单和路径映射见 `../archive/README.md`、`../archive/RENAMED_PATHS.csv`。
本文件夹的分析只使用新 A。

## 6. 口径与限制

- monitor 的 `requests.csv` 是 **15 s 一次的 25/32 token 探针**，不是实验请求；
  实验请求的逐请求 ITL/排队仍未记录（客户端没有走 8093 代理）。
- `machine_est_w` = GPU 实测 + CPU 估算 + 45 W 基线，**不是墙插实测**。
- capture 的 `gpu_j_per_MB` 按 active samples/裁剪窗口计算，容易漏采样；
  **能量对比统一用 monitor 的 `mon_kJ/MB`**。
- 引擎不支持 `min_tokens/ignore_eos`，cell A 是 **capped256**，不是 fixed 256；
  成本按实际 token/byte 归一化。
- 所有时间戳为 Asia/Shanghai（UTC+08:00）。

## 7. 校验

```bash
cd A_server_new_2026-11-08
sha256sum -c SHA256SUMS
```

`MANIFEST.json` 包含 run_id、引擎/硬件指纹、block/语言/请求统计、文件数量/字节数、
排除的旧数据清单。
