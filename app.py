"""MovaManga desktop client."""
from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
import shutil
import sys
import tempfile

from PySide6.QtCore import Qt, QProcess, QTimer, QSettings, QSignalBlocker, QUrl
from PySide6.QtGui import QIcon, QDesktopServices, QShortcut, QKeySequence, QPainter, QPen, QColor, QFontDatabase
from PySide6.QtWidgets import (QApplication, QButtonGroup, QComboBox, QFileDialog,
    QFrame, QHBoxLayout, QLabel, QListWidget, QMainWindow, QMessageBox, QPushButton,
    QScrollArea, QSizePolicy, QSpinBox, QStackedWidget, QVBoxLayout, QWidget)

from design import LOGO, STYLE, DARK, LIGHT, palette, svg, icon
from viewer import Welcome, Viewer, Editor, label, button
from engine import load_page, save_page, open_pdf, render
from tasks import Options, QueuePane, Task
from get_context import installed, extra_missing
import series
from series_dialog import SeriesDialog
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
    combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
    combo.setMinimumContentsLength(4)
    for name, value in values:
        combo.addItem(name, value)
    combo.setAccessibleName(title)
    combo.setCursor(Qt.PointingHandCursor)
    parent.addWidget(combo)
    parent.addSpacing(2)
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


class FileLabel(QLabel):
    """Make full use of the space left by the adjacent controls."""
    def __init__(self):
        super().__init__()
        self.setTextFormat(Qt.PlainText)
        self.setObjectName("file")
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.filename = ""

    def set_path(self, path):
        self.filename = path.name if path else ""
        self.setToolTip(str(path) if path else "")
        self.setAccessibleName(self.filename)
        self.elide()

    def elide(self):
        self.setText(self.fontMetrics().elidedText(self.filename, Qt.ElideMiddle, self.contentsRect().width()))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.elide()


class PagePane(QWidget):
    """Same navigation and zoom controls for the editor and queue reader."""
    def __init__(self, back, preview=False):
        super().__init__()
        box = layout(self, spacing=0)
        top = QWidget()
        top.setObjectName("bar")
        box.addWidget(top)
        line = layout(top, True, 9, 5)
        self.view = Viewer()
        self.back = button("  До черги", back, "plain", "back", "Повернутися до черги (Esc)")
        line.addWidget(self.back)
        self.compare = segmented(line, ["Оригінал", "Переклад"])
        self.compare.button(1).setEnabled(False)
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
        self.name = FileLabel()
        nav.addWidget(self.name, 1)
        if not preview:
            self.name.hide()
            nav.addStretch()
        self.number = QSpinBox()
        self.number.setMinimum(1)
        self.number.setButtonSymbols(QSpinBox.NoButtons)
        self.number.setFixedWidth(67)
        self.number.setAlignment(Qt.AlignCenter)
        self.number.setAccessibleName("Номер сторінки")
        self.number.setKeyboardTracking(False)
        self.left = button("", self.number.stepDown, "plain", "left", "Назад (PgUp)")
        self.right = button("", self.number.stepUp, "plain", "right", "Далі (PgDown)")
        self.count = label("", "muted")
        for thing in (self.left, self.number, self.count, self.right):
            nav.addWidget(thing)
        self.edit_result = button("  Редагувати", lambda: None, "plain", "edit")
        self.edit_result.hide()
        nav.addWidget(self.edit_result)
        if not preview:
            nav.addStretch()


