"""排查：确认下拉是否真的选到景山公园、更换地点按钮是否可点。"""

from pathlib import Path
import sys

from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parents[1] / "results" / "layout"
BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8512"

with sync_playwright() as p:
    b = p.chromium.launch(channel="msedge", headless=True)
    page = b.new_page(viewport={"width": 1440, "height": 1000})
    page.goto(BASE, wait_until="domcontentloaded")
    page.wait_for_timeout(7000)
    page.click("text=调整第 2 天")
    page.wait_for_timeout(900)
    panel = page.locator("[data-testid='stExpander']:has-text('调整第 2 天')").first
    boxes = panel.locator("[data-testid='stSelectbox']")
    print("boxes in panel:", boxes.count())
    if boxes.count():
        boxes.first.click()
        page.wait_for_timeout(1000)
        print("options:", page.locator("[role='option']").count())
        opts = page.locator("[role='option']").all_inner_texts()
        print("opt texts:", opts[:6])
        page.screenshot(path=str(OUT / "dbg_4.png"))
        if page.locator("[role='option']").count():
            page.locator("[role='option']", has_text="景山公园").first.click()
            page.wait_for_timeout(1500)
    print("panel text head:", panel.inner_text()[:120].replace("\n", " | "))
    btn = panel.locator("button:has-text('更换地点')").first
    print("swap disabled:", btn.is_disabled())
    page.screenshot(path=str(OUT / "dbg_5.png"))
    b.close()
