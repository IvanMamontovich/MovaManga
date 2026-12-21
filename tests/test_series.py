import os
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

import series


class SeriesTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name) / "library"
        self.enterContext(patch.dict(os.environ, {"MOVAMANGA_LIBRARY": ""}))
        self.enterContext(patch.object(series, "LIBRARY", self.root))

    def test_isolated_worker_library(self):
        private = self.root / "private"
        with patch.dict(os.environ, {"MOVAMANGA_LIBRARY": str(private)}):
            series.Memory("Фенікс").configure("Птах", {})
            self.assertEqual(series.names(), ["Фенікс"])
        self.assertEqual(series.names(), [])
        self.assertEqual(series.Memory("Фенікс", root=private).notes, "Птах")

    def test_grouping(self):
        for stem, expected in {
            "Fox Volume 1 - 1-48": "Fox",
            "Fox Volume 2 - PDF Room": "Fox",
            "Fox_v12_ch13": "Fox",
            "Fox Chapter 12.5": "Fox",
            "Лис. Том 3 - Глава 7": "Лис",
            "Лис - Розділ 01": "Лис",
            "Лис - Розділ № 2": "Лис",
            "Лис_002_uk (2)": "Лис",
            "86 Vol. 2": "86",
            "月の狐第12話": "月の狐",
            "月の狐３巻": "月の狐",
            "Chapter 15": "Forest",
            "001": "Forest",
            "The Fool": "The Fool",
        }.items():
            path = Path("Forest") / (stem + ".pdf")
            with self.subTest(stem=stem):
                self.assertEqual(series.guess(path), expected)

    def test_safe_paths(self):
        for name in ("..", "  ", "../x", "Nul", "NUL.txt", "ＡＵＸ", "COM¹", "a..b",
                     "LPT2", "abc .", 'c:\\foo?:bar*', "\n:|\t<>\"/\\", "👁" * 280):
            with self.subTest(name=name):
                safe = series.clean(name)
                self.assertTrue(safe)
                self.assertNotRegex(safe, r'[<>/\\:"|?*]|\.\.|[. ]$')
                self.assertNotIn(safe.partition(".")[0].upper(), ("NUL", "AUX", "COM1", "LPT2"))
                self.assertLessEqual(len(safe), 80)
                self.assertEqual(series.clean(safe), safe)

    def test_context_order_and_partial_updates(self):
        memory = series.Memory("Ліс")
        self.assertEqual(series.names(), [])
        self.assertEqual(memory.history("one", 0), "")
        self.assertFalse(self.root.exists())
        memory.commit("one", "first.pdf", {0: [("Fox", "Лис")], 1: [("Rain", "Дощ")]},
                      {}, "Початок")
        memory.commit("two", "second.pdf", {0: [("Day", "День")]}, {}, "Наступного дня")
        memory.commit("one", "revised.pdf", {1: [("Rain", "Злива")]}, {}, "")
        self.assertEqual(memory.chapters, [("revised.pdf", "Початок"), ("second.pdf", "Наступного дня")])
        self.assertEqual(memory.history("one", 0), "")
        self.assertEqual(memory.history("one", 1), "Fox → Лис")
        self.assertEqual(memory.history("two", 0), "Початок\nFox → Лис\nRain → Злива")
        self.assertTrue(memory.history("three", 0).endswith("Day → День"))
        self.assertEqual(series.Memory("Сад").history("three", 0), "")
        self.assertEqual(series.names(), ["Ліс"])

    def test_manual_terms_and_worker_race(self):
        editor = series.Memory("Парк")
        editor.commit("a", "1.pdf", {}, {"Sam": "Сам", "Liz": "Лізі"}, "")
        worker = series.Memory("ПАРК")
        editor.glossary.pop("Liz")
        editor.glossary["Sam"] = "Сем"
        editor.configure("Сем — дівчина", editor.glossary)
        worker.commit("b", "2.pdf", {}, {"SAM": "Сам", "LIZ": "Ліза", "Ben": "Бен"}, "Зустріч")
        self.assertEqual(worker.glossary, {"Sam": "Сем", "Ben": "Бен"})
        editor.configure("Знайомство", {"Sam": "Сем", "Liz": "Ліз"})
        saved = series.Memory("парк", root=self.root)
        self.assertEqual(saved.notes, "Знайомство")
        self.assertEqual(saved.glossary, {"Sam": "Сем", "Ben": "Бен", "Liz": "Ліз"})
        self.assertEqual(series.names(), ["Парк"])
        self.assertEqual(saved.chapters[-1], ("2.pdf", "Зустріч"))

    def test_context_is_bounded(self):
        memory = series.Memory("Вітер")
        for i in range(10):
            memory.commit(str(i), f"{i}.pdf", {0: [("ABC", "Абв" * 300), ("Next", str(i))]},
                          {}, "Раніше" * 200)
        context = memory.history("next", 0)
        self.assertLessEqual(len(context), 1400)
        self.assertTrue(context.endswith("Next → 9"))
