"""OCR tests with generated raster pages. These do not need a PDF or a network."""

import os
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageDraw, ImageFont

import recognition as ocr


FONTS = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"


def raster_page(language):
    page = Image.new("RGB", (1370, 1890), "white")
    draw = ImageDraw.Draw(page)
    centers = [(430, 320), (1010, 900), (450, 1490)]
    for i, (x, y) in enumerate(centers):
        top = 55 + i * 590
        draw.rectangle((50, top, 1320, top + 565), fill="#4c6674", outline="black", width=9)
        if language == "ja":
            font = ImageFont.truetype(str(FONTS / "msgothic.ttc"), 52)
            columns = (["こんにちは"], ["今日はい", "い天気だね"], ["早く行こう"])[i]
            draw.ellipse((x - 115, y - 247, x + 115, y + 247), "white", "black", 6)
            for col, chars in enumerate(columns):
                cx = x + (len(columns) - 1 - 2 * col) * 40
                for n, char in enumerate(chars):
                    cy = y + (n - (len(chars) - 1) / 2) * 57
                    draw.text((cx, cy), char, "black", font, anchor="mm")
        else:
            face = ("comicbd.ttf", "comic.ttf", "arialbd.ttf")[i]
            font = ImageFont.truetype(str(FONTS / face), 53)
            if language == "ru":
                text = ("Привет!\nКак дела?", "Пойдём\nдомой.", "СТОЙ!\nТЫ КУДА?")[i]
            else:
                text = ("Hello there!\nHow are you?", "Let's go\nhome now.", "WAIT!\nARE YOU\nOKAY?")[i]
            draw.ellipse((x - 255, y - 170, x + 255, y + 170), "white", "black", 6)
            draw.multiline_text((x, y), text, "black", font, anchor="mm", spacing=8, align="center")
    return page


class OCRTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reader = ocr.Recognizer()

    def test_missing_models_and_cancellation(self):
        image = Image.new("RGB", (16, 16))
        with patch.object(ocr, "MODEL_DIR", Path(__file__).parent / "absent"):
            self.assertIn("encoder_int8.onnx", ocr.missing_models("ja"))
            self.assertNotIn("encoder_int8.onnx", ocr.missing_models("en"))
            self.assertIn("ru_ppocr.onnx", ocr.missing_models("ru"))
            self.assertIn("ru_dict.txt", ocr.missing_models("ru"))
            self.assertNotIn("ru_ppocr.onnx", ocr.missing_models("en"))
            self.assertNotIn("en_dict.txt", ocr.missing_models("ru"))
            reader = ocr.Recognizer()
            self.assertEqual(reader.recognize(image, "ja", lambda: True), [])
            with self.assertRaises(FileNotFoundError):
                reader.recognize(image, "en")
            self.assertIsNone(reader._detector)

    def test_separate_boxes_and_remove_duplicate(self):
        detections = np.array([
            (100, 100, 20, 40, .9, .98, .01),
            (101, 101, 20, 40, .9, .01, .92),
            (180, 400, 50, 60, .8, .03, .95),
        ], dtype=np.float32)
        self.assertEqual(len(list(ocr._boxes(detections, 2, 2))), 2)

    def test_empty_page(self):
        self.assertEqual(self.reader.recognize(Image.new("L", (640, 960), 255), "en"), [])

    def assert_recognized(self, language, expected):
        page = raster_page(language)
        with patch("socket.socket.connect", side_effect=AssertionError("Unexpected network access")):
            results = self.reader.recognize(page, language)
        self.assertEqual([r["source"] for r in results], expected)
        for region in results:
            x1, y1, x2, y2 = region["box"]
            self.assertTrue(0 <= x1 < x2 <= page.width and 0 <= y1 < y2 <= page.height)
            self.assertEqual(region["mask"].shape, (y2 - y1, x2 - x1))
            self.assertEqual(region["mask"].dtype, np.uint8)
            self.assertGreater(region["mask"].max(), 128)
            self.assertTrue(.5 < region["confidence"] <= 1)

    @unittest.skipUnless((FONTS / "comic.ttf").exists(), "Comic Sans is unavailable")
    def test_multiline_english(self):
        self.assert_recognized("en", [
            "Hello there! How are you?", "Let's go home now.", "WAIT! ARE YOU OKAY?",
        ])

    @unittest.skipUnless((FONTS / "comic.ttf").exists(), "Comic Sans is unavailable")
    def test_multiline_russian(self):
        self.assert_recognized("ru", [
            "Привет! Как дела?", "Пойдём домой.", "СТОЙ! ТЫ КУДА?",
        ])

    def test_russian_lookalikes_and_latin_names(self):
        self.assertEqual(ocr._russian_words("Чтo этo тakoe? Где Tom и Alice?"),
                         "Что это такое? Где Tom и Alice?")

    @unittest.skipUnless((FONTS / "msgothic.ttc").exists(), "MS Gothic is unavailable")
    def test_japanese_vertical_columns(self):
        self.assert_recognized("ja", ["こんにちは", "今日はいい天気だね", "早く行こう"])
