"""Coverage check for R-del (D2b): every rdel_candidates.tsv key has exactly one class line in rdel_classes.tsv,
and the class agrees with merged.tsv (classes in YES must be replaces=yes; every other class must not be yes,
except 'r3-yes', which records rows already yes by R3).

Usage: python3 -B d3_rdel_check.py <out_dir>. Exits 1 on a missing, extra or duplicate key or a disagreement.
Class 'new-hook-unverified' marks rows whose deletion check (advisor, 07w item 2 part 4) is still open.
"""
import csv
import sys

out = sys.argv[1]
YES = {"rdel-yes"}
CLASSES = YES | {"r3-yes", "new-hook-unverified", "new-hook", "relocation", "no-ce-capability", "test-only",
                 "no-lab-reference", "package-free", "cond2-fails", "1201-override", "unit"}
cand = sorted({(r["unit"], r["sha"]) for r in csv.DictReader(open(f"{out}/rdel_candidates.tsv"), delimiter="\t")})  # 67 lines, 65 keys (two keys also listed as 12-01 rows)
merged = {(r["unit"], r["sha"]): r["replaces"] for r in csv.DictReader(open(f"{out}/merged.tsv"), delimiter="\t")}
errors, seen = [], {}
for n, r in enumerate(csv.DictReader(open(f"{out}/rdel_classes.tsv"), delimiter="\t"), 2):
    k = (r["unit"], r["sha"])
    if k in seen:
        errors.append(f"line {n}: duplicate {k}")
    seen[k] = r["class"]
    if r["class"] not in CLASSES:
        errors.append(f"line {n}: unknown class {r['class']}")
    if not r["evidence"].strip():
        errors.append(f"line {n}: no evidence")
for k in cand:
    if k not in seen:
        errors.append(f"missing class for {k}")
for k, c in seen.items():
    if k not in cand:
        errors.append(f"class for a non-candidate {k}")
    v = merged.get(k, "-")
    if c in YES | {"r3-yes"} and v != "yes":
        errors.append(f"{k} class {c} but replaces={v}")
    if c not in YES | {"r3-yes"} and v == "yes":
        errors.append(f"{k} class {c} but replaces=yes")
counts = {}
for c in seen.values():
    counts[c] = counts.get(c, 0) + 1
print(f"candidates {len(cand)}, classed {len(seen)}, {dict(sorted(counts.items()))}")
for e in errors:
    print(e)
print("no errors" if not errors else f"{len(errors)} errors")
sys.exit(1 if errors else 0)
