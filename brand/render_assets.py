"""Export the brand sheet artwork. The app icons come from render_icons.py (the pearl orb)."""
from pathlib import Path

from PIL import Image
from playwright.sync_api import Error, sync_playwright

BRAND = Path(__file__).resolve().parent
SHEET = BRAND / "brand-sheet.html"


with sync_playwright() as playwright:
    try:
        browser = playwright.chromium.launch(channel="chrome")
    except Error:
        browser = playwright.chromium.launch()
    page = browser.new_page()
    page.route("http*://**/*", lambda route: route.abort())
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

