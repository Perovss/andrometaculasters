"""Тесты основной логики Andrometaculasters (Qt работает в offscreen)."""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
APP_PATH = ROOT / "devops-notepad.py"


@pytest.fixture(scope="session")
def notepad():
    spec = importlib.util.spec_from_file_location("devops_notepad", APP_PATH)
    module = importlib.util.module_from_spec(spec)
    sys.modules["devops_notepad"] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="session")
def app(notepad):
    from PySide6.QtWidgets import QApplication

    instance = QApplication.instance() or QApplication([])
    yield instance


@pytest.fixture
def window(app, notepad):
    notepad.DATA_FILE.unlink(missing_ok=True)
    win = notepad.DevopsNotepad()
    win.show()
    app.processEvents()
    yield win
    win.close()
    app.processEvents()


def test_language_for_path(notepad):
    assert notepad.language_for_path("config.yaml") == "yaml"
    assert notepad.language_for_path("Dockerfile") == "docker"
    assert notepad.language_for_path("nginx.conf") == "nginx"
    assert notepad.language_for_path("main.tf") == "terraform"
    assert notepad.language_for_path("script.ps1") == "powershell"
    assert notepad.language_for_path("unknown.zzz") is None


def test_detect_language(notepad):
    assert notepad.detect_language('{"a": 1}') == "json"
    assert notepad.detect_language("def main():\n    pass\n") == "python"
    assert notepad.detect_language("a: 1\nb: 2\n") == "yaml"
    assert notepad.detect_language("# Заголовок\n\nТекст **жирный**") == "markdown"
    assert notepad.detect_language("") is None


def test_unique_titles_and_tabs(window):
    window.add_tab(title="Буфер", content="")
    assert window.current_note()["title"] == "Буфер"
    window.add_tab(title="Буфер", content="")
    assert window.current_note()["title"] == "Буфер (2)"
    window.add_tab(title="Буфер (2)", content="")
    assert window.current_note()["title"] == "Буфер (3)"


def test_search_and_replace(window):
    note = window.current_note()
    note["editor"].setPlainText("alpha beta\nalpha gamma\n")
    window.open_search()
    window.search_input.setText("alpha")
    window.run_search()
    assert len(window._search_results) == 2
    assert window.search_count.text() == "Найдено: 2"

    window.replace_input.setText("omega")
    window.replace_current()
    window.run_search()
    assert len(window._search_results) == 1
    assert "omega" in note["editor"].toPlainText()
    window.close_search()


def test_regex_and_word_search(window):
    note = window.current_note()
    note["editor"].setPlainText("cat catalog cat\n")
    window.open_search()
    window.search_input.setText("cat")
    window.word_check.setChecked(True)
    window.run_search()
    assert len(window._search_results) == 2
    window.word_check.setChecked(False)
    window.regex_check.setChecked(True)
    window.search_input.setText(r"\bcat\b")
    window.run_search()
    assert len(window._search_results) == 2
    window.close_search()


def test_manual_language_sticks(window):
    note = window.current_note()
    note["editor"].setPlainText("def f():\n    return 1\n")
    index = window.lang_combo.findData("yaml")
    window.lang_combo.setCurrentIndex(index)
    window.on_language_changed(index)
    assert note["language"] == "yaml"
    assert note["language_locked"] is True
    # Автоопределение не должно перебивать ручной выбор.
    window._delayed_lang_detect(note)
    assert note["language"] == "yaml"


def test_screenshot_add_remove(window, notepad):
    from PySide6.QtGui import QColor, QImage

    note = window.current_note()
    image = QImage(20, 10, QImage.Format.Format_RGB32)
    image.fill(QColor("red"))
    assert window.add_screenshot_image(note, image)
    assert len(note["screenshots"]) == 1
    path = window.resolve_screenshot_path(note["screenshots"][0])
    assert path.exists()

    window.update_image_pane(note)
    assert note["image_cache_pixmap"] is not None

    window.on_remove_screenshot(note)
    assert note["screenshots"] == []
    assert not path.exists()


def test_import_file_and_reopen(window, tmp_path):
    source = tmp_path / "sample.yaml"
    source.write_text("a: 1\nb: 2\n", encoding="utf-8")
    note = window.open_path_in_new_tab(source)
    assert note is not None
    assert note["language"] == "yaml"
    assert note["language_locked"] is True
    assert "a: 1" in note["editor"].toPlainText()

    before = len(window.tabs)
    window.close_tab(note)
    assert len(window.tabs) == before - 1
    assert window.reopen_action.isEnabled()
    window.reopen_closed_tab()
    assert len(window.tabs) == before
    assert "a: 1" in window.current_note()["editor"].toPlainText()


def test_save_state_roundtrip(window, notepad, app):
    note = window.current_note()
    note["editor"].setPlainText("value: 42\n")
    note["editor"].textCursor().setPosition(3)
    window.save_state()

    saved = json.loads(notepad.DATA_FILE.read_text(encoding="utf-8"))
    assert saved["version"] == 3
    assert saved["tabs"][0]["content"] == "value: 42\n"
    assert "cursor" in saved["tabs"][0]
    assert "splitter_sizes" in saved["tabs"][0]

    window2 = notepad.DevopsNotepad()
    window2.show()
    app.processEvents()
    try:
        assert window2.current_note()["editor"].toPlainText() == "value: 42\n"
    finally:
        window2.close()
        app.processEvents()


def test_close_last_tab_clears_saved_content(window, notepad):
    note = window.current_note()
    note["editor"].setPlainText("секрет\n")
    window.save_state()
    window.close_tab(note)
    window.save_state()

    saved = json.loads(notepad.DATA_FILE.read_text(encoding="utf-8"))
    assert saved["tabs"][0]["content"] == ""
    assert saved["tabs"][0]["screenshots"] == []
