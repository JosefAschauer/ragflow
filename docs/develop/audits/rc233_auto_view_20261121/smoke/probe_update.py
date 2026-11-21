"""RC-233 smoke setup probe: how a throwaway dataset gets an embedding model and parser_config.symbol_domain.

Reads the existing music dataset (read only), creates one throwaway dataset, tries the update, prints every
answer, and deletes the throwaway. Usage: /usr/bin/python3 -B probe_update.py
"""

import json
import pathlib
import time

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:13000"
EMAIL = "tcm-copy@lab.invalid"
PASSWORD = pathlib.Path("/home/jo/rf/config_go/secrets/identity/tcm-copy-password").read_text().strip()
MUSIC = "fb3d6b9e7c4811f1b87fb7e4956d8186"
JS_CALL = """async ([method, path, body]) => {
  const r = await fetch('/api/v1' + path, {method, headers: {Authorization: localStorage.getItem('Authorization'),
    'Content-Type': 'application/json'}, body: body === null ? undefined : JSON.stringify(body)});
  return {status: r.status, json: await r.json().catch(() => null)};
}"""

with sync_playwright() as p:
    browser = p.chromium.launch(channel="chrome", headless=True)
    page = browser.new_context().new_page()

    def api(method, path, body=None):
        res = page.evaluate(JS_CALL, [method, path, body])
        print(f"{method} {path} {json.dumps(body)[:300]} -> {res['status']} {json.dumps(res['json'])[:700]}")
        return res

    page.goto(f"{BASE}/login")
    page.locator('input[name="email"]').first.fill(EMAIL)
    page.locator('input[type="password"]').first.fill(PASSWORD)
    page.locator('button[type="submit"]').first.click()
    page.wait_for_url(lambda u: "/login" not in u, timeout=30000)

    music = api("GET", f"/datasets?id={MUSIC}")["json"]["data"][0]
    print("music embedding_model:", music.get("embedding_model"), "parser_config keys:",
          sorted((music.get("parser_config") or {}).keys()))
    ds = api("POST", "/datasets", {"name": f"rc233-probe-{int(time.time())}",
                                   "embedding_model": music.get("embedding_model")})["json"]["data"]["id"]
    try:
        api("PUT", f"/datasets/{ds}", {"parser_config": {"symbol_domain": "astrology"}})
        got = api("GET", f"/datasets?id={ds}")["json"]["data"][0]
        print("after: embedding_model", got.get("embedding_model"),
              "parser_config.symbol_domain", (got.get("parser_config") or {}).get("symbol_domain"),
              "fork_parser_config.symbol_domain", (got.get("fork_parser_config") or {}).get("symbol_domain"))
        api("GET", f"/datasets/{ds}/coverage")
    finally:
        api("DELETE", "/datasets", {"ids": [ds]})
        browser.close()
