"""F1：首页与结果页在 390 / 768 / 1280 下的横向溢出与遮挡检查，并留截图。"""

from __future__ import annotations

import json
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
BASE = "http://127.0.0.1:8514/"
OUT = ROOT / "results" / "layout"
SIZES = [(390, 844), (768, 1024), (1280, 900)]
report = []


def overflow(page):
    """页面横向是否溢出、哪些元素超出右边界。"""
    return page.evaluate("""()=>{
      const doc = document.documentElement;
      const out = {scrollW: doc.scrollWidth, clientW: doc.clientWidth, bad: []};
      const w = doc.clientWidth;
      document.querySelectorAll('body *').forEach(el=>{
        const r = el.getBoundingClientRect();
        if (r.width > 0 && r.right > w + 2 && getComputedStyle(el).position !== 'fixed') {
          const cs = getComputedStyle(el);
          if (cs.overflowX === 'auto' || cs.overflowX === 'scroll') return;
          out.bad.push({cls: String(el.className||'').slice(0,50), right: Math.round(r.right), w: Math.round(r.width)});
        }
      });
      out.bad = out.bad.slice(0, 6);
      return out;
    }""")


with sync_playwright() as p:
    browser = p.chromium.launch(channel="msedge")
    for width, height in SIZES:
        page = browser.new_page(viewport={"width": width, "height": height})
        page.goto(BASE, wait_until="domcontentloaded")
        page.wait_for_timeout(6000)
        home = overflow(page)
        page.screenshot(path=str(OUT / f"round07_home_{width}.png"))
        page.locator(".st-key-choose_bj1 button").first.click()
        page.wait_for_timeout(2500)
        page.locator(".st-key-trip_example button").first.click()
        page.wait_for_timeout(5000)
        result = overflow(page)
        page.screenshot(path=str(OUT / f"round07_result_{width}.png"))
        report.append({"width": width, "home": home, "result": result})
        page.close()
    browser.close()

print(json.dumps(report, ensure_ascii=False, indent=1))
