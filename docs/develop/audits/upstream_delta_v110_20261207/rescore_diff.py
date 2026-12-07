"""Control for the full re-exploration: 12-01 merged.tsv against the new one, per (unit, sha).

Usage: python3 -B rescore_diff.py <old merged.tsv> <new merged.tsv> <out rescore_diff.tsv>
Lists every 12-01 key whose replaces, lab_conflict, kind or packages changed, and every 12-01 key missing from the
new file. Keys only in the new file (commits after f4ffbe063) are not listed. The cause column is left empty for the
lead (D3): lab change, upstream change, or label noise. Prints the counts; exits 0.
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
rows = []
for key in sorted(old):
    o, n = old[key], new.get(key)
    if n is None:
        rows.append((*key, "missing", "", "", "", ""))
        continue
    for f in FIELDS:
        if o[f] != n[f]:
            rows.append((*key, f, o[f], n[f], o["subject"], ""))
with open(sys.argv[3], "w") as fh:
    fh.write("unit\tsha\tchanged\told\tnew\tsubject\tcause\n")
    for r in rows:
        fh.write("\t".join(r) + "\n")
by = {}
for r in rows:
    by[r[2]] = by.get(r[2], 0) + 1
flips = sum(1 for r in rows if r[2] == "replaces")
print(f"old {len(old)}, new {len(new)}, changes {len(rows)} {by}, replaces flips {flips}")
