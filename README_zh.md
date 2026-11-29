# 数据集中文说明

本目录是论文 **《Output Metrology: A Unified Frame of Reference for
Cross-Model, Cross-Lingual Generation Throughput》（输出计量：跨模型、跨语种
生成吞吐率的统一参照系）** 的公开数据与代码包，拟上传 Mendeley Data。

- **版本**：1.0（2026-11-25）
- **数据许可**：CC BY 4.0；其中 FLORES-200 派生提示样本仍为 CC BY-SA 4.0
- **代码许可**：MIT
- **建议引用**：见 `README.md` 第 6 节与 `CITATION.cff`

## 包含什么

| 目录 | 内容 |
|---|---|
| `data/benchmark_11.15_locked_q8_v100/` | 主实验：5 模型 × 8 语种 × 200 句 × 5 重复 × 2 实验 = 80,000 条原始 JSON；79,935 条有效；含派生表、模型汇总、质量门与锁频记录 |
| `data/server_replication_2026-11-08/` | 128B MoE 服务端复现：64 block、2,690 条有效请求、1 Hz `/metrics`、硬件/功耗/KV 监控 CSV、联表分析 |
| `data/flores200_samples/` | 200 条八语对齐的 FLORES-200 提示样本 |
| `data/figures/` | 论文图（PDF/PNG） |
| `code/benchmark/` | 基准运行、指标计算、统计与绘图代码 |
| `code/server_analysis/` | 服务端论文级复算脚本 |

主实验硬件：Tesla V100-SXM2-16GB（单卡）、Xeon E5-2699 v3、64 GB RAM、
Windows 11、Ollama 0.23.0；SM 1530 MHz、显存 877 MHz 全程锁频。解码参数为
temperature 0、top_p 1、top_k 1、seed 42、ctx 4096。

- **实验 A**：固定 token 预算（`num_predict` 1024；thinking 模型 4096）。
- **实验 B**：固定语义长度（要求约 256 字符），token 数随分词器变化。

## 快速复算

```bash
# 主实验派生表
cd code/benchmark
python3 -m scripts.calculate_metrics \
  --runs-dir ../../data/benchmark_11.15_locked_q8_v100
python3 -m scripts.analyze_results \
  --runs-dir ../../data/benchmark_11.15_locked_q8_v100

# 服务端论文数字与图
cd ../..
python3 code/server_analysis/paper_server_analysis.py --no-figures
```

派生表已经包含在数据目录中，上述命令用于验证而非首次生成。

## 脱敏说明

公开副本只做了**精确字符串替换**，没有改动任何数值、时间戳、提示、生成文本
或统计字段：

- Windows 用户名/用户目录 → `<WINDOWS_USER_PROFILE>`
- 本地模型盘路径 → `<OLLAMA_MODELS>`
- 私有项目根目录与复现目录 → `<PROJECT_ROOT>` / `<REPRO_ROOT>`
- Linux 本地路径 → `<HOME>`
- 私有服务端域名 → `<SERVER_HOST>`

完整替换清单、出现次数和验证步骤见 `DESENSITIZATION_LOG.md`。数据中未发现
API key、密码、邮箱或身份证件信息。

## 完整性校验

```bash
sha256sum -c manifest_sha256.txt
```

## 上传 Mendeley Data 时

`MENDELEY_METADATA.md` 已给出可直接粘贴的：

- 推荐标题（及两个备选）
- 长/短两版数据集摘要
- 关键词、学科分类、资源类型
- 论文关联信息与 Data Availability Statement 模板

上传前请补全作者、单位、ORCID 和 DOI。
