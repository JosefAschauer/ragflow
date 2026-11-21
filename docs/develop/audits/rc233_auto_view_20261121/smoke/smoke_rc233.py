"""RC-233 live lab smoke (design.md "Gates"): the corpus-gaps Auto view reads the run of the map Auto resolves.

On the lab account's music dataset, whose Auto map is music (map A; a throwaway cannot be given a symbol_domain:
the lab dataset update stores none, probe_update.py), with no music run of this account:
  1. an Auto read (GET coverage, no symbol_map) before any run answers map A (after not-ready polls, if any);
  2. a named run of map B (chemistry, 32 probe queries), started by a second client (a plain API POST), leaves
     the Auto read on map A: status none, symbol_map A; the page's Auto option still reads "Auto (A)";
  3. the named view shows map B's run.
Writes one chemistry coverage run of the lab account to the eval store.
Usage: /usr/bin/python3 -B smoke_rc233.py <out dir>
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
  const r = await fetch('/api/v1' + path, {method, headers: {Authorization: localStorage.getItem('Authorization'),
    'Content-Type': 'application/json'}, body: body === null ? undefined : JSON.stringify(body)});
  return {status: r.status, json: await r.json().catch(() => null)};
}"""


with sync_playwright() as p:
    browser = p.chromium.launch(channel="chrome", headless=True)
    page = browser.new_context(viewport={"width": 1440, "height": 1000}).new_page()

    def api(method, path, body=None):
        res = page.evaluate(JS_CALL, [method, path, body])
        log.append(f"{method} {path} {json.dumps(body)} -> {res['status']} {json.dumps(res['json'])[:600]}")
        return res

    page.goto(f"{BASE}/login")
    page.locator('input[name="email"]').first.fill(EMAIL)
    page.locator('input[type="password"]').first.fill(PASSWORD)
    page.locator('button[type="submit"]').first.click()
    page.wait_for_url(lambda u: "/login" not in u, timeout=30000)

    maps = api("GET", "/symbol_maps")["json"]["data"]
    ds, map_a, map_b = "fb3d6b9e7c4811f1b87fb7e4956d8186", "music", "chemistry"
    check("maps available", map_a in maps and map_b in maps, json.dumps(maps))
    try:
        # 1. Auto read before any run: map A (not-ready answers are polled like the web does).
        auto = None
        for _ in range(40):
            auto = api("GET", f"/datasets/{ds}/coverage")["json"]["data"]
            if auto.get("auto_ready") is not False:
                break
            time.sleep(3)
        check("1 Auto read answers map A", auto == {"status": "none", "symbol_map": map_a}, json.dumps(auto))

        # 2. A second client starts a named run of map B.
        start = api("POST", f"/datasets/{ds}/coverage", {"symbol_map": map_b})["json"]
        check("2 named start of map B", (start or {}).get("code") == 0
              and start["data"].get("symbol_map") == map_b, json.dumps(start)[:300])
        auto = api("GET", f"/datasets/{ds}/coverage")["json"]["data"]
        check("2 Auto read stays on map A", auto == {"status": "none", "symbol_map": map_a}, json.dumps(auto))
        named = api("GET", f"/datasets/{ds}/coverage?symbol_map={map_b}")["json"]["data"]
        check("3 named read shows map B's run", named.get("symbol_map") == map_b
              and named.get("status") in ("running", "done"), json.dumps(named)[:300])

        # The page: Auto label and view on map A; the named view on map B's run.
        page.goto(f"{BASE}/dataset/corpus-gaps/{ds}")
        select = page.locator("select[aria-label='Symbol map']")
        select.wait_for(timeout=30000)
        page.get_by_role("option", name=f"Auto ({map_a})").wait_for(state="attached", timeout=30000)
        check("2 page Auto label is map A", True, f"Auto ({map_a})")
        page.get_by_text("Run the probe to see coverage").wait_for(timeout=30000)
        check("2 page Auto view is A's (none)", True)
        page.screenshot(path=str(out / "auto_view.png"), full_page=True)
        select.select_option(map_b)
        page.wait_for_function("() => !document.body.innerText.includes('Run the probe to see coverage')",
                               timeout=30000)
        body = page.locator("body").inner_text()
        check("3 page named view shows B's run", "Probing" in body or "covered" in body, body[:200].replace("\n", " | "))
        options = page.locator("select[aria-label='Symbol map'] option").all_text_contents()
        check("2 Auto label unchanged with B shown", options[0] == f"Auto ({map_a})", json.dumps(options))
        page.screenshot(path=str(out / "named_view.png"), full_page=True)
    finally:
        (out / "smoke_out.txt").write_text("\n".join(log) + "\n")
        browser.close()

print(f"FAILS={fails}")
sys.exit(1 if fails else 0)
