#!/usr/bin/env python
"""pdfmd 桌面界面入口（打包进 skills 目录后的便捷脚本）。"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from pdfmd.gui import launch_gui  # noqa: E402

if __name__ == "__main__":
    launch_gui()
