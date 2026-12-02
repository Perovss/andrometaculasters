#!/usr/bin/env python3
"""Andrometaculasters — блокнот с вкладками для буферного текста DevOps.

Данные хранятся в ~/.config/andrometaculasters/notes.json и сохраняются
автоматически через короткий таймер (и при закрытии окна).
"""

import html
import json
import os
import re
import sys
import tempfile
import uuid
from datetime import datetime
from pathlib import Path

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("GtkSource", "300")

from gi.repository import Gtk, Gdk, GtkSource, GLib, Pango  # noqa: E402

try:
    import markdown
    HAS_MARKDOWN = True
except ImportError:  # Markdown-просмотр необязателен
    markdown = None
    HAS_MARKDOWN = False

# WebKit2 бывает 4.1 (Ubuntu 24.04) и 4.0 (более старые выпуски).
WebKit2 = None
for _webkit_version in ("4.1", "4.0"):
    try:
        gi.require_version("WebKit2", _webkit_version)
        from gi.repository import WebKit2  # noqa: E402,F401
        break
    except (ValueError, ImportError):
        WebKit2 = None

HAS_WEBKIT = WebKit2 is not None
PREVIEW_AVAILABLE = HAS_WEBKIT and HAS_MARKDOWN
MARKDOWN_EXTENSIONS = ["extra", "sane_lists", "nl2br"]

APP_NAME = "Andrometaculasters"
APP_VERSION = "1.1.0"
CONFIG_DIR = Path(GLib.get_user_config_dir()) / "andrometaculasters"
DATA_FILE = CONFIG_DIR / "notes.json"
AUTOSAVE_DELAY_MS = 700

# (пункт меню, id языка GtkSource; None = обычный текст)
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

# Палитра цветов для вкладок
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


def available_languages():
    """Оставляем только те языки, которые реально есть в системе."""
    manager = GtkSource.LanguageManager.get_default()
    installed = set(manager.get_language_ids() or [])
    return [(label, lang_id) for label, lang_id in LANGUAGE_VARIANTS
            if lang_id is None or lang_id in installed]


def system_prefers_dark():
    """Определяем, тёмная ли сейчас системная тема."""
    settings = Gtk.Settings.get_default()
    if settings.get_property("gtk-application-prefer-dark-theme"):
        return True
    theme_name = (settings.get_property("gtk-theme-name") or "").lower()
    return "dark" in theme_name


def scheme_for_theme(dark):
    """Схема подсветки GtkSourceView под светлую/тёмную тему."""
    manager = GtkSource.StyleSchemeManager.get_default()
    candidates = ("Yaru-dark", "solarized-dark", "oblivion", "cobalt") if dark \
        else ("Yaru", "solarized-light", "classic", "tango")
    for scheme_id in candidates:
        scheme = manager.get_scheme(scheme_id)
        if scheme:
            return scheme
    return None


def detect_language(text):
    """Автоматическое определение языка по содержимому текста."""
    if not text or not text.strip():
        return None

    stripped = text.strip()
    first_line = stripped.split('\n')[0]
    upper = stripped.upper()

    # Shebang
    if first_line.startswith('#!'):
        if 'bash' in first_line or 'sh' in first_line:
            return 'sh'
        if 'python' in first_line:
            return 'python'

    # JSON
    if stripped.startswith('{') or stripped.startswith('['):
        try:
            json.loads(stripped)
            return 'json'
        except Exception:
            pass

    # XML
    if stripped.startswith('<?xml'):
        return 'xml'
    if stripped.startswith('<') and '>' in first_line[:200]:
        return 'xml'

    # Python
    python_kw = ['import ', 'from ', 'def ', 'class ', 'print(',
                 'if __name__', 'lambda ', 'yield ']
    if any(kw in stripped for kw in python_kw):
        return 'python'

    # SQL
    sql_kw = ['SELECT ', 'INSERT ', 'UPDATE ', 'DELETE ',
              'CREATE ', 'ALTER ', 'DROP ', 'FROM ', 'WHERE ']
    if any(kw in upper for kw in sql_kw):
        return 'sql'

    # YAML — пары key: value (проверяем до markdown, т.к. - списки пересекаются)
    yaml_lines = [l for l in stripped.split('\n')[:30]
                  if l.strip() and not l.strip().startswith('#')
                  and ':' in l and not l.strip().startswith('http')
                  and not l.strip().startswith('- ')]
    if len(yaml_lines) >= 2:
        return 'yaml'

    # TOML — [section] с точечными ключами или массивами
    toml_lines = [l for l in stripped.split('\n')
                  if re.match(r'^\s*\[.*\]\s*$', l.strip())]
    toml_specific = [l for l in stripped.split('\n')
                     if re.match(r'^\s*\w+\.\w+\s*=', l.strip())
                     or re.search(r'\[\s*\d', l.strip())]
    if toml_lines and toml_specific:
        return 'toml'

    # INI — [section] + key=value (простые пары без массивов)
    ini_sections = [l for l in stripped.split('\n')
                    if re.match(r'^\s*\[.*\]\s*$', l.strip())]
    ini_kv = [l for l in stripped.split('\n')
              if re.match(r'^\s*\w+\s*=\s*[^[]', l.strip())]
    if ini_sections and ini_kv:
        return 'ini'
    if toml_lines and not ini_kv:
        return 'toml'

    # Markdown
    md_indicators = ['# ', '## ', '### ', '**', '[', '![']
    if any(ind in stripped for ind in md_indicators):
        return 'markdown'

    return None


