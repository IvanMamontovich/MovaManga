"""Synthetic bubble tests. Run with runtime/python.exe -m unittest discover -s tests."""

import unittest
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

import lettering as lt


class LetteringTests(unittest.TestCase):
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
