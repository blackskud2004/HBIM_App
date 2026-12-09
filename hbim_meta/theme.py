"""Giao diện HBIM Metadata: bảng màu, phông chữ và stylesheet dùng chung.

Tông màu lấy cảm hứng từ gỗ và sơn ta: nền giấy ấm, nhấn màu son (đỏ nâu), chữ nâu đậm.
Mọi màu đặt ở một chỗ để các phần khác (HTML trong QTextBrowser, đồ thị) dùng chung.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication, QWidget

# ── bảng màu ───────────────────────────────────────────────────────────────────────────────
BG = "#f5f2ec"          # nền cửa sổ (giấy ấm)
SURFACE = "#ffffff"     # nền thẻ, bảng
SURFACE_ALT = "#faf8f4"  # dòng xen kẽ
SUNKEN = "#efeae2"      # nền thanh tab, ô nhóm
BORDER = "#e2dbd0"
BORDER_STRONG = "#cfc5b6"
TEXT = "#2b2520"
MUTED = "#7b7166"
FAINT = "#b3a99c"
ACCENT = "#8b2e16"      # son
ACCENT_HOVER = "#a33a1e"
ACCENT_SOFT = "#f6e7df"  # nền chọn
ACCENT_SOFT_2 = "#efd6c9"
GOLD = "#b8892b"
OK = "#2e7d32"
WARN = "#b26a00"
BAD = "#c62828"
INFO = "#1f5f99"

ASSETS = (Path(__file__).resolve().parent / "ui_assets").as_posix()
FONT_FAMILY = "Segoe UI"
FONT_PT = 9.5


def qss() -> str:
    return f"""
* {{ outline: 0; }}
QMainWindow, QDialog {{ background: {BG}; }}
QWidget {{ color: {TEXT}; }}
QToolTip {{ background: {TEXT}; color: #fff; border: 0; padding: 5px 8px; border-radius: 4px; }}

/* ── thanh công cụ ── */
QToolBar#mainBar {{
    background: {SURFACE}; border: 0; border-bottom: 1px solid {BORDER};
    padding: 6px 10px; spacing: 4px;
}}
QToolBar#mainBar::separator {{ background: {BORDER}; width: 1px; margin: 6px 8px; }}
QLabel#brand {{ color: {ACCENT}; font-size: 12.5pt; font-weight: 700; padding: 0 6px 0 2px; }}
QLabel#brandSub {{ color: {MUTED}; font-size: 8.5pt; padding-right: 8px; }}
QToolBar QToolButton {{
    background: transparent; border: 1px solid transparent; border-radius: 6px;
    padding: 5px 10px; color: {TEXT};
}}
QToolBar QToolButton:hover {{ background: {SUNKEN}; border-color: {BORDER}; }}
QToolBar QToolButton:pressed, QToolBar QToolButton:checked {{ background: {ACCENT_SOFT}; border-color: {ACCENT_SOFT_2}; }}
QToolBar QToolButton::menu-indicator {{ image: none; width: 0; }}
QToolButton#primary {{
    background: {ACCENT}; color: #fff; font-weight: 600; border: 1px solid {ACCENT};
}}
QToolButton#primary:hover {{ background: {ACCENT_HOVER}; border-color: {ACCENT_HOVER}; }}
QLabel#userLabel {{ color: {MUTED}; padding-left: 4px; }}

