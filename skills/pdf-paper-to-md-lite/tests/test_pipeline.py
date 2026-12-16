import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))

import json
import tempfile
import unittest
from pathlib import Path

import pymupdf

from pdfmd.pipeline import ConvertOptions, allocate_output_dir, collect_pdfs, convert_pdf


def _make_png():
    pix = pymupdf.Pixmap(pymupdf.csRGB, (0, 0, 160, 100), False)
    pix.set_rect(pix.irect, (200, 60, 60))
    return pix.tobytes("png")


def make_sample_pdf(path: Path) -> None:
    doc = pymupdf.open()
    p1 = doc.new_page(width=595, height=842)
    p1.insert_text((40, 30), "Journal of Testing | Vol. 12", fontsize=7, fontname="helv")
    p1.insert_text((150, 70), "Journal of Testing Research", fontsize=14, fontname="helv")
    p1.insert_text((40, 120), "A Study of Testing Methods", fontsize=18, fontname="hebo")
    p1.insert_text((40, 148), "Alice Smith and Bob Jones", fontsize=10.5, fontname="helv")
    p1.insert_text((40, 185), "Abstract", fontsize=11, fontname="hebo")
    p1.insert_text((40, 205), "This paper studies testing methods in detail.", fontsize=9, fontname="helv")
    p1.insert_text((40, 217), "We find that careful tests improve quality.", fontsize=9, fontname="helv")
    p1.insert_text((40, 250), "1. Introduction", fontsize=9, fontname="hebo")
    p1.insert_text((40, 270), "Testing is important for reliable software systems.", fontsize=9, fontname="helv")
    p1.insert_text((40, 282), "This line continues the first paragraph of the paper.", fontsize=9, fontname="helv")
    p1.insert_text((40, 303), "A second paragraph begins after a gap in the text.", fontsize=9, fontname="helv")
    p1.insert_image(pymupdf.Rect(180, 330, 420, 450), stream=_make_png())
    p1.insert_text((180, 466), "Fig. 1. A sample figure for testing.", fontsize=8, fontname="helv")
    p1.insert_text((40, 790), "https://doi.org/10.1000/test.123", fontsize=7, fontname="helv")
    p1.insert_text((290, 815), "1", fontsize=8, fontname="helv")

    p2 = doc.new_page(width=595, height=842)
    p2.insert_text((40, 30), "Journal of Testing | Vol. 12", fontsize=7, fontname="helv")
    p2.insert_text((40, 110), "2. Methods", fontsize=9, fontname="hebo")
    p2.insert_text((40, 130), "We used several methods to evaluate the system.", fontsize=9, fontname="helv")
    p2.insert_text((40, 142), "Each method was tested on three independent datasets.", fontsize=9, fontname="helv")
    p2.insert_text((40, 180), "References", fontsize=11, fontname="hebo")
    p2.insert_text((40, 200), "[1] A. Author, A paper title, Journal, 2020.", fontsize=9, fontname="helv")
    p2.insert_text((40, 212), "[2] B. Author, Another paper, Journal, 2021.", fontsize=9, fontname="helv")
    p2.insert_text((290, 815), "2", fontsize=8, fontname="helv")
    doc.save(str(path))
    doc.close()


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.pdf = self.root / "demo paper.pdf"
        make_sample_pdf(self.pdf)

    def tearDown(self):
        self.tmp.cleanup()

    def test_convert_digital_pdf(self):
        out = self.root / "output" / "demo paper"
        opts = ConvertOptions(ocr_enabled=False, detect_tables=False)
        res = convert_pdf(self.pdf, out, opts)
        self.assertTrue(res.ok, res.error)
        self.assertEqual(res.title, "A Study of Testing Methods")
        md = Path(res.md_path).read_text(encoding="utf-8")
        self.assertIn('title: "A Study of Testing Methods"', md)
        self.assertIn("# A Study of Testing Methods", md)
        self.assertIn("## Abstract", md)
        self.assertIn("## 1. Introduction", md)
        self.assertIn("## 2. Methods", md)
        self.assertIn("## References", md)
        self.assertNotIn("Journal of Testing Research", md)
        self.assertNotIn("Journal of Testing | Vol. 12", md)
        self.assertNotIn("doi.org/10.1000", md)
        self.assertIn("*Fig. 1. A sample figure for testing.*", md)
        self.assertIn("](images/fig_p01_1.png)", md)
        self.assertTrue((out / "images" / "fig_p01_1.png").is_file())
        meta = json.loads((out / "meta.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["pages"], 2)
        self.assertEqual(meta["ocr_pages"], 0)
        self.assertGreaterEqual(meta["images"], 1)
        self.assertGreaterEqual(meta["headings"], 3)

    def test_skip_existing_and_overwrite(self):
        out = self.root / "output" / "demo paper"
        opts = ConvertOptions(ocr_enabled=False, detect_tables=False)
        r1 = convert_pdf(self.pdf, out, opts)
        self.assertTrue(r1.ok and not r1.skipped)
        r2 = convert_pdf(self.pdf, out, opts)
        self.assertTrue(r2.skipped)
        r3 = convert_pdf(self.pdf, out, ConvertOptions(ocr_enabled=False, detect_tables=False, overwrite=True))
        self.assertTrue(r3.ok and not r3.skipped)

    def test_no_frontmatter(self):
        out = self.root / "output2"
        res = convert_pdf(self.pdf, out, ConvertOptions(frontmatter=False, detect_tables=False))
        md = Path(res.md_path).read_text(encoding="utf-8")
        self.assertTrue(md.startswith("# A Study of Testing Methods"))

    def test_encrypted_pdf(self):
        enc = self.root / "locked.pdf"
        doc = pymupdf.open()
        p = doc.new_page()
        p.insert_text((72, 72), "Secret content", fontsize=12)
        doc.save(str(enc), encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="owner", user_pw="secret")
        doc.close()
        res = convert_pdf(enc, self.root / "locked_out", ConvertOptions())
        self.assertFalse(res.ok)
        self.assertIn("加密", res.error)

    def test_scan_without_ocr_is_skipped_with_warning(self):
        scanned = self.root / "scan.pdf"
        doc = pymupdf.open()
        p = doc.new_page(width=595, height=842)
        # 放一张大图，但没有任何文本层
        big = pymupdf.Pixmap(pymupdf.csRGB, (0, 0, 600, 400), False)
        big.set_rect(big.irect, (240, 240, 240))
        p.insert_image(pymupdf.Rect(40, 100, 555, 500), stream=big.tobytes("png"))
        doc.save(str(scanned))
        doc.close()
        res = convert_pdf(scanned, self.root / "scan_out", ConvertOptions(ocr_enabled=False))
        self.assertTrue(res.ok, res.error)
        self.assertEqual(res.ocr_pages, 0)
        self.assertTrue(any("无文本层" in w for w in res.warnings))
        self.assertEqual(res.title, "scan")

    def test_collect_and_allocate(self):
        (self.root / "pdfs").mkdir()
        (self.root / "pdfs" / "2.1.10.pdf").write_bytes(b"")
        (self.root / "pdfs" / "2.1.2.pdf").write_bytes(b"")
        sub = self.root / "pdfs" / "sub"
        sub.mkdir()
        (sub / "2.1.1.pdf").write_bytes(b"")
        files = collect_pdfs(self.root / "pdfs")
        self.assertEqual([f.name for f in files], ["2.1.2.pdf", "2.1.10.pdf"])
        files_rec = collect_pdfs(self.root / "pdfs", recursive=True)
        self.assertEqual(len(files_rec), 3)
        used = set()
        stem1, d1 = allocate_output_dir(self.root / "out", self.root / "a" / "paper.pdf", used)
        stem2, d2 = allocate_output_dir(self.root / "out", self.root / "b" / "paper.pdf", used)
        self.assertEqual(stem1, "paper")
        self.assertEqual(stem2, "paper_2")
        self.assertNotEqual(d1, d2)


if __name__ == "__main__":
    unittest.main()
