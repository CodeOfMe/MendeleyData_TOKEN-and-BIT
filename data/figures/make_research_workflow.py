#!/usr/bin/env python3
"""Generate a top-journal-style research workflow figure (SVG + 300dpi PNG + PDF).

Study: Token/s vs UTF-8 Bit/s cross-model, cross-lingual throughput benchmark.
Output: research_workflow.{svg,png,pdf} in this directory.
"""
import html
from pathlib import Path

import cairosvg

OUT = Path(__file__).resolve().parent

# ---------------------------------------------------------------- geometry
W, H = 2240, 1420
MARGIN = 60
ROW1_Y, ROW1_H = 70, 880
PANEL_W, GAP = 392, 40
BANNER_Y, BANNER_H = 1060, 292
FONT = "Noto Sans CJK SC"

# ---------------------------------------------------------------- palette
INK = "#1F2430"
BODY = "#333A45"
MUTED = "#6B7280"
PANEL_BORDER = "#D4D7DC"
HEADER_FILL = "#EFF1F4"
BOX_FILL = "#F7F8FA"
BOX_BORDER = "#D9DDE2"
ACCENT = "#0F6E56"
ACCENT_FILL = "#E7F4EF"
ACCENT_BORDER = "#8FC3B1"
ACCENT_TEXT = "#0A4636"
ARROW = "#5B6470"


def est_w(s: str, size: float) -> float:
    w = 0.0
    for ch in s:
        o = ord(ch)
        if o >= 0x2E80 or ch in "·—":
            w += size
        elif ch == " " or ch == "\u00a0":
            w += size * 0.30
        elif ch.isalnum() or ch in "_/%":
            w += size * 0.56
        else:
            w += size * 0.36
    return w


def _tokenize(s: str) -> list[str]:
    """Split into breakable tokens: CJK chars/punct are individual tokens,
    ASCII word runs (incl. - _ / . : = digits) stay unbreakable."""
    tokens = []
    buf = ""
    for ch in s:
        o = ord(ch)
        is_ascii_word = (ch.isascii() and (ch.isalnum() or ch in "-_./':=+×")) or ch == "\u00a0"
        if ch == " ":
            if buf:
                tokens.append(buf)
                buf = ""
            tokens.append(" ")
        elif is_ascii_word:
            buf += ch
        else:
            if buf:
                tokens.append(buf)
                buf = ""
            tokens.append(ch)
    if buf:
        tokens.append(buf)
    return tokens


NO_START = set("，。、；：？！）》】」』…—·/%")
NO_END = set("（《【「『")


def wrap(text: str, size: float, max_w: float) -> list[str]:
    lines = []
    for para in text.split("\n"):
        cur = ""
        for tok in _tokenize(para):
            if tok == " " and not cur:
                continue
            if tok in NO_START:
                cur += tok
                continue
            if est_w(cur + tok, size) > max_w and cur.strip():
                cur = cur.rstrip()
                if cur and cur[-1] in NO_END:
                    lines.append(cur[:-1])
                    cur = cur[-1] + ("" if tok == " " else tok)
                else:
                    lines.append(cur)
                    cur = "" if tok == " " else tok
                while est_w(cur, size) > max_w and len(cur) > 1:
                    cut = len(cur) - 1
                    while cut > 1 and est_w(cur[:cut], size) > max_w:
                        cut -= 1
                    lines.append(cur[:cut])
                    cur = cur[cut:]
            else:
                cur += tok
        if cur.strip():
            lines.append(cur.rstrip())
    return lines


def esc(s: str) -> str:
    return html.escape(s, quote=False)


svg: list[str] = []


def rect(x, y, w, h, rx, fill, stroke, sw=1.5):
    svg.append(
        f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" '
        f'fill="{fill}" stroke="{stroke}" stroke-width="{sw}"/>'
    )


def text(x, y, s, size, fill, weight="normal", anchor="start", style=""):
    st = f' font-style="{style}"' if style else ""
    svg.append(
        f'<text x="{x}" y="{y}" font-family="{FONT}" font-size="{size}" '
        f'fill="{fill}" font-weight="{weight}" text-anchor="{anchor}"{st}>{esc(s)}</text>'
    )


