#!/usr/bin/env python3
"""Route-around result 3 (07y item 0): per-function hit counts at HEAD and at the tag.

Usage: python3 -B d3_routearound3.py <family> > d3_routearound3_<family>.tsv
  family l30: raw engine-search sites outside internal/service/nlp and internal/engine
  family l87: dialog/search row writers and kb_ids/search_config assignments

Columns: status, file, function, tag hits, HEAD hits, base (v1.0.0 db1cd5929) hits, tag lines.
  A NEW function with base hits is v1.0.0 code the lab removed or moved, not an in-range addition.
  status NEW: the function has no hit at HEAD (by file name and function name);
  status CHANGED: same function, different hit count;
  status same: same function, same count (shape changes inside are not seen).
The match is a regex over source lines: a call spelled outside it is not seen.
"""
import re
import subprocess
import sys
from collections import defaultdict

TAG = "43ee1ef65"
BASE = "db1cd5929"
PATTERNS = {
    "l30": (
        r"(types|enginetypes|engineTypes)\.SearchRequest\{|engine\.WalkRows\(|engine\.VisitChunkGroups\("
        r"|\.Search\((ctx|ectx|searchCtx|batchCtx|groupCtx|walkCtx|readCtx|reqCtx|c\.Request)",
        ["internal/**.go", ":!*_test.go", ":!internal/engine/**", ":!internal/service/nlp/**"],
    ),
    "l87": (
        r"([Cc]hat|[Dd]ialog|[Ss]earch)(DAO|Dao|dao)(\(\))?\.(Create|UpdateByID|UpdateManyByID)\("
        r"|Model\(&entity\.(Chat|Search)\{\}\)|Table\(\"(dialog|search)\"\)|entity\.(Chat|Search)\{"
        r"|\"(kb_ids|dataset_ids|search_config)\"\s*:|\[\"(kb_ids|dataset_ids|search_config)\"\]\s*="
        r"|KBIDs\s*[:=]|SearchConfig\s*[:=]|DatasetIDs\s*[:=]",
        ["internal/**.go", ":!*_test.go"],
    ),
}
ROOT = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True,
                      check=True).stdout.strip()
FUNC = re.compile(r"func (\((\w+ )?\*?(\w+)\) )?(\w+)")


def sites(ref, pattern, paths):
    out = subprocess.run(["git", "grep", "-n", "-E", pattern, ref, "--", *paths],
                         capture_output=True, text=True, check=False, cwd=ROOT).stdout
    hits, cache = defaultdict(list), {}
    for line in out.splitlines():
        _, path, num, _ = line.split(":", 3)
        if path not in cache:
            cache[path] = subprocess.run(["git", "show", f"{ref}:{path}"], capture_output=True,
                                         text=True, check=True, cwd=ROOT).stdout.splitlines()
        fn = "(top)"
        for i in range(int(num) - 1, -1, -1):
            m = FUNC.match(cache[path][i])
            if m:
                fn = (f"({m.group(3)})" if m.group(3) else "") + m.group(4)
                break
        hits[(path.rsplit("/", 1)[-1], fn)].append(f"{path}:{num}")
    return hits


def main():
    pattern, paths = PATTERNS[sys.argv[1]]
    tag, head, base = sites(TAG, pattern, paths), sites("HEAD", pattern, paths), sites(BASE, pattern, paths)
    print("status\tfile\tfunction\ttag_hits\thead_hits\tbase_hits\ttag_lines")
    for key in sorted(tag):
        n_tag, n_head = len(tag[key]), len(head.get(key, []))
        status = "NEW" if n_head == 0 else ("CHANGED" if n_tag != n_head else "same")
        print(f"{status}\t{key[0]}\t{key[1]}\t{n_tag}\t{n_head}\t{len(base.get(key, []))}\t{' '.join(tag[key])}")


if __name__ == "__main__":
    main()
