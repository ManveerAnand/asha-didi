"""App icons and splash screens from one still of the app's own pearl orb (web/src/orb.tsx), on the ink stage.

Run from asha-didi/ (needs Chrome with a GPU: the orb refuses software WebGL):
    uv run --no-project --with playwright --with pillow python brand/render_icons.py
"""
import base64
import io
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
RES = WEB / "android" / "app" / "src" / "main" / "res"
SHOTS = ROOT.parent / "research" / "design" / "u6" / "icon"
INK = (18, 22, 28, 255)  # --ink-stage
RIM = (255, 233, 205)  # warm pearl
STATE, SECONDS = "idle", 13.0  # the frozen moment of the orb
ORB = 0.512  # orb diameter as a share of its canvas: radius 0.8 seen from 3.15 with focal length 1.95
DENSITIES = {"mdpi": 1, "hdpi": 1.5, "xhdpi": 2, "xxhdpi": 3, "xxxhdpi": 4}
CLOCK = """
let now = 0, queue = [];
performance.now = () => now;
window.requestAnimationFrame = (callback) => queue.push(callback);
window.cancelAnimationFrame = () => { queue = []; };
// 300 ms steps move the orb 0.05 s each and stay out of its slow-GPU count, so it keeps the full shader.
window.still = (seconds) => {
  for (let i = 0; i < seconds / 0.05; i++) { now += 300; queue.splice(0).forEach((callback) => callback(now)); }
  return document.querySelector("canvas").toDataURL("image/png");
};
"""


