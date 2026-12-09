#!/usr/bin/env python3
"""B4 red/skip table from mysql.log: each top-level --- FAIL/--- SKIP with its first file:line message and package."""
import re, sys
lines = open(sys.argv[1], errors="replace").read().splitlines()
msgs, cur_pkg_tests, rows = {}, [], []
last_msg = {}
run_stack = None
pending = []
for i, l in enumerate(lines):
    m = re.match(r"=== RUN\s+(\S+)$", l)
    if m: run_stack = m.group(1); continue
    m = re.match(r"\s+(\S+_test\.go:\d+: .*)", l)
    top = run_stack.split("/")[0] if run_stack else None
    if m and top and top not in last_msg: last_msg[top] = m.group(1)[:220]
    if l.startswith("panic: ") and top and top not in last_msg: last_msg[top] = l[:120] + " | " + next((x.strip() for x in lines[i:i+30] if x.startswith("ragflow/")), "")
    if l.startswith("panic: ") and pending and not pending[-1][2]:
        k, t0, _ = pending[-1]; pending[-1] = (k, t0, l[:120] + " | " + next((x.strip() for x in lines[i:i+30] if x.startswith("ragflow/")), ""))
    m = re.match(r"--- (FAIL|SKIP): (\S+) ", l)
    if m: pending.append((m.group(1), m.group(2), last_msg.get(m.group(2), "")))
    m = re.match(r"(ok|FAIL)\s+(ragflow/\S+)", l)
    if m:
        for kind, t, msg in pending: rows.append((m.group(2), kind, t, msg))
        pending, last_msg = [], {}
def reason(msg):
    for pat, r in [(r"connection refused|not healthy", "SERVICE-UNREACHABLE (default localhost service absent in runner)"),
                   (r"Health check result: false", "SERVICE-UNREACHABLE (default localhost service absent in runner)"),
                   (r"nil pointer dereference.*dlaGeom", "FIXTURE-ABSENT (decode error discarded, nil image to RunDLA; pre-existing at HEAD)"),
                   (r"no such file or directory", "FIXTURE-ABSENT (gitignored testdata not in checkout)"),
                   (r"TTF font", "RUNNER-NO-FONT"), (r"enrichment rules changed", "SUT: digest pin (fix in Phase A)")]:
        if re.search(pat, msg): return r
    return ""
for pkg, kind, t, msg in rows:
    if "/" in t: continue  # subtests: parent row carries them
    print("\t".join([kind, pkg, t, reason(msg) if kind == "FAIL" else "", msg]))
