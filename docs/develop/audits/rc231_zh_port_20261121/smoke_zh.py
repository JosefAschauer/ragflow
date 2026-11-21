"""RC-231 / RC-240 live lab smoke: the fork dataset settings page in zh.

Logs in, sets the UI language to zh (localStorage `lng` = `zh-Hans`, the lab's code, before the app boots), opens the music dataset's settings page and checks:
  1. ported zh labels render (标题感知检索, 构件分组), and the English labels they replace do not;
  2. no single-brace placeholder ({mode}, {completion}, ...) is visible anywhere on the page.
Read-only: nothing is saved (the account's language setting is untouched).
Usage: /usr/bin/python3 -B smoke_zh.py <out dir>
"""

import pathlib
import re
import sys

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:13000"
EMAIL = "tcm-copy@lab.invalid"
PASSWORD = pathlib.Path("/home/jo/rf/config_go/secrets/identity/tcm-copy-password").read_text().strip()
MUSIC = "fb3d6b9e7c4811f1b87fb7e4956d8186"

out = pathlib.Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
log = []
fails = 0


def check(name, ok, detail=""):
    global fails
    fails += 0 if ok else 1
    line = f"{'PASS' if ok else 'FAIL'} {name} {detail}"
    print(line, flush=True)
    log.append(line)


with sync_playwright() as p:
    browser = p.chromium.launch(channel="chrome", headless=True)
    page = browser.new_context(viewport={"width": 1440, "height": 2400}).new_page()
    page.goto(f"{BASE}/login")
    page.locator('input[name="email"]').first.fill(EMAIL)
    page.locator('input[type="password"]').first.fill(PASSWORD)
    page.locator('button[type="submit"]').first.click()
    page.wait_for_url(lambda u: "/login" not in u, timeout=30000)
    page.context.add_init_script("localStorage.setItem('lng', 'zh-Hans')")
    page.goto(f"{BASE}/dataset/configuration/{MUSIC}")
    page.wait_for_timeout(6000)
    log.append("html lang " + page.evaluate("document.documentElement.lang"))
    text = page.inner_text("body")
    (out / "page_text.txt").write_text(text)
    page.screenshot(path=str(out / "settings_zh.png"), full_page=True)
    check("page is in zh", "知识库" in text or "切片方法" in text)
    for zh_label, en_label in [("标题感知检索", "Heading-aware retrieval"), ("构件分组", "Artifact grouping")]:
        check(f"label {zh_label}", zh_label in text and en_label not in text)
    braces = sorted(set(re.findall(r"(?<!\{)\{[A-Za-z_]+\}(?!\})", text)))
    check("no single-brace placeholder visible", not braces, " ".join(braces))
    browser.close()

(out / "smoke_out.txt").write_text("\n".join(log) + f"\nFAILS {fails}\n")
sys.exit(1 if fails else 0)
