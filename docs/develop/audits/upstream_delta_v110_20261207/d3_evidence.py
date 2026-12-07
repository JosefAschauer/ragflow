"""Evidence table for the D3 rows still unknown after the mechanical overrides.

Usage: python3 -B d3_evidence.py <out_dir>   (run from inside the repository)
For each (unit, sha) whose final row (explorer row, then lead_overrides.jsonl) has lab_conflict or
replaces_lab_approach 'unknown', and for each file of the commit in that unit's files_U*.txt, writes one line of
d3_evidence.tsv:
  unit, sha, file, up_stat (+/- of the commit on the file), lab_stat (+/- of db1cd5929..HEAD on the file),
  at_head (file exists at HEAD), up_funcs, lab_funcs, shared_funcs.
Function names come from the Go hunk headers of `git diff -U0` (the enclosing function git prints after @@). That
header names the function before a hunk, so a hunk that adds a new function names its predecessor: shared_funcs is a
pointer to read, not a proof. All diffs use --no-renames (a rename is a delete plus an add, as in both.txt).
"""
import glob
import json
import re
import subprocess
import sys

out = sys.argv[1]
BASE, TIP = "db1cd5929", "43ee1ef65"
FUNC = re.compile(r"^@@ [^@]* @@ ?func (?:\([^)]*\) )?(\w+)")


def git(*args):
    return subprocess.run(["git", *args], capture_output=True, text=True, check=True).stdout


def funcs(diff):
    return sorted({m.group(1) for line in diff.splitlines() if (m := FUNC.match(line))})


def stat(numstat):
    parts = numstat.split()
    return f"+{parts[0]}/-{parts[1]}" if len(parts) >= 2 else "0"


rows = {}
for path in sorted(glob.glob(f"{out}/out_*.jsonl")):
    for line in open(path):
        if line.strip():
            r = json.loads(line)
            rows[(r["unit"], r["sha"])] = r
for line in open(f"{out}/lead_overrides.jsonl"):
    if line.strip():
        r = json.loads(line)
        rows[(r["unit"], r["sha"])] = r
units = {p.split("files_")[1][:-4]: set(open(p).read().split()) for p in glob.glob(f"{out}/files_U*.txt")}
head_files = set(git("ls-tree", "-r", "--name-only", "HEAD").split())

with open(f"{out}/d3_evidence.tsv", "w") as fh:
    fh.write("unit\tsha\tfile\tup_stat\tlab_stat\tat_head\tup_funcs\tlab_funcs\tshared_funcs\n")
    for key in sorted(rows):
        r = rows[key]
        if "unknown" not in (r["lab_conflict"], r["replaces_lab_approach"]):
            continue
        unit, sha = key
        files = [f for f in git("show", "--no-renames", "--format=", "--name-only", sha).split() if f in units[unit]]
        for f in files:
            up = git("show", "--no-renames", "--format=", "-U0", sha, "--", f)
            lab = git("diff", "--no-renames", "-U0", BASE, "HEAD", "--", f)
            upf, labf = funcs(up), funcs(lab)
            fh.write("\t".join([unit, sha, f, stat(git("show", "--no-renames", "--format=", "--numstat", sha, "--", f)),
                                stat(git("diff", "--no-renames", "--numstat", BASE, "HEAD", "--", f)),
                                "yes" if f in head_files else "no", ",".join(upf), ",".join(labf),
                                ",".join(sorted(set(upf) & set(labf)))]) + "\n")
print("written d3_evidence.tsv")
