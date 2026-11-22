"""RC-233/237 (a) live lab smoke after the vendor 1a9bd5660 deploy: the zero-candidate reason is U2's text.

  1. R3 Auto on Psychology (no symbol_domain, no 'domain' meta) polls through a cold maps cache until settled; the
     answer is status none with auto_error starting with the new text and without the removed name clause.
  2. R2 Auto (no symbol_map) on Psychology refuses with the same text (code 102); no job starts.
  3. R3 Auto on the music dataset still resolves its own map "music".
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
PSY = "119fa2d4b2a511f181271de208d4ec14"
NEW = ("No symbol map resolves for this dataset. Set the dataset's parser_config.symbol_domain or apply a "
       "'domain' meta field. Available maps: ")
OLD_CLAUSE = "name the dataset after a map"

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

    def settle(ds):
        data = {}
        for _ in range(20):
            data = (api("GET", f"/datasets/{ds}/coverage").get("json") or {}).get("data") or {}
            if data.get("auto_ready") is not False:
                break
            time.sleep(3)
        return data

    data = settle(PSY)
    err = str(data.get("auto_error", ""))
    check("1 R3 Auto on Psychology answers U2's zero reason",
          data.get("status") == "none" and err.startswith(NEW) and OLD_CLAUSE not in err, json.dumps(data)[:300])
    j = api("POST", f"/datasets/{PSY}/coverage", {}).get("json") or {}
    msg = str(j.get("message", ""))
    check("2 R2 Auto on Psychology refuses with the same text", j.get("code") == 102 and msg == err, msg[:200])
    data = settle(MUSIC)
    check("3 R3 Auto on music resolves music", data.get("symbol_map") == "music" and "auto_error" not in data,
          json.dumps(data)[:200])
    browser.close()

(out / "smoke_out.txt").write_text("\n".join(log) + f"\nFAILS {fails}\n")
sys.exit(1 if fails else 0)
