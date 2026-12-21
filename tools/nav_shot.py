from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b=p.chromium.launch(channel="msedge")
    pg=b.new_page(viewport={"width":1440,"height":900})
    pg.goto("http://127.0.0.1:8511",wait_until="domcontentloaded")
    pg.wait_for_function("()=>document.querySelectorAll('.st-key-composer').length>0",timeout=90000)
    pg.wait_for_timeout(7000)
    pg.screenshot(path="results/layout/home-v4-1440.png",clip={"x":0,"y":0,"width":1440,"height":140})
    pg.screenshot(path="results/layout/home-v4-full.png")
    print(pg.evaluate("()=>document.querySelectorAll('.pc-face[data-bg]').length"))
    b.close()
