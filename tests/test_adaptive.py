from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch, Mock

from adaptive import Adaptive
from contextual import Stopped
import online
from recognition import _combine
from selection import Style, clean_answer, polish, read_examples
from series import Memory


def response(text):
    return {"responseStatus": "200", "responseData": {"translatedText": text}}


class AdaptiveTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.memory = Memory("Story", self.root)
        request = patch("online.request", side_effect=AssertionError("unexpected network"))
        self.http = request.start()
        self.addCleanup(request.stop)

    def engine(self, mode="online"):
        runner = Adaptive(mode, self.memory, "digest", "en", lambda:False)
        self.addCleanup(runner.close)
        return runner

    def test_api_caches_and_records_counts_only(self):
        self.http.side_effect = [response("Поглянь на птаха!")]
        api = online.MyMemory(lambda:False, self.root)
        for _ in range(2):
            self.assertEqual(api.lookup("Look at the bird!", "en"), "Поглянь на птаха!")
        self.http.assert_called_once_with("Look at the bird!", "en")
        self.assertEqual((api.sent, api.accepted), (1, 1))
        with closing(sqlite3.connect(self.root / "online_usage.sqlite3")) as db:
            rows = db.execute("SELECT * FROM usage").fetchall()
        self.assertEqual(len(rows), 1)
        self.assertEqual(len(rows[0]), 2)
        self.assertIsInstance(rows[0][0], int)
        self.assertEqual(rows[0][1], len("Look at the bird!"))

    def test_oversize_and_sensitive_segments_skip_network(self):
        api = online.MyMemory(lambda:False, self.root)
        for text in ["あ"*167, "a"*501, "Phone 12345678901", "L@b.org", "https://example.org",
                     "one\ntwo", "123", ""]:
            self.assertEqual(api.lookup(text, "ja"), "")
        self.assertEqual(api.lookup("Plain text", "xx"), "")
        self.http.assert_not_called()

    def test_quota_persists_and_expires(self):
        with patch("online.time.time", return_value=100000):
            self.assertTrue(online.reserve(4995,self.root))
            self.assertTrue(online.reserve(5,self.root))
            worker = online.MyMemory(lambda:False, self.root)
            self.assertEqual(worker.lookup("Test", "en"), "")
            self.assertIn("ліміт", worker.reason)
        with patch("online.time.time", return_value=186400):
            self.assertTrue(online.reserve(5, self.root))

    def test_network_failure_stops_new_requests_and_continues_locally(self):
        for error in (OSError("offline"), {"responseStatus": 429}, {"quotaFinished":True}, None):
            self.http.reset_mock()
            self.http.side_effect = [error]
            runner = self.engine()
            runner._llm = Mock(return_value={"B1":"Залишайся.", "B2":"Не йди."})
            self.assertEqual(runner.translate(["Stay.", "Don't go."], "en", 3, lambda s:None),
                             ["Залишайся.", "Не йди."])
            self.http.assert_called_once_with("Stay.", "en")
            self.assertTrue(runner.stats()["online_error"])
            self.assertEqual(runner.stats()["online_skipped"], 2)

    def test_verified_text_local_only_and_in_history(self):
        self.memory.learn("en", [("My treat.", "Я пригощаю.")])
        runner = self.engine()
        self.assertEqual(runner.translate(["MY TREAT.", "Mom!", "Thanks…"], "en", 0, lambda s:None),
                         ["Я пригощаю.", "Мамо!", "Дякую…"])
        self.assertIn("Я пригощаю.", runner.recent)
        self.http.assert_not_called()

    def test_online_sends_only_current_text_and_compares_drafts(self):
        self.memory.configure("Ліна — дівчина.", {"Lina":"Ліна"})
        self.http.side_effect = [response("Ти готовий, Ліна?")]
        runner = self.engine()
        runner._llm = Mock(return_value={"B1":"Ти готова, Ліна?"})
        runner.fast.translate = Mock(return_value=["Ти готовий, Ліна?"])
        result = runner.translate(["Are you ready, Lina?"], "en", 0, lambda s:None)
        self.assertEqual(result, ["Ти готова, Ліна?"])
        self.http.assert_called_once_with("Are you ready, Lina?", "en")
        self.assertEqual(runner._llm.call_args.args[-1], {"B1":"Ти готовий, Ліна?"})
        runner.fast.translate.assert_called_once()

    def test_pdf_online_then_edit_does_not_send_text_again(self):
        from engine import process, pdf, load_page
        source = self.root / "private.pdf"
        work = self.root / "work"
        with pdf.open() as doc:
            doc.new_page().insert_text((70,150), "Where is the river?", fontsize=22)
            doc.save(source)
        self.memory.configure("Локальна нотатка.", {"River":"Річка"})
        self.http.side_effect = [response("Де річка?")]
        with patch.dict(os.environ, MOVAMANGA_LIBRARY=str(self.root)), \
                patch.object(Adaptive,"_llm",return_value={"B1":"Де річка?"}):
            report = process(source,self.root / "read.pdf",work,mode="online",series_name="Story")
            self.assertEqual(report["online_sent"],1)
            self.assertEqual(report["translated"],1)
            self.assertEqual(load_page(work/"0.json")[1][0]["translation"],"Де річка?")
            process(source,self.root / "review.pdf",work,mode="online",series_name="Story",review=True)
        self.http.assert_called_once_with("Where is the river?", "en")

    def test_local_failure_and_cancellation(self):
        runner = self.engine("balanced")
        runner._llm = Mock(side_effect=OSError("unavailable"))
        runner.fast.translate = Mock(return_value=["Я йду."])
        self.assertEqual(runner.translate(["I am coming."],"en",0,lambda s:None), ["Я йду."])
        self.assertEqual(runner.fallback,1)
        self.assertEqual(runner.model_error,"Qwen")
        runner.cancelled = lambda:True
        with self.assertRaises(Stopped):
            runner.translate(["Stop."],"en",0,lambda s:None)
        with self.assertRaises(Stopped):
            online.MyMemory(lambda:True,self.root).lookup("Look over here!", "en")

    def test_quality_closes_models_and_checks_all_five(self):
        runner = self.engine("quality")
        runner._llm = Mock(return_value={"B1":"Не йди."})
        runner.fast.translate = Mock(return_value=["Не йди."])
        with patch("adaptive.LocalModel") as hy, patch("gemma.Gemma") as gemma, \
                patch.object(runner.style,"choose",wraps=runner.style.choose) as select:
            hy.return_value.infer.return_value = {"choices":[{"message":{"content":"Залишся."}}]}
            gemma.return_value.translate.return_value = "Не йди."
            self.assertEqual(runner.quality({3:["Don't go."]},lambda *args:None),{3:["Не йди."]})
            self.assertEqual(len(select.call_args.args[1]), 5)
            hy.return_value.close.assert_called_once()
            gemma.return_value.close.assert_called_once()
        self.assertEqual(runner._llm.call_count,2)

    def test_review_flags_and_bad_answers(self):
        self.memory.configure("", {"Lina":"Ліна"})
        runner = self.engine("balanced")
        runner._llm = Mock(return_value={"B1":"Привіт!"})
        runner.translate(["Hi, Lina!"], "en", 4, lambda s:None)
        self.assertEqual(runner.flags[4],{0})
        self.assertEqual(clean_answer("Stop!","Стій! | Стій!", "en"),"Стій!")
        for ans in ("Привіт! | Гей!", "Два рази", "Ти見 2", "<b>Двічі</b> 2", None):
            self.assertFalse(clean_answer("2 times", ans, "en"))

    def test_agreement_does_not_change_another_speaker(self):
        style = Style([], {}, "Міо — дівчинка. Кім — юнак.")
        self.assertEqual(style.restore_names("", "Я був там, Міо."), "Я був там, Міо.")
        self.assertEqual(style.restore_names("", "Кім, ти вже прийшла?"), "Кім, ти вже прийшов?")
        self.assertEqual(style.restore_names("", "Міо, ти ще не готовий?"), "Міо, ти ще не готова?")

    def test_grammar_changes_require_matching_source_and_verb(self):
        self.assertEqual(polish("He taught us new tricks.", "Він навчив нас новим трюкам."),
                         "Він навчив нас нових трюків.")
        self.assertEqual(polish("They learned all kinds of rules.", "Вчилися. Вірили всім словам."),
                         "Вчилися. Вірили всім словам.")
        self.assertEqual(polish("Let me give you a map.", "Дозвольте мені дати вам карту."),
                         "Я дам вам карту.")
        self.assertFalse(clean_answer("Are you here?", "Ви are you тут?", "en"))

    def test_examples_are_scoped_by_language_and_series(self):
        path = self.root / "verified.jsonl"
        rows = [dict(source="A",translation="Раз",approved=False),
                dict(source="B",translation="Два",lang="ru"),
                dict(source="C",translation="Три",lang="en")]
        path.write_text("\n".join(map(json.dumps,rows)), "utf8")
        terms,pairs = read_examples(path, "en")
        self.assertEqual(pairs,[("C","Три")])
        self.memory.configure("", terms,examples=pairs)
        self.assertEqual(self.memory.samples("en"), pairs)
        self.assertFalse(self.memory.samples("ru"))
        self.assertFalse(Memory("Other",self.root).samples("en"))
        profile = self.root / "profile.json"
        profile.write_text(json.dumps({"source":"en","target":"uk","examples":{"one":pairs}}),"utf8")
        self.assertEqual(read_examples(profile,"en")[1],pairs)
        with self.assertRaises(ValueError):
            read_examples(profile,"ja")

    def test_recover_partial_ocr_and_its_full_mask(self):
        import numpy as np
        base = dict(box=[25,55,80,85],confidence=.6,source="HERE")
        other = dict(box=[10,20,90,90],confidence=.6,source="COME HERE!",
                     mask=np.ones((70,80),dtype=np.uint8))
        chosen, = _combine([base],[other],"en")
        self.assertEqual(chosen["source"],"COME HERE!")
        self.assertEqual(chosen["box"],other["box"])
        self.assertIs(chosen["mask"],other["mask"])
        self.assertEqual(chosen["ocr_alternative"],"HERE")
