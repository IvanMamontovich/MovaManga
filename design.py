"""Icons and themes shared by the Windows application and its launcher."""
from string import Template

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap, QPainter, QIcon, QPalette, QColor
from PySide6.QtSvg import QSvgRenderer

LOGO = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">
 <rect x="1" y="1" width="62" height="62" rx="17" fill="#6546df"/>
 <path d="M12 18 Q12 13 18 13 H46 Q52 13 52 19 V39 Q52 45 46 45 H33 L22 54 L23 45 H18 Q12 45 12 39Z" fill="#fff"/>
 <path d="M21 36 L23 22 L31 31 L40 22 L42 36" stroke="#291d4b" stroke-width="4" fill="none" stroke-linejoin="round" stroke-linecap="round"/>
 <path d="M50 4L52.8 12L61 15L52.8 18L50 26L47.2 18L39 15L47.2 12Z" stroke="#6546df" stroke-width="1.5" fill="#dbff74"/>
</svg>"""
ART = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 300 180">
 <g stroke="#262337" stroke-width="3.6" stroke-linejoin="round" stroke-linecap="round">
 <g transform="rotate(-10 116 83)">
 <path d="M57 45H170V120H105L73 140L78 120H57Z" fill="#292638"/>
 <path d="M52 39H165V114H100L68 134L73 114H52Z" fill="#c6bcff"/>
 <path d="M86 58H133L117 77M108 68Q108 91 89 98" fill="none" stroke-width="7"/>
 </g>
 <g transform="rotate(8 190 96)">
 <path d="M225 138L244 161L210 148C166 155 130 133 130 102C130 77 156 56 193 56C235 56 258 77 258 102Q258 126 225 138Z" fill="#262337"/>
 <path d="M221 132L240 155L206 142C162 149 126 127 126 96C126 71 152 50 189 50C231 50 254 71 254 96Q254 120 221 132Z" fill="#fff"/>
 <path d="M170 118L188 74L192 74L209 118M177 104H203" stroke-width="8" fill="none"/>
 </g>
 <path d="M209 7L215 25L233 31L215 37L209 55L203 37L185 31L203 25Z" fill="#d9fb71"/>
 <path d="M115 123L119 135L131 139L119 143L115 155L111 143L99 139L111 135Z" fill="#ffb28e" stroke-width="2.8"/>
 <path d="M20 50L32 57M35 32L42 43M17 72L29 72M259 52L269 43M267 65L281 62" fill="none" stroke="#9183d6"/>
 </g>
</svg>"""

SYMBOLS = {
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


def icon(symbol, color="#3a374b"):
    content = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
               f'stroke="{color}" stroke-linecap="round" stroke-linejoin="round" '
               f'stroke-width="1.9">{SYMBOLS[symbol]}</svg>')
    return QIcon(svg(content, 22, 22))


LIGHT = dict(
    surface="#ffffff", board="#f3f3f8", canvas="#e9e9f1", hero="#fbfbfe", dash="#cfccdf",
    ink="#252335", field="#565268", muted="#68667b", icon="#403952", inactive="#868298",
    rule="#e5e5ee", base="#ffffff", border="#dcdce7", hover="#f5f3ff", pressed="#e2dbfe",
    accent="#7353e3", accent_ink="#5135c5", selected="#eee9ff", outline="#c4b8ff",
    positive="#1e7458", positive_bg="#e9f8f0", bar="#e6e5ee", scrollbar="#c9c7d7",
)
DARK = dict(
    surface="#1d1e28", board="#13141c", canvas="#101117", hero="#191a24", dash="#44455b",
    ink="#f2f1fa", field="#cac8dc", muted="#b2b1c8", icon="#dedaf5", inactive="#9390aa",
    rule="#333541", base="#262834", border="#424457", hover="#333347", pressed="#43405e",
    accent="#ab97ff", accent_ink="#dfd5ff", selected="#3b325e", outline="#8970e5",
    positive="#8ce5b7", positive_bg="#1e3c36", bar="#323342", scrollbar="#565970",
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
    p.setColor(QPalette.Highlight, QColor("#6546df"))
    p.setColor(QPalette.HighlightedText, QColor("white"))
    for role in (QPalette.Text, QPalette.WindowText, QPalette.ButtonText):
        p.setColor(QPalette.Disabled, role, QColor(colors["inactive"]))
    return p


STYLE = Template("""
QWidget {color:$ink; font:14px "Segoe UI"; selection-background-color:#704ee2;
         selection-color:white;}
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
QPushButton#primary {background:#6546df; color:white; border:1px solid #6546df;
    font:600 15px "Segoe UI"; padding:12px 19px; border-radius:11px;}
QPushButton#primary:hover {background:#5837d2;}
QPushButton#primary:pressed {background:#4530a1;}
QPushButton#primary:disabled {background:$bar; border-color:$bar; color:$inactive;}
QPushButton#plain {padding:6px; border:1px solid transparent; background:transparent;}
QPushButton#plain:hover {background:$hover;}
QPushButton#plain:focus {border-color:$accent;}
QPushButton#plain:checked, QPushButton#seg:checked {background:$selected; color:$accent_ink; border-color:$outline;}
QPushButton#seg {padding:8px 9px;}
QPushButton#seg[sourceLanguage] {padding:8px 3px; font-size:13px;}
QPushButton:disabled, QPlainTextEdit:disabled, QComboBox:disabled {color:$inactive;}
QComboBox, QSpinBox {padding:9px 10px; min-height:19px;}
QComboBox::drop-down {width:27px; border:none;}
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
QScrollArea {border:none;background:transparent;}
QScrollBar:vertical {background:transparent;width:10px;}
QScrollBar::handle:vertical {background:$scrollbar;border-radius:4px;min-height:20px;}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0;}
QScrollBar:horizontal {background:transparent;height:10px;}
QScrollBar::handle:horizontal {background:$scrollbar;border-radius:4px;min-width:20px;}
QScrollBar::add-line:horizontal,QScrollBar::sub-line:horizontal {width:0;}
QScrollBar::add-page, QScrollBar::sub-page {background:transparent;}
QToolTip {color:white; background:#2e2a41; padding:4px; border:none;}
""")
