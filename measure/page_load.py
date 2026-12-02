"""Open a URL in headless Chrome (Playwright, fresh profile, no cache); report navigation timing, bytes, requests,
and seconds until a CSS selector is visible. usage: page_load.py <url> <selector> [runs]"""
import json, sys, time
from playwright.sync_api import sync_playwright
url, sel = sys.argv[1], sys.argv[2]; runs = int(sys.argv[3]) if len(sys.argv) > 3 else 3
with sync_playwright() as p:
    b = p.chromium.launch(headless=True)
    for i in range(runs):
        ctx = b.new_context(); pg = ctx.new_page()
        t = time.perf_counter(); pg.goto(url, wait_until='load', timeout=60000)
        pg.wait_for_selector(sel, state='visible', timeout=60000); ready = time.perf_counter() - t
        pg.wait_for_timeout(3000)
        nav = pg.evaluate("JSON.stringify(performance.getEntriesByType('navigation')[0])")
        res = pg.evaluate("performance.getEntriesByType('resource').map(r=>[r.name,r.transferSize,r.encodedBodySize])")
        n = json.loads(nav)
        tot = n.get('transferSize', 0) + sum(r[1] for r in res); enc = n.get('encodedBodySize', 0) + sum(r[2] for r in res)
        foot = pg.evaluate("(document.querySelector('footer')||{}).innerText||''")
        print(json.dumps({'run': i + 1, 'url': url, 'selector': sel, 'seconds_to_selector_visible': round(ready, 3),
                          'domContentLoaded_ms': round(n['domContentLoadedEventEnd']), 'load_ms': round(n['loadEventEnd']),
                          'requests': 1 + len(res), 'transfer_bytes': tot, 'encoded_body_bytes': enc, 'footer_text': foot[:200]}))
        ctx.close()
    b.close()
