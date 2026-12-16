"""转换主流程：预检 -> 抽取/OCR -> 版面排序 -> 结构识别 -> 输出 Markdown。"""
from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf

from .figures import capture_ocr_page_figures
from .extract import (
    MIN_PAGE_TEXT,
    detect_tables,
    extract_digital_page,
    preflight,
    remove_lines_in_tables,
    render_clip,
)
from .layout import ocr_line_stats
from .models import ConversionResult, ImageItem, Line, PageData, Paragraph, TableItem
from .ocr import (
    BaseOCR,
    OCRError,
    create_ocr_engine,
    ocr_engine_hint,
    recognize_page,
)
from .render import build_meta, render_markdown
from .structure import (
    classify_units,
    compute_body_size,
    extract_title,
    filter_boilerplate_lines,
    filter_watermarks,
    make_units,
    order_pages,
    strip_running_headers_footers,
)
from .textutil import clean_text


@dataclass
class ConvertOptions:
    output_root: str = "output"
    ocr_enabled: bool = True
    ocr_engine: str = "auto"  # auto | rapidocr | tesseract | none
    ocr_dpi: int = 200
    detect_tables: bool = True
    frontmatter: bool = True
    overwrite: bool = False
    image_dpi: int = 170
    max_pages: int = 0
    keep_ocr_cache: bool = False  # 预留


@dataclass
class BatchSummary:
    results: list[ConversionResult] = field(default_factory=list)

    @property
    def converted(self) -> int:
        return sum(1 for r in self.results if r.ok and not r.skipped)

    @property
    def skipped(self) -> int:
        return sum(1 for r in self.results if r.skipped)

    @property
    def failed(self) -> int:
        return sum(1 for r in self.results if not r.ok)


