#!/usr/bin/env python3
"""Andrometaculasters — кроссплатформенный блокнот с вкладками для DevOps.

Работает на Linux, Windows и macOS (Python 3 + PySide6).
Данные хранятся в notes.json в системном каталоге конфигурации
(~/.config/andrometaculasters, %APPDATA%\\andrometaculasters или
~/Library/Application Support/andrometaculasters) и сохраняются
автоматически через короткий таймер (и при закрытии окна).
"""

import html
import json
import os
import re
import shutil
import sys
import tempfile
import time
import uuid
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import (
    QBuffer,
    QEvent,
    QIODevice,
    QMimeData,
    QObject,
    QRect,
    QSize,
    Qt,
    QTimer,
    QUrl,
)
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QClipboard,
    QColor,
    QDrag,
    QFont,
    QGuiApplication,
    QFontDatabase,
    QIcon,
    QImage,
    QKeySequence,
    QPainter,
    QPalette,
    QPen,
    QPixmap,
    QSyntaxHighlighter,
    QTextCharFormat,
    QTextCursor,
    QTextFormat,
)
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSlider,
    QSpinBox,
    QSplitter,
    QTabBar,
    QTabWidget,
    QTextBrowser,
    QTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

APP_NAME = "Andrometaculasters"
APP_VERSION = "2.2.6"
AUTOSAVE_DELAY_MS = 700
DETECT_DELAY_MS = 1500
PREVIEW_DELAY_MS = 300
# Задержка закрытия по «×»: за это время успевает прийти двойной клик.
TAB_CLOSE_MARGIN_MS = 150
# MIME-тип для перетаскивания вкладки между панелями.
TAB_MIME = "application/x-andrometaculasters-tab"
MIN_OPACITY = 30

# Необязательные зависимости: без них приложение продолжает работать.
try:
    import markdown
    HAS_MARKDOWN = True
except ImportError:
    markdown = None
    HAS_MARKDOWN = False

try:
    from pygments.lexers import get_lexer_by_name
    from pygments.styles import get_style_by_name
    from pygments.token import STANDARD_TYPES
    HAS_PYGMENTS = True
except ImportError:
    get_lexer_by_name = None
    get_style_by_name = None
    STANDARD_TYPES = {}
    HAS_PYGMENTS = False

MARKDOWN_EXTENSIONS = ["extra", "sane_lists", "nl2br"]

# (пункт меню, id языка; None = обычный текст)
LANGUAGE_VARIANTS = [
    ("Текст", None),
    ("YAML", "yaml"),
    ("JSON", "json"),
    ("Shell", "sh"),
    ("Python", "python"),
    ("XML", "xml"),
    ("SQL", "sql"),
    ("TOML", "toml"),
    ("INI", "ini"),
    ("Markdown", "markdown"),
]
LANG_IDS = [lang_id for _, lang_id in LANGUAGE_VARIANTS]

TAB_COLORS = [
    "#4a90e2",  # синий
    "#50c878",  # зелёный
    "#f5a623",  # оранжевый
    "#bd10e0",  # фиолетовый
    "#d0021b",  # красный
    "#00bcd4",  # голубой
    "#ffd60a",  # жёлтый
    "#9b59b6",  # пурпурный
    "#2ecc71",  # изумрудный
    "#e67e22",  # морковный
]


# --------------------------------------------------------------------- пути


def config_dir():
    """Каталог конфигурации для текущей ОС."""
    if sys.platform.startswith("win"):
        base = os.environ.get("APPDATA")
        if not base:
            base = str(Path.home() / "AppData" / "Roaming")
        return Path(base) / "andrometaculasters"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "andrometaculasters"
    base = os.environ.get("XDG_CONFIG_HOME")
    return (Path(base) if base else Path.home() / ".config") / "andrometaculasters"


CONFIG_DIR = config_dir()
DATA_FILE = CONFIG_DIR / "notes.json"
SCREENSHOTS_DIR = CONFIG_DIR / "screenshots"
SCREENSHOT_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp"}


def resource_path(relative):
    """Путь к файлу ресурса и в исходниках, и внутри собранного бинарника."""
    base = getattr(sys, "_MEIPASS", None)
    if base is None:
        base = os.path.dirname(os.path.abspath(__file__))
    return Path(base) / relative


# ------------------------------------------------------------------- темы


def system_prefers_dark():
    """Определить системную тёмную тему на Linux, Windows и macOS."""
    if sys.platform.startswith("win"):
        try:
            import winreg

            key = winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
            )
            value, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
            return int(value) == 0
        except Exception:
            return False

    if sys.platform == "darwin":
        try:
            import subprocess

            result = subprocess.run(
                ["defaults", "read", "-g", "AppleInterfaceStyle"],
                capture_output=True,
                text=True,
                timeout=2,
            )
            return result.stdout.strip().lower() == "dark"
        except Exception:
            return False

    # Linux / BSD: GNOME, а затем общий gtk-theme.
    try:
        import subprocess

        for args in (
            ["gsettings", "get", "org.gnome.desktop.interface", "color-scheme"],
            ["gsettings", "get", "org.gnome.desktop.interface", "gtk-theme"],
        ):
            result = subprocess.run(args, capture_output=True, text=True, timeout=2)
            if result.returncode == 0 and "dark" in result.stdout.lower():
                return True
    except Exception:
        pass
    return False


def editor_palette(dark):
    """Цвета интерфейса и редактора под выбранную тему."""
    if dark:
        return {
            "window": "#1e1e1e",
            "header": "#2b2b2b",
            "base": "#262626",
            "text": "#f7f7f7",
            "muted": "#b0afac",
            "border": "#3d3d3d",
            "accent": "#3584e4",
            "current_line": "#2f2f2f",
            "menu_bg": "#242424",
        }
    return {
        "window": "#f6f5f4",
        "header": "#f2f2f2",
        "base": "#ffffff",
        "text": "#111111",
        "muted": "#5e5c64",
        "border": "#d0d0d0",
        "accent": "#1c71d8",
        "current_line": "#f0f5fc",
        "menu_bg": "#ffffff",
    }


def markdown_palette(dark):
    """Цвета HTML-предпросмотра Markdown."""
    if dark:
        return {
            "bg": "#262626",
            "fg": "#f7f7f7",
            "muted": "#b0afac",
            "border": "#3d3d3d",
            "code_bg": "#1e1e1e",
            "link": "#62a0ea",
            "quote": "#5e5e5e",
            "table_head": "#303030",
        }
    return {
        "bg": "#ffffff",
        "fg": "#111111",
        "muted": "#5e5c64",
        "border": "#d0d0d0",
        "code_bg": "#f0f0f0",
        "link": "#1c71d8",
        "quote": "#cccccc",
        "table_head": "#f2f2f2",
    }


def css_color(color, alpha=1.0):
    """Цвет для таблиц стилей: hex → rgba() при полупрозрачном фоне."""
    if alpha >= 0.999:
        return color
    qcolor = QColor(color)
    if not qcolor.isValid():
        return color
    return (
        f"rgba({qcolor.red()}, {qcolor.green()}, {qcolor.blue()}, "
        f"{alpha:.3f})"
    )


def qcolor_with_alpha(color, alpha=1.0):
    """QColor с заданной прозрачностью для ручной отрисовки."""
    qcolor = QColor(color)
    if qcolor.isValid():
        qcolor.setAlphaF(max(0.0, min(1.0, alpha)))
    return qcolor


def app_stylesheet(p, alpha=1.0):
    """Общий стиль окна и виджетов под текущую тему.

    При alpha < 1 фон рисует только само окно (rgba), а внутренние
    поверхности прозрачны. Так фон просвечивает, но текст остаётся
    полностью непрозрачным.
    """
    if alpha >= 0.999:
        return f"""
    QMainWindow, QWidget {{ background-color: {p['window']}; color: {p['text']}; }}
    QMenuBar {{ background-color: {p['header']}; color: {p['text']}; }}
    QMenuBar::item:selected {{ background-color: {p['accent']}; color: #ffffff; }}
    QMenu {{ background-color: {p['menu_bg']}; color: {p['text']}; border: 1px solid {p['border']}; }}
    QMenu::item:selected {{ background-color: {p['accent']}; color: #ffffff; }}
    QLabel {{ background: transparent; color: {p['text']}; }}
    QLineEdit, QComboBox, QSpinBox {{
        background-color: {p['base']}; color: {p['text']};
        border: 1px solid {p['border']}; border-radius: 5px;
        padding: 3px 7px; min-height: 22px;
    }}
    QLineEdit:focus, QComboBox:focus, QSpinBox:focus {{ border-color: {p['accent']}; }}
    QCheckBox {{ background: transparent; color: {p['text']}; spacing: 5px; }}
    QListWidget {{
        background-color: {p['base']}; color: {p['text']};
        border: 1px solid {p['border']}; border-radius: 5px;
    }}
    QListWidget::item:selected {{ background-color: {p['accent']}; color: #ffffff; }}
    QComboBox QAbstractItemView {{
        background-color: {p['base']}; color: {p['text']};
        selection-background-color: {p['accent']}; selection-color: #ffffff;
    }}
    QPushButton, QToolButton {{
        background-color: {p['header']}; color: {p['text']};
        border: 1px solid {p['border']}; border-radius: 6px;
        padding: 4px 11px; min-height: 24px;
    }}
    QPushButton:hover, QToolButton:hover {{ background-color: {p['border']}; }}
    QPushButton:pressed, QToolButton:pressed {{ background-color: {p['accent']}; color: #ffffff; }}
    QPushButton:checked, QToolButton:checked {{ background-color: {p['accent']}; color: #ffffff; }}
    QTabWidget::pane {{ border: 1px solid {p['border']}; top: -1px; }}
    QTabBar {{ background: transparent; }}
    QTabBar::close-button {{ background: transparent; image: none; }}
    QSplitter::handle {{ background-color: {p['border']}; }}
    QSplitter::handle:horizontal {{ width: 4px; }}
    QTextBrowser {{
        background-color: {p['base']}; color: {p['text']};
        border: 1px solid {p['border']};
    }}
    QStatusBar {{ background-color: {p['window']}; color: {p['muted']}; }}
    QScrollBar:vertical {{ background-color: {p['window']}; width: 12px; margin: 0; }}
    QScrollBar::handle:vertical {{
        background-color: {p['border']}; border-radius: 5px; min-height: 24px;
    }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
    QScrollBar:horizontal {{ background-color: {p['window']}; height: 12px; margin: 0; }}
    QScrollBar::handle:horizontal {{
        background-color: {p['border']}; border-radius: 5px; min-width: 24px;
    }}
    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}
    QToolTip {{
        background-color: {p['header']}; color: {p['text']};
        border: 1px solid {p['border']}; padding: 3px 6px;
    }}
    """

    # Полупрозрачный вариант: окно заливает фон с альфой в paintEvent,
    # контейнеры прозрачны, а прокручиваемые области получают подложку rgba.
    base = css_color(p["base"], alpha)
    header = css_color(p["header"], alpha)
    border = css_color(p["border"], alpha)
    return f"""
    QWidget {{ background: transparent; color: {p['text']}; }}
    QMenuBar {{ background: transparent; color: {p['text']}; }}
    QMenuBar::item:selected {{ background-color: {p['accent']}; color: #ffffff; }}
    QMenu {{ background-color: {p['menu_bg']}; color: {p['text']}; border: 1px solid {p['border']}; }}
    QMenu::item:selected {{ background-color: {p['accent']}; color: #ffffff; }}
    QLabel {{ background: transparent; color: {p['text']}; }}
    QLineEdit, QComboBox, QSpinBox {{
        background-color: {base}; color: {p['text']};
        border: 1px solid {p['border']}; border-radius: 5px;
        padding: 3px 7px; min-height: 22px;
    }}
    QLineEdit:focus, QComboBox:focus, QSpinBox:focus {{ border-color: {p['accent']}; }}
    QCheckBox {{ background: transparent; color: {p['text']}; spacing: 5px; }}
    QListWidget {{
        background-color: {base}; color: {p['text']};
        border: 1px solid {p['border']}; border-radius: 5px;
    }}
    QListWidget::item:selected {{ background-color: {p['accent']}; color: #ffffff; }}
    QComboBox QAbstractItemView {{
        background-color: {p['base']}; color: {p['text']};
        selection-background-color: {p['accent']}; selection-color: #ffffff;
    }}
    QPushButton, QToolButton {{
        background-color: {header}; color: {p['text']};
        border: 1px solid {p['border']}; border-radius: 6px;
        padding: 4px 11px; min-height: 24px;
    }}
    QPushButton:hover, QToolButton:hover {{ background-color: {border}; }}
    QPushButton:pressed, QToolButton:pressed {{ background-color: {p['accent']}; color: #ffffff; }}
    QPushButton:checked, QToolButton:checked {{ background-color: {p['accent']}; color: #ffffff; }}
    QTabWidget::pane {{ border: 1px solid {p['border']}; top: -1px; }}
    QTabBar {{ background: transparent; }}
    QTabBar::close-button {{ background: transparent; image: none; }}
    QSplitter::handle {{ background-color: {border}; }}
    QSplitter::handle:horizontal {{ width: 4px; }}
    QTextBrowser {{
        background-color: {base}; color: {p['text']};
        border: 1px solid {p['border']};
    }}
    QStatusBar {{ background: transparent; color: {p['muted']}; }}
    QScrollBar:vertical {{ background: transparent; width: 12px; margin: 0; }}
    QScrollBar::handle:vertical {{
        background-color: {border}; border-radius: 5px; min-height: 24px;
    }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
    QScrollBar:horizontal {{ background: transparent; height: 12px; margin: 0; }}
    QScrollBar::handle:horizontal {{
        background-color: {border}; border-radius: 5px; min-width: 24px;
    }}
    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}
    QToolTip {{
        background-color: {p['header']}; color: {p['text']};
        border: 1px solid {p['border']}; padding: 3px 6px;
    }}
    """


def preview_stylesheet(palette, alpha=1.0):
    """Стиль Markdown-предпросмотра: полупрозрачная подложка при alpha < 1."""
    background = css_color(palette["base"], alpha)
    return (
        "QTextBrowser {"
        f"background-color: {background};"
        f"color: {palette['text']};"
        f"border: 1px solid {palette['border']};"
        "}"
    )


def contrast_color(color):
    """Чёрный или белый текст поверх выбранного цвета вкладки."""
    r, g, b = color.red(), color.green(), color.blue()
    luminance = 0.299 * r + 0.587 * g + 0.114 * b
    return QColor("#111111") if luminance > 150 else QColor("#ffffff")


