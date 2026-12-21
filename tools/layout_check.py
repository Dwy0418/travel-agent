"""首页吸底输入卡布局巡检：按桌面 / 窄屏两种视口截图，并输出关键尺寸。

用法： .\.venv\Scripts\python.exe tools\layout_check.py [端口] [输出目录]
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

PORT = sys.argv[1] if len(sys.argv) > 1 else "8511"
OUT = Path(sys.argv[2] if len(sys.argv) > 2 else "results/layout")

VIEWPORTS = [(1440, 900, "desktop"), (1280, 800, "laptop"), (390, 844, "mobile")]

MEASURE = """
() => {
  const q = (s) => document.querySelector(s);
  const box = (e) => { if (!e) return null; const r = e.getBoundingClientRect();
    return {x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height)}; };
  const composer = q('.st-key-composer');
  const page = q('[class*="st-key-home_page_"]');
  const faces = Array.from(document.querySelectorAll('[class*="st-key-home_page_"] .pc-face'));
  const home = q('.st-key-home_pages');
  return {
    vw: innerWidth, vh: innerHeight,
    composer: box(composer),
    composerVar: getComputedStyle(document.documentElement).getPropertyValue('--ci-composer-h').trim(),
    pagePadBottom: page ? getComputedStyle(page).paddingBottom : null,
    page: box(page),
    face: box(faces[0]),
    facesInPage: faces.length,
    homeScroll: home ? {h: home.clientHeight, sh: home.scrollHeight} : null,
  };
}
"""


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    report = {}
    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(channel="msedge")
        except Exception:
            browser = p.chromium.launch()
        for w, h, tag in VIEWPORTS:
            ctx = browser.new_context(viewport={"width": w, "height": h}, device_scale_factor=1)
            page = ctx.new_page()
            page.goto(f"http://127.0.0.1:{PORT}/", wait_until="load", timeout=60000)
            page.wait_for_selector(".st-key-composer", timeout=60000)
            page.wait_for_timeout(4500)
            data = page.evaluate(MEASURE)
            report[tag] = data
            page.screenshot(path=str(OUT / f"{tag}-p1.png"))
            # 翻到第二页，确认后续页同样给卡片让位
            page.evaluate("""() => { const sc = document.querySelector('.st-key-home_pages');
                sc.scrollTo({top: sc.clientHeight, behavior: 'instant'}); }""")
            page.wait_for_timeout(1500)
            report[f"{tag}-p2"] = page.evaluate(MEASURE)
            page.screenshot(path=str(OUT / f"{tag}-p2.png"))
            ctx.close()
        browser.close()
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
