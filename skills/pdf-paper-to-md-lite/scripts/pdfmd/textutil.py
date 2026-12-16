"""文本清理、断行合并、页眉页脚与模板化文字的判定规则。"""
from __future__ import annotations

import re

from .models import Line

# ---------------------------------------------------------------------------
# 字符规范化
# ---------------------------------------------------------------------------

LIGATURES = {
    "ﬀ": "ff",
    "ﬁ": "fi",
    "ﬂ": "fl",
    "ﬃ": "ffi",
    "ﬄ": "ffl",
    "ﬅ": "st",
    "ﬆ": "st",
}

_CTRL_MAP = {"\x01": "©", "\x02": "®", "\x00": "", "\x0b": " ", "\x0c": " "}


def clean_text(text: str) -> str:
    """清理单个字符串：连字、控制符、不换行空格、多余空白。"""
    if not text:
        return ""
    out = []
    for ch in text:
        if ch in LIGATURES:
            out.append(LIGATURES[ch])
        elif ch == " ":
            out.append(" ")
        elif ch == "­":
            continue
        elif ch in ("‐", "‑"):
            out.append("-")
        elif ch in _CTRL_MAP:
            out.append(_CTRL_MAP[ch])
        elif ord(ch) < 32:
            out.append(" ")
        elif ch == "​" or ch == "﻿":
            continue
        else:
            out.append(ch)
    s = "".join(out)
    s = re.sub(r"[ \t]+", " ", s)
    return s.strip()


def is_han(ch: str) -> bool:
    """是否为汉字（含扩展区、兼容区）。"""
    if not ch:
        return False
    o = ord(ch)
    return (
        0x4E00 <= o <= 0x9FFF
        or 0x3400 <= o <= 0x4DBF
        or 0xF900 <= o <= 0xFAFF
        or 0x20000 <= o <= 0x2FA1F
    )


def is_cjk_punct(ch: str) -> bool:
    if not ch:
        return False
    o = ord(ch)
    return (
        0x3000 <= o <= 0x303F
        or 0xFF01 <= o <= 0xFF0F
        or 0xFF1A <= o <= 0xFF20
        or 0xFF3B <= o <= 0xFF40
        or 0xFF5B <= o <= 0xFF65
    )


def is_cjk(ch: str) -> bool:
    return is_han(ch) or is_cjk_punct(ch)


_NO_SPACE_BEFORE = set(")]},.;:!?%‰°'\"”’」』】》")
_NO_SPACE_AFTER = set("([{/“‘「『【《")


def join_line_text(prev: str, nxt: str) -> str:
    """把两行合并为一个段落。处理行尾连字符、中英文间距。"""
    if not prev:
        return nxt
    if not nxt:
        return prev
    # 软连字符
    if prev.endswith("­"):
        return prev[:-1] + nxt
    # 行尾连字符："ur-" + "ban" -> "urban"；"2022-" + "2023" -> "2022-2023"
    if prev.endswith("-") and nxt[0].isalnum():
        if len(prev) >= 2 and prev[-2].isalpha():
            return prev[:-1] + nxt
        return prev + nxt
    a, b = prev[-1], nxt[0]
    if is_cjk(a) and is_cjk(b):
        return prev + nxt
    if is_cjk(a) or is_cjk(b):
        # 中文与拉丁字母/数字相邻时保留一个空格，标点则不加
        if b in _NO_SPACE_BEFORE or a in _NO_SPACE_AFTER:
            return prev + nxt
        if is_cjk(a) and b.isascii() and not b.isalnum():
            return prev + nxt
        if a.isascii() and not a.isalnum() and is_cjk(b) and a not in _NO_SPACE_AFTER:
            return prev + nxt
        return prev + " " + nxt
    if b in _NO_SPACE_BEFORE or a in _NO_SPACE_AFTER:
        return prev + nxt
    return prev + " " + nxt


def join_lines(lines: list[Line]) -> str:
    text = ""
    for ln in lines:
        t = clean_text(ln.text)
        if not t:
            continue
        text = join_line_text(text, t) if text else t
    return text