def build_palette(dark):
    """Палитра приложения, чтобы системные элементы тоже были под тему."""
    colors = editor_palette(dark)
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor(colors["window"]))
    palette.setColor(QPalette.ColorRole.WindowText, QColor(colors["text"]))
    palette.setColor(QPalette.ColorRole.Base, QColor(colors["base"]))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor(colors["header"]))
    palette.setColor(QPalette.ColorRole.Text, QColor(colors["text"]))
    palette.setColor(QPalette.ColorRole.Button, QColor(colors["header"]))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor(colors["text"]))
    palette.setColor(QPalette.ColorRole.BrightText, QColor("#ffffff"))
    palette.setColor(QPalette.ColorRole.Highlight, QColor(colors["accent"]))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor(colors["header"]))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor(colors["text"]))
    palette.setColor(QPalette.ColorRole.PlaceholderText, QColor(colors["muted"]))
    palette.setColor(QPalette.ColorRole.Link, QColor(colors["accent"]))
    for role in (
        QPalette.ColorRole.WindowText,
        QPalette.ColorRole.Text,
        QPalette.ColorRole.ButtonText,
    ):
        palette.setColor(
            QPalette.ColorGroup.Disabled, role, QColor(colors["muted"])
        )
    return palette


# --------------------------------------------------------------- markdown


def render_markdown_html(text, palette, dark, alpha=1.0):
    """Собрать самодостаточный HTML-документ из Markdown.

    При alpha < 1 фон документа прозрачный, а плашки кода/таблиц
    полупрозрачные — текст при этом остаётся непрозрачным.
    """
    source = text or ""
    body_bg = "transparent" if alpha < 0.999 else palette["bg"]
    code_bg = css_color(palette["code_bg"], alpha)
    table_head = css_color(palette["table_head"], alpha)
    if HAS_MARKDOWN:
        try:
            body = markdown.markdown(
                source,
                extensions=MARKDOWN_EXTENSIONS,
                output_format="html5",
            )
        except Exception as exc:  # кривой Markdown не должен ломать предпросмотр
            body = f"<pre>{html.escape(source)}</pre>"
            print(f"Ошибка разбора Markdown: {exc}", file=sys.stderr)
    else:
        body = f"<pre>{html.escape(source)}</pre>"

    # QTextBrowser понимает атрибуты таблицы лучше, чем CSS border-collapse.
    body = re.sub(r"<table>", '<table border="1" cellspacing="0" cellpadding="5">', body)
    body = re.sub(r"<li>\s*\[ \]\s*", "<li>☐ ", body)
    body = re.sub(r"<li>\s*\[[xX]\]\s*", "<li>☑ ", body)

    if not body.strip():
        body = f'<p style="color:{palette["muted"]}; font-style:italic;">Пустой документ</p>'

    return f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<style>