def arrow_h(x1, x2, y):
    svg.append(
        f'<line x1="{x1}" y1="{y}" x2="{x2 - 10}" y2="{y}" '
        f'stroke="{ARROW}" stroke-width="2.5"/>'
    )
    svg.append(
        f'<polygon points="{x2 - 12},{y - 7} {x2},{y} {x2 - 12},{y + 7}" fill="{ARROW}"/>'
    )


def arrow_v(x, y1, y2):
    svg.append(
        f'<line x1="{x}" y1="{y1}" x2="{x}" y2="{y2 - 10}" '
        f'stroke="{ARROW}" stroke-width="2.5"/>'
    )
    svg.append(
        f'<polygon points="{x - 7},{y2 - 12} {x},{y2} {x + 7},{y2 - 12}" fill="{ARROW}"/>'
    )


def content_box(x, y, w, label, body, accent=False, label_size=22, body_size=22):
    pad_x, pad_t, pad_b = 18, 15, 15
    label_h = 30 if label else 0
    lines = wrap(body, body_size, w - 2 * pad_x - 6)
    h = pad_t + label_h + len(lines) * 33 + pad_b
    if accent:
        rect(x, y, w, h, 8, ACCENT_FILL, ACCENT_BORDER, 1.5)
        lab_c, body_c = ACCENT_TEXT, ACCENT_TEXT
    else:
        rect(x, y, w, h, 8, BOX_FILL, BOX_BORDER, 1.5)
        lab_c, body_c = INK, BODY
    ty = y + pad_t
    if label:
        text(x + pad_x, ty + 17, label, label_size, lab_c, "bold")
        ty += label_h
    for ln in lines:
        text(x + pad_x, ty + 16, ln, body_size, body_c)
        ty += 33
    return h


def formula_box(x, y, w, formula):
    h = 62
    rect(x, y, w, h, 8, ACCENT_FILL, ACCENT_BORDER, 1.5)
    text(x + w / 2, y + 40, formula, 25, ACCENT_TEXT, "bold", anchor="middle")
    return h


# ---------------------------------------------------------------- content
stages = [
    {
        "num": "1", "cn": "研究设计", "en": "Study design",
        "boxes": [
            ("平行语料", "FLORES-200 devtest（1012 句，CC-BY-SA-4.0）；seed = 42 乱序后取 200 句（s0000–s0199，保留原始行号）", False),
            ("8 语种 × 3 类文字系统", "拉丁 eng / spa / deu / fra（1 B/字符）· 西里尔 rus（2 B）· 汉字系 zho / jpn / kor（3 B）", False),
            ("5 个开源模型（350M–1B，Q8_0）", "granite4 · lfm2.5 · qwen3-q8 · qwen3.5 · llama3.2，覆盖 5 种 BPE 分词器", False),
            ("研究假设 H1–H4", "排名一致性 · 语言效应 · 分词器归因 · 载荷贴近度", True),
        ],
    },
    {
        "num": "2", "cn": "提示范式", "en": "Prompt paradigms",
        "boxes": [
            ("实验 A · 固定 token 预算", "num_predict = 1024，不指定文本长度；字符与字节数随分词器自由变化", True),
            ("实验 B · 固定语义长度", "目标 ≈ 256 字符（软约束），1024 token 上限截断；token 数随分词器自由变化", True),
            ("共同约束", "续写任务、不要求格式、/no_think 抑制思维链；8 语种母语化模板", False),
            ("模板示例", "英：\"Please continue the following sentence…\" ｜ 中：\"请用中文继续下面这句话…\"", False),
        ],
    },
    {
        "num": "3", "cn": "受控执行", "en": "Controlled execution",
        "boxes": [
            ("确定性解码", "temperature = 0 · top_k = 1 · top_p = 1 · seed = 42 · num_ctx = 4096", False),
            ("编排约束", "单进程锁，同一时刻仅加载 1 个模型；按参数量升序；全部模型先 A 后 B", False),
            ("重复设计", "每（模型 × 语言 × 样本）预热 1 次（弃用）＋ 正式重复 5 次", False),
            ("逐次遥测", "调用前后 nvidia-smi / psutil / /proc 快照 ＋ HTTP 级时间戳", False),
            ("设计规模", "5 × 8 × 200 × 5 × 2 = 80 000 次；有效运行 79 835 次", True),
        ],
    },
    {
        "num": "4", "cn": "指标计算", "en": "Metric computation",
        "boxes": [
            ("原始记录（JSON）", "生成 token 数 N_tok · 生成耗时 t（eval_duration）· UTF-8 字节数 B", False),
            ("FORMULA", "Token/s = N_tok / t", False),
            ("FORMULA", "Bit/s = 8 × B / t", False),
            ("分歧携带量", "Bytes/Token = B / N_tok，其离散度决定两指标排序分离程度", False),
            ("质量控制", "恒等式 Bit/s = Token/s × Bits/Token 校验通过；单元完整率 80/80", True),
        ],
    },
    {
        "num": "5", "cn": "统计推断", "en": "Statistical inference",
        "boxes": [
            ("分析单元", "模型 × 语言 × 实验（n = 80）；单元均值与单次运行双层口径", False),
            ("排名一致性（H1）", "Spearman ρ · Kendall τ；显著翻转 = 位次差 ≥ 2", False),
            ("指标关系（H3）", "OLS 回归 R²；残差归因于 Bytes/Token", False),
            ("方差结构（H2）", "双因素 ANOVA（模型 × 语言）η²/偏 η²；两两比较 Cohen's d（α = 0.05）", False),
        ],
    },
]

