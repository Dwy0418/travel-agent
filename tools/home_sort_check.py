import json
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b=p.chromium.launch(channel="msedge")
    pg=b.new_page(viewport={"width":1440,"height":900})
    pg.goto("http://127.0.0.1:8511",wait_until="domcontentloaded")
    pg.wait_for_function("()=>document.querySelectorAll('.st-key-composer').length>0",timeout=90000)
    pg.wait_for_timeout(3500)
    st=lambda: pg.evaluate("""()=>({scope:document.querySelector('.pc-page-scope')?.innerText,
      chips:document.querySelectorAll('.st-key-home_filters button').length,
      cards:document.querySelectorAll('.pc-face').length,
      first3:[...document.querySelectorAll('.pc-title')].slice(0,3).map(e=>e.innerText)})""")
    print("init",json.dumps(st(),ensure_ascii=False))
    pg.get_by_role("button",name="💰 人均从低到高").click(); pg.wait_for_timeout(3000)
    print("budget",json.dumps(st(),ensure_ascii=False))
    pg.get_by_role("button",name="📅 天数从长到短").click(); pg.wait_for_timeout(3000)
    print("days",json.dumps(st(),ensure_ascii=False))
    pg.get_by_role("button",name="广东",exact=True).click(); pg.wait_for_timeout(3000)
    print("gd+days",json.dumps(st(),ensure_ascii=False))
    pg.get_by_role("button",name="📊 默认排序").click(); pg.wait_for_timeout(2500)
    pg.get_by_role("button",name="🌏 全部省份").click(); pg.wait_for_timeout(2500)
    print("reset",json.dumps(st(),ensure_ascii=False))
    pg.screenshot(path="results/layout/home-v3-1440x900.png")
    b.close()
