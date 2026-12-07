"""Recheck of the `adjacency` rows of d3_sweep.tsv: is each lab block a pure insertion?

Usage: python3 -B d3_adjacency_check.py <out_dir> [<unit>:<sha> ...]   (run from inside the repository)
`removed` in d3_labblocks.tsv compares sets of stripped lines, so a commit that wraps or reorders base lines around lab
lines (a new transaction, closure or `if`, which re-indents them) can show 0. This check redoes the per-commit
`git merge-file --diff3` of d3_labconflict.py and, for every lab block of the row, tests that the block's base side
(sha^) appears in its theirs side (sha) as an ordered subsequence of whole, unstripped lines (trailing whitespace
aside). An indent change, an edited line or a reordered line fails it.
Without extra arguments it checks every `adjacency` row of d3_sweep.tsv; extra <unit>:<sha> arguments are checked as
well (positive controls: rows known to restructure must FAIL). Prints one line per block and exits 1 when any
adjacency row has a failing block.
"""
import csv
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
out = sys.argv[1]
extra = [tuple(a.split(":", 1)) for a in sys.argv[2:]]


def blob(rev, path):
    p = subprocess.run(["git", "show", f"{rev}:{path}"], capture_output=True)
    return p.stdout if p.returncode == 0 else None


def parse_blocks(merged):
    side, blocks, cur = None, [], None
    for line in merged.splitlines():
        if side is None:
            if line.startswith("<<<<<<<"):
                side, cur = "ours", ([], [], [])
            continue
        if line.startswith("|||||||"):
            side = "base"
        elif line.startswith("=======") and side in ("ours", "base"):
            side = "theirs"
        elif line.startswith(">>>>>>>") and side == "theirs":
            blocks.append(cur)
            side = None
        else:
            cur[{"ours": 0, "base": 1, "theirs": 2}[side]].append(line)
    return blocks


def subsequence(needle, hay):
    it = iter(hay)
    return all(any(x == y for y in it) for x in needle)


labblocks = {}
for r in csv.DictReader(open(f"{out}/d3_labblocks.tsv"), delimiter="\t"):
    labblocks.setdefault((r["unit"], r["sha"]), []).append((r["file"], int(r["block"])))

adjacency = [(r["unit"], r["sha"]) for r in csv.DictReader(open(f"{out}/d3_sweep.tsv"), delimiter="\t")
             if r["class"] == "adjacency"]
failed = []
with tempfile.TemporaryDirectory() as tmp:
    for key in adjacency + extra:
        tag = "adjacency" if key in adjacency else "control"
        if key not in labblocks:
            print(f"{tag}\t{key[0]}\t{key[1]}\t-\t-\tNO-LAB-BLOCKS")
            continue
        for path, n in labblocks[key]:
            paths = []
            for name, rev in (("ours", "HEAD"), ("base", f"{key[1]}^"), ("theirs", key[1])):
                p = os.path.join(tmp, name)
                open(p, "wb").write(blob(rev, path))
                paths.append(p)
            merged = subprocess.run(["git", "merge-file", "--diff3", "-p", *paths], capture_output=True, text=True,
                                    errors="replace").stdout
            _, base, theirs = parse_blocks(merged)[n - 1]
            b = [x.rstrip() for x in base if x.strip()]
            t = [x.rstrip() for x in theirs if x.strip()]
            ok = subsequence(b, t)
            print(f"{tag}\t{key[0]}\t{key[1]}\t{path}\t{n}\t{'PURE-INSERT' if ok else 'FAIL'}\tbase {len(b)} theirs {len(t)}")
            if not ok and tag == "adjacency":
                failed.append((key, path, n))
print(f"adjacency rows {len(adjacency)}; failing blocks {len(failed)}")
sys.exit(1 if failed else 0)