def markdown_palette(dark):
    """Цвета для HTML-предпросмотра Markdown под текущую тему."""
    if dark:
        return {
            "bg": "#262626",
            "fg": "#f7f7f7",
            "muted": "#b0afac",
            "border": "#3d3d3d",
            "code_bg": "#1e1e1e",
            "link": "#62a0ea",
            "quote": "#5e5e5e",
        }
    return {
        "bg": "#fcfcfc",
        "fg": "#111111",
        "muted": "#5e5c64",
        "border": "#d0d0d0",
        "code_bg": "#f0f0f0",
        "link": "#1c71d8",
        "quote": "#cccccc",
    }


def render_markdown_document(text, palette, dark):
    """Собрать самодостаточный HTML-документ из Markdown."""
    source = text or ""
    try:
        body = markdown.markdown(
            source,
            extensions=MARKDOWN_EXTENSIONS,
            output_format="html5",
        )
    except Exception as exc:  # кривой Markdown не должен ломать предпросмотр
        body = f"<pre>{html.escape(source)}</pre>"
        print(f"Ошибка разбора Markdown: {exc}", file=sys.stderr)

    # чек-листы вида «- [ ]» и «- [x]»
    body = re.sub(r"<li>\s*\[ \]\s*",
                  '<li><input type="checkbox" disabled> ', body)
    body = re.sub(r"<li>\s*\[[xX]\]\s*",
                  '<li><input type="checkbox" checked disabled> ', body)

    if not body.strip():
        body = '<p class="empty">Пустой документ</p>'

    scheme = "dark" if dark else "light"
    return f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
