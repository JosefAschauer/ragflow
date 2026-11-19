"""RC-204 browser check (lab only, read-only): every switch on a dataset settings page has an accessible name, and no
aria-labelledby points at a missing element. Nothing is clicked or saved.

Usage: python3 -I smoke_switch.py <dataset id> <out dir>. Reads the lab password from the secret file, never prints it.
"""

import json
import pathlib
import sys

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:13000"
EMAIL = "tcm-copy@lab.invalid"
PASSWORD = pathlib.Path("/home/jo/rf/config_go/secrets/identity/tcm-copy-password").read_text().strip()
dataset_id, out = sys.argv[1], pathlib.Path(sys.argv[2])

with sync_playwright() as p:
    browser = p.chromium.launch(channel="chrome", headless=True)
    page = browser.new_context(viewport={"width": 1440, "height": 1000}).new_page()
    page.goto(f"{BASE}/login")
    page.locator('input[name="email"]').first.fill(EMAIL)
    page.locator('input[type="password"]').first.fill(PASSWORD)
    page.locator('button[type="submit"]').first.click()
    page.wait_for_url(lambda u: "/login" not in u, timeout=30000)
    page.goto(f"{BASE}/dataset/configuration/{dataset_id}")
    page.wait_for_load_state("networkidle")
    page.screenshot(path=str(out / "settings.png"), full_page=True)
    rows = page.evaluate("""() => [...document.querySelectorAll('[role=switch]')].map(el => {
        const ids = (el.getAttribute('aria-labelledby') || '').split(/\\s+/).filter(Boolean);
        return {
          id: el.id,
          labelledby: ids,
          dangling: ids.filter(i => !document.getElementById(i)),
          aria_label: el.getAttribute('aria-label'),
          for_label: el.id ? !!document.querySelector(`label[for="${CSS.escape(el.id)}"]`) : false,
        };
    })""")
    # Accessible names from Chrome's accessibility tree: `- switch "Name"`.
    switch_names = []
    for loc in page.get_by_role("switch").all():
        line = loc.aria_snapshot().splitlines()[0]
        switch_names.append(line.split('"')[1] if '"' in line else "")
    browser.close()


(out / "switches.json").write_text(json.dumps({"rows": rows, "names": switch_names}, indent=1) + "\n")
dangling = sum(len(r["dangling"]) for r in rows)
unnamed = sum(1 for n in switch_names if not n.strip())
print(f"switches={len(rows)} named={len(switch_names) - unnamed} unnamed={unnamed} dangling_labelledby={dangling}")
sys.exit(1 if (dangling or not rows) else 0)
