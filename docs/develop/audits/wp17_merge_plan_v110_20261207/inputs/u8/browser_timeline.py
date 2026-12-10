"""U8 runtime probe, read-only: the dataset compilation page shows a Timeline tab, and the compilation template
editor lists the Timeline builtin.

Usage: /usr/bin/python3 -B browser_timeline.py <base url> <dataset id> <out dir>
Login as in u7/browser_card.py. Clicks: login, the Timeline tab, the template select (opened, nothing picked).
Nothing is saved or generated.
"""

import pathlib
import sys

from playwright.sync_api import sync_playwright

BASE, KB, out = sys.argv[1].rstrip("/"), sys.argv[2], pathlib.Path(sys.argv[3])
out.mkdir(parents=True, exist_ok=True)
EMAIL = "tcm-copy@lab.invalid"
PASSWORD = pathlib.Path("/home/jo/rf/config_go/secrets/identity/tcm-copy-password").read_text().strip()
errors = []

with sync_playwright() as p:
    browser = p.chromium.launch(channel="chrome", headless=True)
    page = browser.new_context(viewport={"width": 1600, "height": 1100}).new_page()
    page.on("console", lambda m: m.type == "error" and errors.append(f"[{page.url}] {m.text[:300]}"))
    page.on("pageerror", lambda e: errors.append(f"[{page.url}] {str(e)[:300]}"))
    page.goto(f"{BASE}/login")
    page.locator('input[name="email"]').first.fill(EMAIL)
    page.locator('input[type="password"]').first.fill(PASSWORD)
    page.locator('button[type="submit"]').first.click()
    page.wait_for_url(lambda u: "/login" not in u, timeout=30000)

    page.goto(f"{BASE}/dataset/compilation/{KB}")
    page.wait_for_timeout(5000)
    page.screenshot(path=str(out / "compilation.png"), full_page=True)
    nav_text = page.locator("body").inner_text()
    (out / "compilation.txt").write_text(nav_text)
    tab = page.get_by_text("Timeline", exact=True)
    tab_count = tab.count()
    tab_text = ""
    if tab_count:
        tab.first.click()
        page.wait_for_timeout(4000)
        page.screenshot(path=str(out / "compilation_timeline.png"), full_page=True)
        tab_text = page.locator("body").inner_text()
        (out / "compilation_timeline.txt").write_text(tab_text)

    page.goto(f"{BASE}/compilation-templates/edit-next")
    page.wait_for_timeout(5000)
    page.screenshot(path=str(out / "template_editor.png"), full_page=True)
    page.get_by_text("Select value", exact=True).first.click()
    page.wait_for_timeout(2000)
    page.screenshot(path=str(out / "template_editor_select.png"), full_page=True)
    options = page.get_by_role("option").all_inner_texts()
    tpl_text = page.locator("body").inner_text()
    (out / "template_editor.txt").write_text(tpl_text + "\n--- options ---\n" + "\n".join(options))
    browser.close()

print(f"template select options: {options}")

print(f"{'PASS' if tab_count else 'FAIL'} Timeline tab on the compilation page: matches={tab_count}")
print(f"after click: 'No timeline yet' present={'No timeline yet' in tab_text}")
print(f"{'PASS' if any('imeline' in o for o in options) else 'FAIL'} template select lists Timeline")
print(f"console/page errors: {len(errors)}")
for e in errors:
    print("  ", e)
