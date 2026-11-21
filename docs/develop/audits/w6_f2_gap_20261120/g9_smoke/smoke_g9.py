"""W6 f2 G9 live smoke of the artifact-grouping stamp (lab only, evidence).

Through the served lab web (:13000) as the lab account:
  1. the document list of the fork-profile datasets `music` and `TCM` answers artifact_enrichment_version for every
     document, equal to the stored column (null / "" / version; expected values in <expected.json>, from a SELECT)
  2. has_active_tasks matches the in-flight artifact_enrichment row count of the dataset (from the same SELECT)
  3. the files view of `music` renders one grouping mark per listed document, with data-state matching the stamp,
     and no raw locale key
  4. a throwaway upstream dataset (dataset_kind=upstream, no fork profile) with one uploaded (not parsed) text file:
     the list leaves the key out; the dataset is deleted afterwards
Usage: /usr/bin/python3 -B smoke_g9.py <expected.json> <out dir>
Reads the lab password from the secret file and never prints it. System Chrome, headless.
"""

import json
import pathlib
import sys
import uuid

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:13000"
EMAIL = "tcm-copy@lab.invalid"
PASSWORD = pathlib.Path("/home/jo/rf/config_go/secrets/identity/tcm-copy-password").read_text().strip()

expected = json.loads(pathlib.Path(sys.argv[1]).read_text())
out = pathlib.Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
fails = 0
observed = {}


def check(name, ok, detail=""):
    global fails
    fails += 0 if ok else 1
    print(f"{'PASS' if ok else 'FAIL'} {name} {detail}"[:600])


def stamp_state(value):
    if value is None:
        return "not_run"
    return "done" if value.strip() else "not_run"


FETCH = """async ([method, url, body]) => {
  const headers = {Authorization: localStorage.getItem('Authorization')};
  const init = {method, headers};
  if (body !== null) { headers['Content-Type'] = 'application/json'; init.body = JSON.stringify(body); }
  const r = await fetch(url, init);
  return {status: r.status, body: await r.json()};
}"""

UPLOAD = """async ([url, name, text]) => {
  const fd = new FormData();
  fd.append('file', new File([text], name, {type: 'text/plain'}));
  const r = await fetch(url, {method: 'POST', headers: {Authorization: localStorage.getItem('Authorization')}, body: fd});
  return {status: r.status, body: await r.json()};
}"""

with sync_playwright() as p:
    browser = p.chromium.launch(channel="chrome", headless=True)
    page = browser.new_context(viewport={"width": 1600, "height": 1200}).new_page()
    page.goto(f"{BASE}/login")
    page.locator('input[name="email"]').first.fill(EMAIL)
    page.locator('input[type="password"]').first.fill(PASSWORD)
    page.locator('button[type="submit"]').first.click()
    page.wait_for_url(lambda u: "/login" not in u, timeout=30000)

    def api(method, url, body=None):
        return page.evaluate(FETCH, [method, url, body])

    # 1 + 2: list answers on the fork datasets.
    for name, want in expected["datasets"].items():
        res = api("GET", f"/api/v1/datasets/{want['id']}/documents?page=1&page_size=100")
        data = res["body"].get("data") or {}
        docs = data.get("docs") or []
        got = {d["id"]: d.get("artifact_enrichment_version", "<absent>") for d in docs}
        observed[name] = {"status": res["status"], "has_active_tasks": data.get("has_active_tasks"), "stamps": got}
        check(f"{name} list status", res["status"] == 200 and res["body"].get("code") == 0, str(res["status"]))
        check(f"{name} every document listed", set(got) == set(want["stamps"]), f"{len(got)} vs {len(want['stamps'])}")
        diff = {k: (got.get(k), v) for k, v in want["stamps"].items() if got.get(k, "<absent>") != v}
        check(f"{name} stamps equal the column", not diff, json.dumps(diff)[:300])
        check(f"{name} has_active_tasks", data.get("has_active_tasks") == (want["active_enrichment"] > 0 or
                                                                            want["active_ingestion"] > 0),
              f"{data.get('has_active_tasks')} active_enrichment={want['active_enrichment']}")

    # 3: files view marks on music.
    music = expected["datasets"]["music"]
    page.goto(f"{BASE}/dataset/files/{music['id']}")
    page.locator('[data-testid="document-parse-status"]').first.wait_for(timeout=30000)
    page.wait_for_timeout(1500)
    marks = page.locator('[data-testid="ds-file-artifact-grouping-status"]')
    states = [marks.nth(i).get_attribute("data-state") for i in range(marks.count())]
    rows = page.locator('[data-testid="document-parse-status"]').count()
    want_states = sorted(stamp_state(v) for v in music["stamps"].values())
    observed["music_marks"] = {"rows": rows, "states": states}
    check("music one mark per row", len(states) == rows and rows == len(music["stamps"]), f"{len(states)} marks, {rows} rows")
    check("music mark states match stamps", sorted(states) == want_states,
          f"done={states.count('done')} not_run={states.count('not_run')}")
    body = page.locator("body").inner_text()
    check("no raw locale key", "knowledgeDetails." not in body)
    check("labels rendered", "Grouped" in body and "Not grouped" in body)
    page.screenshot(path=str(out / "music_files.png"), full_page=True)

    # 4: throwaway dataset, one uploaded text file, no parse.
    ds_name = f"g9-smoke-{uuid.uuid4().hex[:8]}"
    # A plain create makes a fork-profile dataset in the lab (run 1 of this smoke); an upstream dataset needs
    # dataset_kind=upstream (unit 7, nonembed.sh). Upload only: no parse, no embedding call.
    created = api("POST", "/api/v1/datasets?dataset_kind=upstream",
                  {"name": ds_name, "embedding_model": "jinaai/jina-embeddings-v4@default@HuggingFace",
                   "parse_type": 1, "parser_id": "naive"})
    ds_id = ((created["body"] or {}).get("data") or {}).get("id")
    observed["throwaway"] = {"name": ds_name, "create": created["status"], "id": ds_id}
    check("throwaway created", bool(ds_id), json.dumps(created["body"])[:200])
    if ds_id:
        try:
            up = page.evaluate(UPLOAD, [f"/api/v1/datasets/{ds_id}/documents", "g9.txt", "G9 smoke text.\n"])
            observed["throwaway"]["upload"] = up["status"]
            check("throwaway upload", up["status"] == 200 and up["body"].get("code") == 0, json.dumps(up["body"])[:200])
            lst = api("GET", f"/api/v1/datasets/{ds_id}/documents?page=1&page_size=10")
            docs = (lst["body"].get("data") or {}).get("docs") or []
            observed["throwaway"]["docs"] = docs
            observed["throwaway"]["keys_present"] = ["artifact_enrichment_version" in d for d in docs]
            check("throwaway listed one document", len(docs) == 1, str(len(docs)))
            check("upstream throwaway (no fork profile) leaves the key out",
                  docs and not any(observed["throwaway"]["keys_present"]), json.dumps(observed["throwaway"]["keys_present"]))
        finally:
            deleted = api("DELETE", "/api/v1/datasets", {"ids": [ds_id]})
            observed["throwaway"]["delete"] = deleted["body"]
            check("throwaway deleted", deleted["status"] == 200 and deleted["body"].get("code") == 0,
                  json.dumps(deleted["body"])[:200])
    browser.close()

(out / "observed.json").write_text(json.dumps(observed, indent=2) + "\n")
print(f"FAILS={fails}")
sys.exit(1 if fails else 0)
