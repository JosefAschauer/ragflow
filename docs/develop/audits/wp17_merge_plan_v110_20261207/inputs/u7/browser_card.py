"""U7 runtime probe, read-only: the data-source page lists "Dingtalk AI Table" under Business applications.

Usage: /usr/bin/python3 -B browser_card.py <base url> <out dir>
Login as in u13/f17/browser_f17_f18.py. No click beyond login; nothing is saved.
"""

import pathlib
import sys

from playwright.sync_api import sync_playwright

BASE, out = sys.argv[1].rstrip("/"), pathlib.Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
EMAIL = "tcm-copy@lab.invalid"
PASSWORD = pathlib.Path("/home/jo/rf/config_go/secrets/identity/tcm-copy-password").read_text().strip()
errors = []

with sync_playwright() as p:
    browser = p.chromium.launch(channel="chrome", headless=True)
    page = browser.new_context(viewport={"width": 1600, "height": 1100}).new_page()
    page.on("console", lambda m: m.type == "error" and errors.append(m.text[:300]))
    page.on("pageerror", lambda e: errors.append(str(e)[:300]))
    page.goto(f"{BASE}/login")
    page.locator('input[name="email"]').first.fill(EMAIL)
    page.locator('input[type="password"]').first.fill(PASSWORD)
    page.locator('button[type="submit"]').first.click()
    page.wait_for_url(lambda u: "/login" not in u, timeout=30000)
    page.goto(f"{BASE}/integrations/data-source")
    page.wait_for_timeout(5000)
    page.screenshot(path=str(out / "data_source.png"), full_page=True)
    text = page.locator("body").inner_text()
    (out / "data_source.txt").write_text(text)
    browser.close()

i_cat = text.find("Business applications")
i_card = text.find("Dingtalk AI Table")
later = [text.find(h, i_cat + 1) for h in ("Other", "Collaboration", "Cloud storage", "Developer", "Communication")]
next_heading = min([x for x in later if x > i_cat] or [len(text)])
ok = i_cat >= 0 and i_cat < i_card < next_heading
print(f"{'PASS' if ok else 'FAIL'} card under Business applications: cat={i_cat} card={i_card} next={next_heading}")
print(f"console/page errors: {len(errors)}")
for e in errors:
    print("  ", e)
