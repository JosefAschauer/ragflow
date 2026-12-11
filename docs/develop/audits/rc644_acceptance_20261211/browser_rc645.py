"""RC-645 re-check (RC-644 acceptance step 3), read-only: open a document's parsed view, show the populated timeline,
then search a keyword with no match and record what the view shows.

Usage: /usr/bin/python3 -B browser_rc645.py <base url> <dataset id> <doc id> <out dir> [phase]
phase "explore" (default) only logs in, opens the page and dumps text + screenshot.
"""

import pathlib
import sys

from playwright.sync_api import sync_playwright

BASE, KB, DOC, out = sys.argv[1].rstrip("/"), sys.argv[2], sys.argv[3], pathlib.Path(sys.argv[4])
PHASE = sys.argv[5] if len(sys.argv) > 5 else "explore"
out.mkdir(parents=True, exist_ok=True)
EMAIL = "tcm-copy@lab.invalid"
PASSWORD = pathlib.Path("/home/jo/rf/config_go/secrets/identity/tcm-copy-password").read_text().strip()
errors, graph_reqs = [], []


def snap(page, name):
    page.screenshot(path=str(out / f"{name}.png"), full_page=True)
    (out / f"{name}.txt").write_text(page.locator("body").inner_text())


with sync_playwright() as p:
    browser = p.chromium.launch(channel="chrome", headless=True)
    page = browser.new_context(viewport={"width": 1600, "height": 1100}).new_page()
    page.on("console", lambda m: m.type == "error" and errors.append(f"[{page.url}] {m.text[:300]}"))
    page.on("pageerror", lambda e: errors.append(f"[{page.url}] {str(e)[:300]}"))
    page.on("response", lambda r: "/structure/graph" in r.url and graph_reqs.append(f"{r.status} {r.url[-160:]}"))
    page.goto(f"{BASE}/login")
    page.locator('input[name="email"]').first.fill(EMAIL)
    page.locator('input[type="password"]').first.fill(PASSWORD)
    page.locator('button[type="submit"]').first.click()
    page.wait_for_url(lambda u: "/login" not in u, timeout=30000)

    page.goto(f"{BASE}/chunk/parsed/chunks?id={KB}&doc_id={DOC}")
    page.wait_for_timeout(6000)
    snap(page, "p0_open")
    buttons = page.get_by_role("button").all_inner_texts()
    tabs = page.get_by_role("tab").all_inner_texts()
    (out / "p0_controls.txt").write_text("buttons:\n" + "\n".join(buttons) + "\n\ntabs:\n" + "\n".join(tabs))

    if PHASE == "run":
        # 1. the Timeline representation, populated
        page.get_by_text("rc644acc-graph", exact=True).first.click()
        page.wait_for_timeout(3000)
        page.locator("button:has-text('rc644acc-graph') svg").last.click()
        page.wait_for_timeout(1500)
        snap(page, "p1a_select")
        print("menu items:", page.get_by_role("menuitem").all_inner_texts(), page.get_by_role("option").all_inner_texts())
        page.get_by_text("rc644acc-timeline").first.click()
        page.wait_for_timeout(6000)
        snap(page, "p1_timeline")
        nodes_before = page.locator(".x6-node").count()
        # 2. keyword with no match: the representation pane's own search box (left pane), not the chunk list's
        left = page.locator("div").filter(has=page.get_by_text("rc644acc-timeline", exact=True)).last
        boxes = page.get_by_placeholder("Search")
        print(f"search boxes: {boxes.count()}")
        box = boxes.first
        if not box.is_visible():
            page.locator("button:has(svg.lucide-search)").first.click()
            page.wait_for_timeout(500)
            box = page.get_by_placeholder("Search").first
        box.fill("nonexistentzq")
        box.press("Enter")
        page.wait_for_timeout(5000)
        snap(page, "p2_nomatch")
        nodes_after = page.locator(".x6-node").count()
        print(f"x6 nodes populated={nodes_before} after no-match search={nodes_after}")
    browser.close()

print("graph requests:")
for r in graph_reqs:
    print("  ", r)
print(f"console/page errors: {len(errors)}")
for e in errors:
    print("  ", e)
