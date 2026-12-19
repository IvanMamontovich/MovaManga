"""Regressions for missed ink on colour gradients and outlines on illustrations."""
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageDraw, ImageFont

import inpainting
import lettering


class CleanupTests(unittest.TestCase):
    def test_partial_red_ink_on_yellow_gradient(self):
        canvas = np.full((154, 244, 3), 254, np.uint8)
        canvas[:,:,2] = np.linspace(20,250,154)[:,None]
        canvas[:,8:12] = (28,15,12)   # frame
        paper = canvas.copy()
        for x in range(30, 210, 24):
            canvas[36:65,x:x+12] = [224,50,35]
            canvas[76:108,x:x+12] = [224,50,35]
        # The OCR mask only contains the middle of one row.
        raw = np.zeros((90,210),np.uint8)
        raw[49:72,61:69] = 217
        raw[49:72,85:93] = 217
        lettering._clean(canvas, [18,30,228,120], raw)
        np.testing.assert_array_equal(canvas[:,8:12],paper[:,8:12])
        self.assertLessEqual(np.abs(canvas.astype(int)-paper).max(), 5)

    def test_restore_keeps_pixels_outside_expanded_mask(self):
        pixels = np.full((165,210,3),64,np.uint8)
        raw = np.zeros((70,110),np.float32)
        raw[23:46,17:70] = 1
        mask = inpainting.textured_mask(raw,5)
        self.assertTrue(mask[20,15])  # white keyline outside the core
        with patch.object(inpainting, "_infer", return_value=np.full((512,512,3),126,np.uint8)), \
             patch.object(inpainting, "MODEL") as model:
            model.is_file.return_value=True
            inpainting.restore(pixels,90,90,mask)
        expected = np.full_like(pixels,64)
        expected[90:160,90:200][mask>0] = 126
        np.testing.assert_array_equal(pixels,expected)

    @unittest.skipUnless(inpainting.MODEL.is_file(), "Optional LaMa weights are unavailable")
    def test_lama_removes_outlined_text_without_network(self):
        rng = np.random.default_rng(42)
        image = np.full((384,384,3),[119,86,67],np.int16)
        image += rng.integers(-23,24,image.shape,dtype=np.int16)
        image = Image.fromarray(image.astype(np.uint8))
        mask = Image.new("L",image.size)
        font = ImageFont.truetype("arialbd.ttf",32)
        ImageDraw.Draw(image).text((90,158),"SPEECH",0,font=font,stroke_width=3,stroke_fill="white")
        ImageDraw.Draw(mask).text((90,158),"SPEECH",255,font=font)
        raw = np.array(mask,dtype=np.float32)/255
        remove = inpainting.textured_mask(raw,6)
        arr = np.array(image)
        with patch("socket.socket.connect",side_effect=AssertionError("network")):
            inpainting.restore(arr,0,0,remove)
        self.assertLess(np.percentile(arr[remove>0],99),195)
        self.assertGreater(np.percentile(arr[remove>0],1),20)
        np.testing.assert_array_equal(arr[remove==0],np.asarray(image)[remove==0])


if __name__ == "__main__":
    unittest.main()
