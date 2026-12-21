"""Series selector and editable context for the local translation model."""
from PySide6.QtWidgets import QComboBox, QDialog, QVBoxLayout, QHBoxLayout, QPlainTextEdit, QMessageBox, QFileDialog
from PySide6.QtCore import Qt

from viewer import label, button
import series


class SeriesDialog(QDialog):
    def __init__(self, parent, name, batch):
        super().__init__(parent)
        self.setWindowTitle("Пам’ять серії")
        self.setMinimumWidth(440)
        self.resize(520, min(625, parent.screen().availableGeometry().height() - 70))
        stack = QVBoxLayout(self)
        stack.setContentsMargins(21, 17, 21, 17)
        stack.setSpacing(9)
        stack.addWidget(label("Серія для всієї черги" if batch else "Пам’ять серії", "h2"))
        stack.addWidget(label("Виберіть серію або введіть нову назву. Кожна серія має власну папку, історію та словник.", "muted", True))
        self.choices = QComboBox()
        self.choices.setEditable(True)
        self.choices.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.choices.setInsertPolicy(QComboBox.NoInsert)
        self.choices.setAccessibleName("Назва серії")
        self.choices.lineEdit().setMaxLength(80)
        self.choices.addItems(series.names())
        self.choices.setCurrentText(name)
        self.choices.lineEdit().setPlaceholderText("Введіть назву серії")
        stack.addWidget(self.choices)
        self.language = parent.language.checkedButton().property("sourceLanguage")
        self.examples = []
        example_row = QHBoxLayout()
        self.counter = label("", "muted")
        example_row.addWidget(self.counter,1)
        example_row.addWidget(button("Імпорт прикладів", self.import_examples))
        stack.addLayout(example_row)
        stack.addWidget(label("Імена й власні назви", "field"))
        self.terms = QPlainTextEdit()
        self.terms.setPlaceholderText("Одне ім’я на рядок\nSandman = Сендмен\nSteel Ball Run = Сталеві перегони")
        self.terms.setAccessibleName("Словник. Оригінал, знак рівності, переклад")
        stack.addWidget(self.terms, 2)
        stack.addWidget(label("Персонажі й сюжет для Qwen", "field"))
        self.notes = QPlainTextEdit()
        self.notes.setAccessibleName("Контекст серії")
        self.notes.setPlaceholderText("Хто з ким розмовляє, рід персонажів, стиль мовлення та важливі події…")
        stack.addWidget(self.notes, 2)
        self.history = QPlainTextEdit()
        self.history.setReadOnly(True)
        self.history.setAccessibleName("Перекладені файли в порядку обробки")
        stack.addWidget(label("Історія перекладів", "field"))
        stack.addWidget(self.history, 1)
        footer = QHBoxLayout()
        footer.addStretch()
        footer.addWidget(button("Скасувати", self.reject))
        footer.addWidget(button("Застосувати", self.save, "primary"))
        stack.addLayout(footer)
        self.choices.activated.connect(self.load)
        self.choices.lineEdit().editingFinished.connect(self.load)
        self.category = ""
        self.load()

    def load(self):
        raw = self.choices.currentText().strip()
        name = series.clean(raw) if raw else ""
        if self.category and name.casefold() == self.category.casefold():
            return
        self.category = name
        mem = series.Memory(name) if name else None
        self.examples = []
        self.saved_count = len(mem.samples(self.language)) if mem else 0
        self.counter.setText(f"Приклади · {self.language.upper()} → UK · {self.saved_count}")
        self.terms.setPlainText("\n".join(f"{k} = {v}" for k,v in mem.glossary.items()) if mem else "")
        self.notes.setPlainText(mem.notes if mem else "")
        self.history.setPlainText("\n".join(f"{file}  ·  {plot}" if plot else file
                                            for file,plot in reversed(mem.chapters)) if mem else "")
        self.history.setPlaceholderText("Ще немає перекладених глав.")

    def import_examples(self):
        from selection import read_examples
        self.load()
        if not self.category:
            QMessageBox.information(self, "Назва серії", "Спочатку введіть назву серії.")
            return
        path, _ = QFileDialog.getOpenFileName(self, "Перевірені приклади або профіль", "",
                                             "Пари перекладів (*.jsonl *.json)")
        if not path:
            return
        try:
            terms, pairs = read_examples(path, self.language)
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
            QMessageBox.warning(self, "Імпорт прикладів", str(exc))
            return
        self.examples.extend(pairs)
        self.counter.setText(f"Збережено {self.saved_count} · додано {len(self.examples)}")
        present = {row.partition("=")[0].strip().casefold() for row in self.terms.toPlainText().splitlines()}
        for src, dst in terms.items():
            if src.casefold() not in present:
                self.terms.appendPlainText(f"{src} = {dst}")

    def save(self):
        self.load()
        if not self.category:
            QMessageBox.information(self, "Назва серії", "Введіть назву серії.")
            self.choices.setFocus(Qt.OtherFocusReason)
            return
        terms = {}
        for line in self.terms.toPlainText().splitlines():
            if line.strip():
                source, _, target = line.partition("=")
                if not source.strip() or not target.strip():
                    QMessageBox.warning(self, "Перевірте словник", "Записуйте кожну пару в окремому рядку, наприклад Sandman = Сендмен.")
                    return
                terms[source.strip()] = target.strip()
        notes = self.notes.toPlainText().strip()
        if len(notes) > 900:
            QMessageBox.warning(self, "Завеликий опис", "Скоротіть опис серії до 900 символів.")
            return
        try:
            series.Memory(self.category).configure(notes, terms,
                                                   language=self.language, examples=self.examples)
        except Exception as exc:
            QMessageBox.warning(self, "Не вдалося зберегти серію", str(exc))
            return
        self.accept()
