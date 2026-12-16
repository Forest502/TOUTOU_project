"""内部数据结构：文本行、图片、表格、段落。"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional, Union

BBox = tuple[float, float, float, float]


def _union(boxes: list[BBox]) -> BBox:
    return (
        min(b[0] for b in boxes),
        min(b[1] for b in boxes),
        max(b[2] for b in boxes),
        max(b[3] for b in boxes),
    )


@dataclass
class Line:
    """一行文本（来自 PDF 文本层或 OCR）。"""

    text: str
    bbox: BBox
    size: float = 10.0
    bold: bool = False
    italic: bool = False
    conf: float = 1.0
    source: str = "text"  # "text" | "ocr"
    block_id: Optional[int] = None

    @property
    def x0(self) -> float:
        return self.bbox[0]

    @property
    def y0(self) -> float:
        return self.bbox[1]

    @property
    def x1(self) -> float:
        return self.bbox[2]

    @property
    def y1(self) -> float:
        return self.bbox[3]

    @property
    def width(self) -> float:
        return self.bbox[2] - self.bbox[0]

    @property
    def height(self) -> float:
        return self.bbox[3] - self.bbox[1]

    @property
    def cx(self) -> float:
        return (self.bbox[0] + self.bbox[2]) / 2.0

    @property
    def cy(self) -> float:
        return (self.bbox[1] + self.bbox[3]) / 2.0


@dataclass
class ImageItem:
    """需要导出为图片文件的区域。"""

    bbox: BBox
    rel_path: str  # 相对 md 的路径，如 images/fig_p03_1.png
    caption: str = ""

    @property
    def x0(self) -> float:
        return self.bbox[0]

    @property
    def y0(self) -> float:
        return self.bbox[1]

    @property
    def x1(self) -> float:
        return self.bbox[2]

    @property
    def y1(self) -> float:
        return self.bbox[3]

    @property
    def cx(self) -> float:
        return (self.bbox[0] + self.bbox[2]) / 2.0

    @property
    def cy(self) -> float:
        return (self.bbox[1] + self.bbox[3]) / 2.0


@dataclass
class TableItem:
    """已结构化的表格。"""

    bbox: BBox
    markdown: str
    rows: int = 0
    cols: int = 0
    page: int = 0

    @property
    def x0(self) -> float:
        return self.bbox[0]

    @property
    def y0(self) -> float:
        return self.bbox[1]

    @property
    def x1(self) -> float:
        return self.bbox[2]

    @property
    def y1(self) -> float:
        return self.bbox[3]

    @property
    def cx(self) -> float:
        return (self.bbox[0] + self.bbox[2]) / 2.0

    @property
    def cy(self) -> float:
        return (self.bbox[1] + self.bbox[3]) / 2.0


LayoutItem = Union[Line, ImageItem, TableItem]


@dataclass
class Paragraph:
    """连续的若干文本行，或一个图片/表格占位块。"""

    lines: list[Line] = field(default_factory=list)
    bbox: BBox = (0.0, 0.0, 0.0, 0.0)
    kind: str = "body"  # title | heading | body | caption | list
    level: int = 0  # heading 级别（2~4）
    text: str = ""
    page: int = 0
    size: float = 0.0
    bold: bool = False
    source: str = "text"
    is_ocr: bool = False
    in_references: bool = False

    @property
    def x0(self) -> float:
        return self.bbox[0]

    @property
    def y0(self) -> float:
        return self.bbox[1]

    @property
    def x1(self) -> float:
        return self.bbox[2]

    @property
    def y1(self) -> float:
        return self.bbox[3]

    @property
    def cx(self) -> float:
        return (self.bbox[0] + self.bbox[2]) / 2.0

    @property
    def n_lines(self) -> int:
        return len(self.lines)

    @classmethod
    def from_lines(
        cls,
        lines: list[Line],
        text: str,
        page: int,
        doc_index: int = 0,
    ) -> "Paragraph":
        weights: dict[float, int] = {}
        bold_chars = 0
        total_chars = 0
        for ln in lines:
            n = max(1, len(ln.text.strip()))
            key = round(ln.size, 1)
            weights[key] = weights.get(key, 0) + n
            total_chars += n
            if ln.bold:
                bold_chars += n
        size = max(weights.items(), key=lambda kv: (kv[1], kv[0]))[0] if weights else 0.0
        first = lines[0] if lines else None
        return cls(
            lines=list(lines),
            bbox=_union([ln.bbox for ln in lines]) if lines else (0, 0, 0, 0),
            text=text,
            page=page,
            size=size,
            bold=bool(first and first.bold and bold_chars >= total_chars * 0.6) if total_chars else False,
            source=first.source if first else "text",
            is_ocr=bool(first and first.source == "ocr"),
            # doc_index 仅用于调试排序，不参与输出
        )


@dataclass
class PageData:
    number: int  # 1-based
    width: float
    height: float
    kind: str = "digital"  # digital | ocr | blank
    items: list[LayoutItem] = field(default_factory=list)
    leaves: list[list[LayoutItem]] = field(default_factory=list)
    units: list[Union[Paragraph, ImageItem, TableItem]] = field(default_factory=list)
    ocr_conf_avg: float = 1.0
    ocr_lines: int = 0


@dataclass
class ConversionResult:
    source: str
    ok: bool = True
    skipped: bool = False
    error: str = ""
    title: str = ""
    md_path: str = ""
    images_dir: str = ""
    pages: int = 0
    ocr_pages: int = 0
    elapsed: float = 0.0
    warnings: list[str] = field(default_factory=list)
    stats: dict = field(default_factory=dict)
