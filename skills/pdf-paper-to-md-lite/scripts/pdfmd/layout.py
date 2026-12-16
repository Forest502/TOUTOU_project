"""版面分析：XY-cut 阅读顺序排序，以及把相邻文本行合并成段落。"""
from __future__ import annotations

import re
from statistics import median

from .models import ImageItem, LayoutItem, Line, Paragraph, TableItem
from .textutil import clean_text, is_caption, join_lines

# XY-cut 间距阈值（单位：pt）
VERTICAL_GAP_MIN = 4.0  # 分栏的最小栏间距
VERTICAL_GAP_RATIO = 0.008  # 相对页宽
HORIZONTAL_GAP_MIN = 6.0  # 横切的最小行间距
HORIZONTAL_GAP_RATIO = 0.008  # 相对页高


def _merged_intervals(items: list[LayoutItem], axis: int) -> list[tuple[float, float]]:
    """返回合并后的投影区间。axis=0 用 x，axis=1 用 y。"""
    segs = sorted((it.bbox[axis], it.bbox[axis + 2]) for it in items)
    merged: list[tuple[float, float]] = []
    for s, e in segs:
        if merged and s <= merged[-1][1] + 0.01:
            if e > merged[-1][1]:
                merged[-1] = (merged[-1][0], e)
        else:
            merged.append((s, e))
    return merged


def _gaps(items: list[LayoutItem], axis: int) -> list[tuple[float, float]]:
    merged = _merged_intervals(items, axis)
    return [(merged[i][1], merged[i + 1][0]) for i in range(len(merged) - 1)]


def _side_ok(side: list[LayoutItem], region_w: float) -> bool:
    if not side:
        return False
    side_w = max(it.x1 for it in side) - min(it.x0 for it in side)
    return side_w >= region_w * 0.12 or (len(side) >= 2 and side_w >= region_w * 0.06)


def _soft_vertical_cut(items: list[LayoutItem], region_x0: float, region_x1: float, region_w: float):
    """没有完全贯通的栏间空白时的兜底：允许极少数突出物（如图内坐标轴标签）
    跨过切线，按中心点分到左右两组，相当于在投影谷底切一刀。"""
    n = len(items)
    if n < 6 or region_w < 120:
        return None
    best = None  # (cost, -balance, x, left, right)
    step = max(1.0, region_w / 160.0)
    x = region_x0 + region_w * 0.12
    x_end = region_x1 - region_w * 0.12
    max_cost = max(1, int(n * 0.15))
    while x <= x_end:
        left = [it for it in items if it.cx < x]
        right = [it for it in items if it.cx >= x]
        if len(left) >= 2 and len(right) >= 2 and _side_ok(left, region_w) and _side_ok(right, region_w):
            cost = sum(1 for it in items if it.x0 < x - 0.5 and it.x1 > x + 0.5)
            if cost <= max_cost:
                lw = max(it.x1 for it in left) - min(it.x0 for it in left)
                rw = max(it.x1 for it in right) - min(it.x0 for it in right)
                balance = min(lw, rw)
                key = (cost, -min(len(left), len(right)), -balance)
                if best is None or key < best[0]:
                    best = (key, left, right)
        x += step
    return (best[1], best[2]) if best else None


def _clean_vertical_cut(items: list[LayoutItem], page_width: float) -> tuple[list[LayoutItem], list[LayoutItem]] | None:
    """寻找贯穿整个区域的栏间空白（没有任何元素跨过）；有则返回左右两组。"""
    if len(items) < 2:
        return None
    min_gap = max(VERTICAL_GAP_MIN, page_width * VERTICAL_GAP_RATIO)
    region_x0 = min(it.x0 for it in items)
    region_x1 = max(it.x1 for it in items)
    region_w = max(1.0, region_x1 - region_x0)
    gaps = [(s, e) for s, e in _gaps(items, 0) if (e - s) >= min_gap]
    # 从宽到窄尝试候选栏间距
    for s, e in sorted(gaps, key=lambda g: g[1] - g[0], reverse=True):
        mid = (s + e) / 2.0
        left = [it for it in items if it.cx < mid]
        right = [it for it in items if it.cx >= mid]
        # 两侧都要有足够“厚度”，避免把一行两端的短标签拆开
        if _side_ok(left, region_w) and _side_ok(right, region_w):
            return left, right
    return None


