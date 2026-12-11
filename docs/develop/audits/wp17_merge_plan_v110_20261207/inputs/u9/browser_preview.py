"""U9 runtime probe (design §7 step 6): the pipeline canvas shows Run, the run sheet uploads one file, the log
sheet shows the timeline, and "View result" opens the result view.

Usage: /usr/bin/python3 -B browser_preview.py <base url> <canvas id> <upload file> <out dir> [checkpoint cmd]
The canvas URL carries ?category=dataflow_canvas, as the agent list's navigation does (useIsPipeline reads it).
The optional checkpoint command runs after the page load (its autosave) and again after the Run; its output is
printed, so the Run's own version/release effect is separated from the autosave's.
Login as in u8/browser_timeline.py. The Run saves the canvas (one new version row, release=false) and runs the
preview through chat/completions; that save is what step 5 counts. Nothing else is written.
"""

import json
import pathlib
import subprocess
import sys

from playwright.sync_api import sync_playwright

BASE, CANVAS, UPLOAD, out = sys.argv[1].rstrip("/"), sys.argv[2], sys.argv[3], pathlib.Path(sys.argv[4])
CHECKPOINT = sys.argv[5] if len(sys.argv) > 5 else ""
checkpoints = []


def checkpoint(label):
    if CHECKPOINT:
        r = subprocess.run(CHECKPOINT, shell=True, capture_output=True, text=True, timeout=60)
        checkpoints.append(f"{label}: {r.stdout.strip()}")
out.mkdir(parents=True, exist_ok=True)
EMAIL = "tcm-copy@lab.invalid"
PASSWORD = pathlib.Path("/home/jo/rf/config_go/secrets/identity/tcm-copy-password").read_text().strip()
errors, calls = [], []


def on_response(r):
    u = r.url
    if "/api/v1/agents" in u and r.request.method in ("POST", "PUT"):
        body = ""
        try:
            body = r.text()[:300]
        except Exception as e:  # streamed or detached body
            body = f"<unreadable: {e}>"
        calls.append(f"{r.request.method} {u.replace(BASE, '')} -> {r.status} {body}")


with sync_playwright() as p:
    browser = p.chromium.launch(channel="chrome", headless=True)
    page = browser.new_context(viewport={"width": 1600, "height": 1100}).new_page()
    page.on("console", lambda m: m.type == "error" and errors.append(f"[{page.url}] {m.text[:300]}"))
    page.on("pageerror", lambda e: errors.append(f"[{page.url}] {str(e)[:300]}"))
    page.on("response", on_response)
    page.goto(f"{BASE}/login")
    page.locator('input[name="email"]').first.fill(EMAIL)
    page.locator('input[type="password"]').first.fill(PASSWORD)
    page.locator('button[type="submit"]').first.click()
    page.wait_for_url(lambda u: "/login" not in u, timeout=30000)

    page.goto(f"{BASE}/agent/{CANVAS}?category=dataflow_canvas")
    page.wait_for_timeout(8000)
    checkpoint("after page load")
    page.screenshot(path=str(out / "1_canvas.png"), full_page=True)
    run = page.locator('[data-testid="agent-run"]')
    run_count = run.count()
    run.first.click()
    page.wait_for_timeout(2000)
    page.screenshot(path=str(out / "2_run_sheet.png"), full_page=True)
    page.locator('input[type="file"]').first.set_input_files(UPLOAD)
    page.wait_for_timeout(5000)
    page.screenshot(path=str(out / "3_uploaded.png"), full_page=True)
    page.locator('form button[type="submit"]', has_text="Run").first.click()
    view = page.get_by_text("View result", exact=False)
    view.first.wait_for(timeout=180000)
    page.wait_for_timeout(2000)
    page.screenshot(path=str(out / "4_log_sheet.png"), full_page=True)
    checkpoint("after Run")
    log_text = page.locator('[role="dialog"]').last.inner_text()
    (out / "4_log_sheet.txt").write_text(log_text)
    view.first.click()
    page.wait_for_timeout(6000)
    result_url = page.url
    page.screenshot(path=str(out / "5_result.png"), full_page=True)
    result_text = page.locator("body").inner_text()
    (out / "5_result.txt").write_text(result_text)
    browser.close()

(out / "calls.txt").write_text("\n".join(calls))
nonce = pathlib.Path(UPLOAD).stem
print(f"{'PASS' if run_count else 'FAIL'} Run button on the pipeline canvas: matches={run_count}")
print(f"{'PASS' if 'END' in log_text or 'Tokenizer' in log_text else 'FAIL'} log sheet timeline "
      f"(Tokenizer={'Tokenizer' in log_text}, END={'END' in log_text})")
print(f"result url: {result_url.replace(BASE, '')}")
print(f"{'PASS' if 'dataflow-result' in result_url or 'pipeline' in result_url else 'CHECK'} View result navigated")
print(f"result page shows the nonce text: {nonce in result_text}")
print("agent POST/PUT calls:")
for c in calls:
    print("  ", c)
for c in checkpoints:
    print("checkpoint", c)
print(f"console/page errors: {len(errors)}")
for e in errors:
    print("  ", e)
print(json.dumps({"run_count": run_count}))
