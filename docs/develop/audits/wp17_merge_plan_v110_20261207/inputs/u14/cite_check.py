#!/usr/bin/env python3
"""Cite check for go_lab_rebase_prompt.md (U14, worklist "Order" item 1).

For every backticked `path:line` cite in the chosen sections whose file changed
after the doc line was written, map the cited lines from the revision that last wrote the doc line
(git blame) to TIP through `git diff -U0` hunks, and report:

  SAME     the line number is unchanged at TIP
  SHIFT    the line moved; the TIP number is given
  TOUCHED  the line, or a line inside the cited range, sits in a changed
           hunk; no mapping, the editor re-reads it
  NOFILE   the file does not exist at the blame revision (cite written elsewhere)
  AMBIG    a basename that matches several files at TIP, and the context pick
           is too short for the cite while another candidate is long enough
  OUTOFRANGE  the cited line is past the end of the file at TIP (any file,
           changed or not): a wrong file or a stale line
  UNRESOLVED  no file at TIP matches the path

Cites pinned to a revision (`<sha>:path:line`) are skipped: they do not move.
A bare `:N` cite inherits the last path cited, or named in backticks, earlier in
the same section.
A basename matching several files resolves to the full path cited most recently
before it (same section first, then the whole doc); the row says "by context".
(sol r1 2026-12-09: the bounds check, L24 in the default sections, and the
changed filter on blame-revision..TIP instead of MERGE..TIP.)

Limit: the blame revision is when the doc line was last written. A cite that was
already stale when its line was written is not caught here (the verifier's
ANCHOR-STALE lists cover that); this script only answers "moved since".

Read-only: runs git in the given tree, writes the report to stdout.
Usage: python3 -B cite_check.py TREE [--tip REV] [--merge REV] [--sections L5,L6,...|all]
"""
import argparse
import re
import subprocess
import sys

DOC = "docs/develop/go_lab_rebase_prompt.md"
# Sections U14-D amends (worklist_u14.md items 1-21, dispositions r1) plus L108.
DEFAULT_SECTIONS = [
    "L5", "L6", "L7", "L13", "L17", "L18", "L19", "L21", "L23", "L24", "L27", "L28",
    "L29", "L30", "L34", "L38", "L39", "L40", "L41", "L47", "L51", "L57", "L58",
    "L64", "L71", "L72", "L73", "L74", "L75", "L76", "L77", "L78", "L79", "L96",
    "L108",
]
EXT = r"(?:go|py|md|ts|tsx|js|mjs|sh|yml|yaml|json|sql|toml)"
SPEC = r"\d+(?:-\d+)?(?:, ?\d+(?:-\d+)?)*"
CITE = re.compile(
    r"^(?:(?P<rev>[0-9a-f]{7,40}):)?(?P<path>[A-Za-z0-9_./-]+\." + EXT + r")?:(?P<spec>" + SPEC + r")$"
)
BARE_PATH = re.compile(r"^[A-Za-z0-9_./-]+\." + EXT + r"$")
BACKTICK = re.compile(r"`([^`]+)`")  # spans may wrap a line inside a paragraph
HEADING = re.compile(r"^## (L\d+)\b")


def git(tree, *args):
    return subprocess.run(["git", "-C", tree, *args], check=True, capture_output=True, text=True).stdout


def parse_spec(spec):
    out = []
    for part in spec.split(","):
        a, _, b = part.strip().partition("-")
        out.append((int(a), int(b) if b else int(a)))
    return out


