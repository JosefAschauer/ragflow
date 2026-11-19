"""RC-201 (and RC-192 unit B) browser render check, lab only, nothing paid.

The chat stub answers in script mode with fixed LaTeX text. The question is asked in the served lab web (:13000), in the
throwaway stub chat (every model id on lab-chat-stub). The rendered answer is then inspected in the DOM: KaTeX errors,
the Delta glyph, and the rows of the aligned and matrix environments.

Usage: python3 -I smoke_render.py <chat id> <out dir>. Reads the lab password from the secret file and never prints it.
System Chrome, headless.
"""

import json
import pathlib
import subprocess
import sys

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:13000"
EMAIL = "tcm-copy@lab.invalid"
PASSWORD = pathlib.Path("/home/jo/rf/config_go/secrets/identity/tcm-copy-password").read_text().strip()
RUN = "rc201-render"

# Model text as sent (raw): P1 doubled inline, P3 doubled aligned with a doubled row break, P9 single-escaped matrix
# with a row break with spacing, P8 doubled delimiters without a command (left alone, renders a row break).
ANSWER = (
    r"Inline: \\(\\Delta = b^2 - 4ac\\) holds." "\n\n"
    r"\\[\\begin{aligned} x &= 1 \\\\ y &= 2 \\end{aligned}\\]" "\n\n"
    r"\[ \begin{matrix} p \\[2pt] q \end{matrix} \]" "\n"
)

chat_id, out = sys.argv[1], pathlib.Path(sys.argv[2])
fails = 0


def check(name, got, want):
    global fails
    ok = got == want
    fails += 0 if ok else 1
    print(f"{'PASS' if ok else 'FAIL'} {name}: got {got!r} want {want!r}")


def stub(*args):
    r = subprocess.run(["timeout", "30", "docker", "exec", "ragflow-go-chat-stub-chat-stub-1", "/lab-python/bin/python",
                        "-B", "/stub/chat_stub.py", "ctl", *args], capture_output=True, text=True)
    return (r.stdout + r.stderr).strip()


print("stub begin:", stub("begin", RUN, json.dumps({"mode": "script", "default": ANSWER})))
try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        page = browser.new_context(viewport={"width": 1440, "height": 1000}).new_page()
        page.goto(f"{BASE}/login")
        page.locator('input[name="email"]').first.fill(EMAIL)
        page.locator('input[type="password"]').first.fill(PASSWORD)
        page.locator('button[type="submit"]').first.click()
        page.wait_for_url(lambda u: "/login" not in u, timeout=30000)

        page.goto(f"{BASE}/chat/{chat_id}")
        page.wait_for_load_state("networkidle")
        box = page.locator("textarea").last
        box.fill("What does the formula say about the discriminant?")
        box.press("Enter")
        # The answer is complete when the matrix (last formula) is rendered and the stream has ended.
        page.wait_for_function("() => document.querySelectorAll('.katex').length >= 3", timeout=180000)
        page.wait_for_timeout(5000)
        page.screenshot(path=str(out / "answer.png"), full_page=True)

        info = page.evaluate("""() => {
            const k = [...document.querySelectorAll('.katex')];
            const tables = [...document.querySelectorAll('.katex-mathml mtable')];
            return {
              katex: k.length,
              errors: document.querySelectorAll('.katex-error').length,
              delta: k.some(e => (e.querySelector('.katex-mathml')?.textContent || '').includes('Δ')),
              rows: tables.map(t => t.querySelectorAll('mtr').length),
              annotations: [...document.querySelectorAll('.katex-mathml annotation')].map(a => a.textContent),
            };
        }""")
        (out / "dom.json").write_text(json.dumps(info, ensure_ascii=False, indent=1) + "\n")
        check("katex errors", info["errors"], 0)
        check("Delta glyph rendered", info["delta"], True)
        check("aligned and matrix rows", info["rows"], [2, 2])
        print("annotations:", info["annotations"])
        browser.close()
finally:
    print("stub end:", stub("end", RUN)[:200])
print(f"FAILS={fails}")
sys.exit(1 if fails else 0)
