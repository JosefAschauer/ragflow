"""Control for the full re-exploration: 12-01 merged.tsv against the new one, per (unit, sha).

Usage: python3 -B rescore_diff.py <old merged.tsv> <new merged.tsv> <out rescore_diff.tsv> [<causes.tsv>...]
Lists every 12-01 key whose replaces, lab_conflict, kind or packages changed, and every 12-01 key missing from the
new file. Keys only in the new file (commits after f4ffbe063) are not listed.
The cause column comes from the causes files (unit, sha, changed, cause, evidence; DESIGN.md "D3 lead adjudication"
lists the causes): d3_causes.tsv for the replaces flips, d3_change_causes.tsv (d3_change_causes.py) for the rest.
With causes files, exits 1 when any change has no cause (07zzz: not only replaces flips), when a change has two,
when a cause names no listed change, or when a cause is outside the list; otherwise prints the counts and exits 0.
"""
import csv
import sys

FIELDS = ("replaces", "lab_conflict", "kind", "packages")


def load(path):
    with open(path) as fh:
        rd = csv.DictReader(fh, delimiter="\t")
        missing = [f for f in ("unit", "sha") + FIELDS if f not in rd.fieldnames]
        if missing:
            sys.exit(f"{path}: header lacks {missing}")
        return {(r["unit"], r["sha"]): r for r in rd}


old, new = load(sys.argv[1]), load(sys.argv[2])
CAUSES = {"lab", "upstream", "noise", "rule", "unit", "tooling"}
causes, errors = {}, []
for path in sys.argv[4:]:
    for c in csv.DictReader(open(path), delimiter="\t"):
        k = (c["unit"], c["sha"], c["changed"])
        if k in causes:
            errors.append(f"duplicate cause {k}")
        if c["cause"] not in CAUSES or not c["evidence"].strip():
            errors.append(f"cause {k}: {c['cause']!r} not in {sorted(CAUSES)} or no evidence")
        causes[k] = c["cause"]
rows = []
for key in sorted(old):
    o, n = old[key], new.get(key)
    if n is None:
        rows.append((*key, "missing", "", "", "", ""))
        continue
    for f in FIELDS:
        if o[f] != n[f]:
            rows.append((*key, f, o[f], n[f], o["subject"], causes.get((*key, f), "")))
with open(sys.argv[3], "w") as fh:
    fh.write("unit\tsha\tchanged\told\tnew\tsubject\tcause\n")
    for r in rows:
        fh.write("\t".join(r) + "\n")
by = {}
for r in rows:
    by[r[2]] = by.get(r[2], 0) + 1
flips = sum(1 for r in rows if r[2] == "replaces")
print(f"old {len(old)}, new {len(new)}, changes {len(rows)} {by}, replaces flips {flips}")
if len(sys.argv) > 4:
    listed = {(r[0], r[1], r[2]) for r in rows}
    errors += [f"{r[2]} change without a cause {r[0]} {r[1]}" for r in rows if not r[6]]
    errors += [f"cause names no listed change {k}" for k in causes if k not in listed]
    print("\n".join(errors) or "causes: no errors")
    sys.exit(1 if errors else 0)
