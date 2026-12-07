"""Evidence for the D3 `replaces` checks: who wrote each lab site a row cites, and which functions both sides touch.

Usage: python3 -B d3_sites.py <out_dir>   (run from inside the repository)
Keys: every `replaces` flip in rescore_diff.tsv, every merged.tsv row with replaces = yes, and every d3_manual.jsonl
key that sets replaces_lab_approach (so a flip an override removed keeps its evidence).
Writes d3_sites.tsv, two kinds of line:
  site  unit sha path:line  blame  func  lab_in_func
        A `path:line` (or `path:l1,l2`, `path:l1-l2`) cited in the row's effect text, resolved at HEAD (as given, under
        internal/, or by unique suffix). blame = `v1.0.0` when the commit `git blame db1cd5929..HEAD` names for the
        line is an ancestor of db1cd5929 (upstream code the lab carries unchanged), else the lab commit that wrote it. func = the Go func holding
        the line at HEAD; lab_in_func = yes when any line of that func is lab-written (blame not boundary).
  file  unit sha path  up_stat  lab_stat  shared_funcs
        Each file of the commit in the unit's files_U*.txt, as in d3_evidence.py: +/- of the commit, +/- of
        db1cd5929..HEAD, and the Go funcs named by both sides' hunk headers (a pointer, not proof).
The rule reading these lines serve (DESIGN.md "D3 lead adjudication"): a cited lab site counts for R1-R3 only when it
is lab-written; a site with blame v1.0.0 is upstream code the lab calls unchanged.
"""
import csv
import glob
import json
import re
import subprocess
import sys

out = sys.argv[1]
BASE = "db1cd5929"
HUNK = re.compile(r"^@@ [^@]* @@ ?func (?:\([^)]*\) )?(\w+)")
FUNC = re.compile(r"^func (?:\([^)]*\) )?(\w+)")
SITE = re.compile(r"((?:[\w.-]+/)*[\w.-]+\.(?:go|sh|py|json|ts|tsx|yml|yaml)):(~?\d+(?:\s*[-,]\s*~?\d*)*)")


def git(*args, ok=False):
    p = subprocess.run(["git", *args], capture_output=True, text=True)
    if p.returncode and not ok:
        sys.exit(f"git {' '.join(args)}: {p.stderr}")
    return p.stdout


head_files = git("ls-tree", "-r", "--name-only", "HEAD").split()
head_set = set(head_files)


def resolve(path):
    for cand in (path, "internal/" + path):
        if cand in head_set:
            return cand
    hits = [f for f in head_files if f.endswith("/" + path)]
    return hits[0] if len(hits) == 1 else None


blame_cache, func_cache, upstream_cache = {}, {}, {}


def is_upstream(sha):
    # porcelain prints `boundary` only with a commit's first line, so classify by ancestry instead
    if sha not in upstream_cache:
        upstream_cache[sha] = subprocess.run(["git", "merge-base", "--is-ancestor", sha, BASE]).returncode == 0
    return upstream_cache[sha]


def blame(path):
    if path not in blame_cache:
        owners = []
        for line in git("blame", "--porcelain", f"{BASE}..HEAD", "--", path).splitlines():
            m = re.match(r"^([0-9a-f]{40}) \d+ (\d+)", line)
            if m:
                owners.append("v1.0.0" if is_upstream(m.group(1)) else m.group(1))
        blame_cache[path] = owners
    return blame_cache[path]


def func_span(path, n):
    if path not in func_cache:
        func_cache[path] = git("show", f"HEAD:{path}").splitlines()
    lines = func_cache[path]
    start = next((i for i in range(min(n, len(lines)) - 1, -1, -1) if FUNC.match(lines[i])), None)
    if start is None:
        return "-", None
    end = next((i for i in range(start + 1, len(lines)) if lines[i] == "}"), len(lines) - 1)
    if end < n - 1:
        return "-", None
    return FUNC.match(lines[start]).group(1), (start, end)


def numstat(args):
    parts = git(*args).split()
    return f"+{parts[0]}/-{parts[1]}" if len(parts) >= 2 else "0"


def hunk_funcs(diff):
    return {m.group(1) for line in diff.splitlines() if (m := HUNK.match(line))}


keys = set()
for r in csv.DictReader(open(f"{out}/rescore_diff.tsv"), delimiter="\t"):
    if r["changed"] == "replaces":
        keys.add((r["unit"], r["sha"]))
merged = {(r["unit"], r["sha"]): r for r in csv.DictReader(open(f"{out}/merged.tsv"), delimiter="\t")}
keys |= {k for k, r in merged.items() if r["replaces"] == "yes"}
for line in open(f"{out}/d3_manual.jsonl"):
    if line.strip():
        m = json.loads(line)
        if "replaces_lab_approach" in m:
            keys.add((m["unit"], m["sha"]))
units = {p.split("files_")[1][:-4]: set(open(p).read().split()) for p in glob.glob(f"{out}/files_U*.txt")}

with open(f"{out}/d3_sites.tsv", "w") as fh:
    fh.write("kind\tunit\tsha\tsite\tcol5\tcol6\tcol7\n")
    for unit, sha in sorted(keys):
        effect = merged[(unit, sha)]["effect"]
        for m in SITE.finditer(effect):
            path = resolve(m.group(1))
            if path is None:
                fh.write(f"site\t{unit}\t{sha}\t{m.group(0)}\tunresolved\t-\t-\n")
                continue
            owners = blame(path)
            for num in re.findall(r"\d+", m.group(2))[:6]:
                n = int(num)
                if not 1 <= n <= len(owners):
                    fh.write(f"site\t{unit}\t{sha}\t{path}:{n}\tout-of-range\t-\t-\n")
                    continue
                own = owners[n - 1]
                name, span = func_span(path, n)
                lab_in = "-" if span is None else (
                    "yes" if any(o != "v1.0.0" for o in owners[span[0]:span[1] + 1]) else "no")
                fh.write(f"site\t{unit}\t{sha}\t{path}:{n}\t{own[:9]}\t{name}\t{lab_in}\n")
        files = [f for f in git("show", "--no-renames", "--format=", "--name-only", sha).split() if f in units[unit]]
        for f in files:
            up = git("show", "--no-renames", "--format=", "-U0", sha, "--", f)
            lab = git("diff", "--no-renames", "-U0", BASE, "HEAD", "--", f)
            shared = ",".join(sorted(hunk_funcs(up) & hunk_funcs(lab)))
            fh.write(f"file\t{unit}\t{sha}\t{f}\t{numstat(['show', '--no-renames', '--format=', '--numstat', sha, '--', f])}"
                     f"\t{numstat(['diff', '--no-renames', '--numstat', BASE, 'HEAD', '--', f])}\t{shared or '-'}\n")
print(f"keys {len(keys)}; written d3_sites.tsv")
