"""Exercise the offscreen queue with the same worker process as the desktop app."""
import os
from pathlib import Path
import tempfile
from time import monotonic
import unittest
from unittest.mock import patch

import pymupdf as pdf
from PySide6.QtCore import QSettings, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton

import app


class QueueTests(unittest.TestCase):
    def setUp(self):
        with patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen"}):
            self.qt = QApplication.instance() or QApplication([])
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.enterContext(patch.dict(os.environ, {"MOVAMANGA_LIBRARY": str(self.root / "library")}))
        settings = QSettings(str(self.root / "settings.ini"), QSettings.IniFormat)
        with patch.object(app, "QSettings", return_value=settings):
            self.window = app.MainWindow()
        self.warning = self.enterContext(patch.object(app.QMessageBox, "warning"))
        self.addCleanup(self.close_window)
        self.window.show()
        self.window.mode.setCurrentIndex(self.window.mode.findData("fast"))
        self.qt.processEvents()

    def close_window(self):
        w = self.window
        if w.job:
            w.cancel()
            w.job.kill()
            w.job.waitForFinished(5000)
        with patch.object(app.QMessageBox, "question", return_value=app.QMessageBox.Yes):
            w.close()
        self.qt.processEvents()

    def wait_for_workers(self):
        deadline = monotonic() + 45
        while self.window.active and monotonic() < deadline:
            QTest.qWait(20)
        self.assertIsNone(self.window.active, "The queue did not finish")

    def document(self, name="Test chapter 1.pdf", pages=2):
        path = self.root / name
        with pdf.open() as doc:
            for n in range(pages):
                doc.new_page().insert_text((130, 180+n*20), "Hello!", fontsize=28)
            doc.save(path)
        return path

    def control(self, parent, *, text="", symbol=""):
        matches = [b for b in parent.findChildren(QPushButton)
                   if (not text or b.text().strip() == text)
                   and (not symbol or b.property("symbol") == symbol)]
        self.assertEqual(len(matches), 1, (text, symbol))
        return matches[0]

    def click(self, widget):
        self.assertTrue(widget.isEnabled(), widget.toolTip())
        QTest.mouseClick(widget, Qt.LeftButton)
        self.qt.processEvents()

    def dialog(self, trigger, apply):
        errors = []
        called = []
        def interact():
            opened = self.qt.activeModalWidget()
            called.append(opened)
            try:
                self.assertIsNotNone(opened)
                apply(opened)
            except Exception as exc:
                errors.append(exc)
            finally:
                if opened and opened.isVisible():
                    opened.reject()
        QTimer.singleShot(0, interact)
        trigger()
        # The offscreen Qt platform has no window manager to reactivate
        # the parent after a modal dialog closes.
        self.window.activateWindow()
        self.qt.processEvents()
        if errors:
            raise errors[0]
        self.assertTrue(called, "Expected a modal dialog")

    def test_queue_double_click_keyboard_and_return(self):
        w = self.window
        paths = [self.document(), self.document("B.pdf")]
        w.open_files(paths)
        self.qt.processEvents()
        a, b = w.tasks
        row, name, status, _ = w.queue.rows[b]
        QTest.mouseDClick(name, Qt.LeftButton)
        self.qt.processEvents()
        self.assertIs(w.peek.task,b)
        self.assertTrue(w.peek.isVisible())
        self.assertFalse(w.peek.compare.button(1).isEnabled())
        self.assertFalse(w.peek.left.isEnabled())
        QTest.keyClick(w,Qt.Key_PageDown)
        self.assertEqual(w.peek.number.value(),2)
        self.assertFalse(w.peek.right.isEnabled())
        self.click(self.control(w.peek,symbol="plus"))
        self.assertFalse(w.peek.view.fit)
        self.click(self.control(w.peek,symbol="fit"))
        self.assertTrue(w.peek.view.fit)
        self.click(w.peek.back)
        self.assertIsNone(w.peek.task)
        self.assertTrue(w.in_queue() and w.queue.list_panel.isVisible())
        QTest.keyClick(row, Qt.Key_Return)
        self.assertIs(w.peek.task,b)
        self.assertEqual(w.peek.number.value(),2)
        self.click(w.peek.left)
        self.click(w.peek.right)
        self.click(self.control(w.peek,symbol="minus"))
        self.click(w.queue_btn)
        self.assertTrue(w.in_queue() and w.queue_btn.isChecked())
        QTest.mouseDClick(status,Qt.LeftButton)
        self.assertIs(w.peek.task,b)
        QTest.keyClick(w,Qt.Key_Escape)
        QTest.mouseDClick(row,Qt.LeftButton)
        self.assertIs(w.peek.task,b)
        self.click(w.peek.back)
        self.assertEqual(w.pending(),[a,b])
        self.assertEqual(w.saved_form[-1],0)
        self.warning.assert_not_called()

    def test_live_reader_does_not_interfere_with_real_workers(self):
        w = self.window
        w.open_files([self.document(),self.document("other.pdf")])
        self.click(w.action)
        a,b = w.tasks
        self.assertIs(w.active,a)
        self.click(self.control(w.queue.rows[a][0],symbol="view"))
        self.assertTrue(w.queue.progress.isVisible())
        self.assertTrue(w.peek.isVisible())
        self.assertFalse(w.peek.compare.button(1).isEnabled())
        self.click(w.peek.right)
        self.wait_for_workers()
        self.assertTrue(w.peek.compare.button(1).isEnabled())
        self.assertEqual(w.peek.number.value(),2)
        self.assertTrue(w.peek.edit_result.isVisible())
        self.assertEqual([a.state,b.state],["done","done"])
        self.click(w.peek.compare.button(1))
        self.click(w.peek.compare.button(0))
        self.click(w.peek.edit_result)
        self.assertIs(w.current_task,a)
        self.assertEqual(w.number.value(),2)
        self.assertEqual(w.compare.checkedId(),1)
        self.assertTrue(w.reader.back.isVisible())
        self.click(w.reader.back)
        QTest.mouseDClick(w.queue.rows[b][1],Qt.LeftButton)
        self.assertEqual(w.result,b.output)
        self.assertFalse(w.in_queue())
        self.click(w.left if w.number.value()>1 else w.right)
        QTest.keyClick(w,Qt.Key_Escape)
        self.assertTrue(w.in_queue())
        self.click(self.control(w.queue.rows[a][0],symbol="view"))
        self.assertEqual(w.number.value(),2)
        self.warning.assert_not_called()

    def test_row_controls_clear_retry_and_bad_source(self):
        w = self.window
        first, second = self.document(), self.document("B.pdf")
        self.click(w.queue_btn)
        with patch.object(app.QFileDialog,"getOpenFileNames",return_value=([str(first),str(second)],"")):
            self.click(w.queue.add_btn)
        a,b = w.tasks
        def row_button(t,symbol):
            return self.control(w.queue.rows[t][0],symbol=symbol)
        self.assertFalse(row_button(a,"up").isEnabled())
        self.assertFalse(row_button(b,"down").isEnabled())
        self.click(row_button(a,"down"))
        self.assertEqual(w.tasks,[b,a])
        self.click(row_button(a,"up"))
        self.assertEqual(w.tasks,[a,b])
        self.click(row_button(b,"close"))
        self.assertEqual(w.pending(),[a])
        missing = self.root/"missing.pdf"
        w.open_files([missing])
        bad = w.tasks[-1]
        QTest.mouseDClick(w.queue.rows[bad][1],Qt.LeftButton)
        self.assertIsNone(w.peek.task)
        self.assertTrue(w.queue.list_panel.isVisible())
        self.warning.assert_called_once()
        bad.state="error"
        w.refresh_queue()
        self.click(self.control(w.queue.rows[bad][0],text="Повторити"))
        self.assertEqual([t.source for t in w.pending()],[first,missing])
        with patch.object(app.QMessageBox,"question",side_effect=[app.QMessageBox.No,app.QMessageBox.Yes]):
            self.click(w.queue.clear_btn)
            self.assertEqual(len(w.tasks),2)
            self.click(w.queue.clear_btn)
            self.assertFalse(w.tasks)
        self.assertTrue(first.exists() and second.exists())

    def test_completed_file_while_other_job_runs_and_keyboard_focus(self):
        w = self.window
        w.open_files([self.document(),self.document("Part 2.pdf")])
        first,second=w.tasks
        self.click(w.action)
        end=monotonic()+35
        while w.active is first and monotonic()<end:
            QTest.qWait(20)
        self.assertIs(w.active,second)
        self.click(self.control(w.queue.rows[first][0],symbol="view"))
        self.assertIs(w.peek.task,first)
        self.assertFalse(w.peek.edit_result.isVisible())
        self.assertTrue(w.peek.compare.button(1).isChecked())
        self.assertEqual(w.active_filename.toolTip(),str(second.source))
        self.click(w.peek.compare.button(0))
        self.click(w.peek.back)
        self.wait_for_workers()
        self.assertTrue(second.output.is_file())
        self.warning.assert_not_called()

    def test_series_buttons_and_import(self):
        w = self.window
        data = self.root/"examples.jsonl"
        data.write_text('{"source":"Hi!","translation":"Вітаю!"}\n',"utf8")
        def set_series(dlg, name="Example"):
            dlg.choices.setCurrentText(name)
            dlg.load()
            dlg.terms.setPlainText("Lina = Ліна")
            dlg.notes.setPlainText("Ліна — дівчина.")
            with patch.object(app.QFileDialog,"getOpenFileName",return_value=(str(data),"")):
                self.control(dlg,text="Імпорт прикладів").click()
            self.control(dlg,text="Застосувати").click()
        w.open_files([self.document(),self.document("Other.pdf")])
        self.dialog(w.series_btn.click,set_series)
        self.assertEqual([t.category for t in w.tasks],["Example","Example"])
        self.assertEqual(app.series.Memory("Example").samples("en"),[("Hi!","Вітаю!")])
        target=w.tasks[0]
        self.dialog(self.control(w.queue.rows[target][0],symbol="edit").click,
                    lambda dlg:set_series(dlg,"Different"))
        self.assertEqual(target.category,"Different")
        self.assertEqual(w.tasks[1].category,"Example")
        self.dialog(w.series_btn.click,lambda dlg:self.control(dlg,text="Скасувати").click())
        self.assertEqual(target.category,"Different")
        self.warning.assert_not_called()

    def test_open_settings_and_page_navigation(self):
        w = self.window
        src=self.document()
        with patch.object(app.QFileDialog,"getOpenFileNames",return_value=([str(src)],"")):
            self.click(self.control(w.welcome,symbol="open"))
            self.assertEqual(w.source,src)
            self.click(w.open_btn)
        for i in (1,2,0):
            self.click(w.language.button(i))
            self.assertEqual(w.language.checkedId(),i)
        with patch.object(app.QFileDialog,"getExistingDirectory",return_value=str(self.root)):
            self.click(w.out_path)
            self.assertEqual(w.folder,self.root)
            self.click(w.reset_folder)
            self.assertIsNone(w.folder)
        w.scope.setCurrentIndex(1)
        w.quality.setCurrentIndex(w.quality.findData(1600))
        w.face.setCurrentIndex(w.face.findData("sans"))
        self.click(w.right)
        self.assertEqual(w.original.height,1600)
        self.click(w.left)
        self.click(self.control(w.reader,symbol="plus"))
        self.assertFalse(w.view.fit)
        self.click(self.control(w.reader,symbol="minus"))
        self.click(self.control(w.reader,symbol="fit"))
        self.assertTrue(w.view.fit)
        self.click(w.queue_btn)
        QTest.keyClick(w,Qt.Key_PageDown)
        self.click(w.queue_btn)
        self.assertEqual(w.number.value(),1)
        self.assertEqual(w.scope.currentData(),"one")
        self.assertTrue(w.page_options.isVisible())
        self.warning.assert_not_called()

    def test_result_edit_add_save_reopen_and_external_controls(self):
        w = self.window
        w.open_files([self.document()])
        w.scope.setCurrentIndex(1)
        self.click(w.right)
        self.click(w.action)
        self.wait_for_workers()
        self.assertEqual(w.only,2)
        self.assertEqual(w.number.value(),2)
        self.assertTrue(w.result.exists())
        self.click(w.compare.button(0))
        self.assertEqual(w.compare.checkedId(),0)
        self.click(w.compare.button(1))
        with patch.object(app.QDesktopServices,"openUrl",return_value=True) as launch:
            self.click(self.control(w.panels.widget(1),symbol="export"))
            self.click(self.control(w.panels.widget(1),symbol="open"))
            self.assertEqual([Path(c.args[0].toLocalFile()) for c in launch.call_args_list],
                             [w.result,w.result.parent])
        w.listing.setCurrentRow(0)
        self.assertTrue(w.edit.isEnabled())
        self.dialog(w.edit.click,lambda dlg:self.control(dlg,text="Скасувати").click())
        self.assertFalse(w.dirty)
        def edit(dlg):
            dlg.skip.click()
            self.assertFalse(dlg.edit.isEnabled())
            dlg.skip.click()
            dlg.edit.setPlainText("Вітаю!")
            dlg.remember.click()
            self.control(dlg,text="Застосувати").click()
        self.dialog(w.edit.click,edit)
        self.assertEqual(w.regions[0]["translation"],"Вітаю!")
        self.assertTrue(w.dirty)
        self.assertFalse(w.project_btn.isEnabled())
        self.click(w.add)
        self.assertTrue(w.view.drawing)
        QTest.keyClick(w,Qt.Key_Escape)
        self.assertFalse(w.view.drawing)
        self.click(w.add)
        from PySide6.QtCore import QPointF
        def draw():
            target=w.view.viewport()
            a=w.view.mapFromScene(QPointF(120,900))
            b=w.view.mapFromScene(QPointF(480,1010))
            QTest.mousePress(target,Qt.LeftButton,pos=a)
            QTest.mouseMove(target,b)
            QTest.mouseRelease(target,Qt.LeftButton,pos=b)
        def add(dlg):
            dlg.original_text.setPlainText("New text")
            dlg.edit.setPlainText("Новий текст")
            self.control(dlg,text="Застосувати").click()
        self.dialog(draw,add)
        self.assertEqual(len(w.regions),2)
        self.click(w.reader.back)
        self.click(self.control(w.queue.rows[w.tasks[0]][0],symbol="view"))
        self.assertTrue(w.dirty)
        self.click(w.action)
        self.wait_for_workers()
        self.assertIn("_uk_edit",w.result.stem)
        self.click(w.action)
        self.wait_for_workers()
        self.assertIn("_uk_clean",w.result.stem)
        with patch.object(app.QMessageBox,"information") as msg:
            self.click(w.project_btn)
            msg.assert_called_once()
        project=w.result.with_suffix(".mova")
        self.assertTrue(project.exists())
        self.click(self.control(w.panels.widget(1),symbol="refresh"))
        self.assertIsNone(w.result)
        w.open_files([project])
        self.assertEqual(w.regions[-1]["translation"],"Новий текст")
        self.warning.assert_not_called()

    def test_waiting_order_and_duplicate_paths(self):
        w = self.window
        a, b = self.root / "A.pdf", self.root / "B.pdf"
        w.open_files([a, b, a])
        self.assertTrue(w.in_queue())
        self.assertEqual([task.source for task in w.tasks], [a, b])
        first, second = w.tasks
        w.move_task(second, -1)
        self.assertEqual(w.pending(), [second, first])
        w.remove_task(first)
        w.remove_task(second)
        self.assertFalse(w.action.isEnabled())

    def test_online_notice_and_local_mode(self):
        w = self.window
        self.assertGreaterEqual(w.mode.findData("quality"),0)
        w.mode.setCurrentIndex(w.mode.findData("online"))
        self.assertIn("зберігає",w.mode_hint.text())
        self.assertIn("MyMemory",w.offline.text())
        self.assertTrue(w.mode_hint.isVisible())
        w.mode.setCurrentIndex(w.mode.findData("balanced"))
        self.assertIn("Офлайн",w.offline.text())

    def test_skip_error_append_and_open_result(self):
        w = self.window
        good = self.root / "Розділ 3.pdf"
        with pdf.open() as doc:
            doc.new_page().insert_text((160, 300), "Hello!", fontsize=28)
            doc.save(good)
        skip = self.root / "Розділ 1.pdf"
        skip.write_bytes(good.read_bytes())
        bad = self.root / "Розділ 2.pdf"
        bad.write_bytes(b"broken PDF")
        w.open_files([skip, bad])
        w.action.click()
        self.assertIs(w.active, w.tasks[0])
        self.assertTrue(w.queue.progress.isVisible())
        self.assertTrue(w.queue.progress.title.text())
        w.open_files([good])
        w.skip.click()
        self.wait_for_workers()
        self.warning.assert_not_called()
        self.assertEqual([t.state for t in w.tasks], ["cancelled", "error", "done"])
        self.assertTrue(w.tasks[1].error)
        self.assertFalse(w.queue.progress.isVisible())
        result = w.tasks[2]
        self.assertTrue(result.output.is_file())
        self.assertEqual(result.output.parent.name, result.category)
        self.assertEqual(result.translated, 1)
        w.view_task(result)
        self.assertEqual(w.result, result.output)
        self.assertEqual(w.regions[0]["translation"], "Привіт!")
        w.regions[0]["translation"] = "Вітаю!"
        app.save_page(w.cache_path(), w.original.size, w.regions)
        w.dirty.add(0)
        w.review_action()
        w.action.click()
        self.wait_for_workers()
        self.assertIn("_uk_edit", result.output.stem)
        self.assertEqual(w.result, result.output)
        w.toggle_queue()
        self.assertIn(result, w.tasks)
        w.view_task(result)
        self.assertEqual(w.regions[0]["translation"], "Вітаю!")
        w.toggle_queue()
        w.retry_task(w.tasks[1])
        self.assertEqual([t.source for t in w.pending()], [bad])

    def test_stop_keeps_other_files_waiting(self):
        w = self.window
        source = self.root / "A.pdf"
        with pdf.open() as doc:
            doc.new_page()
            doc.save(source)
        w.open_files([source, self.root / "B.pdf"])
        w.action.click()
        w.action.click()
        self.wait_for_workers()
        self.assertEqual([t.state for t in w.tasks], ["cancelled", "waiting"])
        self.assertTrue(w.action.isEnabled())
        self.assertFalse((self.root / "A_uk.pdf").exists())
