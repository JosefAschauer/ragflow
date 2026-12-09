"""Mechanical classes for every row of dropped_final.tsv.full.tsv (U3-end plan rev 3, unit A3 step 3).

Classes, first match wins:
  FILE-GONE     the merged tree lacks the file; detail names the tag's status of the path
                (deleted, renamed to <path>, or absent at both: removed by the resolution).
  MOVED         the files whose count rose net of both parents, gain_g = merged_g - max(lab_g, tag_g) > 0,
                cover the drop lab_f - merged_f; detail names them.
  RECORDED      an existing record names the file and quotes the line (first 40 characters).
  TAG-FILE      the merged file is byte-identical to the tag's: the merge took the tag's file whole.
  RESIDUAL      none of the above.
Usage: dropped_join.py <worktree> <full.tsv> <out.tsv> <record.md>...
"""
import csv, os, subprocess, sys
from collections import Counter, defaultdict

wt, full, out, records = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4:]
LAB, TAG = "72032afa8", "43ee1ef65"
MAXB = 4 << 20


def git(*a, text=True):
    return subprocess.run(["/usr/bin/git", "-C", wt, *a], capture_output=True, text=text, check=True).stdout


with open(full, newline="") as fh:
    rows = list(csv.DictReader(fh, delimiter="\t"))
S = {r["line"] for r in rows}


def counts_at(rev):
    """{path: Counter(line in S)} for every blob of rev, via one cat-file batch."""
    entries = [l.split("\t", 1) for l in git("ls-tree", "-r", "-l", rev).split("\n") if l]
    paths = [(meta.split()[2], path) for meta, path in entries
             if meta.split()[1] == "blob" and meta.split()[3] != "-" and int(meta.split()[3]) <= MAXB]
    proc = subprocess.Popen(["/usr/bin/git", "-C", wt, "cat-file", "--batch"], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE)
    data = proc.communicate("".join(f"{sha}\n" for sha, _ in paths).encode())[0]
    result, pos = {}, 0
    for sha, path in paths:
        nl = data.index(b"\n", pos)
        size = int(data[pos:nl].split()[2])
        body = data[nl + 1:nl + 1 + size].decode("utf-8", "replace")
        pos = nl + 1 + size + 1
        c = Counter(l.strip() for l in body.split("\n") if l.strip() in S)
        if c:
            result[path] = c
    return result


def counts_worktree():
    result = {}
    for path in git("ls-files").split("\n"):
        p = os.path.join(wt, path)
        if not path or not os.path.isfile(p) or os.path.islink(p) or os.path.getsize(p) > MAXB:
            continue
        with open(p, errors="replace") as fh:
            c = Counter(l.strip() for l in fh.read().split("\n") if l.strip() in S)
        if c:
            result[path] = c
    return result


lab, tag, merged = counts_at(LAB), counts_at(TAG), counts_worktree()
by_line = defaultdict(set)
for tree in (lab, tag, merged):
    for path, c in tree.items():
        for s in c:
            by_line[s].add(path)

status = {}
for l in git("diff", "--name-status", "-M", LAB, TAG).split("\n"):
    if l:
        parts = l.split("\t")
        status[parts[1]] = (parts[0][0], parts[2] if len(parts) > 2 else "")
tag_paths = set(git("ls-tree", "-r", "--name-only", TAG).split("\n"))

record_text = {}
for r in records:
    with open(r, errors="replace") as fh:
        record_text[r] = fh.read()

same_as_tag = {}


def tag_file(path):
    if path not in same_as_tag:
        try:
            same_as_tag[path] = git("rev-parse", f"{TAG}:{path}").strip() == \
                git("hash-object", os.path.join(wt, path)).strip()
        except subprocess.CalledProcessError:
            same_as_tag[path] = False
    return same_as_tag[path]


out_rows = []
for r in rows:
    f, s = r["file"], r["line"]
    if r["merge_state"] == "FILE-GONE":
        st = status.get(f)
        if st and st[0] == "R":
            detail = f"tag renamed to {st[1]}"
        elif st and st[0] == "D":
            detail = "tag deleted"
        elif f not in tag_paths:
            detail = "absent at the tag: removed by the resolution"
        else:
            detail = "present at the tag"
        out_rows.append((f, r["merge_state"], "", "", s, "FILE-GONE", detail))
        continue
    drop = int(r["lab_count"]) - int(r["merged_count"])
    gains = []
    for g in sorted(by_line[s] - {f}):
        gain = merged.get(g, Counter())[s] - max(lab.get(g, Counter())[s], tag.get(g, Counter())[s])
        if gain > 0:
            gains.append((g, gain))
    if gains and sum(n for _, n in gains) >= drop:
        cls, detail = "MOVED", "; ".join(f"{g} +{n}" for g, n in gains)
    else:
        cites = [os.path.basename(rec) for rec, text in record_text.items() if f in text and s[:40] in text]
        if cites:
            cls, detail = "RECORDED", ", ".join(cites)
        elif tag_file(f):
            cls, detail = "TAG-FILE", "merged file == tag blob"
        else:
            cls, detail = "RESIDUAL", ""
    out_rows.append((f, r["merge_state"], r["lab_count"], r["merged_count"], s, cls, detail))

with open(out, "w", newline="") as fh:
    w = csv.writer(fh, delimiter="\t")
    w.writerow(["file", "merge_state", "lab_count", "merged_count", "line", "class", "detail"])
    w.writerows(out_rows)
tally = Counter((row[5], row[1]) for row in out_rows)
for (cls, state), n in sorted(tally.items()):
    print(f"{cls}\t{state}\t{n}")
print("files by class:", {c: len({row[0] for row in out_rows if row[5] == c}) for c in sorted({row[5] for row in out_rows})})
