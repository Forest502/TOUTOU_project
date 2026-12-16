import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))

import unittest

import pymupdf

from pdfmd.figures import _ends_sentence, _is_continuation_start, capture_ocr_page_figures
from pdfmd.models import ImageItem, Line, PageData, Paragraph


def P(lines, kind="body"):
    """lines: [(text, x0, y0, x1, y1), ...] 均为 OCR 行。"""
    ls = [Line(text=t, bbox=(x0, y0, x1, y1), size=y1 - y0, source="ocr") for t, x0, y0, x1, y1 in lines]
    text = " ".join(t for t, *_ in lines)
    p = Paragraph.from_lines(ls, text, page=1)
    p.kind = kind
    return p


class ContinuationHelperTests(unittest.TestCase):
    def test_ends_sentence(self):
        self.assertTrue(_ends_sentence("during the summer of 2022."))
        self.assertFalse(_ends_sentence("relative risk of death and"))

    def test_continuation_start(self):
        self.assertTrue(_is_continuation_start("mortality (weekly deaths) aggregated over", False))
        self.assertFalse(_is_continuation_start("mortality (weekly deaths) aggregated over", True))
        self.assertTrue(_is_continuation_start("80+ (black) years (b), together with", False))
        self.assertTrue(_is_continuation_start("b, Relationship between summer mean temperature", True))


class CaptureTests(unittest.TestCase):
    def _page(self):
        doc = pymupdf.open()
        page = doc.new_page(width=595, height=842)
        # 模拟图：一块深色矩形（y 140~300）
        page.draw_rect(pymupdf.Rect(80, 140, 520, 300), color=(0, 0, 0), fill=(0.4, 0.4, 0.4))
        return doc, page

    def test_capture_figure_and_remove_fragments(self):
        doc, page = self._page()
        pd = PageData(number=1, width=595, height=842, kind="ocr")
        frag1 = P([("Axis label", 100, 180, 160, 190)])
        frag2 = P([("1.0 -0.5 0.0", 200, 250, 280, 260)])
        caption = P([("Fig. 1. A test figure caption for layout detection.", 40, 310, 555, 322)], kind="caption")
        body1 = P(
            [
                ("This is the first body paragraph line with enough characters to look like real text.", 40, 360, 555, 372),
                ("This is the second line of the same body paragraph for width estimation.", 40, 374, 555, 386),
            ]
        )
        body2 = P(
            [
                ("Another body paragraph follows below the figure caption in the column layout.", 40, 410, 555, 422),
                ("Its second line keeps the paragraph realistic and long enough for the heuristic.", 40, 424, 555, 436),
            ]
        )
        pd.units = [frag1, frag2, caption, body1, body2]
        n, notes = capture_ocr_page_figures(page, pd)
        self.assertEqual(n, 1)
        self.assertIsInstance(pd.units[0], ImageItem)
        img = pd.units[0]
        self.assertGreater(img.y0, 125)
        self.assertLessEqual(img.y0, 145)
        self.assertGreaterEqual(img.y1, 300)
        self.assertLessEqual(img.y1, 315)
        kinds = [type(u).__name__ for u in pd.units]
        self.assertEqual(kinds, ["ImageItem", "Paragraph", "Paragraph", "Paragraph"])
        self.assertNotIn("Axis label", " ".join(u.text for u in pd.units if isinstance(u, Paragraph)))
        self.assertIn("Fig. 1. A test figure caption", pd.units[1].text)
        doc.close()

    def test_capture_table_below_caption(self):
        doc = pymupdf.open()
        page = doc.new_page(width=595, height=842)
        # 模拟表格：横向条纹（行间有小空隙，整体与下方正文间留大空白）
        for i in range(5):
            y = 160 + i * 14
            page.draw_rect(pymupdf.Rect(60, y, 535, y + 8), color=(0, 0, 0), fill=(0.2, 0.2, 0.2))
        pd = PageData(number=1, width=595, height=842, kind="ocr")
        caption = P([("Table 1. A test table caption above the table.", 40, 130, 555, 142)], kind="caption")
        row_frag = P([("Albania 24 (-18, 67) 48 (-19, 115) 165 (75, 246) 9 (-7, 26)", 60, 162, 535, 172)])
        body = P(
            [
                ("Body text below the table begins after a clearly larger blank gap than table rows.", 40, 300, 555, 312),
                ("The second line of body text makes this paragraph wide enough for estimation.", 40, 314, 555, 326),
            ]
        )
        pd.units = [caption, row_frag, body]
        n, _ = capture_ocr_page_figures(page, pd)
        self.assertEqual(n, 1)
        self.assertIsInstance(pd.units[1], ImageItem)
        img = pd.units[1]
        self.assertGreaterEqual(img.y0, 140)
        self.assertLessEqual(img.y0, 165)
        self.assertGreaterEqual(img.y1, 223)  # 最后一行条纹 y=216..224
        self.assertLess(img.y1, 280)  # 不应把下方正文截进去
        self.assertEqual(len(pd.units), 3)
        self.assertTrue(pd.units[2].text.startswith("Body text below"))
        doc.close()


if __name__ == "__main__":
    unittest.main()
