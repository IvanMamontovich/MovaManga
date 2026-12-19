import unittest
from unittest.mock import patch

import translation


class TranslationTests(unittest.TestCase):
    def setUp(self):
        self.translator = translation.Translator()

    def test_short_dialogue_and_punctuation(self):
        self.assertEqual(self.translator.translate(["  ", "HI!", "YES... NO?!", "?!", "007"], "en"),
                         ["", "Привіт!", "Так… Ні?!", "?!", "007"])
        self.assertEqual(self.translator.translate(["こ んに\nちは！ありがとう。", "何！？"], "ja"),
                         ["Привіт! Дякую.", "Що!?"])
        self.assertIsNone(self.translator._model)

    def test_case_wrap_and_segmentation(self):
        self.assertEqual(translation._sentences("CAN I DO SOME-\nTHING? IT'S LATE.", "en"),
                         ["Can I do something?", "It's late."])
        self.assertEqual(translation._sentences("見て！猫だ！", "ja"), ["見て!", "猫だ!"])

    def test_bad_language_and_cancellation(self):
        with self.assertRaises(ValueError):
            self.translator.translate(["Hello"], "xx")
        self.assertEqual(self.translator.translate(["Hello", "What time is it?"], "en",
                                                   cancelled=lambda: True), ["", ""])
        self.assertIsNone(self.translator._model)

    def test_duplicate_sentences_and_order(self):
        with patch.object(self.translator, "_load"), \
             patch.object(self.translator, "_batch", return_value=["Хто там?"]) as batch:
            result = self.translator.translate(["WHO'S THERE?", "YES!", "Who's there?"], "en")
        batch.assert_called_once_with(["Who's there?"], "en")
        self.assertEqual(result, ["Хто там?", "Так!", "Хто там?"])

    def test_candidate_choice(self):
        self.assertEqual(translation._best("Come here!", ["Іди сюды!", "Іди сюди."]),
                         "Іди сюди!")
        self.assertEqual(translation._best("Sure?", ["Так? - Авжеж!", "Точно?"]), "Точно?")

    @unittest.skipIf(translation.missing_models(), "Install NLLB to run inference")
    def test_real_cpu_translation_without_network(self):
        with patch("socket.socket.connect", side_effect=AssertionError("Unexpected network access")):
            english = self.translator.translate(["WHERE IS MY SISTER?", "IT'S A TRAP!"], "en")
            japanese = self.translator.translate(["明日は雨が降るよ。", "見て！猫だ！"], "ja")
        self.assertIn("сестр", english[0].lower())
        self.assertIn("пастк", english[1].lower())
        self.assertIn("дощ", japanese[0].lower())
        self.assertEqual(japanese[1].count("!"), 2)


if __name__ == "__main__":
    unittest.main()
