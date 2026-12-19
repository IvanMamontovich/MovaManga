"""MovaManga desktop client."""
from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile

from PySide6.QtCore import Qt, QProcess, QTimer, QSettings, QSignalBlocker, QUrl
from PySide6.QtGui import QIcon, QDesktopServices, QShortcut, QKeySequence, QPainter, QPen, QColor, QFontDatabase
from PySide6.QtWidgets import (QApplication, QButtonGroup, QComboBox, QFileDialog,
    QFrame, QHBoxLayout, QLabel, QListWidget, QMainWindow, QMessageBox, QPushButton,
    QProgressBar, QScrollArea, QSizePolicy, QSpinBox, QStackedWidget, QVBoxLayout, QWidget)

from design import LOGO, STYLE, DARK, LIGHT, palette, svg, icon
from viewer import Welcome, Viewer, Editor, label, button
from engine import load_page, save_page, open_pdf, render
import project

ROOT = Path(__file__).resolve().parent
LANGUAGE_NAMES = {"en": "Англійська", "ja": "Японська", "ru": "Російська"}


def layout(parent, horizontal=False, margin=0, spacing=8):
    box = QHBoxLayout() if horizontal else QVBoxLayout()
    box.setContentsMargins(margin, margin, margin, margin)
    box.setSpacing(spacing)
    if isinstance(parent, QWidget):
        parent.setLayout(box)
    else:
        parent.addLayout(box)
    return box


def divider(parent, vertical=False):
    line = QFrame()
    line.setObjectName("rule")
    line.setFixedWidth(1) if vertical else line.setFixedHeight(1)
    parent.addWidget(line)


class ChoiceBox(QComboBox):
    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(self.palette().buttonText().color(), 1.6))
        x, y = self.width()-18, self.height()//2
        painter.drawLine(x-4, y-2, x, y+2)
        painter.drawLine(x, y+2, x+4, y-2)
        painter.end()


def choices(parent, title, values):
    parent.addWidget(label(title, "field"))
    combo = ChoiceBox()
    for name, value in values:
        combo.addItem(name, value)
    combo.setAccessibleName(title)
    combo.setCursor(Qt.PointingHandCursor)
    parent.addWidget(combo)
    parent.addSpacing(5)
    return combo