/* ── ô nhập ── */
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QDateEdit, QPlainTextEdit, QTextEdit {{
    background: {SURFACE}; border: 1px solid {BORDER_STRONG}; border-radius: 6px;
    padding: 4px 8px; selection-background-color: {ACCENT_SOFT_2}; selection-color: {TEXT};
}}
QLineEdit:hover, QComboBox:hover {{ border-color: {FAINT}; }}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QDateEdit:focus,
QPlainTextEdit:focus, QTextEdit:focus {{ border: 1px solid {ACCENT}; }}
QLineEdit#search {{ border-radius: 15px; padding: 5px 14px; background: {SUNKEN}; border-color: {SUNKEN}; }}
QLineEdit#search:focus {{ background: {SURFACE}; border-color: {ACCENT}; }}
QComboBox {{ padding-right: 24px; }}
QComboBox::drop-down {{ subcontrol-origin: padding; subcontrol-position: center right; border: 0; width: 22px; }}
QComboBox::down-arrow {{ image: url({ASSETS}/chevron-down.svg); width: 11px; height: 11px; }}
QComboBox::down-arrow:on {{ image: url({ASSETS}/chevron-up.svg); }}
QAbstractSpinBox {{ padding-right: 20px; }}
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {{
    subcontrol-origin: border; width: 18px; border: 0; border-left: 1px solid {BORDER}; background: transparent;
}}
QAbstractSpinBox::up-button {{ subcontrol-position: top right; border-top-right-radius: 6px; }}
QAbstractSpinBox::down-button {{ subcontrol-position: bottom right; border-bottom-right-radius: 6px; }}
QAbstractSpinBox::up-button:hover, QAbstractSpinBox::down-button:hover {{ background: {SUNKEN}; }}
QAbstractSpinBox::up-arrow {{ image: url({ASSETS}/chevron-up.svg); width: 9px; height: 9px; }}
QAbstractSpinBox::down-arrow {{ image: url({ASSETS}/chevron-down.svg); width: 9px; height: 9px; }}
QDateEdit::drop-down {{ subcontrol-origin: padding; subcontrol-position: center right; border: 0; width: 20px; }}
QDateEdit::down-arrow {{ image: url({ASSETS}/chevron-down.svg); width: 11px; height: 11px; }}
QComboBox QAbstractItemView {{
    background: {SURFACE}; border: 1px solid {BORDER}; selection-background-color: {ACCENT_SOFT};
    selection-color: {TEXT}; padding: 4px;
}}

