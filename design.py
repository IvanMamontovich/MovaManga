"""Icons and themes shared by the Windows application and its launcher."""
from string import Template

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap, QPainter, QIcon, QPalette, QColor
from PySide6.QtSvg import QSvgRenderer

LOGO = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">
 <rect x="1" y="1" width="62" height="62" rx="17" fill="#ef681b"/>
 <path d="M12 18 Q12 13 18 13 H46 Q52 13 52 19 V39 Q52 45 46 45 H33 L22 54 L23 45 H18 Q12 45 12 39Z" fill="#fff"/>
 <path d="M21 36 L23 22 L31 31 L40 22 L42 36" stroke="#462412" stroke-width="4" fill="none" stroke-linejoin="round" stroke-linecap="round"/>
 <path d="M50 4L52.8 12L61 15L52.8 18L50 26L47.2 18L39 15L47.2 12Z" stroke="#ef681b" stroke-width="1.5" fill="#ffdc7e"/>
</svg>"""
ART = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 300 180">
 <g stroke="#33271f" stroke-width="3.6" stroke-linejoin="round" stroke-linecap="round">
 <g transform="rotate(-10 116 83)">
 <path d="M57 45H170V120H105L73 140L78 120H57Z" fill="#33271f"/>
 <path d="M52 39H165V114H100L68 134L73 114H52Z" fill="#ffae65"/>
 <path d="M86 58H133L117 77M108 68Q108 91 89 98" fill="none" stroke-width="7"/>
 </g>
 <g transform="rotate(8 190 96)">
 <path d="M225 138L244 161L210 148C166 155 130 133 130 102C130 77 156 56 193 56C235 56 258 77 258 102Q258 126 225 138Z" fill="#33271f"/>
 <path d="M221 132L240 155L206 142C162 149 126 127 126 96C126 71 152 50 189 50C231 50 254 71 254 96Q254 120 221 132Z" fill="#fff"/>
 <path d="M170 118L188 74L192 74L209 118M177 104H203" stroke-width="8" fill="none"/>
 </g>
 <path d="M209 7L215 25L233 31L215 37L209 55L203 37L185 31L203 25Z" fill="#ffdc7e"/>
 <path d="M115 123L119 135L131 139L119 143L115 155L111 143L99 139L111 135Z" fill="#ff792e" stroke-width="2.8"/>
 <path d="M20 50L32 57M35 32L42 43M17 72L29 72M259 52L269 43M267 65L281 62" fill="none" stroke="#ed8235"/>
 </g>
</svg>"""

SYMBOLS = {
    "view": '<path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
    "back": '<path d="M20 12H4m7-7-7 7 7 7"/>',
    "queue": '<path d="M8 5h13M8 12h13M8 19h13M3 5h.3M3 12h.3M3 19h.3"/>',
    "up": '<path d="M12 20V4m-7 7 7-7 7 7"/>',
    "down": '<path d="M12 4v16m-7-7 7 7 7-7"/>',
    "close": '<path d="M5 5l14 14m0-14L5 19"/>',
    "sun": '<circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5M17.5 17.5L19 19M5 19l1.5-1.5M17.5 6.5L19 5"/>',
    "moon": '<path d="M20.7 14.1A9 9 0 0 1 9.9 3.3a9 9 0 1 0 10.8 10.8Z"/>',
    "open": '<path d="M3 18V6a2 2 0 0 1 2-2h5l2 3h7a2 2 0 0 1 2 2v1M3 19l3-8h16l-3 9H3z"/>',
    "left": '<path d="M15 5l-7 7 7 7"/>',
    "right": '<path d="M9 5l7 7-7 7"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "minus": '<path d="M5 12h14"/>',
    "fit": '<path d="M4 9V4h5m6 0h5v5m0 6v5h-5m-6 0H4v-5"/>',
    "send": '<path d="M4 12h16M13 5l7 7-7 7"/>',
    "save": '<path d="M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4"/>',
    "export": '<path d="M13 4h7v7M20 4L10 14M10 5H4v15h15v-6"/>',
    "edit": '<path d="M4 16L16 4q2-2 4 0t0 4L8 20l-5 1zM14 6l4 4"/>',
    "offline": '<rect x="5" y="10" width="14" height="11" rx="2"/><path d="M8 10V7a4 4 0 0 1 8 0v3M12 14v3"/>',
    "file": '<path d="M5 3h9l5 5v13H5zM14 3v6h5M9 13h6m-6 4h4"/>',
    "refresh": '<path d="M4 10a8 8 0 1 1 1 7M4 4v6h6"/>',
    "tick": '<path d="M4 12l5 5L20 6"/>',
}