:root {{ color-scheme: {scheme}; }}
* {{ box-sizing: border-box; }}
html, body {{ margin: 0; padding: 0; background: {palette['bg']}; color: {palette['fg']}; }}
body {{
    font-family: Ubuntu, Cantarell, "DejaVu Sans", sans-serif;
    font-size: 15px;
    line-height: 1.6;
    padding: 18px 22px 48px;
    overflow-wrap: break-word;
}}
h1, h2, h3, h4, h5, h6 {{ margin: 1.2em 0 0.5em; font-weight: 600; line-height: 1.25; }}
h1 {{ font-size: 1.8em; border-bottom: 1px solid {palette['border']}; padding-bottom: 0.25em; }}
h2 {{ font-size: 1.45em; border-bottom: 1px solid {palette['border']}; padding-bottom: 0.2em; }}
h3 {{ font-size: 1.2em; }}
p {{ margin: 0.65em 0; }}
a {{ color: {palette['link']}; text-decoration: none; }}
a:hover {{ text-decoration: underline; }}
code {{
    font-family: "Ubuntu Mono", "DejaVu Sans Mono", monospace;
    background: {palette['code_bg']};
    padding: 0.15em 0.35em;
    border-radius: 4px;
    font-size: 0.9em;
}}
pre {{
    background: {palette['code_bg']};
    border: 1px solid {palette['border']};
    border-radius: 8px;
    padding: 12px 14px;
    overflow-x: auto;
    margin: 0.8em 0;
}}
pre code {{ background: transparent; padding: 0; border-radius: 0; font-size: 0.9em; }}
blockquote {{
    margin: 0.8em 0;
    padding: 0.2em 1em;
    border-left: 4px solid {palette['quote']};
    color: {palette['muted']};
}}
ul, ol {{ margin: 0.5em 0; padding-left: 1.6em; }}
li {{ margin: 0.25em 0; }}
table {{ border-collapse: collapse; margin: 0.9em 0; max-width: 100%; }}
th, td {{ border: 1px solid {palette['border']}; padding: 6px 10px; text-align: left; vertical-align: top; }}
th {{ background: {palette['code_bg']}; font-weight: 600; }}
hr {{ border: none; border-top: 1px solid {palette['border']}; margin: 1.4em 0; }}
img {{ max-width: 100%; height: auto; }}
input[type="checkbox"] {{ margin-right: 0.45em; vertical-align: middle; }}
.empty {{ color: {palette['muted']}; font-style: italic; }}
</style>
</head>
<body>
{body}
</body>
</html>"""


class DevopsNotepad:
    def __init__(self):
        self.languages = available_languages()
        self.lang_ids = [lang_id or "" for _, lang_id in self.languages]
        self.tabs = []
        self.save_timer = None
        self.lang_detect_timer = None
        self.updating_ui = False
        self.theme = "system"
        self.font_size = 12
        self._loading_state = False

        state = self.load_state()
        self.build_ui(state)
        for tab_data in state["tabs"]:
            self.add_tab(
                title=tab_data.get("title") or "Буфер",
                content=tab_data.get("content", ""),
                language=tab_data.get("language", "yaml"),
                color=tab_data.get("color"),
                select=False,
            )
        if not self.tabs:
            self.add_tab(title="Буфер 1", content="", language="", select=False)

        self.window.show_all()
        page = min(max(int(state.get("active", 0)), 0), len(self.tabs) - 1)
        self.notebook.set_current_page(page)
        self.on_switch_page(self.notebook, self.notebook.get_nth_page(page), page)

    # ------------------------------------------------------------------ данные

    def load_state(self):
        default = {
            "tabs": [],
            "active": 0,
            "keep_above": False,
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
            with DATA_FILE.open("r", encoding="utf-8") as fh:
                loaded = json.load(fh)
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
            print(f"Не удалось прочитать {DATA_FILE}: {exc}. "
                  f"Старый файл сохранён как {backup}", file=sys.stderr)
        return default

    def save_state(self):
        """Атомарная запись; файл с возможными токенами доступен только владельцу."""
        try:
            CONFIG_DIR.mkdir(parents=True, exist_ok=True)
            ordered_pages = [self.notebook.get_nth_page(i)
                             for i in range(self.notebook.get_n_pages())]
            tabs = []
            for page in ordered_pages:
                note = next((n for n in self.tabs if n["page"] == page), None)
                if note is None:
                    continue
                buf = note["buffer"]
                tabs.append({
                    "id": note["id"],
                    "title": note["title"],
                    "content": buf.get_text(buf.get_start_iter(),
                                            buf.get_end_iter(), False),
                    "language": note["language"] or "",
                    "color": note.get("color") or "",
                })

            x, y = self.window.get_position()
            width, height = self.window.get_size()
            state = {
                "version": 1,
                "saved_at": datetime.now().isoformat(timespec="seconds"),
                "tabs": tabs,
                "active": self.notebook.get_current_page(),
                "keep_above": self.keep_button.get_active(),
                "theme": self.theme,
                "font_size": self.font_size,
                "width": width,
                "height": height,
                "x": x,
                "y": y,
            }

            fd, tmp_path = tempfile.mkstemp(prefix="notes-", suffix=".tmp",
                                            dir=str(CONFIG_DIR))
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    json.dump(state, fh, ensure_ascii=False, indent=2)
                    fh.flush()
                    os.fsync(fh.fileno())
                os.chmod(tmp_path, 0o600)
                os.replace(tmp_path, DATA_FILE)
            finally:
                if os.path.exists(tmp_path):
                    os.unlink(tmp_path)

            for note in self.tabs:
                note["dirty"] = False
            if self.save_timer is not None:
                GLib.source_remove(self.save_timer)
                self.save_timer = None
            self.status_left.set_text("Сохранено в " +
                                      datetime.now().strftime("%H:%M:%S"))
            self.headerbar.set_subtitle(f"{len(self.tabs)} вкладок")
        except Exception as exc:
            self.status_left.set_text(f"Ошибка сохранения: {exc}")
            print(f"Ошибка сохранения: {exc}", file=sys.stderr)

    def schedule_save(self):
        if self.save_timer is not None:
            GLib.source_remove(self.save_timer)
        self.save_timer = GLib.timeout_add(AUTOSAVE_DELAY_MS, self._delayed_save)

    def _delayed_save(self):
        self.save_timer = None
        self.save_state()
        return False

    def schedule_lang_detect(self, note):
        """Запланировать автоопределение языка после паузы в вводе."""
        if self.lang_detect_timer is not None:
            GLib.source_remove(self.lang_detect_timer)
        self.lang_detect_timer = GLib.timeout_add(1500,
                                                  self._delayed_lang_detect,
                                                  note)

    def _delayed_lang_detect(self, note):
        self.lang_detect_timer = None
        text = note["buffer"].get_text(
            note["buffer"].get_start_iter(),
            note["buffer"].get_end_iter(), False)
        detected = detect_language(text)
        if detected and detected != note["language"]:
            lang_obj = self.find_language(detected)
            note["buffer"].set_language(lang_obj)
            note["buffer"].set_highlight_syntax(True)
            note["language"] = detected
            note["dirty"] = True
            # обновить комбо-бокс если эта вкладка активна
            if note == self.current_note():
                self.updating_ui = True
                try:
                    idx = self.lang_ids.index(detected) \
                        if detected in self.lang_ids else 0
                    self.lang_combo.set_active(idx)
                finally:
                    self.updating_ui = False
        return False

    # --------------------------------------------------------------------- UI

    def build_ui(self, state):
        self.window = Gtk.Window(type=Gtk.WindowType.TOPLEVEL)
        self.window.set_title(APP_NAME)
        Gtk.Window.set_default_icon_name("accessories-text-editor")
        self.window.set_default_size(int(state.get("width", 900)),
                                     int(state.get("height", 620)))
        if state.get("x") is not None and state.get("y") is not None:
            self.window.move(int(state["x"]), int(state["y"]))

        self.headerbar = Gtk.HeaderBar()
        self.headerbar.set_show_close_button(True)
        self.headerbar.set_title(APP_NAME)
        self.headerbar.set_subtitle("")

        new_btn = self.icon_button("list-add-symbolic", "Новая вкладка (Ctrl+N)",
                                  self.on_new_tab)
        save_btn = self.icon_button("document-save-symbolic",
                                    "Сохранить сейчас (Ctrl+S)", lambda *_: self.save_state())
        copy_btn = self.icon_button("edit-copy-symbolic",
                                    "Скопировать текст вкладки (Ctrl+Shift+C)",
                                    lambda *_: self.copy_all())
        about_btn = self.icon_button("help-about-symbolic",
                                     "О программе", lambda *_: self.on_about())
        detect_btn = self.icon_button("edit-find-symbolic",
                                      "Определить язык",
                                      lambda *_: self.on_detect_language())
        self.md_button = self.build_markdown_menu()
        self.preview_button = Gtk.ToggleButton()
        self.preview_button.set_image(Gtk.Image.new_from_icon_name(
            "view-reveal-symbolic", Gtk.IconSize.BUTTON))
        self.preview_button.set_tooltip_text("Предпросмотр Markdown (Ctrl+M)")
        if not PREVIEW_AVAILABLE:
            self.preview_button.set_sensitive(False)
            self.preview_button.set_tooltip_text(
                "Предпросмотр недоступен: нужны WebKit2 и python3-markdown")
        self.preview_button.connect("toggled", self.on_preview_toggled)

        self.headerbar.pack_start(new_btn)
        self.headerbar.pack_start(save_btn)
        self.headerbar.pack_start(copy_btn)
        self.headerbar.pack_start(about_btn)
        self.headerbar.pack_start(detect_btn)
        self.headerbar.pack_start(self.md_button)
        self.headerbar.pack_start(self.preview_button)

        self.title_entry = Gtk.Entry()
        self.title_entry.set_width_chars(16)
        self.title_entry.set_tooltip_text("Название вкладки (F2)")
        self.title_entry.connect("changed", self.on_title_changed)
        self.headerbar.set_custom_title(self.title_entry)

        self.lang_combo = Gtk.ComboBoxText()
        for label, _ in self.languages:
            self.lang_combo.append_text(label)
        self.lang_combo.set_tooltip_text("Подсветка синтаксиса")
        self.lang_combo.connect("changed", self.on_language_changed)
        self.headerbar.pack_end(self.lang_combo)

        self.theme_combo = Gtk.ComboBoxText()
        for label in ("Системная", "Светлая", "Тёмная"):
            self.theme_combo.append_text(label)
        self.theme_combo.set_tooltip_text("Тема приложения")
        self.theme_combo.connect("changed", self.on_theme_changed)
        self.headerbar.pack_end(self.theme_combo)

        self.font_combo = Gtk.ComboBoxText()
        font_sizes = (9, 10, 11, 12, 14, 16, 18, 20, 24)
        for size in font_sizes:
            self.font_combo.append_text(str(size))
        saved_font = int(state.get("font_size", 12))
        self.font_combo.set_active(font_sizes.index(saved_font)
                                   if saved_font in font_sizes else 3)
        self.font_combo.set_tooltip_text("Размер шрифта")
        self.font_combo.connect("changed", self.on_font_changed)
        self.headerbar.pack_end(self.font_combo)

        self.keep_button = Gtk.ToggleButton()
        self.keep_button.set_image(Gtk.Image.new_from_icon_name(
            "go-top-symbolic", Gtk.IconSize.BUTTON))
        self.keep_button.set_tooltip_text("Окно поверх всех (стикер)")
        self.keep_button.connect("toggled", self.on_keep_above_toggled)
        self.keep_button.set_active(bool(state.get("keep_above", False)))
        self.headerbar.pack_end(self.keep_button)
        self.window.set_titlebar(self.headerbar)

        self.settings = Gtk.Settings.get_default()
        self.css_provider = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(),
            self.css_provider,
            Gtk.STYLE_PROVIDER_PRIORITY_USER,
        )

        # Восстанавливаем тему из сохранённого состояния
        saved_theme = state.get("theme", "system")
        self._loading_state = True
        theme_map = {"system": 0, "light": 1, "dark": 2}
        self.theme_combo.set_active(theme_map.get(saved_theme, 0))
        self._loading_state = False
        self.apply_theme(saved_theme)
        self.apply_font_size(state.get("font_size", 12))

        self.notebook = Gtk.Notebook()
        self.notebook.set_scrollable(True)
        self.notebook.connect("switch-page", self.on_switch_page)

        self.status_left = Gtk.Label(label="Готово")
        self.status_left.set_xalign(0.0)
        self.status_right = Gtk.Label(label="")
        self.status_right.set_xalign(1.0)
        status_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        status_box.set_border_width(4)
        status_box.get_style_context().add_class("status-bar")
        status_box.pack_start(self.status_left, True, True, 0)
        status_box.pack_start(self.status_right, False, False, 0)

        main_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        main_box.pack_start(self.notebook, True, True, 0)
        main_box.pack_start(status_box, False, False, 0)
        self.window.add(main_box)

        accel = Gtk.AccelGroup()
        for spec, handler in (
            ("<Control>n", self.on_new_tab),
            ("<Control>s", lambda *_: self.save_state()),
            ("<Control>w", self.on_close_current),
            ("<Control><Shift>c", lambda *_: self.copy_all()),
            ("<Control>Page_Up", self.on_prev_tab),
            ("<Control>Page_Down", self.on_next_tab),
            ("<Control>m", self.on_toggle_preview),
            ("<Control>b", self.on_md_bold),
            ("<Control>i", self.on_md_italic),
            ("<Control>k", self.on_md_link),
            ("F2", self.on_rename),
            ("<Control>q", self.on_quit),
        ):
            keyval, modifier = Gtk.accelerator_parse(spec)
            accel.connect(keyval, modifier, 0, handler)
        self.accel_group = accel
        self.window.add_accel_group(accel)

        self.window.connect("delete-event", self.on_delete)
        self.window.connect("destroy", Gtk.main_quit)

    @staticmethod
    def icon_button(icon_name, tooltip, handler):
        button = Gtk.Button.new_from_icon_name(icon_name, Gtk.IconSize.BUTTON)
        button.set_tooltip_text(tooltip)
        button.connect("clicked", handler)
        return button

    def build_markdown_menu(self):
        """Кнопка с быстрыми действиями форматирования Markdown."""
        button = Gtk.MenuButton()
        button.set_image(Gtk.Image.new_from_icon_name(
            "format-text-bold-symbolic", Gtk.IconSize.BUTTON))
        button.set_tooltip_text("Форматирование Markdown")

        popover = Gtk.Popover()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        box.set_border_width(6)

        def add_action(label, callback, tooltip=None):
            item = Gtk.Button(label=label)
            item.set_relief(Gtk.ReliefStyle.NONE)
            item.set_halign(Gtk.Align.FILL)
            if tooltip:
                item.set_tooltip_text(tooltip)
            item.connect(
                "clicked",
                lambda *_, cb=callback, pop=popover: (cb(), pop.popdown()),
            )
            box.pack_start(item, False, False, 0)

        def add_separator():
            sep = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
            box.pack_start(sep, False, False, 4)

        add_action("Полужирный", lambda: self.md_insert("**", "**", "жирный"),
                   "Ctrl+B")
        add_action("Курсив", lambda: self.md_insert("*", "*", "курсив"),
                   "Ctrl+I")
        add_action("Зачёркнутый",
                   lambda: self.md_insert("~~", "~~", "зачёркнутый"))
        add_separator()
        add_action("Заголовок", lambda: self.md_prefix_lines("# "))
        add_action("Список", lambda: self.md_prefix_lines("- "))
        add_action("Нумерованный список",
                   lambda: self.md_prefix_lines("1. "))
        add_action("Цитата", lambda: self.md_prefix_lines("> "))
        add_separator()
        add_action("Ссылка", lambda: self.md_insert("[", "](https://)", "текст"),
                   "Ctrl+K")
        add_action("Код", lambda: self.md_insert("`", "`", "код"))
        add_action("Блок кода", lambda: self.md_insert("```\n", "\n```", ""))
        add_action("Горизонтальная линия",
                   lambda: self.md_insert("\n---\n", "", ""))

        box.show_all()
        popover.add(box)
        button.set_popover(popover)
        self.md_popover = popover
        return button

    # ------------------------------------------------------------------ вкладки

    def add_tab(self, title="Буфер", content="", language="yaml", color=None,
                select=True):
        buffer = GtkSource.Buffer()
        scheme = self.current_scheme()
        if scheme:
            buffer.set_style_scheme(scheme)
            self.reapply_css()
        lang_obj = self.find_language(language)
        buffer.set_language(lang_obj)
        buffer.set_highlight_syntax(lang_obj is not None)
        buffer.set_text(content or "")

        view = GtkSource.View.new_with_buffer(buffer)
        view.set_monospace(True)
        view.set_show_line_numbers(True)
        view.set_highlight_current_line(True)
        view.set_auto_indent(True)
        view.set_insert_spaces_instead_of_tabs(True)
        view.set_tab_width(2)
        view.set_left_margin(8)
        view.set_right_margin(8)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scrolled.add(view)

        # Предпросмотр создаётся лениво — только когда его включат для вкладки.
        paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        paned.set_wide_handle(True)
        paned.pack1(scrolled, resize=True, shrink=False)
        paned.show_all()

        note = {
            "id": uuid.uuid4().hex,
            "title": title,
            "language": language or "",
            "color": color or TAB_COLORS[len(self.tabs) % len(TAB_COLORS)],
            "buffer": buffer,
            "view": view,
            "scrolled": scrolled,
            "preview": None,
            "paned": paned,
            "page": paned,
            "show_preview": False,
            "preview_dirty": True,
            "preview_timer": None,
            "dirty": False,
        }
        label_box = self.make_tab_label(note)
        self.notebook.append_page(paned, label_box)
        buffer.connect("changed", self.on_buffer_changed, note)
        self.tabs.append(note)

        if select:
            self.notebook.set_current_page(self.notebook.page_num(paned))
            self.on_switch_page(self.notebook, paned,
                                self.notebook.get_current_page())
        return note

    def make_tab_label(self, note):
        label = Gtk.Label(label=note["title"])
        label.set_xalign(0.0)
        label.set_hexpand(True)
        label.set_ellipsize(Pango.EllipsizeMode.NONE)  # не обрезать название
        label.connect("button-press-event", self.on_label_clicked, note)

        close_btn = Gtk.Button.new_from_icon_name("window-close-symbolic",
                                                  Gtk.IconSize.MENU)
        close_btn.set_relief(Gtk.ReliefStyle.NONE)
        close_btn.set_tooltip_text("Закрыть вкладку (Ctrl+W)")
        close_btn.connect("clicked", lambda *_: self.close_tab(note))

        inner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        inner.set_halign(Gtk.Align.FILL)
        inner.pack_start(label, True, True, 0)
        inner.pack_start(close_btn, False, False, 0)

        # цветной фон самой вкладки
        tab_box = Gtk.EventBox()
        rgba = Gdk.RGBA()
        rgba.parse(note.get("color", "#7f7f7f"))
        tab_box.override_background_color(Gtk.StateFlags.NORMAL, rgba)
        tab_box.add(inner)
        tab_box.show_all()

        note["label"] = label
        note["tab_box"] = tab_box
        return tab_box

    def _refresh_tab_background(self, note):
        """Перерисовать цветной фон вкладки после смены цвета."""
        tab_box = note.get("tab_box")
        if tab_box is None:
            return
        rgba = Gdk.RGBA()
        rgba.parse(note.get("color", "#7f7f7f"))
        tab_box.override_background_color(Gtk.StateFlags.NORMAL, rgba)
        tab_box.queue_draw()
        self.notebook.queue_draw()

    def find_language(self, lang_id):
        if not lang_id:
            return None
        return GtkSource.LanguageManager.get_default().get_language(lang_id)

    # ------------------------------------------------------------- markdown

    def is_dark(self):
        if self.theme == "dark":
            return True
        if self.theme == "light":
            return False
        return system_prefers_dark()

    def ensure_preview(self, note):
        """Создать WebView предпросмотра при первом включении для вкладки."""
        preview = note.get("preview")
        if preview is not None:
            return preview
        if not PREVIEW_AVAILABLE:
            return None
        preview = WebKit2.WebView()
        settings = preview.get_settings()
        settings.set_enable_javascript(False)
        settings.set_enable_plugins(False)
        settings.set_enable_developer_extras(False)
        preview.connect("decide-policy", self.on_preview_decide_policy)
        preview.set_size_request(320, -1)
        note["paned"].pack2(preview, resize=False, shrink=False)
        note["preview"] = preview
        preview.show_all()
        return preview

    def refresh_preview(self, note):
        """Перерисовать HTML-предпросмотр текущего содержимого вкладки."""
        preview = note.get("preview")
        if preview is None:
            return
        buf = note["buffer"]
        text = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False)
        dark = self.is_dark()
        palette = markdown_palette(dark)
        rgba = Gdk.RGBA()
        rgba.parse(palette["bg"])
        preview.set_background_color(rgba)
        preview.load_html(render_markdown_document(text, palette, dark),
                          "file:///")
        note["preview_dirty"] = False

    def schedule_preview(self, note):
        """Обновить предпросмотр с небольшой задержкой после ввода."""
        if note.get("preview") is None:
            return
        note["preview_dirty"] = True
        if not note.get("show_preview"):
            return
        if note.get("preview_timer") is not None:
            GLib.source_remove(note["preview_timer"])
        note["preview_timer"] = GLib.timeout_add(
            300, self._delayed_preview, note)

    def _delayed_preview(self, note):
        note["preview_timer"] = None
        if note.get("show_preview"):
            self.refresh_preview(note)
        return False

    def on_preview_toggled(self, button):
        if self.updating_ui:
            return
        note = self.current_note()
        if note is None:
            return
        show = button.get_active()
        note["show_preview"] = show
        if show:
            preview = self.ensure_preview(note)
            if preview is None:
                button.set_active(False)
                return
            width = max(self.window.get_size()[0], 640)
            note["paned"].set_position(max(260, width // 2))
            preview.show()
            self.refresh_preview(note)
            self.status_left.set_text("Предпросмотр Markdown включён")
        else:
            preview = note.get("preview")
            if preview is not None:
                preview.hide()
            self.status_left.set_text("Предпросмотр Markdown выключен")

    def on_toggle_preview(self, *_):
        if not self.preview_button.get_sensitive():
            return True
        self.preview_button.set_active(not self.preview_button.get_active())
        return True

    def on_md_bold(self, *_):
        self.md_insert("**", "**", "жирный")
        return True

    def on_md_italic(self, *_):
        self.md_insert("*", "*", "курсив")
        return True

    def on_md_link(self, *_):
        self.md_insert("[", "](https://)", "текст")
        return True

    def on_preview_decide_policy(self, webview, decision, decision_type):
        """Внешние ссылки открываем в системном браузере, а не внутри окна."""
        try:
            if decision_type == WebKit2.PolicyDecisionType.NAVIGATION_ACTION:
                action = decision.get_navigation_action()
                uri = action.get_request().get_uri()
                if uri and not uri.startswith(("file:", "about:")):
                    try:
                        Gtk.show_uri_on_window(self.window, uri,
                                               Gdk.CURRENT_TIME)
                    except Exception:
                        pass
                    return True
        except Exception:
            pass
        return False

    def md_insert(self, before, after=None, placeholder=""):
        """Обернуть выделение или вставить пару маркеров Markdown."""
        note = self.current_note()
        if note is None:
            return
        after = before if after is None else after
        buf = note["buffer"]
        buf.begin_user_action()
        try:
            if buf.get_has_selection():
                start, end = buf.get_selection_bounds()
                selected = buf.get_text(start, end, False)
                buf.delete(start, end)
                buf.insert(start, before + selected + after)
            else:
                offset = buf.get_iter_at_mark(buf.get_insert()).get_offset()
                buf.insert(buf.get_iter_at_offset(offset),
                           before + placeholder + after)
                start = buf.get_iter_at_offset(offset + len(before))
                end = buf.get_iter_at_offset(
                    offset + len(before) + len(placeholder))
                buf.select_range(start, end)
        finally:
            buf.end_user_action()
        note["view"].grab_focus()

    def md_prefix_lines(self, prefix):
        """Добавить префикс к каждой выделенной строке (или к текущей)."""
        note = self.current_note()
        if note is None:
            return
        buf = note["buffer"]
        buf.begin_user_action()
        try:
            if buf.get_has_selection():
                start, end = buf.get_selection_bounds()
                start.set_line_offset(0)
                if not end.ends_line():
                    end.forward_to_line_end()
                text = buf.get_text(start, end, False)
                new_text = "\n".join(
                    prefix + line for line in text.split("\n"))
                buf.delete(start, end)
                buf.insert(start, new_text)
            else:
                pos = buf.get_iter_at_mark(buf.get_insert())
                line_start = pos.copy()
                line_start.set_line_offset(0)
                buf.insert(line_start, prefix)
        finally:
            buf.end_user_action()
        note["view"].grab_focus()

    def current_note(self):
        page = self.notebook.get_nth_page(self.notebook.get_current_page())
        return next((n for n in self.tabs if n["page"] == page), None)

    def close_tab(self, note):
        if note not in self.tabs:
            return
        if note.get("preview_timer") is not None:
            GLib.source_remove(note["preview_timer"])
            note["preview_timer"] = None
        if len(self.tabs) == 1:
            # Окно должно оставаться с рабочим буфером даже после Ctrl+W
            note["buffer"].set_text("")
            note["title"] = "Буфер 1"
            note["label"].set_text(note["title"])
            self.on_switch_page(self.notebook, note["page"], 0)
            self.schedule_save()
            return
        index = self.notebook.page_num(note["page"])
        self.notebook.remove_page(index)
        self.tabs.remove(note)
        if self.notebook.get_current_page() < 0:
            self.notebook.set_current_page(max(0, index - 1))
        self.on_switch_page(self.notebook,
                            self.notebook.get_nth_page(self.notebook.get_current_page()),
                            self.notebook.get_current_page())
        self.schedule_save()

    # --------------------------------------------------------------- обработчики

    def on_buffer_changed(self, buffer, note):
        note["dirty"] = True
        self.status_left.set_text("Есть несохранённые изменения…")
        self.update_counts(note)
        self.schedule_save()
        self.schedule_lang_detect(note)
        self.schedule_preview(note)

    def update_counts(self, note):
        buf = note["buffer"]
        text = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False)
        lines = text.count("\n") + 1
        self.status_right.set_text(f"Строк: {lines}    Символов: {len(text)}")

    def on_detect_language(self, *_):
        note = self.current_note()
        if note is None:
            return
        buf = note["buffer"]
        text = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False)
        detected = detect_language(text)
        if detected:
            lang_obj = self.find_language(detected)
            note["buffer"].set_language(lang_obj)
            note["buffer"].set_highlight_syntax(True)
            note["language"] = detected
            note["dirty"] = True
            self.updating_ui = True
            try:
                idx = self.lang_ids.index(detected) \
                    if detected in self.lang_ids else 0
                self.lang_combo.set_active(idx)
            finally:
                self.updating_ui = False
            self.status_left.set_text(f"Язык определён: {detected}")
            self.schedule_save()
        else:
            self.status_left.set_text("Не удалось определить язык")

    def on_switch_page(self, notebook, page, page_num):
        self.updating_ui = True
        try:
            note = next((n for n in self.tabs if n["page"] == page), None)
            if note is None:
                return
            self.title_entry.set_text(note["title"])
            combo_index = self.lang_ids.index(note["language"]) \
                if note["language"] in self.lang_ids else 0
            self.lang_combo.set_active(combo_index)
            self.update_counts(note)

            self.preview_button.set_sensitive(PREVIEW_AVAILABLE)
            preview = note.get("preview")
            if preview is not None:
                self.preview_button.set_active(
                    bool(note.get("show_preview")))
                if note.get("show_preview"):
                    preview.show()
                    if note.get("preview_dirty"):
                        self.refresh_preview(note)
                else:
                    preview.hide()
            else:
                note["show_preview"] = False
                self.preview_button.set_active(False)

            self.status_left.set_text("Есть несохранённые изменения…"
                                      if note["dirty"] else "Сохранено")
            self.headerbar.set_subtitle(f"{len(self.tabs)} вкладок · "
                                        f"{page_num + 1}/{len(self.tabs)}")
        finally:
            self.updating_ui = False

    def on_title_changed(self, entry):
        if self.updating_ui:
            return
        note = self.current_note()
        if note is None:
            return
        note["title"] = entry.get_text() or "Буфер"
        note["label"].set_text(note["title"])
        note["dirty"] = True
        self.schedule_save()

    def on_language_changed(self, combo):
        if self.updating_ui:
            return
        note = self.current_note()
        if note is None:
            return
        index = combo.get_active()
        if index < 0:
            return
        lang_id = self.lang_ids[index]
        note["language"] = lang_id
        lang_obj = self.find_language(lang_id)
        note["buffer"].set_language(lang_obj)
        note["buffer"].set_highlight_syntax(lang_obj is not None)
        note["dirty"] = True
        self.schedule_save()

    def on_keep_above_toggled(self, button):
        self.window.set_keep_above(button.get_active())
        self.schedule_save()

    def current_scheme(self):
        """Схема подсветки, соответствующая выбранной теме."""
        return scheme_for_theme(self.is_dark())

    def apply_theme(self, theme):
        self.theme = theme
        if theme == "dark":
            self.settings.set_property("gtk-application-prefer-dark-theme", True)
        elif theme == "light":
            self.settings.set_property("gtk-application-prefer-dark-theme", False)
        # для "system" не навязываем — берём системную тему
        scheme = self.current_scheme()
        for note in self.tabs:
            note["buffer"].set_style_scheme(scheme)
        self.apply_css()
        for note in self.tabs:
            if note.get("show_preview") and note.get("preview") is not None:
                self.refresh_preview(note)
        self.schedule_save()

    def text_color(self):
        """Яркий цвет текста, не зависящий от состояния окна."""
        return "#ffffff" if self.is_dark() else "#111111"

    def apply_css(self):
        color = self.text_color()
        css = f"""
