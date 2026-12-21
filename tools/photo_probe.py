import json, time
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b=p.chromium.launch(channel="msedge")
    pg=b.new_page(viewport={"width":1440,"height":900})
    pg.goto("http://127.0.0.1:8511",wait_until="domcontentloaded")
    pg.wait_for_function("()=>document.querySelectorAll('.st-key-composer').length>0",timeout=90000)
    for i in (3,8,12):
        pg.wait_for_timeout(3000)
        print(i, json.dumps(pg.evaluate("""()=>{const fs=[...document.querySelectorAll('.pc-face')];
          return {total:fs.length, withBg:fs.filter(f=>getComputedStyle(f).backgroundImage!=='none').length,
                  url:(getComputedStyle(fs[0]).backgroundImage||'').slice(0,80), perf:performance.getEntriesByType('resource').filter(r=>r.name.includes('unsplash')).length};}"""),ensure_ascii=False))
    b.close()
