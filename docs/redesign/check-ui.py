"""Check a running RAMA instance with Playwright and Chromium. Searches stay local."""
import sys
from shutil import which
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import sync_playwright

base = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8855"
with sync_playwright() as playwright:
    browser = playwright.chromium.launch(executable_path=which("chromium"))
    for js in (True, False):
        page = browser.new_page(base_url=base, java_script_enabled=js, viewport={"width": 375, "height": 812})
        page.route("**/search*", lambda route: route.fulfill(status=204))
        page.goto("/")
        assert page.is_visible("h1 .wordmark")
        page.fill("#q", "io")
        page.click("label[for=checkbox_general]")
        page.click("label[for=checkbox_images]")
        for expected in ({"category_images"}, {"category_images", "category_general"}):
            with page.expect_request("**/search*") as sent:
                page.click("#send_search")
            request = sent.value
            data = parse_qs(request.post_data or urlsplit(request.url).query)
            assert {name for name in data if name.startswith("category_")} == expected, data
            page.click("label[for=checkbox_general]")

        page.goto("/preferences")
        page.focus("#tab-general")
        for section in ("ui", "privacy", "engines"):
            page.keyboard.press("ArrowRight")
            assert page.is_visible("#tab-content-" + section)
        page.focus('input[name=enginetab]:checked')
        page.keyboard.press("ArrowRight")
        assert page.is_visible("#tab-content-category_images")
        page.close()
    browser.close()
print("Category submissions and keyboard navigation passed with and without JavaScript.")
