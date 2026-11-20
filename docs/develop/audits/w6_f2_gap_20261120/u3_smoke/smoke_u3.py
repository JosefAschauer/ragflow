"""W6 f2 U3 browser smoke of the corpus gaps page (lab only, evidence, no write).

Through the served lab web (:13000), on the lab account's existing `music` dataset, with no probe started:
  1. the dataset sidebar shows "Corpus gaps" and navigates to /dataset/corpus-gaps/<id>
  2. the page reads the coverage answer (GET, free) and shows the none state with an enabled "Run probe"
  3. the symbol-map selector lists Auto plus every map GET /symbol_maps answers
  4. no raw locale key is rendered, and the page sent no write request
Usage: /usr/bin/python3 -B smoke_u3.py <out dir>
Reads the lab password from the secret file and never prints it. System Chrome, headless.
"""

import json
import pathlib
import sys

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:13000"
EMAIL = "tcm-copy@lab.invalid"
PASSWORD = pathlib.Path("/home/jo/rf/config_go/secrets/identity/tcm-copy-password").read_text().strip()
DATASET = "fb3d6b9e7c4811f1b87fb7e4956d8186"  # music

out = pathlib.Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
writes, coverage_reads = [], []
fails = 0


def check(name, ok, detail=""):
    global fails
    fails += 0 if ok else 1
    print(f"{'PASS' if ok else 'FAIL'} {name} {detail}")


def on_response(resp):
    req = resp.request
    if "/api/" not in req.url or "/auth/" in req.url or "/login" in req.url:
        return
    if req.method in ("POST", "PUT", "PATCH", "DELETE") and "/coverage" in req.url:
        writes.append({"method": req.method, "url": req.url})
    if req.method == "GET" and req.url.split("?")[0].endswith(f"/datasets/{DATASET}/coverage"):
        try:
            coverage_reads.append({"url": req.url, "status": resp.status, "answer": resp.json()})
        except Exception:
            coverage_reads.append({"url": req.url, "status": resp.status, "answer": None})


with sync_playwright() as p:
    browser = p.chromium.launch(channel="chrome", headless=True)
    page = browser.new_context(viewport={"width": 1440, "height": 1000}).new_page()
    page.on("response", on_response)

    page.goto(f"{BASE}/login")
    page.locator('input[name="email"]').first.fill(EMAIL)
    page.locator('input[type="password"]').first.fill(PASSWORD)
    page.locator('button[type="submit"]').first.click()
    page.wait_for_url(lambda u: "/login" not in u, timeout=30000)

    page.goto(f"{BASE}/dataset/files/{DATASET}")
    link = page.get_by_role("link", name="Corpus gaps")
    link.wait_for(timeout=30000)
    check("sidebar entry", link.get_attribute("href") == f"/dataset/corpus-gaps/{DATASET}", link.get_attribute("href"))
    link.click()
    page.wait_for_url(f"**/dataset/corpus-gaps/{DATASET}", timeout=30000)
    check("route", page.url.endswith(f"/dataset/corpus-gaps/{DATASET}"), page.url)

    page.get_by_text("Run the probe to see coverage").wait_for(timeout=30000)
    check("heading", page.get_by_role("heading", name="Corpus gaps").is_visible())
    button = page.get_by_role("button", name="Run probe")
    page.wait_for_timeout(1000)
    check("run button enabled", button.is_enabled())

    maps = page.evaluate("async () => (await (await fetch('/api/v1/symbol_maps', {headers: "
                         "{Authorization: localStorage.getItem('Authorization')}})).json()).data")
    options = page.locator("select[aria-label='Symbol map'] option").all_text_contents()
    check("selector options", options == ["Auto (dataset domain)", *maps], json.dumps(options))

    body = page.locator("body").inner_text()
    check("no raw locale key", "knowledgeDetails." not in body and "corpusGapsPage" not in body)
    check("coverage read answered none", bool(coverage_reads) and all(
        r["status"] == 200 and (r["answer"] or {}).get("data") == {"status": "none"} for r in coverage_reads),
        json.dumps(coverage_reads))
    check("no coverage write", writes == [], json.dumps(writes))
    page.screenshot(path=str(out / "corpus_gaps_none.png"), full_page=True)
    (out / "observed.json").write_text(json.dumps({"options": options, "coverage_reads": coverage_reads,
                                                   "writes": writes}, indent=2) + "\n")
    browser.close()

print(f"FAILS={fails}")
sys.exit(1 if fails else 0)