conclusions = [
    ("总体一致", "80 单元 Spearman ρ = 0.923（P < 0.001）；位次差 ≥ 2 的显著排名翻转 0 例", False),
    ("语言分歧", "中位 Bit/s 的语言极差达 81.9%，而 Token/s 几乎无语言间差异——真实载荷差异被掩盖", False),
    ("分歧归因", "Bit/s 对 Token/s 回归的残差由 Bytes/Token 携带：文字编码宽度 × 分词器切分粒度", False),
    ("报告建议", "跨模型、跨语种吞吐评测应联合报告 Token/s、UTF-8 Bit/s 与 Bytes/Token", True),
]

FOOTNOTE = (
    "注：全部实验在同一硬件与软件环境（RTX 4060 Laptop GPU 8 GB · Ollama 0.23.0 · CUDA 13.2）内完成，"
    "绝对速率仅可在同环境内比较；B 阶段受显存时钟切换影响的 2 个模型不参与跨模型绝对排名。"
)

# ---------------------------------------------------------------- render
svg.append(
    f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" '
    f'viewBox="0 0 {W} {H}">'
)
svg.append(f'<rect width="{W}" height="{H}" fill="#FFFFFF"/>')

panel_xs = [MARGIN + i * (PANEL_W + GAP) for i in range(5)]
HEADER_H = 82

for (stage, px) in zip(stages, panel_xs):
    # panel container + header strip
    rect(px, ROW1_Y, PANEL_W, ROW1_H, 10, "#FFFFFF", PANEL_BORDER, 1.5)
    svg.append(
        f'<path d="M {px} {ROW1_Y + 10} Q {px} {ROW1_Y} {px + 10} {ROW1_Y} '
        f'L {px + PANEL_W - 10} {ROW1_Y} Q {px + PANEL_W} {ROW1_Y} {px + PANEL_W} {ROW1_Y + 10} '
        f'L {px + PANEL_W} {ROW1_Y + HEADER_H} L {px} {ROW1_Y + HEADER_H} Z" '
        f'fill="{HEADER_FILL}" stroke="none"/>'
    )
    svg.append(
        f'<line x1="{px}" y1="{ROW1_Y + HEADER_H}" x2="{px + PANEL_W}" '
        f'y2="{ROW1_Y + HEADER_H}" stroke="{PANEL_BORDER}" stroke-width="1.5"/>'
    )
    # number chip
    rect(px + 18, ROW1_Y + 20, 42, 42, 8, ACCENT, "none", 0)
    text(px + 39, ROW1_Y + 50, stage["num"], 26, "#FFFFFF", "bold", anchor="middle")
    text(px + 74, ROW1_Y + 44, stage["cn"], 28, INK, "bold")
    text(px + 74, ROW1_Y + 70, stage["en"], 18, MUTED)

    # measure boxes, then center the stack vertically
    bx, bw = px + 16, PANEL_W - 32
    heights = []
    for label, bodytext, accent in stage["boxes"]:
        if label == "FORMULA":
            heights.append(62)
        else:
            n = len(wrap(bodytext, 22, bw - 36 - 6))
            heights.append(15 + (30 if label else 0) + n * 33 + 15)
    gap_y = 14
    total = sum(heights) + gap_y * (len(heights) - 1)
    avail = ROW1_H - HEADER_H - 20
    y = ROW1_Y + HEADER_H + 10 + max(12, (avail - total) / 2)
    for (label, bodytext, accent), bh in zip(stage["boxes"], heights):
        if label == "FORMULA":
            formula_box(bx, y, bw, bodytext)
        else:
            content_box(bx, y, bw, label, bodytext, accent)
        y += bh + gap_y

