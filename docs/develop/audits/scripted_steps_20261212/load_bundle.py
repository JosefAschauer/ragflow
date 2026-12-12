"""Bundle-load gate (feedback_web_unit_needs_bundle_load): load a served dist and require zero page errors and a
rendered #root. Run with /usr/bin/python3 -B (Playwright is in the user site).

Usage: load_bundle.py <url> <out.json>
Exit 0 only when no pageerror fired and #root has at least one child element after the load settles.
"""

import json
import sys

from playwright.sync_api import sync_playwright

url, out = sys.argv[1], sys.argv[2]
errors = []
with sync_playwright() as p:
    browser = p.chromium.launch(channel="chrome", headless=True)  # the installed Chrome; the bundled shell is absent
    page = browser.new_page()
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(url, wait_until="load", timeout=60000)
    page.wait_for_timeout(5000)
    children = page.evaluate("(() => { const r = document.querySelector('#root'); return r ? r.childElementCount : -1; })()")
    browser.close()
with open(out, "w") as f:
    json.dump({"url": url, "page_errors": errors, "root_children": children}, f, indent=1)
print(f"page_errors={len(errors)} root_children={children}")
sys.exit(0 if not errors and children > 0 else 1)
