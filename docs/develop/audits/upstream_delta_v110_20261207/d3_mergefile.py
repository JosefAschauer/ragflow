"""Per-commit three-way merge of each lab-modified unit file in d3_evidence.tsv.

Usage: python3 -B d3_mergefile.py <out_dir>   (run from inside the repository)
For each d3_evidence.tsv line whose lab_stat is not 0 and whose file exists at HEAD, runs
`git merge-file -p <HEAD> <sha^> <sha>` (ours = lab HEAD, base = the file before the commit, theirs = after it) and
writes d3_mergefile.tsv: unit, sha, file, conflicts (number of conflict blocks), conflict_funcs (the Go func each
conflict block sits in, by the nearest preceding `func` line of the merged text).
This approximates applying the one commit onto the lab tree; the real merge applies the whole range, so a commit
whose pre-image other upstream commits changed shows conflicts that belong to those commits too. A file the commit
adds or deletes is reported with conflicts '-'.
"""
import csv
import os
import re
import subprocess
import sys
import tempfile

out = sys.argv[1]
FUNC = re.compile(r"^func (?:\([^)]*\) )?(\w+)")


def blob(rev, path):
    p = subprocess.run(["git", "show", f"{rev}:{path}"], capture_output=True)
    return p.stdout if p.returncode == 0 else None


with open(f"{out}/d3_mergefile.tsv", "w") as fh, tempfile.TemporaryDirectory() as tmp:
    fh.write("unit\tsha\tfile\tconflicts\tconflict_funcs\n")
    for r in csv.DictReader(open(f"{out}/d3_evidence.tsv"), delimiter="\t"):
        if r["lab_stat"] == "0" or r["at_head"] != "yes":
            continue
        ours, base, theirs = blob("HEAD", r["file"]), blob(f"{r['sha']}^", r["file"]), blob(r["sha"], r["file"])
        if base is None or theirs is None:
            fh.write("\t".join([r["unit"], r["sha"], r["file"], "-", "added or deleted by the commit"]) + "\n")
            continue
        paths = []
        for name, data in (("ours", ours), ("base", base), ("theirs", theirs)):
            path = os.path.join(tmp, name)
            open(path, "wb").write(data)
            paths.append(path)
        merged = subprocess.run(["git", "merge-file", "-p", *paths], capture_output=True, text=True,
                                errors="replace").stdout
        func, funcs, n = "(top)", [], 0
        for line in merged.splitlines():
            m = FUNC.match(line)
            if m:
                func = m.group(1)
            if line.startswith("<<<<<<<"):
                n += 1
                funcs.append(func)
        fh.write("\t".join([r["unit"], r["sha"], r["file"], str(n), ",".join(dict.fromkeys(funcs))]) + "\n")
print("written d3_mergefile.tsv")
