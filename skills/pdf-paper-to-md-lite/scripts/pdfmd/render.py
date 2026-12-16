"""把结构化的页面内容渲染为 Markdown 与元数据。"""
from __future__ import annotations

import json
import re
from datetime import datetime

from .models import ImageItem, PageData, Paragraph, TableItem
from .textutil import clean_text

_BULLET_CHARS = "•●○■□▪▫◆◇➢➤✓✔·"


def _format_list(text: str) -> str:
    t = text.strip()
    if t and t[0] in _BULLET_CHARS:
        rest = t[1:].strip()
        return f"- {rest}" if rest else ""
    m = re.match(r"^[-*–—]\s+(.+)$", t)
    if m:
        return f"- {m.group(1).strip()}"
    if t.startswith("-"):
        return f"- {t.lstrip('-').strip()}"
    return t


def build_blocks(pages: list[PageData]) -> list[str]:
    blocks: list[str] = []
    for pg in pages:
        for u in pg.units:
            if isinstance(u, ImageItem):
                alt = clean_text(u.caption) or "图片"
                alt = alt.replace("]", "\\]")
                blocks.append(f"![{alt}]({u.rel_path})")
            elif isinstance(u, TableItem):
                if u.markdown.strip():
                    blocks.append(u.markdown.strip())
            elif isinstance(u, Paragraph):
                text = clean_text(u.text)
                if not text or u.kind in ("skip", "title"):
                    continue
                if u.kind == "heading":
                    level = max(2, min(4, u.level or 2))
                    text = re.sub(r"\s+", " ", text)
                    blocks.append("#" * level + " " + text)
                elif u.kind == "caption":
                    blocks.append(f"*{text}*")
                elif u.kind == "list":
                    formatted = _format_list(text)
                    if formatted:
                        blocks.append(formatted)
                else:
                    blocks.append(text)
    return blocks


def render_yaml_frontmatter(meta: dict) -> str:
    def q(s: str) -> str:
        return json.dumps(str(s), ensure_ascii=False)

    lines = ["---", f"title: {q(meta.get('title', ''))}", f"source: {q(meta.get('source', ''))}"]
    lines.append(f"pages: {int(meta.get('pages', 0))}")
    lines.append(f"converted_at: {q(meta.get('converted_at', ''))}")
    lines.append(f"engine: {q(meta.get('engine', 'lightweight'))}")
    lines.append(f"ocr_pages: {int(meta.get('ocr_pages', 0))}")
    lines.append(f"suspected_formulas: {int(meta.get('suspected_formulas', 0))}")
    warnings = meta.get("warnings") or []
    if warnings:
        lines.append("warnings:")
        for w in warnings:
            lines.append(f"  - {q(w)}")
    lines.append("---")
    return "\n".join(lines)


def render_markdown(
    pages: list[PageData],
    title: str,
    meta: dict,
    with_frontmatter: bool = True,
) -> str:
    parts: list[str] = []
    if with_frontmatter:
        parts.append(render_yaml_frontmatter(meta))
    if title:
        parts.append("# " + re.sub(r"\s+", " ", title).strip())
    parts.extend(build_blocks(pages))
    body = "\n\n".join(p for p in parts if p is not None and str(p).strip())
    body = re.sub(r"\n{3,}", "\n\n", body)
    return body.rstrip() + "\n"


def build_meta(
    *,
    title: str,
    source_path: str,
    pages: int,
    ocr_pages: int,
    engine_desc: str,
    warnings: list[str],
    stats: dict,
    elapsed: float,
    output_dir: str,
) -> dict:
    return {
        "title": title,
        "source": source_path,
        "pages": pages,
        "ocr_pages": ocr_pages,
        "engine": "lightweight (PyMuPDF + rules)",
        "ocr_engine": engine_desc,
        "converted_at": datetime.now().isoformat(timespec="seconds"),
        "elapsed_seconds": round(elapsed, 2),
        "output_dir": output_dir,
        "warnings": warnings,
        **stats,
    }
