"""RC-237 (b) live lab smoke: coverage Auto still resolves on a healthy read after the deploy.

The read-failure answers (ReadFailure with auto_ready false, ConfigUnreadable) are pinned by unit tests only: a live
database or doc-meta failure is not induced here. This smoke checks that the new error path does not fire on a
healthy dataset and that R2's named-map refusal is unchanged. No job is started.
  1. R3 Auto on the music dataset: polls through a cold maps cache (auto_ready false) until a settled answer, which
     names symbol_map "music" and carries neither new refusal text.
  2. R2 with an unknown map answers 102 "Unknown symbol_map ..." (no job).
Usage: /usr/bin/python3 -B smoke_coverage.py <out dir>
Reads the lab password from the secret file and never prints it. System Chrome, headless.
"""

import json
import pathlib
import sys
import time

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:13000"
EMAIL = "tcm-copy@lab.invalid"
PASSWORD = pathlib.Path("/home/jo/rf/config_go/secrets/identity/tcm-copy-password").read_text().strip()
MUSIC = "fb3d6b9e7c4811f1b87fb7e4956d8186"
UNKNOWN = "rc237ab-no-such-map"
NEW_TEXTS = ("Symbol-domain detection could not read", "Symbol-domain detection cannot read")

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


JS_CALL = """async ([method, path, body]) => {
  const r = await fetch('/api/v1' + path, {method, headers: {Authorization:
    localStorage.getItem('Authorization'), 'Content-Type': 'application/json'},
    body: body === null ? undefined : JSON.stringify(body)});
  return {status: r.status, json: await r.json().catch(() => null)};
}"""

with sync_playwright() as p:
    browser = p.chromium.launch(channel="chrome", headless=True)
    page = browser.new_context().new_page()

    def api(method, path, body=None):
        res = page.evaluate(JS_CALL, [method, path, body])
        log.append(f"{method} {path} {json.dumps(body)} -> {res['status']} {json.dumps(res.get('json'))[:400]}")
        return res

    page.goto(f"{BASE}/login")
    page.locator('input[name="email"]').first.fill(EMAIL)
    page.locator('input[type="password"]').first.fill(PASSWORD)
    page.locator('button[type="submit"]').first.click()
    page.wait_for_url(lambda u: "/login" not in u, timeout=30000)

    path = f"/datasets/{MUSIC}/coverage"
    data = {}
    for _ in range(20):
        data = (api("GET", path).get("json") or {}).get("data") or {}
        if data.get("auto_ready") is not False:
            break
        time.sleep(3)
    err = str(data.get("auto_error", ""))
    check("1 R3 Auto resolves music without a read-error answer",
          data.get("symbol_map") == "music" and "auto_ready" not in data and not err.startswith(NEW_TEXTS),
          json.dumps(data)[:200])
    res = api("POST", path, {"symbol_map": UNKNOWN})
    j = res.get("json") or {}
    check("2 R2 unknown map refusal unchanged",
          j.get("code") == 102 and str(j.get("message", "")).startswith(f"Unknown symbol_map '{UNKNOWN}'"))
    browser.close()

(out / "smoke_out.txt").write_text("\n".join(log) + f"\nFAILS {fails}\n")
sys.exit(1 if fails else 0)