def capture(picks: list[tuple[str, float]]) -> list[Image.Image]:
    """One still per (state, seconds), read from the canvas of the real component in one browser."""
    with tempfile.TemporaryDirectory() as temp:
        esbuild = WEB / "node_modules" / ".bin" / ("esbuild.cmd" if os.name == "nt" else "esbuild")
        subprocess.run([str(esbuild), "qa/orb_capture.tsx", "--bundle", "--jsx=automatic", f"--outfile={temp}/orb.js",
                        "--log-level=warning"], cwd=WEB, check=True)
        page_file = Path(temp) / "index.html"
        page_file.write_text('<!doctype html><meta charset="utf-8"><style>.orb{display:block;position:relative}'
                             '.orb canvas{position:absolute;inset:0;width:100%;height:100%}</style>'
                             '<body><script src="orb.js"></script>', encoding="utf-8")
        images = []
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="chrome", headless=False)
            for state, seconds in picks:
                page = browser.new_page(device_scale_factor=1.25)
                page.add_init_script(CLOCK)
                page.goto(f"{page_file.as_uri()}?state={state}")
                page.wait_for_function("document.querySelector('canvas')?.width > 2000", polling=100)
                page.wait_for_timeout(500)
                data = page.evaluate("seconds => window.still(seconds)", seconds)
                page.close()
                image = Image.open(io.BytesIO(base64.b64decode(data.split(",")[1]))).convert("RGBA")
                assert image.getpixel((image.width // 2, image.height // 2))[3] > 240, "no orb was drawn"
                images.append(image)
                print("captured", state, seconds, image.width, flush=True)
            browser.close()
    return images


def orb_layer(orb: Image.Image, size: int, diameter: float) -> Image.Image:
    """Transparent square with the orb (and its halo) centred; diameter is a share of the square."""
    side = round(size * diameter / ORB)
    layer = Image.new("RGBA", (size, size))
    layer.paste(orb.resize((side, side), Image.LANCZOS), ((size - side) // 2,) * 2)
    return layer


def outline(size: int, inset: float, radius: float, width: float, alpha: int) -> Image.Image:
    """A thin rim: rounded square from `inset`; radius 0.5 - inset makes it a circle."""
    layer = Image.new("RGBA", (size, size))
    ImageDraw.Draw(layer).rounded_rectangle([size * inset, size * inset, size * (1 - inset) - 1, size * (1 - inset) - 1],
                                            radius=size * radius, outline=(*RIM, alpha), width=max(1, round(size * width)))
    return layer


def tile(orb: Image.Image, size: int, shape: str = "square", diameter: float = 0.74) -> Image.Image:
    """The icon as one flat image: ink, orb, rim. `square` is left unmasked for platforms that cut their own shape."""
    big = max(1024, size)
    image = Image.new("RGBA", (big, big), INK)
    image.alpha_composite(orb_layer(orb, big, diameter))
    if shape != "square":
        inset, radius = (0.02, 0.48) if shape == "circle" else (0.02, 0.22)
        image.alpha_composite(outline(big, inset, radius, 0.017, 85))
        mask = Image.new("L", (big, big))
        ImageDraw.Draw(mask).rounded_rectangle([big * inset, big * inset, big * (1 - inset) - 1, big * (1 - inset) - 1],
                                               radius=big * radius, fill=255)
        image.putalpha(mask)
    return image.resize((size, size), Image.LANCZOS)


def adaptive(orb: Image.Image, size: int) -> tuple[Image.Image, Image.Image]:
    """108 dp layers: launchers show the middle 72, so the rim sits just inside a circle mask (an orbit on others)."""
    big = 1296
    background = Image.new("RGBA", (big, big), INK)
    background.alpha_composite(outline(big, (54 - 35) / 108, 35 / 108, 1.3 / 108, 95))
    foreground = orb_layer(orb, big, 52 / 108)
    return tuple(layer.resize((size, size), Image.LANCZOS) for layer in (background, foreground))


def splash_icon(orb: Image.Image) -> Image.Image:
    """Android 12+ system splash: 288 dp canvas, shown inside a 192 dp circle, so the halo must end before it."""
    size = 1152
    layer = orb_layer(orb, size, 139 / 288)
    fade = Image.radial_gradient("L").resize((size, size))  # 0 at the centre, 181 at the middle of a side
    fade = fade.point(lambda v: round(255 * min(1, max(0, (121 - v) / 31))))  # whole at the orb, gone at radius 96 dp
    layer.putalpha(ImageChops.multiply(layer.getchannel("A"), fade))
    return layer


def splash(orb: Image.Image, width: int, height: int) -> Image.Image:
    short = min(width, height)
    image = Image.new("RGBA", (width, height), INK)
    side = round(short * 0.38 / ORB)
    layer = orb.resize((side, side), Image.LANCZOS)
    image.paste(layer, ((width - side) // 2, (height - side) // 2), layer)
    return image.convert("RGB")


def save(image: Image.Image, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, optimize=True)


def web_icons(orb: Image.Image) -> None:
    png = io.BytesIO()
    tile(orb, 128, "rounded", 0.78).save(png, "PNG", optimize=True)
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128"><image width="128" height="128" '
           f'href="data:image/png;base64,{base64.b64encode(png.getvalue()).decode()}"/></svg>\n')
    for folder in (ROOT / "brand" / "icons", WEB / "public" / "icons"):
        (folder / "favicon.svg").write_text(svg, encoding="utf-8", newline="\n")
        save(tile(orb, 192, "rounded"), folder / "icon-192.png")
        save(tile(orb, 512, "rounded"), folder / "icon-512.png")
        save(tile(orb, 512, diameter=0.64), folder / "icon-512-maskable.png")  # inside the 80% safe circle
        save(tile(orb, 180).convert("RGB"), folder / "apple-touch-icon.png")
        tile(orb, 256, "rounded", 0.8).save(folder / "favicon.ico", sizes=[(16, 16), (32, 32), (48, 48)])


def android_icons(orb: Image.Image) -> None:
    for density, scale in DENSITIES.items():
        folder = RES / f"mipmap-{density}"
        background, foreground = adaptive(orb, round(108 * scale))
        save(background.convert("RGB"), folder / "ic_launcher_background.png")
        save(foreground, folder / "ic_launcher_foreground.png")
        save(tile(orb, round(48 * scale), "rounded"), folder / "ic_launcher.png")
        save(tile(orb, round(48 * scale), "circle"), folder / "ic_launcher_round.png")
    save(splash_icon(orb), RES / "drawable-nodpi" / "splash_orb.png")
    for path in RES.glob("drawable*/splash.png"):
        with Image.open(path) as old:
            width, height = old.size
        save(splash(orb, width, height), path)


def screenshots() -> None:
    """The shipped files as a launcher would show them: 48 px, then 4x, on dark and light wallpapers; and the splash."""
    def shipped(name: str) -> Image.Image:
        return Image.open(RES / "mipmap-mdpi" / name).convert("RGBA")

    def masked(radius: float) -> Image.Image:  # the adaptive layers, cut the way a launcher cuts them
        layers = Image.open(RES / "mipmap-xxxhdpi" / "ic_launcher_background.png").convert("RGBA")
        layers.alpha_composite(Image.open(RES / "mipmap-xxxhdpi" / "ic_launcher_foreground.png").convert("RGBA"))
        view = layers.crop((72, 72, 360, 360))  # the middle 72 of 108 dp
        mask = Image.new("L", view.size)
        ImageDraw.Draw(mask).rounded_rectangle([0, 0, 287, 287], radius=288 * radius, fill=255)
        view.putalpha(mask)
        return view

    icons = [masked(0.5), masked(0.28), shipped("ic_launcher.png"),
             Image.open(WEB / "public" / "icons" / "favicon.ico").convert("RGBA")]
    walls = [(0, 0, 0), (28, 32, 52), (52, 40, 34), (236, 234, 228)]
    sheet = Image.new("RGB", (4 * 96, len(walls) * 96))
    for row, wall in enumerate(walls):
        for column, icon in enumerate(icons):
            sheet.paste(wall, (column * 96, row * 96, column * 96 + 96, row * 96 + 96))
            small = icon.resize((48, 48), Image.LANCZOS)
            sheet.paste(small, (column * 96 + 24, row * 96 + 24), small)
    save(sheet, SHOTS / "launcher-48px.png")
    save(sheet.resize((sheet.width * 4, sheet.height * 4), Image.NEAREST), SHOTS / "launcher-48px-zoom4x.png")
    save(masked(0.5), SHOTS / "launcher-circle-288px.png")
    save(Image.open(RES / "drawable-port-xxhdpi" / "splash.png"), SHOTS / "splash-android-11-and-below.png")
    system = Image.new("RGBA", (1080, 2400), INK)  # Android 12+: ink, the splash icon at 288 dp (x3), cut at 192 dp
    icon = Image.open(RES / "drawable-nodpi" / "splash_orb.png").resize((864, 864), Image.LANCZOS)
    mask = Image.new("L", icon.size)
    ImageDraw.Draw(mask).ellipse([144, 144, 719, 719], fill=255)
    icon.putalpha(ImageChops.multiply(icon.getchannel("A"), mask))
    system.alpha_composite(icon, (108, 768))
    save(system.convert("RGB"), SHOTS / "splash-android-12-simulated.png")


if __name__ == "__main__":
    if "--candidates" in sys.argv:  # contact sheet used to pick STATE and SECONDS
        picks = [(s, t) for s in ("idle", "morphToMic", "listening") for t in (3.0, 6.0, 9.0, 13.0)]
        sheet = Image.new("RGB", (4 * 320, 3 * 320), INK[:3])
        for index, ((state, seconds), orb) in enumerate(zip(picks, capture(picks))):
            x, y = index % 4 * 320, index // 4 * 320
            big = tile(orb, 240, "rounded")
            sheet.paste(big, (x + 10, y + 40), big)
            small = tile(orb, 48, "circle")
            sheet.paste(small, (x + 262, y + 136), small)
            ImageDraw.Draw(sheet).text((x + 10, y + 12), f"{state} {seconds}s", fill=RIM)
        sheet.save(sys.argv[-1])
    else:
        still = capture([(STATE, SECONDS)])[0]
        web_icons(still)
        android_icons(still)
        screenshots()
        print("icons, splash screens and screenshots written")