def _horizontal_cut(items: list[LayoutItem], page_height: float) -> tuple[list[LayoutItem], list[LayoutItem]] | None:
    if len(items) < 2:
        return None
    min_gap = max(HORIZONTAL_GAP_MIN, page_height * HORIZONTAL_GAP_RATIO)
    gaps = [(s, e) for s, e in _gaps(items, 1) if (e - s) >= min_gap]
    if not gaps:
        return None
    s, e = max(gaps, key=lambda g: g[1] - g[0])
    mid = (s + e) / 2.0
    top = [it for it in items if it.cy < mid]
    bottom = [it for it in items if it.cy >= mid]
    if not top or not bottom:
        return None
    return top, bottom


def xy_cut(items: list[LayoutItem], page_width: float, page_height: float) -> list[list[LayoutItem]]:
    """递归 XY-cut。顺序：干净竖切（分栏）→ 干净横切 → 软竖切兜底；返回按阅读顺序排列的叶子组。

    先做干净横切再尝试软竖切，是为了避免通栏标题/作者行与下方双栏内容同处一个区域时，
    软竖切把标题行错分到右栏（标题与下方栏目之间通常存在干净的水平间隔）。
    """
    if not items:
        return []
    v = _clean_vertical_cut(items, page_width)
    if v is not None:
        left, right = v
        return xy_cut(left, page_width, page_height) + xy_cut(right, page_width, page_height)
    h = _horizontal_cut(items, page_height)
    if h is not None:
        top, bottom = h
        return xy_cut(top, page_width, page_height) + xy_cut(bottom, page_width, page_height)
    region_x0 = min(it.x0 for it in items)
    region_x1 = max(it.x1 for it in items)
    s = _soft_vertical_cut(items, region_x0, region_x1, max(1.0, region_x1 - region_x0))
    if s is not None:
        left, right = s
        return xy_cut(left, page_width, page_height) + xy_cut(right, page_width, page_height)
    ordered = sorted(items, key=lambda it: (round(it.y0, 1), it.x0))
    return [ordered]


# ---------------------------------------------------------------------------
# 行 -> 段落
# ---------------------------------------------------------------------------

_SENT_END = tuple(".!?。！？…。.」』”\"'")


def _is_sent_end(text: str) -> bool:
    t = clean_text(text).rstrip("）)】]」』”\"'")
    return bool(t) and t.endswith(_SENT_END)


def _style_changed(prev: Line, cur: Line) -> bool:
    if prev.source == "ocr" or cur.source == "ocr":
        return False
    if prev.bold != cur.bold:
        return True
    denom = max(prev.size, cur.size, 1.0)
    return abs(prev.size - cur.size) / denom > 0.14


_FINISHED_CHARS = tuple(".!?。！？;；:：…)]}）】」』”\"’")


def _line_looks_finished(text: str) -> bool:
    t = clean_text(text)
    return bool(t) and t.endswith(_FINISHED_CHARS)


def _next_continues(text: str) -> bool:
    """下一行看起来是上一行的自然延续（小写字母/数字/汉字/左括号开头）。"""
    t = clean_text(text)
    if not t:
        return False
    ch = t[0]
    return ch.islower() or ch.isdigit() or ch in "([{（【「『“‘\"" or (ord(ch) >= 0x2E80)


def _block_break_is_continuation(prev: Line, cur: Line) -> bool:
    """PyMuPDF 有时把同一段落的每行拆成不同 block。若两行紧贴、样式一致，
    且上一行没有以句末标点结束、下一行像正常续行，则视为同一段落。"""
    if _style_changed(prev, cur):
        return False
    gap = cur.y0 - prev.y1
    if gap > max(2.0, 0.45 * max(prev.height, 1.0)):
        return False
    if _line_looks_finished(prev.text):
        return False
    return _next_continues(cur.text)


