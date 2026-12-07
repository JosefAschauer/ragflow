"""Control for the D3 `replaces` calls: does a commit's per-commit merge conflict with lab-written lines?

Usage: python3 -B d3_labconflict.py <out_dir>   (run from inside the repository)
Keys: every commit of every commits_U*.tsv, with each of its files that is in the unit's files_U*.txt and that the lab
modified (git diff db1cd5929 HEAD is not empty).
For each, runs `git merge-file -p <HEAD> <sha^> <sha>` as d3_mergefile.py does (same approximation: the pre-image can
hold earlier upstream commits, so a conflict can belong to them) and, for each conflict block, counts the lines of
its ours side whose text equals a lab-written line of the HEAD file (blame over db1cd5929..HEAD names a commit that is
not an ancestor of db1cd5929; blank lines and lone braces are ignored).
Writes d3_labconflict.tsv: unit, sha, file, conflicts, lab_blocks (blocks whose ours side holds lab-written lines),
lab_funcs (the Go func of each such block, by the nearest preceding `func` line of the merged text).
A row with lab_blocks 0 has no conflict on lab-written text: its conflicts only re-seat upstream lines.
Merges run with --diff3. Also writes d3_labblocks.tsv, one line per lab block: func, lab_lines (ours lines that are
lab-written), base_lines (non-trivial sha^ lines in the block), removed (of those, how many the commit's side drops: 0
means the commit only inserts next to the lab lines), drift (yes when at least half of the block's base lines also sit
in a conflict block of the same merge with v1.0.0 as ours, so upstream drift since v1.0.0 conflicts there without
any lab line; n/a when the file is not in v1.0.0). An optional second argument names a file for the block texts.
Limit: only lab-added lines are seen; a lab deletion inside a restructured function shows no lab block.
"""
import csv
import glob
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


def git(*args):
    return subprocess.run(["git", *args], capture_output=True, text=True, errors="replace").stdout


lab_modified = {}
rows = []
for p in sorted(glob.glob(f"{out}/commits_U*.tsv")):
    unit = p.split("commits_")[1][:-4]
    unit_files = set(open(f"{out}/files_{unit}.txt").read().split())
    for r in csv.DictReader(open(p), delimiter="\t"):
        sha = r["sha"]
        for path in git("show", "--no-renames", "--format=", "--name-only", sha).split():
            if path not in unit_files:
                continue
            if path not in lab_modified:
                lab_modified[path] = bool(git("diff", "--no-renames", "--numstat", BASE, "HEAD", "--", path).strip())
            if lab_modified[path]:
                rows.append(("file", unit, sha, path))


def parse_blocks(merged):
    """Conflict blocks of a `git merge-file --diff3 -p` text: (func, ours, base, theirs), func by the nearest preceding
    `func` line outside a block."""
    func, side, blocks, cur = "(top)", None, [], None
    for line in merged.splitlines():
        if side is None:
            m = FUNC.match(line)
            if m:
                func = m.group(1)
            if line.startswith("<<<<<<<"):
                side, cur = "ours", (func, [], [], [])
            continue
        if line.startswith("|||||||"):
            side = "base"
        elif line.startswith("=======") and side in ("ours", "base"):
            side = "theirs"
        elif line.startswith(">>>>>>>") and side == "theirs":
            blocks.append(cur)
            side = None
        else:
            cur[{"ours": 1, "base": 2, "theirs": 3}[side]].append(line)
    return blocks


def merge3(tmp, ours, base, theirs):
    paths = []
    for name, data in (("ours", ours), ("base", base), ("theirs", theirs)):
        p = os.path.join(tmp, name)
        open(p, "wb").write(data)
        paths.append(p)
    return subprocess.run(["git", "merge-file", "--diff3", "-p", *paths], capture_output=True, text=True,
                          errors="replace").stdout


def sig(lines):
    return {x.strip() for x in lines} - TRIVIAL


cache = {}
dump = open(sys.argv[2], "w") if len(sys.argv) > 2 else None
with open(f"{out}/d3_labconflict.tsv", "w") as fh, open(f"{out}/d3_labblocks.tsv", "w") as fb, \
        tempfile.TemporaryDirectory() as tmp:
    fh.write("unit\tsha\tfile\tconflicts\tlab_blocks\tlab_funcs\n")
    fb.write("unit\tsha\tfile\tblock\tfunc\tlab_lines\tbase_lines\tremoved\tdrift\n")
    for _, unit, sha, path in rows:
        ours, base, theirs = blob("HEAD", path), blob(f"{sha}^", path), blob(sha, path)
        if ours is None or base is None or theirs is None:
            why = ("absent at HEAD" if ours is None else "added by the commit" if base is None
                   else "deleted by the commit")
            fh.write(f"{unit}\t{sha}\t{path}\t-\t-\t{why}\n")
            continue
        if path not in cache:
            cache[path] = lab_texts(path)
        lab = cache[path]
        blocks = parse_blocks(merge3(tmp, ours, base, theirs))
        v100 = blob(BASE, path)
        drift_base = set()
        if v100 is not None:
            for _, _, b, _ in parse_blocks(merge3(tmp, v100, base, theirs)):
                drift_base |= sig(b)
        funcs = []
        for n, (func, o, b, t) in enumerate(blocks, 1):
            hits = sum(1 for x in o if x.strip() in lab)
            if not hits:
                continue
            funcs.append(f"{func}({hits})")
            bs, ts = sig(b), sig(t)
            removed = len(bs - ts)
            drift = "n/a" if v100 is None else ("yes" if bs and len(bs & drift_base) * 2 >= len(bs) else "no")
            fb.write(f"{unit}\t{sha}\t{path}\t{n}\t{func}\t{hits}\t{len(bs)}\t{removed}\t{drift}\n")
            if dump:
                dump.write(f"==== {unit} {sha} {path} block {n} func {func} lab {hits} removed {removed} drift {drift}\n"
                           + "\n".join(["<<< ours (HEAD)"] + o + ["||| base (sha^)"] + b + ["=== theirs (sha)"] + t)
                           + "\n>>>\n")
        fh.write(f"{unit}\t{sha}\t{path}\t{len(blocks)}\t{len(funcs)}\t{','.join(funcs) or '-'}\n")
print(f"files {len(rows)}; written d3_labconflict.tsv and d3_labblocks.tsv")
