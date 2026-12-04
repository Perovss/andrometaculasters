#!/usr/bin/env bash
# Установка Andrometaculasters в домашний каталог пользователя.
# Поддерживает Linux и macOS. Для Windows используйте install.ps1.
#
# Ключи:
#   --autostart   запускать вместе с сессией (Linux: autostart, macOS: LaunchAgent)
#   --hotkey      повесить Ctrl+Alt+N на запуск (только Linux/GNOME)
#   --no-deps     не устанавливать Python-зависимости (venv должен уже быть)
#   --help        показать эту справку
set -euo pipefail

SOURCE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OS="$(uname -s)"

usage() {
    sed -n '2,9p' "$0" | sed 's/^# \{0,1\}//'
}

AUTOSTART=0
HOTKEY=0
NO_DEPS=0
for arg in "$@"; do
    case "$arg" in
        --autostart) AUTOSTART=1 ;;
        --hotkey) HOTKEY=1 ;;
        --no-deps) NO_DEPS=1 ;;
        --help|-h) usage; exit 0 ;;
        *) echo "Неизвестный ключ: $arg" >&2; usage; exit 2 ;;
    esac
done

PYTHON="${PYTHON:-python3}"
if ! command -v "$PYTHON" >/dev/null 2>&1; then
    echo "Не найден Python 3. Установите Python 3.9+ и повторите." >&2
    exit 1
fi

if [[ "$OS" == "Darwin" ]]; then
    DATA_DIR="$HOME/Library/Application Support/andrometaculasters"
    BIN_DIR="$HOME/.local/bin"
else
    DATA_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/andrometaculasters"
    BIN_DIR="$HOME/.local/bin"
fi
VENV_DIR="$DATA_DIR/venv"
APPS_DIR="$HOME/.local/share/applications"
AUTOSTART_DIR="$HOME/.config/autostart"

mkdir -p "$DATA_DIR" "$BIN_DIR"

# --- виртуальное окружение и зависимости -----------------------------------
if [[ "$NO_DEPS" -eq 0 ]]; then
    if [[ ! -x "$VENV_DIR/bin/python" ]]; then
        echo "Создаю виртуальное окружение: $VENV_DIR"
        if ! "$PYTHON" -m venv "$VENV_DIR"; then
            echo "Не удалось создать venv. В Ubuntu установите: sudo apt install python3-venv" >&2
            exit 1
        fi
    fi
    "$VENV_DIR/bin/python" -m pip install --upgrade pip >/dev/null
    echo "Устанавливаю зависимости (PySide6, Pygments, markdown)…"
    "$VENV_DIR/bin/pip" install -r "$SOURCE_DIR/requirements.txt"
fi

if [[ ! -x "$VENV_DIR/bin/python" ]]; then
    echo "Виртуальное окружение не найдено: $VENV_DIR" >&2
    echo "Запустите установку без --no-deps." >&2
    exit 1
fi

install -m 644 "$SOURCE_DIR/devops-notepad.py" "$DATA_DIR/devops-notepad.py"
mkdir -p "$DATA_DIR/assets"
install -m 644 "$SOURCE_DIR/assets/icon.png" "$DATA_DIR/assets/icon.png"

# --- запускатор -------------------------------------------------------------
LAUNCHER="$BIN_DIR/andrometaculasters"
cat > "$LAUNCHER" <<EOF
#!/usr/bin/env bash
exec "$VENV_DIR/bin/python" "$DATA_DIR/devops-notepad.py" "\$@"
EOF
chmod +x "$LAUNCHER"
echo "Запускатор: $LAUNCHER"

