import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import pymupdf as pdf

from repage.epub import convert, verify
from repage.layout import Row, analyze, continuation


class ReflowTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)

    def sample(self, scale):
        path = self.folder / f"sample{scale}.pdf"
        with pdf.open() as doc:
            for i in range(4):
                page = doc.new_page(width=420 * scale, height=600 * scale)

                def line(y, text, size, page=page):
                    page.insert_text(
                        (30 * scale, y * scale), text, fontsize=scale * size
                    )

                line(20, "Running title", 8)
                line(80, "Chapter " + str(i + 1), 20)
                for j in range(5):
                    line(
                        130 + j * 55,
                        "A fairly long sentence with some characters & more to wrap",
                        12,
                    )
                    line(148 + j * 55, "next line.", 12)
                line(580, str(i + 1), 8)
            doc.save(path)
        return pdf.open(path)

    def test_scale_and_coverage(self):
        for scale in (1, 1.5, 2):
            with self.sample(scale) as doc:
                blocks, info = analyze(doc)
                self.assertEqual(info["filtered_lines"], 8)
                self.assertEqual(info["headings"], 4)
                self.assertEqual(len(blocks), 24)
                self.assertEqual(len(blocks[1].rows), 2)
                self.assertEqual(info["body_size"], scale * 12)

    def test_roundtrip_and_no_overwrite(self):
        with self.sample(1) as doc:
            blocks, _ = analyze(doc)
            one, n = convert(doc, blocks, self.folder)
            two, _ = convert(doc, blocks, self.folder)
            self.assertNotEqual(one, two)
            self.assertEqual(n, 4)
            with ZipFile(one) as z:
                self.assertIn(b"&amp;", z.read("s0.xhtml"))
            with self.assertRaises(ValueError):
                verify(two, blocks[:-1])

    def test_image_only_vs_illustrated_book(self):
        with pdf.open() as doc:
            cover = doc.new_page()
            pix = pdf.Pixmap(pdf.csGRAY, (0, 0, 40, 60), False)
            pix.clear_with(150)
            cover.insert_image(cover.rect, pixmap=pix)
            with self.assertRaisesRegex(ValueError, "不支持纯扫描版"):
                analyze(doc)
            doc.new_page().insert_text((80, 140), "Chapter text")
            _, info = analyze(doc)
            self.assertEqual(info["warnings"]["no_text"], [1])

    def test_no_text(self):
        with pdf.open() as doc:
            doc.new_page()
            with self.assertRaisesRegex(ValueError, "不支持纯扫描版"):
                analyze(doc)

    def test_continued_image_vs_repeated_image(self):
        a = Row(1, pdf.Rect(10, 10, 80, 220), 0, ref=3)
        b = Row(2, pdf.Rect(10, 10, 80, 220), 0, ref=3)
        self.assertFalse(continuation(a, b, "image", 80, 2))
        b.box = pdf.Rect(10, -130, 80, 80)
        self.assertTrue(continuation(a, b, "image", 80, 2))

    def test_cross_page_break(self):
        a = Row(1, pdf.Rect(10, 100, 180, 112), 12, "跨页未完")
        b = Row(2, pdf.Rect(10, 10, 90, 22), 12, "的句子。")
        self.assertTrue(continuation(a, b, "p", 180, 2))
        a.text += "。"
        self.assertFalse(continuation(a, b, "p", 180, 2))
