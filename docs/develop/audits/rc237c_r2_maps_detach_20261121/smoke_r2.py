"""RC-237 (c) live lab smoke: R2 fetches symbol_maps through the detached, single-flight fetch.

Run right after the api recreate, so the symbol_maps cache is cold. No job is started: every POST names a map that
does not exist, so R2 answers 102 "Unknown symbol_map ..." after its maps wait.
  1. A cold POST answers the unknown-map refusal, which proves the maps arrived through Await, not not-ready.
  2. A second POST answers the same faster (cache hit).
  3. A POST from a client that disconnects early (a 0.2 s fetch abort), then a normal POST: the normal POST still
     answers the refusal. The probe worker was not killed (the api log is checked separately).
Usage: /usr/bin/python3 -B smoke_r2.py <out dir>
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
UNKNOWN = "rc237c-no-such-map"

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


JS_CALL = """async ([method, path, body, abortMs]) => {
  const ctl = new AbortController();
  if (abortMs > 0) setTimeout(() => ctl.abort(), abortMs);
  const t0 = performance.now();
  try {
    const r = await fetch('/api/v1' + path, {method, signal: ctl.signal, headers: {Authorization:
      localStorage.getItem('Authorization'), 'Content-Type': 'application/json'},
      body: body === null ? undefined : JSON.stringify(body)});
    return {status: r.status, json: await r.json().catch(() => null), ms: performance.now() - t0};
  } catch (e) {
    return {status: 0, json: null, aborted: String(e), ms: performance.now() - t0};
  }
}"""


def refused_unknown(res):
    j = res.get("json") or {}
    return j.get("code") == 102 and str(j.get("message", "")).startswith(f"Unknown symbol_map '{UNKNOWN}'")


with sync_playwright() as p:
    browser = p.chromium.launch(channel="chrome", headless=True)
    page = browser.new_context().new_page()

    def api(method, path, body=None, abort_ms=0):
        res = page.evaluate(JS_CALL, [method, path, body, abort_ms])
        log.append(f"{method} {path} {json.dumps(body)} abort={abort_ms} -> {res['status']} "
                   f"{res['ms']:.0f} ms {json.dumps(res.get('json'))[:400]} {res.get('aborted', '')}")
        return res

    page.goto(f"{BASE}/login")
    page.locator('input[name="email"]').first.fill(EMAIL)
    page.locator('input[type="password"]').first.fill(PASSWORD)
    page.locator('button[type="submit"]').first.click()
    page.wait_for_url(lambda u: "/login" not in u, timeout=30000)

    path = f"/datasets/{MUSIC}/coverage"
    cold = api("POST", path, {"symbol_map": UNKNOWN})
    check("1 cold POST answers the unknown-map refusal", refused_unknown(cold), f"{cold['ms']:.0f} ms")
    warm = api("POST", path, {"symbol_map": UNKNOWN})
    check("2 warm POST answers the same", refused_unknown(warm), f"{warm['ms']:.0f} ms")
    aborted = api("POST", path, {"symbol_map": UNKNOWN}, abort_ms=200)
    after = api("POST", path, {"symbol_map": UNKNOWN})
    check("3 POST after an aborted client still answers", refused_unknown(after),
          f"aborted={aborted.get('aborted', 'answered')} after={after['ms']:.0f} ms")
    browser.close()

(out / "smoke_out.txt").write_text("\n".join(log) + f"\nFAILS {fails}\n")
sys.exit(1 if fails else 0)
