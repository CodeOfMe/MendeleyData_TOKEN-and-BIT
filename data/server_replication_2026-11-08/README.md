# fuwuqi-date — 服务器端实验数据（论文外部效度小节）

本目录由两部分合并而成，是论文 **Sec. 5.8 / Appendix B “Server-side replication on a 128B MoE
serving stack”** 的唯一数据来源：

| 来源 | 原路径 | 内容 |
|---|---|---|
| 服务端 monitor | `token-bit-fuwuqi-A/token-bit/` | `monitor.py` / `dashboard.py` / `analyze.py`、watchdog 与启停脚本、7 个 1 Hz CSV |
| 完整运行数据 | `A_server_new_2026-11-08/` | 客户端逐请求账本、服务端 `/metrics`、分析、验收、运行脚本 |

外加本目录根下的分析报告 `SERVER_PAPER_CROSSCHECK_2026-11-08.md`（论文对照分析的完整版本）。

> 2026-11-10 合并：原 `token-bit-fuwuqi-A/` 直接改名为 `fuwuqi-date/`，`A_server_new_2026-11-08/` 移入其下。
> `token-bit/11.8.new.A/*.csv` 与 `A_server_new_2026-11-08/server_monitor/*.csv` 是**同一份文件的硬链接**
> （inode 相同，不占双份空间），两处路径都可用。

## 1. 实验一句话

- 服务器：Tesla V100-SXM2-16GB ×1，Xeon E5-2699 v3（18 核），64 GB RAM
- 引擎：Strata 0.1.47，`qwen3.8-flash-next-IQ2_XS`（约 128B MoE，`IQ2_XS`，专家卸载，投机解码），ctx 131072，kv `k8v4`
- cell：`A_rerun_capped256_c1`，capped256，c=1，短上下文（1 句），每 block 50 句 / 180 s，8 轮 × 8 语 = 64 block
- 时间：2026-11-08 12:01–15:47（Asia/Shanghai）
- 请求：2,695 发出 / 2,690 有效（3 timeout、2 HTTP 502），0 空响应，上限 256 token 从未触发（最长 233）
- 质量：0 s 降频，最高 56 °C，无外部长请求；`analysis/validation.json` → `ok: true`

## 2. 目录

```
fuwuqi-date/
├── README.md                          # 本文件
├── SERVER_PAPER_CROSSCHECK_2026-11-08.md   # 数据↔论文逐条对照分析（37 KB）
├── analysis/                          # 论文级复算 + 出图（新增）
│   ├── paper_server_analysis.py       # 读 block_summary / monitor / metrics → JSON + fig8 + fig9
│   ├── paper_numbers.json             # 论文所有数字（机器可读）
│   └── paper_numbers.md               # 论文表格的 markdown 版
├── figures/                           # fig7.pdf / fig8.pdf 副本
├── token-bit/                         # 服务端 monitor 工具与当日 CSV
│   ├── monitor.py dashboard.py analyze.py watchdog.ps1 run_monitor.ps1 stop_*.ps1
│   ├── README.md                      # 监控字段/口径说明
│   └── 11.8.new.A/                    # 7 个 1 Hz CSV（与 server_monitor 硬链接）
└── A_server_new_2026-11-08/           # 该轮完整数据
    ├── README.md MANIFEST.json SHA256SUMS
    ├── client_run/                    # 逐请求账本 + timeline + 64 个 block
    ├── server_metrics/                # 1 Hz /metrics（5,935 行）+ meta
    ├── server_monitor/                # 硬件/功耗/KV/探针 CSV
    ├── analysis/                      # block_summary, validation, monitor 联表
    ├── logs/                          # 运行日志、watchdog
    └── scripts/                       # 配置、运行/采集/校验脚本
```

## 3. 论文用到的关键数字

每语种中位数（block 口径，`analysis/paper_numbers.json` 可复算）：

