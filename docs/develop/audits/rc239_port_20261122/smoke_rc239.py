"""RC-239 live lab check after the port deploy: a chunk-method switch keeps the method-independent fork keys.

  1. Create a throwaway fork dataset (naive) with symbol_domain "music", visual_graph_enabled false,
     vision_autocrop false and chunk_token_num 777.
  2. PUT {"chunk_method": "book"} alone, then GET: chunk_method is book, the three fork keys are kept as stored
     (false stays false) in fork_parser_config, and chunk_token_num is no longer 777 (the method defaults apply).
  3. The fork_dataset_profile row holds the same three keys, and the dataset has no visual_graph_due marker.
  4. Delete the dataset; the GET then fails.
Usage: /usr/bin/python3 -B smoke_rc239.py <out dir>
Reads the lab password from the secret file and never prints it. System Chrome, headless.
"""

import json
import pathlib
import subprocess
import sys
import time

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:13000"
EMAIL = "tcm-copy@lab.invalid"
PASSWORD = pathlib.Path("/home/jo/rf/config_go/secrets/identity/tcm-copy-password").read_text().strip()
KEPT = {"symbol_domain": "music", "visual_graph_enabled": False, "vision_autocrop": False}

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


def sql(query):
    cmd = ["timeout", "30", "docker", "exec", "ragflow-go-stack-mysql-go-1", "sh", "-c",
           'mysql -uroot -p"$(cat $MYSQL_ROOT_PASSWORD_FILE)" -N ragflow_go -e "$0"', query]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return res.stdout.strip()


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
        log.append(f"{method} {path} {json.dumps(body)} -> {res['status']} {json.dumps(res.get('json'))[:1500]}")
        return res

    page.goto(f"{BASE}/login")
    page.locator('input[name="email"]').first.fill(EMAIL)
    page.locator('input[type="password"]').first.fill(PASSWORD)
    page.locator('button[type="submit"]').first.click()
    page.wait_for_url(lambda u: "/login" not in u, timeout=30000)

    name = f"rc239-smoke-{int(time.time())}"
    pc = dict(KEPT, chunk_token_num=777)
    j = api("POST", "/datasets", {"name": name, "chunk_method": "naive", "parser_config": pc}).get("json") or {}
    ds = (j.get("data") or {}).get("id")
    check("1 create throwaway dataset", j.get("code") == 0 and bool(ds), f"id={ds} code={j.get('code')}")
    if not ds:
        browser.close()
        (out / "smoke_out.txt").write_text("\n".join(log) + f"\nFAILS {fails}\n")
        sys.exit(1)
    try:
        before = json.loads(sql(f"select parser_config from fork_dataset_profile where kb_id='{ds}'") or "{}")
        check("1b profile row holds the stored keys", all(before.get(k) == v for k, v in KEPT.items())
              and before.get("chunk_token_num") == 777, json.dumps({k: before.get(k) for k in [*KEPT, "chunk_token_num"]}))

        j = api("PUT", f"/datasets/{ds}", {"chunk_method": "book"}).get("json") or {}
        check("2 PUT chunk_method book alone", j.get("code") == 0, f"code={j.get('code')} msg={j.get('message')}")

        j = api("GET", f"/datasets?id={ds}").get("json") or {}
        rows = j.get("data") or []
        row = rows[0] if rows else {}
        got = row.get("fork_parser_config") or {}  # parser_config is upstream's pipeline DSL
        check("2b GET chunk_method is book", row.get("chunk_method") == "book", str(row.get("chunk_method")))
        check("2c GET keeps the three fork keys as stored", all(k in got and got[k] == v for k, v in KEPT.items()),
              json.dumps({k: got.get(k, "<absent>") for k in KEPT}))
        check("2d method defaults apply (chunk_token_num reset)", got.get("chunk_token_num") != 777,
              f"chunk_token_num={got.get('chunk_token_num')}")

        prof = json.loads(sql(f"select parser_config from fork_dataset_profile where kb_id='{ds}'") or "{}")
        check("3 profile row keeps the three fork keys", all(k in prof and prof[k] == v for k, v in KEPT.items()),
              json.dumps({k: prof.get(k, "<absent>") for k in KEPT}))
        check("3b profile row chunk_token_num reset", prof.get("chunk_token_num") != 777,
              f"chunk_token_num={prof.get('chunk_token_num')}")
        due = sql(f"select count(*) from task where doc_id='{ds}' and task_type='visual_graph_due'")
        check("3c no visual_graph_due marker", due == "0", f"count={due}")
    finally:
        j = api("DELETE", "/datasets", {"ids": [ds]}).get("json") or {}
        check("4 delete dataset", j.get("code") == 0, f"code={j.get('code')} msg={j.get('message')}")
        j = api("GET", f"/datasets?id={ds}").get("json") or {}
        check("4b dataset gone", j.get("code") != 0 or not j.get("data"), f"code={j.get('code')}")
    browser.close()

(out / "smoke_out.txt").write_text("\n".join(log) + f"\nFAILS {fails}\n")
sys.exit(1 if fails else 0)
