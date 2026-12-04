#!/usr/bin/env python3
"""Сгенерировать иконки приложения (PNG и ICO) без внешних ассетов.

Запуск (нужен Pillow):

    python3 assets/make_icon.py

ICNS для macOS собирается автоматически в build.sh через sips/iconutil.
"""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent
SIZE = 1024


def lerp(a, b, t):
    return int(a + (b - a) * t)


def blend(c1, c2, t):
    return tuple(lerp(c1[i], c2[i], t) for i in range(3))


def rounded_rect(draw, box, radius, fill):
    draw.rounded_rectangle(box, radius=radius, fill=fill)


def build_icon() -> Image.Image:
    img = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Background: deep blue-violet rounded square with subtle gradient.
    top = (37, 99, 235)      # #2563eb
    bottom = (88, 28, 135)   # #581c87
    bg = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    bgd = ImageDraw.Draw(bg)
    for y in range(SIZE):
        t = y / (SIZE - 1)
        c = blend(top, bottom, t)
        bgd.line([(0, y), (SIZE, y)], fill=c + (255,))
    mask = Image.new("L", (SIZE, SIZE), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, SIZE - 1, SIZE - 1), radius=220, fill=255)
    img.paste(bg, (0, 0), mask)

    # Soft inner glow.
    glow = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse((120, 60, SIZE - 120, 760), fill=(120, 180, 255, 55))
    img = Image.alpha_composite(img, glow.filter(ImageFilter.GaussianBlur(40)))
    draw = ImageDraw.Draw(img)

    # Shadow for the sheet.
    shadow = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    sd.rounded_rectangle((210, 235, SIZE - 190, SIZE - 145), radius=58, fill=(0, 0, 0, 90))
    shadow = shadow.filter(ImageFilter.GaussianBlur(18))
    img = Image.alpha_composite(img, shadow)
    draw = ImageDraw.Draw(img)

    # Main sheet.
    sheet = (200, 210, SIZE - 200, SIZE - 170)
    rounded_rect(draw, sheet, 58, "#f8fafc")

    # Folded corner.
    fold = [(SIZE - 200 - 150, SIZE - 170), (SIZE - 200, SIZE - 170 - 150), (SIZE - 200, SIZE - 170)]
    draw.polygon(fold, fill="#dbe4f0")
    draw.line([(SIZE - 200 - 150, SIZE - 170), (SIZE - 200, SIZE - 170 - 150)], fill="#c5d3e3", width=4)

    # Top tab strip.
    rounded_rect(draw, (200, 210, SIZE - 200, 320), 58, "#eef2f7")
    draw.rectangle((200, 280, SIZE - 200, 320), fill="#eef2f7")
    # Colored tabs.
    tabs = [("#f97316", 255, "YAML"), ("#22c55e", 430, "LOG"), ("#ef4444", 605, "MD")]
    for color, x, _label in tabs:
        rounded_rect(draw, (x, 150, x + 145, 290), 34, color)
        # small white dot
        draw.ellipse((x + 58, 205, x + 86, 233), fill=(255, 255, 255, 180))

    # Code/text lines with DevOps feel.
    lines = [
        (290, 390, 520, "#3b82f6"),   # key
        (560, 390, 220, "#94a3b8"),   # value
        (290, 470, 180, "#22c55e"),   # prompt
        (500, 470, 300, "#64748b"),
        (290, 550, 420, "#8b5cf6"),
        (290, 630, 260, "#94a3b8"),
        (580, 630, 150, "#f97316"),
        (290, 710, 360, "#64748b"),
    ]
    for x, y, w, color in lines:
        draw.rounded_rectangle((x, y, x + w, y + 34), radius=17, fill=color)

    # Terminal prompt badge.
    badge = (660, 430, 790, 560)
    rounded_rect(draw, badge, 28, "#0f172a")
    # >_
    draw.line((695, 470, 725, 495), fill="#4ade80", width=12)
    draw.line((725, 495, 695, 520), fill="#4ade80", width=12)
    draw.line((735, 520, 770, 520), fill="#4ade80", width=10)

    # Small sparkle for "beautiful" feel.
    def star(cx, cy, r, color):
        draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=color)
        draw.rectangle((cx - r * 3, cy - r // 3, cx + r * 3, cy + r // 3), fill=color)
        draw.rectangle((cx - r // 3, cy - r * 3, cx + r // 3, cy + r * 3), fill=color)

    star(770, 300, 10, (255, 255, 255, 220))
    star(810, 340, 6, (255, 255, 255, 170))

    # Border highlight.
    draw.rounded_rectangle((8, 8, SIZE - 9, SIZE - 9), radius=214, outline=(255, 255, 255, 55), width=6)

    return img


def main() -> None:
    icon = build_icon()
    png_path = ROOT / "icon.png"
    ico_path = ROOT / "icon.ico"
    icon.save(png_path, "PNG")
    icon.save(
        ico_path,
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    print(f"Сохранено: {png_path}")
    print(f"Сохранено: {ico_path}")


if __name__ == "__main__":
    main()
