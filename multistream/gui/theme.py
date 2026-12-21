"""Colours, stylesheet and small drawing helpers."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPalette, QPixmap
from PySide6.QtWidgets import QApplication

BG = "#0F1115"
CARD = "#171A21"
CARD_BORDER = "#262B36"
TEXT = "#E8EAF0"
MUTED = "#9AA3B2"
ACCENT = "#6D5EF8"
GREEN = "#22C55E"
AMBER = "#F59E0B"
RED = "#EF4444"
GREY = "#6B7280"
BLUE = "#3B82F6"

STATE_COLORS = {
    "live": GREEN,
    "connecting": BLUE,
    "retrying": AMBER,
    "error": RED,
    "waiting": GREY,
    "idle": GREY,
    "off": "#3F4553",
    "stopped": GREY,
}

STYLESHEET = f"""
QWidget {{ color: {TEXT}; font-size: 10pt; }}
QMainWindow, QDialog {{ background: {BG}; }}
QFrame#Card {{ background: {CARD}; border: 1px solid {CARD_BORDER}; border-radius: 12px; }}
QFrame#Row {{ background: #1C2029; border: 1px solid {CARD_BORDER}; border-radius: 10px; }}
QFrame#Row[off="true"] {{ background: #16191F; }}
QLabel#Title {{ font-size: 16pt; font-weight: 700; }}
QLabel#H2 {{ font-size: 11.5pt; font-weight: 650; }}
QLabel#Muted, QLabel[muted="true"] {{ color: {MUTED}; }}
QLabel#Warn {{ color: {AMBER}; }}
QLabel#Error {{ color: {RED}; }}
QLabel#Help {{ background: #141821; border: 1px solid {CARD_BORDER}; border-radius: 8px; padding: 8px; color: {MUTED}; }}
QLabel#Note {{ background: #241C0B; border: 1px solid #4A3A12; border-radius: 8px; padding: 8px; color: #F5D38A; }}
QLineEdit, QSpinBox, QComboBox, QPlainTextEdit {{
    background: #0B0D11; border: 1px solid #2D3340; border-radius: 7px; padding: 6px 8px;
    selection-background-color: {ACCENT};
}}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus {{ border: 1px solid {ACCENT}; }}
QLineEdit[readOnly="true"] {{ background: #12151B; color: #C9CEDA; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox QAbstractItemView {{ background: #12151B; border: 1px solid #2D3340; selection-background-color: {ACCENT}; }}
QPushButton, QToolButton {{
    background: #242936; border: 1px solid #323848; border-radius: 7px; padding: 6px 12px;
}}
QPushButton:hover, QToolButton:hover {{ background: #2C3242; }}
QPushButton:pressed, QToolButton:pressed {{ background: #1E2230; }}
QPushButton:disabled {{ color: #5B6372; }}
QPushButton#Primary {{ background: {ACCENT}; border: 1px solid {ACCENT}; color: white; font-weight: 600; }}
QPushButton#Primary:hover {{ background: #7C6EFF; }}
QPushButton#Danger {{ background: #3A1717; border: 1px solid #5B2121; color: #FCA5A5; }}
QPushButton#Relay {{ font-weight: 650; padding: 7px 14px; }}
QPushButton#Relay:checked {{ background: #13361F; border: 1px solid #1F7A3D; color: #86EFAC; }}
QPushButton#Relay:!checked {{ background: #3A2A0A; border: 1px solid #6B4E12; color: #FCD34D; }}
QToolButton#Icon {{ padding: 5px 8px; }}
QToolButton::menu-indicator {{ image: none; width: 0; }}
QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator {{ width: 18px; height: 18px; border-radius: 5px; border: 1px solid #4A5263; background: #0B0D11; }}
QCheckBox::indicator:hover {{ border: 1px solid {ACCENT}; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border: 1px solid {ACCENT}; image: url(@CHECK@); }}
QCheckBox::indicator:disabled {{ background: #1A1D24; border: 1px solid #2D3340; }}
QRadioButton {{ spacing: 8px; }}
QRadioButton::indicator {{ width: 16px; height: 16px; border-radius: 9px; border: 1px solid #4A5263; background: #0B0D11; }}
QRadioButton::indicator:hover {{ border: 1px solid {ACCENT}; }}
QRadioButton::indicator:checked {{ border: none; width: 18px; height: 18px; background: transparent; image: url(@RADIO@); }}
QGroupBox {{ border: 1px solid {CARD_BORDER}; border-radius: 10px; margin-top: 14px; padding: 10px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 12px; padding: 0 4px; color: {MUTED}; }}
QScrollArea {{ background: transparent; border: none; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QMenu {{ background: #1C2029; border: 1px solid #2D3340; padding: 4px; }}
QMenu::item {{ padding: 6px 18px; border-radius: 5px; }}
QMenu::item:selected {{ background: {ACCENT}; }}
QToolTip {{ background: #1C2029; color: {TEXT}; border: 1px solid #2D3340; padding: 4px; }}
"""


def apply_theme(app: QApplication) -> None:
    app.setStyle("Fusion")
    pal = QPalette()
    pal.setColor(QPalette.Window, QColor(BG))
    pal.setColor(QPalette.WindowText, QColor(TEXT))
    pal.setColor(QPalette.Base, QColor("#0B0D11"))
    pal.setColor(QPalette.AlternateBase, QColor(CARD))
    pal.setColor(QPalette.Text, QColor(TEXT))
    pal.setColor(QPalette.Button, QColor("#242936"))
    pal.setColor(QPalette.ButtonText, QColor(TEXT))
    pal.setColor(QPalette.Highlight, QColor(ACCENT))
    pal.setColor(QPalette.HighlightedText, QColor("white"))
    pal.setColor(QPalette.ToolTipBase, QColor("#1C2029"))
    pal.setColor(QPalette.ToolTipText, QColor(TEXT))
    pal.setColor(QPalette.PlaceholderText, QColor("#5F6878"))
    pal.setColor(QPalette.Link, QColor("#A5B4FC"))
    for role in (QPalette.Text, QPalette.ButtonText, QPalette.WindowText):
        pal.setColor(QPalette.Disabled, role, QColor("#5B6372"))
    app.setPalette(pal)
    from ..winproc import resource_dir
    check = (resource_dir() / "assets" / "check.svg").as_posix()
    radio = (resource_dir() / "assets" / "radio_on.svg").as_posix()
    app.setStyleSheet(STYLESHEET.replace("@CHECK@", check).replace("@RADIO@", radio))


def _text_color_for(bg: QColor) -> QColor:
    lum = 0.299 * bg.red() + 0.587 * bg.green() + 0.114 * bg.blue()
    return QColor("#0B0D11") if lum > 160 else QColor("white")


def badge_pixmap(color: str, letter: str, size: int = 36, dpr: float = 2.0) -> QPixmap:
    pm = QPixmap(int(size * dpr), int(size * dpr))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    bg = QColor(color)
    p.setBrush(bg)
    p.setPen(Qt.NoPen)
    p.drawRoundedRect(QRectF(0, 0, size, size), size * 0.28, size * 0.28)
    f = QFont()
    f.setBold(True)
    f.setPixelSize(int(size * 0.5))
    p.setFont(f)
    p.setPen(_text_color_for(bg))
    p.drawText(QRectF(0, 0, size, size), Qt.AlignCenter, letter[:1])
    p.end()
    return pm


def badge_icon(color: str, letter: str) -> QIcon:
    return QIcon(badge_pixmap(color, letter, 20))


def dot_pixmap(color: str, size: int = 10) -> QPixmap:
    dpr = 2.0
    pm = QPixmap(int(size * dpr), int(size * dpr))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor(color))
    p.setPen(Qt.NoPen)
    p.drawEllipse(QRectF(0, 0, size, size))
    p.end()
    return pm
