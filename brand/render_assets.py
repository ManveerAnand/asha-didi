"""Export app icons and artwork from the release identity."""
from io import BytesIO
from math import hypot
from pathlib import Path
from shutil import copyfile
from xml.etree import ElementTree

from PIL import Image
from playwright.sync_api import Error, sync_playwright

BRAND = Path(__file__).resolve().parent
ICONS = BRAND / "icons"
APP_ICONS = BRAND.parent / "web" / "public" / "icons"
INK = "#1B2559"
MARIGOLD = "#E8920C"
SHEET = BRAND / "brand-sheet.html"

mark = ElementTree.parse(BRAND / "logo-mark.svg").getroot()
paths = "\n".join(
    f'    <path stroke-width="{path.attrib["stroke-width"]}" d="{path.attrib["d"]}"/>'
    for path in mark.findall(".//{*}path")
)
assert paths, "The master mark must contain vector paths."


def tile(*, scale: float, x: float, y: float, radius: int) -> str:
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">
  <rect width="64" height="64" rx="{radius}" fill="{INK}"/>
  <g fill="none" stroke="{MARIGOLD}" stroke-linecap="round" transform="translate({x} {y}) scale({scale})">
{paths}
  </g>
</svg>
"""


def render_tile(page, svg: str, size: int) -> Image.Image:
    page.set_viewport_size({"width": size, "height": size})
    page.set_content(f"<style>body{{margin:0}}svg{{display:block;width:100vw;height:100vh}}</style>{svg}")
    return Image.open(BytesIO(page.screenshot(omit_background=True)))


with sync_playwright() as playwright:
    try:
        browser = playwright.chromium.launch(channel="chrome")
    except Error:
        browser = playwright.chromium.launch()
    page = browser.new_page()
    page.route("http*://**/*", lambda route: route.abort())
    ICONS.mkdir(exist_ok=True)
    APP_ICONS.mkdir(exist_ok=True)

    standard = tile(scale=0.86, x=4.48, y=5.34, radius=16)
    opaque = tile(scale=0.86, x=4.48, y=5.34, radius=0)
    maskable = tile(scale=0.69, x=9.92, y=10.61, radius=0)
    (ICONS / "favicon.svg").write_text(standard, encoding="utf-8")
    small_pwa = render_tile(page, standard, 192)
    small_pwa.save(ICONS / "icon-192.png", optimize=True)
    render_tile(page, standard, 512).save(ICONS / "icon-512.png", optimize=True)
    render_tile(page, opaque, 180).convert("RGB").save(ICONS / "apple-touch-icon.png", optimize=True)
    small_pwa.save(ICONS / "favicon.ico", sizes=[(16, 16), (32, 32), (48, 48)])

    android = render_tile(page, maskable, 512).convert("RGB")
    ink = android.getpixel((0, 0))
    radius = max(
        hypot(i % 512 + 0.5 - 256, i // 512 + 0.5 - 256)
        for i, pixel in enumerate(android.get_flattened_data())
        if pixel != ink
    )
    assert radius <= 512 * 0.4, f"Maskable artwork extends past the safe circle ({radius:.1f}px)."
    android.save(ICONS / "icon-512-maskable.png", optimize=True)
    print(f"Maskable artwork radius {radius:.1f}px, safe circle 204.8px.")
    for filename in (
        "favicon.svg", "favicon.ico", "apple-touch-icon.png",
        "icon-192.png", "icon-512.png", "icon-512-maskable.png",
    ):
        copyfile(ICONS / filename, APP_ICONS / filename)

    for filename, width, height, mode in (
        ("brand-sheet.png", 1440, 950, ""),
        ("social-preview.png", 1280, 640, "social"),
        ("readme-banner.png", 1600, 400, "readme"),
    ):
        page.set_viewport_size({"width": width, "height": height})
        page.goto(SHEET.as_uri())
        if mode:
            page.locator("body").evaluate("(body, mode) => body.classList.add('export', mode)", mode)
        page.evaluate("document.fonts.ready")
        assert page.evaluate("document.documentElement.scrollWidth === innerWidth"), filename
        if mode:
            assert page.evaluate("document.documentElement.scrollHeight === innerHeight"), filename
        path = BRAND / filename
        page.screenshot(path=path, full_page=not mode)
        with Image.open(path) as image:
            assert image.width == width and (not mode or image.height == height), filename
            print(f"{filename} {image.width} × {image.height}")
    browser.close()