def _ocr_new_paragraph(prev: Line, cur: Line, leaf_left: float, med_h: float, med_step: float) -> bool:
    step = cur.y0 - prev.y0
    gap = cur.y0 - prev.y1
    if med_step and step < 0.35 * med_step:
        return True  # 同一行上的左右两块
    # 行间距按“当前行自身高度”衡量：正文行距通常紧贴（gap≈0~1.5pt），
    # 段落/标题间距明显更大；大字号标题的相邻行即使间隙较大也不拆开。
    ref_h = min(prev.height, cur.height)
    if ref_h > 0 and gap > max(2.5, 0.30 * ref_h):
        return True
    # 字号突变（如栏目标签 "Article" -> 大号标题）且间隙 > 2pt 时断开
    if ref_h > 0 and gap > 2.0 and max(prev.height, cur.height) / ref_h > 1.35:
        return True
    # 首行缩进：新行相对段落左边界缩进，且上一行已经以句末标点结束
    if cur.x0 > leaf_left + 6.0 and prev.x0 <= leaf_left + 2.5 and cur.x0 > prev.x0 + 4.0 and _is_sent_end(prev.text):
        return True
    return False


def build_units(
    leaves: list[list[LayoutItem]],
    page_no: int,
    ocr_med_height: float = 0.0,
    ocr_med_step: float = 0.0,
) -> list[LayoutItem | Paragraph]:
    """把 XY-cut 叶子转成段落/图片/表格的阅读顺序列表。"""
    units: list[LayoutItem | Paragraph] = []
    for leaf in leaves:
        buf: list[Line] = []
        leaf_lines = [it for it in leaf if isinstance(it, Line)]
        leaf_left = min((ln.x0 for ln in leaf_lines), default=0.0)
        is_ocr_leaf = any(ln.source == "ocr" for ln in leaf_lines)

        def flush() -> None:
            nonlocal buf
            if buf:
                text = join_lines(buf)
                if text:
                    units.append(Paragraph.from_lines(buf, text, page_no))
                buf = []

        for it in sorted(leaf, key=lambda x: (round(x.y0, 1), x.x0)):
            if isinstance(it, Line):
                if buf:
                    prev = buf[-1]
                    boundary = False
                    if is_caption(it.text):
                        # 图/表标题另起一段（OCR 常把图内坐标轴标签与紧邻的标题并进同一段）
                        boundary = True
                    elif prev.block_id is not None and it.block_id is not None and prev.block_id != it.block_id:
                        boundary = not _block_break_is_continuation(prev, it)
                    elif _style_changed(prev, it):
                        boundary = True
                    elif is_ocr_leaf and _ocr_new_paragraph(prev, it, leaf_left, ocr_med_height, ocr_med_step):
                        boundary = True
                    if boundary:
                        flush()
                buf.append(it)
            else:
                flush()
                units.append(it)
        flush()
    return units


def ocr_line_stats(pages_lines: list[list[Line]]) -> tuple[float, float]:
    """根据全文档 OCR 文本行估计中位行高与中位行步长。"""
    heights: list[float] = []
    steps: list[float] = []
    for lines in pages_lines:
        lines = sorted(lines, key=lambda l: (l.x0 > 0, l.y0))
        for ln in lines:
            if ln.height > 0:
                heights.append(ln.height)
    # 行步长：只在同一 XY 区域内相邻的 OCR 行才可靠，这里用同页内 x 重叠且 y 间距合理的行
    for lines in pages_lines:
        ordered = sorted(lines, key=lambda l: l.y0)
        for i in range(1, len(ordered)):
            a, b = ordered[i - 1], ordered[i]
            overlap = min(a.x1, b.x1) - max(a.x0, b.x0)
            if overlap > 0.5 * min(a.width, b.width) and 0 < b.y0 - a.y0 < 120:
                steps.append(b.y0 - a.y0)
    mh = median(heights) if heights else 11.0
    ms = median(steps) if steps else mh * 0.95
    return float(mh), float(ms)