# horizontal arrows between panels (mid-height of row 1)
arrow_y = ROW1_Y + ROW1_H / 2
for i in range(4):
    arrow_h(panel_xs[i] + PANEL_W + 6, panel_xs[i + 1] - 6, arrow_y)

# vertical arrow: stage 5 -> conclusions banner
arrow_v(panel_xs[4] + PANEL_W / 2, ROW1_Y + ROW1_H + 6, BANNER_Y - 4)

# ---------------------------------------------------------------- banner
bx0, bw0 = MARGIN, W - 2 * MARGIN
rect(bx0, BANNER_Y, bw0, BANNER_H, 10, "#FFFFFF", PANEL_BORDER, 1.5)
svg.append(
    f'<path d="M {bx0} {BANNER_Y + 10} Q {bx0} {BANNER_Y} {bx0 + 10} {BANNER_Y} '
    f'L {bx0 + bw0 - 10} {BANNER_Y} Q {bx0 + bw0} {BANNER_Y} {bx0 + bw0} {BANNER_Y + 10} '
    f'L {bx0 + bw0} {BANNER_Y + 60} L {bx0} {BANNER_Y + 60} Z" '
    f'fill="{HEADER_FILL}" stroke="none"/>'
)
svg.append(
    f'<line x1="{bx0}" y1="{BANNER_Y + 60}" x2="{bx0 + bw0}" y2="{BANNER_Y + 60}" '
    f'stroke="{PANEL_BORDER}" stroke-width="1.5"/>'
)
rect(bx0 + 18, BANNER_Y + 9, 42, 42, 8, ACCENT, "none", 0)
text(bx0 + 39, BANNER_Y + 39, "6", 26, "#FFFFFF", "bold", anchor="middle")
text(bx0 + 74, BANNER_Y + 42, "结论与建议", 28, INK, "bold")
text(bx0 + 226, BANNER_Y + 42, "Conclusions & recommendations", 18, MUTED)

chip_gap = 24
chip_w = (bw0 - 32 - 3 * chip_gap) / 4
chip_y = BANNER_Y + 76
chip_h = BANNER_H - 76 - 18
for i, (label, bodytext, accent) in enumerate(conclusions):
    cx = bx0 + 16 + i * (chip_w + chip_gap)
    if accent:
        rect(cx, chip_y, chip_w, chip_h, 8, ACCENT_FILL, ACCENT_BORDER, 1.5)
        lab_c, body_c = ACCENT_TEXT, ACCENT_TEXT
    else:
        rect(cx, chip_y, chip_w, chip_h, 8, BOX_FILL, BOX_BORDER, 1.5)
        lab_c, body_c = INK, BODY
    text(cx + 18, chip_y + 40, label, 23, lab_c, "bold")
    ty = chip_y + 72
    for ln in wrap(bodytext, 22, chip_w - 36 - 6):
        text(cx + 18, ty, ln, 22, body_c)
        ty += 33

# footnote
text(MARGIN, H - 28, FOOTNOTE, 19, MUTED)

svg.append("</svg>")

# ---------------------------------------------------------------- export
svg_path = OUT / "research_workflow.svg"
png_path = OUT / "research_workflow.png"
pdf_path = OUT / "research_workflow.pdf"

svg_path.write_text("\n".join(svg), encoding="utf-8")
cairosvg.svg2png(url=str(svg_path), write_to=str(png_path), output_width=W, output_height=H)
cairosvg.svg2pdf(url=str(svg_path), write_to=str(pdf_path))
print(f"OK: {svg_path}\nOK: {png_path}\nOK: {pdf_path}")
