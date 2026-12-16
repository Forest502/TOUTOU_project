"""PDF 预检与数字文本层抽取（PyMuPDF）。"""
from __future__ import annotations

import html
import re
from dataclasses import dataclass

import pymupdf

from .models import BBox, ImageItem, Line, TableItem
from .textutil import clean_text

MIN_PAGE_TEXT = 20  # 少于此字符数的页面视为无文本层（扫描/轮廓页）

_BOLD_FONT_RE = re.compile(r"(bold|black|heavy|semibold|demibold|demi|-b$|cmbx|cmb\d)", re.IGNORECASE)
_ITALIC_FONT_RE = re.compile(r"(italic|oblique|-i$|cmti|cmsl)", re.IGNORECASE)


@dataclass
class PageInfo:
    number: int
    width: float
    height: float
    kind: str  # digital | ocr | blank
    text_chars: int
    image_count: int
    drawing_count: int


def classify_page(page, page_no: int) -> PageInfo:
    text = page.get_text("text").strip()
    compact = re.sub(r"\s+", "", text)
    n_img = len(page.get_images(full=True))
    kind = "digital"
    n_draw = 0
    if len(compact) < MIN_PAGE_TEXT:
        try:
            n_draw = len(page.get_drawings())
        except Exception:
            n_draw = 0
        if n_img == 0 and n_draw == 0:
            kind = "blank"
        else:
            kind = "ocr"
    return PageInfo(
        number=page_no,
        width=page.rect.width,
        height=page.rect.height,
        kind=kind,
        text_chars=len(compact),
        image_count=n_img,
        drawing_count=n_draw,
    )


def preflight(doc) -> list[PageInfo]:
    return [classify_page(page, i + 1) for i, page in enumerate(doc)]


def _span_is_bold(span: dict) -> bool:
    font = str(span.get("font", ""))
    try:
        flags = int(span.get("flags", 0))
    except Exception:
        flags = 0
    if flags & 16:
        return True
    return bool(_BOLD_FONT_RE.search(font))


def _span_is_italic(span: dict) -> bool:
    font = str(span.get("font", ""))
    try:
        flags = int(span.get("flags", 0))
    except Exception:
        flags = 0
    if flags & 2:
        return True
    return bool(_ITALIC_FONT_RE.search(font))


def extract_digital_page(page, page_no: int) -> tuple[list[Line], list[ImageItem]]:
    """从数字文本层页面抽取文本行与可导出的图片区域。"""
    data = page.get_text("dict")
    lines: list[Line] = []
    images: list[ImageItem] = []
    page_rect = page.rect
    img_idx = 0
    seen_boxes: list[BBox] = []

    for bi, block in enumerate(data.get("blocks", [])):
        btype = block.get("type")
        if btype == 1:
            bbox = tuple(float(v) for v in block.get("bbox", (0, 0, 0, 0)))
            x0, y0, x1, y1 = bbox
            w, h = x1 - x0, y1 - y0
            if w < 45 or h < 40 or w * h < 3500:
                continue
            # 排除几乎贴边或超出页面的异常框
            if x0 < -20 or y0 < -20 or x1 > page_rect.width + 20 or y1 > page_rect.height + 20:
                continue
            # 去重：多个掩码/软蒙版可能对应同一区域
            dup = False
            for sb in seen_boxes:
                ix0, iy0 = max(x0, sb[0]), max(y0, sb[1])
                ix1, iy1 = min(x1, sb[2]), min(y1, sb[3])
                inter = max(0.0, ix1 - ix0) * max(0.0, iy1 - iy0)
                if inter > 0.75 * min(w * h, (sb[2] - sb[0]) * (sb[3] - sb[1])):
                    dup = True
                    break
            if dup:
                continue
            seen_boxes.append(bbox)
            img_idx += 1
            images.append(ImageItem(bbox=bbox, rel_path=f"images/fig_p{page_no:02d}_{img_idx}.png"))
            continue
        if btype != 0:
            continue
        for raw_line in block.get("lines", []):
            all_spans = list(raw_line.get("spans", []))
            raw_text = "".join(str(s.get("text", "")) for s in all_spans)
            text = clean_text(raw_text)
            if not text:
                continue
            # 只用于统计的“有内容”span（跳过纯空白 span，避免影响字号/加粗的字符加权）
            spans = [s for s in all_spans if str(s.get("text", "")).strip()]
            if not spans:
                continue
            # 行内主字号：按字符数加权
            size_weight: dict[float, int] = {}
            bold_chars = 0
            italic_chars = 0
            total = 0
            for s in spans:
                stext = str(s.get("text", ""))
                n = len(stext.strip())
                if n == 0:
                    continue
                sz = round(float(s.get("size", 10.0)), 1)
                size_weight[sz] = size_weight.get(sz, 0) + n
                total += n
                if _span_is_bold(s):
                    bold_chars += n
                if _span_is_italic(s):
                    italic_chars += n
            size = max(size_weight.items(), key=lambda kv: (kv[1], kv[0]))[0] if size_weight else 10.0
            bbox = tuple(float(v) for v in raw_line.get("bbox", (0, 0, 0, 0)))
            if bbox[2] - bbox[0] <= 1 or bbox[3] - bbox[1] <= 1:
                continue
            lines.append(
                Line(
                    text=text,
                    bbox=bbox,
                    size=float(size),
                    bold=(bold_chars >= total * 0.6) if total else False,
                    italic=(italic_chars >= total * 0.6) if total else False,
                    conf=1.0,
                    source="text",
                    block_id=bi,
                )
            )
    return lines, images


# ---------------------------------------------------------------------------
# 表格
# ---------------------------------------------------------------------------