/* ── nút ── */
QPushButton {{
    background: {SURFACE}; border: 1px solid {BORDER_STRONG}; border-radius: 6px;
    padding: 5px 14px; min-height: 18px;
}}
QPushButton:hover {{ background: {SUNKEN}; border-color: {FAINT}; }}
QPushButton:pressed {{ background: {ACCENT_SOFT}; }}
QPushButton:disabled {{ color: {FAINT}; border-color: {BORDER}; }}
QPushButton[role="primary"] {{
    background: {ACCENT}; color: #fff; border-color: {ACCENT}; font-weight: 600;
}}
QPushButton[role="primary"]:hover {{ background: {ACCENT_HOVER}; border-color: {ACCENT_HOVER}; }}
QPushButton[role="danger"] {{ color: {BAD}; }}
QPushButton[role="danger"]:hover {{ background: #fbeaea; border-color: #e4b4b4; }}
QToolButton {{ border-radius: 6px; padding: 3px 6px; }}
QToolButton:hover {{ background: {SUNKEN}; }}
QToolButton#back {{ border: 1px solid {BORDER_STRONG}; background: {SURFACE}; padding: 4px 9px; }}

/* ── tab ── */
QTabWidget::pane {{ border: 1px solid {BORDER}; border-radius: 8px; background: {SURFACE}; top: -1px; }}
QTabWidget#mainTabs::pane, QTabWidget#sideTabs::pane {{ border-top-left-radius: 0; }}
QTabBar {{ qproperty-drawBase: 0; }}
QTabBar::tab {{
    background: transparent; color: {MUTED}; border: 0; border-bottom: 2px solid transparent;
    padding: 7px 14px; margin-right: 2px;
}}
QTabBar::tab:hover {{ color: {TEXT}; border-bottom-color: {BORDER_STRONG}; }}
QTabBar::tab:selected {{ color: {ACCENT}; border-bottom: 2px solid {ACCENT}; font-weight: 600; }}
QTabBar::scroller {{ width: 48px; }}
QTabBar QToolButton {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 4px; width: 22px; padding: 0; }}

/* ── cây, bảng ── */
QTreeView, QTreeWidget, QTableView, QTableWidget, QListView {{
    background: {SURFACE}; alternate-background-color: {SURFACE_ALT}; border: 0;
    selection-background-color: {ACCENT_SOFT}; selection-color: {TEXT};
    gridline-color: {BORDER};
}}
QTreeView::item {{ padding: 3px 2px; border: 0; }}
QTreeView::item:hover {{ background: {SURFACE_ALT}; }}
QTreeView::item:selected {{ background: {ACCENT_SOFT}; color: {TEXT}; }}
QTableView::item {{ padding: 2px 6px; }}
QTableView::item:selected {{ background: {ACCENT_SOFT}; color: {TEXT}; }}
QHeaderView {{ background: {SURFACE}; border: 0; }}
QHeaderView::section {{
    background: {SUNKEN}; color: {MUTED}; font-weight: 600; border: 0;
    border-right: 1px solid {BORDER}; border-bottom: 1px solid {BORDER_STRONG}; padding: 5px 8px;
}}
QHeaderView::section:hover {{ color: {TEXT}; }}
QTableCornerButton::section {{ background: {SUNKEN}; border: 0; }}

QTextBrowser {{ background: {SURFACE}; border: 0; }}

/* ── thanh cuộn mảnh ── */
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle {{ background: {BORDER_STRONG}; border-radius: 3px; min-height: 30px; min-width: 30px; }}
QScrollBar::handle:hover {{ background: {FAINT}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

QSplitter::handle {{ background: {BG}; }}
QSplitter::handle:horizontal {{ width: 8px; }}
QSplitter::handle:vertical {{ height: 8px; }}

/* ── menu ── */
QMenu {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 8px; padding: 5px; }}
QMenu::item {{ padding: 6px 26px 6px 14px; border-radius: 5px; }}
QMenu::item:selected {{ background: {ACCENT_SOFT}; color: {TEXT}; }}
QMenu::separator {{ height: 1px; background: {BORDER}; margin: 5px 8px; }}
QMenu::right-arrow {{ width: 8px; }}

QStatusBar {{ background: {SURFACE}; border-top: 1px solid {BORDER}; color: {MUTED}; }}
QStatusBar::item {{ border: 0; }}
QStatusBar QLabel {{ color: {MUTED}; padding: 0 8px; }}

QGroupBox {{ border: 1px solid {BORDER}; border-radius: 8px; margin-top: 14px; padding-top: 8px; background: {SURFACE}; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 4px; color: {ACCENT}; font-weight: 600; }}
QCheckBox::indicator, QRadioButton::indicator {{ width: 15px; height: 15px; }}
QProgressBar {{ background: {SUNKEN}; border: 0; border-radius: 4px; text-align: center; height: 8px; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 4px; }}
QLabel#muted {{ color: {MUTED}; }}
"""


# CSS mặc định cho tài liệu HTML trong QTextBrowser (Qt chỉ hỗ trợ một phần CSS).
DOC_CSS = f"""
body {{ color: {TEXT}; font-family: '{FONT_FAMILY}'; }}
a {{ color: {ACCENT}; text-decoration: none; }}
h1 {{ color: {TEXT}; font-size: 17pt; font-weight: 600; margin: 0; }}
h2 {{ color: {TEXT}; font-size: 14pt; font-weight: 600; margin: 2px 0 2px 0; }}
h3 {{ color: {ACCENT}; font-size: 10.5pt; font-weight: 600; margin: 16px 0 6px 0; }}
td, th {{ vertical-align: top; }}
th {{ color: {MUTED}; font-weight: 600; text-align: left; }}
.muted {{ color: {MUTED}; }}
.faint {{ color: {FAINT}; }}
"""


def apply_theme(app: QApplication) -> None:
    app.setStyle("Fusion")
    f = QFont(FONT_FAMILY)
    f.setPointSizeF(FONT_PT)
    f.setHintingPreference(QFont.PreferNoHinting)
    app.setFont(f)
    p = app.palette()
    for role, col in ((QPalette.Window, BG), (QPalette.Base, SURFACE), (QPalette.AlternateBase, SURFACE_ALT),
                      (QPalette.Text, TEXT), (QPalette.WindowText, TEXT), (QPalette.ButtonText, TEXT),
                      (QPalette.Button, SURFACE), (QPalette.Highlight, ACCENT_SOFT), (QPalette.HighlightedText, TEXT),
                      (QPalette.Link, ACCENT), (QPalette.PlaceholderText, FAINT), (QPalette.ToolTipBase, TEXT),
                      (QPalette.ToolTipText, "#ffffff")):
        p.setColor(role, QColor(col))
    app.setPalette(p)
    app.setStyleSheet(qss())


def set_role(w: QWidget, role: str) -> QWidget:
    """Đánh dấu nút chính (primary) hay nguy hiểm (danger) để stylesheet tô màu."""
    w.setProperty("role", role)
    w.style().unpolish(w)
    w.style().polish(w)
    return w


def pill(text: str, color: str, bg: str | None = None) -> str:
    """Nhãn nhỏ dạng viên thuốc cho HTML (QTextBrowser không có border-radius nên dùng nền nhạt)."""
    bg = bg or soft(color)
    return (f"<span style='background:{bg};color:{color};font-weight:600'>&nbsp;{text}&nbsp;</span>")


def soft(color: str, k: float = 0.86) -> str:
    """Pha màu với trắng để làm nền nhạt."""
    c = QColor(color)
    r, g, b = (int(x + (255 - x) * k) for x in (c.red(), c.green(), c.blue()))
    return f"#{r:02x}{g:02x}{b:02x}"


def score_color(s: float) -> str:
    return OK if s >= 85 else GOLD if s >= 60 else BAD
