"""D5 gate: REPORT.md covers the ledger, the 26 `yes` rows and its cites exist.

Usage: python3 -B d5_report_check.py <audit_dir>   (run from the repository root)
Exit 1 when:
- a ledger key that names a sha (9 hex chars, optionally with a suffix) or an RC id is absent from REPORT.md;
- a ledger section is not a `## ` heading of REPORT.md;
- a `yes` (unit, sha) row of merged.tsv is missing from the theme table (unit prefix and sha on one table line);
- a `path:line` cite resolves at neither lab HEAD nor 43ee1ef65 (path suffix match, line within the file).
"""
import csv, re, subprocess, sys

d = sys.argv[1]
TAG = "43ee1ef65"
rep = open(f"{d}/REPORT.md").read()
heads = {l[3:].strip() for l in rep.splitlines() if l.startswith("## ")}
errs = []

for r in csv.DictReader(open(f"{d}/d5_ledger.tsv"), delimiter="\t"):
    k = r["key"]
    m = re.match(r"^([0-9a-f]{9})\b", k) or re.match(r"^(RC-\d+)$", k)
    if m and m.group(1) not in rep:
        errs.append(f"ledger {r['id']}: {m.group(1)} absent")
    if not any(h.startswith(r["section"]) for h in heads):
        errs.append(f"ledger {r['id']}: section '{r['section']}' is not a heading")

table = [l for l in rep.splitlines() if l.startswith("| ") and "R-del" in l or l.startswith("| ") and re.search(r"\bR[123]\b|route-around", l)]
yes = [r for r in csv.DictReader(open(f"{d}/merged.tsv"), delimiter="\t") if r["replaces"] == "yes"]
for r in yes:
    u = r["unit"].split("_")[0]
    if not any(r["sha"] in l and re.search(rf"\b{u}\b", l) for l in table):
        errs.append(f"theme: {r['unit']} {r['sha']} not in the theme table")

def files(ref):
    return subprocess.run(["git", "ls-tree", "-r", "--name-only", ref], capture_output=True, text=True, check=True).stdout.split()

trees = {"HEAD": files("HEAD"), TAG: files(TAG)}
def nlines(ref, path):
    p = subprocess.run(["git", "show", f"{ref}:{path}"], capture_output=True, text=True)
    return p.stdout.count("\n") if p.returncode == 0 else -1

cites = set(re.findall(r"`?([A-Za-z0-9_./-]+\.(?:go|py|ts|tsx|json|sh|yaml))(?::(\d+))", rep))
checked = 0
for path, line in sorted(cites):
    ok = []
    for ref, fl in trees.items():
        for f in fl:
            if f == path or f.endswith("/" + path):
                if nlines(ref, f) >= int(line):
                    ok.append(f"{ref}:{f}")
    checked += 1
    if not ok:
        errs.append(f"cite {path}:{line} resolves nowhere")
    else:
        print(f"cite {path}:{line} -> {', '.join(ok[:3])}")

print(f"ledger and theme checks done; cites checked {checked}; yes rows {len(yes)}")
for e in errs:
    print("ERROR", e)
sys.exit(1 if errs else 0)
