import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))

import unittest

from pdfmd.models import Line, PageData
from pdfmd.structure import (
    classify_units,
    compute_body_size,
    extract_title,
    filter_boilerplate_lines,
    filter_watermarks,
    make_units,
    order_pages,
    strip_running_headers_footers,
)


def L(text, x0, y0, x1, y1, size=9.0, bold=False, block=None, page=1):
    return Line(
        text=text,
        bbox=(x0, y0, x1, y1),
        size=size,
        bold=bold,
        source="text",
        block_id=block if block is not None else (page * 1000 + int(y0)),
    )


def page1():
    pg = PageData(number=1, width=595, height=842)
    pg.items = [
        L("Journal of Heat | Vol. 12", 40, 20, 300, 30, size=7),
        L("Journal of Heat Research", 150, 58, 450, 72, size=14),
        L("A Study of Testing Methods", 40, 102, 420, 120, size=18, bold=True),
        L("Alice Smith and Bob Jones", 40, 132, 280, 143, size=10.5),
        L("Abstract", 40, 175, 90, 186, size=11, bold=True),
        L("This paper studies testing methods in detail.", 40, 195, 500, 204, size=9),
        L("We find that careful tests improve quality.", 40, 207, 500, 216, size=9),
        L("1. Introduction", 40, 245, 130, 254, size=9, bold=True),
        L("Testing is important for reliable software systems.", 40, 265, 520, 274, size=9),
        L("This line continues the first paragraph of the paper.", 40, 277, 520, 286, size=9),
        L("A second paragraph begins after a gap in the text.", 40, 298, 520, 307, size=9),
        L("CORRECTED PROOF", 100, 400, 500, 460, size=59),
        L("https://doi.org/10.1000/test.123", 40, 780, 250, 788, size=7),
        L("1", 290, 810, 296, 818, size=8, block=9999),
    ]
    return pg


def page2():
    pg = PageData(number=2, width=595, height=842)
    pg.items = [
        L("Journal of Heat | Vol. 12", 40, 20, 300, 30, size=7, page=2),
        L("2. Methods", 40, 110, 120, 119, size=9, bold=True, page=2),
        L("We used several methods to evaluate the system.", 40, 130, 520, 139, size=9, page=2),
        L("Each method was tested on three independent datasets.", 40, 142, 520, 151, size=9, page=2),
        L("References", 40, 180, 110, 189, size=11, bold=True, page=2),
        L("[1] A. Author, A paper title, Journal, 2020.", 40, 200, 520, 209, size=9, page=2),
        L("[2] B. Author, Another paper, Journal, 2021.", 40, 212, 520, 221, size=9, page=2),
        L("2", 290, 810, 296, 818, size=8, block=9999, page=2),
    ]
    return pg


class TitleContinuationTests(unittest.TestCase):
    def test_split_title_lines_are_merged(self):
        from pdfmd.models import Paragraph

        pg = PageData(number=1, width=595, height=842)

        def par(text, size, y0, y1, x1):
            ln = Line(text=text, bbox=(40, y0, x1, y1), size=size, source="ocr")
            return Paragraph.from_lines([ln], text, page=1)

        pg.units = [
            par("Renewable and Sustainable Energy Reviews", 14, 60, 72, 400),
            par("Diurnal heat exposure risk mapping and related governance zoning: A case", 26, 100, 126, 550),
            par("study of Beijing, China", 24, 128, 152, 360),
            par("Alice Smith and Bob Jones", 10, 180, 190, 300),
            par("Abstract body text line for testing purposes.", 10, 210, 220, 500),
        ]
        title = extract_title([pg], 10.0)
        self.assertEqual(title, "Diurnal heat exposure risk mapping and related governance zoning: A case study of Beijing, China")
        self.assertEqual(pg.units[0].kind, "title")
        self.assertEqual(len(pg.units), 3)  # 刊头被删，两条标题行合为一条，其余保留（标题、作者、正文）
        self.assertTrue(pg.units[1].text.startswith("Alice Smith"))

    def test_author_block_not_chosen_over_title(self):
        from pdfmd.models import Paragraph

        pg = PageData(number=1, width=595, height=842)

        def par(text, size, y0, y1, x1):
            ln = Line(text=text, bbox=(36, y0, x1, y1), size=size, source="ocr")
            return Paragraph.from_lines([ln], text, page=1)

        pg.units = [
            par("Environmental Science and Policy", 16.1, 109, 125, 406),  # 刊头
            par("The multidimensional impacts of heatwaves on human ecosystems: A", 15.7, 189, 205, 457),
            par("systematic literature review and future research direction", 15.7, 206, 222, 386),
            par("Thayaparan Gajendran b, I", 20.4, 229, 249, 296),  # 作者行：带图标/上标，OCR 行高反而更大
            par(", Michael Odei Erdiaw-Kwasie,", 17.4, 231, 249, 438),
            par("Matthew Abunyewah iD, Charles Baah , Seth Asare Okyere d, Amila Kasun", 17.8, 234, 261, 415),
            par("Abstract body text line for testing purposes and body size estimation.", 9.5, 300, 310, 500),
        ]
        title = extract_title([pg], 9.0)
        self.assertEqual(
            title,
            "The multidimensional impacts of heatwaves on human ecosystems: A systematic literature review and future research direction",
        )
        self.assertEqual(pg.units[0].kind, "title")


class StructureTests(unittest.TestCase):
    def build(self):
        pages = [page1(), page2()]
        body = compute_body_size(pages)
        filter_watermarks(pages, body)
        strip_running_headers_footers(pages, body, n_pages=2)
        filter_boilerplate_lines(pages)
        order_pages(pages)
        make_units(pages, 0, 0)
        title = extract_title(pages, body)
        stats = classify_units(pages, body)
        return pages, body, title, stats

    def test_body_size_and_cleanup(self):
        pages, body, title, stats = self.build()
        self.assertAlmostEqual(body, 9.0)
        all_text = "\n".join(u.text for p in pages for u in p.units if hasattr(u, "text"))
        self.assertNotIn("CORRECTED PROOF", all_text)
        self.assertNotIn("Journal of Heat | Vol. 12", all_text)
        self.assertNotIn("https://doi.org/10.1000/test.123", all_text)
        self.assertNotIn("Journal of Heat Research", all_text)  # 刊头在标题前，被丢弃
        self.assertEqual(title, "A Study of Testing Methods")

    def test_classification(self):
        pages, body, title, stats = self.build()
        kinds = {u.text: (u.kind, u.level) for p in pages for u in p.units if hasattr(u, "kind")}
        self.assertEqual(kinds["A Study of Testing Methods"], ("title", 1))
        self.assertEqual(kinds["Abstract"], ("heading", 2))
        self.assertEqual(kinds["1. Introduction"], ("heading", 2))
        self.assertEqual(kinds["2. Methods"], ("heading", 2))
        self.assertEqual(kinds["References"], ("heading", 2))
        self.assertEqual(kinds["Testing is important for reliable software systems."][0], "body")
        self.assertTrue(stats["references_found"])
        # 参考文献条目应标记为 in_references
        refs = [u for u in pages[1].units if getattr(u, "in_references", False)]
        self.assertTrue(refs and all(u.text.startswith("[") for u in refs))


if __name__ == "__main__":
    unittest.main()