# ---------------------------------------------------------------------------
# 页眉页脚 / 页码
# ---------------------------------------------------------------------------

_PAGE_NUM_RE = re.compile(
    r"^(?:page\s*)?[-–—]?\s*(?:\d{1,4}|[ivxlcdm]{1,7})\s*[-–—]?$",
    re.IGNORECASE,
)
_PAGE_OF_RE = re.compile(r"^page\s+\d+\s*(?:of|/)\s*\d+$", re.IGNORECASE)
_FRACTION_RE = re.compile(r"^\d{1,4}\s*/\s*\d{1,4}$")


def is_page_number(text: str) -> bool:
    t = clean_text(text)
    if not t or len(t) > 24:
        return False
    return bool(_PAGE_NUM_RE.match(t) or _PAGE_OF_RE.match(t) or _FRACTION_RE.match(t))


def repeat_signature(text: str) -> str:
    """把数字归一化后用于跨页重复检测。"""
    t = clean_text(text).lower()
    t = re.sub(r"\d+", "#", t)
    t = re.sub(r"[^0-9a-z一-鿿#]+", "", t)
    return t


# 页眉页脚区域（相对页面高度）
TOP_ZONE = 0.11  # 跨页重复检测的页眉范围
TOP_HARD_ZONE = 0.075  # 仅凭“小字号 + 位于顶部”就丢弃的硬边界（避开图顶部的面板编号）
BOTTOM_ZONE = 0.925  # 跨页重复检测的页脚范围（部分期刊页脚在 93% 左右）
BOTTOM_HARD_ZONE = 0.940  # 仅凭“小字号 + 位于底部”就丢弃的硬边界（避免误删底部参考文献）


def in_margin(bbox, page_height: float) -> bool:
    cy = (bbox[1] + bbox[3]) / 2.0
    return cy <= page_height * TOP_ZONE or cy >= page_height * BOTTOM_ZONE


def in_hard_margin(bbox, page_height: float) -> bool:
    cy = (bbox[1] + bbox[3]) / 2.0
    return cy <= page_height * TOP_HARD_ZONE or cy >= page_height * BOTTOM_HARD_ZONE


# ---------------------------------------------------------------------------
# 模板化 / 出版商标识文字
# ---------------------------------------------------------------------------

WATERMARK_PHRASES = (
    "corrected proof",
    "uncorrected proof",
    "article in press",
    "accepted manuscript",
    "author manuscript",
    "preprint",
    "draft",
    "for review only",
    "confidential",
)

_BOILERPLATE_PATTERNS = [
    r"^[^\w\s]{0,4}\s*check for updates?$",
    r"^(?:received|accepted|published online|published|available online|revised|online)\s*[:\d].{0,90}$",
    r"^https?://(?:dx\.)?doi\.org/\S+$",
    r"^doi\s*:?\s*10\.\d{4,9}/\S+$",
    r"^www\.\S+$",
    r"^©\s*\d{4}.*$",
    r"^copyright\s+©?\s*\d{4}.*$",
    r"^all rights reserved\.?$",
    r"^contents lists available\b.*$",
    r"^journal homepage\b.*$",
    r"^science\s*direct$",
    r"^elsevier\b.{0,40}$",
    r"^this is an open access article\b.*$",
    r"^creative commons\b.*$",
    r"^crossmark$",
    r"^download(?:ed)? (?:from|by)\b.*$",
    r"^[∗*\s]*corresponding author(?:\s+at)?\s*[.:].*$",
    r"^e-?mail address(?:es)?\s*:.*$",
    r"^\d{4}-\d{3}[\dXx]\s*/\s*©.*$",
    r"^note:\s*low-resolution images\b.*$",
    r"^preprint\.?\s+doi\b.*$",
    r"^.{0,80}\bpublished online\b(?:\s*(?:xxx|\d|https?://|doi)).{0,70}$",
    r"^\(?https?://(?:www\.)?creativecommons\.org\S*\)?$",
    r"^[a-z]{2,12}\.\d{4}\.\d{4,}$",
    r"^.{3,90}\b(?:19|20)\d{2};\s*\d+\s*:\s*[A-Za-z]?\d+$",
    r"^\d{1,2}\s+(?:The )?authors? contributed equally\b.*$",
]
_BOILERPLATE_RES = [re.compile(p, re.IGNORECASE) for p in _BOILERPLATE_PATTERNS]


