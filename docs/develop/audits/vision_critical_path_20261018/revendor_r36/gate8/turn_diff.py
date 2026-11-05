"""r36 gate 8: per-turn first differing worker log line, worktree vs main (r35 method).
Turns are split at the fork's per-turn "Follow-up plan:" line, in run order (the summary's turn order). Timestamps,
progress bars and timing-only lines are dropped before the comparison.
Usage: python3 -B turn_diff.py <wt worker_stderr> <main worker_stderr> <wt step0_summary>"""
import re
import sys

STAMP = re.compile(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d,\d+ ")
NOISE = re.compile(r"Batches:|Loading weights:|it/s\]|elapsed|took \d|seconds|[0-9.]+ ?ms\b|in [0-9.]+s\b")


def turns(path):
    out, cur = [], None
    for raw in open(path, errors="replace"):
        line = STAMP.sub("", raw.rstrip("\n"))
        if "Follow-up plan:" in line:
            cur = []
            out.append(cur)
        if cur is None or NOISE.search(line):
            continue
        cur.append(line)
    return out


labels = [line.split("|")[1].strip() for line in open(sys.argv[3])
          if re.match(r"^\| [a-z_]+(#non_stream)? \| (PASS|FAIL)", line)]
wt, main = turns(sys.argv[1]), turns(sys.argv[2])
print("turn segments: wt %d, main %d, summary rows %d" % (len(wt), len(main), len(labels)))
for i, label in enumerate(labels):
    a = wt[i] if i < len(wt) else []
    b = main[i] if i < len(main) else []
    first = next((k for k in range(min(len(a), len(b))) if a[k] != b[k]), None)
    if first is None and len(a) == len(b):
        print("%-30s identical (%d lines)" % (label, len(a)))
        continue
    if first is None:
        first = min(len(a), len(b))
    print("%-30s first difference at line %d of %d/%d" % (label, first + 1, len(a), len(b)))
    print("   wt:   %s" % (a[first][:300] if first < len(a) else "<end>"))
    print("   main: %s" % (b[first][:300] if first < len(b) else "<end>"))
