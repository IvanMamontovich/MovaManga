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

    def test_multipass_maps_coordinates_and_rejects_merged_and_clipped_boxes(self):
        image = Image.new("RGB", (2000, 1400))
        reader = ocr.Recognizer(multipass=True)
        reader._detector = object()
        full = [
            {"box": [180, 100, 260, 170], "source": "FIRST", "confidence": .89},
            {"box": [180, 195, 260, 250], "source": "LAST", "confidence": .85},
        ]
        left = [
            {"box": [170, 100, 265, 251], "source": "FIRST LAST", "confidence": .98},
            {"box": [1100, 10, 1120, 50], "source": "CUT", "confidence": .97},
        ]
        right = [{"box": [150, 120, 190, 170], "source": "SECOND", "confidence": .86}]
        with patch.object(ocr, "missing_models", return_value=[]), \
                patch.object(reader, "_scan", side_effect=[full, left, right]) as scan:
            regions = reader.recognize(image, "en")
        self.assertEqual([call.args[0].size for call in scan.call_args_list],
                         [(2000, 1400), (1120, 1400), (1120, 1400)])
        self.assertEqual([r["source"] for r in regions], ["FIRST", "SECOND", "LAST"])
        self.assertEqual(regions[1]["box"], [1030, 120, 1070, 170])
        self.assertTrue(regions[1]["recovered"])

    def test_multipass_preserves_mask_and_alternative(self):
        mask = np.full((40, 40), 255, np.uint8)
        full = [{"box": [30, 30, 70, 70], "source": "HO", "mask": mask, "confidence": .85}]
        tiles = [{"box": [28, 27, 70, 71], "source": "NYO HO", "confidence": .95}]
        [chosen] = ocr._combine(full, tiles, "en")
        self.assertEqual(chosen["source"], "NYO HO")
        self.assertEqual(chosen["ocr_alternative"], "HO")
        self.assertEqual(chosen["box"], [30, 30, 70, 70])
        self.assertIs(chosen["mask"], mask)

    def test_separate_stacked_dialogue_only_across_blank_space(self):
        ink = np.zeros((180, 80), np.uint8)
        lines = np.zeros_like(ink)
        for y in (20, 40, 60, 130, 150):
            ink[y-6:y+7, 10:60] = lines[y-3:y+4, 15:55] = 255
        region = ([100, 200, 180, 380], .95, ink, lines)
        parts = ocr._stacked(region)
        self.assertEqual(len(parts), 2)
        self.assertLess(parts[0][0][3], parts[1][0][1])
        for (x, y, a, b), _, mask, rows in parts:
            self.assertEqual(mask.shape, (b-y, a-x))
            np.testing.assert_array_equal(mask, ink[y-200:b-200, x-100:a-100])
            np.testing.assert_array_equal(rows, lines[y-200:b-200, x-100:a-100])
        ink[92:99, 10:60] = 255
        self.assertEqual(len(ocr._stacked(region)), 1)

    def test_digits_require_context_and_ordinals_require_confirmation(self):
        self.assertEqual(ocr._digits("2ND BRD 5TH 15OKM 1851", "2ND 3RD STH 150KM 18S1"),
                         "2ND 3RD 5TH 150KM 1851")
        self.assertEqual(ocr._digits("0O ID12O AND BRD $5O0,000"), "0O ID12O AND BRD $500,000")

    def test_faint_row_and_colour_beyond_mask(self):
        # A low-scoring first line has a hyphen beyond the original ink mask.
        paper = np.full((70, 114, 3), (255, 237, 135), dtype=np.uint8)
        mask = np.zeros(paper.shape[:2], np.uint8)
        rows = np.zeros_like(mask)
        mask[6:30, 8:80] = mask[37:61, 20:90] = 220
        rows[15:22, 12:76], rows[43:55, 22:85] = 100, 235
        paper[mask > 0] = (220, 48, 36)
        paper[16:21, 86:98] = (220, 48, 36)
        original = mask.copy()
        strips = list(ocr._horizontal_lines(paper, mask, rows))
        self.assertEqual(len(strips), 2)
        self.assertEqual(np.count_nonzero(strips[0][:, :, 1] < 80), 24 * 72 + 5 * 12)
        np.testing.assert_array_equal(mask, original)

    def test_recover_unboxed_lines_without_duplicates_or_art(self):
        ink = np.zeros((600, 500), np.uint8)
        rows = np.zeros_like(ink)
        for x, y, w in [(145, 75, 36), (121, 105, 80), (250, 225, 125)]:
            ink[y-3:y+19, x-6:x+w+6] = 245
            rows[y:y+16, x:x+w] = 250
        rows[380:390, 105:180] = 255  # rule without ink
        ink[415:460, 110:136] = rows[415:460, 110:136] = 255  # vertical mark
        known = [([238, 210, 390, 255], .91, None, None)]
        recovered = list(ocr._unboxed_lines(ink, rows, known))
        self.assertEqual(len(recovered), 1)
        (x, y, a, b), _, mask, line_map = recovered[0]
        self.assertLess(y, 75)
        self.assertGreater(b, 121)
        self.assertEqual(mask.shape, (b-y, a-x))
        self.assertEqual(line_map.shape, mask.shape)
        self.assertEqual(len(ocr._row_centers(mask, line_map)), 2)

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