def segmented(parent, items):
    group = QButtonGroup(parent.parentWidget())
    row = layout(parent, True, spacing=5)
    for i, title in enumerate(items):
        b = button(title, lambda: None, "seg")
        b.setCheckable(True)
        group.addButton(b, i)
        row.addWidget(b)
        row.setStretch(i, 1)
    group.button(0).setChecked(True)
    return group


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("MovaManga  •  Переклад коміксів українською")
        self.setWindowIcon(QIcon(svg(LOGO, 64, 64)))
        screen = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1170, screen.width()-32), min(795, screen.height()-48))
        self.setMinimumSize(900, 600)
        self.setAcceptDrops(True)
        self.settings = QSettings(QSettings.IniFormat, QSettings.UserScope, "MovaManga", "MovaManga")
        self.doc = self.source = self.result = self.job = self.work = None
        self.temp = self.folder = self.translated_doc = None
        self.dirty = set()
        self.regions = []
        self.original = self.preview = None
        self.close_after = False
        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        main = layout(root, spacing=0)
        bar = layout(main, True, spacing=12)
        bar.setContentsMargins(23, 14, 23, 14)
        logo = QLabel()
        logo.setPixmap(svg(LOGO, 37, 37))
        bar.addWidget(logo)
        bar.addWidget(label("MovaManga", "brand"))
        bar.addSpacing(9)
        self.filename = label("", "file")
        self.filename.setMinimumWidth(0)
        self.filename.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        bar.addWidget(self.filename, 1)
        self.offline = label("●   Офлайн", "chip")
        self.offline.setToolTip("Моделі працюють на цьому комп’ютері")
        bar.addWidget(self.offline)
        self.theme_btn = button("", self.toggle_theme, "plain")
        bar.addWidget(self.theme_btn)
        self.open_btn = button("  Відкрити", self.choose, symbol="open", tip="Відкрити PDF або проєкт .mova (Ctrl+O)")
        bar.addWidget(self.open_btn)
        divider(main)
        body = layout(main, True, spacing=0)
        self.board = QStackedWidget()
        self.board.setObjectName("board")
        body.addWidget(self.board, 1)
        home = QWidget()
        home_box = layout(home, margin=29)
        self.welcome = Welcome(self.choose)
        home_box.addWidget(self.welcome)
        self.board.addWidget(home)
        self._viewer()
        divider(body, True)
        side = QWidget()
        side.setObjectName("side")
        side.setFixedWidth(334)
        body.addWidget(side)
        controls = layout(side, spacing=11)
        controls.setContentsMargins(21, 20, 21, 21)
        self.panels = QStackedWidget()
        controls.addWidget(self.panels, 1)
        self._settings()
        self._review()
        self.status = label("Розпізнавання й переклад працюють без інтернету.", "muted", True)
        controls.addWidget(self.status)
        self.progress = QProgressBar()
        self.progress.setFixedHeight(8)
        self.progress.setTextVisible(False)
        self.progress.hide()
        controls.addWidget(self.progress)
        self.action = button("Перекласти PDF", self.start_action, "primary", "send")
        self.action.setEnabled(False)
        controls.addWidget(self.action)
        for key, slot in [("Ctrl+O", self.choose), ("Ctrl+0", self.view.fit_page),
                          ("PgDown", self.number.stepUp), ("PgUp", self.number.stepDown),
                          ("Escape", self.cancel_drawing)]:
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.activated.connect(slot)
        self.apply_theme(self.settings.value("theme", "dark") == "dark")

    def toggle_theme(self):
        self.apply_theme(not self.dark)
        self.settings.setValue("theme", "dark" if self.dark else "light")
        self.settings.sync()

    def apply_theme(self, dark):
        self.dark = dark
        colors = DARK if dark else LIGHT
        app = QApplication.instance()
        app.styleHints().setColorScheme(Qt.ColorScheme.Dark if dark else Qt.ColorScheme.Light)
        app.setPalette(palette(colors))
        self.setStyleSheet(STYLE.substitute(colors))
        self.view.setBackgroundBrush(QColor(colors["canvas"]))
        self.theme_btn.setProperty("symbol", "sun" if dark else "moon")
        name = "Світла тема" if dark else "Темна тема"
        self.theme_btn.setText("  " + name)
        self.theme_btn.setToolTip(name)
        self.theme_btn.setAccessibleName(name)
        for item in self.findChildren(QPushButton):
            symbol = item.property("symbol")
            if symbol and item.objectName() != "primary":
                item.setIcon(icon(symbol, colors["icon"]))

    def _viewer(self):
        holder = QWidget()
        self.board.addWidget(holder)
        box = layout(holder, spacing=0)
        top = QWidget()
        top.setObjectName("bar")
        box.addWidget(top)
        line = layout(top, True, 9, 5)
        self.view = Viewer()
        self.view.selected.connect(self.select_region)
        self.view.drawn.connect(self.add_region)
        self.compare = segmented(line, ["Оригінал", "Переклад"])
        self.compare.button(1).setEnabled(False)
        self.compare.idClicked.connect(lambda _i: self.show_page())
        line.addStretch()
        line.addWidget(button("", lambda: self.view.zoom(1/1.2), "plain", "minus", "Зменшити"))
        self.percent = label("100 %", "muted")
        self.percent.setAlignment(Qt.AlignCenter)
        self.percent.setMinimumWidth(45)
        self.view.zoomed.connect(lambda n: self.percent.setText(f"{n} %"))
        line.addWidget(self.percent)
        line.addWidget(button("", lambda: self.view.zoom(1.2), "plain", "plus", "Збільшити"))
        line.addWidget(button("", self.view.fit_page, "plain", "fit", "Умістити сторінку (Ctrl+0)"))
        box.addWidget(self.view, 1)
        footer = QWidget()
        footer.setObjectName("bar")
        box.addWidget(footer)
        nav = layout(footer, True, 9)
        nav.addStretch()
        self.number = QSpinBox()
        self.number.setMinimum(1)
        self.number.setButtonSymbols(QSpinBox.NoButtons)
        self.number.setFixedWidth(67)
        self.number.setAlignment(Qt.AlignCenter)
        self.number.setAccessibleName("Номер сторінки")
        self.number.setKeyboardTracking(False)
        self.number.valueChanged.connect(self.change_page)
        self.left = button("", self.number.stepDown, "plain", "left", "Назад (PgUp)")
        self.right = button("", self.number.stepUp, "plain", "right", "Далі (PgDown)")
        self.count = label("", "muted")
        for thing in (self.left, self.number, self.count, self.right):
            nav.addWidget(thing)
        nav.addStretch()

    def _settings(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        settings = QWidget()
        settings.setObjectName("side")
        scroll.setWidget(settings)
        self.panels.addWidget(scroll)
        panel = layout(settings, spacing=8)
        panel.setContentsMargins(0, 0, 5, 0)
        panel.addWidget(label("Налаштування", "h2"))
        panel.addSpacing(7)
        panel.addWidget(label("Мова оригіналу", "field"))
        self.language = segmented(panel, LANGUAGE_NAMES.values())
        for i, code in enumerate(LANGUAGE_NAMES):
            self.language.button(i).setProperty("sourceLanguage", code)
        target = label("→   Українська", "muted")
        panel.addWidget(target)
        panel.addSpacing(8)
        self.face = choices(panel, "Шрифт перекладу", [
            ("Автоматичний підбір", "auto"), ("Comic Sans MS", "comic"),
            ("Segoe Print", "print"), ("Arial", "sans"), ("Times New Roman", "serif")])
        self.scope = choices(panel, "Сторінки", [("Увесь PDF", "all"), ("Лише поточна", "one")])
        self.scope.setToolTip("Інші сторінки залишаться без змін у новому PDF")
        self.quality = choices(panel, "Роздільність обробки", [
            ("Стандартна  ·  2 000 пікселів", 2000),
            ("Висока  ·  3 200 пікселів", 3200),
            ("Компактна  ·  1 600 пікселів", 1600)])
        self.quality.setToolTip("Довжина більшої сторони сторінки під час розпізнавання й набору")
        panel.addSpacing(4)
        divider(panel)
        panel.addSpacing(4)
        panel.addWidget(label("Куди зберегти", "field"))
        self.out_path = button("  Поруч з оригіналом", self.choose_folder, symbol="open")
        self.out_path.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        panel.addWidget(self.out_path)
        panel.addWidget(label("Створимо окремий PDF із суфіксом «_uk». Оригінал залишиться без змін.",
                              "muted", True))
        panel.addStretch()

    def _review(self):
        info = QWidget()
        self.panels.addWidget(info)
        panel = layout(info, spacing=10)
        panel.addWidget(label("Переклад збережено", "h2"))
        self.summary = label("", "muted", True)
        panel.addWidget(self.summary)
        row = layout(panel, True)
        row.addWidget(button("  Відкрити PDF", self.open_result, symbol="export"), 1)
        row.addWidget(button("", self.show_folder, symbol="open", tip="Відкрити папку результату"))
        self.project_btn = button("  Зберегти проєкт", self.save_project, "plain", "save",
                                  "Зберегти розмітку й репліки для редагування пізніше")
        panel.addWidget(self.project_btn)
        divider(panel)
        self.bubbles = label("Репліки", "field")
        panel.addWidget(self.bubbles)
        self.listing = QListWidget()
        self.listing.currentRowChanged.connect(self.select_region)
        self.listing.itemDoubleClicked.connect(lambda _item: self.edit_current())
        self.listing.setTextElideMode(Qt.ElideRight)
        self.listing.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        panel.addWidget(self.listing, 1)
        row = layout(panel, True)
        self.edit = button("  Редагувати", self.edit_current, symbol="edit")
        row.addWidget(self.edit, 1)
        self.add = button("  Додати", self.draw_mode, symbol="plus")
        self.add.setCheckable(True)
        row.addWidget(self.add)
        panel.addWidget(button("  Новий переклад", self.reset_session, "plain", "refresh"))

    def choose(self):
        if self.job:
            return
        path, _ = QFileDialog.getOpenFileName(self, "Відкрити документ або проєкт",
            str(self.source.parent if self.source else ROOT), "PDF та проєкти MovaManga (*.pdf *.mova)")
        if path:
            self.open_source(Path(path))

    def choose_folder(self):
        path = QFileDialog.getExistingDirectory(self, "Папка результату",
                    str(self.folder or (self.source.parent if self.source else ROOT)))
        if path:
            self.folder = Path(path)
            self.out_path.setText("  " + self.out_path.fontMetrics().elidedText(path, Qt.ElideMiddle, 207))
            self.out_path.setToolTip(path)

    def discard(self):
        if not self.dirty:
            return True
        return QMessageBox.question(self, "Незбережені зміни",
            "Відкинути виправлення, які ще не записані в PDF?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes

    def dispose_session(self):
        if self.translated_doc:
            self.translated_doc.close()
            self.translated_doc = None
        if self.temp:
            self.temp.cleanup()
            self.temp = None
        self.work = self.result = None
        self.dirty.clear()
        self.compare.button(0).setChecked(True)
        self.compare.button(1).setEnabled(False)
        self.panels.setCurrentIndex(0)
        self.action.setText("Перекласти PDF")
        self.action.setToolTip("")
        self.action.setIcon(icon("send", "white"))
        self.action.setEnabled(self.doc is not None)
        self.status.setText("Готово до перекладу. Перевірте мову оригіналу.")

    def reset_session(self):
        if self.discard():
            self.dispose_session()
            self.change_page()

    def open_source(self, filename, confirmed=False):
        if self.job or (not confirmed and not self.discard()):
            return
        filename = Path(filename).resolve()
        if filename.suffix.lower() == ".mova":
            self.open_project(filename)
            return
        try:
            if filename.suffix.lower() != ".pdf":
                raise ValueError("Виберіть файл у форматі PDF.")
            doc = open_pdf(filename)
            render(doc[0], 350)
        except Exception as exc:
            QMessageBox.warning(self, "Не вдалося відкрити PDF", str(exc))
            return
        if self.doc:
            self.doc.close()
        self.doc, self.source = doc, filename
        self.dispose_session()
        self.board.setCurrentIndex(1)
        self.filename.setText(self.filename.fontMetrics().elidedText(filename.name, Qt.ElideMiddle, 340))
        self.filename.setToolTip(str(filename))
        with QSignalBlocker(self.number):
            self.number.setRange(1, len(doc))
            self.number.setValue(1)
        self.count.setText(f"з {len(doc)}")
        self.change_page(reset=True)
        return True

    def save_project(self):
        try:
            path = project.save(self.work, self.source, self.result, self.face.currentData())
            QMessageBox.information(self, "Проєкт збережено",
                f"Відкрийте цей файл у MovaManga, щоб продовжити редагування.\n\n{path}\n\n"
                "Збережіть також оригінал і перекладений PDF.")
        except Exception as exc:
            QMessageBox.warning(self, "Не вдалося зберегти проєкт", str(exc))

    def open_project(self, path):
        def locate(title):
            return QFileDialog.getOpenFileName(self, title, str(path.parent), "PDF (*.pdf)")[0]
        temp = tempfile.TemporaryDirectory(prefix="MovaManga-")
        work = Path(temp.name)
        try:
            source, result, lang, edge, pages, face, count, blank = project.restore(path, work, locate)
            if not self.open_source(source, confirmed=True):
                return
            self.work, self.temp = work, temp
            self.language.button(tuple(LANGUAGE_NAMES).index(lang)).setChecked(True)
            self.quality.setCurrentIndex(self.quality.findData(edge))
            self.face.setCurrentIndex(self.face.findData(face))
            self.scope.setCurrentIndex(int(pages is not None))
            self.edge = edge
            self.only = pages[0]+1 if pages else None
            self.number.setValue(self.only or 1)
            self.display_result(result, count, blank)
            self.review_action()
        except InterruptedError:
            return
        except Exception as exc:
            QMessageBox.warning(self, "Не вдалося відкрити проєкт", str(exc))
        finally:
            if self.temp is not temp:
                temp.cleanup()

    def review_action(self):
        if self.dirty:
            self.action.setText("Зберегти виправлення")
            self.action.setIcon(icon("save", "white"))
            self.action.setToolTip("Створити PDF з виправленими репліками")
        else:
            self.action.setText("Очистити тло заново")
            self.action.setIcon(icon("refresh", "white"))
            self.action.setToolTip("Відновити тло з оригіналу й зберегти нову копію з поточними репліками")
        self.action.setEnabled(True)

    def display_result(self, path, count, blank):
        translated = open_pdf(path)
        if self.translated_doc:
            self.translated_doc.close()
        self.translated_doc = translated
        self.result = path
        self.dirty.clear()
        self.project_btn.setEnabled(True)
        self.panels.setCurrentIndex(1)
        self.summary.setText(f'Перекладено реплік — {count}.\nСторінок без замін — {blank}.')
        self.summary.setToolTip(str(path))
        self.compare.button(1).setEnabled(True)
        self.compare.button(1).setChecked(True)
        self.change_page()

    def change_page(self, _n=None, reset=False, selected=-1):
        if not self.doc:
            return
        self.index = self.number.value()-1
        self.left.setEnabled(self.index > 0)
        self.right.setEnabled(self.index < len(self.doc)-1)
        self.cancel_drawing()
        try:
            edge = self.edge if self.result else self.quality.currentData()
            self.original = render(self.doc[self.index], edge)
            self.preview = None
            self.regions = []
            if self.result and self.cache_path().is_file():
                _, self.regions = load_page(self.cache_path())
            with QSignalBlocker(self.listing):
                self.listing.clear()
                for n, item in enumerate(self.regions):
                    text = item["translation"] if item.get("enabled", True) else item["source"]
                    line = f"{n+1}.  {text or item['source']}"
                    self.listing.addItem(self.listing.fontMetrics().elidedText(line, Qt.ElideRight, 245))
                    self.listing.item(n).setToolTip(line + "\n" + item["source"])
                self.listing.setCurrentRow(selected)
            self.edit.setEnabled(selected >= 0)
            self.add.setEnabled(bool(self.result and self.cache_path().is_file()))
            self.bubbles.setText(f"Репліки на сторінці  ·  {len(self.regions)}")
            self.show_page(reset)
        except Exception as exc:
            QMessageBox.warning(self, "Не вдалося показати сторінку", str(exc))

    def cache_path(self):
        return self.work / f"{self.index}.json"

    def show_page(self, reset=False):
        if self.original is None:
            return
        self.cancel_drawing()
        picture = self.original
        if self.result and self.compare.checkedId() == 1:
            if self.preview is None:
                if self.index in self.dirty:
                    from lettering import typeset
                    self.preview = typeset(self.original, self.regions, self.face.currentData())
                else:
                    self.preview = render(self.translated_doc[self.index], self.edge)
            picture = self.preview
        selected = self.listing.currentRow()
        self.view.show_image(picture, self.regions, selected, reset)

    def select_region(self, row):
        if row >= 0:
            with QSignalBlocker(self.listing):
                self.listing.setCurrentRow(row)
            self.edit.setEnabled(True)
            self.show_page()

    def draw_mode(self):
        if self.add.isChecked():
            self.compare.button(0).setChecked(True)
            self.show_page()
            self.add.setChecked(True)
            self.view.set_drawing(True)
            self.status.setText("Обведіть текст мишею, без контуру бульбашки. Esc скасовує виділення.")
        else:
            self.cancel_drawing()

    def cancel_drawing(self):
        if hasattr(self, "add"):
            self.add.setChecked(False)
            self.view.set_drawing(False)
            if self.result and not self.job:
                self.status.setText("Виправлення збережуться в новій копії PDF." if self.dirty else
                                    "Виберіть репліку на сторінці або в списку, щоб її виправити.")

    def add_region(self, box):
        self.cancel_drawing()
        if box:
            item = dict(box=box, source="", translation="")
            self.edit_item(item, len(self.regions))

    def edit_current(self):
        row = self.listing.currentRow()
        if row >= 0:
            self.edit_item(self.regions[row], row)

    def edit_item(self, item, row):
        dialog = Editor(self, item, self.original)
        if dialog.exec():
            if row == len(self.regions):
                if dialog.skip.isChecked():
                    return
                self.regions.append(item)
            item["translation"] = dialog.edit.toPlainText().strip()
            item["enabled"] = not dialog.skip.isChecked()
            save_page(self.cache_path(), self.original.size, self.regions)
            self.dirty.add(self.index)
            self.project_btn.setEnabled(False)
            self.review_action()
        self.compare.button(1).setChecked(True)
        self.change_page(selected=row if row < len(self.regions) else -1)

    def open_result(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.result)))

    def show_folder(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.result.parent)))

    def start_action(self):
        if self.job:
            self.cancel()
            return
        if not self.source:
            return
        if not self.result:
            if self.temp:
                self.temp.cleanup()
            self.temp = tempfile.TemporaryDirectory(prefix="MovaManga-")
            self.work = Path(self.temp.name)
            self.edge = self.quality.currentData()
            self.only = self.number.value() if self.scope.currentData() == "one" else None
        self.cancel_drawing()
        target_dir = self.result.parent if self.result else self.folder or self.source.parent
        suffix = "_uk_edit.pdf" if self.dirty else "_uk_clean.pdf"
        name = self.source.stem + (suffix if self.result else "_uk.pdf")
        args = ["-u", str(ROOT / "worker.py"), str(self.source), str(target_dir / name),
                "--work", str(self.work), "--lang", self.language.checkedButton().property("sourceLanguage"),
                "--edge", str(self.edge), "--font", self.face.currentData()]
        if self.only is not None:
            args.extend(["--page", str(self.only)])
        if self.result:
            args.append("--review")
        (self.work/"stop").unlink(missing_ok=True)
        self.response = {}
        self.errors = bytearray()
        self.job = QProcess(self)
        self.job.readyReadStandardOutput.connect(self.read_status)
        self.job.readyReadStandardError.connect(self.read_errors)
        self.job.finished.connect(self.finished)
        self.job.errorOccurred.connect(self.process_error)
        self.progress.setRange(0, 0)
        self.progress.show()
        self.status.setText("Відновлюю тло з оригіналу…" if self.result else "Запускаю локальну обробку…")
        self.action.setToolTip("")
        self.action.setText("Скасувати")
        self.action.setIcon(QIcon())
        for control in (self.panels, self.open_btn, self.board):
            control.setEnabled(False)
        self.job.start(str(Path(sys.executable).with_name("python.exe")), args)

    def cancel(self):
        (self.work/"stop").touch()
        self.action.setEnabled(False)
        self.status.setText("Зупиняю обробку…")

    def read_errors(self):
        self.errors.extend(bytes(self.job.readAllStandardError()))

    def read_status(self):
        while self.job.canReadLine():
            try:
                event = json.loads(bytes(self.job.readLine()))
            except (ValueError, UnicodeError):
                continue
            if "stage" in event:
                self.progress.setRange(0, max(1, event["total"]))
                self.progress.setValue(event["current"])
                if self.action.isEnabled():
                    page = f' · {event["page"]} з {len(self.doc)}' if "page" in event else ""
                    self.status.setText(f'{event["stage"]}{page}\nПерекладено реплік — {event["translated"]}')
            else:
                self.response = event

    def process_error(self, code):
        if code == QProcess.FailedToStart:
            self.response = {"error": self.job.errorString()}
            self.finished(1)

    def finished(self, code, _kind=None):
        self.read_status()
        self.read_errors()
        self.job.deleteLater()
        self.job = None
        self.progress.hide()
        self.action.setEnabled(True)
        for control in (self.panels, self.open_btn, self.board):
            control.setEnabled(True)
        if not code and self.response.get("output"):
            try:
                path = Path(self.response["output"])
                self.display_result(path, self.response["translated"], len(self.response["blank"]))
            except Exception as exc:
                self.response["error"] = str(exc)
                code = 1
        if self.result:
            self.review_action()
        else:
            self.action.setText("Перекласти PDF")
            self.action.setIcon(icon("send", "white"))
        if self.response.get("cancelled"):
            self.status.setText("Обробку скасовано.")
        elif code or not self.response.get("output"):
            self.status.setText("Переклад перервано. Оригінал не змінено.")
            message = self.response.get("error") or self.errors.decode("utf-8", "replace")[-550:]
            QMessageBox.warning(self, "Не вдалося завершити обробку", message or f"Код помилки {code}")
        if self.close_after:
            QTimer.singleShot(0, self.close)

    def dragEnterEvent(self, event):
        urls = event.mimeData().urls()
        if not self.job and len(urls) == 1 and urls[0].isLocalFile() and urls[0].toLocalFile().lower().endswith((".pdf",".mova")):
            event.acceptProposedAction()
            self.welcome.highlight(True)

    def dragLeaveEvent(self, event):
        self.welcome.highlight(False)

    def dropEvent(self, event):
        self.welcome.highlight(False)
        event.acceptProposedAction()
        self.open_source(event.mimeData().urls()[0].toLocalFile())

    def closeEvent(self, event):
        if self.job:
            event.ignore()
            if QMessageBox.question(self, "Триває обробка",
                "Зупинити обробку PDF і закрити застосунок?") == QMessageBox.Yes:
                self.close_after = True
                self.cancel()
            return
        if not self.discard():
            self.close_after = False
            event.ignore()
            return
        self.dispose_session()
        if self.doc:
            self.doc.close()
        event.accept()


def run():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    if "Segoe UI" not in QFontDatabase.families():
        for font in ("segoeui", "segoeuib", "seguisb"):
            QFontDatabase.addApplicationFont(f"C:/Windows/Fonts/{font}.ttf")
    app.setApplicationName("MovaManga")
    window = MainWindow()
    window.show()
    if len(sys.argv) > 1:
        window.open_source(sys.argv[1])
    return app.exec()


if __name__ == "__main__":
    sys.exit(run())