class QueueReader(PagePane):
    """Read-only documents independent from the editor and the queue worker."""
    def __init__(self, back, edit):
        super().__init__(back, preview=True)
        self.task = None
        self.source = self.result = None
        self.edit_result.clicked.connect(edit)
        self.compare.idClicked.connect(self.display)
        self.number.valueChanged.connect(self.display)
        self.hide()

    def load(self, task):
        self.release()
        try:
            self.source = open_pdf(task.source)
            self.task = task
            self.name.set_path(task.source)
            with QSignalBlocker(self.number):
                self.number.setRange(1, len(self.source))
                self.number.setValue(task.last_page or (task.options.page if task.options else None) or 1)
            self.count.setText(f"з {len(self.source)}")
            self.compare.button(0).setChecked(True)
            self.compare.button(1).setEnabled(False)
            if task.output:
                self.load_result()
                self.compare.button(1).setChecked(True)
            self.show()
            self.display(reset=True)
            self.view.setFocus()
        except Exception:
            self.release()
            raise

    def load_result(self):
        if self.task.output and self.result is None:
            self.result = open_pdf(self.task.output)
            self.compare.button(1).setEnabled(True)

    def sync(self, active):
        if self.task and self.task.output:
            self.load_result()
        self.edit_result.setVisible(bool(self.result and not active))

    def display(self, _value=None, reset=False):
        if not self.task:
            return
        n = self.number.value()
        self.task.last_page = n
        self.left.setEnabled(n > 1)
        self.right.setEnabled(n < len(self.source))
        doc = self.result if self.compare.checkedId() == 1 else self.source
        try:
            self.view.show_image(render(doc[n-1], 2000), reset=reset)
        except Exception as exc:
            if reset:
                raise
            self.view.scene().clear()
            QMessageBox.warning(self, "Не вдалося показати сторінку", str(exc))

    def release(self):
        self.hide()
        self.view.scene().clear()
        for doc in (self.source, self.result):
            if doc is not None:
                doc.close()
        self.task = self.source = self.result = None


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.title = "MovaManga  •  Переклад коміксів українською"
        self.setWindowTitle(self.title)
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
        self.tasks = []
        self.active = self.saved_form = None
        self.current_task = None
        self.category = ""
        self.chosen_series = ""
        self.stopping = self.reviewing = self.cancelling = False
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
        self.filename = FileLabel()
        bar.addWidget(self.filename, 1)
        self.offline = label("●   Офлайн", "chip")
        self.offline.setToolTip("Моделі працюють на цьому комп’ютері")
        bar.addWidget(self.offline)
        self.theme_btn = button("", self.toggle_theme, "plain")
        bar.addWidget(self.theme_btn)
        self.queue_btn = button("  Черга", self.toggle_queue, "queueButton", "queue",
                                "Показати або приховати чергу перекладів")
        self.queue_btn.setCheckable(True)
        bar.addWidget(self.queue_btn)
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
        self.queue = QueuePane()
        self.peek = QueueReader(self.close_preview, self.edit_preview)
        self.queue.layout().addWidget(self.peek, 1)
        self.board.addWidget(self.queue)
        self.queue.add.connect(self.choose)
        self.queue.remove.connect(self.remove_task)
        self.queue.move.connect(self.move_task)
        self.queue.retry.connect(self.retry_task)
        self.queue.view.connect(self.view_task)
        self.queue.clear.connect(self.clear_tasks)
        self.queue.categorize.connect(self.edit_series)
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
        self._running()
        self.status = label("Оберіть PDF або перетягніть його у вікно.", "muted", True)
        controls.addWidget(self.status)
        self.skip = button("Пропустити цей PDF", lambda: self.cancel(skip=True))
        self.skip.hide()
        controls.addWidget(self.skip)
        self.action = button("Перекласти PDF", self.start_action, "primary", "send")
        self.action.setEnabled(False)
        controls.addWidget(self.action)
        for key, slot in [("Ctrl+O", self.choose), ("Ctrl+0", lambda: self.navigate("fit")),
                          ("PgDown", lambda: self.navigate("next")), ("PgUp", lambda: self.navigate("prev")),
                          ("Ctrl++", lambda: self.navigate("in")), ("Ctrl+=", lambda: self.navigate("in")),
                          ("Ctrl+-", lambda: self.navigate("out")), ("Escape", self.escape)]:
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.activated.connect(slot)
        self.apply_theme(self.settings.value("theme", "dark") == "dark")

    def navigate(self, command):
        area = self.peek if self.peek.task else self.reader
        if not area.isVisible():
            return
        {"next": area.number.stepUp, "prev": area.number.stepDown, "fit": area.view.fit_page,
         "in": lambda: area.view.zoom(1.2), "out": lambda: area.view.zoom(1/1.2)}[command]()

    def escape(self):
        if self.peek.task:
            self.close_preview()
        elif self.view.drawing:
            self.cancel_drawing()
        elif self.reader.back.isVisible() or (self.in_queue() and not self.active):
            self.toggle_queue()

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
        self.peek.view.setBackgroundBrush(QColor(colors["canvas"]))
        self.theme_btn.setProperty("symbol", "sun" if dark else "moon")
        name = "Світла тема" if dark else "Темна тема"
        self.theme_btn.setText("  " + name)
        self.theme_btn.setToolTip(name)
        self.theme_btn.setAccessibleName(name)
        self.update_icons(self)

    def update_icons(self, widget):
        colors = DARK if self.dark else LIGHT
        for item in widget.findChildren(QPushButton):
            symbol = item.property("symbol")
            if symbol:
                item.setIcon(icon(symbol, colors["on_primary" if item.objectName() == "primary" else "icon"]))

    def action_icon(self, symbol):
        self.action.setProperty("symbol", symbol)
        self.action.setIcon(icon(symbol, (DARK if self.dark else LIGHT)["on_primary"]) if symbol else QIcon())

    def _viewer(self):
        self.reader = PagePane(self.toggle_queue)
        self.board.addWidget(self.reader)
        self.reader.back.hide()
        self.view = self.reader.view
        self.compare = self.reader.compare
        self.number, self.count = self.reader.number, self.reader.count
        self.left, self.right = self.reader.left, self.reader.right
        self.percent = self.reader.percent
        self.view.selected.connect(self.select_region)
        self.view.drawn.connect(self.add_region)
        self.compare.idClicked.connect(lambda _i: self.show_page())
        self.number.valueChanged.connect(self.change_page)

    def _settings(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        settings = QWidget()
        settings.setObjectName("side")
        scroll.setWidget(settings)
        self.panels.addWidget(scroll)
        panel = layout(settings, spacing=6)
        panel.setContentsMargins(0, 0, 5, 0)
        panel.addWidget(label("Налаштування", "h2"))
        panel.addSpacing(4)
        panel.addWidget(label("Мова оригіналу  →  Українська", "field"))
        self.language = segmented(panel, LANGUAGE_NAMES.values())
        for i, code in enumerate(LANGUAGE_NAMES):
            self.language.button(i).setProperty("sourceLanguage", code)
        panel.addSpacing(2)
        self.mode = choices(panel, "Режим перекладу", [
            ("Збалансований · Qwen", "balanced"),
            ("Максимальна якість · 5 варіантів", "quality"),
            ("Онлайн · MyMemory + Qwen", "online"),
            ("Qwen 3.5 · класичний", "context"),
            ("NLLB · швидкий", "fast")])
        if not installed():
            self.mode.setCurrentIndex(self.mode.findData("fast"))
        self.mode_hint = label("", "muted", True)
        self.mode_hint.setMinimumWidth(0)
        panel.addWidget(self.mode_hint)
        self.mode.currentIndexChanged.connect(self.mode_info)
        self.mode_info()
        panel.addWidget(label("Серія та словник", "field"))
        self.series_btn = button("  Вибрати серію", lambda: self.edit_series(), symbol="edit")
        self.series_btn.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        panel.addWidget(self.series_btn)
        self.face = choices(panel, "Шрифт перекладу", [
            ("Автоматичний підбір", "auto"), ("Comic Sans MS", "comic"),
            ("Segoe Print", "print"), ("Arial", "sans"), ("Times New Roman", "serif")])
        options = layout(panel, True, spacing=9)
        self.page_options = QWidget()
        options.addWidget(self.page_options, 1)
        self.scope = choices(layout(self.page_options, spacing=6), "Сторінки",
                             [("Увесь PDF", "all"), ("Поточна", "one")])
        self.scope.setToolTip("Інші сторінки залишаться без змін у новому PDF")
        resolution = layout(options, spacing=6)
        options.setStretch(1,1)
        self.quality = choices(resolution, "Роздільність", [
            ("2 000 px", 2000), ("3 200 px", 3200), ("1 600 px", 1600)])
        self.quality.setToolTip("Довша сторона сторінки. 2 000 px — стандартна, 3 200 px — висока, 1 600 px — компактна.")
        panel.addSpacing(2)
        divider(panel)
        panel.addSpacing(2)
        panel.addWidget(label("Куди зберегти", "field"))
        destination = layout(panel, True, spacing=4)
        self.out_path = button("  Поруч з оригіналом", self.choose_folder, symbol="open")
        self.out_path.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        destination.addWidget(self.out_path, 1)
        self.reset_folder = button("", self.default_folder, "plain", "close", "Знову зберігати поруч з оригіналом")
        self.reset_folder.hide()
        destination.addWidget(self.reset_folder)
        panel.addWidget(label("PDF збережеться в підпапці серії.", "muted", True))
        panel.addStretch()

    def mode_info(self):
        mode = self.mode.currentData()
        tip = {
            "balanced": "Використовує діалоги, словник і перевірені приклади серії.",
            "quality": "Порівнює до п’яти перекладів кожної репліки. Найдовший режим.",
            "online": "MyMemory отримує й зберігає текст реплік з усієї черги. Ліміт 5 000 символів на добу. Далі переклад локальний.",
            "context": "Переклад з уточненням змісту та автоматичним пошуком імен.",
            "fast": "Локальний переклад окремих речень без контексту.",
        }[mode]
        self.mode_hint.setText(tip)
        self.offline.setText("●   MyMemory" if mode == "online" else "●   Офлайн")
        self.offline.setToolTip(tip if mode == "online" else "Моделі працюють на цьому комп’ютері")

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

    def _running(self):
        pane = QWidget()
        self.panels.addWidget(pane)
        panel = layout(pane, spacing=12)
        panel.addWidget(label("Поточне завдання", "h2"))
        self.active_filename = FileLabel()
        panel.addWidget(self.active_filename)
        panel.addWidget(label("Мова перекладу", "field"))
        self.direction = label("", "file")
        panel.addWidget(self.direction)
        self.parameters = label("", "muted", True)
        panel.addWidget(self.parameters)
        divider(panel)
        panel.addWidget(label("Куди зберегти", "field"))
        self.destination = label("", "file")
        self.destination.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        panel.addWidget(self.destination)
        panel.addStretch()
        panel.addWidget(label("Обробка триває й у згорнутому вікні. Залиште програму відкритою до завершення.", "muted", True))

    def show_category(self):
        name = self.category or "Вибрати серію"
        self.series_btn.setText("  " + self.series_btn.fontMetrics().elidedText(name, Qt.ElideMiddle, 200))
        self.series_btn.setToolTip(name + "   ·   Імена, контекст та історія")

    def edit_series(self, task=None):
        batch = self.in_queue() and not task
        pending = self.pending()
        name = task.category if task else self.category
        if batch:
            name = pending[0].category if pending else self.chosen_series
        dialog = SeriesDialog(self, name, batch)
        accepted = dialog.exec()
        dialog.deleteLater()
        if not accepted:
            return
        if task:
            if task.state == "waiting":
                task.category = dialog.category
        elif batch:
            if not pending:
                self.chosen_series = dialog.category
            for entry in pending:
                if entry.state == "waiting":
                    entry.category = dialog.category
        else:
            self.category = dialog.category
            if not self.source:
                self.chosen_series = dialog.category
            self.show_category()
        if self.in_queue():
            self.refresh_queue()

    def show_warning(self, task):
        if task.warning:
            self.status.setText(task.warning)
            self.summary.setToolTip(str(task.output) + "\n" + task.warning)

    def choose(self):
        if self.reviewing or self.stopping:
            return
        queue = self.in_queue()
        paths, _ = QFileDialog.getOpenFileNames(self,
            "Додати до черги" if queue else "Відкрити PDF або проєкт",
            str(self.source.parent if self.source else ROOT),
            "PDF (*.pdf)" if queue else "PDF та проєкти MovaManga (*.pdf *.mova)")
        if paths:
            self.open_files(paths)

    def in_queue(self):
        return self.board.currentWidget() is self.queue

    def open_files(self, paths):
        if self.reviewing or self.stopping or not paths:
            return
        files = [Path(p).resolve() for p in paths]
        if len(files) == 1 and not self.in_queue():
            self.open_source(files[0])
            return
        if any(f.suffix.lower() != ".pdf" for f in files):
            QMessageBox.information(self, "Черга перекладів",
                                    "Додавайте до черги лише PDF. Відкрийте проєкт .mova окремо.")
            return
        self.enter_queue()
        self.enqueue(files)
        self.chosen_series = ""
        self.refresh_queue()

    def enqueue(self, files):
        present = {t.source for t in self.tasks if t.state in ("running", "waiting")}
        for source in files:
            if source not in present:
                self.tasks.append(Task(source, category=self.chosen_series or series.guess(source)))
                present.add(source)
                if self.active:
                    self.auto_view = False

    def enter_queue(self):
        if self.in_queue():
            return
        self.cancel_drawing()
        self.saved_form = (self.language.checkedId(), self.face.currentIndex(),
                           self.quality.currentIndex(), self.scope.currentIndex())
        self.scope.setCurrentIndex(0)
        self.scope.setEnabled(False)
        self.page_options.hide()
        self.board.setCurrentWidget(self.queue)
        self.queue_btn.setChecked(True)
        self.open_btn.hide()
        self.filename.set_path(None)
        self.series_btn.setText("  Спільна серія для черги")
        self.series_btn.setToolTip("Задати одну серію для всіх PDF, які очікують")

    def leave_queue(self):
        if not self.in_queue() or self.active:
            return
        if self.peek.task:
            self.close_preview()
        lang, font, quality, scope = self.saved_form
        if self.result:
            self.language.button(lang).setChecked(True)
            self.face.setCurrentIndex(font)
            self.quality.setCurrentIndex(quality)
        self.scope.setCurrentIndex(scope)
        self.scope.setEnabled(True)
        self.page_options.show()
        self.board.setCurrentIndex(1 if self.doc else 0)
        self.queue_btn.setChecked(False)
        self.open_btn.show()
        self.show_category()
        if self.source:
            self.set_filename(self.source)
        self.panels.setCurrentIndex(1 if self.result else 0)
        if self.result:
            self.review_action()
            self.cancel_drawing()
        else:
            self.action.setEnabled(self.doc is not None)
            self.action.setText("Перекласти PDF")
            self.action_icon("send")
            self.status.setText("Готово до перекладу." if self.doc else
                                "Оберіть PDF або перетягніть його у вікно.")

    def toggle_queue(self):
        if self.peek.task:
            self.close_preview()
            return
        if self.active:
            return
        if self.in_queue():
            self.leave_queue()
        else:
            if self.source and not self.result and not any(t.source == self.source for t in self.tasks):
                self.tasks.append(Task(self.source, category=self.category))
            self.enter_queue()
            self.refresh_queue()
            self.focus_task(self.current_task)

    def focus_task(self, task):
        if task in self.queue.rows:
            self.queue.rows[task][0].setFocus(Qt.OtherFocusReason)
            self.queue.follow(task)

    def set_filename(self, filename):
        self.filename.set_path(filename)

    def pending(self):
        return [t for t in self.tasks if t.state == "waiting"]

    def refresh_queue(self):
        active = self.active
        pending = self.pending()
        count = len(pending) + int(bool(active and not self.reviewing))
        categories = {t.category for t in pending if t.category}
        category = (next(iter(categories)) if len(categories) == 1 else
                    "Різні серії" if categories else self.chosen_series or "Вибрати серію")
        self.series_btn.setText("  " + self.series_btn.fontMetrics().elidedText(category, Qt.ElideMiddle, 200))
        self.series_btn.setToolTip("Задати спільну серію для черги" if not pending else
                                   f"Змінити серію для всіх PDF, що очікують ({len(pending)})")
        self.queue_btn.setText("  Черга" + (f" · {count}" if count else ""))
        self.queue_btn.setEnabled(not active or bool(self.peek.task))
        self.queue.add_btn.setEnabled(not self.stopping)
        self.queue.list_panel.setVisible(not self.reviewing and not self.peek.task)
        if self.peek.task:
            try:
                self.peek.sync(active)
            except Exception as exc:
                self.close_preview()
                QMessageBox.warning(self, "Не вдалося відкрити переклад", str(exc))
        self.skip.setVisible(bool(active and not self.reviewing and count > 1))
        self.skip.setEnabled(not self.stopping and not self.cancelling)
        if not self.reviewing:
            self.queue.refresh(self.tasks, active)
            self.update_icons(self.queue)
        self.action.setToolTip("")
        if active:
            self.action_icon("")
            self.action.setText("Зупинити чергу" if count > 1 else "Скасувати")
            self.action.setEnabled(not self.stopping)
            if not self.cancelling:
                self.status.setText("Можна додавати інші PDF до черги під час перекладу."
                                    if not self.reviewing else "Створюю нову копію PDF з вашими репліками.")
            return
        self.panels.setCurrentIndex(0)
        self.action_icon("send")
        self.action.setEnabled(bool(count))
        self.action.setText(f"Перекласти чергу · {count}" if count else "Перекласти чергу")
        if count:
            self.status.setText("Ці налаштування діють для всіх PDF у черзі. Кожен файл перекладається повністю.")
        elif any(t.state == "error" for t in self.tasks):
            self.status.setText("Є помилки. Повторіть обробку потрібних файлів у списку.")
        elif self.tasks and any(t.output for t in self.tasks):
            self.status.setText("Чергу опрацьовано. Виберіть готовий PDF для перегляду й редагування.")
        else:
            self.status.setText("Додайте PDF, щоб розпочати переклад.")

    def move_task(self, task, offset):
        waiting = self.pending()
        if task in waiting:
            other = waiting.index(task) + offset
            if 0 <= other < len(waiting):
                a, b = self.tasks.index(task), self.tasks.index(waiting[other])
                self.tasks[a], self.tasks[b] = self.tasks[b], self.tasks[a]
                self.refresh_queue()
                self.focus_task(task)

    def retry_task(self, task):
        if task.state in ("cancelled", "error"):
            self.tasks.remove(task)
            if not any(t.source == task.source for t in self.pending()):
                self.tasks.append(Task(task.source, category=task.category))
            self.refresh_queue()

    def remove_task(self, task):
        if task in self.tasks and task is not self.active:
            self.tasks.remove(task)
            if task.temp:
                task.temp.cleanup()
            self.refresh_queue()

    def clear_tasks(self):
        if self.active or not self.tasks:
            return
        if QMessageBox.question(self, "Очистити список",
                "Прибрати всі завдання й тимчасову розмітку з черги? Збережені PDF залишаться на диску.",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        for task in self.tasks:
            if task.temp:
                task.temp.cleanup()
        self.tasks.clear()
        self.refresh_queue()

    def close_preview(self):
        task = self.peek.task
        if not task:
            return
        self.peek.release()
        self.queue.progress.compact(False)
        self.queue.list_panel.show()
        self.queue_btn.setChecked(True)
        self.queue_btn.setEnabled(not self.active)
        self.focus_task(task)
        QTimer.singleShot(0, self.queue.elide)

    def edit_preview(self):
        task = self.peek.task
        if task and task.output and not self.active:
            self.close_preview()
            self.view_task(task)

    def view_task(self, task):
        if self.reviewing or task not in self.tasks:
            return
        if self.active or not task.output:
            try:
                self.queue.list_panel.hide()
                self.queue.progress.compact(True)
                self.peek.load(task)
                self.peek.sync(self.active)
                self.queue_btn.setEnabled(True)
                self.auto_view = False
            except Exception as exc:
                self.queue.progress.compact(False)
                self.queue.list_panel.show()
                QMessageBox.warning(self, "Не вдалося відкрити PDF", str(exc))
            return
        if self.current_task is task and self.result == task.output:
            self.leave_queue()
            self.compare.button(1).setChecked(True)
            self.show_page()
            return
        if not self.discard():
            return
        temp = tempfile.TemporaryDirectory(prefix="MovaManga-")
        try:
            # Keep each result editable, even if the user discards later changes.
            shutil.copytree(task.temp.name, temp.name, dirs_exist_ok=True)
            with open_pdf(task.output):
                pass
            if not self.open_source(task.source, confirmed=True):
                return
            self.work, self.temp = Path(temp.name), temp
            self.current_task = task
            self.reader.back.show()
            self.category = task.category
            self.show_category()
            opts = task.options
            self.language.button(tuple(LANGUAGE_NAMES).index(opts.language)).setChecked(True)
            self.quality.setCurrentIndex(self.quality.findData(opts.edge))
            self.face.setCurrentIndex(self.face.findData(opts.font))
            self.scope.setCurrentIndex(int(opts.page is not None))
            self.edge, self.only = opts.edge, opts.page
            self.number.setValue(task.last_page or self.only or 1)
            self.display_result(task.output, task.translated, task.blank)
            self.show_warning(task)
            self.review_action()
        except Exception as exc:
            QMessageBox.warning(self, "Не вдалося відкрити результат", str(exc))
        finally:
            if self.temp is not temp:
                temp.cleanup()

    def choose_folder(self):
        path = QFileDialog.getExistingDirectory(self, "Папка результату",
                    str(self.folder or (self.source.parent if self.source else ROOT)))
        if path:
            self.folder = Path(path)
            self.reset_folder.show()
            self.out_path.setText("  " + self.out_path.fontMetrics().elidedText(path, Qt.ElideMiddle, 158))
            self.out_path.setToolTip(path)

    def default_folder(self):
        self.folder = None
        self.reset_folder.hide()
        self.out_path.setText("  Поруч з оригіналом")
        self.out_path.setToolTip("Вибрати папку результату")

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
        self.current_task = None
        self.reader.back.hide()
        self.dirty.clear()
        self.compare.button(0).setChecked(True)
        self.compare.button(1).setEnabled(False)
        self.panels.setCurrentIndex(0)
        self.action.setText("Перекласти PDF")
        self.action.setToolTip("")
        self.action_icon("send")
        self.action.setEnabled(self.doc is not None)
        self.status.setText("Готово до перекладу. Перевірте мову оригіналу.")

    def reset_session(self):
        if self.discard():
            self.dispose_session()
            self.change_page()

    def open_source(self, filename, confirmed=False):
        if self.active or (not confirmed and not self.discard()):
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
        self.leave_queue()
        if self.doc:
            self.doc.close()
        self.doc, self.source = doc, filename
        self.category = self.chosen_series or series.guess(filename)
        self.chosen_series = ""
        self.show_category()
        self.dispose_session()
        self.board.setCurrentIndex(1)
        self.set_filename(filename)
        with QSignalBlocker(self.number):
            self.number.setRange(1, len(doc))
            self.number.setValue(1)
        self.count.setText(f"з {len(doc)}")
        self.change_page(reset=True)
        return True

    def save_project(self):
        try:
            path = project.save(self.work, self.source, self.result, self.face.currentData(), self.category)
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
            if (work / "series.txt").is_file():
                self.category = series.clean((work / "series.txt").read_text("utf-8"))
                self.show_category()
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
            self.action_icon("save")
            self.action.setToolTip("Створити PDF з виправленими репліками")
        else:
            self.action.setText("Очистити тло заново")
            self.action_icon("refresh")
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
        if self.current_task and self.result:
            self.current_task.last_page = self.index+1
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
                    incomplete = item.get("enabled", True) and (not text or text.strip() == item["source"].strip())
                    uncertain = item.get("enabled", True) and item.get("needs_review")
                    line = f"{n+1}.  " + ("⚠  " if incomplete or uncertain else "") + (text or item["source"])
                    self.listing.addItem(self.listing.fontMetrics().elidedText(line, Qt.ElideRight, 245))
                    tip = "Залишився оригінал. Перевірте переклад.\n" if incomplete else ""
                    if uncertain and not incomplete:
                        tip = "Варіанти перекладу розходяться. Звірте з оригіналом.\n"
                    if item.get("ocr_alternative"):
                        tip += f'Інше прочитання OCR — {item["ocr_alternative"]}\n'
                    self.listing.item(n).setToolTip(tip + line + "\n" + item["source"])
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
            self.view.setFocus(Qt.OtherFocusReason)
            self.status.setText("Обведіть текст мишею, без контуру бульбашки. Esc скасовує виділення.")
        else:
            self.cancel_drawing()

    def cancel_drawing(self):
        if hasattr(self, "add"):
            self.add.setChecked(False)
            self.view.set_drawing(False)
            if self.result and not self.in_queue():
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
        accepted = dialog.exec()
        dialog.deleteLater()
        if accepted:
            if row == len(self.regions):
                if dialog.skip.isChecked():
                    return
                self.regions.append(item)
            item["translation"] = dialog.edit.toPlainText().strip()
            item["enabled"] = not dialog.skip.isChecked()
            item["source"] = dialog.original_text.toPlainText().strip()
            item.pop("needs_review", None)
            item.pop("ocr_alternative", None)
            if item["enabled"] and dialog.remember.isChecked() and item["source"]:
                try:
                    lang = self.language.checkedButton().property("sourceLanguage")
                    series.Memory(self.category or series.guess(self.source)).learn(
                        lang, [(item["source"], item["translation"])])
                except Exception as exc:
                    QMessageBox.warning(self, "Приклад не збережено", str(exc))
            save_page(self.cache_path(), self.original.size, self.regions)
            self.dirty.add(self.index)
            self.project_btn.setEnabled(False)
            self.review_action()
        self.compare.button(1).setChecked(True)
        self.change_page(selected=row if row < len(self.regions) else -1)

    def open_result(self):
        self.open_local(self.result)

    def show_folder(self):
        self.open_local(self.result.parent)

    def open_local(self, path):
        if not path.exists() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            QMessageBox.warning(self, "Не вдалося відкрити", f"Перевірте наявність файлу чи папки.\n{path}")

    def start_action(self):
        if self.active:
            self.cancel()
            return
        batch = self.in_queue()
        if (batch and not self.pending()) or (not batch and not self.source):
            return
        self.reviewing = not batch and bool(self.result)
        self.auto_view = not batch
        page = None
        if self.reviewing:
            page = self.only
        elif not batch and self.scope.currentData() == "one":
            page = self.number.value()
        if not self.reviewing and self.mode.currentData() in ("balanced","context","quality") and not installed():
            QMessageBox.warning(self, "Qwen не встановлено",
                                "Запустіть get_context.py або виберіть швидку модель NLLB.")
            return
        if not self.reviewing and self.mode.currentData() == "quality" and extra_missing():
            QMessageBox.warning(self, "Потрібні додаткові моделі",
                "Для максимальної якості встановіть HY-MT і TranslateGemma командою\n"
                ".\\runtime\\python.exe get_context.py --quality\n"
                "Або виберіть збалансований режим.")
            return
        options = Options(self.language.checkedButton().property("sourceLanguage"),
                          self.face.currentData(), self.quality.currentData(),
                          self.result.parent if self.reviewing else self.folder, page, self.mode.currentData())
        if self.reviewing:
            task = Task(self.source, temp=self.temp, category=self.category)
        elif batch:
            task = self.pending()[0]
        else:
            task = next((t for t in self.pending() if t.source == self.source), None)
            if task is None:
                task = Task(self.source)
                self.tasks.append(task)
            task.category = self.category
        self.enter_queue()
        self.start_task(task, options)

    def start_task(self, task, options):
        self.active = task
        options = replace(options, series=task.category or series.guess(task.source))
        task.state, task.options = "running", options
        self.cancelling = False
        self.response = {}
        self.errors = bytearray()
        try:
            if task.temp is None:
                task.temp = tempfile.TemporaryDirectory(prefix="MovaManga-")
            work = Path(task.temp.name)
            (work / "stop").unlink(missing_ok=True)
        except OSError as exc:
            self.response = {"error": str(exc)}
            self.finished(1)
            return
        target_dir = options.folder or task.source.parent
        if not self.reviewing and target_dir.name.casefold() != options.series.casefold():
            target_dir = target_dir / series.clean(options.series)
        suffix = "_uk_edit.pdf" if self.dirty else "_uk_clean.pdf"
        name = task.source.stem + (suffix if self.reviewing else "_uk.pdf")
        args = ["-u", str(ROOT / "worker.py"), str(task.source), str(target_dir / name),
                "--work", str(work), "--lang", options.language,
                "--edge", str(options.edge), "--font", options.font,
                "--mode", options.mode, "--series=" + options.series]
        if options.page is not None:
            args.extend(["--page", str(options.page)])
        if self.reviewing:
            args.append("--review")
        self.job = QProcess(self)
        self.job.readyReadStandardOutput.connect(self.read_status)
        self.job.readyReadStandardError.connect(self.read_errors)
        self.job.finished.connect(self.finished)
        self.job.errorOccurred.connect(self.process_error)
        self.panels.setCurrentIndex(2)
        self.active_filename.set_path(task.source)
        self.direction.setText(LANGUAGE_NAMES[options.language] + "  →  Українська")
        scope = f"Сторінка {options.page}" if options.page is not None else "Увесь PDF"
        model = "Редагування" if self.reviewing else self.mode.currentText()
        self.parameters.setText(f"{model}\n{scope}   ·   {options.edge} пікселів\n{self.face.currentText()}")
        self.destination.setText(self.destination.fontMetrics().elidedText(str(target_dir), Qt.ElideMiddle, 276))
        self.destination.setToolTip(str(target_dir))
        title = "Триває переклад" if not self.reviewing else (
                "Зберігаю виправлення" if self.dirty else "Очищаю тло")
        self.queue.progress.begin(task.source, title)
        self.setWindowTitle(f"{title}  •  {task.source.name}  •  MovaManga")
        self.refresh_queue()
        self.queue.follow(task)
        self.job.start(str(Path(sys.executable).with_name("python.exe")), args)

    def cancel(self, skip=False):
        if not self.active:
            return
        try:
            (Path(self.active.temp.name) / "stop").touch()
        except OSError as exc:
            QMessageBox.warning(self, "Не вдалося зупинити обробку", str(exc))
            return
        self.cancelling = True
        if skip:
            self.auto_view = False
        self.stopping = not skip
        self.queue.progress.stage.setText("Зупиняю обробку…")
        self.status.setText("Переходжу до наступного PDF…" if skip else "Зупиняю обробку…")
        self.refresh_queue()

    def read_errors(self):
        self.errors.extend(bytes(self.job.readAllStandardError()))

    def read_status(self):
        while self.job.canReadLine():
            try:
                event = json.loads(bytes(self.job.readLine()))
            except (ValueError, UnicodeError):
                continue
            if "stage" in event:
                if not self.cancelling:
                    self.queue.progress.update_stage(event, self.active.options.page)
                    self.setWindowTitle(f"{self.queue.progress.percent.text()}  •  {event['stage']}  •  "
                                        f"{self.active.source.name}  •  MovaManga")
            else:
                self.response = event

    def process_error(self, code):
        if code == QProcess.FailedToStart:
            self.response = {"error": self.job.errorString()}
            self.finished(1)

    def finished(self, code, _kind=None):
        if self.job:
            self.read_status()
            self.read_errors()
            self.job.deleteLater()
            self.job = None
        task = self.active
        if self.response.get("cancelled"):
            task.state = "cancelled"
        elif not code and self.response.get("output"):
            task.state = "done"
            task.output = Path(self.response["output"])
            task.translated = self.response["translated"]
            task.blank = len(self.response["blank"])
            warnings = []
            if self.response.get("memory_error"):
                warnings.append("Не збережено пам’ять серії")
            if self.response.get("model_error"):
                message = self.response["model_error"] if task.options.mode != "context" else "Qwen"
                warnings.append(f"Збій моделі {message}. Використано резервний переклад")
            if self.response.get("online_error"):
                warnings.append(self.response["online_error"] + ". Продовжено локально")
            if self.response.get("online_sent"):
                warnings.append(f'MyMemory · прийнято {self.response["online_used"]} із {self.response["online_sent"]}')
            if self.response.get("suspect"):
                warnings.append(f'Розбіжності у варіантах — {self.response["suspect"]}')
            if self.response.get("fallback"):
                warnings.append(f'Резервний переклад — {self.response["fallback"]}')
            if self.response.get("unresolved"):
                warnings.append(f'Варто перевірити — {self.response["unresolved"]}')
            task.warning = ". ".join(warnings)
        else:
            task.state = "error"
            task.error = self.response.get("error") or self.errors.decode("utf-8", "replace")[-550:] or f"Код помилки {code}"
        if not self.reviewing and not task.output and task.temp:
            task.temp.cleanup()
            task.temp = None
        if not (self.stopping or self.close_after or self.auto_view or self.reviewing) and self.pending():
            self.start_task(self.pending()[0], replace(task.options, page=None))
            return
        self.active = None
        was_review = self.reviewing
        self.stopping = self.cancelling = self.reviewing = False
        self.queue.progress.end()
        self.setWindowTitle(self.title)
        self.refresh_queue()
        if was_review:
            self.leave_queue()
            if task.output:
                try:
                    self.display_result(task.output, task.translated, task.blank)
                    self.show_warning(task)
                    self.review_action()
                    if self.current_task in self.tasks:
                        previous = self.current_task
                        shutil.copytree(self.temp.name, previous.temp.name, dirs_exist_ok=True)
                        previous.output, previous.translated = task.output, task.translated
                        previous.blank, previous.warning = task.blank, task.warning
                except Exception as exc:
                    QMessageBox.warning(self, "Не вдалося показати результат", str(exc))
            elif task.error:
                QMessageBox.warning(self, "Не вдалося завершити обробку", task.error)
        elif self.auto_view and not self.close_after:
            if task.output:
                self.view_task(task)
            elif task.state == "cancelled":
                self.leave_queue()
        if task.state == "cancelled":
            self.status.setText("Обробку скасовано." + (" Наступні PDF залишились у черзі." if self.pending() else ""))
        if self.close_after:
            QTimer.singleShot(0, self.close)
        else:
            QApplication.alert(self, 4000)

    def dragEnterEvent(self, event):
        urls = event.mimeData().urls()
        allowed = (".pdf",) if len(urls) > 1 or self.in_queue() else (".pdf", ".mova")
        if (urls and not self.reviewing and not self.stopping and
                all(u.isLocalFile() and u.toLocalFile().lower().endswith(allowed) for u in urls)):
            event.acceptProposedAction()
            self.welcome.highlight(True)

    def dragLeaveEvent(self, event):
        self.welcome.highlight(False)

    def dropEvent(self, event):
        self.welcome.highlight(False)
        event.acceptProposedAction()
        self.open_files([u.toLocalFile() for u in event.mimeData().urls()])

    def closeEvent(self, event):
        if self.job:
            event.ignore()
            if QMessageBox.question(self, "Триває обробка",
                "Зупинити обробку й закрити застосунок? Решта черги не буде перекладена.",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
                self.close_after = True
                if self.job:
                    self.cancel()
                else:
                    QTimer.singleShot(0, self.close)
            return
        if not self.discard():
            self.close_after = False
            event.ignore()
            return
        self.dispose_session()
        self.peek.release()
        for task in self.tasks:
            if task.temp:
                task.temp.cleanup()
        self.tasks.clear()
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
        window.open_files(sys.argv[1:])
    return app.exec()


if __name__ == "__main__":
    sys.exit(run())