| lang | BPT | Token/s | Bit/s | s/MB | $/MB 指数 | GPU W | kJ/MB |
|---|---:|---:|---:|---:|---:|---:|---:|
| zh | 5.19 | 55.03 | 2,286 | 6,404 | 1.117 | 102.0 | 1,048 |
| en | 5.80 | 53.86 | 2,497 | 6,349 | 1.000 | 97.2 | 982 |
| ru | 7.88 | 46.43 | 2,915 | 4,801 | 0.737 | 103.2 | 766 |
| ja | 5.19 | 58.61 | 2,422 | 5,450 | 1.119 | 103.5 | 861 |
| de | 4.79 | 55.40 | 2,105 | 5,539 | 1.211 | 113.1 | 819 |
| ko | 5.08 | 58.69 | 2,380 | 5,706 | 1.142 | 104.9 | 869 |
| es | 4.92 | 54.46 | 2,138 | 6,078 | 1.180 | 107.1 | 954 |
| fr | 4.88 | 55.11 | 2,161 | 5,831 | 1.190 | 104.0 | 868 |

- 极差：Token/s 26.4%，Bit/s 38.5%，BPT 64.4%，s/MB 33.4%
- 单因素语种 η²（64 block）：Token/s 88.5%，Bit/s 94.6%，BPT 99.5%
- Spearman：Bit/s~BPT 0.905（p=0.002）；Token/s~Bit/s −0.357（p=0.39）；BPT~s/MB 0.000（p=1.0）
- 逐请求恢复（`/metrics` 近期请求缓冲，2,582/2,690 = 96.0%）：草稿接受率 zh 0.65 / en 0.62 / ru 0.40 / ja 0.63 / de 0.52 / ko 0.67 / es 0.58 / fr 0.54；接受率与 Token/s ρ=0.786（p=0.021）
- 成本标定：a ≈ 10 ms/prompt token，b ≈ 18 ms/output token（a/b ≈ 0.6）

论文图：

| 图 | 内容 | 生成方式 |
|---|---|---|
| `fig7.pdf` | (a) Token/s (b) Bit/s (c) s/MB 三面板独立排序 | `paper_server_analysis.py` |
| `fig8.pdf` | (a) 接受率 vs Token/s；(b) 计费指数 vs 容量指数 | 同上 |

## 4. 复现

```bash
cd <PROJECT_ROOT>/fuwuqi-date
python3 analysis/paper_server_analysis.py            # 数字 + 图（写入论文 figures/）
python3 analysis/paper_server_analysis.py --no-figures
python3 A_server_new_2026-11-08/scripts/validate_A_run.py
python3 A_server_new_2026-11-08/scripts/join_monitor.py
cat A_server_new_2026-11-08/analysis/validation.json
```

`A_server_new_2026-11-08/analysis/server_paper_crosscheck.py` 含 2026-11-07 旧 A/C/D/B 的冻结对照；
旧原始数据已按 `../../DATA_INDEX.md` 退役，该脚本第二部分（legacy）不再可复算，仅第一部分（本轮）可跑。

## 5. 数据质量注记（论文附录 B 同款）

- **上限未触发**：引擎不支持 `min_tokens/ignore_eos`，256 是上限；全部请求自然停止，最长 233 token。
- **探针**：每 15 s 一次 25-token 探针，约占每 block 1.5% 负载。`block_summary.contaminated`
  标记的 24/64 是探针引起的假阳性，不是外部污染；`validation.json` 的 `ok:true` 才是结论。
- **仪表**：`/metrics` 1 Hz，5,935 行、20 次超时（0.34%）、最大快照龄 1.46 s；硬件绝对值取 1 Hz monitor，
  请求级 prefill/decode 取 `/metrics` + 客户端账本（两者均值差 2–5%，逐 block ρ≈0.65）。
- **能耗**：GPU 功耗实测；`machine_est` = GPU 实测 + CPU 估算（30–145 W 包络）+ 45 W 基线，
  **不是墙插功耗**（约为 GPU 的 2.3×）。
- **未纳入论文的单元**：长上下文（128 token 截断 11.3%，各语种 0–31.5% 不均衡）与并发单元（实际 c=4，非设计 c=8）。

## 6. 与论文的边界

本数据是**外部效度检验**，不并入 79,810 次主数据：单模型、单量化、单卡、短上下文、c=1，
不能检验 H1 的跨模型排名一致性，也不能复现回归 R² 对比。论文位置：
`latex手稿/英文/body-en.tex` 与 `中文/body.tex` 的 `\ref{sec:server}`、附录 `\ref{app:server}`。
