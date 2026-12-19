"""Offscreen desktop smoke test. Never read or overwrite a real preference."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

import app


class ThemeTest(unittest.TestCase):
    def test_theme_persists_without_recolouring_pages(self):
        with patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen"}):
            qt = QApplication.instance() or QApplication([])
        qt.setStyle("Fusion")
        with tempfile.TemporaryDirectory() as folder:
            filename = str(Path(folder) / "settings.ini")
            with patch.object(app, "QSettings") as settings:
                settings.side_effect = lambda *_: QSettings(filename, QSettings.IniFormat)
                window = app.MainWindow()
                self.assertTrue(window.dark)
                window.view.show_image(Image.new("RGB", (95, 120), "#77abce"))
                picture = window.view.scene().items()[0]
                before = picture.pixmap().toImage()
                window.theme_btn.click()
                self.assertFalse(window.dark)
                self.assertEqual(picture.pixmap().toImage(), before)
                window.close()
                reopened = app.MainWindow()
                self.assertFalse(reopened.dark)
                reopened.close()


if __name__ == "__main__":
    unittest.main()
