from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b=p.chromium.launch(channel="msedge")
    m=b.new_page(viewport={"width":390,"height":844},device_scale_factor=2)
    m.goto("http://127.0.0.1:8511",wait_until="domcontentloaded")
    m.wait_for_function("()=>document.querySelectorAll('.st-key-composer').length>0",timeout=90000)
    m.wait_for_timeout(4000)
    m.screenshot(path="results/layout/home-v2-mobile2.png")
    b.close()
