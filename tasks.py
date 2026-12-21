"""Translation queue entries and their two views. The main window owns the worker."""
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QProgressBar, QScrollArea, QPushButton,
                               QSizePolicy, QVBoxLayout, QWidget)

from viewer import label, button


@dataclass(frozen=True)
class Options:
    language: str
    font: str
    edge: int
    folder: Path | None
    page: int | None = None
    mode: str = "fast"
    series: str = ""


@dataclass(eq=False)
class Task:
    source: Path
    state: str = "waiting"
    options: Options | None = None
    temp: TemporaryDirectory | None = None
    output: Path | None = None
    translated: int = 0
    blank: int = 0
    error: str = ""
    category: str = ""
    warning: str = ""
    last_page: int | None = None


class ProgressCard(QFrame):
    def __init__(self):
        super().__init__()
        self.setObjectName("progressCard")
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        box = QVBoxLayout(self)
        box.setContentsMargins(23, 18, 23, 19)
        box.setSpacing(9)
        top = QHBoxLayout()
        self.title = label("", "progressTitle")
        self.position = label("", "position")
        top.addWidget(self.title, 1)
        top.addWidget(self.position)
        box.addLayout(top)
        self.filename = label("", "progressFile")
        self.filename.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        box.addWidget(self.filename)
        middle = QHBoxLayout()
        self.stage = label("", "stage")
        middle.addWidget(self.stage, 1)
        self.percent = label("", "progressPercent")
        middle.addWidget(self.percent)
        box.addLayout(middle)
        self.bar = QProgressBar()
        self.bar.setObjectName("fileProgress")
        self.bar.setAccessibleName("Прогрес обробки поточного PDF")
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(13)
        box.addWidget(self.bar)
        foot = QHBoxLayout()
        self.details = label("", "progressInfo")
        foot.addWidget(self.details, 1)
        self.elapsed = label("", "progressInfo")
        foot.addWidget(self.elapsed)
        box.addLayout(foot)
        self.clock = QTimer(self)
        self.clock.setInterval(1000)
        self.clock.timeout.connect(self.tick)
        self.path = None
        self.hide()

    def begin(self, source, title):
        self.path = source
        self.title.setText(title)
        self.filename.setToolTip(str(source))
        self.stage.setText("Запускаю локальну обробку…")
        self.bar.setRange(0, 0)
        self.details.setText("Підготовка PDF")
        self.percent.setText("…")
        self.started = monotonic()
        self.tick()
        self.clock.start()
        self.show()
        self.elide()

    def tick(self):
        minutes, seconds = divmod(int(monotonic() - self.started), 60)
        self.elapsed.setText(f"{minutes:02d}:{seconds:02d}")

    def elide(self):
        if self.path:
            self.filename.setText(self.filename.fontMetrics().elidedText(
                self.path.name, Qt.ElideMiddle, self.filename.width()))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.elide()

    def update_stage(self, event, only):
        self.stage.setText(event["stage"] + "…")
        pages_count = max(1, event["total"])
        total = pages_count * event.get("phases", 1)
        done = event["current"] + pages_count * event.get("phase", 0)
        self.bar.setRange(0, total)
        self.bar.setValue(done)
        if total == 1 and done == 0:
            self.bar.setRange(0, 0)
            self.percent.setText("1 / 1")
        else:
            self.percent.setText(f"{100 * done // total} %")
        if "page" in event:
            pages = f'Сторінка {event["page"]}' + ("" if only else f" з {pages_count}")
        else:
            pages = f"Опрацьовано сторінок — {done}"
        self.details.setText(f'{pages}    ·    Перекладено реплік — {event["translated"]}')

    def end(self):
        self.clock.stop()
        self.hide()

    def compact(self, enabled):
        for field in (self.title, self.position, self.filename, self.details, self.elapsed):
            field.setVisible(not enabled)
        margins = (16, 5, 16, 11) if enabled else (23, 18, 23, 19)
        self.layout().setContentsMargins(*margins)
        self.layout().setSpacing(3 if enabled else 9)
        if not enabled:
            self.elide()


class QueueRow(QFrame):
    activated = Signal()

    def __init__(self, task):
        super().__init__()
        self.setObjectName("queueRow")
        self.setProperty("state", task.state)
        self.setAccessibleName(task.source.name)
        self.setAccessibleDescription("Відкрити в переглядачі подвійним клацанням або Enter")
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.PointingHandCursor)

    def mouseDoubleClickEvent(self, event):
        child = self.childAt(event.position().toPoint())
        if event.button() == Qt.LeftButton and not isinstance(child, QPushButton):
            event.accept()
            self.activated.emit()
            return
        super().mouseDoubleClickEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            event.accept()
            if not event.isAutoRepeat():
                self.activated.emit()
            return
        super().keyPressEvent(event)


