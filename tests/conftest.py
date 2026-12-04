"""Общие настройки тестов.

Переменные окружения выставляются до импорта приложения: каталог
конфигурации вычисляется на уровне модуля, и тесты не должны трогать
настоящий ~/.config/andrometaculasters.
"""

import os
import tempfile
from pathlib import Path

_TEST_CONFIG = Path(tempfile.mkdtemp(prefix="andrometaculasters-tests-"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["XDG_CONFIG_HOME"] = str(_TEST_CONFIG)
os.environ["APPDATA"] = str(_TEST_CONFIG)
os.environ["HOME"] = str(_TEST_CONFIG)
