import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))

import unittest

from pdfmd.textutil import (
    clean_text,
    is_boilerplate,
    is_caption,
    is_margin_label,
    is_page_number,
    join_line_text,
    looks_like_formula,
    numbered_heading,
    repeat_signature,
)


class CleanTextTests(unittest.TestCase):
    def test_ligatures_controls_spaces(self):
        self.assertEqual(clean_text("ﬁrst ﬂow ﬃ"), "first flow ffi")
        self.assertEqual(clean_text("Copyright \x01 2022"), "Copyright © 2022")
        self.assertEqual(clean_text("a  b\t c "), "a b c")
        self.assertEqual(clean_text("inter­national"), "international")
        self.assertEqual(clean_text("   "), "")


class JoinLineTests(unittest.TestCase):
    def test_dehyphenation(self):
        self.assertEqual(join_line_text("ur-", "ban"), "urban")
        self.assertEqual(join_line_text("2022-", "2023"), "2022-2023")
        self.assertEqual(join_line_text("inter­", "national"), "international")

    def test_english_space(self):
        self.assertEqual(join_line_text("This is", "a test."), "This is a test.")
        self.assertEqual(join_line_text("(see", "Fig. 1)"), "(see Fig. 1)")
        self.assertEqual(join_line_text("well,", "known"), "well, known")

    def test_chinese_no_space(self):
        self.assertEqual(join_line_text("这是一个", "测试。"), "这是一个测试。")
        self.assertEqual(join_line_text("这是模型", "）。"), "这是模型）。")

    def test_mixed_chinese_latin(self):
        self.assertEqual(join_line_text("使用", "Transformer"), "使用 Transformer")
        self.assertEqual(join_line_text("the", "模型"), "the 模型")
        self.assertEqual(join_line_text("heat–related", "challenges"), "heat–related challenges")


class PatternTests(unittest.TestCase):
    def test_page_numbers(self):
        for s in ["12", "- 12 -", "Page 3", "iv", "12 / 30", "Page 2 of 9"]:
            self.assertTrue(is_page_number(s), s)
        for s in ["Introduction", "2022 was a hot year", "Fig. 1"]:
            self.assertFalse(is_page_number(s), s)

    def test_repeat_signature(self):
        a = repeat_signature("Nature Medicine | Volume 29 | July 2023 | 1857–1866")
        b = repeat_signature("Nature Medicine | Volume 30 | July 2024 | 1900–1910")
        self.assertEqual(a, b)
        self.assertNotEqual(repeat_signature("Article"), repeat_signature("References"))

    def test_boilerplate(self):
        for s in [
            "Check for updates",
            "https://doi.org/10.1038/s41591-023-02419-z",
            "Published online: 10 July 2023",
            "Received: 5 January 2023",
            "∗Corresponding author. Centre for Climate",
            "E-mail address: a@b.com (A. B.).",
        ]:
            self.assertTrue(is_boilerplate(s), s)
        for s in [
            "This paper reviews urban heat challenges.",
            "The Lancet Regional Health is a journal.",
            "Corresponding author contributions are described in the appendix.",
        ]:
            self.assertFalse(is_boilerplate(s), s)

    def test_margin_label(self):
        self.assertTrue(is_margin_label("Article"))
        self.assertTrue(is_margin_label("Articles"))
        self.assertFalse(is_margin_label("Articles about heat"))

    def test_numbered_heading(self):
        r = numbered_heading("1. Introduction")
        self.assertIsNotNone(r)
        self.assertEqual(r[0], 1)
        r = numbered_heading("2.1. Framework for mastering UHCiC")
        self.assertIsNotNone(r)
        self.assertEqual(r[0], 2)
        self.assertIsNone(numbered_heading("2020 was the warmest year on record."))
        self.assertIsNone(numbered_heading("1.5 °C increase in temperature"))
        self.assertIsNone(numbered_heading("3 Results show that heat is harmful."))

    def test_caption(self):
        for s in ["Fig. 1. A flowchart for analysis.", "Figure 2 | Weekly data", "Table 1: Results", "图1 北京市热暴露风险", "Extended Data Fig. 3"]:
            self.assertTrue(is_caption(s), s)
        for s in ["Fig. 1 shows that heat is harmful.", "Table 1 reports the results of the model.", "Figure out the answer."]:
            self.assertFalse(is_caption(s), s)

    def test_formula(self):
        self.assertTrue(looks_like_formula("E = mc2 (3)"))
        self.assertTrue(looks_like_formula("x = 5"))
        self.assertFalse(looks_like_formula("PM2.5 was associated with increased mortality."))
        self.assertFalse(looks_like_formula("(95% CI = 37,643–86,807)"))


if __name__ == "__main__":
    unittest.main()