def is_boilerplate(text: str) -> bool:
    t = clean_text(text)
    if not t or len(t) > 160:
        return False
    return any(r.match(t) for r in _BOILERPLATE_RES)


def is_watermark_phrase(text: str) -> bool:
    t = clean_text(text).lower().strip(" .:-")
    return t in WATERMARK_PHRASES


MARGIN_LABELS = {
    "article",
    "articles",
    "letter",
    "letters",
    "review",
    "reviews",
    "research article",
    "original article",
    "original research",
    "brief communication",
    "open access",
    "research",
    "opinion",
    "perspective",
    "comment",
    "correspondence",
    "editorial",
    "short communication",
    "communication",
    "report",
    "case report",
    "protocol",
    "preprint",
    "论文",
    "研究论文",
    "综述",
    "短通讯",
    "研究简报",
}


def is_margin_label(text: str) -> bool:
    t = clean_text(text).lower().strip(" .:：|")
    return t in MARGIN_LABELS


# ---------------------------------------------------------------------------
# 标题 / 章节 / 图表标题 / 列表 / 公式
# ---------------------------------------------------------------------------

_NUMBERED_HEADING_RE = re.compile(r"^(\d{1,2}(?:\.\d{1,2}){0,3})\.?\s+(\S.*)$")

KNOWN_SECTIONS = {
    "abstract",
    "summary",
    "introduction",
    "background",
    "methods",
    "method",
    "materials and methods",
    "methods and materials",
    "methodology",
    "results",
    "results and discussion",
    "discussion",
    "conclusions",
    "conclusion",
    "conclusions and perspectives",
    "references",
    "reference",
    "bibliography",
    "acknowledgements",
    "acknowledgments",
    "acknowledgement",
    "acknowledgment",
    "appendix",
    "appendices",
    "supplementary information",
    "supplementary material",
    "supplementary materials",
    "data availability",
    "code availability",
    "author contributions",
    "funding",
    "conflict of interest",
    "conflicts of interest",
    "declaration of competing interest",
    "research in context",
    "keywords",
    "key words",
    "摘要",
    "关键词",
    "关键字",
    "引言",
    "前言",
    "绪论",
    "背景",
    "方法",
    "研究方法",
    "材料与方法",
    "结果",
    "结果与分析",
    "讨论",
    "结论",
    "结论与展望",
    "参考文献",
    "致谢",
    "附录",
    "基金项目",
}

REFERENCE_SECTIONS = {"references", "reference", "bibliography", "参考文献"}

_CAPTION_RE = re.compile(
    r"^(?:fig(?:ure)?s?\.?|table|tab\.?|box|scheme|plate|chart|图|表|附图|附表)\s*"
    r"[A-Za-z]?\d+[A-Za-z]?(?:\s*[.\-–—:：、|]\s*|\s*$)",
    re.IGNORECASE,
)
_EXT_CAPTION_RE = re.compile(r"^(?:extended\s+data|supplementary)\s+(?:fig(?:ure)?|table)\.?\s*\w*\d+", re.IGNORECASE)
_CN_CAPTION_RE = re.compile(r"^(?:图|表|附图|附表)\s*[A-Za-z]?\d+[A-Za-z]?(?:\s|$|[.:：、])")

_BULLET_RE = re.compile(r"^(?:[•●○■□▪▫◆◇➢➤✓✔·]|[-*–—]\s+|\(?[a-z0-9]{1,3}[.)]\s+)\S")


def is_caption(text: str) -> bool:
    t = clean_text(text)
    if len(t) > 700:
        return False
    return bool(_CAPTION_RE.match(t) or _EXT_CAPTION_RE.match(t) or _CN_CAPTION_RE.match(t))


