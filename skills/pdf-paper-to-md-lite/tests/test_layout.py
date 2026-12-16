import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))

import unittest

from pdfmd.layout import build_units, xy_cut
from pdfmd.models import ImageItem, Line, Paragraph


def mk(text, x0, y0, x1, y1, *, block=None, source="text", size=10.0, bold=False):
    return Line(text=text, bbox=(x0, y0, x1, y1), size=size, bold=bold, source=source, block_id=block)


def texts(units):
    return [u.text for u in units if isinstance(u, Paragraph)]


class XYCutTests(unittest.TestCase):
    def test_title_then_two_columns(self):
        items = [
            mk("A Long Paper Title Spanning The Whole Width", 40, 60, 560, 80, block=0, size=18),
            mk("left one", 40, 120, 280, 132, block=1),
            mk("left two", 40, 134, 280, 146, block=2),
            mk("right one", 310, 120, 550, 132, block=3),
            mk("right two", 310, 134, 550, 146, block=4),
        ]
        leaves = xy_cut(items, 595, 842)
        flat = [it.text for leaf in leaves for it in leaf]
        self.assertEqual(flat, ["A Long Paper Title Spanning The Whole Width", "left one", "left two", "right one", "right two"])

    def test_sidebar_and_main(self):
        items = [
            mk("Received: 5 January 2023", 40, 230, 140, 240),
            mk("Accepted: 24 May 2023", 40, 250, 140, 260),
            mk("Published online: 10 July", 40, 270, 150, 280),
            mk("Main text line one spans the right area", 220, 230, 560, 242),
            mk("Main text line two spans the right area", 220, 244, 560, 256),
            mk("Main text line three spans the right area", 220, 258, 560, 270),
        ]
        leaves = xy_cut(items, 595, 842)
        flat = [it.text for leaf in leaves for it in leaf]
        self.assertTrue(all(s.startswith(("Received", "Accepted", "Published")) for s in flat[:3]))
        self.assertTrue(all(s.startswith("Main text") for s in flat[3:]))

    def test_soft_vertical_cut_with_protruding_label(self):
        items = [
            mk("left 1", 40, 120, 280, 132),
            mk("left 2", 40, 134, 280, 146),
            mk("left 3", 40, 148, 280, 160),
            mk("left 4", 40, 162, 280, 174),
            mk("label crossing the gutter", 265, 190, 335, 202),
            mk("right 1", 310, 120, 550, 132),
            mk("right 2", 310, 134, 550, 146),
            mk("right 3", 310, 148, 550, 160),
            mk("right 4", 310, 162, 550, 174),
        ]
        leaves = xy_cut(items, 595, 842)
        flat = [it.text for leaf in leaves for it in leaf]
        left_order = [t for t in flat if t.startswith("left")]
        right_order = [t for t in flat if t.startswith("right")]
        self.assertEqual(left_order, ["left 1", "left 2", "left 3", "left 4"])
        self.assertEqual(right_order, ["right 1", "right 2", "right 3", "right 4"])
        # 左栏整体在右栏之前（跨栏的突出标签按中心点归入某一侧）
        self.assertLess(max(flat.index(t) for t in left_order), min(flat.index(t) for t in right_order))

    def test_single_column_order(self):
        items = [mk("line b", 40, 140, 550, 152), mk("line a", 40, 120, 550, 132)]
        leaves = xy_cut(items, 595, 842)
        self.assertEqual([it.text for leaf in leaves for it in leaf], ["line a", "line b"])


class BuildUnitsTests(unittest.TestCase):
    def test_block_id_boundary_and_dehyphenation(self):
        lines = [
            mk("Heat–related chal-", 40, 120, 550, 132, block=1),
            mk("lenges are increasing.", 40, 134, 550, 146, block=1),
            mk("A second paragraph starts here.", 40, 148, 550, 160, block=2),
        ]
        units = build_units([lines], 1)
        self.assertEqual(len(units), 2)
        self.assertEqual(units[0].text, "Heat–related challenges are increasing.")
        self.assertEqual(units[1].text, "A second paragraph starts here.")

    def test_ocr_gap_splits_paragraphs(self):
        lines = [
            mk("First paragraph line one", 40, 120, 280, 130, source="ocr"),
            mk("first paragraph line two.", 40, 130.5, 280, 141, source="ocr"),
            mk("Second paragraph starts after a gap.", 40, 149, 280, 159.5, source="ocr"),
            mk("second paragraph continues.", 40, 159.5, 280, 170, source="ocr"),
        ]
        units = build_units([lines], 1, ocr_med_height=10.5, ocr_med_step=10.0)
        self.assertEqual(len(units), 2)
        self.assertTrue(units[0].text.startswith("First paragraph"))
        self.assertTrue(units[1].text.startswith("Second paragraph"))

    def test_ocr_large_title_lines_not_split(self):
        lines = [
            mk("Heat-related mortality in Europe during the", 37, 135, 547, 168, source="ocr"),
            mk("summer of 2022", 36, 164, 230, 192, source="ocr"),
            mk("Authors and affiliations follow here", 215, 230, 520, 244, source="ocr"),
        ]
        units = build_units([lines], 1, ocr_med_height=11.0, ocr_med_step=10.5)
        self.assertEqual(len(units), 2)
        self.assertEqual(units[0].text, "Heat-related mortality in Europe during the summer of 2022")

    def test_image_placed_between_paragraphs(self):
        img = ImageItem(bbox=(100, 180, 400, 300), rel_path="images/fig_p01_1.png")
        lines = [
            mk("Text above the figure.", 40, 120, 550, 132, block=1),
            mk("Text below the figure.", 40, 320, 550, 332, block=2),
        ]
        # 手动构造一个叶子，模拟图中图注未切开的情况
        units = build_units([[lines[0], img, lines[1]]], 1)
        self.assertEqual(len(units), 3)
        self.assertIsInstance(units[1], ImageItem)


if __name__ == "__main__":
    unittest.main()
