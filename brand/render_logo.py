"""App icons, splash screens and the header mark from the ASHA logo (brand/logo-asha.svg) on its teal tile with a warm glow.

Run from asha-didi/:
    PYTHONPATH=<site-packages with pillow> qa/.venv python brand/render_logo.py
Replaces the orb-based outputs of render_icons.py (same files, same sizes).
"""
import base64
import io
import re
import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
RES = WEB / "android" / "app" / "src" / "main" / "res"
SHOTS = ROOT / "research" / "logo3" / "shots"
INK = (18, 22, 28, 255)  # --ink-stage, the splash background
DENSITIES = {"mdpi": 1, "hdpi": 1.5, "xhdpi": 2, "xxhdpi": 3, "xxxhdpi": 4}

LOGO = (ROOT / "brand" / "logo-asha.svg").read_text(encoding="utf-8")
FIGURE = re.search(r"<svg[^>]*>(.*)</svg>", LOGO, re.S).group(1)
X0, Y0, BOX = 521, 522, 1010  # the figure's square in logo-asha.svg
TILE = ('<radialGradient id="tile" gradientUnits="userSpaceOnUse" cx="560" cy="470" r="480">'
        '<stop offset="0" stop-color="#2b7470"/><stop offset="0.55" stop-color="#1a4a4e"/><stop offset="1" stop-color="#152f38"/>'
        '</radialGradient><radialGradient id="glow" gradientUnits="userSpaceOnUse" cx="512" cy="560" r="400">'
        '<stop offset="0" stop-color="#ffe3b8" stop-opacity=".55"/><stop offset=".55" stop-color="#ffcf8f" stop-opacity=".18"/>'
        '<stop offset="1" stop-color="#ffcf8f" stop-opacity="0"/></radialGradient>')


def svg(box: float, tile: bool = True, figure: bool = True, radius: float = 0) -> str:
    """1024 canvas: teal tile with glow, and the figure's square at `box` share of the side, centred."""
    side = 1024 * box
    at = (1024 - side) / 2
    clip = f'<clipPath id="c"><rect width="1024" height="1024" rx="{1024 * radius}"/></clipPath>' if radius else ""
    body = '<rect width="1024" height="1024" fill="url(#tile)"/><rect width="1024" height="1024" fill="url(#glow)"/>' if tile else ""
    if figure:
        body += f'<g transform="translate({at:.2f} {at:.2f}) scale({side / BOX:.5f}) translate({-X0} {-Y0})">{FIGURE}</g>'
    group = f'<g clip-path="url(#c)">{body}</g>' if radius else body
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024"><defs>{TILE}{clip}</defs>{group}</svg>'


class Renderer:
    def __enter__(self):
        self.playwright = sync_playwright().start()
        self.page = self.playwright.chromium.launch().new_page()
        return self

    def __exit__(self, *_):
        self.playwright.stop()

    def png(self, markup: str, size: int) -> Image.Image:
        """Rendered at 1024 or more, then shrunk, so small icons are anti-aliased the same way as large ones."""
        big = max(1024, size)
        self.page.set_viewport_size({"width": big, "height": big})
        self.page.set_content(f"<body style='margin:0;background:transparent'>{markup.replace('<svg ', f'<svg width=\"{big}\" height=\"{big}\" ', 1)}")
        image = Image.open(io.BytesIO(self.page.screenshot(omit_background=True))).convert("RGBA")
        return image.resize((size, size), Image.LANCZOS)


def circle(image: Image.Image, inset: float = 0.0) -> Image.Image:
    mask = Image.new("L", image.size)
    w = image.width
    ImageDraw.Draw(mask).ellipse([w * inset, w * inset, w * (1 - inset) - 1, w * (1 - inset) - 1], fill=255)
    image.putalpha(ImageChops.multiply(image.getchannel("A"), mask))
    return image


def save(image: Image.Image, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, optimize=True)


