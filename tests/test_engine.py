"""End-to-end offline tests with generated PDFs, the shipped models and fonts."""

import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pymupdf as pdf
from PIL import Image, ImageChops, ImageDraw, ImageFont

import engine
import project


FONTS = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
EDGE = 1600
CENTERS = [(390, 400), (810, 1200)]


def _comic(path, language):
    """Make a scanned page, followed by a digital page for horizontal text."""
    page_image = Image.new("RGB", (1200, EDGE), "white")
    draw = ImageDraw.Draw(page_image)
    japanese = language == "ja"
    font = ImageFont.truetype(str(FONTS / ("msgothic.ttc" if japanese else "comicbd.ttf")), 54)
    rx, ry = (165, 300) if japanese else (320, 175)
    for i, (x, y) in enumerate(CENTERS):
        draw.rectangle((50, y - 355, 1150, y + 355), ("#638486", "#be885c")[i], "black", 8)
        draw.ellipse((x - rx, y - ry, x + rx, y + ry), "white", "black", 6)
        if japanese:
            columns = ["今日はい", "い天気だね"] if i else ["おはよう"]
            for col, chars in enumerate(columns):
                cx = x + (len(columns) - 1 - 2 * col) * 40
                for n, char in enumerate(chars):
                    cy = y + (n - (len(chars) - 1) / 2) * 60
                    draw.text((cx, cy), char, "black", font, anchor="mm")
        else:
            text = {
                "en": ("Hello there!\nHow are you?", "The train is\ncoming!"),
                "ru": ("Привет!", "Где моя\nсестра?"),
            }[language][i]
            draw.multiline_text((x, y), text, "black", font, anchor="mm", spacing=8, align="center")
    stream = io.BytesIO()
    page_image.save(stream, "PNG")
    with pdf.open() as doc:
        page = doc.new_page(width=600, height=800)
        page.insert_image(page.rect, stream=stream.getvalue())
        if not japanese:
            page = doc.new_page(width=600, height=800)
            page.draw_oval((115, 310, 485, 490), color=(0, 0, 0), width=3)
            if language == "ru":
                page.insert_textbox((145, 378, 455, 445), "Доброе утро!", fontname="ArialBold",
                                    fontfile=str(FONTS / "arialbd.ttf"), fontsize=30,
                                    align=pdf.TEXT_ALIGN_CENTER)
            else:
                page.insert_textbox((155, 378, 445, 433), "Good morning!", fontname="hebo",
                                    fontsize=30, align=pdf.TEXT_ALIGN_CENTER)
        doc.save(path, deflate=True)


class EngineTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.work = Path(directory.name)
        self.source = self.work / "оригінал.pdf"
        self.destination = self.work / "переклад.pdf"
        self.cache = self.work / "review"

    def _run(self, language, review=False):
        # A local test does not require the workstation to be disconnected.
        with patch("socket.socket.connect", side_effect=AssertionError("Network connection")), \
                patch("socket.getaddrinfo", side_effect=AssertionError("DNS lookup")):
            return engine.process(self.source, self.destination, self.cache, language=language,
                                  edge=EDGE, review=review)

    def _verify_translation(self, language):
        _comic(self.source, language)
        original = self.source.read_bytes()
        stats = self._run(language)
        self.assertEqual(self.source.read_bytes(), original)
        self.assertEqual(Path(stats["output"]), self.destination)
        self.assertEqual(stats["found"], 2 if language == "ja" else 3)
        self.assertEqual(stats["translated"], stats["found"])
        self.assertEqual(stats["blank"], [])
        size, regions = engine.load_page(self.cache / "0.json")
        self.assertEqual(size, (1200, EDGE))
        self.assertEqual(len(regions), 2)
        first = {"en": "Привіт! Як ти?", "ja": "Доброго ранку", "ru": "Привіт!"}
        self.assertEqual(regions[0]["translation"], first[language])
        self.assertRegex(regions[1]["translation"], r"[А-Яа-яІіЇїЄєҐґ]")
        self.assertIn("mask", regions[0])
        with engine.open_pdf(self.source) as before, engine.open_pdf(self.destination) as after:
            self.assertEqual(len(before), len(after))
            for i, page in enumerate(after):
                self.assertEqual(before[i].rect, page.rect)
                diff = ImageChops.difference(engine.render(before[i], EDGE), engine.render(page, EDGE))
                if i == 0:
                    # Check both translated balloons and the untouched surrounding art.
                    rx, ry = (165, 300) if language == "ja" else (320, 175)
                    for x, y in CENTERS:
                        self.assertTrue(diff.crop((x - rx, y - ry, x + rx, y + ry)).getbbox())
                        ImageDraw.Draw(diff).ellipse((x - rx + 7, y - ry + 7, x + rx - 7, y + ry - 7),
                                                     fill="black")
                else:
                    self.assertTrue(diff.crop((240, 630, 960, 970)).getbbox())
                    ImageDraw.Draw(diff).ellipse((240, 630, 960, 970), fill="black")
                self.assertIsNone(diff.getbbox(), "An overlay crossed the bubble outline")

    @unittest.skipUnless((FONTS / "comicbd.ttf").exists(), "Comic Sans is unavailable")
    def test_english_scan_and_native_text_then_review(self):
        self._verify_translation("en")
        _, native = engine.load_page(self.cache / "1.json")
        self.assertEqual(native[0]["source"], "Good morning!")
        self.assertEqual(native[0]["translation"], "Доброго ранку!")
        self.assertTrue(native[0]["bold"])
        self.assertNotIn("mask", native[0])

        # Disable the first bubble, edit the second and retain the previous PDF.
        prior = self.destination.read_bytes()
        size, regions = engine.load_page(self.cache / "0.json")
        regions[0]["enabled"] = False
        regions[1]["translation"] = "Поїзд уже їде!"
        engine.save_page(self.cache / "0.json", size, regions)
        with patch("recognition.Recognizer.recognize", side_effect=AssertionError("Redid OCR")), \
                patch("translation.Translator.translate", side_effect=AssertionError("Retranslated")):
            stats = self._run("en", review=True)
        self.assertEqual(stats["translated"], 2)
        self.assertNotEqual(Path(stats["output"]), self.destination)
        self.assertEqual(self.destination.read_bytes(), prior)
        with engine.open_pdf(self.source) as source, engine.open_pdf(stats["output"]) as edited:
            diff = ImageChops.difference(engine.render(source[0], EDGE), engine.render(edited[0], EDGE))
            self.assertIsNone(diff.crop((0, 0, 1200, 800)).getbbox())
            self.assertTrue(diff.crop((0, 800, 1200, 1600)).getbbox())

    @unittest.skipUnless((FONTS / "msgothic.ttc").exists(), "MS Gothic is unavailable")
    def test_vertical_japanese_scan(self):
        self._verify_translation("ja")
        _, regions = engine.load_page(self.cache / "0.json")
        self.assertEqual([r["source"] for r in regions], ["おはよう", "今日はいい天気だね"])

    @unittest.skipUnless((FONTS / "comicbd.ttf").exists() and (FONTS / "arialbd.ttf").exists(),
                         "Requires Windows fonts")
    def test_russian_scan_native_and_project(self):
        self._verify_translation("ru")
        _, scanned = engine.load_page(self.cache / "0.json")
        self.assertEqual(scanned[1]["source"], "Где моя сестра?")
        self.assertIn("сестр", scanned[1]["translation"].lower())
        self.assertNotEqual(scanned[1]["source"], scanned[1]["translation"])
        _, native = engine.load_page(self.cache / "1.json")
        self.assertEqual(native[0]["source"].split(), ["Доброе", "утро!"])
        self.assertEqual(native[0]["translation"], "Доброго ранку!")
        self.assertNotIn("mask", native[0])
        path = project.save(self.cache, self.source, self.destination, "auto")
        restored = self.work / "restored"
        restored.mkdir()
        info = project.restore(path, restored, lambda _: None)
        self.assertEqual(info[2], "ru")
        self.assertEqual(info[6], 3)
        self.cache = restored
        self.assertEqual(self._run("ru", review=True)["translated"], 3)