_CELL_REF_RE = re.compile(r"^\[\d{1,4}\]$")
_BAD_CELL_RE = re.compile(r"(et al\.|\bdoi\b|https?://)", re.IGNORECASE)


def _clean_cell(cell) -> str | None:
    if cell is None:
        return None
    s = str(cell).replace("\r", "\n")
    parts = [clean_text(p) for p in s.split("\n")]
    return "\n".join(p for p in parts if p)


def _valid_table(rows: list[list[str | None]], page_height: float, bbox) -> bool:
    if len(rows) < 2:
        return False
    ncols = max(len(r) for r in rows)
    if ncols < 2 or ncols > 12:
        return False
    if len(rows) > 60:
        return False
    total = len(rows) * ncols
    nonempty = sum(1 for r in rows for c in r if c)
    if nonempty / max(1, total) < 0.55:
        return False
    # 参考文献列表常被误判为表格
    first_col = [r[0] for r in rows if r and r[0]]
    if first_col and sum(1 for c in first_col if _CELL_REF_RE.match(c.strip())) >= max(1, len(first_col) // 3):
        return False
    bad = sum(1 for r in rows for c in r if c and _BAD_CELL_RE.search(c))
    if bad / max(1, nonempty) > 0.2:
        return False
    lengths = [len(c) for r in rows for c in r if c]
    if lengths and sum(lengths) / len(lengths) > 500:
        return False
    # 单元格里塞了很多行、或靠前的行空缺过多，通常是合并单元格/折行导致的错位，
    # 硬转成表格反而难读，此时放弃还原（保留为正文并提示）
    line_counts = [c.count("\n") + 1 for r in rows for c in r if c]
    if line_counts and (max(line_counts) > 6 or sum(line_counts) / len(line_counts) > 1.7):
        return False
    for r in rows[:2]:
        cells = r + [None] * (ncols - len(r))
        if sum(1 for c in cells if c) < max(1, int(ncols * 0.6)):
            return False
    for c in rows[0]:
        if c and c.rstrip().lower().endswith(("/", " and", " or", " of", " the")):
            return False
    # 过高且过空的表格多半是全页文字被误检
    if bbox and (bbox[3] - bbox[1]) > page_height * 0.85 and nonempty / max(1, total) < 0.7:
        return False
    return True


def _render_table(rows: list[list[str | None]]) -> str:
    ncols = max(len(r) for r in rows)
    norm = [list(r) + [None] * (ncols - len(r)) for r in rows]
    has_none = any(c is None for r in norm for c in r)
    if has_none:
        out = ["<table>"]
        for ri, r in enumerate(norm):
            tag = "th" if ri == 0 else "td"
            cells = "".join(
                f"<{tag}>{html.escape(c).replace(chr(10), '<br>') if c else ''}</{tag}>" for c in r
            )
            out.append(f"<tr>{cells}</tr>")
        out.append("</table>")
        return "\n".join(out)
    def fmt(c: str | None) -> str:
        s = (c or "").replace("|", "\\|").replace("\n", "<br>")
        return s
    head = "| " + " | ".join(fmt(c) for c in norm[0]) + " |"
    sep = "| " + " | ".join("---" for _ in range(ncols)) + " |"
    body = ["| " + " | ".join(fmt(c) for c in r) + " |" for r in norm[1:]]
    return "\n".join([head, sep] + body)


def detect_tables(page, page_no: int) -> tuple[list[TableItem], int]:
    """检测数字页面中的有线表格。返回 (已还原表格, 被放弃的疑似表格数)。"""
    try:
        if len(page.get_drawings()) < 4:
            return [], 0
    except Exception:
        return [], 0
    try:
        finder = page.find_tables(strategy="lines_strict")
    except Exception:
        try:
            finder = page.find_tables()
        except Exception:
            return [], 0
    accepted: list[TableItem] = []
    rejected = 0
    for tab in getattr(finder, "tables", []):
        bbox = tuple(float(v) for v in tab.bbox)
        try:
            raw_rows = tab.extract()
        except Exception:
            rejected += 1
            continue
        rows = [[_clean_cell(c) for c in row] for row in raw_rows]
        if not _valid_table(rows, page.rect.height, bbox):
            # 只有像表格（至少 2 行 2 列）却被放弃的才计入提示
            if len(rows) >= 2 and rows and max(len(r) for r in rows) >= 2:
                rejected += 1
            continue
        md = _render_table(rows)
        accepted.append(
            TableItem(
                bbox=bbox,
                markdown=md,
                rows=len(rows),
                cols=max(len(r) for r in rows),
                page=page_no,
            )
        )
    return accepted, rejected


def remove_lines_in_tables(lines: list[Line], tables: list[TableItem], pad: float = 2.0) -> list[Line]:
    if not tables:
        return lines
    out: list[Line] = []
    for ln in lines:
        cy = (ln.y0 + ln.y1) / 2.0
        cx = (ln.x0 + ln.x1) / 2.0
        inside = False
        for tb in tables:
            if tb.x0 - pad <= cx <= tb.x1 + pad and tb.y0 - pad <= cy <= tb.y1 + pad:
                inside = True
                break
        if not inside:
            out.append(ln)
    return out


def render_clip(page, bbox: BBox, out_path, dpi: int = 170) -> bool:
    """把页面某区域渲染成 PNG 保存。"""
    rect = pymupdf.Rect(bbox) & page.rect
    if rect.is_empty or rect.width < 4 or rect.height < 4:
        return False
    pix = page.get_pixmap(clip=rect, dpi=dpi, alpha=False)
    pix.save(str(out_path))
    return True