def svg(source, width, height):
    pm = QPixmap(width * 2, height * 2)
    pm.fill(Qt.transparent)
    painter = QPainter(pm)
    QSvgRenderer(source.encode()).render(painter)
    painter.end()
    pm.setDevicePixelRatio(2)
    return pm


def icon(symbol, color="#403731"):
    content = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
               f'stroke="{color}" stroke-linecap="round" stroke-linejoin="round" '
               f'stroke-width="1.9">{SYMBOLS[symbol]}</svg>')
    result = QIcon(svg(content, 22, 22))
    result.addPixmap(svg(content.replace('stroke-width="1.9"', 'opacity=".32" stroke-width="1.9"'), 22, 22),
                     QIcon.Disabled)
    return result


LIGHT = dict(
    surface="#ffffff", board="#f6f5f3", canvas="#e9e7e4", hero="#fffdfb", dash="#dccec0",
    ink="#241f1b", field="#514b46", muted="#69625d", icon="#463e39", inactive="#87817b",
    rule="#e9e5e1", base="#ffffff", border="#ddd8d3", hover="#fff5ec", pressed="#ffdcbc",
    accent="#c04b05", accent_ink="#963900", selected="#ffeddd", outline="#e47727", error="#ac2136",
    primary="#c24b04", primary_hover="#a73c00", primary_down="#8c3300", on_primary="#ffffff",
    positive="#146b4e", positive_bg="#e5f6ed", bar="#ebe8e5", scrollbar="#c9c4bf",
)
DARK = dict(
    surface="#202124", board="#141518", canvas="#101113", hero="#1b1c1f", dash="#494541",
    ink="#faf8f6", field="#d9d5d0", muted="#bcb8b4", icon="#e6e1dc", inactive="#969392",
    rule="#353638", base="#2a2b2e", border="#47484b", hover="#39312c", pressed="#533523",
    accent="#ff923e", accent_ink="#ffb372", selected="#432d1f", outline="#dc772c", error="#ff9fa9",
    primary="#ff8b36", primary_hover="#ffa356", primary_down="#ef7421", on_primary="#291607",
    positive="#86ddb0", positive_bg="#1b3c31", bar="#343539", scrollbar="#555659",
)


def palette(colors):
    """Cover native Fusion controls, such as check marks and popup lists."""
    p = QPalette()
    for role, key in (
        (QPalette.Window, "surface"), (QPalette.WindowText, "ink"),
        (QPalette.Base, "base"), (QPalette.AlternateBase, "board"),
        (QPalette.Text, "ink"), (QPalette.Button, "base"), (QPalette.ButtonText, "ink"),
        (QPalette.PlaceholderText, "inactive"), (QPalette.Link, "accent"),
        (QPalette.Mid, "border"), (QPalette.Light, "hover"), (QPalette.Dark, "rule"),
    ):
        p.setColor(role, QColor(colors[key]))
    p.setColor(QPalette.Highlight, QColor(colors["primary"]))
    p.setColor(QPalette.HighlightedText, QColor(colors["on_primary"]))
    for role in (QPalette.Text, QPalette.WindowText, QPalette.ButtonText):
        p.setColor(QPalette.Disabled, role, QColor(colors["inactive"]))
    return p