def collect_pdfs(input_path: str | os.PathLike, recursive: bool = False) -> list[Path]:
    p = Path(input_path)
    if p.is_file():
        return [p]
    if not p.is_dir():
        raise FileNotFoundError(f"输入路径不存在：{p}")
    pattern = "**/*.pdf" if recursive else "*.pdf"
    files = [f for f in p.glob(pattern) if f.is_file()]
    return sorted(files, key=lambda f: [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", str(f))])


def allocate_output_dir(output_root: str | os.PathLike, pdf_path: str | os.PathLike, used: set[str]) -> tuple[str, Path]:
    base = Path(pdf_path).stem.strip() or "paper"
    stem = base
    n = 2
    while stem.lower() in used:
        stem = f"{base}_{n}"
        n += 1
    used.add(stem.lower())
    return stem, Path(output_root) / stem


def _fallback_title(pdf_path: str | os.PathLike, metadata: dict) -> str:
    stem = Path(pdf_path).stem.strip() or "paper"
    meta_title = clean_text(str((metadata or {}).get("title") or ""))
    bad_markers = ("microsoft", "print to pdf", "untitled", "无标题", ".doc", ".pdf", "...", "…")
    if len(meta_title) >= 8 and not any(m in meta_title.lower() for m in bad_markers):
        return meta_title
    return stem


def _clean_caption_alt(text: str) -> str:
    t = re.sub(r"\s+", " ", clean_text(text))
    return t[:120]


def convert_pdf(
    pdf_path: str | os.PathLike,
    output_dir: str | os.PathLike,
    options: ConvertOptions | None = None,
    log=None,
    ocr_engine: BaseOCR | None = None,
) -> ConversionResult:
    options = options or ConvertOptions()
    pdf_path = Path(pdf_path)
    out_dir = Path(output_dir)
    md_path = out_dir / f"{pdf_path.stem}.md"
    res = ConversionResult(source=str(pdf_path), md_path=str(md_path), images_dir=str(out_dir / "images"))

    def emit(msg: str) -> None:
        if log:
            try:
                log(msg)
            except Exception:
                pass

    if md_path.exists() and not options.overwrite:
        res.skipped = True
        res.title = pdf_path.stem
        emit(f"跳过（已存在）：{pdf_path.name}")
        return res

    t0 = time.time()
    warnings: list[str] = []
    try:
        doc = pymupdf.open(str(pdf_path))
    except Exception as exc:
        res.ok = False
        res.error = f"无法打开 PDF：{exc}"
        return res
    if getattr(doc, "needs_pass", False):
        doc.close()
        res.ok = False
        res.error = "PDF 已加密，需要密码，无法转换"
        return res
    if not getattr(doc, "is_pdf", True):
        doc.close()
        res.ok = False
        res.error = "不是有效的 PDF 文件"
        return res

    created_out = False
    try:
        infos = preflight(doc)
        total_pages = len(infos)
        if options.max_pages and options.max_pages > 0:
            infos = infos[: options.max_pages]
        n_pages = len(infos)
        page_infos = {info.number: info for info in infos}
        res.pages = n_pages
        ocr_page_nums = [i.number for i in infos if i.kind == "ocr"]
        digital_nums = [i.number for i in infos if i.kind == "digital"]
        blank_nums = [i.number for i in infos if i.kind == "blank"]
        if options.max_pages and options.max_pages < total_pages:
            warnings.append(f"调试模式：仅处理前 {n_pages} 页（共 {total_pages} 页）")

        # OCR 引擎准备
        engine = ocr_engine
        use_ocr = options.ocr_enabled and options.ocr_engine != "none" and bool(ocr_page_nums)
        if use_ocr and engine is None:
            try:
                engine = create_ocr_engine(options.ocr_engine)
            except OCRError as exc:
                warnings.append(str(exc))
                engine = None
        ocr_available = engine is not None

        if ocr_page_nums:
            if not use_ocr or not ocr_available:
                warnings.append(
                    f"检测到 {len(ocr_page_nums)} 页无文本层（扫描/轮廓页），但未启用或未找到可用的 OCR 引擎，已跳过这些页面"
                )
            else:
                emit(f"  {pdf_path.name}: {len(ocr_page_nums)}/{n_pages} 页需要 OCR（{ocr_engine_hint(engine)}），速度较慢…")

        pages: list[PageData] = []
        rejected_tables = 0
        ocr_skipped = 0
        ocr_low_conf_lines = 0
        ocr_total_lines = 0
        vector_figure_pages: list[int] = []
        ocr_conf_weighted = 0.0

        for info in infos:
            page = doc[info.number - 1]
            pd = PageData(number=info.number, width=info.width, height=info.height, kind=info.kind)
            if info.kind == "digital":
                lines, images = extract_digital_page(page, info.number)
                if options.detect_tables:
                    tables, rej = detect_tables(page, info.number)
                    rejected_tables += rej
                    if tables:
                        lines = remove_lines_in_tables(lines, tables)
                    items = lines + images + list(tables)
                else:
                    items = lines + images
                # 矢量图形提示：绘图指令很多但未导出任何图片
                if not images and len(page.get_drawings()) >= 120 and (page.rect.width * page.rect.height) > 0:
                    vector_figure_pages.append(info.number)
                pd.items = items
                emit(f"  {pdf_path.name}: 第 {info.number}/{n_pages} 页 文本层")
            elif info.kind == "ocr":
                if use_ocr and ocr_available and engine is not None:
                    try:
                        r = recognize_page(page, engine, options.ocr_dpi)
                    except OCRError as exc:
                        warnings.append(f"第 {info.number} 页 OCR 失败：{exc}")
                        r = None
                    if r is not None:
                        pd.items = list(r.lines)
                        pd.ocr_lines = len(r.lines)
                        pd.ocr_conf_avg = r.avg_conf
                        ocr_total_lines += len(r.lines)
                        ocr_conf_weighted += r.avg_conf * max(1, len(r.lines))
                        ocr_low_conf_lines += sum(1 for ln in r.lines if ln.conf < 0.8)
                        if not r.lines:
                            ocr_skipped += 1
                        emit(f"  {pdf_path.name}: 第 {info.number}/{n_pages} 页 OCR（{len(r.lines)} 行）")
                else:
                    ocr_skipped += 1
            else:
                emit(f"  {pdf_path.name}: 第 {info.number}/{n_pages} 页 空白，跳过")
            pages.append(pd)

        ocr_done = [p for p in pages if p.kind == "ocr" and p.ocr_lines > 0]
        res.ocr_pages = len(ocr_done)

        # 文档级清理
        body_size = compute_body_size(pages)
        filter_watermarks(pages, body_size)
        strip_running_headers_footers(pages, body_size, n_pages=n_pages)
        filter_boilerplate_lines(pages)

        # 版面排序与段落合并
        ocr_lines = [list(p.items) for p in pages if p.kind == "ocr"]
        ocr_lines = [[it for it in lst if isinstance(it, Line)] for lst in ocr_lines]
        ocr_med_h, ocr_med_step = ocr_line_stats(ocr_lines) if ocr_done else (0.0, 0.0)
        order_pages(pages)
        make_units(pages, ocr_med_h, ocr_med_step)

        # 标题与刊头清理
        title = extract_title(pages, body_size)
        if not title:
            title = _fallback_title(pdf_path, doc.metadata or {})
            if not any(isinstance(u, Paragraph) and u.kind == "title" for p in pages for u in p.units):
                warnings.append("未能在首页自动识别论文标题，已使用文件名/PDF 元数据作为标题")
        res.title = title

        stats = classify_units(pages, body_size)

        # OCR 页面：以图/表标题为锚点截取图、表区域，移除图内碎片文字
        captured_regions: list[str] = []
        for pg in pages:
            if pg.kind == "ocr" and pg.units:
                try:
                    n_cap, notes = capture_ocr_page_figures(doc[pg.number - 1], pg)
                except Exception as exc:  # 截图失败不影响文字转换
                    n_cap, notes = 0, []
                    warnings.append(f"第 {pg.number} 页图表截取失败：{exc}")
                if n_cap:
                    captured_regions.extend(notes)

        # 数字页面的图片：就近关联图注作为 Markdown alt 文本
        for pg in pages:
            us = pg.units
            for i, u in enumerate(us):
                if isinstance(u, ImageItem) and not u.caption:
                    for delta in (1, -1, 2, -2):
                        j = i + delta
                        if 0 <= j < len(us):
                            v = us[j]
                            if isinstance(v, Paragraph) and v.kind == "caption":
                                u.caption = _clean_caption_alt(v.text)
                                break

        # 质量提示
        ocr_avg = (ocr_conf_weighted / ocr_total_lines) if ocr_total_lines else 1.0
        if ocr_total_lines and (ocr_avg < 0.88 or ocr_low_conf_lines / ocr_total_lines > 0.2):
            warnings.append(
                f"OCR 平均置信度 {ocr_avg:.2f}，有 {ocr_low_conf_lines}/{ocr_total_lines} 行低于 0.80，建议抽查正文"
            )
        if stats.get("suspected_formulas"):
            fpages = "、".join(str(p) for p, _ in stats.get("formula_pages", [])[:12])
            if len(stats.get("formula_pages", [])) > 12:
                fpages += " 等"
            warnings.append(
                f"检测到 {stats['suspected_formulas']} 处疑似独立公式（页面：{fpages}），"
                "轻量模式保留原始字符、未转 LaTeX，请人工核对"
            )
        if rejected_tables:
            warnings.append(f"检测到 {rejected_tables} 个疑似表格区域未能可靠还原为表格，已保留为普通文本，请核对")
        if vector_figure_pages:
            pgs = "、".join(str(p) for p in vector_figure_pages[:12])
            if len(vector_figure_pages) > 12:
                pgs += " 等"
            warnings.append(f"第 {pgs} 页包含未嵌入的矢量图形，未作为图片导出，请核对原文图表")
        if ocr_done:
            if engine is not None and engine.name == "tesseract" and not engine.supports_chinese:
                warnings.append(
                    "当前 OCR 使用 Tesseract 且未安装中文语言包（chi_sim）；如为中文扫描件，请安装 chi_sim 或改用 RapidOCR"
                )
            if captured_regions:
                warnings.append(
                    f"扫描/无文本层页面正文来自 OCR；图/表以页面截图保留（共 {len(captured_regions)} 处，未做内容识别），"
                    "公式请对照原文核对"
                )
            else:
                warnings.append("扫描/无文本层页面仅做文字 OCR，公式、表格与插图未做结构化还原，建议对照原文核对")
        if ocr_skipped and ocr_page_nums and not ocr_done:
            warnings.append(f"有 {ocr_skipped} 页扫描页未转换")

        # 图片导出（数字页的嵌入图 + OCR 页的图表截图）
        images_written = 0
        failed_images: set[int] = set()
        for pg in pages:
            pdf_page = doc[pg.number - 1]
            for u in pg.units:
                if not isinstance(u, ImageItem):
                    continue
                rel = u.rel_path
                target = out_dir / rel
                if not created_out:
                    out_dir.mkdir(parents=True, exist_ok=True)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    created_out = True
                target.parent.mkdir(parents=True, exist_ok=True)
                try:
                    if render_clip(pdf_page, u.bbox, target, dpi=options.image_dpi):
                        images_written += 1
                    else:
                        failed_images.add(id(u))
                except Exception:
                    failed_images.add(id(u))
        if failed_images:
            for pg in pages:
                pg.units = [u for u in pg.units if id(u) not in failed_images]

        # 统计
        n_chars = 0
        n_paras = 0
        n_headings = 0
        n_tables = 0
        n_images = 0
        for pg in pages:
            for u in pg.units:
                if isinstance(u, Paragraph):
                    if u.kind in ("body", "list", "caption"):
                        n_chars += len(u.text)
                    if u.kind not in ("title", "skip"):
                        n_paras += 1
                    if u.kind == "heading":
                        n_headings += 1
                        n_chars += len(u.text)
                elif isinstance(u, TableItem):
                    n_tables += 1
                elif isinstance(u, ImageItem):
                    n_images += 1
        full_stats = {
            "paragraphs": n_paras,
            "headings": n_headings,
            "tables": n_tables,
            "images": n_images,
            "chars": n_chars,
            "suspected_formulas": int(stats.get("suspected_formulas", 0)),
            "formula_pages": [p for p, _ in stats.get("formula_pages", [])],
            "references_found": bool(stats.get("references_found", False)),
            "ocr_avg_conf": round(ocr_avg, 3) if ocr_total_lines else None,
            "body_font_size": round(body_size, 2),
            "ocr_captured_regions": captured_regions,
        }
        meta = build_meta(
            title=title,
            source_path=pdf_path.name,
            pages=n_pages,
            ocr_pages=res.ocr_pages,
            engine_desc=ocr_engine_hint(engine) if ocr_done else "未使用",
            warnings=warnings,
            stats=full_stats,
            elapsed=time.time() - t0,
            output_dir=str(out_dir),
        )
        md = render_markdown(pages, title, meta, with_frontmatter=options.frontmatter)
        out_dir.mkdir(parents=True, exist_ok=True)
        md_path.write_text(md, encoding="utf-8")
        (out_dir / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        res.md_path = str(md_path)
        res.warnings = warnings
        res.stats = full_stats
        res.elapsed = time.time() - t0
        return res
    except Exception as exc:  # 单篇失败不影响批量
        res.ok = False
        res.error = f"{type(exc).__name__}: {exc}"
        res.elapsed = time.time() - t0
        res.warnings = warnings
        return res
    finally:
        try:
            doc.close()
        except Exception:
            pass
