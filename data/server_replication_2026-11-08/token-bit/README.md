# Strata token-bit 监控

针对本机 Strata 引擎 `qwen3.8-flash-next-IQ2_XS`(http://127.0.0.1:8091)的 5 类属性监控,
所有数据落在本目录,时间戳为本地时间、精确到秒(`ts` 列),`ms` 列携带亚秒部分用于精确排序。

## 常驻运行(测试已通过)

- `watchdog.ps1` 每 60s 检查一次:monitor 进程是否活着 + 最新 `_1s*.csv` 是否在 90s 内刷新过;
  两者任一不满足就重启 monitor。崩溃/卡死/手动杀掉都会自动拉活(实测 48s 内恢复)。
- 开机自启:`HKCU\...\Run` 键 `StrataTokenBitWatchdog` 指向 watchdog,登录即运行(免管理员)。
- CSV 按日分卷:`hardware_1s_2026-11-07.csv` 等,`analyze.py` 自动合并全部分卷(`--no-rotate` 可关)。
- 临时停止:`powershell -ExecutionPolicy Bypass -File .\stop_all.ps1`(会先杀 watchdog 再杀 monitor);
  彻底卸载还需要删掉上面那个 Run 键(stop_all.ps1 里注释行)。

## 启动

```powershell
powershell -ExecutionPolicy Bypass -File .\run_monitor.ps1
```

或直接:

```powershell
python .\monitor.py
```

- 硬件/KV/功耗采样:每秒 1 次(可 `--interval`)
- 探针请求:默认每 15s 一次(可 `--probe-interval 0` 关闭)
- 代理:监听 127.0.0.1:8093,记录经过的每一个请求(可 `--no-proxy` 关闭)

## 想拿到真实用户请求的 ITL / 排队

把客户端(含 OpenCode provider)的 baseURL 改成 `http://127.0.0.1:8093/v1` 即可,
8091 不受任何影响。不改也行,探针会持续产出 ITL 数据,但那只是探针自己的延迟。

> 8092 是 OpenCode 里 `polystrata-local`(P100 Gemma4)预留端口,所以监控代理用 8093。

## 文件与字段

### hardware_1s.csv — GPU 时钟 / 节流(每秒每卡)
`sm_clock_mhz`, `mem_clock_mhz`, `max_sm_clock_mhz`, `power_w`, `power_limit_w`,
`temp_c`, `util_gpu_pct`, `pstate`, `pcie_gen/width`,
`throttle_hex`(NVM L原始 bitmask),`throttle_flags`(Active 的节流标志,`|` 分隔),
`throttle_active`(除 gpu_idle 外是否在节流)。

PowerShell/nvidia-smi 已拒绝的 `clocks_event_reasons.details` 字段在这里拆成了 9 个权威命名位
(gpu_idle / applications_clocks_setting / sw_power_cap / hw_slowdown / hw_thermal_slowdown /
hw_power_brake_slowdown / sw_thermal_slowdown / sync_boost)。

### power_1s.csv — 整机功耗(每秒)
`gpu0_power_w` / `gpu1_power_w` 为**实测**(nvidia-smi);
`cpu_est_w` = `cpu_idle_w + load/100*(cpu_tdp_w-cpu_idle_w)`(默认 idle 30W,TDP 145W,E5-2699 v3),**估算**;
`baseline_w` 默认 45W(主板/内存/盘/风扇),**估算**;`machine_est_w` = 三者之和;
`measured_only_w` 只含 GPU 实测部分。
可选地貌:`--cpu-tdp-w --cpu-idle-w --baseline-w`。如接了智能插座/Redfish,可以替换整个估算列。

### kv_1s.csv — 实时 KV / 缓存(每秒)
`metrics_age_s`(该行 /metrics 快照的年龄——忙时 /metrics 拿不到,此值会涨)、
`live_state/live_queued/live_phase/live_prompt_read/live_prompt_total/live_generated/live_tok_s`,
`cache_max_tokens`(context 上限),`kv_resident`,`kv_kv`(k8v4),
`expert_slots / expert_cache_mib / expert_slots_primary / expert_cache_primary_mib`,
`conv_cache_*`(会话缓存 parked/parks/restores/evictions),
`vram_free_mib`,`arena_mib`,`requests_total / requests_reused / reused_tokens / prompt_tokens_total`(累计命中率)。

**已知限制(实测 2026-11-07)**:Strata 引擎的 HTTP 服务是单线程,engine 忙(prefill/decode)期间
完全应答不了 /metrics(新连接报 10061,keep-alive 也不行,已实测)。所以忙时 KV 采样会降级:
`metrics_age_s` 变大、该行 error 列有值;空闲时 age≈0.2s。每请求的 KV 关键信息
(prompt_read/prompt_total/generated)在请求结束后由 requests.csv 完整记录,不丢失。
/metrics 已放到独立线程,卡住不会拖累 1Hz 的硬件采样。


### requests.csv — 每请求一行(代理 + 探针)
| 字段 | 说明 |
|---|---|
| `source` | proxy=真实流量,probe=探针 |
| `queue_ms` | `wall_ms - engine_prompt_ms - engine_decode_ms`,纯排队/调度等待 |
| `ttft_ms` | 首 token 到达时间(含 prefill) |
| `engine_prompt_ms / engine_decode_ms` | 服务端 `timings` |
| `engine_itl_mean_ms` | `decode_ms / output_tokens`,真实引擎级均值 ITL |
| `itl_mean/p50/p90/p95/p99/max/min/std_ms` | 客户端逐 token 到达差的分位 |
| `hit_rate` | 输入 token 缓存命中率 = `cache_n / prompt_tokens`（%） |
| `tokens_per_chunk` | 每个到达块平均 token 数(>1 时说明被合并,见下) |
| `queued_at_start` | 请求发出时服务端 `live.queued` |

### itl_hist.csv / itl_samples.csv
per-request 直方图桶(`--hist-bucket-ms`,默认 5ms)和逐 token 原始样本(`--no-raw-itl` 可关)。

### summary_1m.csv — 每分钟汇总
ITL/排队分位、吞吐、每卡功耗均值、节流秒数、KV 命中率。

## 已知边界(重要)

1. **客户端 ITL ≠ 引擎 ITL**。Strata `stream_buffered: true` + `stream_all_min: 1024` 会把多个 token
   合并成一个发送块,客户端测到的是"发送块到达间隔"。两列互为校验:
   `engine_itl_mean_ms`(引擎级,每请求一个)是真实值;`itl_*_ms`(客户端级)是用户实际感受到的分布。
2. **整机功耗是估算列**,本机没有任何可读的系统级功耗传感器(WMI 无 Sensor/Thermal/Battery,PDH 无功耗计数集)。
3. 探针请求写入 Strata 的 `requests` 统计,属于引擎统计的一部分,不是污染。

## 查看数据

```powershell
python .\dashboard.py                 # 实时仪表盘(每秒刷新,Ctrl+C 退出)
python .\dashboard.py --window 10    # 滚动统计窗口改为 10 分钟
python .\dashboard.py --once         # 只输出一帧(可脚本化)

python .\analyze.py                  # 最近 60 分钟报表
python .\analyze.py --minutes 10     # 最近 10 分钟
python .\analyze.py --probe-only     # 只看探针
```

dashboard.py 只读 CSV(增量 tail),不干扰 monitor/watchdog;
读 11.8.new.A 并与根目录合并,新老数据都能显示。
仪表盘每帧包含:引擎实时状态(KV)、双 GPU 时钟/功耗/节流、
整机功耗 60s 迷你图、ITL 直方图、最近 6 个请求排队/TTFT/吞吐。
