"""R-del deletion check (07w item 2, open limit (a)): for each commit, list the lines it deletes from non-stub,
non-test Go files that are present at v1.0.0 (db1cd5929).

A deleted line counts as v1.0.0-present when `git blame` on the commit's parent attributes it to db1cd5929 or one
of its ancestors. A file is a stub when its parent version carries a `//go:build` line with `!ee`; a file is a test
when its name ends in `_test.go` or it lies under a `testutil`/`testdata` directory. Renames are followed (-M), so
a renamed file's unchanged lines are not counted as deletions.

Blame runs with -C -C, so lines moved in from another file keep their origin. Non-Go files are outside this check.

Usage (from the repository root): python3 -B <out_dir>/d3_rdel_dellines.py <out_dir> <sha>...
Prints one line per (sha, file) with deleted lines: sha, unit, status, file, deleted, v100_present, and for the
v1.0.0-present lines their parent line numbers. Each `!ee` stub file the commit adds, modifies or deletes prints as
status STUB-<A|M|D> (its bodies are read by hand: a pure insertion can still refuse a v1.0.0 path). A sha with no
non-stub deletion prints "<sha> no-v100-file-deletion". 2026-12-07 output: d3_rdel_dellines.tsv.
"""
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from map_units import unit_of  # noqa: E402

V100 = "db1cd5929"


def git(*a, check=True):
    return subprocess.run(["git", *a], check=check, capture_output=True, text=True).stdout


def is_stub(rev, path):
    # The build line sits below the licence header: scan up to the package clause.
    for l in git("show", f"{rev}:{path}", check=False).splitlines():
        if l.startswith("//go:build"):
            return "!ee" in l
        if l.startswith("package "):
            return False
    return False


def is_test(path):
    return path.endswith("_test.go") or "/testutil/" in path or "/testdata/" in path


_anc = {}


def at_v100(c):
    if c not in _anc:
        _anc[c] = subprocess.run(["git", "merge-base", "--is-ancestor", c, V100]).returncode == 0
    return _anc[c]


def deleted_ranges(sha, old, new):
    diff = git("diff", "-M", "-U0", f"{sha}^", sha, "--", old, *([new] if new != old else []))
    out = []
    for m in re.finditer(r"^@@ -(\d+)(?:,(\d+))? \+", diff, re.M):
        start, n = int(m.group(1)), int(m.group(2) or "1")
        if n:
            out.append((start, start + n - 1))
    return out


def main():
    for sha in sys.argv[2:]:
        found = False
        for line in git("diff", "-M", "--name-status", f"{sha}^", sha).splitlines():
            st, *paths = line.split("\t")
            old, new = paths[0], paths[-1]
            if not new.endswith(".go") or is_test(new):
                continue
            if is_stub(sha, new) if not st.startswith("D") else is_stub(f"{sha}^", old):
                print(f"{sha}\t{unit_of(new)}\tSTUB-{st[0]}\t{new}")
                continue
            if st.startswith("A") or is_stub(f"{sha}^", old):
                continue
            ranges = deleted_ranges(sha, old, new)
            if not ranges:
                continue
            total, present = 0, []
            for a, b in ranges:
                blame = git("blame", "-C", "-C", "--porcelain", "-L", f"{a},{b}", f"{sha}^", "--", old)
                for m in re.finditer(r"^([0-9a-f]{40}) (\d+) (\d+)", blame, re.M):
                    total += 1
                    if at_v100(m.group(1)):
                        present.append(int(m.group(3)))
            found = True
            print(f"{sha}\t{unit_of(old)}\t{st[0]}\t{old}" + (f" -> {new}" if new != old else "")
                  + f"\tdeleted={total}\tv100_present={len(present)}\t{','.join(map(str, present))}")
        if not found:
            print(f"{sha}\tno-v100-file-deletion")


if __name__ == "__main__":
    main()
