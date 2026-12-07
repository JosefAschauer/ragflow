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
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from map_units import packages_of  # noqa: E402

ALLOWED = {"relocation", "replacement", "in-place-edit", "no-ce-capability", "guard-weakened", "yes"}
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

# rdel-keyed hits in a package file whose (unit, sha) has no key row: the same capability as a keyed row of the sha.
RDEL_SIBLING = {
    "18a0b0b4f": "Timeline kind (TaskTypeTimeline, ChainKinds, dropIsolatedTimelineEntities): keyed yes on U4/U5",
    "551ef9272": "chunker output_format selection: keyed U1 cond2-fails",
}
TAG = "43ee1ef65"
EXT_REMOVERS = ("5f6d04c8d", "8f6843186")


def git(*a):
    return subprocess.run(["/usr/bin/git", *a], capture_output=True, text=True).stdout


def called_from_package(key, v100_path):
    """A top-level name referenced at HEAD from a package file: from any dir when the name (and its receiver) is
    exported, otherwise only from the defining file's own dir (an unexported name cannot cross packages)."""
    head, _, name = key.rpartition(".")
    recv = head if head and "/" not in head else ""
    is_exported = name[:1].isupper() and (not recv or recv[:1].isupper())
    own_dir = os.path.dirname(v100_path)
    for f in git("grep", "-l", "-w", name, "HEAD", "--", "internal", "cmd", ":!*_test.go").split():
        f = f.split(":", 1)[1]
        if not f.endswith(".go") or f == v100_path or not packages_of(f):
            continue
        if os.path.dirname(f) == own_dir or is_exported:
            return True
    return False


def ext_check(hits):
    """The extension literals of the two routing refactors must stay mapped at the tag: utility.GetFileType case
    labels, utility videoExtensions, or the audio parser's accepted list. `suffix` is the retired setup key."""
    src = git("show", f"{TAG}:internal/utility/file.go")
    body = src[src.index("func GetFileType"):]
    mapped = set(re.findall(r'"([^"]+)"', body[:body.index("\n}\n")]))
    vid = src[src.index("videoExtensions = map"):]
    mapped |= set(re.findall(r'"([^"]+)"', vid[:vid.index("}\n")]))
    audio = git("show", f"{TAG}:internal/parser/parser/audio_parser.go")
    mapped |= set(re.findall(r'"([^"]+)": true', audio))
    mapped.add("suffix")
    return [f"extension literal not mapped at the tag: {h['key']} ({h['remover']})" for h in hits
            if h["remover"] in EXT_REMOVERS and h["kind"] == "lit" and h["key"] not in mapped]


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
    keys = {(r["unit"], r["sha"]) for r in csv.DictReader(open(f"{d}/rdel_classes.tsv"), delimiter="\t")}
    need, outside, count = set(), set(), collections.Counter()
    for h in hits:
        if h["remover"] == "-":
            errs.append(f"no remover: {h['kind']} {h['key']} {h['v100_path']}")
        elif h["remover_in_rdel"] == "yes":
            count["rdel-keyed"] += 1
            # Joined on sha alone: a hit in a package file whose (unit, sha) has no key row needs a sibling reason.
            if h["head_packages"] != "-" and (h["head_unit"], h["remover"]) not in keys \
                    and h["remover"] not in RDEL_SIBLING:
                errs.append(f"rdel-keyed hit in a package file without a key row: {h['remover']} {h['key']}")
        elif h["head_packages"] == "-":
            outside.add(h["remover"])
            count["carrier-no-package"] += 1
            # Condition 2 asks for a calling site: an exported top-level name referenced from a package file needs a
            # class for its remover (see CALLED_FROM_PACKAGE).
            if h["kind"] in ("func", "decl") and called_from_package(h["key"], h["v100_path"]):
                need.add(h["remover"])
                count["carrier-no-package-called"] += 1
        else:
            outside.add(h["remover"])
            need.add(h["remover"])
            count[classes.get(h["remover"], "UNCLASSED")] += 1
    errs += [f"unclassed remover {s}" for s in sorted(need - classes.keys())]
    errs += [f"class row names no outside-set remover: {s}" for s in sorted(classes.keys() - outside)]
    errs += ext_check(hits)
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
