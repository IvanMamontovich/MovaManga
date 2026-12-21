"""Synthetic bubble tests. Run with runtime/python.exe -m unittest discover -s tests."""

import unittest
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

import lettering as lt


class LetteringTests(unittest.TestCase):
    def test_short_reply_grows_past_small_detected_strokes(self):
        image = Image.new("RGB", (150, 165), "#918398")
        draw = ImageDraw.Draw(image)
        draw.ellipse((26, 20, 124, 145), fill="white", outline="black", width=4)
        paper = np.array(image)
        draw.text((75, 83), "WHAT?", fill="black", font=ImageFont.truetype("arialbd.ttf", 10),
                  anchor="mm")
        result = lt.typeset(image, [dict(box=[40, 56, 110, 109], translation="Що?")])
        ink = np.any(np.asarray(result) != paper, axis=-1)
        rows, cols = np.where(ink)
        self.assertGreater(np.ptp(rows), 20)
        self.assertGreater(np.ptp(cols), 45)
        self.assertTrue(np.all(paper[ink] == 255))

    def test_red_word_wraps_inside_a_narrow_gradient(self):
        canvas = np.full((150, 130, 3), 255, np.uint8)
        canvas[:, :, 2] = np.linspace(20, 250, 150)[:, None]
        # Both outlines stray slightly inside the OCR rectangle.
        canvas[:, :30] = canvas[:, 100:] = (28, 15, 12)
        for y in (45, 80):
            for x in range(38, 94, 14):
                canvas[y:y+18, x:x+7] = [224, 50, 35]
        mask = (canvas[18:130, 26:104, 1] == 50).astype(np.uint8) * 255
        region = dict(box=[26, 18, 104, 130], mask=mask, translation="Покарання")
        result = np.asarray(lt.typeset(Image.fromarray(canvas), [region]))
        np.testing.assert_array_equal(result[:, :30], canvas[:, :30])
        np.testing.assert_array_equal(result[:, 100:], canvas[:, 100:])
        red = (result[:, :, 0] > 150) & (result[:, :, 1] < 110)
        rows = np.flatnonzero(red.any(axis=1))
        lines = np.split(rows, np.flatnonzero(np.diff(rows) > 1) + 1)
        self.assertEqual(len(lines), 2)
        self.assertGreaterEqual(min(map(len, lines)), 13)

    def test_wrap_whole_words_before_splitting_or_shrinking(self):
        face = lt._face("comic", {}, True)
        def fit(text, w, h):
            return lt._fit(text, face, [(0, 0, w, h)], 78, outlined=True)[:2]

        self.assertEqual(fit("Покарання чекає", 160, 128)[1], ["Покарання", "чекає"])
        self.assertEqual(fit("Покарання", 205, 110)[1], ["Покарання"])
        size, lines = fit("Покарання", 65, 105)
        self.assertEqual(lines, ["Пока-", "рання"])
        self.assertGreater(size, 18)
        small, lines = fit("Покарання", 65, 14)
        self.assertEqual(lines, ["Покарання"])
        self.assertGreater(size, 1.5 * small)
        self.assertEqual(fit("будь-який", 75, 105)[1], ["будь-", "який"])

    def test_ukrainian_breaks_keep_letters_together(self):
        for word, pair in [("Районний", "йо"), ("Насолоджуйся", "дж"),
                           ("Доньці", "нь"), ("Комп’ютерний", "п’")]:
            cuts = list(lt._hyphens(word))
            self.assertTrue(cuts)
            self.assertNotIn(word.index(pair) + 1, cuts)
            self.assertTrue(all(2 <= cut <= len(word) - 2 for cut in cuts))

    def test_vertical_column_expands_inside_oval(self):
        image = Image.new("RGB", (380, 500), "#918398")
        draw = ImageDraw.Draw(image)
        draw.ellipse((64, 46, 316, 454), fill="white", outline="black", width=4)
        frame = np.array(image)
        # A narrow column with one glyph per line, on Japanese Windows if available.
        japanese = lt._FONTS / "YuGothM.ttc"
        font = ImageFont.truetype(str(japanese if japanese.exists() else lt._FONTS / "arial.ttf"), 38)
        source = "おはよう" if japanese.exists() else "ABCD"
        draw.multiline_text((190, 250), "\n".join(source), font=font, fill="black", anchor="mm")
        original = np.array(image)
        result = lt.typeset(image, [dict(source=source, translation="Доброго ранку!",
                                         box=[164, 125, 216, 375])])
        self.assertEqual(result.size, image.size)
        self.assertEqual(result.mode, "RGB")
        np.testing.assert_array_equal(original, np.asarray(image))
        ink = np.any(np.asarray(result) != frame, axis=-1)
        rows, cols = np.where(ink)
        self.assertGreater(np.ptp(cols), 100)
        self.assertLess(abs(cols.mean() - 190), 20)
        self.assertLess(abs(rows.mean() - 250), 30)
        self.assertTrue(np.all(frame[ink] == 255), "The lettering crossed a bubble border")

    def test_gradient_and_partial_mask(self):
        gray = np.tile(np.linspace(237, 255, 360, dtype=np.uint8), (150, 1))
        page = np.repeat(gray[:, :, None], 3, axis=2)
        # The detector has missed two of the strokes.
        page[57:94, 100:104] = page[57:94, 119:123] = page[57:94, 139:143] = 24
        mask = np.zeros((50, 60), np.uint8)
        mask[7:44, 10:14] = 255
        lt._clean(page, [90, 50, 150, 100], mask)
        self.assertLessEqual(np.abs(page[:, :, 0].astype(int) - gray).max(), 2)

    def test_slanted_divider_inside_detection(self):
        image = Image.new("RGB", (240, 260), "white")
        draw = ImageDraw.Draw(image)
        draw.line([(105, 50), (131, 117), (161, 167), (162, 240)], fill="black", width=4)
        draw.line([(211, 50), (211, 240)], fill="black", width=4)
        frame = np.array(image)
        font = ImageFont.truetype("arialbd.ttf", 14)
        draw.text((164, 119), "DID", fill="black", font=font, anchor="mm")
        draw.text((180, 161), "HE?", fill="black", font=font, anchor="mm")
        result = lt.typeset(image, [dict(box=[122, 91, 207, 220], translation="Це зробив він?")])
        diff = np.any(np.asarray(result) != frame, axis=-1)
        rows, cols = np.nonzero(diff)
        self.assertGreater(rows.size, 90)
        self.assertTrue(np.all(cols < 210))
        self.assertTrue(np.all(cols > np.interp(rows, [50, 117, 167, 240], [105, 131, 161, 162]) + 2))

    def test_inverse_lettering_and_occupied_neighbor(self):
        image = Image.new("RGB", (340, 140), "black")
        draw = ImageDraw.Draw(image)
        draw.text((96, 70), "WAIT", fill="white", font=ImageFont.truetype("arialbd.ttf", 33),
                  anchor="mm")
        draw.rectangle((196, 44, 299, 95), fill="#1d7554")
        regions = [dict(box=[43, 46, 149, 94], translation="Почекай, будь ласка!"),
                   dict(box=[195, 40, 300, 100], translation="Стій", enabled=False)]
        result = np.asarray(lt.typeset(image, regions))
        np.testing.assert_array_equal(result[:, 195:], np.asarray(image)[:, 195:])
        self.assertGreater(np.count_nonzero(result[:, :194, 0] > 170), 150)

    def test_cleanup_respects_mask_over_texture(self):
        pixels = np.random.default_rng(42).integers(50, 210, (140, 180, 3), dtype=np.uint8)
        pixels[60:84, 76:82] = 0
        original = pixels.copy()
        mask = np.zeros((60, 100), np.uint8)
        mask[20:44, 36:42] = 1
        lt._clean(pixels, [40, 40, 140, 100], mask)
        self.assertGreater(np.min(pixels[60:84, 76:82]), 0)
        outside = np.ones(pixels.shape[:2], dtype=bool)
        outside[58:86, 74:84] = False
        np.testing.assert_array_equal(original[outside], pixels[outside])

    def test_skips_unchanged_disabled_and_empty(self):
        image = Image.new("L", (280, 300), 255)
        draw = ImageDraw.Draw(image)
        draw.rectangle((10, 10, 32, 30), fill="black")
        regions = [dict(box=[0, 0, 46, 50], translation=" \n "),
                   dict(box=[0, 0, 46, 50], translation="Переклад", enabled=False),
                   dict(box=[0, 0, 46, 50], source="ON AIR", translation="ON AIR")]
        self.assertEqual(lt.typeset(image, regions).tobytes(), image.convert("RGB").tobytes())

    def test_tight_line_recovers_whole_letters_only_on_clear_paper(self):
        pixels = np.full((150,150,3),255,np.uint8)
        box = (35,60,115,78)
        region = dict(mask=np.full((18,80),255,np.uint8),confidence=.60)
        pixels[55:83,32:118:12] = 0
        pixels[:,25:27] = 0
        expanded,mask = lt._pad_line(pixels,region,box,[])
        self.assertEqual(expanded,(25,50,125,88))
        self.assertEqual(mask.shape,(38,100))
        self.assertEqual(lt._pad_line(pixels,region,box,[(45,49,110,56)])[0],box)
        lt._clean(pixels,expanded,mask)
        self.assertGreater(pixels[55:83,32:118].min(),245)
        self.assertEqual(pixels[:,25:27].max(),0)
        pixels[49:54,:] = 0
        self.assertEqual(lt._pad_line(pixels,region,box,[])[0],box)

    def test_exact_pdf_face_and_ukrainian_coverage(self):
        native = {"family": "ABCDXY+TimesNewRomanPS-BoldItalicMT"}
        self.assertEqual(Path(lt._face("auto", native, False)).name.lower(), "timesbi.ttf")
        for option in ("auto", "sans", "serif", "print", "comic"):
            self.assertTrue(lt._supports_uk(lt._face(option, {}, False)))
        self.assertEqual(Path(lt._face(str(lt._FONTS / "ariali.ttf"), {}, False)).name,
                         "ariali.ttf")

    def test_short_connector_stays_on_same_line(self):
        _, lines, _ = lt._fit("То й що?", lt._face("comic", {}, False), [(0, 0, 86, 115)], 42)
        self.assertNotIn("й", [line.strip() for line in lines])


if __name__ == "__main__":
    unittest.main()
