import json
from playwright.sync_api import sync_playwright
OUT="results/layout"
def snap(pg,name):
    pg.screenshot(path=f"{OUT}/{name}.png")
def state(pg):
    return pg.evaluate("""()=>({scope:document.querySelector('.pc-page-scope')?.innerText,
      pages:document.querySelector('.pc-page-no')?.innerText,
      cards:document.querySelectorAll('.pc-face').length,
      active:[...document.querySelectorAll('.st-key-home_filters button[kind="primary"]')].map(b=>b.innerText)})""")
with sync_playwright() as p:
    b=p.chromium.launch(channel="msedge")
    pg=b.new_page(viewport={"width":1440,"height":900})
    pg.goto("http://127.0.0.1:8511",wait_until="domcontentloaded")
    pg.wait_for_function("()=>document.querySelectorAll('.st-key-composer').length>0",timeout=90000)
    pg.wait_for_timeout(3500)
    print("init",json.dumps(state(pg),ensure_ascii=False))
    snap(pg,"home-v2-1440x900")
    pg.get_by_role("button",name="广东",exact=True).click()
    pg.wait_for_timeout(3000)
    print("guangdong",json.dumps(state(pg),ensure_ascii=False))
    snap(pg,"home-v2-guangdong")
    pg.get_by_role("button",name="带老人",exact=True).click()
    pg.wait_for_timeout(3000)
    print("gd+elder",json.dumps(state(pg),ensure_ascii=False))
    pg.get_by_role("button",name="🇨🇳 中国" ,exact=True).count() if False else None
    pg.get_by_role("button",name="出片率高",exact=True).click()
    pg.wait_for_timeout(3000)
    print("gd+elder+photo",json.dumps(state(pg),ensure_ascii=False))
    snap(pg,"home-v2-empty")
    pg.get_by_role("button",name="🌏 全部省份").click()
    pg.wait_for_timeout(1500)
    pg.get_by_role("button",name="👥 全部同行").click()
    pg.wait_for_timeout(1500)
    pg.get_by_role("button",name="🏷 全部特色").click()
    pg.wait_for_timeout(2500)
    print("reset",json.dumps(state(pg),ensure_ascii=False))
    pg.close()
    m=b.new_page(viewport={"width":390,"height":844},device_scale_factor=2)
    m.goto("http://127.0.0.1:8511",wait_until="domcontentloaded")
    m.wait_for_function("()=>document.querySelectorAll('.st-key-composer').length>0",timeout=90000)
    m.wait_for_timeout(4000)
    m.screenshot(path=f"{OUT}/home-v2-mobile.png")
    print("mobile",json.dumps(m.evaluate("""()=>({bar:document.querySelector('.st-key-home_filters')?.getBoundingClientRect().height,
      compTop:document.querySelector('.st-key-composer')?.getBoundingClientRect().top,
      scrollY:[document.scrollingElement.scrollHeight, innerHeight]})"""),ensure_ascii=False))
    b.close()
