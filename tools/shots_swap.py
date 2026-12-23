"""截图脚本：参数 1=地址 2=ok|cannot 3=desktop|mobile。"""

from __future__ import annotations

from pathlib import Path
import sys

from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parents[1] / "results" / "layout"
OUT.mkdir(parents=True, exist_ok=True)
BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8512"
TAG = sys.argv[2] if len(sys.argv) > 2 else "ok"
SIZE = sys.argv[3] if len(sys.argv) > 3 else "desktop"


def log(msg):
    print("step:", msg, flush=True)


def run(page):
    page.wait_for_selector("text=调整第 2 天", timeout=60000)
    page.locator("text=调整第 2 天").first.scroll_into_view_if_needed()
    page.locator("text=调整第 2 天").first.click()
    page.wait_for_timeout(1200)
    panel = page.locator("[data-testid='stExpander']:has-text('调整第 2 天')").first
    panel.scroll_into_view_if_needed()
    panel.locator("[data-testid='stSelectbox']").first.click()
    page.wait_for_timeout(1200)
    page.locator("[role='option']").filter(has_text="景山公园").first.click()
    page.wait_for_timeout(1600)
    log("已选景山公园")
    btn = panel.locator("button:has-text('更换地点'):visible").first
    log("按钮可见=" + str(btn.is_visible()) + " 禁用=" + str(btn.is_disabled()))
    btn.click()
    page.wait_for_timeout(5000)
    body = page.inner_text("body")
    log("候选标题出现=" + str("尚未修改原行程" in body) + " 无候选=" + str("原计划保留不改" in body))
    panel = page.locator("[data-testid='stExpander']:has-text('调整第 2 天')").first
    panel.scroll_into_view_if_needed()
    page.wait_for_timeout(500)
    page.screenshot(path=str(OUT / f"swap_{TAG}_{SIZE}.png"), full_page=(SIZE == "mobile"))
    log("截图完成")


with sync_playwright() as p:
    b = p.chromium.launch(channel="msedge", headless=True)
    if SIZE == "mobile":
        page = b.new_page(viewport={"width": 390, "height": 844}, device_scale_factor=2)
    else:
        page = b.new_page(viewport={"width": 1440, "height": 1000})
    page.goto(BASE, wait_until="domcontentloaded")
    page.wait_for_timeout(6000)
    run(page)
    if TAG == "ok" and SIZE == "desktop":
        page.click("button:has-text('采用这个'):visible")
        page.wait_for_timeout(3000)
        page.screenshot(path=str(OUT / "swap_applied_desktop.png"))
        log("截图：采用后")
        page.click("button:has-text('撤销修改'):visible")
        page.wait_for_timeout(3000)
        page.screenshot(path=str(OUT / "swap_undo_desktop.png"))
        log("截图：撤销后")
    b.close()
print("SHOTS_OK")
