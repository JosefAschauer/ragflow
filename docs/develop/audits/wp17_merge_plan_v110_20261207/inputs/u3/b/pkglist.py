#!/usr/bin/env python3
"""B4 package list: dirs at tree T with >=1 _test.go whose //go:build line is absent or true
under TAGS, minus test/api. Reads blobs from git (tree T), not the worktree."""
import re, subprocess, sys
T = sys.argv[1]
WT = "/home/jo/rf/ragflow_go-wp17"
TAGS = {"integration", "cgo", "static", "linux", "amd64", "unix", "gc"}
def git(*a):
    return subprocess.run(["git", "-C", WT, *a], check=True, capture_output=True, text=True).stdout
files = [l.split("\t", 1)[1] for l in git("ls-tree", "-r", T).splitlines()
         if l.split("\t", 1)[1].endswith("_test.go")]
def ev(expr):
    toks = re.findall(r"&&|\|\||!|\(|\)|[A-Za-z0-9_.]+", expr)
    py = []
    for t in toks:
        py.append({"&&": " and ", "||": " or ", "!": " not ", "(": "(", ")": ")"}.get(t, str(t in TAGS or re.fullmatch(r"go1\.\d+", t) is not None)))
    return eval("".join(py), {"__builtins__": {}})
# filename GOOS/GOARCH suffix constraints
OS = {"linux"}; ARCH = {"amd64"}
KNOWN_OS = {"aix","android","darwin","dragonfly","freebsd","illumos","ios","js","linux","netbsd","openbsd","plan9","solaris","wasip1","windows"}
KNOWN_ARCH = {"386","amd64","arm","arm64","loong64","mips","mipsle","mips64","mips64le","ppc64","ppc64le","riscv64","s390x","wasm"}
def name_ok(f):
    parts = f.rsplit("/", 1)[-1][:-len("_test.go")].split("_")
    if len(parts) >= 2 and parts[-1] in KNOWN_ARCH:
        if parts[-1] not in ARCH: return False
        if parts[-2] in KNOWN_OS and parts[-2] not in OS: return False
    elif parts[-1] in KNOWN_OS and parts[-1] not in OS: return False
    return True
keep = {}
for f in files:
    d = f.rsplit("/", 1)[0] if "/" in f else "."
    src = git("cat-file", "-p", f"{T}:{f}")
    expr = None
    for line in src.splitlines():
        s = line.strip()
        if s.startswith("package "): break
        m = re.match(r"//go:build\s+(.*)", s)
        if m: expr = m.group(1); break
    ok = name_ok(f) and (expr is None or ev(expr))
    keep.setdefault(d, []).append((f, expr, ok))
out = sorted(d for d, fs in keep.items() if any(ok for _, _, ok in fs) and d != "test/api" and not d.startswith("test/api/"))
dropped = sorted(d for d in keep if d not in out)
for d in dropped:
    print("DROP", d, sorted({e for _, e, _ in keep[d]}, key=str), file=sys.stderr)
print("\n".join("./" + d for d in out))
