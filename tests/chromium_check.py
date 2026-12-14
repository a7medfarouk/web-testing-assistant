"""Whether Playwright's own Chromium can start here, for tests that need a real browser.

Checking for a "chromium*" folder isn't enough: after a Playwright update the folder of the
old build is still there, but Playwright looks for the new build and fails to launch.
"""
import functools


@functools.cache
def chromium_launches():
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            p.chromium.launch(headless=True).close()
        return True
    except Exception:  # noqa: BLE001 - any failure means: no usable browser here
        return False
