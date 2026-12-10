"""U13 F17 (VLM picker list fills) and F18 (datasets list total shows), read-only: no Save, no submit.

Usage: /usr/bin/python3 -B browser_f17_f18.py <base url> <out dir>
Base: the throwaway :13001 nginx serving the merged ffdf1d59b bundle, or :13000 (the pre-merge bundle) as control.
Login and the VLM picker steps follow U3's l7/smoke_browser/s5_layer7.py (chat 966f337e, the lab-chat-stub model).
"""

import json
import pathlib
import re
import sys

from playwright.sync_api import sync_playwright

BASE, out = sys.argv[1].rstrip("/"), pathlib.Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
EMAIL = "tcm-copy@lab.invalid"
PASSWORD = pathlib.Path("/home/jo/rf/config_go/secrets/identity/tcm-copy-password").read_text().strip()
CHAT = "966f337eca2d4e2f89ae273e8808daea"
lines, fails = [], 0
step = "init"


def note(s):
    print(s, flush=True)
    lines.append(s)


def check(name, ok, detail=""):
    global fails
    fails += 0 if ok else 1
    note(f"{'PASS' if ok else 'FAIL'} {name} {detail}".rstrip())


bodies = {"datasets": [], "models": []}


def on_resp(r):
    u = r.url
    if "/api/" in u or "/v1/" in u:
        lines.append(f"[{step}] {r.status} {r.request.method} {u}")
        if r.status >= 400:
            try:
                lines.append(f"[{step}]   NON2XX body: {r.text()[:300]}")
            except Exception as e:
                lines.append(f"[{step}]   NON2XX body: <gone: {e}>")
        try:
            path = u.split("?")[0]
            if r.request.method == "GET" and re.search(r"/v1/datasets$", path):
                bodies["datasets"].append(r.text())
            if "/models" in path:
                bodies["models"].append(f"{u}\n{r.text()}")
        except Exception:
            pass


with sync_playwright() as p:
    browser = p.chromium.launch(channel="chrome", headless=True)
    page = browser.new_context(viewport={"width": 1600, "height": 1100}).new_page()
    page.on("response", on_resp)
    page.on("console", lambda m: m.type == "error" and lines.append(f"[{step}] console.error: {m.text[:300]}"))
    page.on("pageerror", lambda e: lines.append(f"[{step}] pageerror: {str(e)[:300]}"))

    step = "login"
    page.goto(f"{BASE}/login")
    page.locator('input[name="email"]').first.fill(EMAIL)
    page.locator('input[type="password"]').first.fill(PASSWORD)
    page.locator('button[type="submit"]').first.click()
    page.wait_for_url(lambda u: "/login" not in u, timeout=30000)

    # F18: datasets list total
    step = "datasets"
    page.goto(f"{BASE}/datasets")
    page.wait_for_timeout(5000)
    page.screenshot(path=str(out / "datasets.png"), full_page=True)
    footer = page.locator("footer").last.inner_text() if page.locator("footer").count() else ""
    (out / "datasets_footer.txt").write_text(footer)
    api_total = None
    if bodies["datasets"]:
        (out / "datasets_response.json").write_text(bodies["datasets"][-1])
        d = json.loads(bodies["datasets"][-1])
        api_total = d.get("total")
        note(f"datasets response keys={sorted(d)} total={api_total!r} total_datasets={d.get('total_datasets')!r} "
             f"len(data)={len(d.get('data') or [])}")
    m = re.search(r"Total\s+(\d+)", footer)
    shown = int(m.group(1)) if m else None
    note(f"footer={footer!r} shown={shown!r}")
    check("F18 datasets total shows the API total", api_total is not None and shown == api_total and shown > 0,
          f"shown={shown} api_total={api_total}")

    # F17: VLM picker list (s5_layer7.py steps)
    step = "vlm-picker"
    page.goto(f"{BASE}/chat/{CHAT}")
    page.wait_for_timeout(5000)
    page.get_by_text("Configuration", exact=True).first.click()
    page.wait_for_timeout(3000)
    page.get_by_text("Advanced settings", exact=True).first.click()
    page.wait_for_timeout(1500)
    page.get_by_text("Naive", exact=True).last.click()
    page.wait_for_timeout(3000)
    page.screenshot(path=str(out / "chat_advanced.png"), full_page=True)
    lbl = page.get_by_text("Vision Grounding Model", exact=True)
    note(f"vision grounding label count: {lbl.count()}")
    opt_text = ""
    if lbl.count():
        lbl.first.scroll_into_view_if_needed()
        field = lbl.first.locator("xpath=ancestor::*[.//button or .//*[@role='combobox']][1]")
        trig = field.locator("button, [role='combobox']").first
        note(f"picker trigger text before: {trig.inner_text()!r}")
        trig.click()
        page.wait_for_timeout(2000)
        page.screenshot(path=str(out / "vlm_picker_open.png"))
        opts = page.locator('[role="listbox"], [role="tree"], [cmdk-list], [data-radix-popper-content-wrapper]')
        opt_text = opts.first.inner_text() if opts.count() else ""
        page.keyboard.press("Escape")
    (out / "vlm_picker_options.txt").write_text(opt_text)
    (out / "models_responses.txt").write_text("\n\n".join(bodies["models"]))
    note(f"picker popup text: {opt_text[:400]!r}; models responses: {len(bodies['models'])}")
    check("F17 VLM picker lists the stub model", "lab-chat-stub" in opt_text, repr(opt_text[:200]))
    note("nothing saved or submitted")
    browser.close()

(out / "log.txt").write_text("\n".join(lines) + f"\nFAILS {fails}\n")
