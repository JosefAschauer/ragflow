"""Causes for the non-`replaces` changes of rescore_diff.tsv (07w item 3), by rule, with hand records for the rest.

Usage (from the repository root): python3 -B <out_dir>/d3_change_causes.py <out_dir>
Reads rescore_diff.tsv, both merged.tsv files, rdel_classes.tsv and d3_change_manual.tsv; writes d3_change_causes.tsv
(unit, sha, changed, cause, evidence: the d3_causes.tsv schema, so rescore_diff.py reads both). Exits 1 when a change
matches no rule and has no manual line, when a manual line also matches a rule, or when a manual line names no
listed change.

Rules (each a predicate over the row; DESIGN "Causes of the other changes"):
- K1 kind, neither side delete/move-to-ee/test/no-package: noise. merge.py reads kind only for test/no-package
  (the ABSORB/QUIET split), and the R-del kind trigger is not involved.
- K2 kind, a side delete/move-to-ee, neither side test/no-package: noise, only when d3_rdel_check.py's key set
  covers the key, that is when rdel_classes.tsv has its class (the R-del ruling is the check).
- L1 lab_conflict textual -> none/semantic with an empty overlap on both sides: noise. The 12-01 explorers marked
  textual without an overlap in their own row (counted files outside the unit); BRIEF.md now scopes textual to the
  unit's overlap.
- L2 lab_conflict semantic -> textual with a non-empty 12-01 overlap: noise. The 12-01 BRIEF already defined
  textual as an overlap file, and d3_overrides.py now sets textual iff the overlap is non-empty.
- L3 lab_conflict none -> semantic, the new effect names a file that exists at HEAD: lab when a named file changed in
  2ce26aad7..HEAD (the 12-01 lab baseline), otherwise noise (the same code judged twice).
`semantic -> none` has no rule: each row needs a manual line (its 12-01 finding is checked at HEAD).
"""
import csv
import os
import re
import subprocess
import sys

out = sys.argv[1]
ROOT = subprocess.run(["git", "-C", out, "rev-parse", "--show-toplevel"], capture_output=True, text=True,
                      check=True).stdout.strip()
LAB_BASE = "2ce26aad7"
RDEL = {"delete", "move-to-ee"}
VERDICT_KINDS = {"test", "no-package"}
FILE_RE = re.compile(r"[\w./-]+\.(?:go|py|json|ya?ml|ts|tsx|sh|env|toml|sql)\b")


def load(path):
    return {(r["unit"], r["sha"]): r for r in csv.DictReader(open(path), delimiter="\t")}


def git_lines(*a):
    return subprocess.run(["git", "-C", ROOT, *a], capture_output=True, text=True, check=True).stdout.split()


old = load(os.path.join(out, "../upstream_delta_20261201/merged.tsv"))
new = load(os.path.join(out, "merged.tsv"))
rdel = load(os.path.join(out, "rdel_classes.tsv"))
tree = git_lines("ls-files")
lab_changed = set(git_lines("diff", "--name-only", LAB_BASE, "HEAD"))
manual = {}
for r in csv.DictReader(open(os.path.join(out, "d3_change_manual.tsv")), delimiter="\t"):
    manual[(r["unit"], r["sha"], r["changed"])] = (r["cause"], r["evidence"])


def named_files(text):
    hits = []
    for m in FILE_RE.findall(text):
        m = m.lstrip("./")
        found = [f for f in tree if f == m or f.endswith("/" + m)]
        if found:
            hits.append((m, found))
    return hits


def rule(r):
    key, o, n = (r["unit"], r["sha"]), r["old"], r["new"]
    if r["changed"] == "kind":
        if {o, n} & VERDICT_KINDS:
            return None
        if not {o, n} & RDEL:
            return "noise", f"K1: kind {o}->{n}; merge.py reads kind only for test/no-package; no R-del trigger kind"
        if key in rdel:
            return "noise", f"K2: kind {o}->{n} touches the R-del trigger; ruled in rdel_classes.tsv as {rdel[key]['class']}"
        return None
    if r["changed"] != "lab_conflict":
        return None
    oov, nov = old[key]["overlap"], new[key]["overlap"]
    if o == "textual" and n in ("none", "semantic") and not oov and not nov:
        return "noise", f"L1: 12-01 textual with an empty overlap in its own row; overlap still empty"
    if o == "semantic" and n == "textual" and oov:
        return "noise", f"L2: 12-01 semantic with overlap {oov}; textual = overlap file in both BRIEFs"
    if o == "none" and n == "semantic":
        hits = named_files(new[key]["effect"])
        if not hits:
            return None
        # Only a name that resolves to one file can attribute the row to the lab; a bare basename that matches
        # several files (types.go, memory.go) says nothing about which one the effect means.
        changed = sorted({fs[0] for _, fs in hits if len(fs) == 1 and fs[0] in lab_changed})
        if changed:
            return "lab", f"L3: the new effect names {', '.join(changed)}, changed in {LAB_BASE}..HEAD"
        ambiguous = sorted({m for m, fs in hits if len(fs) > 1})
        return "noise", (f"L3: the new effect names {', '.join(sorted({m for m, _ in hits}))}; no unambiguous one "
                         f"changed in {LAB_BASE}..HEAD" + (f" (ambiguous: {', '.join(ambiguous)})" if ambiguous else ""))
    return None


errors, rows = [], []
changes = list(csv.DictReader(open(os.path.join(out, "rescore_diff.tsv")), delimiter="\t"))
listed = set()
for r in changes:
    if r["changed"] in ("replaces", "missing"):
        continue
    k = (r["unit"], r["sha"], r["changed"])
    listed.add(k)
    got = rule(r)
    if got and k in manual:
        errors.append(f"{k}: a manual line and rule cause both apply")
    if not got:
        got = manual.get(k)
    if not got:
        errors.append(f"{k}: {r['old']}->{r['new']} matches no rule and has no manual line")
        continue
    rows.append((*k, *got))
errors += [f"manual line names no listed change {k}" for k in manual if k not in listed]
with open(os.path.join(out, "d3_change_causes.tsv"), "w") as fh:
    fh.write("unit\tsha\tchanged\tcause\tevidence\n")
    for row in rows:
        fh.write("\t".join(row) + "\n")
by = {}
for row in rows:
    tag = row[4].split(":")[0] if row[4][:2] in ("K1", "K2", "L1", "L2", "L3") else "manual"
    by[(tag, row[3])] = by.get((tag, row[3]), 0) + 1
print(f"changes {len(listed)}, caused {len(rows)}, {dict(sorted(by.items()))}")
print("\n".join(errors) or "no errors")
sys.exit(1 if errors else 0)
