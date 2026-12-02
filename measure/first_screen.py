"""Open a URL in headless Chrome; after load, report the first screen: URL after redirects, headings, visible input fields (type, label)."""
import json, sys
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b = p.chromium.launch(headless=True); pg = b.new_page(); pg.goto(sys.argv[1], wait_until='networkidle', timeout=90000); pg.wait_for_timeout(2000)
    fields = pg.evaluate("[...document.querySelectorAll('input,textarea,select')].filter(e=>e.offsetParent!==null && e.type!=='hidden').map(e=>({type:e.type, name:e.name||e.getAttribute('autocomplete')||'', label:(e.labels&&e.labels[0]?e.labels[0].innerText:(e.placeholder||e.getAttribute('aria-label')||'')).slice(0,40)}))")
    heads = pg.evaluate("[...document.querySelectorAll('h1,h2,h3,button')].map(e=>e.innerText.trim()).filter(x=>x).slice(0,12)")
    print(json.dumps({'url_after_load': pg.url, 'headings_and_buttons': heads, 'visible_fields': fields, 'fields_to_type': sum(1 for f in fields if f['type'] not in ('select-one', 'checkbox', 'radio'))}))
    b.close()
