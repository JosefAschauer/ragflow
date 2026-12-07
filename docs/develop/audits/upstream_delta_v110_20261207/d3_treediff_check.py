"""Gate for the tree-level difference (07zzzzz Next 1). Run after d3_treediff.py, from the repository root:
python3 -B <out_dir>/d3_treediff_check.py <out_dir>

Each hit in d3_treediff.tsv gets one class:
  rdel-keyed          its remover sha is an R-del key (rdel_classes.tsv), so R-del has already classed it;
  carrier-no-package  its HEAD file has no package (packages_of), so under the carrier-file rule it cannot be `yes`;
  otherwise           the class from d3_treediff_classes.tsv for its remover sha (the three-item test, per commit).
Exits 1 on: a hit with no remover; an outside-set in-package remover with no class row, or a class row with no such
remover; a duplicate class row; a class outside ALLOWED; a missing positive control; a negative control that
surfaces.
"""
import collections
import csv
import sys

ALLOWED = {"relocation", "replacement", "in-place-edit", "no-ce-capability", "yes"}
# (kind, key, v100 path, remover): each must be a hit.
POSITIVE = [
    ("lit", "dps", "internal/ingestion/component/parser_dispatch.go", "64bc9f3f4"),
    ("decl", "internal/ingestion/component/knowledge_compiler/common.TaskTypeTimeline",
     "internal/ingestion/component/knowledge_compiler/common/types.go", "18a0b0b4f"),
    ("func", "StartHeartbeat", "internal/server/bootstrap/runtime.go", "7c032b97e"),
    ("lit", "canvas_id", "internal/handler/dataset.go", "2caf41445"),
]
# A same-name move to another package (8f44fe50c: deepdoc/native -> deepdoc/parser/type) must not surface.
NEGATIVE = [("func", "SetInferenceLimit")]


def main():
    d = sys.argv[1]
    hits = list(csv.DictReader(open(f"{d}/d3_treediff.tsv"), delimiter="\t"))
    classes, errs = {}, []
    for r in csv.DictReader(open(f"{d}/d3_treediff_classes.tsv"), delimiter="\t"):
        if r["sha"] in classes:
            errs.append(f"duplicate class row {r['sha']}")
        if r["class"] not in ALLOWED:
            errs.append(f"class {r['class']!r} not allowed ({r['sha']})")
        classes[r["sha"]] = r["class"]
    need, count = set(), collections.Counter()
    for h in hits:
        if h["remover"] == "-":
            errs.append(f"no remover: {h['kind']} {h['key']} {h['v100_path']}")
        elif h["remover_in_rdel"] == "yes":
            count["rdel-keyed"] += 1
        elif h["head_packages"] == "-":
            count["carrier-no-package"] += 1
        else:
            need.add(h["remover"])
            count[classes.get(h["remover"], "UNCLASSED")] += 1
    errs += [f"unclassed remover {s}" for s in sorted(need - classes.keys())]
    errs += [f"class row names no outside-set in-package remover: {s}" for s in sorted(classes.keys() - need)]
    keyset = {(h["kind"], h["key"], h["v100_path"], h["remover"]) for h in hits}
    errs += [f"positive control missing: {c}" for c in POSITIVE if c not in keyset]
    errs += [f"negative control surfaced: {c}" for c in NEGATIVE
             if any(h["kind"] == c[0] and h["key"] == c[1] for h in hits)]
    yes = sorted(s for s in need if classes.get(s) == "yes")
    print(f"hits={len(hits)} " + " ".join(f"{k}={v}" for k, v in sorted(count.items()))
          + f" removers_classed={len(need & classes.keys())}/{len(need)} yes={yes or '-'}")
    for e in errs:
        print("ERROR", e)
    sys.exit(1 if errs else 0)


if __name__ == "__main__":
    main()
