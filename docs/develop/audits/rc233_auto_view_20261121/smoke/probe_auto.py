"""RC-233 smoke setup probe (read only): the new Auto read (GET coverage, no symbol_map) for every lab dataset of
the lab account, polled while it answers auto_ready:false. Prints one line per dataset.
Usage: /usr/bin/python3 -B probe_auto.py
"""

import json
import pathlib
import time

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:13000"
EMAIL = "tcm-copy@lab.invalid"
PASSWORD = pathlib.Path("/home/jo/rf/config_go/secrets/identity/tcm-copy-password").read_text().strip()
JS_GET = """async (path) => {
  const r = await fetch('/api/v1' + path, {headers: {Authorization: localStorage.getItem('Authorization')}});
  return {status: r.status, json: await r.json().catch(() => null)};
}"""

with sync_playwright() as p:
    browser = p.chromium.launch(channel="chrome", headless=True)
    page = browser.new_context().new_page()
    page.goto(f"{BASE}/login")
    page.locator('input[name="email"]').first.fill(EMAIL)
    page.locator('input[type="password"]').first.fill(PASSWORD)
    page.locator('button[type="submit"]').first.click()
    page.wait_for_url(lambda u: "/login" not in u, timeout=30000)
    datasets = page.evaluate(JS_GET, "/datasets?page_size=100")["json"]["data"]
    for d in datasets:
        answer = None
        for _ in range(20):
            answer = page.evaluate(JS_GET, f"/datasets/{d['id']}/coverage")["json"]["data"]
            if answer.get("auto_ready") is not False:
                break
            time.sleep(3)
        print(d["id"], json.dumps(d["name"]), d.get("document_count"), json.dumps(answer)[:220])
    browser.close()