STYLE = Template("""
QWidget {color:$ink; font:14px "Segoe UI"; selection-background-color:$primary;
         selection-color:$on_primary;}
QWidget#root,QWidget#bar,QWidget#side,QDialog,QMessageBox {background:$surface;}
QWidget#board {background:$board;}
QFrame#rule {background:$rule; border:none;}
QFrame#welcome {border:2px dashed $dash; border-radius:20px; background:$hero;}
QFrame#welcome[dragging="true"] {border-color:$accent; background:$selected;}
QLabel {background:transparent;}
QLabel#brand {font: bold 22px "Segoe UI"; letter-spacing:-0.8px;}
QLabel#hero {font: bold 27px "Segoe UI"; letter-spacing:-0.7px;}
QLabel#h2 {font: bold 19px "Segoe UI"; letter-spacing:-0.3px;}
QLabel#field {font:600 13px "Segoe UI"; color:$field;}
QLabel#muted {color:$muted; font-size:13px;}
QLabel#file {color:$field; font-weight:600;}
QLabel#chip {font:600 12px "Segoe UI"; color:$positive; background:$positive_bg;
             border-radius:12px; padding:5px 11px;}
QPushButton, QComboBox, QSpinBox, QPlainTextEdit, QListWidget {
    border:1px solid $border; border-radius:9px; background:$base;}
QPushButton {padding:8px 13px; font-weight:600; min-height:20px;}
QPushButton:hover, QComboBox:hover {background:$hover; border-color:$outline;}
QPushButton:pressed {background:$pressed;}
QPushButton:focus, QComboBox:focus, QPlainTextEdit:focus, QSpinBox:focus {border-color:$accent;}
QPushButton#primary {background:$primary; color:$on_primary; border:1px solid $primary;
    font:600 15px "Segoe UI"; padding:12px 19px; border-radius:11px;}
QPushButton#primary:hover {background:$primary_hover; border-color:$primary_hover;}
QPushButton#primary:pressed {background:$primary_down; border-color:$primary_down;}
QPushButton#primary:focus {border:1px solid $ink;}
QPushButton#primary:disabled {background:$bar; border-color:$bar; color:$inactive;}
QPushButton#plain {padding:6px; border:1px solid transparent; background:transparent;}
QPushButton#plain:hover {background:$hover;}
QPushButton#plain:disabled {background:transparent;}
QPushButton#plain:focus {border-color:$accent;}
QPushButton#plain:checked, QPushButton#seg:checked {background:$selected; color:$accent_ink; border-color:$outline;}
QPushButton#seg {padding:8px 9px;}
QPushButton#seg[sourceLanguage] {padding:8px 3px; font-size:13px;}
QPushButton:disabled, QPlainTextEdit:disabled, QComboBox:disabled {color:$inactive;}
QComboBox, QSpinBox {padding:9px 10px; min-height:19px;}
QComboBox::drop-down {width:27px; border:none;}
QComboBox QLineEdit {background:$base; color:$ink;}
QComboBox QAbstractItemView {background:$base; border:1px solid $border; color:$ink;}
QCheckBox::indicator {width:15px; height:15px;}
QCheckBox::indicator:unchecked {background:$base; border:1px solid $inactive; border-radius:4px;}
QCheckBox::indicator:unchecked:hover {border-color:$accent;}
QPlainTextEdit {padding:7px;}
QListWidget {outline:none; padding:3px;}
QListWidget::item {border-radius:5px; padding:7px;}
QListWidget::item:hover {background:$hover;}
QListWidget::item:selected {color:$accent_ink; background:$selected;}
QProgressBar {background:$bar; border:none; border-radius:4px;}
QProgressBar::chunk {background:$accent; border-radius:4px;}
QFrame#progressCard {border-radius:16px; background:qlineargradient(x1:0,y1:0,x2:1,y2:1,
                      stop:0 #863200, stop:1 #b54806);}
QFrame#progressCard QLabel {color:white;}
QLabel#progressTitle {font:bold 23px "Segoe UI";}
QLabel#progressFile {font:600 16px "Segoe UI";}
QLabel#position {background:#702900; padding:5px 11px; border-radius:11px; font-weight:600;}
QLabel#progressPercent {font:bold 26px "Segoe UI";}
QLabel#stage {font:600 15px "Segoe UI";}
QLabel#progressInfo {font-size:13px;}
QProgressBar#fileProgress {background:#753114; border-radius:6px;}
QProgressBar#fileProgress::chunk {background:#ffbc74; border-radius:6px;}
QWidget#queueList {background:$board;}
QFrame#queueRow {background:$surface; border:1px solid $rule; border-radius:11px;}
QFrame#queueRow:hover {background:$hover; border-color:$outline;}
QFrame#queueRow[state="running"] {background:$selected; border-color:$outline;}
QFrame#queueRow:focus {border:1px solid $accent; background:$selected;}
QLabel#order {background:$board; border-radius:8px; padding:6px 5px;}
QFrame#queueRow QLabel#file {color:$ink;}
QLabel#queueHint {color:$muted; font-size:12px;}
QLabel#rowStatus, QLabel#order {color:$muted; font-size:13px;}
QFrame[state="running"] #rowStatus {color:$accent_ink; font-weight:600;}
QFrame[state="done"] #rowStatus {color:$positive;}
QFrame[state="error"] #rowStatus {color:$error;}
QPushButton#queueButton:checked {background:$selected; border-color:$outline; color:$accent_ink;}
QScrollArea {border:none;background:transparent;}
QScrollBar:vertical {background:transparent;width:10px;}
QScrollBar::handle:vertical {background:$scrollbar;border-radius:4px;min-height:20px;}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0;}
QScrollBar:horizontal {background:transparent;height:10px;}
QScrollBar::handle:horizontal {background:$scrollbar;border-radius:4px;min-width:20px;}
QScrollBar::add-line:horizontal,QScrollBar::sub-line:horizontal {width:0;}
QScrollBar::add-page, QScrollBar::sub-page {background:transparent;}
QToolTip {color:white; background:#302923; padding:6px; border:none;}
""")
