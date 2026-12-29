from pathlib import Path
from PIL import Image, ImageDraw


def create_icon(out_ico: Path, out_png: Path) -> None:
    size = 512
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Rounded square gradient background (Indigo -> Violet -> Cyan)
    radius = 112
    mask = Image.new("L", (size, size), 0)
    mask_draw = ImageDraw.Draw(mask)
    mask_draw.rounded_rectangle([(16, 16), (size - 16, size - 16)], radius=radius, fill=255)

    grad = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    px = grad.load()
    for y in range(size):
        for x in range(size):
            t = (x * 0.55 + y * 0.45) / size
            if t < 0.55:
                k = t / 0.55
                r = int(99 + (139 - 99) * k)
                g = int(102 + (92 - 102) * k)
                b = int(241 + (246 - 241) * k)
            else:
                k = (t - 0.55) / 0.45
                r = int(139 + (56 - 139) * k)
                g = int(92 + (189 - 92) * k)
                b = int(246 + (248 - 246) * k)
            px[x, y] = (r, g, b, 255)

    img.paste(grad, (0, 0), mask)

    # Subtle inner border highlight
    draw.rounded_rectangle(
        [(20, 20), (size - 20, size - 20)],
        radius=radius - 4,
        outline=(255, 255, 255, 72),
        width=6,
    )

    # Crisp white download arrow + tray icon
    white = (255, 255, 255, 255)
    stroke = 36

    # Vertical stem
    draw.line([(256, 128), (256, 306)], fill=white, width=stroke)
    draw.ellipse([(256 - stroke // 2, 128 - stroke // 2), (256 + stroke // 2, 128 + stroke // 2)], fill=white)

    # Arrow head
    draw.line([(174, 232), (256, 314)], fill=white, width=stroke)
    draw.line([(338, 232), (256, 314)], fill=white, width=stroke)
    for cx, cy in [(174, 232), (338, 232), (256, 314)]:
        draw.ellipse([(cx - stroke // 2, cy - stroke // 2), (cx + stroke // 2, cy + stroke // 2)], fill=white)

    # Bottom tray arc/bracket
    tray_points = [(134, 326), (134, 368), (378, 368), (378, 326)]
    draw.line(tray_points, fill=white, width=stroke, joint="curve")
    for cx, cy in [(134, 326), (378, 326), (134, 368), (378, 368)]:
        draw.ellipse([(cx - stroke // 2, cy - stroke // 2), (cx + stroke // 2, cy + stroke // 2)], fill=white)

    out_png.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_png, format="PNG")
    img.save(
        out_ico,
        format="ICO",
        sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)],
    )
    print(f"Generated {out_ico} and {out_png}")


if __name__ == "__main__":
    root = Path(__file__).resolve().parent
    base = root / "assets"
    create_icon(base / "icon.ico", base / "icon.png")
    static_fav = root / "static" / "favicon.png"
    static_fav.write_bytes((base / "icon.png").read_bytes())
    print(f"Copied favicon to {static_fav}")
