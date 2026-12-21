import json
from playwright.sync_api import sync_playwright
def measure(pg):
    return pg.evaluate("""()=>({scrollLeft:Math.round(document.querySelector('.st-key-home_filters div[data-testid="stHorizontalBlock"]').scrollLeft),url:location.search})""")
with sync_playwright() as p:
    b=p.chromium.launch(channel="msedge")
    for g in ("guide","prov","pref","sort"):
        pg=b.new_page(viewport={"width":1440,"height":900})
        pg.goto(f"http://127.0.0.1:8511/?g={g}",wait_until="domcontentloaded")
        pg.wait_for_function("()=>document.querySelectorAll('.st-key-composer').length>0",timeout=90000)
        pg.wait_for_timeout(4000)
        print(g, json.dumps(measure(pg),ensure_ascii=False))
        pg.close()
    b.close()
