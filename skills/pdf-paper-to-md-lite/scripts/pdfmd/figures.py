"""OCR（无文本层）页面的图表区域截取。

轻量方案不做版面模型，但扫描/轮廓页里的图、表若不处理，图内的坐标轴标签、
表格单元格会被 OCR 成大量碎片文字混入正文。这里以“图/表标题”为锚点，
结合页面灰度像素的空白带分析，把图/表所在矩形区域截成图片，并移除区域内
被 OCR 出来的碎片文字。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from statistics import median

import pymupdf

from .models import BBox, ImageItem, LayoutItem, Line, PageData, Paragraph
from .textutil import BOTTOM_HARD_ZONE, TOP_HARD_ZONE, caption_kind, clean_text, join_lines

# 灰度像素 < 238 视为“有墨”
_INK_TABLE = bytes(1 if i < 238 else 0 for i in range(256))

GAP_MERGE_FIGURE = 22.0  # 图内子图/面板间允许合并的最大空白（pt）
GAP_BREAK_TABLE = 12.0  # 表格行间允许合并的最大空白（pt）
MIN_FIGURE_HEIGHT = 40.0
MIN_TABLE_HEIGHT = 24.0
RASTER_DPI = 120
CAPTION_GAP_PT = 1.5


@dataclass
class Captured:
    item: ImageItem
    kind: str  # figure | table
    anchor_index: int  # 在 units 中的锚点段落索引
    place_before: bool  # figure=True（放在标题前），table=False（放在标题后）
    remove_indices: set[int] = field(default_factory=set)
    caption_indices: list[int] = field(default_factory=list)


def _overlap(a0: float, a1: float, b0: float, b1: float) -> float:
    return max(0.0, min(a1, b1) - max(a0, b0))


def _y_overlap(a: Paragraph, b: Paragraph) -> float:
    return _overlap(a.y0, a.y1, b.y0, b.y1)


def _ends_sentence(text: str) -> bool:
    t = text.rstrip("）)】]」』”\"'* ")
    return t.endswith((".", "!", "?", "。", "！", "？", "…"))


_PANEL_CONT_RE = re.compile(r"^(?:[a-z][,.)]|\([a-z0-9]{1,2}\)|[a-z]\))\s+")


def _is_continuation_start(text: str, prev_ends_sentence: bool) -> bool:
    """右侧段落是否像跨栏图注的续接：显式的 b, / (b) 面板编号，或上一段
    没有以句末标点结束时以小写字母/数字/左括号开头。"""
    t = clean_text(text)
    if not t:
        return False
    if _PANEL_CONT_RE.match(t):
        return True
    if prev_ends_sentence:
        return False
    return t[0].islower() or t[0].isdigit() or t[0] in "(（"


def _caption_label(text: str) -> str:
    t = clean_text(text)
    m = re.match(
        r"^((?:fig(?:ure)?s?\.?|table|tab\.?|box|scheme|plate|chart|extended\s+data\s+\w+|supplementary\s+\w+|图|表|附图|附表)\s*[A-Za-z]?\d+[A-Za-z]?)",
        t,
        re.IGNORECASE,
    )
    return m.group(1) if m else t[:20]


def _ink_runs(ink: list[bool], scale: float, gap_merge_pt: float, from_bottom: bool) -> tuple[int, int] | None:
    """把行墨迹布尔序列切成若干段（run），从底部/顶部起合并间距不超过阈值的段。

    返回 (top_row, bottom_row) 行号（含端点）；没有墨迹返回 None。
    """
    runs: list[list[int]] = []
    start = None
    for i, v in enumerate(ink):
        if v and start is None:
            start = i
        elif not v and start is not None:
            runs.append([start, i - 1])
            start = None
    if start is not None:
        runs.append([start, len(ink) - 1])
    if not runs:
        return None
    gap_px_max = gap_merge_pt * scale
    if from_bottom:
        cur_top, cur_bot = runs[-1]
        for r in reversed(runs[:-1]):
            if cur_top - r[1] - 1 <= gap_px_max:
                cur_top = r[0]
            else:
                break
        return cur_top, cur_bot
    cur_top, cur_bot = runs[0]
    for r in runs[1:]:
        if r[0] - cur_bot - 1 <= gap_px_max:
            cur_bot = r[1]
        else:
            break
    return cur_top, cur_bot


def _scan_ink(
    page,
    x0: float,
    x1: float,
    y0: float,
    y1: float,
    direction: str,
) -> tuple[int, int, float, float] | None:
    """在 [x0,x1]×[y0,y1] 内找与标题相邻的图/表墨迹范围。

    返回 (abs_top_pt, abs_bottom_pt, x0, x1) 或 None。
    direction='up'：从底部向上找（图，标题在图下方）；
    direction='down'：从顶部向下找（表，标题在表上方）。
    """
    page_rect = page.rect
    rx0 = max(0.0, min(x0, x1))
    rx1 = min(page_rect.width, max(x0, x1))
    ry0 = max(0.0, min(y0, y1))
    ry1 = min(page_rect.height, max(y0, y1))
    if rx1 - rx0 < 12 or ry1 - ry0 < 8:
        return None
    clip = pymupdf.Rect(rx0, ry0, rx1, ry1)
    pix = page.get_pixmap(clip=clip, dpi=RASTER_DPI, colorspace=pymupdf.csGRAY, alpha=False)
    w, h, stride = pix.width, pix.height, pix.stride
    if w < 8 or h < 8:
        return None
    samples = pix.samples
    thr = max(2, int(w * 0.003))
    table = _INK_TABLE
    ink = [False] * h
    for r in range(h):
        row = samples[r * stride : r * stride + w]
        ink[r] = sum(row.translate(table)) >= thr
    scale = w / max(1e-6, (rx1 - rx0))  # px per pt

    if direction == "up":
        # 跳过标题与图之间的空白
        i = h - 1
        while i >= 0 and not ink[i]:
            i -= 1
        if i < 0:
            return None
        lo, hi = _ink_runs(ink[: i + 1], scale, GAP_MERGE_FIGURE, from_bottom=True) or (None, None)
        if lo is None:
            return None
        top_pt = ry0 + lo / scale
        bot_pt = ry0 + (i + 1) / scale
        return top_pt, bot_pt, rx0, rx1
    # direction == "down"
    i = 0
    while i < h and not ink[i]:
        i += 1
    if i >= h:
        return None
    lo, hi = _ink_runs(ink[i:], scale, GAP_BREAK_TABLE, from_bottom=False) or (None, None)
    if lo is None:
        return None
    top_pt = ry0 + (i + lo) / scale
    bot_pt = ry0 + (i + hi + 1) / scale
    return top_pt, bot_pt, rx0, rx1


def _is_body_like(u: Paragraph, win_x0: float, win_x1: float, typical_w: float) -> bool:
    """是否像正文/标题（用于确定图的边界），而不是图内的短标签。"""
    if u.kind == "skip":
        return False
    w = u.x1 - u.x0
    ov = _overlap(u.x0, u.x1, win_x0, win_x1)
    if ov <= 0:
        return False
    if u.kind == "caption":
        return w >= 0.4 * typical_w and ov >= 0.4 * typical_w
    if u.kind not in ("body", "heading", "list"):
        return False
    if w < 0.58 * typical_w:
        return False
    if ov < 0.5 * min(w, 0.58 * typical_w) and ov < 0.5 * w:
        return False
    if u.kind == "heading":
        return True
    if u.n_lines >= 2 and len(u.text) >= 50:
        return True
    return len(u.text) >= 90


def _normalize_box(x0: float, y0: float, x1: float, y1: float, page) -> BBox:
    return (
        max(0.0, x0),
        max(0.0, y0),
        min(float(page.rect.width), x1),
        min(float(page.rect.height), y1),
    )


def capture_ocr_page_figures(page, pd: PageData, image_prefix: str = "fig") -> tuple[int, list[str]]:
    """识别并截取 OCR 页面中以图/表标题为锚点的区域，原地修改 pd.units。

    返回 (截取数量, 提示信息列表)。
    """
    units = pd.units
    if not units:
        return 0, []
    paras = [(i, u) for i, u in enumerate(units) if isinstance(u, Paragraph)]
    if not paras:
        return 0, []

    content_x0 = max(0.0, min(u.x0 for _, u in paras))
    content_x1 = min(float(page.rect.width), max(u.x1 for _, u in paras))
    if content_x1 - content_x0 < 120:
        return 0, []
    # 页眉/页脚已在前面清理掉。图在页面顶部时，从“硬页眉区”下沿往下找；
    # 最高 OCR 文字上方最多留 40pt 余量，避免把图顶部没有文字的图形边缘裁掉。
    top_hard = float(page.rect.height) * TOP_HARD_ZONE + 1.0
    soft_top = max(top_hard, min(u.y0 for _, u in paras) - 40.0)
    content_bottom = float(page.rect.height) * BOTTOM_HARD_ZONE - 2.0

    # 正文段落的典型宽度（正常双栏/单栏正文约等于栏宽）
    body_ws = [
        u.x1 - u.x0
        for _, u in paras
        if u.kind == "body" and u.n_lines >= 2 and len(u.text) >= 50 and 40 < (u.x1 - u.x0) < (content_x1 - content_x0) * 0.95
    ]
    typical_w = float(median(body_ws)) if body_ws else (content_x1 - content_x0)
    typical_w = max(60.0, min(typical_w, content_x1 - content_x0))

    cap_indices = [
        i
        for i, u in paras
        if u.kind == "caption" and caption_kind(u.text) in ("figure", "table") and len(u.text) <= 700
    ]
    if not cap_indices:
        return 0, []

    # 1) 同一行上并排的标题归为一组
    groups: list[list[int]] = []
    taken: set[int] = set()
    for i in cap_indices:
        if i in taken:
            continue
        grp = [i]
        taken.add(i)
        a = units[i]
        for j in cap_indices:
            if j in taken:
                continue
            b = units[j]
            assert isinstance(a, Paragraph) and isinstance(b, Paragraph)
            ov = _y_overlap(a, b)
            if ov > 0.5 * min(a.y1 - a.y0, b.y1 - b.y0):
                grp.append(j)
                taken.add(j)
        groups.append(grp)

    captures: list[Captured] = []
    notes: list[str] = []
    occupied: list[BBox] = []
    merged_away: set[int] = set()

    for gi, group in enumerate(groups):
        group.sort(key=lambda k: units[k].x0)  # type: ignore[attr-defined]
        first = units[group[0]]
        assert isinstance(first, Paragraph)
        kind = caption_kind(first.text) or "figure"
        # 2) 标题跨栏时的续接段落（同高、紧邻右侧、以小写/数字/左括号/“b,”开头）。
        #    右侧段落开头可能混入了图内短标签（如 "Time (day)"），需要从对齐行处切开。
        cont: list[int] = []
        last_idx = group[-1]
        while True:
            last = units[last_idx]
            assert isinstance(last, Paragraph)
            prev_end = _ends_sentence(last.text)
            best = None  # (x0, j, cut)
            paras = [(i, u) for i, u in enumerate(units) if isinstance(u, Paragraph)]
            for j, u in paras:
                if j in group or j in cont or j in merged_away:
                    continue
                if u.kind in ("skip",):
                    continue
                if u.x0 <= last.x0:
                    continue
                gap = u.x0 - last.x1
                if not (-2.0 <= gap <= 34.0):
                    continue
                cut = None
                for li, ln in enumerate(u.lines):
                    if not _is_continuation_start(ln.text, prev_end):
                        continue
                    same_row = _overlap(ln.y0, ln.y1, last.y0, last.y1) > 0.3 * min(ln.height, last.y1 - last.y0) or abs(ln.y0 - last.y0) <= 5.0
                    if not same_row:
                        continue
                    if li > 0 and any(len(clean_text(x.text)) > 25 for x in u.lines[:li]):
                        continue
                    cut = li
                    break
                if cut is None:
                    continue
                if best is None or (u.x0, cut) < (best[0], best[2]):
                    best = (u.x0, j, cut)
            if best is None:
                break
            _, j, cut = best
            cand = units[j]
            assert isinstance(cand, Paragraph)
            if cut > 0:
                lead = cand.lines[:cut]
                tail = cand.lines[cut:]
                lead_par = Paragraph.from_lines(lead, join_lines(lead), pd.number)
                tail_par = Paragraph.from_lines(tail, join_lines(tail), pd.number)
                units[j] = lead_par
                units.append(tail_par)
                cand = tail_par
                j = len(units) - 1
            cont.append(j)
            last_idx = j

        g_units = [units[k] for k in group] + [units[k] for k in cont]
        assert all(isinstance(u, Paragraph) for u in g_units)
        gx0 = min(u.x0 for u in g_units)
        gx1 = max(u.x1 for u in g_units)
        gy0 = min(u.y0 for u in g_units)
        gy1 = max(u.y1 for u in g_units)
        gw = gx1 - gx0
        full = len(g_units) > 1 or gw >= 0.58 * (content_x1 - content_x0)
        # 把跨栏续接的标题并入左侧标题段落，保证 Markdown 中图注连成一体、顺序正确
        if cont:
            anchor_par = units[group[-1]]
            assert isinstance(anchor_par, Paragraph)
            merged_text = anchor_par.text
            bx0, by0, bx1, by1 = anchor_par.bbox
            for k in cont:
                cu = units[k]
                assert isinstance(cu, Paragraph)
                merged_text = merged_text.rstrip() + " " + clean_text(cu.text)
                bx0, by0 = min(bx0, cu.x0), min(by0, cu.y0)
                bx1, by1 = max(bx1, cu.x1), max(by1, cu.y1)
                merged_away.add(k)
            anchor_par.text = merged_text
            anchor_par.bbox = (bx0, by0, bx1, by1)
        if full:
            win_x0, win_x1 = content_x0, content_x1
        else:
            # 用与标题同栏、距离不太远的段落估计栏边界
            col_xs = []
            for _, u in paras:
                if not isinstance(u, Paragraph):
                    continue
                if u.kind not in ("body", "heading", "list"):
                    continue
                if _overlap(u.x0, u.x1, gx0, gx1) < 0.5 * min(u.x1 - u.x0, gw):
                    continue
                # 纵向距离 260pt 以内
                if u.y1 < gy0 - 260 or u.y0 > gy1 + 260:
                    continue
                col_xs.append((u.x0, u.x1))
            cx0 = min([gx0] + [c[0] for c in col_xs])
            cx1 = max([gx1] + [c[1] for c in col_xs])
            # 不超出页面内容范围太多
            cx0 = max(content_x0, cx0 - 2.0)
            cx1 = min(content_x1, cx1 + 2.0)
            if cx1 - cx0 > 0.72 * (content_x1 - content_x0) and gw < 0.5 * (content_x1 - content_x0):
                # 估计出的“栏”过宽（可能混入通栏段落），退回标题左右各扩 3pt
                cx0 = max(content_x0, gx0 - 3.0)
                cx1 = min(content_x1, gx1 + 3.0)
            win_x0, win_x1 = cx0, cx1

        if kind == "figure":
            # 向上找边界：标题上方最近的正文段落/其它标题
            lower = top_hard
            for k, u in paras:
                if k in group or not isinstance(u, Paragraph):
                    continue
                if u.y1 >= gy0 - 3.0:
                    continue
                if not _is_body_like(u, win_x0, win_x1, typical_w):
                    continue
                if u.y1 + 2.0 > lower:
                    lower = u.y1 + 2.0
            if lower <= top_hard:
                lower = soft_top
            upper = gy0 - CAPTION_GAP_PT
            res = _scan_ink(page, win_x0, win_x1, lower, upper, "up")
            if res is None:
                continue
            top_pt, bot_pt, rx0, rx1 = res
            if bot_pt - top_pt < MIN_FIGURE_HEIGHT:
                continue
            # 标题下方到图底之间的空白不计入；图底略向下留一点
            rect = _normalize_box(rx0 - 1.0, top_pt - 2.0, rx1 + 1.0, min(bot_pt + 2.0, upper), page)
        else:
            # 表格：标题在上方，向下按空白带确定范围
            upper = gy1 + CAPTION_GAP_PT
            lower = content_bottom
            res = _scan_ink(page, win_x0, win_x1, upper, lower, "down")
            if res is None:
                continue
            top_pt, bot_pt, rx0, rx1 = res
            if bot_pt - top_pt < MIN_TABLE_HEIGHT:
                continue
            rect = _normalize_box(rx0 - 1.0, max(top_pt - 2.0, upper), rx1 + 1.0, bot_pt + 2.0, page)

        # 与已截取区域重叠过多则跳过（同一图被重复锚定）
        def _overlap_ratio(a: BBox, b: BBox) -> float:
            ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
            iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
            inter = ix * iy
            return inter / max(1.0, min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1])))

        if any(_overlap_ratio(rect, o) > 0.6 for o in occupied):
            continue
        if any(_overlap_ratio(rect, u.bbox) > 0.5 for k, u in paras if k in group):
            continue
        occupied.append(rect)

        label = _caption_label(first.text)
        alt = clean_text(first.text)[:100]
        idx = gi + 1
        img = ImageItem(
            bbox=rect,
            rel_path=f"images/{image_prefix}_p{pd.number:02d}_{idx}.png",
            caption=f"{label}（OCR 页面截图）",
        )
        # 移除落在截图区域内的 OCR 碎片段落
        remove: set[int] = set()
        for k, u in enumerate(units):
            if k in group or not isinstance(u, Paragraph):
                continue
            cx, cy = (u.x0 + u.x1) / 2.0, (u.y0 + u.y1) / 2.0
            if rect[0] - 3 <= cx <= rect[2] + 3 and rect[1] - 3 <= cy <= rect[3] + 3:
                remove.add(k)
            else:
                # 大部分面积落在区域内的也移除
                ix = _overlap(u.x0, u.x1, rect[0], rect[2])
                iy = _overlap(u.y0, u.y1, rect[1], rect[3])
                area = max(1.0, (u.x1 - u.x0) * (u.y1 - u.y0))
                if ix * iy >= 0.6 * area:
                    remove.add(k)
        anchor = min(group) if kind == "figure" else max(group)
        # 将续接段落也标为 caption（保持 Markdown 一致）
        for k in group:
            u = units[k]
            if isinstance(u, Paragraph):
                u.kind = "caption"
        captures.append(
            Captured(
                item=img,
                kind=kind,
                anchor_index=anchor,
                place_before=(kind == "figure"),
                remove_indices=remove,
                caption_indices=list(group),
            )
        )
        notes.append(f"第 {pd.number} 页 {label} 已截取为图片")

    if not captures:
        return 0, []

    # 重建 units
    by_anchor: dict[int, list[Captured]] = {}
    for c in captures:
        by_anchor.setdefault(c.anchor_index, []).append(c)
    remove_all: set[int] = set(merged_away)
    for c in captures:
        remove_all |= c.remove_indices
    new_units: list[LayoutItem | Paragraph] = []
    for idx, u in enumerate(units):
        if idx in remove_all:
            continue
        for c in by_anchor.get(idx, []):
            if c.place_before:
                new_units.append(c.item)
        new_units.append(u)
        for c in by_anchor.get(idx, []):
            if not c.place_before:
                new_units.append(c.item)
    pd.units = new_units
    return len(captures), notes
