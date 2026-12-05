"""Общие настройки тестов.

Переменные окружения выставляются до импорта приложения: каталог
конфигурации вычисляется на уровне модуля, и тесты не должны трогать
настоящий ~/.config/bufferly.
"""

import os
import sys
import tempfile
from pathlib import Path

# devops-notepad.py и i18n.py лежат в корне проекта.
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

_TEST_CONFIG = Path(tempfile.mkdtemp(prefix="bufferly-tests-"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["XDG_CONFIG_HOME"] = str(_TEST_CONFIG)
os.environ["APPDATA"] = str(_TEST_CONFIG)
os.environ["HOME"] = str(_TEST_CONFIG)
# Тесты проверяют английский интерфейс по умолчанию.
os.environ["LANG"] = "en_US.UTF-8"
os.environ["LANGUAGE"] = "en"
