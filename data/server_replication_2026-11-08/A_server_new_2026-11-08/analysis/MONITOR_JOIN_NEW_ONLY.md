# 新 A 运行 × 服务端 monitor 联合分析（2026-11-08）

- 新 A run：`client_run/`
- 新 A `/metrics` capture：`server_metrics/`
- 服务端 monitor：`server_monitor/`
- 连接脚本：`scripts/join_monitor.py`
- 输出：`monitor_block_summary.csv`、`monitor_language_summary.csv`、`monitor_join_summary.json`

## 1. 数据对齐与覆盖

- 新 A：**64/64 block，8 轮 × 8 语**，12:01:57–15:47:xx。
- monitor：`11.8.new.A` 覆盖 **11:41:34–16:00:52**，完整包住新 A。
- V100 `hardware_1s` 共 **15,448 行**；每块（裁 20 s 后）**138–144 个 1 Hz 样本**，
  中位数 141 个，覆盖率 ≈100%。
- `requests.csv` 共 **945 条探针**；每块 8–9 条（15 s 间隔）。
- `kv_1s` 的 `metrics_age` 最大 **1.46 s**，中位数 1.04 s；没有长时间取不到 `/metrics`。
- `throttle_active` 全实验 **0 个样本**；V100 最高温度 **56 °C**。
- `live_queued` 每块最大 1，均值 0.01–0.11；没有排队积压。

## 2. 每语汇总（新 A，monitor 口径）

| lang | blocks | n_ok 中位 | s/MB | BPT | V100 kJ/MB | 整机 kJ/MB | util% | V100 W | 整机 W | CPU% | probe q95 s | probe ITL p50 ms | kv_age s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| deu_Latn | 8 | 38 | 5538.6 | 4.79 | 1066.5 | 2388.4 | 63.1 | 111.2 | 250.6 | 33.7 | 2.69 | 22.8 | 0.77 |
| eng_Latn | 8 | 48 | 6349.4 | 5.80 | 1307.4 | 3084.3 | 49.9 | 96.5 | 228.3 | 27.5 | 1.38 | 20.8 | 0.84 |
| fra_Latn | 8 | 38 | 5830.8 | 4.88 | 1172.0 | 2678.4 | 58.4 | 104.9 | 241.4 | 30.8 | 2.19 | 22.1 | 0.42 |
| jpn_Jpan | 8 | 42 | 5449.6 | 5.19 | 1120.3 | 2583.7 | 54.4 | 103.4 | 236.4 | 28.8 | 2.00 | 21.6 | 0.63 |
| kor_Hang | 8 | 42 | 5706.0 | 5.08 | 1138.8 | 2633.9 | 55.5 | 103.5 | 239.1 | 30.6 | 1.76 | 21.5 | 0.32 |
| rus_Cyrl | 8 | 43 | 4801.0 | 7.88 | 986.5 | 2289.2 | 52.1 | 100.1 | 232.3 | 27.8 | 1.75 | 21.3 | 0.49 |
| spa_Latn | 8 | 42 | 6077.8 | 4.92 | 1180.8 | 2741.6 | 57.3 | 103.2 | 237.1 | 30.5 | 2.01 | 21.1 | 0.43 |
| zho_Hans | 8 | 45 | 6403.8 | 5.19 | 1322.7 | 3109.0 | 48.4 | 96.6 | 226.6 | 26.3 | 1.67 | 19.8 | 0.68 |

## 3. 与 `/metrics` capture 的交叉检查

| 指标 | capture `/metrics` | monitor `nvidia-smi` | Spearman |
|---|---:|---:|---:|
| V100 util 均值 | 57.6% | 55.1% | 0.652 |
| V100 power 均值 | 104.9 W | 102.1 W | 0.662 |

- 均值只差 2–3 个百分点/W，量级一致。
- 相关性只有 ~0.65，原因是 `/metrics` 在引擎忙时会被 20 s 轮询超时打断，
  capture 的硬件样本有缺口；monitor 是独立 1 Hz `nvidia-smi`，覆盖完整。
- **结论：硬件/能耗绝对值用 monitor；请求时延/prefill/decode 用 `/metrics` + 客户端账本。**
- capture 里的 `gpu_j_per_MB` 会比 monitor 的 `mon_kJ/MB` 低约 20–30%，
  因为它按 active samples / 裁剪窗口算，容易漏采样；**能量对比统一用 monitor 口径**。


## 4. 关键结论

1. **硬件干净**：新 A 全程 0 throttling，V100 最高 56 °C，`metrics_age` <1.5 s，
   `queued` 最大 1，没有长请求、没有引擎重启。
2. **“按 MB”排名复现**：俄语最便宜（4801 s/MB、986 kJ/MB），
   中文/英语最贵（6404/6349 s/MB、1323/1307 kJ/MB），德语 util/功率最高
   （63%、111 W）但 BPT 低（4.79），所以每 MB 仍居中。
3. **整机功耗远高于 GPU**：整机 / V100 ≈ **2.3×**，CPU 26–34%。
   只报 GPU 焦耳会低估约 2.3 倍；论文里应区分
   “GPU measured” 与 “machine estimated”。
4. **探针排队是 c=1 的正常现象**：probe queue p95 1.4–2.7 s，
   TTFT p50 0.44–2.2 s，ITL p50 20–23 ms；与 decode 45–50 tok/s 一致。
   这是探针的等待，不是实验请求的逐 token ITL。
5. **能量口径**：新 A 的 V100/整机功率略高，但每 MB 能量低 5–9%，
   因为每块交付更多字节。**能量结论必须写清口径（GPU vs 整机）和 session**。

## 5. 限制

- monitor 的探针是 **25 token / 15 s**，不是实验请求；A 请求的逐请求 ITL/排队
  仍然没有（客户端没走 8093 代理）。探针只能作为同一负载下的控制量。
- `machine_est_w` = GPU 实测 + CPU 估算 + 45 W 基线，**不是墙插实测**。
- `/metrics` 在忙时会 20 s 超时，硬件样本有缺口；monitor 1 Hz 独立采样，
  两者均值一致但逐块相关性只有 ~0.65。

## 6. 文件

- `monitor_block_summary.csv`：64 行，逐 block 的 monitor 指标 + capture 指标
- `monitor_language_summary.csv`：每语中位数
- `monitor_join_summary.json`：覆盖、交叉检查、旧新对比
- `join_monitor.py`：可复现脚本

```bash
python3 analysis/11.8.bit.rerun.A/join_monitor.py
```