def caption_kind(text: str) -> str:
    """返回 'figure' / 'table' / ''。"""
    t = clean_text(text).lower()
    if re.match(r"^(?:fig(?:ure)?s?\.?|图|extended\s+data\s+fig)", t):
        return "figure"
    if re.match(r"^(?:table|tab\.?|表|extended\s+data\s+table)", t):
        return "table"
    return ""


def is_bullet_paragraph(text: str) -> bool:
    t = clean_text(text)
    return len(t) < 1200 and bool(_BULLET_RE.match(t))


def numbered_heading(text: str) -> tuple[int, str] | None:
    """匹配 "1 Introduction" / "2.1. Framework" 一类编号标题。返回 (层级, 标题正文)。"""
    t = clean_text(text)
    if not t or len(t) > 140:
        return None
    m = _NUMBERED_HEADING_RE.match(t)
    if not m:
        return None
    rest = m.group(2).strip()
    if not rest or len(rest) < 2 or len(rest) > 120:
        return None
    # 不能像数据/年份/引用："2020 was ..." 或 "1.5 °C increase"
    if re.match(r"^(?:was|were|is|are|has|have|had|shows?|compared|times|°|%|per\b|million|billion)", rest, re.I):
        return None
    # 标题不应以句号/逗号/分号结尾（允许问号、感叹号、冒号）
    if rest.endswith((".", ",", ";", "，")):
        return None
    # 至少包含一个字母/汉字；不能几乎全是数字符号
    letters = sum(ch.isalpha() or is_han(ch) for ch in rest)
    if letters < 2 or letters / max(1, len(rest)) < 0.35:
        return None
    # 普通句子常含多个句点式结束；如果正文长度过长也排除
    words = rest.split()
    if len(words) > 16 and len(rest) > 90:
        return None
    depth = len(m.group(1).split("."))
    return depth, rest


def mask_equation_number(text: str) -> tuple[str, str]:
    """拆出段尾的公式编号，如 "E = mc2 (3)" -> ("E = mc2", "3")。"""
    m = re.search(r"\s*\((\d{1,3}[a-z]?)\)\s*$", text)
    if m:
        return text[: m.start()].rstrip(), m.group(1)
    return text, ""


_MATH_CHARS = set("=≈≠≤≥±×÷∑∏∫√∞∂∆∇→←↔∈∉⊂⊃∪∩αβγδεζηθικλμνξπρστυφχψωΓΔΘΛΞΠΣΦΨΩ")


def looks_like_formula(text: str) -> bool:
    """轻量启发式：判断段落是否疑似独立公式（用于质量报告提示）。"""
    t = clean_text(text)
    body, eq_no = mask_equation_number(t)
    if not body or len(t) > 220:
        return False
    letters = sum(ch.isalpha() for ch in body)
    words = [w for w in re.findall(r"[A-Za-z]{2,}", body)]
    math_n = sum(1 for ch in body if ch in _MATH_CHARS or ch in "+-*/^_<>")
    has_eq = any(ch in body for ch in "=≈≠≤≥")
    # 含等号且自然语言单词少、符号多
    if has_eq and len(words) <= 3 and math_n >= 1:
        # 排除 "CI = 95% confidence interval" 这类正文
        if not re.search(r"\b(?:confidence interval|CI|OR|RR|HR|SD|SE)\b", body):
            tail = body[-1]
            if tail not in ".!?" or eq_no:
                return True
    # 带编号、以等号连接的短式
    if eq_no and has_eq:
        return True
    # 高数学符号密度且无自然语言句末标点
    if math_n >= 2 and letters > 0 and len(body) <= 80 and body[-1] not in ".!?,;":
        if re.search(r"[=≈≤≥±∑∫√∞∂]", body) and len(words) <= 2:
            return True
    return False


def is_ascii_word_like(text: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z][A-Za-z\-]+", text))


def normalize_inline_math_text(text: str) -> str:
    """保留公式原始字符；仅做空白整理（为后续人工/模型修订留干净的文本）。"""
    return re.sub(r"[ \t]+", " ", text).strip()
