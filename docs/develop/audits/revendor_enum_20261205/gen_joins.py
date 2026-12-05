"""Joins over files.tsv / commits.tsv and the register (all in code, no judgment).

Usage: python3 -B gen_joins.py <out_dir>
Outputs in <out_dir>:
  components.tsv      connected components of the commit-file graph (union-find)
  split_held.txt      moving files whose history includes RC-267 step 4 (6a21c9db9) or RC-357 (59f92c557)
  split_r1.txt        the other moving files (lab "unported" excluded): the rejected "everything not held" set
  split_commits.tsv   commits with files on both sides of split_r1min.txt (+ the RC-410 carry files) vs the rest
  triggers.tsv        register C-list lines (between the "C, each with" and "D," markers) naming a re-vendor or a moving file
  triggers_bodies.tsv entry-body "Trigger" lines naming an R1 file, RC-389/410/417, 43ec98994, 5166002f3,
                      P-PARSERS, table rotation or a re-vendor
"""
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
REGISTER = REPO / "docs/develop/production_bug_register.md"
HOLD = {"6a21c9db9", "59f92c557"}
R1_CARRY = ["rag/svr/task_executor.py", "rag/utils/vision_rag.py", "test/unit_test/rag/svr/test_rc410_chunk_order.py"]
R1_EXPECTED = ["rag/utils/page_orientation.py", "deepdoc/parser/landscape.py"]


def tsv(path):
    return [l.split("\t") for l in path.read_text().splitlines()[1:]]


def main(out):
    out = Path(out)
    files = tsv(out / "files.tsv")
    commits = tsv(out / "commits.tsv")
    cf = {c[0]: c[4].split() for c in commits}
    ids = {c[0]: c[1] for c in commits}
    parent = {}

    def find(x):
        while parent.setdefault(x, x) != x:
            x = parent[x]
        return x

    for c, fs in cf.items():
        for f in fs:
            parent[find("f:" + f)] = find("c:" + c)
    comps = {}
    for c in cf:
        comps.setdefault(find("c:" + c), []).append(c)
    with open(out / "components.tsv", "w") as fh:
        fh.write("n_commits\tn_files\tcommits\tfiles\n")
        for cs in sorted(comps.values(), key=len, reverse=True):
            fs = sorted({f for c in cs for f in cf[c]})
            fh.write(f"{len(cs)}\t{len(fs)}\t{' '.join(f'{c}({ids[c]})' for c in cs)}\t{' '.join(fs)}\n")

    held, r1 = [], []
    for path, state, _base, cs, *_ in files:
        if state == "lab:unported":
            continue
        (held if HOLD & set(cs.split()) else r1).append(path)
    (out / "split_held.txt").write_text("\n".join(held) + "\n")
    (out / "split_r1.txt").write_text("\n".join(r1) + "\n")

    r1min = set((out / "split_r1min.txt").read_text().split()) | set(R1_CARRY)
    with open(out / "split_commits.tsv", "w") as fh:
        fh.write("commit\tids\tr1_files\tother_files\n")
        for c, fs in cf.items():
            a = [f for f in fs if f in r1min]
            b = [f for f in fs if f not in r1min]
            if a and b:
                fh.write(f"{c}\t{ids[c]}\t{' '.join(a)}\t{' '.join(b)}\n")

    lines = REGISTER.read_text().splitlines()
    moving = [f[0] for f in files]
    by_base = {}
    for p in moving:
        by_base.setdefault(p.rsplit("/", 1)[-1], []).append(p)
    items, cur = [], None
    c_start = next(i for i, l in enumerate(lines) if l.startswith("- **C, each with its re-check trigger"))
    c_end = next(i for i, l in enumerate(lines) if i > c_start and l.startswith("- **D,"))
    for i in range(c_start + 1, c_end):
        l = lines[i]
        m = re.match(r"\s*- (RC-\d+|CAND-\d+|[A-Z][\w-]+):", l)
        if m:
            cur = [i + 1, m.group(1), l.strip()]
            items.append(cur)
        elif cur and l.startswith("    "):
            cur[2] += " " + l.strip()
    with open(out / "triggers.tsv", "w") as fh:
        fh.write("register_line\tid\tnames_revendor\tmoving_files_named\ttrigger\n")
        for ln, id_, t in items:
            named = set()
            for b, ps in by_base.items():
                stem = b[:-3] if b.endswith(".py") else b
                if re.search(r"(?<![\w/])" + re.escape(b) + r"\b", t) or re.search(r"(?<![\w/])" + re.escape(stem) + r"\.py", t):
                    named.update(ps)
            named.update(p for p in moving if p in t)
            rv = bool(re.search(r"re-?vendor", t, re.I))
            if rv or named:
                fh.write(f"{ln}\t{id_}\t{rv}\t{' '.join(sorted(named))}\t{t}\n")

    toks = {p.rsplit("/", 1)[-1] for p in r1min | set(R1_EXPECTED)}
    toks |= {"RC-389", "RC-417", "RC-410", "43ec98994", "5166002f3", "P-PARSERS", "table-rotation", "re-vendor", "revendor"}
    rows, cur = [], None
    for i, l in enumerate(lines[330:], 331):
        m = re.match(r"- \*\*(RC-\d+)", l)
        if m:
            cur = m.group(1)
        if re.search(r"[Tt]rigger", l):
            t = " ".join([l] + [lines[j - 1].strip() for j in range(i + 1, min(i + 3, len(lines) + 1))])
            hit = sorted(x for x in toks if x in t)
            if hit:
                rows.append(f"{i}\t{cur}\t{','.join(hit)}\t{l.strip()[:200]}")
    (out / "triggers_bodies.tsv").write_text("line\tentry\tmatched\ttext\n" + "\n".join(rows) + "\n")
    print(f"components {len(comps)}; held {len(held)}; r1 {len(r1)}; split commits written; "
          f"triggers {len(items)} C items; bodies {len(rows)}")


if __name__ == "__main__":
    main(sys.argv[1])
