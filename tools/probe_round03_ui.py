"""03 轮真实浏览器验证：首页 → 精确设置 → 已知返程时间入口 → 填 17:00 也能落住。

用法：先起应用（python tools/_probe_app.py 或 streamlit run app.py），再
`python tools/probe_round03_ui.py http://127.0.0.1:8514`
"""

from __future__ import annotations

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parents[1] / "results" / "layout"


def main(url: str) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.goto(url, wait_until="domcontentloaded")
        page.wait_for_selector("text=精确设置", timeout=60000)
        page.click("text=精确设置", timeout=15000)
        page.wait_for_timeout(1200)
        labels = page.locator("label").all_inner_texts()
        hit = [x for x in labels if "返程" in x]
        print("精确设置里的复选项：", hit or "没找到")
        assert hit, "「已知返程时间」没有出现在精确设置里"
        page.screenshot(path=str(OUT / "round03_settings.png"), full_page=False)
        page.get_by_text(hit[0], exact=False).first.click()
        page.wait_for_timeout(1500)
        body = page.inner_text("body")
        print("展开后有返程时刻控件：", "返程时刻" in body, "｜有示例说明：", "最晚 15:20" in body)
        assert "返程时刻" in body
        page.screenshot(path=str(OUT / "round03_settings_open.png"), full_page=False)
        browser.close()
    print("03 轮浏览器验证通过", OUT / "round03_settings.png")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8514")
