"""W6 f2 U1 browser pass (lab only, evidence, no code change).

Through the served lab web (:13000), on a throwaway fork-profile dataset:
  1. create dialog (fork kind) -> POST /api/v1/datasets body
  2. settings form save (chunk token number +1) -> PUT /api/v1/datasets/<id> body
  3. one small .txt uploaded (no parse), then the document chunk-method dialog save (chunk token number +1)
     -> PATCH /api/v1/datasets/<id>/documents/<doc> body
Writes every write request (method, url, JSON body, response) to <out>/writes.json and the ids to <out>/ids.json.
Stored rows are checked afterwards with read-only SELECTs; `delete` mode removes the throwaway.

Usage: /usr/bin/python3 -B smoke_f2.py run <out dir>
       /usr/bin/python3 -B smoke_f2.py delete <out dir>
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

mode, out = sys.argv[1], pathlib.Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
writes = []
fails = 0


def check(name, ok, detail=""):
    global fails
    fails += 0 if ok else 1
    print(f"{'PASS' if ok else 'FAIL'} {name} {detail}")


def on_response(resp):
    req = resp.request
    # Never capture the login request: its body is the encrypted password.
    if req.method not in ("POST", "PUT", "PATCH", "DELETE") or "/api/" not in req.url or "/auth/" in req.url:
        return
    try:
        body = req.post_data_json
    except Exception:
        body = "<non-json>"
    try:
        answer = resp.json()
    except Exception:
        answer = None
    writes.append({"method": req.method, "url": req.url, "body": body, "status": resp.status, "answer": answer})


def api(page, method, path, body=None):
    """A request with the page's own token (the web stores it in localStorage)."""
    return page.evaluate(
        """async ([method, path, body]) => {
            const r = await fetch(path, {method, headers: {'Content-Type': 'application/json',
              Authorization: localStorage.getItem('Authorization')}, body: body ? JSON.stringify(body) : undefined});
            return await r.json();
        }""",
        [method, path, body],
    )


def wait_writes(page, pred, since=0, timeout_ms=15000):
    """The captured writes after index `since` that match `pred`, waiting (bounded) for the first one."""
    waited = 0
    while waited < timeout_ms:
        got = [w for w in writes[since:] if pred(w)]
        if got:
            page.wait_for_timeout(500)
            return [w for w in writes[since:] if pred(w)]
        page.wait_for_timeout(250)
        waited += 250
    return []


def shot(page, name):
    page.screenshot(path=str(out / f"{name}.png"), full_page=True)


def bump_token_number(page, scope, old):
    """Raise the visible chunk token number field from `old` by one (512 is the default; the document
    dialog shows the dataset's saved value, which the document's config snapshot took at upload)."""
    inputs = [el for el in scope.locator('input[type="number"]').all() if el.is_visible()]
    print("visible number inputs:", [el.input_value() for el in inputs])
    field = next(el for el in inputs if el.input_value() == str(old))
    field.fill(str(old + 1))
    field.blur()
    return old, old + 1