def hunks(tree, base, tip, path, cache={}):
    key = (base, tip, path)
    if key not in cache:
        diff = git(tree, "diff", "-U0", base, tip, "--", path)
        hs = []
        for m in re.finditer(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", diff, re.M):
            os_, oc = int(m.group(1)), int(m.group(2) or 1)
            ns, nc = int(m.group(3)), int(m.group(4) or 1)
            hs.append((os_, oc, ns, nc))
        cache[key] = hs
    return cache[key]


def map_line(hs, n):
    """Return (status, new_line) for old line n."""
    delta = 0
    for os_, oc, ns, nc in hs:
        if oc == 0:  # pure insertion after old line os_
            if n > os_:
                delta += nc
            continue
        if n < os_:
            break
        if n < os_ + oc:
            return "TOUCHED", None
        delta += nc - oc
    return ("SAME" if delta == 0 else "SHIFT"), n + delta


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("tree")
    ap.add_argument("--tip", default="HEAD")
    ap.add_argument("--merge", default="4d904b8ed")
    ap.add_argument("--sections", default=",".join(DEFAULT_SECTIONS))
    ap.add_argument("--leftovers", action="store_true",
                    help="list cite-shaped text (any extension, backticks or not) the table does not hold")
    a = ap.parse_args()

    tip = git(a.tree, "rev-parse", "--short=9", a.tip).strip()
    changed = set(git(a.tree, "diff", "--name-only", a.merge, tip).split())
    files = git(a.tree, "ls-tree", "-r", "--name-only", tip).split()
    doc = git(a.tree, "show", f"{tip}:{DOC}").splitlines()
    want = None if a.sections == "all" else set(a.sections.split(","))

    blame_rev = {}
    for line in git(a.tree, "blame", "--porcelain", tip, "--", DOC).splitlines():
        m = re.match(r"^([0-9a-f]{40}) \d+ (\d+)", line)
        if m:
            blame_rev[int(m.group(2))] = m.group(1)[:9]

    # Code spans may wrap lines inside a paragraph, so backticks pair per
    # paragraph. tokens: (doc line of the span's start, section, span text).
    tokens, sec, para, paras = [], None, [], []

    def flush():
        text = "\n".join(t for _, t in para)
        starts = [n for n, _ in para]
        offs, o = [], 0
        for _, t in para:
            offs.append(o)
            o += len(t) + 1
        for m in BACKTICK.finditer(text):
            k = max(j for j, off in enumerate(offs) if off <= m.start(1))
            tok = m.group(1)
            if "\n" in tok:  # a wrapped span: join the line break and its indent
                tok = re.sub(r"\n\s*", "", tok)
            tokens.append((starts[k], sec, tok))
        if para:
            paras.append((starts[0], sec, text))
        para.clear()

    for i, text in enumerate(doc, 1):
        h = HEADING.match(text)
        if h or not text.strip():
            flush()
            if h:
                sec = h.group(1)
                tokens.append((i, sec, None))  # section start marker
            continue
        para.append((i, text))
    flush()

    # Full-path cites in doc order: (doc line, section, path). A basename that
    # matches several files resolves to the full path cited most recently before
    # it, in the same section first, then anywhere earlier in the doc.
    full_cites = []
    for i, sec, tok in tokens:
        m = CITE.match(tok.strip()) if tok else None
        if m and m.group("path") and "/" in m.group("path") and m.group("path") in files:
            full_cites.append((i, sec, m.group("path")))

    sizes = {}

    def size(path):
        # Line count of the file at the tip: a cite past the end names another file
        # or a stale line (sol r1 #1).
        if path not in sizes:
            sizes[path] = len(git(a.tree, "show", f"{tip}:{path}").splitlines())
        return sizes[path]

    def resolve(p, line, section, top=0):
        if p in files:
            return p, None, ""
        hits = [f for f in files if f.endswith("/" + p)]
        if len(hits) == 1:
            return hits[0], None, ""
        if not hits:
            return None, "UNRESOLVED", ""
        before = [c for c in full_cites if c[0] <= line and c[2] in hits]
        same = [c for c in before if c[1] == section]
        pick = (same or before)
        if pick:
            # A context pick too short for the cite is not trusted when another
            # candidate holds the line.
            if top > size(pick[-1][2]) and any(top <= size(f) for f in hits):
                return None, "AMBIG", ""
            return pick[-1][2], None, " (by context)"
        if not any(f in changed for f in hits):
            return hits[0], None, " (ambiguous, no candidate changed)"
        return None, "AMBIG", ""

    rows, skipped_pinned, out_of_scope, section = [], 0, 0, None
    last_path, last_err, last_how = None, "UNRESOLVED", ""
    for i, sec, tok in tokens:
        if tok is None:
            section, last_path, last_err, last_how = sec, None, "UNRESOLVED", ""
            continue
        if section is None or (want is not None and section not in want):
            continue
        m = CITE.match(tok.strip())
        if not m:
            if BARE_PATH.match(tok.strip()):  # `path` without a line sets the path for bare `:N`
                last_path, last_err, last_how = resolve(tok.strip(), i, section)
            continue
        if m.group("rev"):
            skipped_pinned += 1
            continue
        ranges = parse_spec(m.group("spec"))
        top = max(hi for _, hi in ranges)
        if m.group("path"):
            path, err, how = resolve(m.group("path"), i, section, top)
            last_path, last_err, last_how = path, err, how
            inherited = False
        else:
            path, err, how = last_path, last_err, last_how
            inherited = True
        if err:
            rows.append((section, i, tok, "-", "-", err, ""))
            continue
        if top > size(path):
            rows.append((section, i, tok, path, "-", "OUTOFRANGE", f"file has {size(path)} lines"))
            continue
        # Changed since the doc line was written (its blame revision), not only
        # since the merge (sol r1 #8).
        base = blame_rev[i]
        try:
            hs = hunks(a.tree, base, tip, path)
            git(a.tree, "cat-file", "-e", f"{base}:{path}")
        except subprocess.CalledProcessError:
            rows.append((section, i, tok, path, base, "NOFILE", ""))
            continue
        if not hs:
            out_of_scope += 1
            continue
        results = []
        worst = "SAME"
        for lo, hi in ranges:
            s1, n1 = map_line(hs, lo)
            s2, n2 = map_line(hs, hi)
            # A hunk strictly inside the range changes its content too.
            inside = any(
                (oc and os_ <= hi and os_ + oc - 1 >= lo) or (not oc and lo <= os_ < hi)
                for os_, oc, _, _ in hs
            )
            if "TOUCHED" in (s1, s2) or inside:
                st = "TOUCHED"
                results.append(f"{lo}-{hi}:?" if lo != hi else f"{lo}:?")
            else:
                st = "SAME" if (n1 == lo and n2 == hi) else "SHIFT"
                results.append(f"{n1}-{n2}" if lo != hi else f"{n1}")
            rank = {"SAME": 0, "SHIFT": 1, "TOUCHED": 2}
            if rank[st] > rank[worst]:
                worst = st
        shown = path + how + (" (inherited)" if inherited else "")
        rows.append((section, i, tok, shown, base, worst, ",".join(results)))

    if a.leftovers:
        # Raw cite-shaped strings per paragraph, minus the backticked tokens the
        # table parsed as cites. What remains was not checked.
        raw = re.compile(r"(?<![A-Za-z0-9_])((?:[0-9a-f]{7,40}:)?[A-Za-z0-9_./-]*:\d+(?:-\d+)?(?:, ?\d+(?:-\d+)?)*)")
        print(f"# Cite-check leftovers: {DOC} at {tip}\n")
        print("| Section | Paragraph line | Text not parsed as a cite |")
        print("|---|---|---|")
        for start, sec_, text in paras:
            if want is not None and sec_ not in want:
                continue
            joined = [re.sub(r"\n\s*", "", t).strip() for t in BACKTICK.findall(text)]
            parsed = [t.replace(" ", "") for t in joined if CITE.match(t)]
            flat = re.sub(r"\n\s*", " ", text)
            for hit in raw.findall(flat):
                hit = hit.replace(" ", "")
                if hit in parsed:
                    parsed.remove(hit)
                else:
                    print(f"| {sec_} | {start} | `{hit}` |")
        return 0

    print(f"# Cite check: {DOC} at {tip}; files changed since each line was written\n")
    print(f"Sections: {a.sections}\n")
    counts = {}
    for r in rows:
        counts[r[5]] = counts.get(r[5], 0) + 1
    print("Counts: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items()))
          + f"; pinned to a revision (skipped) {skipped_pinned}; file unchanged since the line was written {out_of_scope}\n")
    print("| Section | Doc line | Cite | File | Blame rev | Status | At tip |")
    print("|---|---|---|---|---|---|---|")
    order = {"OUTOFRANGE": 0, "TOUCHED": 1, "NOFILE": 2, "AMBIG": 3, "UNRESOLVED": 4, "SHIFT": 5, "SAME": 6}
    for r in sorted(rows, key=lambda r: (order[r[5]], r[1])):
        print("| " + " | ".join([r[0], str(r[1]), f"`{r[2]}`", r[3], r[4], r[5], r[6]]) + " |")
    return 0


if __name__ == "__main__":
    sys.exit(main())
