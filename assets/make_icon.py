#!/usr/bin/env python3
"""Сгенерировать иконки приложения (PNG и ICO) без внешних ассетов.

Запуск (нужен Pillow, только для разработки):

    python3 assets/make_icon.py

ICNS для macOS собирается автоматически в build.sh через sips/iconutil.
"""

from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent
SIZE = 1024


def build_icon() -> Image.Image:
    image = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)

    # Синий скруглённый фон.
    draw.rounded_rectangle(
        (0, 0, SIZE - 1, SIZE - 1), radius=190, fill="#1c71d8"
    )

    # Белый лист блокнота.
    sheet = (200, 190, SIZE - 200, SIZE - 150)
    draw.rounded_rectangle(sheet, radius=64, fill="#ffffff")

    # Цветные ярлычки вкладок.
    for index, color in enumerate(("#f5a623", "#50c878", "#d0021b")):
        x = 260 + index * 210
        draw.rounded_rectangle(
            (x, 120, x + 160, 250), radius=34, fill=color
        )

    # Строки текста: чередуем синий акцент и серый.
    line_widths = (430, 340, 470, 300, 410, 250)
    y = 380
    for index, width in enumerate(line_widths):
        color = "#4a90e2" if index % 3 == 0 else "#9aa0a6"
        draw.rounded_rectangle(
            (260, y, 260 + width, y + 36), radius=18, fill=color
        )
        y += 84

    return image


def main() -> None:
    icon = build_icon()
    png_path = ROOT / "icon.png"
    ico_path = ROOT / "icon.ico"
    icon.save(png_path, "PNG")
    icon.save(
        ico_path,
        "ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    print(f"Сохранено: {png_path}")
    print(f"Сохранено: {ico_path}")


if __name__ == "__main__":
    main()
