"""截图：结果页「今天」区块（用离线示例打开，避免等真实模型）。"""

from __future__ import annotations

from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
BASE = "http://127.0.0.1:8514/"
OUT = ROOT / "results" / "layout"

with sync_playwright() as p:
    browser = p.chromium.launch(channel="msedge")
    page = browser.new_page(viewport={"width": 1440, "height": 1000})
    page.goto(BASE, wait_until="domcontentloaded")
    page.wait_for_timeout(6000)
    page.locator(".st-key-choose_bj1 button").first.click()
    page.wait_for_timeout(3000)
    page.locator(".st-key-trip_example button").first.click()
    page.wait_for_timeout(5000)
    box = page.locator(".st-key-today_box").first
    box.scroll_into_view_if_needed()
    page.wait_for_timeout(800)
    box.screenshot(path=str(OUT / "round06_today.png"))
    print("saved today block")
    page.screenshot(path=str(OUT / "round06_result_1440.png"), full_page=False)
    browser.close()
