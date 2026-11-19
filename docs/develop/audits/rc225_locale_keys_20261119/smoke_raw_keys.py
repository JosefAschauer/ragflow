"""RC-225 browser check (lab only, read-only): the dataset settings page shows no raw locale key
(`<namespace>.<key>`) in its visible text, placeholders, aria labels or titles. Nothing is clicked or saved.

Usage: python3 -I smoke_raw_keys.py <dataset id> <out dir>. Reads the lab password from the secret file, never prints it.
"""

import json
import pathlib
import re
import sys

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:13000"
EMAIL = "tcm-copy@lab.invalid"
PASSWORD = pathlib.Path("/home/jo/rf/config_go/secrets/identity/tcm-copy-password").read_text().strip()
RAW_KEY = re.compile(r"\b(knowledgeConfiguration|knowledgeDetails|common|setting|chat|flow)\.[A-Za-z][A-Za-z0-9_.]*")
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
    page.wait_for_timeout(1500)
    page.screenshot(path=str(out / "settings.png"), full_page=True)
    texts = page.evaluate("""() => {
        const out = [document.body.innerText];
        for (const el of document.querySelectorAll('[placeholder],[aria-label],[title]')) {
          for (const a of ['placeholder', 'aria-label', 'title']) {
            const v = el.getAttribute(a); if (v) out.push(v);
          }
        }
        return out;
    }""")
    browser.close()

hits = sorted({m.group(0) for t in texts for m in RAW_KEY.finditer(t)})
(out / "raw_keys.json").write_text(json.dumps(hits, indent=1) + "\n")
print(f"raw_keys={len(hits)} {hits}")
sys.exit(1 if hits else 0)
