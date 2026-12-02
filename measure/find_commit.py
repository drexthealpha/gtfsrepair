"""Look on a page's first screen for a deployed commit hash or version string (visible text, meta tags)."""
import json, re, sys
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b = p.chromium.launch(headless=True); pg = b.new_page(); pg.goto(sys.argv[1], wait_until='load'); pg.wait_for_timeout(3000)
    txt = pg.evaluate('document.body.innerText'); metas = pg.evaluate("[...document.querySelectorAll('meta')].map(m=>(m.name||m.getAttribute('property')||'')+'='+(m.content||''))")
    hexes = re.findall(r'\b[0-9a-f]{7,40}\b', txt)
    print(json.dumps({'url': sys.argv[1], 'visible_text_chars': len(txt), 'hex_strings_in_visible_text': hexes[:5],
                      'version_words_in_visible_text': re.findall(r'(?i)(version|commit|build)\s*\S*', txt)[:5],
                      'meta_with_version_or_commit': [m for m in metas if re.search(r'(?i)version|commit|build', m)][:5]}))
    b.close()
