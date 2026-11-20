"""W6 f2 U3 live probe (operator OK 2026-11-20): one coverage run on the lab `music` dataset with map `music`,
started from the corpus gaps page. Costs retrieval embedding calls only. Checks the page goes running -> done, the
four summary counts sum to `total`, and the bucket sections match the answer. The eval-store entry is removed by the
caller afterwards.
Usage: /usr/bin/python3 -B smoke_u3_probe.py <out dir>
"""

import json
import pathlib
import sys
import time

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:13000"
EMAIL = "tcm-copy@lab.invalid"
PASSWORD = pathlib.Path("/home/jo/rf/config_go/secrets/identity/tcm-copy-password").read_text().strip()
DATASET = "fb3d6b9e7c4811f1b87fb7e4956d8186"  # music
MAP = "music"
DEADLINE_S = 1500

out = pathlib.Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
posts, reads = [], []
fails = 0


def check(name, ok, detail=""):
    global fails
    fails += 0 if ok else 1
    print(f"{'PASS' if ok else 'FAIL'} {name} {detail}", flush=True)


def on_response(resp):
    req = resp.request
    if not req.url.split("?")[0].endswith(f"/datasets/{DATASET}/coverage"):
        return
    try:
        answer = resp.json()
    except Exception:
        answer = None
    if req.method == "POST":
        posts.append({"url": req.url, "body": req.post_data_json, "status": resp.status, "answer": answer})
    elif req.method == "GET":
        data = (answer or {}).get("data") or {}
        reads.append({"t": round(time.time(), 1), "url": req.url, "status": data.get("status"),
                      "done": data.get("done"), "total": data.get("total")})
        if data.get("status") == "done":
            (out / "probe_done_answer.json").write_text(json.dumps(answer, indent=2) + "\n")


with sync_playwright() as p:
    browser = p.chromium.launch(channel="chrome", headless=True)
    page = browser.new_context(viewport={"width": 1440, "height": 1000}).new_page()
    page.on("response", on_response)
    page.goto(f"{BASE}/login")
    page.locator('input[name="email"]').first.fill(EMAIL)
    page.locator('input[type="password"]').first.fill(PASSWORD)
    page.locator('button[type="submit"]').first.click()
    page.wait_for_url(lambda u: "/login" not in u, timeout=30000)

    page.goto(f"{BASE}/dataset/corpus-gaps/{DATASET}")
    page.get_by_text("Run the probe to see coverage").wait_for(timeout=30000)
    page.locator("select[aria-label='Symbol map']").select_option(MAP)
    button = page.get_by_role("button", name="Run probe")
    page.wait_for_function("() => { const b = [...document.querySelectorAll('button')]"
                           ".find(x => x.textContent.includes('Run probe')); return b && !b.disabled; }",
                           timeout=30000)
    started = time.time()
    button.click()
    page.get_by_role("button", name="Probing", exact=False).wait_for(timeout=30000)
    page.screenshot(path=str(out / "probe_running.png"), full_page=True)
    check("POST body names the map", bool(posts) and posts[0]["body"] == {"symbol_map": MAP}, json.dumps(posts))
    page.get_by_role("button", name="Re-run").wait_for(timeout=DEADLINE_S * 1000)
    seconds = round(time.time() - started, 1)
    page.screenshot(path=str(out / "probe_done.png"), full_page=True)

    done = json.loads((out / "probe_done_answer.json").read_text())["data"]
    summary, buckets = done["summary"], done["buckets"]
    names = ["absent", "weak", "covered", "unprobed"]
    check("summary sums to total", sum(summary.get(n, 0) for n in names) == done["total"],
          json.dumps(summary) + f" total={done['total']}")
    check("buckets match summary", all(len(buckets.get(n, [])) == summary.get(n, 0) for n in names))
    sections = page.locator("[data-bucket]").evaluate_all("els => els.map(e => [e.dataset.bucket, "
                                                         "e.querySelectorAll('[data-concept]').length])")
    check("page sections", sections == [[n, summary.get(n, 0)] for n in names], json.dumps(sections))
    text = page.get_by_test_id("corpus-gaps-summary").inner_text()
    check("summary line", text.startswith(f"covered {summary['covered']} · weak {summary['weak']} · absent "
                                          f"{summary['absent']} · unprobed {summary.get('unprobed', 0)}"), text)
    check("auto label names the run", page.locator("select[aria-label='Symbol map'] option").first.inner_text()
          == f"Auto ({MAP})")
    running_reads = [r for r in reads if r["status"] == "running"]
    check("polled while running", len(running_reads) >= 1, f"{len(reads)} reads")
    (out / "probe_observed.json").write_text(json.dumps({"seconds": seconds, "posts": posts, "reads": reads,
                                                         "sections": sections, "summary_line": text,
                                                         "failed_queries": done.get("failed_queries")},
                                                        indent=2) + "\n")
    print(f"seconds={seconds} total={done['total']} summary={json.dumps(summary)} "
          f"failed_queries={done.get('failed_queries')}")
    browser.close()

print(f"FAILS={fails}")
sys.exit(1 if fails else 0)
