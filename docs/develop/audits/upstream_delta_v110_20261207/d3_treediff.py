"""Tree-level difference for capabilities that leave CE outside the R-del key set (07zzzzz Next 1).

Finds what is present at v1.0.0 (db1cd5929) and at lab HEAD but absent from the tag (43ee1ef65), over non-test,
non-stub Go files. Four surfaces:
  func   top-level function or method, key (receiver type, name), compared over the whole tree;
  decl   top-level const/var/type name, key (package dir, name); the dir follows renames (see below);
  route  router call `.<METHOD>("path"`, key (file, method, path);
  lit    string literal in a case label, or a list element or map key inside `{...}`, key (file, literal).
File keys follow renames: `git diff -M --name-status` maps each v1.0.0 path to its tag path and its HEAD path. A
decl's package dir follows its file's rename. Stub test: a `//go:build` line with `!ee` above the package clause
(the same test as d3_rdel_dellines.py), applied in all three trees. Test files: `_test.go`, or a path under
`testutil/` or `testdata/`.

Columns: kind, key, v100 path, tag path (after renames), whether the token still occurs anywhere in the tag's
non-test non-stub Go (a triage column, never a filter), the shas from `git log -S<token> db1cd5929..43ee1ef65` on the
v1.0.0 and tag paths, and whether one of those shas is in the R-del key set (rdel_classes.tsv).

Limits: non-Go files (templates, yaml, json pipelines, web) are outside the scan. Literals outside case labels and
`{...}` lists (call arguments, `==` comparisons) are outside it.

Usage (from the repository root): python3 -B <out_dir>/d3_treediff.py <out_dir>
Writes <out_dir>/d3_treediff.tsv and prints the HEAD sha and the counts.
"""
import collections
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from map_units import packages_of, unit_of  # noqa: E402

V100, TAG = "db1cd5929", "43ee1ef65"
GIT = "/usr/bin/git"


def git(*a):
    return subprocess.run([GIT, *a], check=True, capture_output=True, text=True).stdout


def is_test(p):
    return p.endswith("_test.go") or "/testutil/" in p or "/testdata/" in p


def read_tree(rev):
    paths = [p for p in git("ls-tree", "-r", "--name-only", rev).splitlines() if p.endswith(".go") and not is_test(p)]
    req = "".join(f"{rev}:{p}\n" for p in paths).encode()
    raw = subprocess.run([GIT, "cat-file", "--batch"], input=req, check=True, capture_output=True).stdout
    out, i = {}, 0
    for p in paths:
        nl = raw.index(b"\n", i)
        size = int(raw[i:nl].split()[2])
        out[p] = raw[nl + 1:nl + 1 + size].decode("utf-8", "replace")
        i = nl + 1 + size + 1
    return {p: s for p, s in out.items() if not is_stub(s)}


