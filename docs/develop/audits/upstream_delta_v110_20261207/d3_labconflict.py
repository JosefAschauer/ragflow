"""Control for the D3 `replaces` calls: does a commit's per-commit merge conflict with lab-written lines?

Usage: python3 -B d3_labconflict.py <out_dir>   (run from inside the repository)
Keys: the `file` lines of d3_sites.tsv (each key's unit files) whose lab_stat is not 0 and that exist at HEAD.
For each, runs `git merge-file -p <HEAD> <sha^> <sha>` as d3_mergefile.py does (same approximation: the pre-image can
hold earlier upstream commits, so a conflict can belong to them) and, for each conflict block, counts the lines of
its ours side whose text equals a lab-written line of the HEAD file (blame over db1cd5929..HEAD names a commit that is
not an ancestor of db1cd5929; blank lines and lone braces are ignored).
Writes d3_labconflict.tsv: unit, sha, file, conflicts, lab_blocks (blocks whose ours side holds lab-written lines),
lab_funcs (the Go func of each such block, by the nearest preceding `func` line of the merged text).
A row with lab_blocks 0 has no conflict on lab-written text: its conflicts only re-seat upstream lines.
"""
import csv
import os
import re
import subprocess
import sys
import tempfile

out = sys.argv[1]
BASE = "db1cd5929"
FUNC = re.compile(r"^func (?:\([^)]*\) )?(\w+)")
TRIVIAL = {"", "{", "}", ")", "(", "},", "})", "default:", "return nil", "return err", "} else {"}
ancestor = {}


def blob(rev, path):
    p = subprocess.run(["git", "show", f"{rev}:{path}"], capture_output=True)
    return p.stdout if p.returncode == 0 else None


def lab_texts(path):
    text = subprocess.run(["git", "show", f"HEAD:{path}"], capture_output=True, text=True, errors="replace").stdout
    lines = text.splitlines()
    owners = []
    porcelain = subprocess.run(["git", "blame", "--porcelain", f"{BASE}..HEAD", "--", path], capture_output=True,
                               text=True, errors="replace").stdout
    for line in porcelain.splitlines():
        m = re.match(r"^([0-9a-f]{40}) \d+ \d+", line)
        if m:
            sha = m.group(1)
            if sha not in ancestor:
                ancestor[sha] = subprocess.run(["git", "merge-base", "--is-ancestor", sha, BASE]).returncode == 0
            owners.append(not ancestor[sha])
    return {lines[i].strip() for i in range(min(len(lines), len(owners))) if owners[i]} - TRIVIAL


rows = [r for r in csv.reader(open(f"{out}/d3_sites.tsv"), delimiter="\t") if r[0] == "file" and r[5] != "0"]
cache = {}
with open(f"{out}/d3_labconflict.tsv", "w") as fh, tempfile.TemporaryDirectory() as tmp:
    fh.write("unit\tsha\tfile\tconflicts\tlab_blocks\tlab_funcs\n")
    for _, unit, sha, path, *_ in rows:
        ours, base, theirs = blob("HEAD", path), blob(f"{sha}^", path), blob(sha, path)
        if ours is None or base is None or theirs is None:
            fh.write(f"{unit}\t{sha}\t{path}\t-\t-\tadded or deleted by the commit, or absent at HEAD\n")
            continue
        if path not in cache:
            cache[path] = lab_texts(path)
        lab = cache[path]
        paths = []
        for name, data in (("ours", ours), ("base", base), ("theirs", theirs)):
            p = os.path.join(tmp, name)
            open(p, "wb").write(data)
            paths.append(p)
        merged = subprocess.run(["git", "merge-file", "-p", *paths], capture_output=True, text=True,
                                errors="replace").stdout
        func, n, side, hits, funcs = "(top)", 0, None, 0, []
        for line in merged.splitlines():
            m = FUNC.match(line)
            if m and side is None:
                func = m.group(1)
            if line.startswith("<<<<<<<"):
                n, side, hits = n + 1, "ours", 0
            elif side == "ours" and (line.startswith("|||||||") or line.startswith("=======")):
                side = "rest"
            elif line.startswith(">>>>>>>"):
                if hits:
                    funcs.append(f"{func}({hits})")
                side = None
            elif side == "ours" and line.strip() in lab:
                hits += 1
        fh.write(f"{unit}\t{sha}\t{path}\t{n}\t{len(funcs)}\t{','.join(funcs) or '-'}\n")
print(f"files {len(rows)}; written d3_labconflict.tsv")