def main() -> None:
    with Renderer() as r:
        # Android adaptive layers: 108 dp, launchers show the middle 72; the figure's square is 54 dp so it stays inside a circle mask.
        for density, scale in DENSITIES.items():
            folder = RES / f"mipmap-{density}"
            px = round(108 * scale)
            save(r.png(svg(1, figure=False), px).convert("RGB"), folder / "ic_launcher_background.png")
            save(r.png(svg(54 / 108, tile=False), px), folder / "ic_launcher_foreground.png")
            legacy = round(48 * scale)
            save(r.png(svg(0.72, radius=0.22), legacy), folder / "ic_launcher.png")
            save(circle(r.png(svg(0.72), legacy)), folder / "ic_launcher_round.png")
        # Android 12+ splash: 288 dp canvas shown through a 192 dp circle on ink; the teal disc fills that circle.
        icon = r.png(svg(120 / 288), 1152)
        save(circle(icon, (288 - 192) / 2 / 288), RES / "drawable-nodpi" / "splash_orb.png")
        # Android 11 and below: full-screen splash images, ink with the rounded tile in the middle.
        for path in RES.glob("drawable*/splash.png"):
            with Image.open(path) as old:
                width, height = old.size
            side = round(min(width, height) * 0.36)
            screen = Image.new("RGBA", (width, height), INK)
            screen.alpha_composite(r.png(svg(0.72, radius=0.22), side), ((width - side) // 2, (height - side) // 2))
            save(screen.convert("RGB"), path)
        # Web and header: favicon.svg stays a vector (the header shows it at 36 px).
        header = svg(0.76, radius=0.22)
        for folder in (ROOT / "brand" / "icons", WEB / "public" / "icons"):
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "favicon.svg").write_text(header + "\n", encoding="utf-8", newline="\n")
            save(r.png(svg(0.72, radius=0.22), 192), folder / "icon-192.png")
            save(r.png(svg(0.72, radius=0.22), 512), folder / "icon-512.png")
            save(r.png(svg(0.6), 512), folder / "icon-512-maskable.png")  # inside the 80% safe circle
            save(r.png(svg(0.72), 180).convert("RGB"), folder / "apple-touch-icon.png")
            r.png(svg(0.8, radius=0.22), 256).save(folder / "favicon.ico", sizes=[(16, 16), (32, 32), (48, 48)])
        screenshots(r)


def screenshots(r: Renderer) -> None:
    """The shipped files as a launcher shows them, on four wallpapers, and the Android 12 splash."""
    layers = Image.open(RES / "mipmap-xxxhdpi" / "ic_launcher_background.png").convert("RGBA")
    layers.alpha_composite(Image.open(RES / "mipmap-xxxhdpi" / "ic_launcher_foreground.png").convert("RGBA"))
    view = layers.crop((72, 72, 360, 360))
    icons = []
    for radius in (0.5, 0.28):
        cut = view.copy()
        mask = Image.new("L", cut.size)
        ImageDraw.Draw(mask).rounded_rectangle([0, 0, 287, 287], radius=288 * radius, fill=255)
        cut.putalpha(mask)
        icons.append(cut)
    icons.append(Image.open(RES / "mipmap-xxxhdpi" / "ic_launcher.png").convert("RGBA"))
    walls = [(0, 0, 0), (28, 32, 52), (52, 40, 34), (236, 234, 228)]
    sheet = Image.new("RGB", (len(icons) * 160, len(walls) * 160))
    for row, wall in enumerate(walls):
        for column, icon in enumerate(icons):
            sheet.paste(wall, (column * 160, row * 160, column * 160 + 160, row * 160 + 160))
            big = icon.resize((96, 96), Image.LANCZOS)
            sheet.paste(big, (column * 160 + 8, row * 160 + 8), big)
            small = icon.resize((48, 48), Image.LANCZOS)
            sheet.paste(small, (column * 160 + 104, row * 160 + 104), small)
    save(sheet, SHOTS / "launcher.png")
    system = Image.new("RGBA", (1080, 2400), INK)
    splash = Image.open(RES / "drawable-nodpi" / "splash_orb.png").resize((864, 864), Image.LANCZOS)
    system.alpha_composite(splash, (108, 768))
    save(system.convert("RGB"), SHOTS / "splash-android-12.png")
    save(Image.open(RES / "drawable-port-xxhdpi" / "splash.png"), SHOTS / "splash-android-11.png")


if __name__ == "__main__":
    sys.exit(main())