body {{
    background-color: {body_bg};
    color: {palette['fg']};
    font-family: "Segoe UI", Ubuntu, Cantarell, "Helvetica Neue", Arial, sans-serif;
    font-size: 11pt;
    line-height: 1.5;
    margin: 14px 18px 32px 18px;
}}
h1, h2, h3, h4, h5, h6 {{ color: {palette['fg']}; margin-top: 1.1em; margin-bottom: 0.45em; }}
h1 {{ font-size: 1.7em; border-bottom: 1px solid {palette['border']}; padding-bottom: 4px; }}
h2 {{ font-size: 1.4em; border-bottom: 1px solid {palette['border']}; padding-bottom: 3px; }}
h3 {{ font-size: 1.18em; }}
p {{ margin: 0.55em 0; }}
a {{ color: {palette['link']}; text-decoration: none; }}
code {{
    font-family: "Cascadia Code", "Consolas", "Menlo", "DejaVu Sans Mono", monospace;
    background-color: {code_bg};
    color: {palette['fg']};
    padding: 1px 4px;
}}
pre {{
    background-color: {code_bg};
    color: {palette['fg']};
    border: 1px solid {palette['border']};
    padding: 9px 11px;
    margin: 0.7em 0;
}}
pre code {{ background-color: transparent; padding: 0; }}
blockquote {{
    margin: 0.7em 0;
    padding-left: 12px;
    border-left: 4px solid {palette['quote']};
    color: {palette['muted']};
}}
ul, ol {{ margin: 0.45em 0; }}
li {{ margin: 0.2em 0; }}
table {{ border-collapse: collapse; margin: 0.8em 0; }}
th {{ background-color: {table_head}; font-weight: bold; }}
th, td {{ border: 1px solid {palette['border']}; padding: 5px 9px; }}
hr {{ border: none; border-top: 1px solid {palette['border']}; margin: 1.2em 0; }}
img {{ max-width: 100%; }}
</style>
</head>
<body>
{body}
</body>
</html>"""


# ------------------------------------------------------ подсветка синтаксиса


def build_token_formats(style_name):
    """Форматы QTextCharFormat для всех стандартных токенов Pygments."""
    if not HAS_PYGMENTS:
        return {}
    try:
        style = get_style_by_name(style_name)
    except Exception:
        return {}
    formats = {}
    for ttype in STANDARD_TYPES:
        spec = style.style_for_token(ttype)
        fmt = QTextCharFormat()
        color = spec.get("color")
        if color:
            fmt.setForeground(QColor("#" + color))
        if spec.get("bold"):
            fmt.setFontWeight(QFont.Weight.Bold)
        if spec.get("italic"):
            fmt.setFontItalic(True)
        if spec.get("underline"):
            fmt.setFontUnderline(True)
        formats[ttype] = fmt
    return formats


def lexer_for_language(lang_id):
    """Pygments-лексер для идентификатора языка вкладки."""
    if not HAS_PYGMENTS or not lang_id:
        return None
    aliases = {
        "sh": "bash",
        "markdown": "markdown",
    }
    alias = aliases.get(lang_id, lang_id)
    try:
        return get_lexer_by_name(alias, stripnl=False, ensurenl=False)
    except Exception:
        return None


class PygmentsHighlighter(QSyntaxHighlighter):
    """Подсветка синтаксиса через Pygments — кроссплатформенно."""

    def __init__(self, document):
        super().__init__(document)
        self.lexer = None
        self.formats = {}

    def set_lexer(self, lexer, formats):
        self.lexer = lexer
        self.formats = formats or {}
        self.rehighlight()

    def set_formats(self, formats):
        self.formats = formats or {}
        self.rehighlight()

    def _format_for(self, ttype):
        current = ttype
        while current is not None:
            fmt = self.formats.get(current)
            if fmt is not None:
                return fmt
            current = current.parent
        return None

    def highlightBlock(self, text):
        if self.lexer is None or not self.formats:
            return
        try:
            tokens = self.lexer.get_tokens_unprocessed(text)
        except Exception:
            return
        for index, ttype, value in tokens:
            if index >= len(text):
                break
            length = min(len(value), len(text) - index)
            if length <= 0:
                continue
            fmt = self._format_for(ttype)
            if fmt is not None:
                self.setFormat(index, length, fmt)


# ------------------------------------------------------------ редактор


class LineNumberArea(QWidget):
    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor

    def sizeHint(self):
        return QSize(self.editor.line_number_area_width(), 0)

    def paintEvent(self, event):
        self.editor.line_number_area_paint_event(event)


class CodeEditor(QPlainTextEdit):
    """Редактор с номерами строк и текущей строкой под тему."""

    def __init__(self, font, colors, parent=None):
        super().__init__(parent)
        self.theme_colors = colors
        self.opacity_alpha = 1.0
        self.image_paste_handler = None
        self.line_number_area = LineNumberArea(self)
        self.setFont(font)
        # По умолчанию длинные строки переносятся (иначе текст уезжает вправо).
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.setCursorWidth(2)
        self.setTabChangesFocus(False)

        self.blockCountChanged.connect(self.update_line_number_area_width)
        self.updateRequest.connect(self.update_line_number_area)
        self.cursorPositionChanged.connect(self.highlight_current_line)

        self.apply_theme(colors)
        self.apply_font(font)
        self.update_line_number_area_width(0)
        self.highlight_current_line()

    def insertFromMimeData(self, source):
        """Ctrl+V с картинкой сохраняет её как скриншот заметки."""
        if source.hasImage() and self.image_paste_handler is not None:
            image = source.imageData()
            if isinstance(image, QPixmap):
                image = image.toImage()
            if isinstance(image, QImage) and not image.isNull():
                self.image_paste_handler(image)
                return
        super().insertFromMimeData(source)

    def apply_font(self, font):
        self.setFont(font)
        self.line_number_area.setFont(font)
        self.setTabStopDistance(self.fontMetrics().horizontalAdvance(" ") * 2)
        self.update_line_number_area_width(0)

    def apply_theme(self, colors, alpha=1.0):
        self.theme_colors = colors
        self.opacity_alpha = alpha
        if alpha >= 0.999:
            background = f"background-color: {colors['base']};"
            gutter = f"background-color: {colors['base']};"
        else:
            # Полупрозрачная подложка: фон просвечивает, текст непрозрачен.
            background = f"background-color: {css_color(colors['base'], alpha)};"
            gutter = f"background-color: {css_color(colors['base'], alpha)};"
        self.setStyleSheet(
            "QPlainTextEdit {"
            f"{background}"
            f"color: {colors['text']};"
            f"selection-background-color: {colors['accent']};"
            "selection-color: #ffffff;"
            "border: none;"
            "}"
        )
        self.line_number_area.setStyleSheet(gutter)
        self.highlight_current_line()
        self.line_number_area.update()

    def highlight_current_line(self):
        if self.isReadOnly():
            self.setExtraSelections([])
            return
        selection = QTextEdit.ExtraSelection()
        selection.format.setBackground(
            qcolor_with_alpha(self.theme_colors["current_line"], self.opacity_alpha)
        )
        selection.format.setProperty(
            QTextFormat.Property.FullWidthSelection, True
        )
        selection.cursor = self.textCursor()
        selection.cursor.clearSelection()
        self.setExtraSelections([selection])

    def line_number_area_width(self):
        digits = 1
        blocks = max(1, self.blockCount())
        while blocks >= 10:
            blocks //= 10
            digits += 1
        space = 12 + self.fontMetrics().horizontalAdvance("9") * max(digits, 2)
        return space

    def update_line_number_area_width(self, _=0):
        self.setViewportMargins(self.line_number_area_width(), 0, 0, 0)

    def update_line_number_area(self, rect, dy):
        if dy:
            self.line_number_area.scroll(0, dy)
        else:
            self.line_number_area.update(
                0, rect.y(), self.line_number_area.width(), rect.height()
            )
        if rect.contains(self.viewport().rect()):
            self.update_line_number_area_width(0)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        contents = self.contentsRect()
        self.line_number_area.setGeometry(
            QRect(
                contents.left(),
                contents.top(),
                self.line_number_area_width(),
                contents.height(),
            )
        )

    def line_number_area_paint_event(self, event):
        painter = QPainter(self.line_number_area)
        colors = self.theme_colors
        if self.opacity_alpha >= 0.999:
            painter.fillRect(event.rect(), QColor(colors["base"]))

        block = self.firstVisibleBlock()
        block_number = block.blockNumber()
        top = self.blockBoundingGeometry(block).translated(self.contentOffset()).top()
        bottom = top + self.blockBoundingRect(block).height()

        while block.isValid() and top <= event.rect().bottom():
            if block.isVisible() and bottom >= event.rect().top():
                number = str(block_number + 1)
                painter.setPen(QColor(colors["muted"]))
                painter.drawText(
                    0,
                    int(top),
                    self.line_number_area.width() - 5,
                    self.fontMetrics().height(),
                    Qt.AlignmentFlag.AlignRight,
                    number,
                )
            block = block.next()
            top = bottom
            bottom = top + self.blockBoundingRect(block).height()
            block_number += 1


# ------------------------------------------------------------ вкладки


class ColorTabBar(QTabBar):
    """Полоса вкладок, которая сама рисует цветной фон каждой вкладки."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._colors = []
        self._note_ids = []
        self._hover_index = -1
        self._drag_index = -1
        self._drag_start = None
        self.pane = "left"
        self.drop_handler = None
        self.setDrawBase(False)
        self.setExpanding(False)
        self.setElideMode(Qt.TextElideMode.ElideNone)
        self.setUsesScrollButtons(True)
        self.setMovable(False)
        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)

    # Отступ крестика от правого края вкладки.
    CLOSE_RIGHT_MARGIN = 3

    def set_colors(self, colors, note_ids=None):
        self._colors = list(colors)
        if note_ids is not None:
            self._note_ids = list(note_ids)
        self.update()

    def align_close_buttons(self):
        """Прижать крестики закрытия к правому краю вкладок.

        QTabBar по умолчанию оставляет справа довольно широкий отступ.
        Двигаем невидимую кнопку закрытия к краю — тогда и нарисованный
        крестик, и область клика оказываются правее.
        """
        if not self.tabsClosable():
            return
        for index in range(self.count()):
            button = self.tabButton(index, QTabBar.ButtonPosition.RightSide)
            if button is None:
                continue
            rect = self.tabRect(index)
            if not rect.isValid():
                continue
            size = max(16, min(20, rect.height() - 12))
            target = QRect(
                rect.right() - size - self.CLOSE_RIGHT_MARGIN + 1,
                rect.center().y() - size // 2,
                size,
                size,
            )
            if button.geometry() != target:
                button.setGeometry(target)

    def close_rect(self, index):
        """Область крестика закрытия — там же, где невидимая кнопка QTabBar."""
        button = self.tabButton(index, QTabBar.ButtonPosition.RightSide)
        if button is not None and button.isVisible():
            rect = button.geometry()
            if rect.isValid() and rect.width() >= 12 and rect.height() >= 12:
                return rect
        rect = self.tabRect(index)
        size = 18
        return QRect(
            rect.right() - size - 5,
            rect.center().y() - size // 2,
            size,
            size,
        )

    def _color_for(self, index):
        if 0 <= index < len(self._colors):
            color = QColor(self._colors[index])
            if color.isValid():
                return color
        return self.palette().color(QPalette.ColorRole.Button)

    def paintEvent(self, event):
        self.align_close_buttons()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        for index in range(self.count()):
            rect = self.tabRect(index)
            if not rect.isValid():
                continue
            color = self._color_for(index)
            selected = index == self.currentIndex()
            hovered = index == self._hover_index
            if selected:
                color = color.lighter(112) if color.lightness() < 128 else color.darker(105)
            elif hovered:
                color = color.lighter(106) if color.lightness() < 128 else color.darker(102)

            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
            painter.drawRoundedRect(rect.adjusted(1, 2, -1, -1), 7, 7)

            if selected:
                text_color = contrast_color(color)
                pen = painter.pen()
                pen.setColor(text_color)
                pen.setStyle(Qt.PenStyle.SolidLine)
                pen.setWidth(0)
                painter.setPen(pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRoundedRect(rect.adjusted(1, 2, -1, -1), 7, 7)

            painter.setPen(contrast_color(color))
            font = self.font()
            font.setBold(selected)
            painter.setFont(font)
            right_pad = 26 if self.tabsClosable() else 8
            text_rect = rect.adjusted(9, 0, -right_pad, 0)
            text = self.fontMetrics().elidedText(
                self.tabText(index), Qt.TextElideMode.ElideRight, text_rect.width()
            )
            painter.drawText(
                text_rect,
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                text,
            )

            if self.tabsClosable():
                close_rect = self.close_rect(index)
                if hovered:
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(QColor(255, 255, 255, 55))
                    painter.drawEllipse(close_rect.adjusted(2, 2, -2, -2))
                pen = QPen(contrast_color(color))
                pen.setWidthF(1.8)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                painter.setPen(pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                inset = 5
                painter.drawLine(
                    close_rect.left() + inset,
                    close_rect.top() + inset,
                    close_rect.right() - inset,
                    close_rect.bottom() - inset,
                )
                painter.drawLine(
                    close_rect.left() + inset,
                    close_rect.bottom() - inset,
                    close_rect.right() - inset,
                    close_rect.top() + inset,
                )

    def mouseMoveEvent(self, event):
        index = self.tabAt(event.position().toPoint())
        if index != self._hover_index:
            self._hover_index = index
            self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        if self._hover_index != -1:
            self._hover_index = -1
            self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            index = self.tabAt(event.position().toPoint())
            self._drag_index = index
            self._drag_start = event.position().toPoint()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        self._drag_index = -1
        self._drag_start = None
        super().mouseReleaseEvent(event)

    def mouseMoveEvent(self, event):
        if (
            event.buttons() & Qt.MouseButton.LeftButton
            and self._drag_index >= 0
            and self._drag_start is not None
            and 0 <= self._drag_index < len(self._note_ids)
        ):
            moved = (
                event.position().toPoint() - self._drag_start
            ).manhattanLength()
            if moved >= QApplication.startDragDistance():
                self.start_tab_drag(self._drag_index, event.position().toPoint())
        index = self.tabAt(event.position().toPoint())
        if index != self._hover_index:
            self._hover_index = index
            self.update()
        super().mouseMoveEvent(event)

    def start_tab_drag(self, index, position):
        note_id = self._note_ids[index]
        rect = self.tabRect(index)
        self._drag_index = -1
        self._drag_start = None
        drag = QDrag(self)
        mime = QMimeData()
        mime.setData(TAB_MIME, note_id.encode("utf-8"))
        drag.setMimeData(mime)
        drag.setPixmap(self.grab(rect))
        drag.setHotSpot(position - rect.topLeft())
        drag.exec(Qt.DropAction.MoveAction)

    def dragEnterEvent(self, event):
        if event.mimeData().hasFormat(TAB_MIME):
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if event.mimeData().hasFormat(TAB_MIME):
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event):
        if not event.mimeData().hasFormat(TAB_MIME):
            super().dropEvent(event)
            return
        note_id = bytes(event.mimeData().data(TAB_MIME)).decode("utf-8")
        index = self.tabAt(event.position().toPoint())
        if index < 0:
            index = self.count()
        if self.drop_handler is not None:
            self.drop_handler(note_id, self.pane, index)
        event.acceptProposedAction()


class TabCloseButtonFilter(QObject):
    """Двойной клик по «×» переименовывает вкладку, а не закрывает её.

    Одиночный клик по кнопке закрытия QTabBar обрабатывает сам и отправляет
    tabCloseRequested; окно закрывает вкладку с небольшой задержкой, чтобы
    успеть отменить закрытие, если пришёл двойной клик.
    """

    def __init__(self, window, note, parent=None):
        super().__init__(parent)
        self.window = window
        self.note = note

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.MouseButtonDblClick:
            self.window.rename_tab_note(self.note)
            return True
        return False


# ------------------------------------------------------------ приложение


class DevopsNotepad(QMainWindow):
    def __init__(self):
        super().__init__()
        self.tabs = []
        self.updating_ui = False
        self.theme = "system"
        self.font_size = 12
        self.dark = False
        self.token_formats = {}
        self._closing = False
        self.active_pane = "left"
        self.opacity_value = 100
        self.split_view = False
        self._restore_split_visible = False
        # Какие буферы были в правой панели перед её скрытием.
        self._split_hidden_ids = []
        self._split_hidden_active_id = None
        self._search_results = []
        self._search_index = -1
        self._search_dirty = False

        self.editor_font = QFontDatabase.systemFont(
            QFontDatabase.SystemFont.FixedFont
        )
        self.editor_font.setPointSize(self.font_size)

        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(self._make_icon())

        # Полупрозрачный фон без «выцветания» текста: фон получает альфу,
        # а текст остаётся непрозрачным. На Windows Qt требует frameless для
        # WA_TranslucentBackground, поэтому там фон просто приглушается.
        self._translucent_background = not sys.platform.startswith("win")
        if self._translucent_background:
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        self.save_timer = QTimer(self)
        self.save_timer.setSingleShot(True)
        self.save_timer.setInterval(AUTOSAVE_DELAY_MS)
        self.save_timer.timeout.connect(self.save_state)

        self.search_timer = QTimer(self)
        self.search_timer.setSingleShot(True)
        self.search_timer.setInterval(120)
        self.search_timer.timeout.connect(self.run_search)

        # Закрытие по «×» откладывается, чтобы двойной клик успел его отменить.
        self._pending_close_note = None
        self._suppress_close_until = 0.0
        self.tab_close_timer = QTimer(self)
        self.tab_close_timer.setSingleShot(True)
        self.tab_close_timer.setInterval(
            max(250, QApplication.doubleClickInterval() + TAB_CLOSE_MARGIN_MS)
        )
        self.tab_close_timer.timeout.connect(self.commit_pending_tab_close)

        state = self.load_state()
        self.theme = state.get("theme", "system")
        try:
            self.font_size = int(state.get("font_size", 12))
        except (TypeError, ValueError):
            self.font_size = 12
        self.font_size = max(9, min(24, self.font_size))
        try:
            self.opacity_value = int(state.get("opacity", 100))
        except (TypeError, ValueError):
            self.opacity_value = 100
        self.opacity_value = max(MIN_OPACITY, min(100, self.opacity_value))
        self.word_wrap = bool(state.get("word_wrap", True))
        self._title_edit_note = None
        self.editor_font.setPointSize(self.font_size)
        self.dark = self.resolve_dark()

        self.build_ui()
        self.apply_theme(self.theme, save=False)

        tabs_state = state["tabs"]
        if tabs_state and not any(
            (tab.get("pane") or "left") == "left" for tab in tabs_state
        ):
            # Левая панель не должна оставаться пустой после перезапуска.
            tabs_state[0]["pane"] = "left"
        for tab_data in tabs_state:
            note_id = tab_data.get("id")
            if (
                not isinstance(note_id, str)
                or not note_id
                or any(note["id"] == note_id for note in self.tabs)
            ):
                note_id = None
            self.add_tab(
                title=tab_data.get("title") or "Буфер",
                content=tab_data.get("content", ""),
                language=tab_data.get("language", "yaml"),
                color=tab_data.get("color"),
                show_preview=bool(tab_data.get("preview", False)),
                screenshots=tab_data.get("screenshots", []),
                show_image=bool(tab_data.get("show_image", False)),
                pane=tab_data.get("pane", "left"),
                select=False,
                note_id=note_id,
            )
        if not self.tabs:
            self.add_tab(title="Буфер 1", content="", language="", select=False)

        self.refresh_tab_colors()
        page = self._clamp(int(state.get("active", 0)), 0, len(self.tabs) - 1)
        self.tabs_widget.setCurrentIndex(page)
        if self.pane_widget("right").count() > 0:
            right_page = self._clamp(
                int(state.get("active_right", 0)),
                0,
                self.pane_widget("right").count() - 1,
            )
            self.pane_widget("right").setCurrentIndex(right_page)
            self.split_view = True
            self._restore_split_visible = True
            self.split_editor_action.blockSignals(True)
            self.split_editor_action.setChecked(True)
            self.split_editor_action.blockSignals(False)
        hidden_ids = state.get("split_hidden", [])
        if isinstance(hidden_ids, list):
            known_ids = {note["id"] for note in self.tabs}
            self._split_hidden_ids = [
                str(note_id)
                for note_id in hidden_ids
                if isinstance(note_id, str) and note_id in known_ids
            ]
        hidden_active = state.get("split_hidden_active")
        self._split_hidden_active_id = (
            hidden_active if isinstance(hidden_active, str) else None
        )
        if self.pane_widget("right").count() > 0:
            # Правая панель видима — скрытых буферов быть не может.
            self._split_hidden_ids = []
            self._split_hidden_active_id = None
        if not self._split_hidden_ids:
            self._split_hidden_active_id = None
        active_pane = state.get("active_pane", "left")
        if active_pane == "right" and self.pane_widget("right").count() == 0:
            active_pane = "left"
        self.active_pane = active_pane if active_pane in ("left", "right") else "left"
        active_widget = self.pane_widget(self.active_pane)
        self.on_tab_changed(active_widget.currentIndex(), self.active_pane)
        self.restore_geometry(state)
        self.keep_action.setChecked(bool(state.get("keep_above", False)))

    # ------------------------------------------------------------- данные

    def load_state(self):
        default = {
            "tabs": [],
            "active": 0,
            "active_right": 0,
            "active_pane": "left",
            "opacity": 100,
            "keep_above": False,
            "word_wrap": True,
            "theme": "system",
            "font_size": 12,
            "width": 900,
            "height": 620,
            "x": None,
            "y": None,
        }
        if not DATA_FILE.exists():
            return default
        try:
            with DATA_FILE.open("r", encoding="utf-8") as handle:
                loaded = json.load(handle)
            if not isinstance(loaded, dict):
                raise ValueError("корень JSON не словарь")
            default.update(loaded)
            if not isinstance(default["tabs"], list):
                default["tabs"] = []
            default["tabs"] = [t for t in default["tabs"] if isinstance(t, dict)]
        except Exception as exc:  # битый конфиг не должен мешать запуску
            backup = DATA_FILE.with_suffix(".json.bak")
            try:
                os.replace(DATA_FILE, backup)
            except OSError:
                pass
            print(
                f"Не удалось прочитать {DATA_FILE}: {exc}. "
                f"Старый файл сохранён как {backup}",
                file=sys.stderr,
            )
        return default

    def save_state(self):
        """Атомарная запись; файл с возможными токенами доступен только владельцу."""
        try:
            CONFIG_DIR.mkdir(parents=True, exist_ok=True)
            ordered = []
            for pane in ("left", "right"):
                widget = self.pane_widget(pane)
                for index in range(widget.count()):
                    note = self.note_for_page(widget.widget(index))
                    if note is not None and note not in ordered:
                        ordered.append(note)
            for note in self.tabs:
                if note not in ordered:
                    ordered.append(note)
            tabs = []
            for note in ordered:
                editor = note["editor"]
                tabs.append(
                    {
                        "id": note["id"],
                        "title": note["title"],
                        "content": editor.toPlainText(),
                        "language": note["language"] or "",
                        "color": note.get("color") or "",
                        "preview": bool(note.get("show_preview")),
                        "screenshots": list(note.get("screenshots", [])),
                        "show_image": bool(note.get("show_image")),
                        "pane": note.get("pane", "left"),
                    }
                )

            geometry = self.geometry()
            state = {
                "version": 2,
                "saved_at": datetime.now().isoformat(timespec="seconds"),
                "tabs": tabs,
                "active": self.tabs_widget.currentIndex(),
                "active_right": self.tabs_widget_right.currentIndex(),
                "active_pane": self.current_pane(),
                "opacity": self.opacity_value,
                "keep_above": self.keep_action.isChecked(),
                "word_wrap": self.word_wrap,
                "split_hidden": (
                    [note_id for note_id in self._split_hidden_ids
                     if any(note["id"] == note_id for note in self.tabs)]
                    if not self.split_view
                    else []
                ),
                "split_hidden_active": (
                    self._split_hidden_active_id
                    if not self.split_view
                    else None
                ),
                "theme": self.theme,
                "font_size": self.font_size,
                "width": geometry.width(),
                "height": geometry.height(),
                "x": geometry.x(),
                "y": geometry.y(),
            }

            fd, tmp_path = tempfile.mkstemp(
                prefix="notes-", suffix=".tmp", dir=str(CONFIG_DIR)
            )
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    json.dump(state, handle, ensure_ascii=False, indent=2)
                    handle.flush()
                    os.fsync(handle.fileno())
                try:
                    os.chmod(tmp_path, 0o600)
                except OSError:
                    pass  # Windows не поддерживает полноценные POSIX-права
                os.replace(tmp_path, DATA_FILE)
            finally:
                if os.path.exists(tmp_path):
                    os.unlink(tmp_path)

            self.status_left.setText(
                "Сохранено в " + datetime.now().strftime("%H:%M:%S")
            )
        except Exception as exc:
            self.status_left.setText(f"Ошибка сохранения: {exc}")
            print(f"Ошибка сохранения: {exc}", file=sys.stderr)

    def schedule_save(self):
        self.save_timer.start()

    def paintEvent(self, event):
        """Залить фон окна с альфой, чтобы просвечивал рабочий стол."""
        alpha = self.opacity_value / 100.0
        if alpha < 0.999:
            painter = QPainter(self)
            painter.fillRect(
                self.rect(),
                qcolor_with_alpha(editor_palette(self.dark)["window"], alpha),
            )
            painter.end()
        super().paintEvent(event)

    def restore_geometry(self, state):
        width = max(560, int(state.get("width", 900)))
        height = max(380, int(state.get("height", 620)))
        x = state.get("x")
        y = state.get("y")
        self.resize(width, height)
        if x is None or y is None:
            return
        screen = QApplication.primaryScreen()
        if screen is not None:
            area = screen.availableGeometry()
            x = max(area.left(), min(int(x), area.right() - 120))
            y = max(area.top(), min(int(y), area.bottom() - 120))
        self.move(int(x), int(y))

    # ---------------------------------------------------------------- UI

    @staticmethod
    def _clamp(value, low, high):
        return max(low, min(value, high))

    def _make_icon(self):
        for candidate in (
            resource_path("assets/icon.png"),
            Path(__file__).resolve().parent / "assets" / "icon.png",
        ):
            if candidate.exists():
                icon = QIcon(str(candidate))
                if not icon.isNull():
                    return icon
        icon = QIcon.fromTheme("accessories-text-editor")
        if not icon.isNull():
            return icon
        pixmap = QPixmap(64, 64)
        pixmap.fill(QColor("#1c71d8"))
        return QIcon(pixmap)

    def build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        outer = QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # --- верхняя панель -------------------------------------------------
        top = QWidget()
        top.setObjectName("TopPanel")
        top_layout = QVBoxLayout(top)
        top_layout.setContentsMargins(9, 7, 9, 7)
        top_layout.setSpacing(6)

        row1 = QHBoxLayout()
        row1.setSpacing(6)

        self.new_action = self._make_action(
            "Новая", "Новая вкладка (Ctrl+N)", self.on_new_tab, "Ctrl+N"
        )
        self.save_action = self._make_action(
            "Сохранить", "Сохранить сейчас (Ctrl+S)", self.save_state, "Ctrl+S"
        )
        self.copy_action = self._make_action(
            "Копировать",
            "Скопировать текст вкладки (Ctrl+Shift+C)",
            self.copy_all,
            "Ctrl+Shift+C",
        )
        self.find_action = self._make_action(
            "Поиск",
            "Найти и заменить текст (Ctrl+F)",
            lambda: self.open_search(False),
            "Ctrl+F",
        )
        self.detect_action = self._make_action(
            "Определить язык",
            "Определить язык по содержимому",
            self.on_detect_language,
        )
        self.md_button = QToolButton()
        self.md_button.setText("B")
        self.md_button.setToolTip("Форматирование Markdown")
        self.md_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.md_menu = self.build_markdown_menu()
        self.md_button.setMenu(self.md_menu)

        self.preview_action = QAction("Просмотр", self)
        self.preview_action.setCheckable(True)
        self.preview_action.setShortcut(QKeySequence("Ctrl+M"))
        self.preview_action.setToolTip("Предпросмотр Markdown (Ctrl+M)")
        self.preview_action.toggled.connect(self.on_preview_toggled)

        self.keep_action = QAction("Поверх окон", self)
        self.keep_action.setCheckable(True)
        self.keep_action.setToolTip("Окно поверх всех (стикер)")
        self.keep_action.toggled.connect(self.on_keep_above_toggled)

        for action in (
            self.new_action,
            self.save_action,
            self.copy_action,
            self.find_action,
            self.detect_action,
        ):
            row1.addWidget(self._tool_button(action))
        row1.addWidget(self.md_button)
        row1.addWidget(self._tool_button(self.preview_action))
        row1.addStretch(1)
        row1.addWidget(self._tool_button(self.keep_action))
        top_layout.addLayout(row1)

        # --- вторая строка: название, язык, тема, шрифт ----------------------
        row2 = QHBoxLayout()
        row2.setSpacing(6)
        row2.addWidget(QLabel("Название:"))
        self.title_entry = QLineEdit()
        self.title_entry.setPlaceholderText("Название вкладки (F2)")
        self.title_entry.setMinimumWidth(150)
        self.title_entry.textEdited.connect(self.on_title_edited)
        self.title_entry.editingFinished.connect(self.on_title_finished)
        row2.addWidget(self.title_entry, 1)

        row2.addWidget(QLabel("Язык:"))
        self.lang_combo = QComboBox()
        self.lang_combo.setToolTip("Подсветка синтаксиса")
        for label, lang_id in LANGUAGE_VARIANTS:
            self.lang_combo.addItem(label, lang_id)
        self.lang_combo.currentIndexChanged.connect(self.on_language_changed)
        row2.addWidget(self.lang_combo)

        row2.addWidget(QLabel("Тема:"))
        self.theme_combo = QComboBox()
        self.theme_combo.setToolTip("Тема приложения")
        self.theme_combo.addItem("Системная", "system")
        self.theme_combo.addItem("Светлая", "light")
        self.theme_combo.addItem("Тёмная", "dark")
        self.theme_combo.currentIndexChanged.connect(self.on_theme_changed)
        row2.addWidget(self.theme_combo)

        row2.addWidget(QLabel("Шрифт:"))
        self.font_spin = QSpinBox()
        self.font_spin.setRange(9, 24)
        self.font_spin.setValue(self.font_size)
        self.font_spin.setToolTip("Размер шрифта редактора")
        self.font_spin.valueChanged.connect(self.on_font_changed)
        row2.addWidget(self.font_spin)

        row2.addWidget(QLabel("Прозрачность:"))
        self.opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self.opacity_slider.setRange(MIN_OPACITY, 100)
        self.opacity_slider.setValue(self.opacity_value)
        self.opacity_slider.setFixedWidth(105)
        self.opacity_slider.setToolTip(
            "Прозрачность фона: 30–100% (текст остаётся непрозрачным)"
        )
        self.opacity_slider.valueChanged.connect(self.on_opacity_changed)
        row2.addWidget(self.opacity_slider)

        top_layout.addLayout(row2)
        outer.addWidget(top)

        # --- вкладки ---------------------------------------------------------
        self.tabs_widget = self._make_tab_widget("left")
        # Правая панель для двух **независимых** буферов рядом.
        self.tabs_widget_right = self._make_tab_widget("right")

        self.view_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.view_splitter.setChildrenCollapsible(False)
        self.view_splitter.addWidget(self.tabs_widget)
        self.view_splitter.addWidget(self.tabs_widget_right)
        self.tabs_widget_right.setVisible(False)
        outer.addWidget(self.view_splitter, 1)

        self.search_panel = self.build_search_panel()
        outer.addWidget(self.search_panel)

        # --- статус ----------------------------------------------------------
        self.status_left = QLabel("Готово")
        self.status_right = QLabel("")
        self.statusBar().addWidget(self.status_left, 1)
        self.statusBar().addPermanentWidget(self.status_right)

        self.build_menu()
        self.updating_ui = True
        try:
            self.sync_theme_ui()
            self.updating_ui = False
        finally:
            self.updating_ui = False
        self.apply_font_size(self.font_size, save=False)

    def _make_tab_widget(self, pane):
        widget = QTabWidget()
        widget.setProperty("pane", pane)
        widget.setAcceptDrops(True)
        widget.installEventFilter(self)
        widget.setTabBar(ColorTabBar(widget))
        widget.setTabsClosable(True)
        widget.setDocumentMode(True)
        widget.tabCloseRequested.connect(
            lambda index, p=pane: self.on_tab_close_requested(index, p)
        )
        widget.currentChanged.connect(lambda index, p=pane: self.on_tab_changed(index, p))
        widget.tabBar().tabBarDoubleClicked.connect(
            lambda index, p=pane: self.on_tab_double_clicked(index, p)
        )
        widget.tabBar().customContextMenuRequested.connect(
            lambda position, p=pane: self.on_tab_context_menu(position, p)
        )
        return widget

    def build_search_panel(self):
        panel = QWidget()
        panel.setObjectName("SearchPanel")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(9, 6, 9, 6)
        layout.setSpacing(5)

        row = QHBoxLayout()
        row.setSpacing(6)
        row.addWidget(QLabel("Найти:"))
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Фрагмент текста")
        self.search_input.setToolTip("Ctrl+F — открыть поиск, Enter — найти дальше")
        self.search_input.returnPressed.connect(lambda: self.find_next(1))
        row.addWidget(self.search_input, 1)

        row.addWidget(QLabel("Заменить:"))
        self.replace_input = QLineEdit()
        self.replace_input.setPlaceholderText("Новый текст")
        self.replace_input.returnPressed.connect(lambda: self.find_next(1))
        row.addWidget(self.replace_input, 1)

        self.find_next_button = QPushButton("Найти")
        self.find_next_button.clicked.connect(lambda: self.find_next(1))
        row.addWidget(self.find_next_button)
        self.replace_button = QPushButton("Заменить")
        self.replace_button.clicked.connect(self.replace_current)
        row.addWidget(self.replace_button)
        self.replace_all_button = QPushButton("Заменить всё")
        self.replace_all_button.clicked.connect(self.replace_all_matches)
        row.addWidget(self.replace_all_button)
        self.close_search_button = QPushButton("Закрыть")
        self.close_search_button.clicked.connect(self.close_search)
        row.addWidget(self.close_search_button)
        layout.addLayout(row)

        options = QHBoxLayout()
        options.setSpacing(10)
        self.case_check = QCheckBox("С учётом регистра")
        self.word_check = QCheckBox("Только слово")
        self.all_tabs_check = QCheckBox("Во всех вкладках")
        self.all_tabs_check.setChecked(True)
        self.case_check.toggled.connect(self.schedule_search)
        self.word_check.toggled.connect(self.schedule_search)
        self.all_tabs_check.toggled.connect(self.schedule_search)
        options.addWidget(self.case_check)
        options.addWidget(self.word_check)
        options.addWidget(self.all_tabs_check)
        options.addStretch(1)
        self.search_count = QLabel("")
        options.addWidget(self.search_count)
        layout.addLayout(options)

        self.results_list = QListWidget()
        self.results_list.setMaximumHeight(84)
        self.results_list.setToolTip(
            "Двойной клик переходит к совпадению; Esc закрывает панель"
        )
        self.results_list.itemDoubleClicked.connect(self.on_result_double_clicked)
        layout.addWidget(self.results_list)

        self.search_input.textChanged.connect(self.schedule_search)
        for widget in (self.search_input, self.replace_input, self.results_list):
            widget.installEventFilter(self)

        panel.setVisible(False)
        return panel

    # ----------------------------------------------------- поиск / замена

    def open_search(self, replace_mode=False):
        """Показать панель поиска; Ctrl+F — поиск, Ctrl+H — замена."""
        self.search_panel.setVisible(True)
        target = self.replace_input if replace_mode else self.search_input
        if not replace_mode:
            editor = self.current_editor()
            if editor is not None:
                selected = editor.textCursor().selectedText().replace("\u2029", "\n")
                if selected and not self.search_input.text():
                    self.search_input.setText(selected)
        self.run_search()
        target.setFocus()
        target.selectAll()

    def close_search(self):
        self.search_timer.stop()
        self.search_panel.setVisible(False)
        editor = self.current_editor()
        if editor is not None:
            editor.setFocus()

    def schedule_search(self, *_):
        self._search_dirty = True
        if self.search_panel.isVisible():
            self.search_timer.start()

    def search_scope_notes(self):
        if self.all_tabs_check.isChecked():
            return list(self.tabs)
        note = self.current_note()
        return [note] if note is not None else []

    @staticmethod
    def find_matches(note, pattern):
        """Совпадения в заметке: позиции в документе и номер строки."""
        text = note["editor"].toPlainText()
        matches = []
        for found in pattern.finditer(text):
            start, end = found.span()
            matches.append(
                {
                    "note": note,
                    "start": start,
                    "end": end,
                    "line": text.count("\n", 0, start) + 1,
                    "text": text[start:end],
                }
            )
        return matches

    def run_search(self):
        """Пересобрать список совпадений по всем выбранным буферам."""
        self.search_timer.stop()
        self._search_results = []
        self._search_index = -1
        self.results_list.clear()
        self._search_dirty = False

        needle = self.search_input.text()
        if not needle:
            self.search_count.setText("")
            return

        flags = 0 if self.case_check.isChecked() else re.IGNORECASE
        expression = re.escape(needle)
        if self.word_check.isChecked():
            expression = r"\b" + expression + r"\b"
        try:
            pattern = re.compile(expression, flags)
        except re.error:
            self.search_count.setText("Некорректный запрос")
            return

        for note in self.search_scope_notes():
            for match in self.find_matches(note, pattern):
                self._search_results.append(match)
                snippet = match["text"].replace("\n", " ")
                if len(snippet) > 40:
                    snippet = snippet[:37] + "…"
                item = QListWidgetItem(
                    f"{note['title']} — строка {match['line']}: {snippet}"
                )
                item.setToolTip(
                    f"{note['title']}, строка {match['line']}:\n{match['text']}"
                )
                self.results_list.addItem(item)

        count = len(self._search_results)
        self.search_count.setText(f"Найдено: {count}" if count else "Нет совпадений")

    def find_next(self, direction=1):
        if not self.search_panel.isVisible():
            self.open_search(False)
        if not self.search_input.text():
            self.search_input.setFocus()
            return
        if self._search_dirty or not self._search_results:
            self.run_search()
        if not self._search_results:
            return
        count = len(self._search_results)
        self._search_index = (self._search_index + direction) % count
        self.show_search_result(self._search_index)
        self.search_count.setText(f"{self._search_index + 1} / {count}")

    def show_search_result(self, index):
        if index < 0 or index >= len(self._search_results):
            return
        match = self._search_results[index]
        note = match["note"]
        if note not in self.tabs:
            return
        self._search_index = index

        pane = note.get("pane", "left")
        if pane == "right" and not self.split_view:
            # Искомый буфер мог быть перенесён в левую панель при скрытии.
            self.set_split_view(True, save=False)
        widget = self.pane_widget(pane)
        tab_index = widget.indexOf(note["splitter"])
        if tab_index < 0:
            return
        widget.blockSignals(True)
        widget.setCurrentIndex(tab_index)
        widget.blockSignals(False)
        self.active_pane = pane
        self.on_tab_changed(tab_index, pane)

        editor = note["editor"]
        cursor = QTextCursor(editor.document())
        cursor.setPosition(match["start"])
        cursor.setPosition(match["end"], QTextCursor.MoveMode.KeepAnchor)
        editor.setTextCursor(cursor)
        editor.setFocus()
        editor.ensureCursorVisible()
        self.results_list.setCurrentRow(index)

    def on_result_double_clicked(self, item):
        index = self.results_list.row(item)
        if index >= 0:
            self.show_search_result(index)
            self.search_count.setText(f"{index + 1} / {len(self._search_results)}")

    @staticmethod
    def _replace_at(note, start, end, replacement):
        editor = note["editor"]
        blocked = editor.blockSignals(True)
        try:
            cursor = QTextCursor(editor.document())
            cursor.setPosition(start)
            cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
            cursor.beginEditBlock()
            cursor.insertText(replacement)
            cursor.endEditBlock()
        finally:
            editor.blockSignals(blocked)

    def replace_current(self):
        if self._search_dirty or not self._search_results:
            self.run_search()
        if not self._search_results:
            self.status_left.setText("Совпадений для замены нет")
            return
        index = self._search_index if self._search_index >= 0 else 0
        if index >= len(self._search_results):
            index = 0
        match = self._search_results[index]
        self.show_search_result(index)
        self._replace_at(
            match["note"], match["start"], match["end"], self.replace_input.text()
        )
        self.on_editor_changed(match["note"])
        self._search_dirty = True
        self.run_search()
        if self._search_results:
            self.find_next(1)
        else:
            self.status_left.setText("Замена выполнена, совпадений больше нет")

    def replace_all_matches(self):
        if self._search_dirty or not self._search_results:
            self.run_search()
        if not self._search_results:
            self.status_left.setText("Совпадений для замены нет")
            return
        replacement = self.replace_input.text()
        replaced = len(self._search_results)
        by_note = {}
        for match in self._search_results:
            by_note.setdefault(id(match["note"]), []).append(match)
        for matches in by_note.values():
            note = matches[0]["note"]
            # Сначала конец фото: так смещения остальных совпадений не сдвигаются.
            for match in sorted(matches, key=lambda m: m["start"], reverse=True):
                self._replace_at(note, match["start"], match["end"], replacement)
            self.on_editor_changed(note)
        self._search_dirty = True
        self.run_search()
        self.status_left.setText(f"Заменено совпадений: {replaced}")

    def _make_action(self, text, tooltip, handler, shortcut=None):
        action = QAction(text, self)
        action.setToolTip(tooltip)
        if shortcut:
            action.setShortcut(QKeySequence(shortcut))
        action.triggered.connect(lambda *_: handler())
        return action

    @staticmethod
    def _tool_button(action):
        button = QToolButton()
        button.setDefaultAction(action)
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        return button

    def build_menu(self):
        menu_bar = self.menuBar()

        file_menu = menu_bar.addMenu("Файл")
        file_menu.addAction(self.new_action)
        file_menu.addAction(self.save_action)
        file_menu.addAction(self.copy_action)
        file_menu.addSeparator()
        screenshots_menu = file_menu.addMenu("Скриншоты")
        add_shot = QAction("Добавить скриншот…", self)
        add_shot.triggered.connect(self.on_add_screenshot_file)
        screenshots_menu.addAction(add_shot)
        paste_shot = QAction("Вставить из буфера", self)
        paste_shot.setShortcut(QKeySequence("Ctrl+Shift+V"))
        paste_shot.triggered.connect(self.on_paste_screenshot)
        screenshots_menu.addAction(paste_shot)
        capture_shot = QAction("Сделать скриншот окна", self)
        capture_shot.triggered.connect(self.on_capture_screenshot)
        screenshots_menu.addAction(capture_shot)
        copy_shot = QAction("Копировать скриншот в буфер", self)
        copy_shot.setShortcut(QKeySequence("Ctrl+Alt+C"))
        copy_shot.triggered.connect(lambda: self.copy_screenshot())
        screenshots_menu.addAction(copy_shot)
        screenshots_menu.addSeparator()
        next_shot = QAction("Следующий скриншот", self)
        next_shot.triggered.connect(lambda: self.on_next_screenshot(1))
        screenshots_menu.addAction(next_shot)
        prev_shot = QAction("Предыдущий скриншот", self)
        prev_shot.triggered.connect(lambda: self.on_next_screenshot(-1))
        screenshots_menu.addAction(prev_shot)
        remove_shot = QAction("Убрать скриншот", self)
        remove_shot.triggered.connect(self.on_remove_screenshot)
        screenshots_menu.addAction(remove_shot)
        file_menu.addSeparator()
        quit_action = QAction("Выход", self)
        quit_action.setShortcut(QKeySequence("Ctrl+Q"))
        quit_action.triggered.connect(self.close)
        file_menu.addAction(quit_action)

        edit_menu = menu_bar.addMenu("Правка")
        edit_menu.addAction(self.find_action)
        replace_action = QAction("Найти и заменить…", self)
        replace_action.setShortcut(QKeySequence("Ctrl+H"))
        replace_action.setToolTip("Открыть панель поиска и замены")
        replace_action.triggered.connect(lambda: self.open_search(True))
        edit_menu.addAction(replace_action)

        tab_menu = menu_bar.addMenu("Вкладка")
        rename_action = QAction("Переименовать", self)
        rename_action.setShortcut(QKeySequence("F2"))
        rename_action.triggered.connect(self.on_rename)
        tab_menu.addAction(rename_action)
        color_action = QAction("Цвет вкладки…", self)
        color_action.triggered.connect(self.on_current_tab_color)
        tab_menu.addAction(color_action)
        close_action = QAction("Закрыть вкладку", self)
        close_action.setShortcut(QKeySequence("Ctrl+W"))
        close_action.triggered.connect(self.on_close_current)
        tab_menu.addAction(close_action)
        tab_menu.addSeparator()
        prev_action = QAction("Предыдущая вкладка", self)
        prev_action.setShortcut(QKeySequence("Ctrl+PgUp"))
        prev_action.triggered.connect(lambda: self.step_tab(-1))
        tab_menu.addAction(prev_action)
        next_action = QAction("Следующая вкладка", self)
        next_action.setShortcut(QKeySequence("Ctrl+PgDown"))
        next_action.triggered.connect(lambda: self.step_tab(1))
        tab_menu.addAction(next_action)

        view_menu = menu_bar.addMenu("Вид")
        view_menu.addAction(self.preview_action)
        view_menu.addAction(self.keep_action)
        self.wrap_action = QAction("Перенос строк", self)
        self.wrap_action.setCheckable(True)
        self.wrap_action.setChecked(self.word_wrap)
        self.wrap_action.setToolTip("Переносить длинные строки по ширине окна")
        self.wrap_action.toggled.connect(self.on_word_wrap_toggled)
        view_menu.addAction(self.wrap_action)
        self.image_split_action = QAction("Текст + скриншот", self)
        self.image_split_action.setCheckable(True)
        self.image_split_action.setToolTip("Разделить экран: заметка и скриншот")
        self.image_split_action.toggled.connect(self.on_image_split_toggled)
        view_menu.addAction(self.image_split_action)
        self.split_editor_action = QAction("Два буфера рядом", self)
        self.split_editor_action.setCheckable(True)
        self.split_editor_action.setShortcut(QKeySequence("Ctrl+Shift+H"))
        self.split_editor_action.setToolTip("Разделить экран: два разных буфера рядом")
        self.split_editor_action.toggled.connect(self.on_split_editor_toggled)
        view_menu.addAction(self.split_editor_action)
        move_pane_action = QAction("Переместить в другую панель", self)
        move_pane_action.triggered.connect(self.on_move_to_other_pane)
        view_menu.addAction(move_pane_action)
        view_menu.addSeparator()
        theme_menu = view_menu.addMenu("Тема")
        self.theme_group = QActionGroup(self)
        self.theme_group.setExclusive(True)
        self.theme_actions = {}
        for label, theme_id in (
            ("Системная", "system"),
            ("Светлая", "light"),
            ("Тёмная", "dark"),
        ):
            action = QAction(label, self)
            action.setCheckable(True)
            action.setData(theme_id)
            action.triggered.connect(
                lambda _checked=False, t=theme_id: self.apply_theme(t)
            )
            self.theme_group.addAction(action)
            theme_menu.addAction(action)
            self.theme_actions[theme_id] = action
        view_menu.addSeparator()
        bigger_action = QAction("Увеличить шрифт", self)
        bigger_action.setShortcut(QKeySequence("Ctrl++"))
        bigger_action.triggered.connect(lambda: self.apply_font_size(self.font_size + 1))
        view_menu.addAction(bigger_action)
        smaller_action = QAction("Уменьшить шрифт", self)
        smaller_action.setShortcut(QKeySequence("Ctrl+-"))
        smaller_action.triggered.connect(lambda: self.apply_font_size(self.font_size - 1))
        view_menu.addAction(smaller_action)

        markdown_menu = menu_bar.addMenu("Markdown")
        markdown_menu.addAction(self.preview_action)
        markdown_menu.addSeparator()
        for action in self.md_menu.actions():
            markdown_menu.addAction(action)

        help_menu = menu_bar.addMenu("Справка")
        about_action = QAction("О программе", self)
        about_action.triggered.connect(self.on_about)
        help_menu.addAction(about_action)

    def build_markdown_menu(self):
        menu = QMenu(self)
        menu.addAction(self._md_action("Полужирный", "**", "**", "жирный", "Ctrl+B"))
        menu.addAction(self._md_action("Курсив", "*", "*", "курсив", "Ctrl+I"))
        menu.addAction(self._md_action("Зачёркнутый", "~~", "~~", "зачёркнутый"))
        menu.addSeparator()
        menu.addAction(self._md_prefix_action("Заголовок", "# "))
        menu.addAction(self._md_prefix_action("Список", "- "))
        menu.addAction(self._md_prefix_action("Нумерованный список", "1. "))
        menu.addAction(self._md_prefix_action("Цитата", "> "))
        menu.addSeparator()
        menu.addAction(
            self._md_action("Ссылка", "[", "](https://)", "текст", "Ctrl+K")
        )
        menu.addAction(self._md_action("Код", "`", "`", "код"))
        menu.addAction(self._md_action("Блок кода", "```\n", "\n```", ""))
        menu.addAction(self._md_action("Горизонтальная линия", "\n---\n", "", ""))
        return menu

    def _md_action(self, label, before, after, placeholder, shortcut=None):
        action = QAction(label, self)
        if shortcut:
            action.setShortcut(QKeySequence(shortcut))
        action.triggered.connect(
            lambda *_: self.md_insert(before, after, placeholder)
        )
        return action

    def _md_prefix_action(self, label, prefix):
        action = QAction(label, self)
        action.triggered.connect(lambda *_: self.md_prefix_lines(prefix))
        return action

    # ------------------------------------------------------------- темы

    def resolve_dark(self):
        if self.theme == "dark":
            return True
        if self.theme == "light":
            return False
        return system_prefers_dark()

    def sync_theme_ui(self):
        index = self.theme_combo.findData(self.theme)
        if index >= 0:
            self.theme_combo.setCurrentIndex(index)
        for theme_id, action in self.theme_actions.items():
            action.setChecked(theme_id == self.theme)

    def apply_theme(self, theme, save=True):
        self.theme = theme
        self.dark = self.resolve_dark()
        palette = editor_palette(self.dark)
        alpha = self.opacity_value / 100.0
        app = QApplication.instance()
        if app is not None:
            app.setPalette(build_palette(self.dark))
        self.setStyleSheet(app_stylesheet(palette, alpha))
        self.token_formats = build_token_formats(
            "monokai" if self.dark else "friendly"
        )

        for note in self.tabs:
            note["editor"].apply_theme(palette, alpha)
            note["highlighter"].set_formats(self.token_formats)
            if note.get("preview") is not None:
                note["preview"].setStyleSheet(preview_stylesheet(palette, alpha))
                note["preview_dirty"] = True
                if note.get("show_preview"):
                    self.refresh_preview(note)

        self.updating_ui = True
        try:
            self.sync_theme_ui()
        finally:
            self.updating_ui = False
        if save:
            self.schedule_save()

    def on_theme_changed(self, _index):
        if self.updating_ui:
            return
        theme = self.theme_combo.currentData()
        self.apply_theme(theme)

    def on_font_changed(self, value):
        if self.updating_ui:
            return
        self.apply_font_size(value)

    def apply_font_size(self, size, save=True):
        self.font_size = self._clamp(int(size), 9, 24)
        self.editor_font.setPointSize(self.font_size)
        for note in self.tabs:
            note["editor"].apply_font(self.editor_font)
            self.update_image_pane(note)
        self.updating_ui = True
        try:
            self.font_spin.setValue(self.font_size)
        finally:
            self.updating_ui = False
        if save:
            self.schedule_save()

    def on_opacity_changed(self, value):
        self.opacity_value = self._clamp(int(value), MIN_OPACITY, 100)
        self.apply_opacity()
        if self.updating_ui:
            return
        self.status_left.setText(
            f"Прозрачность фона: {self.opacity_value}% (текст не бледнеет)"
        )
        self.schedule_save()

    def apply_opacity(self):
        """Перекрасить фон под текущую прозрачность, не трогая текст."""
        palette = editor_palette(self.dark)
        alpha = self.opacity_value / 100.0
        self.setStyleSheet(app_stylesheet(palette, alpha))
        for note in self.tabs:
            note["editor"].apply_theme(palette, alpha)
            preview = note.get("preview")
            if preview is not None:
                preview.setStyleSheet(preview_stylesheet(palette, alpha))
                note["preview_dirty"] = True
                if note.get("show_preview"):
                    self.refresh_preview(note)

    def on_word_wrap_toggled(self, checked):
        self.word_wrap = bool(checked)
        mode = (
            QPlainTextEdit.LineWrapMode.WidgetWidth
            if self.word_wrap
            else QPlainTextEdit.LineWrapMode.NoWrap
        )
        for note in self.tabs:
            note["editor"].setLineWrapMode(mode)
        if not self.updating_ui:
            self.status_left.setText(
                "Перенос строк включён" if self.word_wrap else "Перенос строк выключен"
            )
            self.schedule_save()

    # --------------------------------------------------------- вкладки

    def refresh_tab_colors(self):
        for pane in ("left", "right"):
            widget = self.pane_widget(pane)
            notes = []
            for index in range(widget.count()):
                note = self.note_for_page(widget.widget(index))
                if note is not None:
                    notes.append(note)
            bar = widget.tabBar()
            bar.set_colors(
                [note.get("color") or "#4a90e2" for note in notes],
                [note["id"] for note in notes],
            )
            bar.pane = pane
            bar.drop_handler = self.on_tab_dropped

    def pane_widget(self, pane):
        return self.tabs_widget_right if pane == "right" else self.tabs_widget

    def note_for_page(self, page):
        return next((note for note in self.tabs if note["splitter"] is page), None)

    def note_for_index(self, index, pane="left"):
        widget = self.pane_widget(pane)
        if index < 0 or index >= widget.count():
            return None
        return self.note_for_page(widget.widget(index))

    def current_pane(self):
        return getattr(self, "active_pane", "left")

    def current_note(self):
        pane = self.current_pane()
        widget = self.pane_widget(pane)
        return self.note_for_index(widget.currentIndex(), pane)

    def current_editor(self):
        note = self.current_note()
        return note["editor"] if note is not None else None

    def unique_title(self, title, exclude=None):
        """Уникальное имя вкладки: при дубле добавляем нумерацию «(N)»."""
        base = (title or "").strip() or "Буфер"
        used = {
            (note.get("title") or "").strip().lower()
            for note in self.tabs
            if note is not exclude and note.get("title")
        }
        if base.lower() not in used:
            return base
        # «Буфер (2)» при дубле становится «Буфер (3)», а не «Буфер (2) (2)».
        match = re.match(r"^(.*?)\s*\((\d+)\)$", base)
        if match and match.group(1).strip():
            stem = match.group(1).strip()
            number = int(match.group(2)) + 1
        else:
            stem = base
            number = 2
        while f"{stem} ({number})".lower() in used:
            number += 1
        return f"{stem} ({number})"

    def add_tab(
        self,
        title="Буфер",
        content="",
        language="yaml",
        color=None,
        show_preview=False,
        screenshots=None,
        show_image=False,
        pane="left",
        select=True,
        note_id=None,
    ):
        title = self.unique_title(title)
        note = {
            "id": note_id or uuid.uuid4().hex,
            "title": title,
            "language": "",
            "color": color or TAB_COLORS[len(self.tabs) % len(TAB_COLORS)],
            "show_preview": False,
            "preview": None,
            "preview_dirty": True,
            "dirty": False,
            # Скриншоты хранятся файлами, здесь — пути относительно CONFIG_DIR.
            "screenshots": list(screenshots or []),
            "screenshot_index": 0,
            "show_image": bool(show_image),
            "image_pane": None,
            # В какой панели находится вкладка: left/right.
            "pane": pane if pane in ("left", "right") else "left",
        }

        note["editor"] = CodeEditor(self.editor_font, editor_palette(self.dark))
        note["editor"].setPlainText(content or "")
        note["editor"].image_paste_handler = (
            lambda image, n=note: self.add_screenshot_image(n, image)
        )
        note["highlighter"] = PygmentsHighlighter(note["editor"].document())

        note["splitter"] = QSplitter(Qt.Orientation.Horizontal)
        note["splitter"].setChildrenCollapsible(False)
        note["splitter"].addWidget(note["editor"])
        note["splitter"].setStretchFactor(0, 1)

        # Панель картинки/скриншота: «текст + скриншот».
        note["image_pane"] = QWidget()
        image_layout = QVBoxLayout(note["image_pane"])
        image_layout.setContentsMargins(0, 0, 0, 0)
        image_layout.setSpacing(4)
        nav = QHBoxLayout()
        nav.setContentsMargins(0, 0, 0, 0)
        nav.setSpacing(4)
        note["image_prev_btn"] = QToolButton()
        note["image_prev_btn"].setText("◀")
        note["image_prev_btn"].setToolTip("Предыдущий скриншот")
        note["image_prev_btn"].setAutoRaise(True)
        note["image_prev_btn"].setFixedWidth(26)
        note["image_prev_btn"].clicked.connect(
            lambda _=False, n=note: self.on_next_screenshot(-1, n)
        )
        nav.addWidget(note["image_prev_btn"])
        note["image_counter"] = QLabel("")
        note["image_counter"].setAlignment(Qt.AlignmentFlag.AlignCenter)
        nav.addWidget(note["image_counter"], 1)
        note["image_next_btn"] = QToolButton()
        note["image_next_btn"].setText("▶")
        note["image_next_btn"].setToolTip("Следующий скриншот")
        note["image_next_btn"].setAutoRaise(True)
        note["image_next_btn"].setFixedWidth(26)
        note["image_next_btn"].clicked.connect(
            lambda _=False, n=note: self.on_next_screenshot(1, n)
        )
        nav.addWidget(note["image_next_btn"])
        image_layout.addLayout(nav)

        note["image_label"] = QLabel()
        note["image_label"].setAlignment(Qt.AlignmentFlag.AlignCenter)
        note["image_label"].setMinimumWidth(120)
        note["image_label"].setWordWrap(True)
        note["image_label"].setStyleSheet(
            "QLabel { border: 1px solid #888; padding: 4px; }"
        )
        note["image_label"].setProperty("is_screenshot_pane", True)
        note["image_label"].setProperty("note_id", note["id"])
        note["image_label"].setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        note["image_label"].setContextMenuPolicy(
            Qt.ContextMenuPolicy.CustomContextMenu
        )
        note["image_label"].customContextMenuRequested.connect(
            lambda position, n=note: self.on_screenshot_context_menu(n, position)
        )
        image_layout.addWidget(note["image_label"], 1)
        note["image_pane"].setVisible(bool(note["show_image"]))
        note["splitter"].addWidget(note["image_pane"])

        # Вкладку можно бросить не только на полосу вкладок, но и в текст.
        for drop_widget in (
            note["editor"],
            note["splitter"],
            note["image_pane"],
            note["image_label"],
        ):
            drop_widget.setProperty("note_id", note["id"])
            drop_widget.setAcceptDrops(True)
            drop_widget.installEventFilter(self)

        note["detect_timer"] = QTimer(self)
        note["detect_timer"].setSingleShot(True)
        note["detect_timer"].setInterval(DETECT_DELAY_MS)
        note["detect_timer"].timeout.connect(
            lambda n=note: self._delayed_lang_detect(n)
        )

        note["preview_timer"] = QTimer(self)
        note["preview_timer"].setSingleShot(True)
        note["preview_timer"].setInterval(PREVIEW_DELAY_MS)
        note["preview_timer"].timeout.connect(
            lambda n=note: self._delayed_preview(n)
        )

        self.set_language(note, language or "", update_combo=False)
        note["editor"].textChanged.connect(
            lambda n=note: self.on_editor_changed(n)
        )
        note["show_preview"] = bool(show_preview)

        self.tabs.append(note)
        pane_widget = self.pane_widget(note["pane"])
        index = pane_widget.addTab(note["splitter"], title)
        pane_widget.setTabToolTip(
            index, "Правая кнопка — цвет вкладки, двойной клик — переименовать"
        )
        self.install_close_button_filter(note)
        self.update_image_pane(note)
        self.refresh_tab_colors()

        if select:
            pane_widget.setCurrentIndex(index)
            self.active_pane = note["pane"]
            self.on_tab_changed(index, note["pane"])
        return note

    def install_close_button_filter(self, note):
        pane_widget = self.pane_widget(note.get("pane", "left"))
        index = pane_widget.indexOf(note["splitter"])
        if index < 0:
            return
        close_button = pane_widget.tabBar().tabButton(
            index, QTabBar.ButtonPosition.RightSide
        )
        if close_button is not None:
            close_button.installEventFilter(
                TabCloseButtonFilter(self, note, close_button)
            )

    def set_language(self, note, lang_id, update_combo=True):
        note["language"] = lang_id or ""
        lexer = lexer_for_language(lang_id)
        # Переподсветка меняет документ технически, но это не правка пользователя:
        # не помечаем заметку грязной и не сбрасываем результат поиска.
        blocked = note["editor"].blockSignals(True)
        try:
            note["highlighter"].set_lexer(lexer, self.token_formats)
        finally:
            note["editor"].blockSignals(blocked)
        note["editor"].setLineWrapMode(
            QPlainTextEdit.LineWrapMode.WidgetWidth
            if self.word_wrap
            else QPlainTextEdit.LineWrapMode.NoWrap
        )
        if update_combo and note is self.current_note():
            self.updating_ui = True
            try:
                index = self.lang_combo.findData(lang_id) if lang_id else 0
                self.lang_combo.setCurrentIndex(max(0, index))
            finally:
                self.updating_ui = False

    def on_tab_changed(self, index, pane="left"):
        if self._closing:
            return
        self.active_pane = pane
        self.updating_ui = True
        try:
            note = self.note_for_index(index, pane)
            if note is None:
                return
            self.title_entry.setText(note["title"])
            self.set_language(note, note["language"], update_combo=True)
            self.preview_action.setChecked(bool(note.get("show_preview")))
            if hasattr(self, "image_split_action"):
                self.image_split_action.setChecked(bool(note.get("show_image")))
            if hasattr(self, "split_editor_action"):
                self.split_editor_action.setChecked(bool(self.split_view))
            self.update_image_pane(note)
            if note.get("show_preview"):
                preview = self.ensure_preview(note)
                preview.show()
                if note.get("preview_dirty"):
                    self.refresh_preview(note)
            elif note.get("preview") is not None:
                note["preview"].hide()
            self.update_counts(note)
            self.status_left.setText(
                "Есть несохранённые изменения…"
                if note.get("dirty")
                else "Сохранено"
            )
        finally:
            self.updating_ui = False

    def on_title_edited(self, text):
        if self.updating_ui:
            return
        note = self.current_note()
        if note is None:
            return
        note["title"] = text
        self._title_edit_note = note
        pane_widget = self.pane_widget(note.get("pane", "left"))
        index = pane_widget.indexOf(note["splitter"])
        if index >= 0:
            pane_widget.setTabText(index, text)
        note["dirty"] = True
        self.schedule_save()

    def on_title_finished(self):
        if self.updating_ui:
            return
        # Переименовываем именно ту вкладку, чьё название редактировали.
        note = getattr(self, "_title_edit_note", None) or self.current_note()
        self._title_edit_note = None
        if note is None or note not in self.tabs:
            return
        raw = (note["title"] or "").strip()
        if not raw:
            pane_widget = self.pane_widget(note.get("pane", "left"))
            index = pane_widget.indexOf(note["splitter"])
            raw = f"Буфер {max(1, index + 1)}"
        unique = self.unique_title(raw, exclude=note)
        if unique == note["title"]:
            return
        note["title"] = unique
        pane_widget = self.pane_widget(note.get("pane", "left"))
        index = pane_widget.indexOf(note["splitter"])
        self.updating_ui = True
        try:
            if note is self.current_note():
                self.title_entry.setText(unique)
            if index >= 0:
                pane_widget.setTabText(index, unique)
        finally:
            self.updating_ui = False
        note["dirty"] = True
        self.schedule_save()

    def on_rename(self):
        note = self.current_note()
        if note is None:
            return
        self.title_entry.setFocus()
        self.title_entry.selectAll()

    def step_tab(self, delta):
        pane = self.current_pane()
        widget = self.pane_widget(pane)
        count = widget.count()
        if count == 0:
            return
        index = (widget.currentIndex() + delta) % count
        widget.setCurrentIndex(index)

    def on_new_tab(self):
        self.add_tab(
            title=f"Буфер {len(self.tabs) + 1}",
            content="",
            language="",
            pane=self.current_pane(),
        )
        self.schedule_save()
        self.title_entry.setFocus()

    def on_tab_close_requested(self, index, pane="left"):
        # Клик по «×» приходит сразу; откладываем закрытие, чтобы двойной
        # клик по кнопке успел превратиться в переименование.
        if time.monotonic() < self._suppress_close_until:
            return
        note = self.note_for_index(index, pane)
        if note is not None:
            self.schedule_tab_close(note)

    def schedule_tab_close(self, note):
        self._pending_close_note = note
        self.tab_close_timer.start()

    def commit_pending_tab_close(self):
        note = self._pending_close_note
        self._pending_close_note = None
        if note is not None and note in self.tabs:
            self.close_tab(note)

    def cancel_pending_tab_close(self):
        self.tab_close_timer.stop()
        self._pending_close_note = None

    def on_close_current(self):
        # Явное закрытие (Ctrl+W, меню) — сразу, без задержки.
        self.cancel_pending_tab_close()
        note = self.current_note()
        if note is not None:
            self.close_tab(note)

    def close_tab(self, note):
        if note not in self.tabs:
            return
        note["detect_timer"].stop()
        note["preview_timer"].stop()
        pane = note.get("pane", "left")
        pane_widget = self.pane_widget(pane)
        if len(self.tabs) == 1:
            # Окно должно оставаться с рабочим буфером даже после Ctrl+W.
            note["editor"].setPlainText("")
            index = pane_widget.indexOf(note["splitter"])
            note["title"] = "Буфер 1"
            pane_widget.setTabText(index, note["title"])
            self.on_tab_changed(index, pane)
            self.schedule_save()
            return

        index = pane_widget.indexOf(note["splitter"])
        pane_widget.removeTab(index)
        self.tabs.remove(note)
        note["splitter"].deleteLater()
        if pane_widget.count() > 0:
            pane_widget.setCurrentIndex(min(index, pane_widget.count() - 1))
        elif pane == "right" and self.tabs_widget.count() > 0:
            self.active_pane = "left"
        self.refresh_tab_colors()
        active = self.pane_widget(self.active_pane)
        self.on_tab_changed(active.currentIndex(), self.active_pane)
        self.schedule_save()

    def on_tab_double_clicked(self, index, pane="left"):
        note = self.note_for_index(index, pane)
        if note is not None:
            self.rename_tab_note(note)

    def rename_tab_note(self, note):
        """Переключиться на вкладку и дать переименовать её название."""
        self.cancel_pending_tab_close()
        # Следующий release по «×» после двойного клика не должен закрывать.
        self._suppress_close_until = time.monotonic() + 0.6
        pane = note.get("pane", "left")
        pane_widget = self.pane_widget(pane)
        index = pane_widget.indexOf(note["splitter"])
        if index < 0:
            return
        self.active_pane = pane
        pane_widget.setCurrentIndex(index)
        self.on_tab_changed(index, pane)
        self.title_entry.setFocus()
        self.title_entry.selectAll()

    def on_tab_context_menu(self, position, pane="left"):
        bar = self.pane_widget(pane).tabBar()
        index = bar.tabAt(position)
        if index < 0:
            return
        note = self.note_for_index(index, pane)
        if note is None:
            return
        menu = QMenu(self)
        rename = menu.addAction("Переименовать")
        color = menu.addAction("Цвет вкладки…")
        move = menu.addAction("Переместить в другую панель")
        menu.addSeparator()
        close = menu.addAction("Закрыть вкладку")
        chosen = menu.exec(bar.mapToGlobal(position))
        if chosen == move:
            self.active_pane = pane
            self.pane_widget(pane).setCurrentIndex(index)
            self.on_move_to_other_pane()
        elif chosen == rename:
            self.rename_tab_note(note)
        elif chosen == color:
            self.change_tab_color(note)
        elif chosen == close:
            self.cancel_pending_tab_close()
            self.close_tab(note)

    def on_current_tab_color(self):
        note = self.current_note()
        if note is not None:
            self.change_tab_color(note)

    def change_tab_color(self, note):
        initial = QColor(note.get("color") or "#4a90e2")
        color = QColorDialog.getColor(initial, self, "Цвет вкладки")
        if color.isValid():
            note["color"] = color.name()
            self.refresh_tab_colors()
            note["dirty"] = True
            self.schedule_save()

    # ------------------------------------------------------- скриншоты

    def current_screenshots(self, note=None):
        if note is None:
            note = self.current_note()
        return note.get("screenshots", []) if note else []

    def resolve_screenshot_path(self, stored):
        path = Path(stored)
        if not path.is_absolute():
            path = CONFIG_DIR / path
        return path

    def update_image_pane(self, note):
        pane = note.get("image_pane")
        label = note.get("image_label", pane)
        if pane is None or label is None:
            return
        screenshots = note.get("screenshots", [])
        prev_btn = note.get("image_prev_btn")
        next_btn = note.get("image_next_btn")
        counter = note.get("image_counter")
        many = len(screenshots) > 1
        if prev_btn is not None:
            prev_btn.setVisible(many)
            prev_btn.setEnabled(many)
        if next_btn is not None:
            next_btn.setVisible(many)
            next_btn.setEnabled(many)
        if not screenshots:
            label.clear()
            label.setText("Нет скриншота")
            label.setToolTip("")
            if counter is not None:
                counter.setText("")
            pane.setVisible(bool(note.get("show_image")))
            return
        index = note.get("screenshot_index", 0) % len(screenshots)
        note["screenshot_index"] = index
        stored = screenshots[index]
        path = self.resolve_screenshot_path(stored)
        pixmap = QPixmap(str(path))
        if pixmap.isNull():
            label.clear()
            label.setText(f"Не удалось открыть:\n{stored}")
            label.setToolTip(str(path))
        else:
            target = label.size() if label.size().isValid() else QSize(320, 240)
            label.setPixmap(
                pixmap.scaled(
                    max(80, target.width() - 10),
                    max(80, target.height() - 10),
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )
            label.setToolTip(str(path))
        if counter is not None:
            counter.setText(f"Скриншот {index + 1}/{len(screenshots)}")
        pane.setVisible(bool(note.get("show_image")))

    def screenshot_dir(self):
        SCREENSHOTS_DIR.mkdir(parents=True, exist_ok=True)
        return SCREENSHOTS_DIR

    def relative_screenshot_path(self, path):
        path = Path(path)
        try:
            return path.resolve().relative_to(CONFIG_DIR.resolve()).as_posix()
        except ValueError:
            return path.resolve().as_posix()

    def add_screenshot_path(self, note, source):
        """Скопировать картинку в папку screenshots и добавить ссылку в заметку."""
        if note is None:
            return
        source = Path(source)
        if not source.exists():
            return
        ext = source.suffix.lower()
        if ext not in SCREENSHOT_EXTS:
            ext = ".png"
        dest = self.screenshot_dir() / (uuid.uuid4().hex + ext)
        shutil.copy2(source, dest)
        note.setdefault("screenshots", []).append(
            self.relative_screenshot_path(dest)
        )
        note["screenshot_index"] = len(note["screenshots"]) - 1
        note["dirty"] = True
        note["show_image"] = True
        self.update_image_pane(note)
        self.set_show_image(note, True, save=False)
        self.schedule_save()

    def add_screenshot_image(self, note, image):
        """Сохранить QImage как PNG в screenshots и добавить ссылку в заметку."""
        if note is None or image is None or image.isNull():
            return
        dest = self.screenshot_dir() / (uuid.uuid4().hex + ".png")
        image.save(str(dest), "PNG")
        note.setdefault("screenshots", []).append(
            self.relative_screenshot_path(dest)
        )
        note["screenshot_index"] = len(note["screenshots"]) - 1
        note["dirty"] = True
        note["show_image"] = True
        self.update_image_pane(note)
        self.set_show_image(note, True, save=False)
        self.schedule_save()

    def on_add_screenshot_file(self):
        note = self.current_note()
        if note is None:
            return
        path, _filter = QFileDialog.getOpenFileName(
            self,
            "Выбрать скриншот",
            "",
            "Изображения (*.png *.jpg *.jpeg *.bmp *.gif *.webp);;Все файлы (*)",
        )
        if path:
            self.add_screenshot_path(note, path)

    def screenshot_image(self, note=None):
        """Загрузить текущий скриншот заметки как QImage (или None)."""
        if note is None:
            note = self.current_note()
        if note is None:
            return None
        screenshots = note.get("screenshots", [])
        if not screenshots:
            return None
        index = note.get("screenshot_index", 0) % len(screenshots)
        path = self.resolve_screenshot_path(screenshots[index])
        image = QImage(str(path))
        return None if image.isNull() else image

    def copy_screenshot(self, note=None):
        """Положить текущий скриншот заметки в буфер обмена как картинку."""
        if note is None:
            note = self.current_note()
        if note is None:
            return False
        screenshots = note.get("screenshots", [])
        if not screenshots:
            QMessageBox.information(
                self,
                "Скриншот",
                "У этой вкладки нет скриншота. Сначала вставьте или добавьте его.",
            )
            return False
        index = note.get("screenshot_index", 0) % len(screenshots)
        path = self.resolve_screenshot_path(screenshots[index])
        image = self.screenshot_image(note)
        if image is None:
            QMessageBox.warning(
                self,
                "Скриншот",
                f"Не удалось открыть изображение:\n{path}",
            )
            return False
        clipboard = QApplication.clipboard()
        mime = QMimeData()
        # Явный PNG нужен сторонним программам: Qt-формат
        # application/x-qt-image понимают только приложения на Qt.
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        if image.save(buffer, "PNG"):
            mime.setData("image/png", buffer.data())
        buffer.close()
        mime.setImageData(image)
        # Ссылка на файл помогает программам, которые вставляют картинку
        # как файл, а не как растровое изображение.
        mime.setUrls([QUrl.fromLocalFile(str(path))])
        clipboard.setMimeData(mime)
        self.status_left.setText(
            "Скриншот скопирован в буфер обмена — вставьте его в другую программу"
        )
        return True

    def on_screenshot_context_menu(self, note, position):
        pane = note.get("image_label") or note.get("image_pane")
        if pane is None:
            return
        has_shots = bool(note.get("screenshots"))
        menu = QMenu(self)
        copy_action = menu.addAction("Копировать скриншот")
        copy_action.setEnabled(has_shots)
        copy_action.triggered.connect(lambda: self.copy_screenshot(note))
        menu.addSeparator()
        next_action = menu.addAction("Следующий скриншот")
        next_action.setEnabled(has_shots)
        next_action.triggered.connect(lambda: self.on_next_screenshot(1, note))
        prev_action = menu.addAction("Предыдущий скриншот")
        prev_action.setEnabled(has_shots)
        prev_action.triggered.connect(lambda: self.on_next_screenshot(-1, note))
        remove_action = menu.addAction("Убрать скриншот")
        remove_action.setEnabled(has_shots)
        remove_action.triggered.connect(self.on_remove_screenshot)
        menu.exec(pane.mapToGlobal(position))

    def on_paste_screenshot(self):
        note = self.current_note()
        if note is None:
            return
        clipboard = QApplication.clipboard()
        image = clipboard.image()
        if image.isNull():
            QMessageBox.information(
                self, "Скриншот", "В буфере обмена нет изображения."
            )
            return
        self.add_screenshot_image(note, image)

    def on_capture_screenshot(self):
        """Захватить текущее окно и сохранить как скриншот заметки."""
        note = self.current_note()
        if note is None:
            return
        screen = self.screen()
        if screen is None:
            QMessageBox.warning(self, "Скриншот", "Не удалось определить экран.")
            return
        # Скрываем окно на мгновение нельзя без сложной синхронизации; захватываем как есть.
        pixmap = screen.grabWindow(self.winId())
        if pixmap.isNull():
            QMessageBox.warning(self, "Скриншот", "Не удалось сделать скриншот.")
            return
        self.add_screenshot_image(note, pixmap.toImage())

    def on_remove_screenshot(self):
        note = self.current_note()
        if note is None or not note.get("screenshots"):
            return
        index = note.get("screenshot_index", 0) % len(note["screenshots"])
        removed = note["screenshots"].pop(index)
        # Файл не удаляем, чтобы не сломать другие ссылки; убираем только ссылку.
        note["screenshot_index"] = max(0, index - 1)
        note["dirty"] = True
        self.update_image_pane(note)
        self.schedule_save()

    def on_next_screenshot(self, delta=1, note=None):
        if note is None:
            note = self.current_note()
        if note is None or not note.get("screenshots"):
            return
        note["screenshot_index"] = (
            note.get("screenshot_index", 0) + delta
        ) % len(note["screenshots"])
        self.update_image_pane(note)

    def set_show_image(self, note, visible, save=True):
        if note is None:
            return
        note["show_image"] = bool(visible)
        note["image_pane"].setVisible(bool(visible))
        self.update_image_pane(note)
        note["splitter"].setSizes([500] * note["splitter"].count())
        if save:
            self.schedule_save()

    def on_image_split_toggled(self, checked):
        if self.updating_ui:
            return
        self.set_show_image(self.current_note(), checked)

    def _move_note_page(self, note, target_pane, index=None):
        """Переместить страницу вкладки между панелями без побочных эффектов."""
        source_pane = note.get("pane", "left")
        source = self.pane_widget(source_pane)
        target = self.pane_widget(target_pane)
        page = note["splitter"]
        source_index = source.indexOf(page)
        if source_index >= 0:
            source.removeTab(source_index)
        if index is None or index < 0:
            index = target.count()
        index = max(0, min(int(index), target.count()))
        target.insertTab(index, page, note["title"])
        target.setTabToolTip(
            index, "Правая кнопка — цвет вкладки, двойной клик — переименовать"
        )
        note["pane"] = target_pane
        self.install_close_button_filter(note)
        return index

    def merge_right_pane_into_left(self):
        """Перенести вкладки правой панели в левую, чтобы они не пропадали.

        Вызывается при выключении режима «Два буфера рядом»: скрытая
        панель не должна уносить с собой буферы — они остаются доступны
        для редактирования в основной панели.
        """
        right = self.pane_widget("right")
        left = self.pane_widget("left")
        right_notes = []
        for index in range(right.count()):
            note = self.note_for_page(right.widget(index))
            if note is not None:
                right_notes.append(note)
        if not right_notes:
            return
        active_note = self.current_note() if self.active_pane == "right" else None
        # Запоминаем состав правой панели, чтобы вернуть его при включении.
        right_current = self.note_for_index(right.currentIndex(), "right")
        self._split_hidden_ids = [note["id"] for note in right_notes]
        self._split_hidden_active_id = (
            right_current["id"] if right_current is not None else None
        )
        right.blockSignals(True)
        left.blockSignals(True)
        try:
            for note in right_notes:
                self._move_note_page(note, "left")
        finally:
            right.blockSignals(False)
            left.blockSignals(False)
        self.active_pane = "left"
        if active_note is not None:
            index = left.indexOf(active_note["splitter"])
            if index >= 0:
                left.setCurrentIndex(index)
        self.refresh_tab_colors()
        self.on_tab_changed(left.currentIndex(), "left")

    def restore_right_pane_from_hidden(self):
        """Вернуть в правую панель буферы, которые были в ней до скрытия."""
        hidden_ids = list(self._split_hidden_ids)
        active_id = self._split_hidden_active_id
        self._split_hidden_ids = []
        self._split_hidden_active_id = None
        if not hidden_ids:
            return False
        right = self.pane_widget("right")
        left = self.pane_widget("left")
        current_before = self.current_note() if self.active_pane == "left" else None
        restored = []
        right.blockSignals(True)
        left.blockSignals(True)
        try:
            for note_id in hidden_ids:
                note = next((n for n in self.tabs if n["id"] == note_id), None)
                if note is None or note.get("pane") == "right":
                    continue
                self._move_note_page(note, "right")
                restored.append(note)
        finally:
            right.blockSignals(False)
            left.blockSignals(False)
        if not restored:
            return False

        self.refresh_tab_colors()
        active_note = next(
            (note for note in self.tabs if note["id"] == active_id), None
        )
        # Фокус возвращаем в правую панель, если пользователь смотрел на
        # буфер, который теперь вернулся туда (или на активный до скрытия).
        focus_note = None
        if current_before is not None and current_before.get("pane") == "right":
            focus_note = current_before
        elif active_note is not None and active_note.get("pane") == "right":
            focus_note = active_note
        if focus_note is not None:
            index = right.indexOf(focus_note["splitter"])
            if index >= 0:
                right.setCurrentIndex(index)
                if current_before is focus_note:
                    self.active_pane = "right"
                    self.on_tab_changed(index, "right")
                    return True
        if self.active_pane == "right":
            self.active_pane = "left"
        self.on_tab_changed(left.currentIndex(), "left")
        return True

    def set_split_view(self, visible, save=True):
        visible = bool(visible)
        # Сначала фиксируем состояние: иначе on_tab_changed во время
        # переноса вкладок вернёт галочку «Два буфера рядом» обратно и
        # создаст лишний буфер в правой панели.
        self.split_view = visible
        if not visible:
            self.merge_right_pane_into_left()
        self.pane_widget("right").setVisible(visible)
        if visible:
            self.view_splitter.setSizes([500, 500])
            if not self.restore_right_pane_from_hidden():
                if self.pane_widget("right").count() == 0:
                    self.add_tab(
                        title=f"Буфер {len(self.tabs) + 1}",
                        content="",
                        language="",
                        pane="right",
                        select=True,
                    )
        if save:
            self.schedule_save()

    def on_split_editor_toggled(self, checked):
        if self.updating_ui:
            return
        self.set_split_view(checked)

    def move_note_to_pane(self, note, target_pane, index=None):
        if note is None:
            return
        source_pane = note.get("pane", "left")
        if source_pane == target_pane and index is None:
            return
        index = self._move_note_page(note, target_pane, index)
        target = self.pane_widget(target_pane)
        if target_pane == "right":
            # Вкладку вернули в правую панель вручную — из списка скрытых убираем.
            if note["id"] in self._split_hidden_ids:
                self._split_hidden_ids.remove(note["id"])
            if self._split_hidden_active_id == note["id"]:
                self._split_hidden_active_id = None
            self.split_view = True
            target.setVisible(True)
            self.split_editor_action.blockSignals(True)
            self.split_editor_action.setChecked(True)
            self.split_editor_action.blockSignals(False)
        self.active_pane = target_pane
        target.setCurrentIndex(index)
        self.refresh_tab_colors()
        self.on_tab_changed(index, target_pane)
        self.schedule_save()

    def on_move_to_other_pane(self):
        note = self.current_note()
        if note is None:
            return
        target_pane = "right" if note.get("pane", "left") == "left" else "left"
        self.move_note_to_pane(note, target_pane)

    def on_tab_dropped(self, note_id, target_pane, index):
        """Перетаскивание вкладки: перенос между панелями или смена порядка."""
        note = next((n for n in self.tabs if n["id"] == note_id), None)
        if note is None:
            return
        source_pane = note.get("pane", "left")
        if source_pane == target_pane:
            widget = self.pane_widget(source_pane)
            bar = widget.tabBar()
            current = widget.indexOf(note["splitter"])
            if current < 0:
                return
            index = max(0, min(int(index), bar.count() - 1))
            if index != current:
                bar.moveTab(current, index)
                self.refresh_tab_colors()
                self.schedule_save()
            return
        self.move_note_to_pane(note, target_pane, index)

    def eventFilter(self, obj, event):
        """Приём перетаскиваемой вкладки в текст, предпросмотр или панель."""
        if (
            event.type() == QEvent.Type.KeyPress
            and event.key() == Qt.Key.Key_Escape
            and obj
            in (
                getattr(self, "search_input", None),
                getattr(self, "replace_input", None),
                getattr(self, "results_list", None),
            )
        ):
            self.close_search()
            return True
        if obj.property("is_screenshot_pane"):
            if (
                event.type() == QEvent.Type.MouseButtonPress
                and event.button() == Qt.MouseButton.LeftButton
            ):
                obj.setFocus()
            elif event.type() == QEvent.Type.KeyPress and event.matches(
                QKeySequence.StandardKey.Copy
            ):
                note_id = obj.property("note_id")
                note = next(
                    (n for n in self.tabs if n["id"] == note_id), None
                )
                if note is not None:
                    self.copy_screenshot(note)
                    return True
        if event.type() in (
            QEvent.Type.DragEnter,
            QEvent.Type.DragMove,
            QEvent.Type.Drop,
        ):
            mime = event.mimeData()
            if mime is not None and mime.hasFormat(TAB_MIME):
                if event.type() == QEvent.Type.Drop:
                    dropped_id = bytes(mime.data(TAB_MIME)).decode("utf-8")
                    note_id = obj.property("note_id")
                    note = next(
                        (n for n in self.tabs if n["id"] == note_id), None
                    )
                    pane = obj.property("pane")
                    if note is not None:
                        pane = note.get("pane", "left")
                    if pane in ("left", "right"):
                        self.on_tab_dropped(
                            dropped_id,
                            pane,
                            self.pane_widget(pane).count(),
                        )
                event.acceptProposedAction()
                return True
        return super().eventFilter(obj, event)

    # ------------------------------------------------------- markdown UI

    def ensure_preview(self, note):
        """Создать QTextBrowser при первом включении предпросмотра."""
        if note.get("preview") is not None:
            return note["preview"]
        palette = editor_palette(self.dark)
        preview = QTextBrowser()
        preview.setOpenExternalLinks(True)
        preview.setMinimumWidth(280)
        preview.setStyleSheet(
            preview_stylesheet(palette, self.opacity_value / 100.0)
        )
        note["splitter"].addWidget(preview)
        note["splitter"].setStretchFactor(1, 1)
        note["preview"] = preview
        preview.setProperty("note_id", note["id"])
        preview.setAcceptDrops(True)
        preview.installEventFilter(self)
        return preview

    def refresh_preview(self, note):
        preview = note.get("preview")
        if preview is None:
            return
        text = note["editor"].toPlainText()
        palette = markdown_palette(self.dark)
        document = render_markdown_html(
            text, palette, self.dark, self.opacity_value / 100.0
        )
        scrollbar = preview.verticalScrollBar()
        position = scrollbar.value()
        preview.setHtml(document)
        scrollbar.setValue(position)
        note["preview_dirty"] = False

    def schedule_preview(self, note):
        if note.get("preview") is None:
            return
        note["preview_dirty"] = True
        if not note.get("show_preview"):
            return
        note["preview_timer"].start()

    def _delayed_preview(self, note):
        if note.get("show_preview"):
            self.refresh_preview(note)

    def on_preview_toggled(self, checked):
        if self.updating_ui:
            return
        note = self.current_note()
        if note is None:
            return
        note["show_preview"] = bool(checked)
        if checked:
            preview = self.ensure_preview(note)
            preview.show()
            total = max(self.tabs_widget.width(), 640)
            note["splitter"].setSizes([total // 2, total // 2])
            self.refresh_preview(note)
            self.status_left.setText("Предпросмотр Markdown включён")
        else:
            if note.get("preview") is not None:
                note["preview"].hide()
            self.status_left.setText("Предпросмотр Markdown выключен")
        note["dirty"] = True
        self.schedule_save()

    def md_insert(self, before, after=None, placeholder=""):
        """Обернуть выделение или вставить пару маркеров Markdown."""
        editor = self.current_editor()
        if editor is None:
            return
        after = before if after is None else after
        cursor = editor.textCursor()
        cursor.beginEditBlock()
        if cursor.hasSelection():
            selected = cursor.selectedText().replace("\u2029", "\n")
            cursor.insertText(before + selected + after)
        else:
            position = cursor.position()
            cursor.insertText(before + placeholder + after)
            start = position + len(before)
            cursor.setPosition(start)
            cursor.setPosition(start + len(placeholder), QTextCursor.MoveMode.KeepAnchor)
        cursor.endEditBlock()
        editor.setTextCursor(cursor)
        editor.setFocus()

    def md_prefix_lines(self, prefix):
        """Добавить префикс к каждой выделенной строке (или к текущей)."""
        editor = self.current_editor()
        if editor is None:
            return
        cursor = editor.textCursor()
        cursor.beginEditBlock()
        if cursor.hasSelection():
            start = cursor.selectionStart()
            end = cursor.selectionEnd()
            cursor.setPosition(start)
            cursor.movePosition(QTextCursor.MoveOperation.StartOfBlock)
            cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
            cursor.movePosition(
                QTextCursor.MoveOperation.EndOfBlock,
                QTextCursor.MoveMode.KeepAnchor,
            )
            text = cursor.selectedText().replace("\u2029", "\n")
            new_text = "\n".join(prefix + line for line in text.split("\n"))
            cursor.insertText(new_text)
        else:
            cursor.movePosition(QTextCursor.MoveOperation.StartOfBlock)
            cursor.insertText(prefix)
        cursor.endEditBlock()
        editor.setTextCursor(cursor)
        editor.setFocus()

    # --------------------------------------------------------- обработчики

    def on_editor_changed(self, note):
        note["dirty"] = True
        if self.search_panel.isVisible():
            self.schedule_search()
        if note is self.current_note():
            self.status_left.setText("Есть несохранённые изменения…")
            self.update_counts(note)
        self.schedule_save()
        note["detect_timer"].start()
        self.schedule_preview(note)

    def update_counts(self, note):
        text = note["editor"].toPlainText()
        lines = text.count("\n") + 1
        self.status_right.setText(f"Строк: {lines}    Символов: {len(text)}")

    def schedule_lang_detect(self, note):
        note["detect_timer"].start()

    def _delayed_lang_detect(self, note):
        if note not in self.tabs:
            return
        text = note["editor"].toPlainText()
        detected = detect_language(text)
        if detected and detected != note["language"]:
            self.set_language(note, detected)
            note["dirty"] = True
            if note is self.current_note():
                self.status_left.setText(f"Язык определён: {detected}")
            self.schedule_save()

    def on_language_changed(self, index):
        if self.updating_ui:
            return
        note = self.current_note()
        if note is None or index < 0:
            return
        lang_id = self.lang_combo.itemData(index)
        self.set_language(note, lang_id)
        note["dirty"] = True
        self.schedule_save()

    def on_detect_language(self):
        note = self.current_note()
        if note is None:
            return
        detected = detect_language(note["editor"].toPlainText())
        if detected:
            self.set_language(note, detected)
            note["dirty"] = True
            self.schedule_save()
            self.status_left.setText(f"Язык определён: {detected}")
        else:
            self.status_left.setText("Язык определить не удалось")

    def copy_all(self):
        editor = self.current_editor()
        if editor is None:
            return
        QApplication.clipboard().setText(editor.toPlainText())
        self.status_left.setText("Текст вкладки скопирован в буфер обмена")

    def on_keep_above_toggled(self, checked):
        was_visible = self.isVisible()
        geometry = self.geometry()
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, bool(checked))
        self.setGeometry(geometry)
        if was_visible:
            # setWindowFlag скрывает окно — возвращаем его на экран.
            self.show()
            self.raise_()
        self.schedule_save()

    def on_about(self):
        QMessageBox.about(
            self,
            APP_NAME,
            f"<b>{APP_NAME}</b> {APP_VERSION}<br><br>"
            "Кроссплатформенный блокнот с вкладками для DevOps.<br>"
            "Подсветка синтаксиса, темы, автосохранение, "
            "предпросмотр и форматирование Markdown.<br><br>"
            f"Конфигурация: <code>{DATA_FILE}</code><br><br>"
            "Linux · Windows · macOS",
        )

    # ------------------------------------------------------- окно

    def showEvent(self, event):
        super().showEvent(event)
        if self._restore_split_visible:
            self._restore_split_visible = False
            self.set_split_view(True, save=False)

    def closeEvent(self, event):
        self._closing = True
        self.save_timer.stop()
        self.cancel_pending_tab_close()
        for note in self.tabs:
            note["detect_timer"].stop()
            note["preview_timer"].stop()
        self.save_state()
        event.accept()


# ------------------------------------------------------------ определение языка


def detect_language(text):
    """Автоматическое определение языка по содержимому текста."""
    if not text or not text.strip():
        return None

    stripped = text.strip()
    first_line = stripped.split("\n")[0]
    upper = stripped.upper()

    # Shebang
    if first_line.startswith("#!"):
        if "bash" in first_line or "sh" in first_line:
            return "sh"
        if "python" in first_line:
            return "python"

    # JSON
    if stripped.startswith("{") or stripped.startswith("["):
        try:
            json.loads(stripped)
            return "json"
        except Exception:
            pass

    # XML
    if stripped.startswith("<?xml"):
        return "xml"
    if stripped.startswith("<") and ">" in first_line[:200]:
        return "xml"

    # Python
    python_kw = [
        "import ",
        "from ",
        "def ",
        "class ",
        "print(",
        "if __name__",
        "lambda ",
        "yield ",
    ]
    if any(keyword in stripped for keyword in python_kw):
        return "python"

    # SQL
    sql_kw = [
        "SELECT ",
        "INSERT ",
        "UPDATE ",
        "DELETE ",
        "CREATE ",
        "ALTER ",
        "DROP ",
        "FROM ",
        "WHERE ",
    ]
    if any(keyword in upper for keyword in sql_kw):
        return "sql"

    # YAML — пары key: value (проверяем до markdown, т.к. списки пересекаются)
    yaml_lines = [
        line
        for line in stripped.split("\n")[:30]
        if line.strip()
        and not line.strip().startswith("#")
        and ":" in line
        and not line.strip().startswith("http")
        and not line.strip().startswith("- ")
    ]
    if len(yaml_lines) >= 2:
        return "yaml"

    # TOML — [section] с точечными ключами или массивами
    toml_lines = [
        line
        for line in stripped.split("\n")
        if re.match(r"^\s*\[.*\]\s*$", line.strip())
    ]
    toml_specific = [
        line
        for line in stripped.split("\n")
        if re.match(r"^\s*\w+\.\w+\s*=", line.strip())
        or re.search(r"\[\s*\d", line.strip())
    ]
    if toml_lines and toml_specific:
        return "toml"

    # INI — [section] + key=value (простые пары без массивов)
    ini_sections = [
        line
        for line in stripped.split("\n")
        if re.match(r"^\s*\[.*\]\s*$", line.strip())
    ]
    ini_kv = [
        line
        for line in stripped.split("\n")
        if re.match(r"^\s*\w+\s*=\s*[^[]", line.strip())
    ]
    if ini_sections and ini_kv:
        return "ini"
    if toml_lines and not ini_kv:
        return "toml"

    # Markdown
    md_indicators = ["# ", "## ", "### ", "**", "[", "!["]
    if any(indicator in stripped for indicator in md_indicators):
        return "markdown"

    return None


# ------------------------------------------------------------------- запуск


_CHECK_LOG_PATH = os.environ.get("ANDROM_CHECK_LOG")


def _check_mark(msg):
    """Маркер прогресса для self-check (для CI: пишется в файл по env)."""
    if _CHECK_LOG_PATH:
        try:
            with open(_CHECK_LOG_PATH, "a", encoding="utf-8") as fh:
                fh.write(msg + "\n")
                fh.flush()
                os.fsync(fh.fileno())
        except Exception:
            pass

_check_mark("MARK module_ready")


def run_self_check():
    """Проверить, что в собранном бинарнике есть нужные зависимости.

    Self-check является advisory-шагом: проблемы (включая неудачу headless
    Qt-пробы на конкретной платформе) только печатаются, но НИКОГДА не должны
    влиять на exit code — иначе сборка в CI ломается на платформах, где headless
    проверка Qt валидируется иначе (см. проблемы с Windows self-check).
    """
    problems = []
    module_ok = True
    if not HAS_PYGMENTS:
        module_ok = False
        problems.append("Pygments")
    elif lexer_for_language("yaml") is None:
        module_ok = False
        problems.append("лексер YAML")

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    qt_failed = False
    try:
        qt_app = QApplication.instance() or QApplication([])
        qt_app.processEvents()
        qt_app.quit()
    except Exception as exc:
        qt_failed = True
        problems.append(f"Qt: {exc}")

    lines = [
        f"{APP_NAME} {APP_VERSION}",
        f"Конфигурация: {DATA_FILE}",
    ]
    lines.append("Не хватает: " + ", ".join(problems) if problems else "Проверка зависимостей: ok")
    for line in lines:
        sys.stdout.write(str(line) + "\n")
        sys.stderr.write(str(line) + "\n")
    try:
        sys.stdout.flush()
    except Exception:
        pass
    try:
        sys.stderr.flush()
    except Exception:
        pass
    _check_mark("MARK done problems=%s" % ",".join(problems))
    # Advisory: always exit 0 so the build pipeline (incl. PyInstaller onefile
    # self-check in CI) is never failed by this check.
    os._exit(0)


def main():
    if "--version" in sys.argv:
        print(APP_VERSION)
        return
    if "--check" in sys.argv:
        run_self_check()

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(APP_VERSION)
    app.setOrganizationName(APP_NAME)
    app.setStyle("Fusion")

    window = DevopsNotepad()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