class QueuePane(QWidget):
    add = Signal()
    remove = Signal(object)
    retry = Signal(object)
    view = Signal(object)
    move = Signal(object, int)
    clear = Signal()
    categorize = Signal(object)

    def __init__(self):
        super().__init__()
        box = QVBoxLayout(self)
        box.setContentsMargins(22, 21, 22, 19)
        box.setSpacing(14)
        self.progress = ProgressCard()
        box.addWidget(self.progress, 0, Qt.AlignTop)
        self.list_panel = QWidget()
        box.addWidget(self.list_panel, 1)
        layout = QVBoxLayout(self.list_panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(11)
        row = QHBoxLayout()
        row.addWidget(label("Черга перекладів", "h2"), 1)
        self.clear_btn = button("Очистити список", lambda: self.clear.emit(), "plain",
                                tip="Прибрати записи зі списку. Файли на диску залишаться.")
        row.addWidget(self.clear_btn)
        self.add_btn = button("  Додати PDF", lambda: self.add.emit(), symbol="plus")
        row.addWidget(self.add_btn)
        layout.addLayout(row)
        self.summary = label("", "muted", True)
        layout.addWidget(self.summary)
        self.hint = label("Подвійне клацання або Enter відкриває PDF у переглядачі.", "queueHint", True)
        layout.addWidget(self.hint)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        layout.addWidget(self.scroll, 1)
        self.rows = {}

    def refresh(self, tasks, active):
        self.clear_btn.setVisible(bool(tasks) and not active)
        self.hint.setVisible(bool(tasks))
        waiting = [t for t in tasks if t.state == "waiting"]
        done = sum(t.state == "done" for t in tasks)
        failed = sum(t.state == "error" for t in tasks)
        skipped = sum(t.state == "cancelled" for t in tasks)
        if tasks:
            info = [f"Готово — {done} з {len(tasks)}", f"Очікують — {len(waiting)}"]
            if failed:
                info.append(f"Помилки — {failed}")
            if skipped:
                info.append(f"Скасовано — {skipped}")
            self.summary.setText("     ·     ".join(info))
        else:
            self.summary.setText("Перетягніть сюди один або кілька PDF. Вони перекладатимуться по черзі.")
        if active and active in tasks:
            self.progress.position.setText(f"PDF  {tasks.index(active)+1} з {len(tasks)}")
        else:
            self.progress.position.setText("PDF")
        prev = self.scroll.verticalScrollBar().value()
        old = self.scroll.takeWidget()
        if old:
            old.deleteLater()
        content = QWidget()
        content.setObjectName("queueList")
        lines = QVBoxLayout(content)
        lines.setContentsMargins(0, 0, 4, 0)
        self.rows = {}
        for i, task in enumerate(tasks):
            item = QueueRow(task)
            item.activated.connect(lambda t=task: self.view.emit(t))
            row = QHBoxLayout(item)
            row.setContentsMargins(11, 9, 10, 9)
            row.setSpacing(5)
            number = label(f"{i+1:02}", "order")
            number.setMinimumWidth(26)
            number.setAlignment(Qt.AlignCenter)
            row.addWidget(number)
            names = QVBoxLayout()
            names.setSpacing(3)
            name = label("", "file")
            name.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            name.setToolTip(str(task.source) + "\nПодвійне клацання для перегляду")
            name.setAccessibleName(task.source.name)
            names.addWidget(name)
            state = {"waiting":"Очікує", "running":"У роботі", "done":"Готово",
                     "error":"Помилка", "cancelled":"Скасовано"}[task.state]
            if task.output:
                state += "   ·   " + (task.warning or task.category or task.output.name)
            elif task.error:
                state += "   ·   " + " ".join(task.error.split())
            elif task.category:
                state += "   ·   " + task.category
            note = label("", "rowStatus")
            note.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            note.setToolTip(state + "\n" + str(task.output) if task.output else task.error or state)
            note.setAccessibleName(state)
            names.addWidget(note)
            row.addLayout(names, 1)
            self.rows[task] = (item, name, note, state)
            completed = task.state == "done"
            row.addWidget(button("  Переглянути" if completed else "",
                                 lambda checked=False,t=task: self.view.emit(t),
                                 "" if completed else "plain", "view",
                                 "Відкрити переклад" if completed else "Переглянути оригінал"))
            if task.state == "waiting":
                row.addWidget(button("", lambda checked=False,t=task: self.categorize.emit(t),
                                     "plain", "edit", "Серія, імена та контекст цього PDF"))
                if len(waiting) > 1:
                    for offset, symbol, tip in ((-1,"up","Перемістити вище"), (1,"down","Перемістити нижче")):
                        b = button("", lambda checked=False,t=task,d=offset: self.move.emit(t,d),
                                   "plain", symbol, tip)
                        b.setEnabled(task is not (waiting[0] if offset < 0 else waiting[-1]))
                        row.addWidget(b)
            elif task.state not in ("running", "done"):
                row.addWidget(button("Повторити", lambda checked=False,t=task: self.retry.emit(t)))
            if task.state == "waiting" or not active:
                row.addWidget(button("", lambda checked=False,t=task: self.remove.emit(t),
                                     "plain", "close", "Прибрати зі списку"))
            lines.addWidget(item)
        lines.addStretch()
        self.scroll.setWidget(content)
        self.scroll.verticalScrollBar().setValue(prev)
        if prev:
            QTimer.singleShot(0, self, lambda: self.scroll.verticalScrollBar().setValue(prev)
                              if self.scroll.widget() is content else None)
        QTimer.singleShot(0, self.elide)

    def follow(self, task):
        if task in self.rows:
            self.scroll.ensureWidgetVisible(self.rows[task][0], 0, 10)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        QTimer.singleShot(0, self.elide)

    def elide(self):
        for task, (_, name, note, state) in self.rows.items():
            name.setText(name.fontMetrics().elidedText(task.source.name, Qt.ElideMiddle, name.width()))
            note.setText(note.fontMetrics().elidedText(state, Qt.ElideRight, note.width()))
