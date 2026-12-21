import sys, json
from playwright.sync_api import sync_playwright

URL = "http://127.0.0.1:8511"
OUT = "results/layout"
VIEWS = [(1440, 900, "home-filters-1440x900"), (1280, 800, "home-filters-1280x800"), (1366, 768, "home-filters-1366x768")]

with sync_playwright() as p:
    b = p.chromium.launch(channel="msedge")
    for w, h, name in VIEWS:
        pg = b.new_page(viewport={"width": w, "height": h})
        pg.goto(URL, wait_until="domcontentloaded")
        pg.wait_for_function("()=>document.querySelectorAll('.st-key-composer').length>0", timeout=90000)
        pg.wait_for_timeout(4500)
        m = pg.evaluate("""()=>{
          const q=(s)=>document.querySelector(s);
          const bar=q('.st-key-home_filters');
          const mar=q('.hm-bar');
          const pages=q('.st-key-home_pages');
          const page=q('[class*="st-key-home_page_"]');
          const faces=[...document.querySelectorAll('.pc-face')];
          const comp=q('.st-key-composer');
          const cs=pages?getComputedStyle(pages):null;
          const r=(el)=>el?el.getBoundingClientRect():null;
          const rows=[...document.querySelectorAll('.st-key-home_pages div[data-testid="stHorizontalBlock"]')].slice(0,2).map(e=>r(e).bottom);
          return {
            marqueeH: r(mar)?r(mar).height:null,
            barH: r(bar)?r(bar).height:null,
            barTop: r(bar)?r(bar).top:null,
            faceH: faces.length?r(faces[0]).height:null,
            faceVar: cs?cs.getPropertyValue('--pc-face-h').trim():null,
            pagePadTop: page?getComputedStyle(page).paddingTop:null,
            pageH: r(page)?r(page).height:null,
            pagesH: r(pages)?r(pages).height:null,
            rowsBottom: rows,
            compTop: r(comp)?r(comp).top:null,
            chips: document.querySelectorAll('.st-key-home_filters button').length,
            chipRowScrollW: (()=>{const c=document.querySelector('.st-key-home_filters div[data-testid="stHorizontalBlock"]');return c?[c.scrollWidth, c.clientWidth]:null})(),
            primaryChip: (()=>{const b=document.querySelector('.st-key-home_filters button[kind="primary"]');return b?b.innerText:null})(),
            pageCount: document.querySelector('.pc-page-no')?.innerText,
          };
        }""")
        print(name, json.dumps(m, ensure_ascii=False))
        pg.screenshot(path=f"{OUT}/{name}.png")
        pg.close()
    b.close()
