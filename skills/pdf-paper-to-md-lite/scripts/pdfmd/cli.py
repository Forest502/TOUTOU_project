"""命令行入口：pdfmd <pdf/文件夹> [选项]，或 pdfmd gui。"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from . import APP_NAME, __version__
from .pipeline import (
    BatchSummary,
    ConvertOptions,
    allocate_output_dir,
    collect_pdfs,
    convert_pdf,
)


def _reconfigure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="pdfmd",
        description="轻量级 PDF 论文转 Markdown 工具（PyMuPDF + 规则 + 可选轻量 OCR）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "示例：\n"
            "  pdfmd paper.pdf                     转换单篇论文\n"
            "  pdfmd sample -o output              转换文件夹里的 PDF\n"
            "  pdfmd sample -o output --recursive  递归转换子文件夹\n"
            "  pdfmd gui                           打开桌面界面\n"
        ),
    )
    p.add_argument("input", nargs="?", help="PDF 文件、包含 PDF 的文件夹，或 gui")
    p.add_argument("-o", "--output", default="output", help="输出根目录（默认：output）")
    p.add_argument("--recursive", action="store_true", help="输入为文件夹时递归查找子文件夹")
    p.add_argument(
        "--ocr-engine",
        choices=["auto", "rapidocr", "tesseract", "none"],
        default="auto",
        help="扫描页使用的 OCR 引擎（默认 auto：优先 RapidOCR，其次 Tesseract）",
    )
    p.add_argument("--no-ocr", action="store_true", help="禁用 OCR，跳过无文本层的页面")
    p.add_argument("--dpi", type=int, default=200, help="OCR 渲染分辨率（默认 200）")
    p.add_argument("--no-tables", action="store_true", help="不检测表格")
    p.add_argument("--no-frontmatter", action="store_true", help="Markdown 顶部不输出 YAML 元信息")
    p.add_argument("--overwrite", action="store_true", help="覆盖已存在的输出（默认跳过）")
    p.add_argument("--max-pages", type=int, default=0, help="只处理前 N 页（调试用，默认全部）")
    p.add_argument("--quiet", action="store_true", help="只输出错误与最终汇总")
    p.add_argument("-V", "--version", action="version", version=f"pdfmd {__version__}")
    return p


def _print_result(res, quiet: bool) -> None:
    if res.skipped:
        if not quiet:
            print(f"[跳过] {res.source} 已转换过")
        return
    name = Path(res.source).name
    if not res.ok:
        print(f"[失败] {name}: {res.error}")
        return
    print(f"[完成] {name} -> {res.md_path}  ({res.elapsed:.1f}s)")
    for w in res.warnings:
        print(f"       ! {w}")
    if not quiet and res.stats:
        s = res.stats
        print(
            f"       页数 {res.pages}（OCR {res.ocr_pages}）| 段落 {s.get('paragraphs', 0)} | 标题 {s.get('headings', 0)}"
            f" | 表格 {s.get('tables', 0)} | 图片 {s.get('images', 0)} | 疑似公式 {s.get('suspected_formulas', 0)}"
        )


def run_batch(input_path: str, args) -> int:
    output_root = Path(args.output)
    try:
        pdfs = collect_pdfs(input_path, recursive=args.recursive)
    except FileNotFoundError as exc:
        print(f"错误：{exc}")
        return 2
    if not pdfs:
        print(f"在 {input_path} 中没有找到 PDF 文件")
        return 2
    opts = ConvertOptions(
        output_root=str(output_root),
        ocr_enabled=not args.no_ocr,
        ocr_engine="none" if args.no_ocr else args.ocr_engine,
        ocr_dpi=args.dpi,
        detect_tables=not args.no_tables,
        frontmatter=not args.no_frontmatter,
        overwrite=args.overwrite,
        max_pages=args.max_pages,
    )
    log = None if args.quiet else (lambda msg: print(msg, flush=True))
    summary = BatchSummary()
    used: set[str] = set()
    t0 = time.time()
    for idx, pdf in enumerate(pdfs, 1):
        if not args.quiet:
            print(f"\n[{idx}/{len(pdfs)}] {pdf}")
        stem, out_dir = allocate_output_dir(output_root, pdf, used)
        md_path = out_dir / f"{pdf.stem}.md"
        if md_path.exists() and not opts.overwrite:
            from .models import ConversionResult

            r = ConversionResult(source=str(pdf), skipped=True, title=pdf.stem, md_path=str(md_path))
        else:
            # OCR 引擎在 convert_pdf 内按需创建，create_ocr_engine 内部做了进程级缓存
            r = convert_pdf(pdf, out_dir, opts, log=log)
        summary.results.append(r)
        _print_result(r, args.quiet)

    elapsed = time.time() - t0
    print(
        f"\n全部完成：共 {len(pdfs)} 篇，成功 {summary.converted}，跳过 {summary.skipped}，失败 {summary.failed}，用时 {elapsed:.1f}s"
    )
    print(f"输出目录：{output_root.resolve()}")
    return 0 if summary.failed == 0 else 1


def main(argv: list[str] | None = None) -> int:
    _reconfigure_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.input is None or args.input.lower() == "gui":
        from .gui import launch_gui

        launch_gui()
        return 0
    return run_batch(args.input, args)


if __name__ == "__main__":
    raise SystemExit(main())
