"""Zoomable page and selection tools."""
from PySide6.QtCore import Qt, QRectF, Signal, QPoint
from PySide6.QtGui import QBrush, QColor, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QGraphicsScene, QGraphicsView, QFrame, QDialog,
    QLabel, QVBoxLayout, QHBoxLayout, QCheckBox, QPlainTextEdit, QPushButton, QScrollArea)

from design import svg, ART, icon


def pixmap(image):
    raw = image.tobytes("raw", "RGB")
    return QPixmap.fromImage(QImage(raw, image.width, image.height,
                                    image.width * 3, QImage.Format_RGB888))


def label(text, name="", wrap=False):
    item = QLabel(text)
    item.setTextFormat(Qt.PlainText)
    item.setObjectName(name)
    item.setWordWrap(wrap)
    return item


def button(text, fn, name="", symbol="", tip=""):
    item = QPushButton(text)
    item.setObjectName(name)
    item.setCursor(Qt.PointingHandCursor)
    if symbol:
        item.setProperty("symbol", symbol)
        role = item.palette().highlightedText() if name == "primary" else item.palette().buttonText()
        item.setIcon(icon(symbol, role.color().name()))
    item.clicked.connect(fn)
    if tip:
        item.setToolTip(tip)
        item.setAccessibleName(tip)
    item.setAutoDefault(False)
    return item


class Welcome(QFrame):
    def __init__(self, choose):
        super().__init__()
        self.setObjectName("welcome")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 12, 24, 30)
        layout.setSpacing(12)
        layout.addStretch()
        art = QLabel()
        art.setPixmap(svg(ART, 250, 150))
        layout.addWidget(art, 0, Qt.AlignCenter)
        layout.addWidget(label("Перекладіть улюблену манґу", "hero"), 0, Qt.AlignCenter)
        sub = label("Перетягніть сюди один PDF або кілька файлів для перекладу по черзі.", "muted", True)
        sub.setAlignment(Qt.AlignCenter)
        layout.addWidget(sub)
        layout.addSpacing(9)
        layout.addWidget(button("  Вибрати PDF", choose, "primary", "open"), 0, Qt.AlignCenter)
        layout.addStretch()
        self.highlight(False)

    def highlight(self, active):
        self.setProperty("dragging", active)
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()


