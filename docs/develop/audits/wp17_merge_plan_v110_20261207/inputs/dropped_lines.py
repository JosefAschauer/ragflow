"""List lab-added lines (db1cd5929..LAB) that the merged worktree carries fewer times than LAB.

For each file the lab changed, every non-trivial line the lab added is counted in the LAB file and in
the merged worktree file (conflict markers included: their LAB side still counts). A merged count below
the LAB count is a drop; in a file the merge did not conflict on it is a silent drop.
LAB is the merge's first parent (`72032afa8`), named explicitly so the result does not depend on the
checked-out branch of <repo>. The conflict state comes from <hunks.tsv> (the U1 trial merge; the U2
re-merge reproduced it exactly, PLAN §8 "U2 done"): after U2 resolved every marker, the live
`--diff-filter=U` set is empty and would label every file "clean".
Usage: dropped_lines.py <repo> <worktree> <hunks.tsv> <out.tsv>
"""
import os, subprocess, sys, csv
from collections import Counter

repo, wt, hunks, out = sys.argv[1:5]
BASE = "db1cd5929"
LAB = "72032afa8"
TRIVIAL = {"", "{", "}", "(", ")", "},", "})", "]", "],", "return", "else {", "} else {",
           "default:", "break", "continue", "*/", "/*", "//", "#", "<>", "</>", "/>", ">", ");", "};", "});"}


def git(*a):
    return subprocess.run(["/usr/bin/git", "-C", repo, *a], capture_output=True, text=True,
                          errors="replace", check=True).stdout


files = [f for f in git("diff", "--name-only", "--diff-filter=AM", BASE, LAB).split()
         if not f.startswith("docs/") and not f.startswith("vision_sidecar/vendor/")]
with open(hunks, newline="") as fh:
    conflicted = {r["file"] for r in csv.DictReader(fh, delimiter="\t")}
rows = []
full = []
for f in files:
    diff = git("diff", "-U0", BASE, LAB, "--", f)
    added = set()
    for ln in diff.split("\n"):
        if ln.startswith("+") and not ln.startswith("+++"):
            s = ln[1:].strip()
            if s not in TRIVIAL and len(s) > 3:
                added.add(s)
    if not added:
        continue
    state = "conflict" if f in conflicted else "clean"
    p = os.path.join(wt, f)
    if not os.path.exists(p):
        rows.append((f, "FILE-GONE", len(added), "", ""))
        full.extend((f, "FILE-GONE", "", "", s) for s in sorted(added))
        continue
    # Both sides split on "\n" only: str.splitlines() also splits on \v, \f, \x1c-\x1e,
    # NEL and the Unicode line/paragraph separators, which file iteration does not (U1 sweep gap 9).
    head = Counter(l.strip() for l in git("show", f"{LAB}:{f}").split("\n"))
    with open(p, errors="replace") as fh:
        merged = Counter(l.strip() for l in fh.read().split("\n"))
    missing = sorted(s for s in added if merged[s] < head[s])
    if missing:
        detail = " ⏎ ".join(f"[{head[s]}→{merged[s]}] {s}" for s in missing[:40])
        rows.append((f, state, len(added), len(missing), detail))
        full.extend((f, state, head[s], merged[s], s) for s in missing)
with open(out, "w", newline="") as fh:
    w = csv.writer(fh, delimiter="\t")
    w.writerow(["file", "merge_state(conflict set: hunks.tsv)", "lab_added_distinct", "missing",
                "missing_lines(first 40, lab→merged count)"])
    w.writerows(rows)
with open(out + ".full.tsv", "w", newline="") as fh:
    w = csv.writer(fh, delimiter="\t")
    w.writerow(["file", "merge_state", "lab_count", "merged_count", "line"])
    w.writerows(full)
clean = [r for r in rows if r[1] == "clean"]
print(f"lab files {len(files)}; with drops {len(rows)}; clean-merged with drops {len(clean)}; "
      f"conflict with drops {sum(1 for r in rows if r[1] == 'conflict')}; "
      f"gone {sum(1 for r in rows if r[1] == 'FILE-GONE')}; clean dropped lines {sum(r[3] for r in clean)}")
