"""List lab-added lines (db1cd5929..HEAD) that the merged worktree carries fewer times than HEAD.

For each file the lab changed, every non-trivial line the lab added is counted in the HEAD file and in
the merged worktree file (conflict markers included: their HEAD side still counts). A merged count below
the HEAD count is a drop; in a file without conflict markers it is a silent drop.
Usage: dropped_lines.py <repo> <worktree> <out.tsv>
"""
import os, subprocess, sys, csv
from collections import Counter

repo, wt, out = sys.argv[1:4]
BASE = "db1cd5929"
TRIVIAL = {"", "{", "}", "(", ")", "},", "})", "]", "],", "return", "else {", "} else {",
           "default:", "break", "continue", "*/", "/*", "//", "#", "<>", "</>", "/>", ">", ");", "};", "});"}


def git(*a):
    return subprocess.run(["/usr/bin/git", "-C", repo, *a], capture_output=True, text=True,
                          errors="replace", check=True).stdout


files = [f for f in git("diff", "--name-only", "--diff-filter=AM", BASE, "HEAD").split()
         if not f.startswith("docs/") and not f.startswith("vision_sidecar/vendor/")]
conflicted = set(subprocess.run(["/usr/bin/git", "-C", wt, "diff", "--name-only", "--diff-filter=U"],
                                capture_output=True, text=True).stdout.split())
rows = []
for f in files:
    diff = git("diff", "-U0", BASE, "HEAD", "--", f)
    added = set()
    for ln in diff.splitlines():
        if ln.startswith("+") and not ln.startswith("+++"):
            s = ln[1:].strip()
            if s not in TRIVIAL and len(s) > 3:
                added.add(s)
    if not added:
        continue
    p = os.path.join(wt, f)
    if not os.path.exists(p):
        rows.append((f, "FILE-GONE", len(added), "", ""))
        continue
    head = Counter(l.strip() for l in git("show", f"HEAD:{f}").splitlines())
    with open(p, errors="replace") as fh:
        merged = Counter(l.strip() for l in fh)
    missing = sorted(s for s in added if merged[s] < head[s])
    if missing:
        detail = " ⏎ ".join(f"[{head[s]}→{merged[s]}] {s}" for s in missing[:40])
        rows.append((f, "conflict" if f in conflicted else "clean", len(added), len(missing), detail))
with open(out, "w", newline="") as fh:
    w = csv.writer(fh, delimiter="\t")
    w.writerow(["file", "merge_state", "lab_added_distinct", "missing", "missing_lines(first 40, head→merged count)"])
    w.writerows(rows)
clean = [r for r in rows if r[1] == "clean"]
print(f"lab files {len(files)}; with drops {len(rows)}; clean-merged with drops {len(clean)}; "
      f"gone {sum(1 for r in rows if r[1] == 'FILE-GONE')}; clean dropped lines {sum(r[3] for r in clean)}")
