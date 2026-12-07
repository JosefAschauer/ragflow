"""Coverage check for R-del (D2b): every R-del key has exactly one class line in rdel_classes.tsv, and the class
agrees with merged.tsv (classes in YES must be replaces=yes; every other class must not be yes, except 'r3-yes'
and 'r1-yes', which record rows already yes by R3 or R1 and pull in no siblings).
Class 'in-place-edit' (07zzzz): the row's deleted v1.0.0 lines are rewritten in place (signature, error return,
instrumentation, realignment) and the job stays in CE at the tag.

The R-del keys are (07zzz item 3):
- the rdel_candidates.tsv keys (commits that add or delete files, plus the 12-01 override rows);
- the D2b kind trigger, derived here: every key whose kind is delete or move-to-ee in this merged.tsv or in the
  12-01 merged.tsv (path below);
- every row of a sha that has an rdel-yes class, so each unit row of a removed capability is ruled;
- every in-place row: a (unit, sha) of d3_rdel_dellines.tsv outside OUT with v100_present > 0.

Usage: python3 -B d3_rdel_check.py <out_dir>. Exits 1 on a missing, extra or duplicate key or a disagreement.
Class 'new-hook' needs the deletion check (d3_rdel_dellines.py) and a read of the stub bodies (07w item 2 part 5).
"""
import csv
import sys

out = sys.argv[1]
OLD_MERGED = f"{out}/../upstream_delta_20261201/merged.tsv"
TRIGGER_KINDS = {"delete", "move-to-ee"}
YES = {"rdel-yes"}
OTHER_YES = {"r3-yes", "r1-yes"}
CLASSES = YES | OTHER_YES | {"new-hook", "in-place-edit", "relocation", "no-ce-capability", "test-only",
                 "no-lab-reference", "package-free", "cond2-fails", "1201-override", "unit",
                 "cond3-excluded", "carrier-no-package"}
rows = {(r["unit"], r["sha"]): r for r in csv.DictReader(open(f"{out}/merged.tsv"), delimiter="\t")}
old_rows = {(r["unit"], r["sha"]): r for r in csv.DictReader(open(OLD_MERGED), delimiter="\t")}
merged = {k: r["replaces"] for k, r in rows.items()}
listed = {(r["unit"], r["sha"]) for r in csv.DictReader(open(f"{out}/rdel_candidates.tsv"), delimiter="\t")}
kind_trigger = ({k for k, r in rows.items() if r["kind"] in TRIGGER_KINDS}
                | {k for k, r in old_rows.items() if r["kind"] in TRIGGER_KINDS and k in rows})
classes_file = list(csv.DictReader(open(f"{out}/rdel_classes.tsv"), delimiter="\t"))
yes_shas = {r["sha"] for r in classes_file if r["class"] in YES}
siblings = {k for k in rows if k[1] in yes_shas}
# In-place rows (07zzz close review): a (unit, sha) row of a scanned sha, outside OUT, whose own unit lost lines that
# were present at v1.0.0 (d3_rdel_dellines.tsv v100_present > 0). 64bc9f3f4 hid this way: keyed on U4, carried by U1/U5.
in_place = set()
for line in open(f"{out}/d3_rdel_dellines.tsv"):
    p = line.rstrip("\n").split("\t")
    if len(p) >= 6 and p[1] != "OUT" and p[5].startswith("v100_present=") and int(p[5].split("=")[1]) > 0:
        in_place.add((p[1], p[0]))
cand = sorted(listed | kind_trigger | siblings | in_place)
print(f"keys: listed {len(listed)}, kind trigger {len(kind_trigger)}, rdel-yes siblings {len(siblings)}, "
      f"in-place {len(in_place)}")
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
    if c in YES | OTHER_YES and v != "yes":
        errors.append(f"{k} class {c} but replaces={v}")
    if c not in YES | OTHER_YES and v == "yes":
        errors.append(f"{k} class {c} but replaces=yes")
counts = {}
for c in seen.values():
    counts[c] = counts.get(c, 0) + 1
print(f"candidates {len(cand)}, classed {len(seen)}, {dict(sorted(counts.items()))}")
for e in errors:
    print(e)
print("no errors" if not errors else f"{len(errors)} errors")
sys.exit(1 if errors else 0)
