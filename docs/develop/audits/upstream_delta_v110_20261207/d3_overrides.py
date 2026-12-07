"""Build lead_overrides.jsonl from the explorer rows: mechanical patches first, then the lead's manual adjudications.

Usage: python3 -B d3_overrides.py <out_dir>
Inputs: commits_U*.tsv (overlap column), out_*.jsonl (explorer rows), d3_manual.jsonl (lead adjudications: unit, sha,
the fields to set, and "lead": the evidence).
Writes lead_overrides.jsonl: one line per (unit, sha) that any patch changes. Each line is the full explorer row with
all patches applied (mechanical, then manual) and "lead" holding the reasons in the same order.

Mechanical patches:
  kind     feat -> feature (spelling); perf -> refactor (lead call: the schema has no perf kind, and a performance
           change with no behaviour change is a refactor).
  conflict lab_conflict = textual iff the row's commits_*.tsv overlap is non-empty (BRIEF.md definition). A non-textual
           row that has an overlap becomes textual; the explorer's semantic finding stays in effect. A textual row
           without an overlap needs a manual call (semantic or none); without one it is an error.
Exit 1 on: a manual key with no explorer row, a duplicate manual key, a manual value outside the schema, a manual
lab_conflict that breaks the textual-iff-overlap definition, or a textual row without an overlap and no manual call.
"""
import csv
import glob
import json
import sys

out = sys.argv[1]
FIELDS = {"kind", "lab_conflict", "replaces_lab_approach", "effect", "read"}
KINDS = {"feature", "fix", "refactor", "delete", "move-to-ee", "deps", "config", "schema", "test", "no-package"}
CONFLICT = {"none", "textual", "semantic", "unknown"}
REPLACE = {"yes", "no", "unknown"}
errors = []

overlap = {}
for path in glob.glob(f"{out}/commits_U*.tsv"):
    unit = path.split("commits_")[1][:-4]
    for r in csv.DictReader(open(path), delimiter="\t"):
        overlap[(unit, r["sha"])] = bool(r["overlap"].strip())

rows, order = {}, []
for path in sorted(glob.glob(f"{out}/out_*.jsonl")):
    for line in open(path):
        if line.strip():
            r = json.loads(line)
            key = (r["unit"], r["sha"])
            rows[key] = r
            order.append(key)

manual = {}
for n, line in enumerate(open(f"{out}/d3_manual.jsonl"), 1):
    if not line.strip():
        continue
    m = json.loads(line)
    key = (m.get("unit"), m.get("sha"))
    if key not in rows:
        errors.append(f"d3_manual:{n} no explorer row {key}")
    elif key in manual:
        errors.append(f"d3_manual:{n} duplicate key {key}")
    elif not m.get("lead"):
        errors.append(f"d3_manual:{n} no lead evidence {key}")
    elif set(m) - FIELDS - {"unit", "sha", "lead"}:
        errors.append(f"d3_manual:{n} unknown field {set(m) - FIELDS - {'unit', 'sha', 'lead'}}")
    else:
        manual[key] = m

counts = {"feat": 0, "perf": 0, "to_textual": 0, "manual": 0}
result = []
for key in order:
    r = dict(rows[key])
    reasons = []
    if r["kind"] == "feat":
        r["kind"] = "feature"
        reasons.append("kind spelling feat -> feature")
        counts["feat"] += 1
    elif r["kind"] == "perf":
        r["kind"] = "refactor"
        reasons.append("kind perf -> refactor (no perf kind in the schema; performance change without behaviour change)")
        counts["perf"] += 1
    if overlap[key] and r["lab_conflict"] != "textual":
        reasons.append(f"lab_conflict {r['lab_conflict']} -> textual: overlap column non-empty (BRIEF definition); "
                       "explorer finding kept in effect")
        r["lab_conflict"] = "textual"
        counts["to_textual"] += 1
    m = manual.get(key)
    if m:
        for f in FIELDS & set(m):
            r[f] = m[f]
        reasons.append(m["lead"])
        counts["manual"] += 1
    if r["lab_conflict"] == "textual" and not overlap[key]:
        errors.append(f"{key} textual without an overlap and no manual call")
    if overlap[key] and r["lab_conflict"] != "textual":
        errors.append(f"{key} manual lab_conflict {r['lab_conflict']} but the overlap column is non-empty")
    if r["kind"] not in KINDS or r["lab_conflict"] not in CONFLICT or r["replaces_lab_approach"] not in REPLACE:
        errors.append(f"{key} schema: {r['kind']} {r['lab_conflict']} {r['replaces_lab_approach']}")
    if reasons:
        r["lead"] = "; ".join(reasons)
        result.append(r)

with open(f"{out}/lead_overrides.jsonl", "w") as fh:
    for r in result:
        fh.write(json.dumps(r, ensure_ascii=False) + "\n")
print(f"overrides {len(result)}: {counts}, errors {len(errors)}")
for e in errors:
    print(e)
sys.exit(1 if errors else 0)
