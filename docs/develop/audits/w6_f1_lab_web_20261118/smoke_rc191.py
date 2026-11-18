"""W6 f1 browser smoke (lab only): RC-191 through the served lab web.

On an upstream throwaway dataset that holds one unparsed document: change the chunk size, save, and the
apply-parser-settings dialog opens. Escape must close it without sending the apply request.

Usage: python3 -I smoke_rc191.py <dataset id> <out dir>. Reads the lab password from the secret file and never
prints it. System Chrome, headless.
"""

import pathlib
import sys

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:13000"
EMAIL = "tcm-copy@lab.invalid"
PASSWORD = pathlib.Path("/home/jo/rf/config_go/secrets/identity/tcm-copy-password").read_text().strip()

dataset_id, out = sys.argv[1], pathlib.Path(sys.argv[2])
writes = []
fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += 0 if ok else 1
    print(f"{'PASS' if ok else 'FAIL'} {name}: got {got!r} want {want!r}")


with sync_playwright() as p:
    browser = p.chromium.launch(channel="chrome", headless=True)
    page = browser.new_context(viewport={"width": 1440, "height": 1000}).new_page()
    page.on(
        "request",
        lambda r: writes.append(f"{r.method} {r.url}") if r.method in ("POST", "PUT", "PATCH", "DELETE") else None,
    )

    page.goto(f"{BASE}/login")
    page.locator('input[name="email"]').first.fill(EMAIL)
    page.locator('input[type="password"]').first.fill(PASSWORD)
    page.locator('button[type="submit"]').first.click()
    page.wait_for_url(lambda u: "/login" not in u, timeout=30000)
    check("login leaves /login", "/login" in page.url, False)

    page.goto(f"{BASE}/dataset/configuration/{dataset_id}")
    page.wait_for_load_state("networkidle")
    page.screenshot(path=str(out / "settings_loaded.png"), full_page=True)

    # The chunk token number (a parser setting; default 512) on the General Chunker tab.
    page.get_by_role("tab", name="General Chunker").click()
    page.wait_for_timeout(1000)
    field = next(el for el in page.locator('input[type="number"]').all() if el.is_visible() and el.input_value() == "512")
    field.fill("513")
    field.blur()
    page.get_by_role("button", name="Save", exact=True).click()

    dialog = page.get_by_role("alertdialog")
    dialog.wait_for(state="visible", timeout=15000)
    page.screenshot(path=str(out / "dialog_open.png"))
    check("apply dialog opened", dialog.is_visible(), True)

    before = len(writes)
    page.keyboard.press("Escape")
    dialog.wait_for(state="hidden", timeout=5000)
    page.wait_for_timeout(1500)
    page.screenshot(path=str(out / "after_escape.png"))
    check("dialog closed by Escape", dialog.is_visible(), False)
    apply_calls = [w for w in writes[before:] if "apply-parser-config" in w]
    check("no apply request after Escape", apply_calls, [])

    browser.close()

(out / "writes.txt").write_text("\n".join(writes) + "\n")
print(f"FAILS={fails}")
sys.exit(1 if fails else 0)