class Viewer(QGraphicsView):
    selected = Signal(int)
    drawn = Signal(list)
    zoomed = Signal(int)

    def __init__(self):
        super().__init__()
        self.setScene(QGraphicsScene(self))
        self.setFrameShape(QFrame.NoFrame)
        self.setRenderHint(QPainter.SmoothPixmapTransform)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.fit = True
        self.drawing = False
        self.rectangles = []
        self.mark = self.begin = self.pressed_at = None
        self.setAcceptDrops(False)

    def show_image(self, image, regions=(), selected=-1, reset=False):
        self.set_drawing(False)
        sc = self.scene()
        sc.clear()
        sc.addPixmap(pixmap(image))
        self.rectangles = []
        for i, item in enumerate(regions):
            a, b, c, d = item["box"]
            area = QRectF(a, b, c-a, d-b)
            self.rectangles.append(area)
            pen = QPen(QColor("#cf4900" if i == selected else "#f2944e"))
            pen.setCosmetic(True)
            pen.setWidth(2 if i == selected else 1)
            if i != selected:
                pen.setStyle(Qt.DashLine)
            sc.addRect(area.adjusted(-3,-3,3,3), pen)
        sc.setSceneRect(0, 0, image.width, image.height)
        if self.fit or reset:
            self.fit_page()
        elif selected >= 0:
            self.ensureVisible(self.rectangles[selected])

    def set_drawing(self, on):
        self.drawing = on
        if self.mark is not None:
            self.scene().removeItem(self.mark)
        self.mark = self.begin = None
        self.setDragMode(QGraphicsView.NoDrag if on else QGraphicsView.ScrollHandDrag)
        self.viewport().setCursor(Qt.CrossCursor if on else Qt.OpenHandCursor)

    def fit_page(self):
        self.fit = True
        self.fitInView(self.sceneRect().adjusted(-16,-16,16,16), Qt.KeepAspectRatio)
        self.zoomed.emit(round(self.transform().m11()*100))

    def zoom(self, step):
        self.fit = False
        old = self.transform().m11()
        new = max(.08, min(4., old * step))
        self.scale(new/old, new/old)
        self.zoomed.emit(round(new*100))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.fit and self.scene() and not self.sceneRect().isEmpty():
            self.fit_page()

    def wheelEvent(self, event):
        if event.modifiers() & Qt.ControlModifier:
            self.zoom(1.2 if event.angleDelta().y() > 0 else 1/1.2)
            event.accept()
        else:
            super().wheelEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.pressed_at = event.position().toPoint()
            if self.drawing:
                self.begin = self.mapToScene(self.pressed_at)
                self.mark = self.scene().addRect(QRectF(self.begin, self.begin),
                    QPen(QColor("#e96211"), 3), QBrush(QColor(255, 131, 43, 42)))
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.mark is not None:
            rect = QRectF(self.begin, self.mapToScene(event.position().toPoint())).normalized()
            self.mark.setRect(rect.intersected(self.sceneRect()))
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        point = event.position().toPoint()
        if event.button() == Qt.LeftButton and self.mark is not None:
            r = self.mark.rect()
            self.pressed_at = None
            self.set_drawing(False)
            self.drawn.emit(list(map(round, r.getCoords())) if min(r.width(), r.height()) >= 8 else [])
            return
        super().mouseReleaseEvent(event)
        if event.button() == Qt.LeftButton and self.pressed_at is not None and (point - self.pressed_at).manhattanLength() < 5:
            for i, box in enumerate(self.rectangles):
                if box.adjusted(-6,-6,6,6).contains(self.mapToScene(point)):
                    self.selected.emit(i)
                    break
        self.pressed_at = None


class Editor(QDialog):
    def __init__(self, parent, item, original):
        super().__init__(parent)
        self.setMinimumWidth(440)
        self.setWindowTitle("Редактор репліки")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(12)
        layout.addWidget(label("Текст у бульбашці", "h2"))
        crop = pixmap(original.crop(item["box"]))
        crop = crop.scaled(min(470, crop.width()*2), min(145, crop.height()*2),
                           Qt.KeepAspectRatio, Qt.SmoothTransformation)
        preview = QLabel()
        preview.setPixmap(crop)
        layout.addWidget(preview, 0, Qt.AlignCenter)
        layout.addWidget(label("Оригінал після розпізнавання", "field"))
        self.original_text = QPlainTextEdit(item["source"])
        self.original_text.setFixedHeight(64)
        self.original_text.setPlaceholderText("Тут можна виправити текст оригіналу…")
        layout.addWidget(self.original_text)
        layout.addWidget(label("Українською", "field"))
        self.edit = QPlainTextEdit(item["translation"])
        self.edit.setFixedHeight(126)
        self.edit.setPlaceholderText("Введіть переклад…")
        layout.addWidget(self.edit)
        self.skip = QCheckBox("Залишити оригінал")
        self.skip.setChecked(not item.get("enabled", True))
        layout.addWidget(self.skip)
        self.remember = QCheckBox("Запам’ятати цю пару для серії")
        self.remember.setToolTip("Використовувати перевірену репліку в наступних перекладах цієї серії")
        layout.addWidget(self.remember)
        actions = QHBoxLayout()
        actions.addStretch()
        actions.addWidget(button("Скасувати", self.reject))
        save = button("Застосувати", self.accept, "primary")
        actions.addWidget(save)
        layout.addLayout(actions)

        def valid():
            self.edit.setEnabled(not self.skip.isChecked())
            self.remember.setEnabled(bool(self.original_text.toPlainText().strip()) and not self.skip.isChecked())
            save.setEnabled(bool(self.edit.toPlainText().strip()) or self.skip.isChecked())
        self.original_text.textChanged.connect(valid)
        self.edit.textChanged.connect(valid)
        self.skip.toggled.connect(valid)
        valid()
        self.edit.setFocus()
