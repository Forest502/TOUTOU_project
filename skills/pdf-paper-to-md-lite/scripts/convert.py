#!/usr/bin/env python
"""pdfmd 命令行入口（打包进 skills 目录后的便捷脚本）。

用法与 `python -m pdfmd` 完全一致：
    python scripts/convert.py paper.pdf
    python scripts/convert.py ./papers -o output --recursive
    python scripts/convert.py gui
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from pdfmd.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
