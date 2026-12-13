"""Export the brand artwork: the brand sheet, and the README banner and social preview from banner.html.
The app icons come from render_icons.py (the pearl orb); the banner uses them and docs/screenshots/."""
from pathlib import Path

from PIL import Image
from playwright.sync_api import Error, sync_playwright

BRAND = Path(__file__).resolve().parent


with sync_playwright() as playwright:
    try:
        browser = playwright.chromium.launch(channel="chrome")
    except Error:
        browser = playwright.chromium.launch()
    page = browser.new_page(device_scale_factor=2)
    for filename, source, width, height, mode in (
        ("brand-sheet.png", "brand-sheet.html", 1440, 950, ""),
        ("social-preview.png", "banner.html", 1280, 640, "social"),
        ("readme-banner.png", "banner.html", 1600, 520, "readme"),
    ):
        page.set_viewport_size({"width": width, "height": height})
        page.goto((BRAND / source).as_uri())
        if mode:
            page.locator("body").evaluate("(body, mode) => body.className = mode", mode)
        page.evaluate("document.fonts.ready")
        page.wait_for_timeout(300)
        path = BRAND / filename
        page.screenshot(path=path, full_page=not mode)
        with Image.open(path) as image:
            if mode:  # GitHub shows these at most ~1600 wide: keep 2x for sharpness, save as optimised PNG
                image.convert("RGB").save(path, optimize=True)
            print(f"{filename} {image.width} × {image.height}")
    browser.close()