class Blobs:
    """One `git cat-file --batch` process; get() returns None for a missing path."""

    def __init__(self):
        self.p = subprocess.Popen([GIT, "cat-file", "--batch"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.cache = {}

    def get(self, rev, path):
        k = (rev, path)
        if k not in self.cache:
            self.p.stdin.write(f"{rev}:{path}\n".encode())
            self.p.stdin.flush()
            hdr = self.p.stdout.readline().split()
            if hdr[-1] == b"missing":
                self.cache[k] = None
            else:
                data = self.p.stdout.read(int(hdr[2]))
                self.p.stdout.read(1)
                self.cache[k] = data.decode("utf-8", "replace")
        return self.cache[k]


def is_stub(src):
    for l in src.splitlines():
        if l.startswith("//go:build"):
            return "!ee" in l
        if l.startswith("package "):
            return False
    return False


TOK = re.compile(r'//[^\n]*|/\*.*?\*/|`[^`]*`|"(?:[^"\\\n]|\\.)*"|\'(?:[^\'\\\n]|\\.)*\'|[A-Za-z_][A-Za-z0-9_]*|\S', re.S)


def tokens(src):
    for m in TOK.finditer(src):
        t = m.group(0)
        if t.startswith("//") or t.startswith("/*"):
            continue
        yield t, m.start() == 0 or src[m.start() - 1] == "\n"


def extract(src):
    """Returns (funcs, decls, routes, lits) for one file."""
    pairs = list(tokens(src))
    toks = [t for t, _ in pairs]
    bol = [b for _, b in pairs]  # token starts its line: a top-level declaration keyword, not `type T func(...)`
    funcs, decls, routes, lits = set(), set(), set(), set()
    stack = []  # open brackets
    in_case = False
    i = 0
    n = len(toks)
    while i < n:
        t = toks[i]
        depth0 = not stack
        if depth0 and bol[i] and t == "func":
            j = i + 1
            recv = ""
            if j < n and toks[j] == "(":
                k, d = j, 0
                while k < n:
                    d += toks[k] == "("
                    d -= toks[k] == ")"
                    if d == 0:
                        break
                    k += 1
                # `(d *T)`, `(T)`, `(d T[K])`: the type is the identifier after the optional receiver name.
                names = [x for x in toks[j + 1:k] if re.match(r"[A-Za-z_]", x)]
                recv = names[1] if len(names) >= 2 and toks[j + 2] not in ("[", ")") else (names[0] if names else "")
                j = k + 1
            if j < n and re.match(r"[A-Za-z_]", toks[j]):
                funcs.add((recv, toks[j]))
        elif depth0 and bol[i] and t in ("const", "var", "type") and i + 1 < n and re.match(r"[A-Za-z_]", toks[i + 1]):
            decls.add(toks[i + 1])  # single spec; parenthesised blocks are read by block_decls
        if t in "([{":
            stack.append(t)
        elif t in ")]}":
            if stack:
                stack.pop()
        elif t == "case":
            in_case = True
        elif t == ":" and in_case:
            in_case = False
        elif t[0] in '"`' and t[0] != "'":
            lit = t[1:-1]
            if in_case:
                lits.add(lit)
            elif stack and stack[-1] == "{" and i > 0 and toks[i - 1] in ("{", ",") and i + 1 < n and toks[i + 1] in (",", "}", ":"):
                lits.add(lit)
            m_route = i >= 3 and toks[i - 1] == "(" and toks[i - 3] == "." and toks[i - 2] in (
                "GET", "POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS", "Any", "Handle")
            if m_route:
                routes.add((toks[i - 2], lit))
        i += 1
    decls |= block_decls(src)
    return funcs, decls, routes, lits


BLOCK = re.compile(r"^(?:const|var|type) \($(.*?)^\)", re.M | re.S)


def block_decls(src):
    out = set()
    for m in BLOCK.finditer(src):
        for l in m.group(1).splitlines():
            mm = re.match(r"\t([A-Za-z_][A-Za-z0-9_]*)\b", l)
            if mm:
                out.add(mm.group(1))
            for extra in re.findall(r",\s*([A-Za-z_][A-Za-z0-9_]*)", l.split("=")[0]) if mm else []:
                out.add(extra)
    return out


def renames(a, b):
    out = {}
    for l in git("diff", "-M", "--name-status", "--diff-filter=R", a, b, "--", "*.go").splitlines():
        _, old, new = l.split("\t")
        out[old] = new
    return out


def load_keys(out_dir):
    keys = set()
    with open(os.path.join(out_dir, "rdel_classes.tsv")) as f:
        next(f)
        for l in f:
            keys.add(l.split("\t")[1])
    return keys


def main():
    out_dir = sys.argv[1]
    head = git("rev-parse", "--short=9", "HEAD").strip()
    trees = {r: read_tree(r) for r in (V100, head, TAG)}
    ex = {r: {p: extract(s) for p, s in t.items()} for r, t in trees.items()}
    ren_t, ren_h = renames(V100, TAG), renames(V100, head)
    rdel = load_keys(out_dir)

    def gfuncs(r):
        d = collections.defaultdict(set)
        for p, (f, _, _, _) in ex[r].items():
            for k in f:
                d[k].add(p)
        return d

    def gdecls(r):
        d = collections.defaultdict(set)
        for p, (_, dc, _, _) in ex[r].items():
            for k in dc:
                d[(os.path.dirname(p), k)].add(p)
        return d

    fv, fh, ft = gfuncs(V100), gfuncs(head), gfuncs(TAG)
    dv, dh, dt = gdecls(V100), gdecls(head), gdecls(TAG)
    tag_text = "\n".join(trees[TAG].values())
    rows = []
    for k, ps in fv.items():
        if k in fh and k not in ft:
            p = sorted(ps)[0]
            rows.append(("func", f"{k[0]}.{k[1]}" if k[0] else k[1], p, ren_t.get(p, p), k[1], k))
    for (dirv, name), ps in dv.items():
        p = sorted(ps)[0]
        dir_h, dir_t = os.path.dirname(ren_h.get(p, p)), os.path.dirname(ren_t.get(p, p))
        if (dir_h, name) in dh and (dir_t, name) not in dt and (dirv, name) not in dt:
            rows.append(("decl", f"{dirv}.{name}", p, ren_t.get(p, p), name, name))
    for p, (_, _, rv, lv) in ex[V100].items():
        ph, pt = ren_h.get(p, p), ren_t.get(p, p)
        _, _, rh, lh = ex[head].get(ph, (set(), set(), set(), set()))
        _, _, rt, lt = ex[TAG].get(pt, (set(), set(), set(), set()))
        for r in sorted((rv & rh) - rt):
            rows.append(("route", f"{r[0]} {r[1]}", p, pt, r[1], r))
        for s in sorted((lv & lh) - lt):
            if s.strip():
                rows.append(("lit", s, p, pt, s, s))
    blobs = Blobs()

    def present(rev, path, kind, item):
        src = blobs.get(rev, path)
        if src is None or is_stub(src):
            return False
        f, dc, r, lt = extract(src)
        return item in {"func": f, "decl": dc, "route": r, "lit": lt}[kind]

    out = []
    for kind, key, pv, pt, token, item in sorted(rows):
        paths = [pv] + ([pt] if pt != pv else [])
        shas = git("log", "--format=%h", "--abbrev=9", f"-S{token}", f"{V100}..{TAG}", "--", *paths).split()
        # Remover: the newest pickaxe sha whose parent carries the item in one of the paths and which carries it in
        # none. "-" when no pickaxe sha flips it (a move-only removal is then read by hand).
        def flips(s):
            return any(present(f"{s}^", p, kind, item) for p in paths) and not any(present(s, p, kind, item) for p in paths)

        remover = next((s for s in shas if flips(s)), None)
        if remover is None:
            # The token survives in the file in another context (comment, call): walk every commit on the paths.
            path_shas = git("log", "--format=%h", "--abbrev=9", f"{V100}..{TAG}", "--", *paths).split()
            remover = next((s for s in path_shas if flips(s)), "-")
        elsewhere = "yes" if (re.search(r"\b" + re.escape(token) + r"\b", tag_text) if re.match(r"\w+$", token)
                              else token in tag_text) else "no"
        ph = ren_h.get(pv, pv)
        out.append([kind, key.replace("\t", "\\t").replace("\n", "\\n"), pv, pt, elsewhere, ",".join(shas) or "-",
                    remover, "yes" if remover in rdel else "no", ",".join(packages_of(ph)) or "-", unit_of(ph)])
    with open(os.path.join(out_dir, "d3_treediff.tsv"), "w") as f:
        f.write("kind\tkey\tv100_path\ttag_path\tin_tag_elsewhere\tpickaxe_shas\tremover\tremover_in_rdel\t"
                "head_packages\thead_unit\n")
        for r in out:
            f.write("\t".join(r) + "\n")
    c = collections.Counter(r[0] for r in out)
    print(f"HEAD={head} hits={len(out)} " + " ".join(f"{k}={v}" for k, v in sorted(c.items())))


if __name__ == "__main__":
    main()