GtkNotebook tab {{ padding: 2px 6px; margin: 0px; }}
GtkNotebook tab label {{ font-size: {self.font_size}px; }}

/* Yaru при потере фокуса делает текст полупрозрачным — держим контраст. */
textview text,
textview text:backdrop,
.view text,
.view text:backdrop {{
    color: {color};
}}
notebook tab label,
notebook tab label:backdrop {{
    color: {color};
}}
.status-bar label,
.status-bar label:backdrop {{
    color: {color};
}}
"""
        self.css_provider.load_from_data(css.encode("utf-8"))
        self.reapply_css()

    def apply_font_size(self, size):
        self.font_size = int(size)
        self.settings.set_property("gtk-font-name", f"Sans {self.font_size}")
        self.apply_css()
        self.schedule_save()

    def reapply_css(self):
        """Переустановить CSS поверх схемы GtkSourceView.

        GtkSourceView добавляет свой провайдер при смене схемы и иначе
        перекрывает наши правила для неактивного окна (:backdrop).
        """
        screen = Gdk.Screen.get_default()
        Gtk.StyleContext.remove_provider_for_screen(screen, self.css_provider)
        Gtk.StyleContext.add_provider_for_screen(
            screen, self.css_provider, Gtk.STYLE_PROVIDER_PRIORITY_USER)

    def on_theme_changed(self, combo):
        if getattr(self, "_loading_state", False):
            return
        label = combo.get_active_text()
        mapping = {"Системная": "system", "Светлая": "light", "Тёмная": "dark"}
        self.apply_theme(mapping.get(label, "system"))

    def on_font_changed(self, combo):
        text = combo.get_active_text()
        if text:
            self.apply_font_size(text)

    def on_label_clicked(self, widget, event, note):
        if event.type == Gdk.EventType.DOUBLE_BUTTON_PRESS:
            self.on_rename()
            return True
        if event.button == 3:  # правая кнопка — меню цвета
            self.show_tab_color_menu(note, event.get_time())
            return True
        return False

    def show_tab_color_menu(self, note, activate_time):
        menu = Gtk.Menu()
        item = Gtk.MenuItem(label="Сменить цвет…")
        item.connect("activate", lambda *_: self.change_tab_color(note))
        menu.append(item)
        menu.show_all()
        menu.popup(None, None, None, None, 0, activate_time)

    def change_tab_color(self, note):
        dialog = Gtk.ColorChooserDialog(title="Цвет вкладки", transient_for=self.window)
        rgba = Gdk.RGBA()
        rgba.parse(note.get("color", "#4a90e2"))
        dialog.set_rgba(rgba)
        if dialog.run() == Gtk.ResponseType.OK:
            new_rgba = dialog.get_rgba()
            r = int(new_rgba.red * 255)
            g = int(new_rgba.green * 255)
            b = int(new_rgba.blue * 255)
            note["color"] = "#{:02x}{:02x}{:02x}".format(r, g, b)
            self._refresh_tab_background(note)
            note["dirty"] = True
            self.schedule_save()
        dialog.destroy()

    def on_rename(self, *_):
        self.title_entry.grab_focus()
        self.title_entry.select_all()
        return True

    def copy_all(self):
        note = self.current_note()
        if note is None:
            return
        buf = note["buffer"]
        text = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False)
        Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(text, -1)
        self.status_left.set_text(f"Скопировано символов: {len(text)}")

    def on_new_tab(self, *_):
        self.add_tab(title=f"Буфер {len(self.tabs) + 1}", content="",
                     language="")
        self.schedule_save()
        self.title_entry.grab_focus()
        return True

    def on_close_current(self, *_):
        note = self.current_note()
        if note:
            self.close_tab(note)
        return True

    def on_prev_tab(self, *_):
        current = self.notebook.get_current_page()
        if current > 0:
            self.notebook.set_current_page(current - 1)
        return True

    def on_next_tab(self, *_):
        current = self.notebook.get_current_page()
        if current < self.notebook.get_n_pages() - 1:
            self.notebook.set_current_page(current + 1)
        return True

    def on_delete(self, *_):
        self.save_state()
        return False

    def on_quit(self, *_):
        self.save_state()
        self.window.destroy()
        return True

    def on_about(self, *_):
        dlg = Gtk.AboutDialog()
        dlg.set_transient_for(self.window)
        dlg.set_program_name(APP_NAME)
        dlg.set_version(APP_VERSION)
        dlg.set_comments("Блокнот с вкладками для буферного текста (DevOps).")
        dlg.set_website("https://github.com/")
        dlg.set_authors(["Serge"])
        dlg.set_license_type(Gtk.License.MIT_X11)
        dlg.run()
        dlg.destroy()


def main():
    Gtk.init(sys.argv)
    DevopsNotepad()
    Gtk.main()


if __name__ == "__main__":
    main()
