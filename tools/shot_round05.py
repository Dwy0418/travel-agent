"""截图：我的行程页（桌面 1440 与手机 390），用于 D1 交付证据。"""

from __future__ import annotations

from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
BASE = "http://127.0.0.1:8514/"
OUT = ROOT / "results" / "layout"


def ready(page):
    for _ in range(40):
        try:
            if page.evaluate("()=>document.querySelectorAll('.st-key-trip_nav button').length>0"):
                return True
        except Exception:  # noqa: BLE001
            pass
        page.wait_for_timeout(1000)
    return False


def shot(page, width: int, height: int, name: str, full: bool = True):
    page.set_viewport_size({"width": width, "height": height})
    page.wait_for_timeout(1500)
    page.screenshot(path=str(OUT / name), full_page=full)
    print("saved", name)


with sync_playwright() as p:
    browser = p.chromium.launch(channel="msedge")
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    page.goto(BASE, wait_until="domcontentloaded")
    print("nav ready:", ready(page))
    page.wait_for_timeout(4000)
    page.locator("button:has-text('我的行程')").first.click()
    page.wait_for_timeout(3000)
    shot(page, 1440, 900, "round05_recent_1440.png")
    shot(page, 390, 844, "round05_recent_390.png")
    browser.close()
