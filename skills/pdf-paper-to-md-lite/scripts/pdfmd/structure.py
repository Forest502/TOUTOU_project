"""文档级结构处理：正文字号估计、水印/页眉页脚清理、标题与章节识别。"""
from __future__ import annotations

import re
from collections import defaultdict

from .models import ImageItem, Line, PageData, Paragraph, TableItem
from .textutil import (
    KNOWN_SECTIONS,
    REFERENCE_SECTIONS,
    caption_kind,
    clean_text,
    in_hard_margin,
    in_margin,
    is_bullet_paragraph,
    is_boilerplate,
    is_caption,
    is_margin_label,
    is_page_number,
    is_watermark_phrase,
    join_lines,
    looks_like_formula,
    mask_equation_number,
    numbered_heading,
    repeat_signature,
)


def _weighted_median(pairs: list[tuple[float, float]]) -> float:
    if not pairs:
        return 10.0
    pairs = sorted(pairs, key=lambda p: p[0])
    total = sum(w for _, w in pairs)
    if total <= 0:
        return pairs[len(pairs) // 2][0]
    acc = 0.0
    for value, weight in pairs:
        acc += weight
        if acc >= total / 2.0:
            return float(value)
    return float(pairs[-1][0])


def compute_body_size(pages: list[PageData]) -> float:
    """按字符数加权的中位字号；OCR 页面使用行框高度作为字号近似。"""
    digital: list[tuple[float, float]] = []
    ocr: list[tuple[float, float]] = []
    for pg in pages:
        for it in pg.items:
            if isinstance(it, Line) and it.text.strip():
                w = float(len(it.text.strip()))
                (ocr if it.source == "ocr" else digital).append((it.size, w))
    pairs = digital if len(digital) >= len(ocr) else ocr
    if not pairs:
        pairs = digital + ocr
    return _weighted_median(pairs)


def filter_watermarks(pages: list[PageData], body_size: float) -> int:
    """移除大号水印/校样字样。返回删除的行数。"""
    removed = 0
    for pg in pages:
        kept = []
        for it in pg.items:
            if isinstance(it, Line):
                is_ocr = it.source == "ocr"
                ratio = it.size / max(body_size, 1.0)
                limit = 3.6 if is_ocr else 2.8
                if ratio > limit:
                    removed += 1
                    continue
                if ratio > (1.55 if not is_ocr else 1.8) and is_watermark_phrase(it.text):
                    removed += 1
                    continue
            kept.append(it)
        pg.items = kept
    return removed


def strip_running_headers_footers(pages: list[PageData], body_size: float, n_pages: int) -> None:
    """去掉页眉、页脚、页码及边缘的小字号出版物信息。"""
    sig_pages: dict[str, set[int]] = defaultdict(set)
    for pg in pages:
        for it in pg.items:
            if isinstance(it, Line) and in_margin(it.bbox, pg.height):
                sig = repeat_signature(it.text)
                if len(sig) >= 3:
                    sig_pages[sig].add(pg.number)
    min_repeat = max(2, int(n_pages * 0.3 + 0.999)) if n_pages >= 2 else 10**9

    for pg in pages:
        kept: list = []
        for it in pg.items:
            if not isinstance(it, Line):
                if in_margin(it.bbox, pg.height):
                    # 页边插图（期刊 logo 等）去掉
                    continue
                kept.append(it)
                continue
            if not in_margin(it.bbox, pg.height):
                kept.append(it)
                continue
            text = it.text
            if is_page_number(text) or is_margin_label(text):
                continue
            if text.strip().lower().rstrip(".:：") in ("updates", "check for", "check for update", "check for updates"):
                continue
            sig = repeat_signature(text)
            if (
                len(sig) >= 3
                and len(sig_pages.get(sig, ())) >= min_repeat
                and it.size < body_size * 1.25
            ):
                # 页眉有时是论文短标题，不能把首页的大字号标题误当重复页眉删掉
                continue
            # 紧贴页面上下边缘的小字号行基本是页眉页脚/期刊信息
            if it.size < body_size * 0.92 and in_hard_margin(it.bbox, pg.height):
                continue
            kept.append(it)
        pg.items = kept


_BADGE_FRAGMENTS = {"updates", "check for", "check for update", "check for updates"}


def filter_boilerplate_lines(pages: list[PageData]) -> None:
    for pg in pages:
        kept = []
        for it in pg.items:
            if isinstance(it, Line):
                low = it.text.strip().lower().rstrip(".:：")
                if is_boilerplate(it.text):
                    continue
                # "Check for updates" 小徽章被 OCR 拆成两行时的残片
                if low in _BADGE_FRAGMENTS and it.size < 13.0:
                    continue
            kept.append(it)
        pg.items = kept


def order_pages(pages: list[PageData]) -> None:
    """对每页做 XY-cut 排序。"""
    from .layout import xy_cut

    for pg in pages:
        pg.leaves = xy_cut(pg.items, pg.width, pg.height)


def make_units(pages: list[PageData], ocr_med_height: float, ocr_med_step: float) -> None:
    from .layout import build_units

    for pg in pages:
        pg.units = build_units(pg.leaves, pg.number, ocr_med_height, ocr_med_step)


# ---------------------------------------------------------------------------
# 首页标题 / 刊头清理
# ---------------------------------------------------------------------------

def _title_score_parts(size: float, n_lines: int, text_len: int) -> float:
    size = max(size, 1.0)
    return size * (1.0 + 0.12 * max(0, n_lines - 1)) * (1.0 + min(text_len, 100) / 200.0)


_AUTHOR_SUPERSCRIPT_RE = re.compile(r"\b[a-z](?:,[a-z]){1,3}\b")
_AUTHOR_SYMBOL_RE = re.compile(r"(?:^|[\s,])(?:\*|†|‡|§|¶)(?:[\s,]|$)")
_ORCID_RE = re.compile(r"\biD\b")
_SUPER_INITIAL_RE = re.compile(r"\b[a-z]{1,2},\s+[A-Z]\b")


def _looks_like_author_block(text: str) -> bool:
    """OCR 把上标/图标也算进行高，作者行字号可能反超标题。用姓名块特征做惩罚。"""
    t = clean_text(text)
    if len(t) < 15:
        return False
    signals = 0
    if _AUTHOR_SUPERSCRIPT_RE.search(t):
        signals += 1
    if _AUTHOR_SYMBOL_RE.search(t):
        signals += 1
    if _ORCID_RE.search(t):
        signals += 1
    if _SUPER_INITIAL_RE.search(t):
        signals += 1
    if t.endswith(","):
        signals += 1
    if t.count(",") >= 3:
        chunks = [c.strip() for c in t.split(",") if c.strip()]
        short = sum(1 for c in chunks if 1 <= len(c.split()) <= 4)
        if chunks and short / len(chunks) >= 0.6:
            signals += 1
    return signals >= 2


def _title_continuation_indices(pg: PageData, idx: int, base_size: float, body_size: float) -> list[int]:
    """返回紧跟在候选标题后、字号仍属标题级别且竖直相邻的续行段落索引。"""
    units = pg.units
    cont: list[int] = []
    j = idx + 1
    while j < len(units):
        nxt = units[j]
        if not isinstance(nxt, Paragraph) or nxt.kind in ("caption", "title", "skip", "list"):
            break
        if nxt.size < max(base_size * 0.72, body_size * 1.25):
            break
        prev_bottom = units[cont[-1]].y1 if cont else units[idx].y1  # type: ignore[union-attr]
        gap = nxt.y0 - prev_bottom
        # 标题换行行距很紧；作者行/副标题与标题之间通常有明显间隔
        if gap > max(4.5, 0.35 * max(base_size, 1.0)):
            break
        if (nxt.x1 - nxt.x0) < 0.10 * pg.width:
            break
        cont.append(j)
        j += 1
    return cont


def extract_title(pages: list[PageData], body_size: float) -> str:
    """在首页定位论文标题，删除其前面的刊头/栏目标签/logo。返回标题文本。"""
    if not pages:
        return ""
    pg = pages[0]
    # 只在正文首屏范围内找；评分时把 OCR 拆成多段的大字号标题续行合并计算
    best_idx = -1
    best_cont: list[int] = []
    best_score = -1.0
    checked = 0
    for idx, u in enumerate(pg.units):
        if not isinstance(u, Paragraph):
            continue
        checked += 1
        if checked > 16 and best_idx >= 0:
            break
        text = u.text.strip()
        if not text or len(text) < 8 or u.kind in ("caption", "list"):
            continue
        if is_caption(text) or is_boilerplate(text):
            continue
        if u.n_lines > 6 or len(text) > 350:
            continue
        if u.y0 > pg.height * 0.62:
            continue
        cont = _title_continuation_indices(pg, idx, u.size, body_size)
        n_lines = u.n_lines + sum(pg.units[k].n_lines for k in cont if isinstance(pg.units[k], Paragraph))
        text_len = len(text) + sum(len(pg.units[k].text) + 1 for k in cont if isinstance(pg.units[k], Paragraph))
        sc = _title_score_parts(u.size, n_lines, text_len)
        eff_text = text + " " + " ".join(pg.units[k].text for k in cont if isinstance(pg.units[k], Paragraph))
        if _looks_like_author_block(eff_text):
            sc *= 0.55
        if sc > best_score:
            best_score = sc
            best_idx = idx
            best_cont = cont
    if best_idx < 0:
        return ""
    cand = pg.units[best_idx]
    assert isinstance(cand, Paragraph)
    if cand.size < body_size * 1.15:
        # 首页文字没有明显大于正文的主标题，不冒险删除前面的内容
        return ""
    # 丢弃标题之前的刊头、栏目标签、logo
    pg.units = pg.units[best_idx:]
    # 合并紧随其后的大字号标题续行（OCR 有时把标题第二行拆成独立段落）
    merged_units = [pg.units[k - best_idx] for k in best_cont]
    for nxt in merged_units:
        assert isinstance(nxt, Paragraph)
        cand.lines.extend(nxt.lines)
        cand.text = join_lines(cand.lines)
        cand.bbox = (
            min(cand.x0, nxt.x0),
            min(cand.y0, nxt.y0),
            max(cand.x1, nxt.x1),
            max(cand.y1, nxt.y1),
        )
    if merged_units:
        del pg.units[1 : 1 + len(merged_units)]
    # 标题段落开头若混入了小字号栏目标签（如 OCR 把 "Article" 和标题合并），去掉
    max_size = max((ln.size for ln in cand.lines), default=cand.size)
    changed = False
    while (
        len(cand.lines) > 1
        and cand.lines[0].size < max_size * 0.72
        and len(clean_text(cand.lines[0].text)) <= 40
    ):
        cand.lines.pop(0)
        changed = True
    title = join_lines(cand.lines) if changed else clean_text(cand.text)
    cand.text = title
    cand.size = max_size
    cand.kind = "title"
    cand.level = 1
    return title


# ---------------------------------------------------------------------------
# 章节标题 / 图表标题 / 公式计数
# ---------------------------------------------------------------------------

def _section_key(text: str) -> str:
    t = clean_text(text).lower()
    t = re.sub(r"^\d+(?:\.\d+)*\.?\s+", "", t)
    t = re.sub(r"^[ivxlc]{1,6}\.\s*", "", t)
    t = t.strip(" .:：-–—")
    t = re.sub(r"\s+", " ", t)
    return t


def _ends_like_sentence(text: str) -> bool:
    t = text.rstrip("）)】]」』”\"'")
    return t.endswith((".", ",", ";", "，", "；", "。"))


def _mostly_letters(text: str) -> bool:
    n = len(text)
    if n == 0:
        return False
    letters = sum(1 for ch in text if ch.isalpha())
    return letters / n >= 0.5


def _looks_like_unnumbered_heading(p: Paragraph) -> bool:
    """针对 OCR 页面（无字体加粗信息）的保守小标题判定。"""
    t = p.text.strip()
    if p.n_lines != 1 or not (6 <= len(t) <= 90):
        return False
    if _ends_like_sentence(t) or t.endswith((":", "：")):
        return False
    if is_caption(t) or is_bullet_paragraph(t):
        return False
    if not _mostly_letters(t):
        return False
    words = t.split()
    if not (2 <= len(words) <= 12):
        return False
    # 英文单个词（如 "China"、"Beijing"）多为图内标签或地名，不作为小标题
    if " " not in t and not any("一" <= ch <= "鿿" for ch in t):
        return False
    if sum(ch.isdigit() for ch in t) > 2:
        return False
    if re.search(r"[=<>±%]|https?://|@", t):
        return False
    if not (t[0].isupper() or "一" <= t[0] <= "鿿"):
        return False
    # 至少一半的英文实词首字母大写，或全大写
    alpha_words = [w for w in words if re.match(r"^[A-Za-z]", w)]
    if alpha_words:
        cap = sum(1 for w in alpha_words if w[0].isupper() or w.isupper())
        function_words = {"and", "or", "of", "the", "in", "on", "for", "to", "a", "an", "with", "by", "from", "as", "at", "vs"}
        content = [w for w in alpha_words if w.lower() not in function_words]
        if content:
            cap_content = sum(1 for w in content if w[0].isupper())
            if cap_content / len(content) < 0.6 and not t.isupper():
                # 允许 sentence case 的标题：只在较短（<= 8 词）时放行
                if len(words) > 8:
                    return False
        if cap / len(alpha_words) < 0.4 and not t.isupper():
            return False
    return True


def classify_units(pages: list[PageData], body_size: float) -> dict:
    stats = {"suspected_formulas": 0, "formula_pages": []}
    in_refs = False
    seen_section = False
    has_ocr = any(pg.kind == "ocr" for pg in pages)

    for pg in pages:
        formula_pages_here = 0
        for u in pg.units:
            if not isinstance(u, Paragraph):
                continue
            if u.kind == "title":
                continue
            t = clean_text(u.text)
            u.text = t
            if not t:
                u.kind = "skip"
                continue

            if in_refs:
                # 参考文献之后若又出现新的一级编号章节或非参考文献类的常见章节名
                # （例如 Appendix / 附录），退出参考文献模式
                nh_after_refs = numbered_heading(t)
                key_after_refs = _section_key(t)
                refs_break = (
                    (nh_after_refs is not None and nh_after_refs[0] == 1 and u.size >= body_size * 0.93)
                    or (key_after_refs in KNOWN_SECTIONS and key_after_refs not in REFERENCE_SECTIONS and len(t) <= 70)
                )
                if not refs_break:
                    u.kind = "body"
                    u.in_references = True
                    continue
                in_refs = False

            # 多行合并后仍属于出版商标识的段落直接跳过
            if is_boilerplate(t):
                u.kind = "skip"
                continue

            is_ocr = u.is_ocr
            # 1) 图表标题
            if is_caption(t) and (u.n_lines <= 8 or len(t) <= 550):
                u.kind = "caption"
                continue

            # 2) 编号标题：1 / 1.1 / 1.1.1（字号明显小于正文的多为脚注/角标，如 "1 The authors contributed..."）
            nh = numbered_heading(t)
            if nh is not None and u.size >= body_size * 0.93:
                depth, rest = nh
                key = _section_key(rest)
                if key in REFERENCE_SECTIONS:
                    in_refs = True
                level = 2 if depth == 1 else (3 if depth == 2 else 4)
                u.kind = "heading"
                u.level = level
                seen_section = True
                continue

            # 3) 常见章节名
            key = _section_key(t)
            if key in KNOWN_SECTIONS and len(t) <= 70 and u.n_lines <= 2:
                if key in REFERENCE_SECTIONS:
                    in_refs = True
                u.kind = "heading"
                u.level = 2
                seen_section = True
                continue

            # 4) 字号明显大于正文
            # 首页标题下方的作者/期刊信息容易被误判为标题：首页需要先出现真正的章节标题
            # （或字号至少为正文 1.45 倍）才启用按样式判定。
            style_allowed = pg.number > 1 or seen_section or u.size >= body_size * 1.75
            big_threshold = 1.28 if is_ocr else 1.16
            h2_threshold = 1.55 if not is_ocr else 1.6
            if (
                style_allowed
                and u.size >= body_size * big_threshold
                and len(t) <= 160
                and u.n_lines <= 3
                and not _ends_like_sentence(t)
                and _mostly_letters(t)
            ):
                u.kind = "heading"
                u.level = 2 if u.size >= body_size * h2_threshold else 3
                seen_section = True
                continue

            # 5) 加粗短行（数字文本层）
            if (
                style_allowed
                and not is_ocr
                and u.bold
                and len(t) <= 110
                and u.n_lines <= 2
                and not _ends_like_sentence(t)
                and _mostly_letters(t)
                and numbered_heading(t) is None
                and not is_bullet_paragraph(t)
                and len(t.split()) <= 16
            ):
                u.kind = "heading"
                u.level = 3 if u.size <= body_size * 1.15 else 2
                seen_section = True
                continue

            # 6) OCR 无编号小标题启发式（正文首页之后，或已经出现过章节标题）
            if is_ocr and has_ocr and (pg.number > 1 or seen_section) and _looks_like_unnumbered_heading(u):
                u.kind = "heading"
                u.level = 3
                continue

            # 7) 列表 / 普通正文
            if is_bullet_paragraph(t):
                u.kind = "list"
            else:
                u.kind = "body"

            if u.kind == "body" and looks_like_formula(t):
                stats["suspected_formulas"] += 1
                formula_pages_here += 1
        if formula_pages_here:
            stats["formula_pages"].append((pg.number, formula_pages_here))
    stats["references_found"] = in_refs
    return stats
