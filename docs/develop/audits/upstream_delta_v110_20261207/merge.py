"""Merge explorer rows and code rows; check coverage; assign package verdicts by a fixed rule.

Usage: python3 -B merge.py <out_dir>
Inputs: commits_U*.tsv (the required (unit, sha) set), code_rows.jsonl, out_*.jsonl (explorers), lead_overrides.jsonl
(optional; the lead settles explorer rows; each must replace an existing row, appear once and pass the schema check,
or it is an error and is not applied). The schema check runs on the final row set, after overrides.
Writes merged.tsv and verdicts.md, then exits 1 on any missing, duplicate or unknown (unit, sha), or a schema error;
otherwise exits 2 when any package is UNSETTLED, and 0 when none is.

Verdict rule per package, over the (unit, sha) rows whose unit files map to that package:
  UNSETTLED  any row read:false, or replaces_lab_approach / lab_conflict 'unknown' (listed);
  WAIT/ADOPT any row replaces_lab_approach 'yes';
  ABSORB     any row of kind other than test/no-package;
  QUIET      otherwise.
Each (unit, sha) row is scored on its own: a commit counts for a package only through the row whose unit files fall in
that package's read set (no propagation of a value from the same sha's other units).
"""
import csv
import glob
import json
import os
import sys

out = sys.argv[1]
KINDS = {"feature", "fix", "refactor", "delete", "move-to-ee", "deps", "config", "schema", "test", "no-package"}
CONFLICT = {"none", "textual", "semantic", "unknown"}
REPLACE = {"yes", "no", "unknown"}
errors = []

required = {}
for path in glob.glob(f"{out}/commits_U*.tsv"):
    unit = path.split("commits_")[1][:-4]
    for r in csv.DictReader(open(path), delimiter="\t"):
        required[(unit, r["sha"])] = r
rows = {}
sources = [f"{out}/code_rows.jsonl"] + sorted(glob.glob(f"{out}/out_*.jsonl"))
for src in sources:
    for n, line in enumerate(open(src), 1):
        if not line.strip():
            continue
        try:
            r = json.loads(line)
        except ValueError as e:
            errors.append(f"{src}:{n} bad json {e}")
            continue
        key = (r.get("unit"), r.get("sha"))
        if key not in required:
            errors.append(f"{src}:{n} unknown row {key}")
            continue
        if key in rows:
            errors.append(f"{src}:{n} duplicate row {key}")
            continue
        r["_src"] = f"{src}:{n}"
        rows[key] = r
overrides = 0
overridden = set()
# Optional; every row is schema-checked, and a row that overrides no existing row, or a key overridden twice, is an
# error and is not applied.
ov_path = f"{out}/lead_overrides.jsonl"
for n, line in enumerate(open(ov_path) if os.path.exists(ov_path) else [], 1):
    if not line.strip():
        continue
    try:
        r = json.loads(line)
    except ValueError as e:
        errors.append(f"lead_overrides:{n} bad json {e}")
        continue
    key = (r.get("unit"), r.get("sha"))
    if key not in rows:
        errors.append(f"lead_overrides:{n} overrides no explorer row {key}")
        continue
    if key in overridden:
        errors.append(f"lead_overrides:{n} duplicate override {key}")
        continue
    if r.get("kind") not in KINDS or r.get("lab_conflict") not in CONFLICT or r.get("replaces_lab_approach") not in REPLACE:
        errors.append(f"lead_overrides:{n} schema {key}: kind={r.get('kind')} conflict={r.get('lab_conflict')} replaces={r.get('replaces_lab_approach')}")
        continue
    r["_src"] = f"lead_overrides:{n}"
    rows[key] = r
    overridden.add(key)
    overrides += 1
# Schema check on the final row set, after overrides: an explorer row an override corrects is not an error.
for key, r in rows.items():
    if r.get("kind") not in KINDS or r.get("lab_conflict") not in CONFLICT or r.get("replaces_lab_approach") not in REPLACE:
        errors.append(f"{r['_src']} schema {key}: kind={r.get('kind')} conflict={r.get('lab_conflict')} replaces={r.get('replaces_lab_approach')}")
missing = sorted(set(required) - set(rows))
errors += [f"missing row {k}" for k in missing]

pkg_rows = {}
with open(f"{out}/merged.tsv", "w") as fh:
    fh.write("unit\tsha\tdate\tpackages\tread\tkind\tlab_conflict\treplaces\toverlap\tsubject\teffect\n")
    for key in sorted(required, key=lambda k: (k[0], required[k]["date"], k[1])):
        t, r = required[key], rows.get(key, {})
        fh.write("\t".join([key[0], key[1], t["date"], t["packages"], str(r.get("read", "MISSING")), str(r.get("kind")),
                            str(r.get("lab_conflict")), str(r.get("replaces_lab_approach")), t["overlap"], t["subject"],
                            str(r.get("effect", "")).replace("\t", " ").replace("\n", " ")]) + "\n")
        for p in filter(None, t["packages"].split(",")):
            if p != "-":
                pkg_rows.setdefault(p, []).append((key, t, r))

with open(f"{out}/verdicts.md", "w") as fh:
    fh.write("| Package | Verdict | Rows | yes | unknown/unread | semantic | textual |\n|---|---|---|---|---|---|---|\n")
    detail = []
    unsettled_pkgs = []
    for p in sorted(pkg_rows):
        rs = pkg_rows[p]
        unsettled = [k for k, _, r in rs if r.get("read") is False or r.get("replaces_lab_approach") == "unknown"
                     or r.get("lab_conflict") == "unknown" or not r]
        yes = [k for k, _, r in rs if r.get("replaces_lab_approach") == "yes"]
        sem = [k for k, _, r in rs if r.get("lab_conflict") == "semantic"]
        tex = [k for k, _, r in rs if r.get("lab_conflict") == "textual"]
        real = [k for k, _, r in rs if r.get("kind") not in ("test", "no-package")]
        verdict = "UNSETTLED" if unsettled else "WAIT/ADOPT" if yes else "ABSORB" if real else "QUIET"
        if unsettled:
            unsettled_pkgs.append(p)
        fh.write(f"| {p} | {verdict} | {len(rs)} | {len(yes)} | {len(unsettled)} | {len(sem)} | {len(tex)} |\n")
        detail.append((p, yes, unsettled, sem))
    for p, yes, unsettled, sem in detail:
        fh.write(f"\n## {p}\n\n- replaces_lab_approach yes: {', '.join(f'{u}:{s}' for u, s in yes) or 'none'}\n")
        fh.write(f"- unsettled: {', '.join(f'{u}:{s}' for u, s in unsettled) or 'none'}\n")
        fh.write(f"- semantic conflicts: {', '.join(f'{u}:{s}' for u, s in sem) or 'none'}\n")
print(f"required {len(required)}, rows {len(rows)}, lead overrides {overrides}, errors {len(errors)}, "
      f"unsettled packages {', '.join(unsettled_pkgs) or 'none'}")
for e in errors[:50]:
    print(e)
sys.exit(1 if errors else 2 if unsettled_pkgs else 0)