with sync_playwright() as p:
    browser = p.chromium.launch(channel="chrome", headless=True)
    page = browser.new_context(viewport={"width": 1440, "height": 1000}).new_page()
    page.on("response", on_response)

    # The lab account has a default chat model only, so upstream's empty-model warning (a blocking modal) opens on
    # the create dialog. Add an embedding entry to this browser's copy of GET /models/default only; the account is
    # not changed. The dialog's embedding select then shows that model (name and instance resolved from the
    # account's own model list, screenshot 1_create_dialog.png).
    def add_embedding_default(route):
        resp = route.fetch()
        data = resp.json()
        data["data"]["models"].append({"model_provider": "HuggingFace", "model_instance": "default",
                                       "model_name": "jinaai/jina-embeddings-v4", "model_type": "embedding",
                                       "enable": True})
        route.fulfill(response=resp, json=data)

    page.route("**/api/v1/models/default", add_embedding_default)

    page.goto(f"{BASE}/login")
    page.locator('input[name="email"]').first.fill(EMAIL)
    page.locator('input[type="password"]').first.fill(PASSWORD)
    page.locator('button[type="submit"]').first.click()
    page.wait_for_url(lambda u: "/login" not in u, timeout=30000)

    if mode == "delete":
        ids = json.loads((out / "ids.json").read_text())
        ret = api(page, "DELETE", "/api/v1/datasets", {"ids": [ids["dataset_id"]]})
        print("delete:", json.dumps(ret))
        (out / "delete.json").write_text(json.dumps(ret, indent=2) + "\n")
        browser.close()
        sys.exit(0 if ret.get("code") == 0 else 1)

    ids = {}
    try:
        # 1. Create dialog, fork kind (the default), chunk method General.
        name = f"w6f2-u1-throwaway-{int(time.time())}"
        page.goto(f"{BASE}/datasets")
        page.wait_for_load_state("networkidle")
        page.get_by_role("button", name="Create dataset").first.click()
        dialog = page.get_by_role("dialog")
        dialog.wait_for(state="visible", timeout=15000)
        check("fork kind preselected", dialog.get_by_test_id("dataset-kind-fork").get_attribute("data-state") == "checked")
        dialog.locator('input[name="name"]').fill(name)
        shot(page, "1_create_dialog")
        combos = dialog.get_by_role("combobox").all()
        print("create comboboxes:", [c.inner_text() for c in combos])
        combos[-1].click()
        page.get_by_role("option", name="General", exact=True).click()
        page.wait_for_timeout(500)
        shot(page, "1_create_filled")
        dialog.get_by_role("button", name="Save", exact=True).click()
        page.wait_for_url(lambda u: "/dataset/files/" in u, timeout=30000)
        create = wait_writes(page, lambda w: w["method"] == "POST" and w["url"].split("?")[0].endswith("/api/v1/datasets"))
        check("one create request", len(create) == 1)
        ids["dataset_id"] = create[0]["answer"]["data"]["id"]
        (out / "ids.json").write_text(json.dumps(ids) + "\n")
        print("dataset", ids["dataset_id"], "create body", json.dumps(create[0]["body"]))

        # 2. Settings form save.
        page.goto(f"{BASE}/dataset/configuration/{ids['dataset_id']}")
        page.wait_for_load_state("networkidle")
        page.wait_for_timeout(1500)
        shot(page, "2_settings_loaded")
        ids["settings_token"] = bump_token_number(page, page, 512)
        before = len(writes)
        page.get_by_role("button", name="Save", exact=True).click()
        put = wait_writes(page, lambda w: w["method"] == "PUT", before)
        page.wait_for_timeout(1500)
        alert = page.get_by_role("alertdialog")
        if alert.count() and alert.first.is_visible():
            shot(page, "2_settings_alert")
            print("settings save opened an alertdialog:", alert.first.inner_text()[:300])
        shot(page, "2_settings_saved")
        check("one settings PUT", len(put) == 1, json.dumps([w["url"] for w in writes[before:]]))

        # 3. Upload one small txt (no parse), then the chunk-method dialog.
        up = page.evaluate(
            """async (id) => {
                const fd = new FormData();
                fd.append('file', new File(['W6 f2 U1 throwaway document. One short paragraph.'], 'u1.txt',
                  {type: 'text/plain'}));
                const r = await fetch(`/api/v1/datasets/${id}/documents`, {method: 'POST',
                  headers: {Authorization: localStorage.getItem('Authorization')}, body: fd});
                return await r.json();
            }""",
            ids["dataset_id"],
        )
        print("upload:", json.dumps(up)[:400])
        ids["document_id"] = up["data"][0]["id"]
        (out / "ids.json").write_text(json.dumps(ids) + "\n")
        page.goto(f"{BASE}/dataset/files/{ids['dataset_id']}")
        page.wait_for_load_state("networkidle")
        page.wait_for_timeout(1500)
        shot(page, "3_documents")
        page.get_by_role("row").filter(has_text="u1.txt").get_by_role("button").filter(has_text="General").first.click()
        page.get_by_role("menuitem").first.click()
        dlg = page.get_by_role("dialog")
        dlg.wait_for(state="visible", timeout=15000)
        page.wait_for_timeout(1000)
        shot(page, "3_chunk_method_dialog")
        ids["document_token"] = bump_token_number(page, dlg, 513)
        before = len(writes)
        dlg.get_by_role("button", name="Save", exact=True).click()
        patch = wait_writes(page, lambda w: w["method"] == "PATCH", before)
        page.wait_for_timeout(1500)
        shot(page, "3_chunk_method_saved")
        check("one document PATCH", len(patch) == 1, json.dumps([w["url"] for w in writes[before:]]))
    except Exception as e:
        shot(page, "error")
        check("script ran", False, repr(e)[:500])
    finally:
        (out / "ids.json").write_text(json.dumps(ids) + "\n")
        (out / "writes.json").write_text(json.dumps(writes, indent=2) + "\n")
        browser.close()

print(f"FAILS={fails}")
sys.exit(1 if fails else 0)
