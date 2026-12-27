"""Xcode 风格深色主题：配色、字体、全局 QSS。"""
from __future__ import annotations

from PySide6.QtGui import QColor, QFont, QFontDatabase
from PySide6.QtWidgets import QApplication

C = {
    "bg": "#1B1B1F",
    "panel": "#212127",
    "nav": "#232329",
    "toolbar": "#2A2A31",
    "border": "#33333B",
    "text": "#E8E8EC",
    "dim": "#9A9AA6",
    "accent": "#0A84FF",
    "green": "#32D74B",
    "red": "#FF453A",
    "yellow": "#FFD60A",
    "purple": "#BF5AF2",
    "cyan": "#64D2FF",
    "orange": "#FF9F0A",
}

# Swift 语法配色（贴近 Xcode 默认暗色）
SYNTAX = {
    "keyword": "#FF7AB2",
    "type": "#5DD8FF",
    "string": "#FC6A5D",
    "number": "#D9C97C",
    "comment": "#6C7986",
    "attribute": "#FFA14F",
    "function": "#67B7A4",
    "property": "#B281EB",
    "plain": "#E8E8EC",
}


def mono_font(size: int = 13) -> QFont:
    fams = set(QFontDatabase.families())
    for name in ("JetBrains Mono", "SF Mono", "Menlo", "DejaVu Sans Mono", "Noto Sans Mono"):
        if name in fams:
            f = QFont(name, size)
            f.setStyleHint(QFont.Monospace)
            return f
    f = QFont("DejaVu Sans Mono", size)
    f.setStyleHint(QFont.Monospace)
    return f


def ui_font(size: int = 13) -> QFont:
    fams = set(QFontDatabase.families())
    for name in ("PingFang SC", "Noto Sans CJK SC", "Source Han Sans SC", "Noto Sans", "DejaVu Sans"):
        if name in fams:
            f = QFont(name, size)
            break
    else:
        f = QFont("", size)
    return f


def apply(app: QApplication) -> None:
    app.setFont(ui_font(13))
    app.setStyleSheet(f"""
QWidget {{ background: {C['bg']}; color: {C['text']}; }}
QMainWindow, QDialog {{ background: {C['bg']}; }}
QToolBar {{ background: {C['toolbar']}; border-bottom: 1px solid {C['border']}; spacing: 6px; padding: 4px 8px; }}
QToolButton {{ background: transparent; border: 1px solid transparent; border-radius: 5px; padding: 5px 10px; color: {C['text']}; }}
QToolButton:hover {{ background: #3A3A44; border-color: {C['border']}; }}
QToolButton:pressed {{ background: {C['accent']}; color: white; }}
QMenuBar {{ background: {C['toolbar']}; border-bottom: 1px solid {C['border']}; }}
QMenuBar::item {{ padding: 4px 10px; background: transparent; }}
QMenuBar::item:selected {{ background: #3A3A44; border-radius: 4px; }}
QMenu {{ background: {C['panel']}; border: 1px solid {C['border']}; padding: 4px; }}
QMenu::item {{ padding: 6px 24px 6px 18px; border-radius: 4px; }}
QMenu::item:selected {{ background: {C['accent']}; color: white; }}
QTreeWidget, QTreeView, QListWidget, QTableWidget, QPlainTextEdit, QTextEdit {{
    background: {C['nav']}; border: 1px solid {C['border']}; border-radius: 6px;
    selection-background-color: #2F4B6E; selection-color: {C['text']};
}}
QTreeWidget::item {{ padding: 3px 2px; }}
QTreeWidget::item:hover {{ background: #2C2C34; }}
QHeaderView::section {{ background: {C['toolbar']}; color: {C['dim']}; border: none; padding: 4px; }}
QTabWidget::pane {{ border: 1px solid {C['border']}; border-radius: 6px; top: -1px; }}
QTabBar::tab {{ background: {C['toolbar']}; color: {C['dim']}; padding: 6px 14px; border: 1px solid {C['border']};
                border-bottom: none; border-top-left-radius: 6px; border-top-right-radius: 6px; margin-right: 2px; }}
QTabBar::tab:selected {{ background: {C['bg']}; color: {C['text']}; border-bottom: 1px solid {C['bg']}; }}
QTabBar::tab:hover {{ color: {C['text']}; }}
QPushButton {{ background: #34343E; border: 1px solid {C['border']}; border-radius: 6px; padding: 6px 12px; }}
QPushButton:hover {{ background: #3E3E4A; }}
QPushButton:pressed {{ background: {C['accent']}; color: white; }}
QPushButton:disabled {{ color: #6A6A74; }}
QPushButton#primary {{ background: {C['accent']}; border-color: {C['accent']}; color: white; font-weight: 600; }}
QPushButton#primary:hover {{ background: #2A94FF; }}
QLineEdit, QComboBox, QSpinBox {{ background: #1A1A1E; border: 1px solid {C['border']}; border-radius: 6px; padding: 5px 8px; }}
QLineEdit:focus, QComboBox:focus {{ border-color: {C['accent']}; }}
QComboBox QAbstractItemView {{ background: {C['panel']}; selection-background-color: {C['accent']}; }}
QGroupBox {{ border: 1px solid {C['border']}; border-radius: 8px; margin-top: 14px; padding-top: 8px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 4px; color: {C['dim']}; }}
QSplitter::handle {{ background: {C['border']}; }}
QSplitter::handle:hover {{ background: {C['accent']}; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0; }}
QScrollBar::handle:vertical {{ background: #4A4A55; border-radius: 5px; min-height: 24px; }}
QScrollBar::handle:vertical:hover {{ background: #5E5E6B; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; }}
QScrollBar::handle:horizontal {{ background: #4A4A55; border-radius: 5px; min-width: 24px; }}
QStatusBar {{ background: {C['toolbar']}; border-top: 1px solid {C['border']}; color: {C['dim']}; }}
QStatusBar::item {{ border: none; }}
QLabel#h1 {{ font-size: 15px; font-weight: 600; }}
QLabel#dim {{ color: {C['dim']}; }}
QLabel#badge {{ background: {C['accent']}; color: white; border-radius: 9px; padding: 3px 10px; font-size: 12px; }}
QLabel#badgeRed {{ background: {C['red']}; color: white; border-radius: 9px; padding: 3px 10px; font-size: 12px; }}
QLabel#badgeGreen {{ background: #1F6B2E; color: {C['green']}; border-radius: 9px; padding: 3px 10px; font-size: 12px; }}
QCheckBox {{ spacing: 6px; }}
QPlainTextEdit#terminal {{ font-family: "DejaVu Sans Mono", monospace; background: #141417; }}
""")
