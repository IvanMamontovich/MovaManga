"""Model-independent checks for context, validation and fallbacks."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from contextual import ContextTranslator, Stopped
from series import Memory


class ContextTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.memory = Memory("Book", Path(folder.name))
        self.memory.configure("Ліна говорить із братом.", {"Lina":"Ліна"})
        self.memory.commit("1", "chapter1", {0:[("Hurry!", "Швидше!")]}, {}, "Вони шукали ключ.")
        self.model = ContextTranslator(self.memory, "2", lambda:False)
        self.addCleanup(self.model.close)

    def test_story_glossary_and_recent_context(self):
        first = {"lines":{"1":"Ліна знайшла його!"}, "names":[
            {"source":"Lina", "uk":"Лайна"}], "summary":"Ключ у Ліни."}
        second = {"lines":{"1":"Вона відчинила двері."}}
        with patch.object(self.model.local, "generate", side_effect=[first,second]) as call:
            self.model.translate(["Lina found it!"], "en", 0, lambda s:None)
            self.model.translate(["She opened the door."], "en", 1, lambda s:None)
        data = json.loads(call.call_args.args[0][1]["content"])
        self.assertIn("Швидше", data["previous"])
        self.assertIn("шукали ключ", data["previous"])
        self.assertIn("Ліна знайшла", data["previous"])
        self.assertEqual(data["glossary"]["Lina"], "Ліна")
        self.assertIn("братом",data["notes"])
        self.assertEqual(data["bubbles"], {"1":"She opened the door."})

    def test_retry_only_missing_or_invalid_ids(self):
        data = [{"lines":{"1":"Стривай!", "2":"Hello!"}},
                {"lines":{"1":"Зайве", "3":"Хто там?"}}]
        with patch.object(self.model.local, "generate", side_effect=data) as call, \
             patch.object(self.model.fast, "translate", return_value=["Хто там?"]):
            out = self.model.translate(["Wait!", "Hello!", "Who's there?"], "en", 0, lambda s:None)
        self.assertEqual(out, ["Зачекай!", "Привіт!", "Хто там?"])
        self.assertEqual(self.model.fallback,0)
        retry = json.loads(call.call_args.args[0][1]["content"])
        self.assertEqual(list(retry["bubbles"]), ["3"])

    def test_abort_does_not_save_or_silently_run_quick_translation(self):
        with patch.object(self.model.local, "generate", side_effect=Stopped):
            with self.assertRaises(Stopped):
                self.model.translate(["Hello!"], "en", 0, lambda s:None)
        self.assertEqual(len(self.memory.chapters),1)
        self.assertEqual(self.model.fallback,0)

    def test_broken_service_preserves_order(self):
        with patch.object(self.model.local, "generate", side_effect=OSError("model error")):
            out=self.model.translate(["Hello!", "Thank you!"], "en", 0, lambda s:None)
        self.assertEqual(out, ["Привіт!", "Дякую!"])
        self.assertEqual(self.model.model_error, "model error")

    def test_unresolved_keeps_exact_ocr_for_renderer(self):
        with patch.object(self.model.local, "generate", return_value={"lines":{}}), \
             patch.object(self.model.fast, "translate", return_value=["bad text"]):
            out = self.model.translate(["BAD TEXT"], "en", 3, lambda s:None)
        self.assertEqual(out, ["BAD TEXT"])
        self.assertEqual(self.model.unresolved, 1)
        self.assertEqual(self.model.fallback, 1)

    def test_previous_page_echo_retried_without_transcript(self):
        self.model.recent = "She is coming! → Вона вже йде!"
        data = [{"lines":{"1":"Вона вже йде!"}}, {"lines":{"1":"Біля дверей."}}]
        with patch.object(self.model.local, "generate", side_effect=data) as call, \
             patch.object(self.model.fast, "translate", return_value=["Біля дверей."]):
            out = self.model.translate(["By the door."], "en", 3, lambda s:None)
        self.assertEqual(out, ["Біля дверей."])
        self.assertEqual(json.loads(call.call_args.args[0][1]["content"])["previous"], "")

    def test_exact_name_beats_inconsistent_spelling(self):
        with patch.object(self.model.local, "generate", return_value={"lines":{"1":"Лайна"}}):
            self.assertEqual(self.model.translate(["LINA"], "en", 1, lambda s:None), ["Ліна"])
