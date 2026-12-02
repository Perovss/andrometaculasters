#!/usr/bin/env bash
# Установка приложения в домашний каталог пользователя.
# Ключи:
#   --autostart   запускать вместе с сессией Ubuntu
#   --hotkey      повесить горячую клавишу Ctrl+Alt+N на запуск
set -euo pipefail

SOURCE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN_DIR="$HOME/.local/bin"
APPS_DIR="$HOME/.local/share/applications"
AUTOSTART_DIR="$HOME/.config/autostart"
DESKTOP_DIR="$HOME/Desktop"

mkdir -p "$BIN_DIR" "$APPS_DIR"
install -m 755 "$SOURCE_DIR/devops-notepad.py" "$BIN_DIR/devops-notepad"
sed "s|^Exec=.*|Exec=$BIN_DIR/devops-notepad|" \
    "$SOURCE_DIR/devops-notepad.desktop" > "$APPS_DIR/devops-notepad.desktop"

# --- ярлык на рабочем столе ---
if [[ -d "$DESKTOP_DIR" ]]; then
    cp "$APPS_DIR/devops-notepad.desktop" "$DESKTOP_DIR/devops-notepad.desktop"
    chmod +x "$DESKTOP_DIR/devops-notepad.desktop"
    echo "Ярлык на рабочем столе: $DESKTOP_DIR/devops-notepad.desktop"
fi

# --- горячая клавиша Ctrl+Alt+N (GNOME) ---
if [[ "${1:-}" == "--hotkey" || "${2:-}" == "--hotkey" ]]; then
    if command -v gsettings >/dev/null 2>&1; then
        KB_PATH="/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings"
        CURRENT=$(gsettings get org.gnome.settings-daemon.plugins.media-keys custom-keybindings 2>/dev/null || echo "[]")
        # ищем свободный слот custom0..custom9
        SLOT=""
        for i in $(seq 0 9); do
            PATH_C="${KB_PATH}/custom${i}/"
            if ! gsettings get "org.gnome.settings-daemon.plugins.media-keys.custom-keybinding:${PATH_C}" name >/dev/null 2>&1; then
                SLOT="$PATH_C"
                break
            fi
        done
        if [[ -z "$SLOT" ]]; then
            echo "Внимание: все слоты горячих клавиш заняты (custom0..custom9)"
        else
            # добавляем слот в список, если его там нет
            if echo "$CURRENT" | grep -q "$SLOT"; then
                :
            else
                NEW_LIST=$(echo "$CURRENT" | sed "s/\]$/, '${SLOT}']/")
                gsettings set org.gnome.settings-daemon.plugins.media-keys custom-keybindings "$NEW_LIST"
            fi
            gsettings set "org.gnome.settings-daemon.plugins.media-keys.custom-keybinding:${SLOT}" name "Andrometaculasters"
            gsettings set "org.gnome.settings-daemon.plugins.media-keys.custom-keybinding:${SLOT}" command "$BIN_DIR/devops-notepad"
            gsettings set "org.gnome.settings-daemon.plugins.media-keys.custom-keybinding:${SLOT}" binding "<Control><Alt>n"
            echo "Горячая клавиша установлена: Ctrl+Alt+N → запуск Andrometaculasters"
        fi
    else
        echo "Внимание: gsettings не найден, горячую клавишу не настроить"
    fi
fi

if [[ "${1:-}" == "--autostart" || "${2:-}" == "--autostart" ]]; then
    mkdir -p "$AUTOSTART_DIR"
    cp "$APPS_DIR/devops-notepad.desktop" "$AUTOSTART_DIR/devops-notepad.desktop"
    echo "Автозапуск включён: $AUTOSTART_DIR/devops-notepad.desktop"
fi

update-desktop-database "$APPS_DIR" 2>/dev/null || true
echo "Готово. Запуск: $BIN_DIR/devops-notepad"
echo "Ярлык приложения: $APPS_DIR/devops-notepad.desktop"