# --- Linux: меню, рабочий стол, автозапуск, горячая клавиша -----------------
if [[ "$OS" == "Linux" ]]; then
    ICON_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor/256x256/apps"
    mkdir -p "$APPS_DIR" "$ICON_DIR"
    install -m 644 "$SOURCE_DIR/assets/icon.png" \
        "$ICON_DIR/andrometaculasters.png"
    sed "s|^Exec=.*|Exec=$LAUNCHER|" \
        "$SOURCE_DIR/devops-notepad.desktop" > "$APPS_DIR/devops-notepad.desktop"
    echo "Ярлык в меню: $APPS_DIR/devops-notepad.desktop"

    DESKTOP_DIR="$HOME/Desktop"
    if [[ -d "$DESKTOP_DIR" ]]; then
        cp "$APPS_DIR/devops-notepad.desktop" "$DESKTOP_DIR/devops-notepad.desktop"
        chmod +x "$DESKTOP_DIR/devops-notepad.desktop"
        echo "Ярлык на рабочем столе: $DESKTOP_DIR/devops-notepad.desktop"
    fi

    if [[ "$AUTOSTART" -eq 1 ]]; then
        mkdir -p "$AUTOSTART_DIR"
        sed "s|^Exec=.*|Exec=$LAUNCHER|" \
            "$SOURCE_DIR/devops-notepad.desktop" > "$AUTOSTART_DIR/devops-notepad.desktop"
        echo "Автозапуск: $AUTOSTART_DIR/devops-notepad.desktop"
    fi

    if [[ "$HOTKEY" -eq 1 ]]; then
        if command -v gsettings >/dev/null 2>&1; then
            KEY_PATH="/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/andrometaculasters/"
            CURRENT="$(gsettings get org.gnome.settings-daemon.plugins.media-keys custom-keybindings 2>/dev/null || echo '@as []')"
            if [[ "$CURRENT" != *"$KEY_PATH"* ]]; then
                if [[ "$CURRENT" == "@as []" || "$CURRENT" == "[]" ]]; then
                    NEW="['$KEY_PATH']"
                else
                    NEW="${CURRENT%]}, '$KEY_PATH']"
                fi
                gsettings set org.gnome.settings-daemon.plugins.media-keys \
                    custom-keybindings "$NEW"
            fi
            SCHEMA="org.gnome.settings-daemon.plugins.media-keys.custom-keybinding:$KEY_PATH"
            gsettings set "$SCHEMA" name 'Andrometaculasters'
            gsettings set "$SCHEMA" command "$LAUNCHER"
            gsettings set "$SCHEMA" binding '<Control><Alt>n'
            echo "Горячая клавиша установлена: Ctrl+Alt+N → запуск Andrometaculasters"
        else
            echo "gsettings не найден — горячую клавишу нужно назначить вручную." >&2
        fi
    fi

    echo
    echo "Готово. Запуск: $LAUNCHER"
    echo "Если ~/.local/bin не в PATH, добавьте его в ~/.profile."
    exit 0
fi

# --- macOS: .app-обёртка и автозапуск ---------------------------------------
if [[ "$OS" == "Darwin" ]]; then
    APP_BUNDLE="$HOME/Applications/Andrometaculasters.app"
    APP_RESOURCES="$APP_BUNDLE/Contents/Resources"
    mkdir -p "$APP_BUNDLE/Contents/MacOS" "$APP_RESOURCES"
    if [[ -f "$SOURCE_DIR/assets/icon.icns" ]]; then
        cp "$SOURCE_DIR/assets/icon.icns" \
            "$APP_RESOURCES/Andrometaculasters.icns"
    elif command -v sips >/dev/null 2>&1 && command -v iconutil >/dev/null 2>&1; then
        ICONSET="$(mktemp -d)/Andrometaculasters.iconset"
        mkdir -p "$ICONSET"
        for size in 16 32 128 256 512; do
            sips -z "$size" "$size" "$SOURCE_DIR/assets/icon.png" \
                --out "$ICONSET/icon_${size}x${size}.png" >/dev/null
            sips -z "$((size * 2))" "$((size * 2))" "$SOURCE_DIR/assets/icon.png" \
                --out "$ICONSET/icon_${size}x${size}@2x.png" >/dev/null
        done
        iconutil -c icns "$ICONSET" \
            -o "$APP_RESOURCES/Andrometaculasters.icns"
        rm -rf "$(dirname "$ICONSET")"
    fi
    cat > "$APP_BUNDLE/Contents/MacOS/Andrometaculasters" <<EOF
#!/usr/bin/env bash
exec "$VENV_DIR/bin/python" "$DATA_DIR/devops-notepad.py" "\$@"
EOF
    chmod +x "$APP_BUNDLE/Contents/MacOS/Andrometaculasters"
    cat > "$APP_BUNDLE/Contents/Info.plist" <<'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
 "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleName</key><string>Andrometaculasters</string>
    <key>CFBundleDisplayName</key><string>Andrometaculasters</string>
    <key>CFBundleIdentifier</key><string>com.andrometaculasters.app</string>
    <key>CFBundleVersion</key><string>2.0.0</string>
    <key>CFBundlePackageType</key><string>APPL</string>
    <key>CFBundleExecutable</key><string>Andrometaculasters</string>
    <key>CFBundleIconFile</key><string>Andrometaculasters</string>
</dict>
</plist>
EOF
    echo "Приложение: $APP_BUNDLE"

    if [[ "$AUTOSTART" -eq 1 ]]; then
        AGENT_DIR="$HOME/Library/LaunchAgents"
        mkdir -p "$AGENT_DIR"
        cat > "$AGENT_DIR/com.andrometaculasters.app.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
 "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key><string>com.andrometaculasters.app</string>
    <key>ProgramArguments</key>
    <array>
        <string>$VENV_DIR/bin/python</string>
        <string>$DATA_DIR/devops-notepad.py</string>
    </array>
    <key>RunAtLoad</key><true/>
</dict>
</plist>
EOF
        echo "Автозапуск: $AGENT_DIR/com.andrometaculasters.app.plist"
    fi

    if [[ "$HOTKEY" -eq 1 ]]; then
        echo "На macOS горячую клавишу назначьте вручную:" >&2
        echo "Системные настройки → Клавиатура → Сочетания клавиш." >&2
    fi

    echo
    echo "Готово. Запуск: open \"$APP_BUNDLE\""
    exit 0
fi

echo "Неизвестная ОС: $OS" >&2
exit 1
