"""Changed fork symbols per moving file, and lab-owned sites that name them.

Usage: python3 -B gen_symbols.py <fork> <out_dir>   (reads files.tsv and audit.json from <out_dir>)
A symbol is a top-level or class-level def/class/assignment whose source text differs between the file's entry commit
(the manifest's) and the audit commit, or that exists on one side only. Lab-owned sites: every non-vendored file under
vision_sidecar/ (canonical_*, harness/, tests, testdata), internal/ and cmd/ that names the bare symbol as a word,
string or attribute. Output: symbols.tsv (path, symbol, kind) and lab_sites.tsv (path, symbol, site).
"""
import ast
import json
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
SCAN = ["vision_sidecar", "internal", "cmd"]


def git(fork, *args):
    r = subprocess.run(["git", "-C", fork, *args], capture_output=True)
    return r.stdout if r.returncode == 0 else None


def symbols(src):
    out = {}
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return None
    lines = src.splitlines()

    def seg(node):
        return "\n".join(lines[node.lineno - 1:node.end_lineno])

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            out[node.name] = seg(node)
            if isinstance(node, ast.ClassDef):
                for sub in node.body:
                    if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        out[node.name + "." + sub.name] = seg(sub)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for t in targets:
                if isinstance(t, ast.Name):
                    out[t.id] = seg(node)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            out.setdefault("<imports>", "")
            out["<imports>"] += seg(node) + "\n"
    return out


def lab_files():
    files = []
    for top in SCAN:
        for p in (REPO / top).rglob("*"):
            if not p.is_file() or "vision_sidecar/vendor/" in p.as_posix() or p.suffix not in (".py", ".go", ".json", ".sh"):
                continue
            files.append(p)
    return files


def main(fork, out):
    out = Path(out)
    head = json.loads((out / "audit.json").read_text())["commit"]
    manifest = json.loads((REPO / "vision_sidecar/manifest.json").read_text())
    rows = [l.split("\t") for l in (out / "files.tsv").read_text().splitlines()[1:]]
    changed = []
    for path, state, *_ in rows:
        if not path.endswith(".py") or path.startswith("test/") or "/test_" in path:
            continue
        base = manifest["files"][path]["commit"] if path in manifest["files"] else None
        old = git(fork, "show", f"{base}:{path}") if base else b""
        new = git(fork, "show", f"{head}:{path}")
        a, b = symbols((old or b"").decode()), symbols(new.decode())
        if a is None or b is None:
            changed.append((path, "<unparsed>", "unparsed"))
            continue
        for name in sorted(set(a) | set(b)):
            if name == "<imports>":
                if a.get(name) != b.get(name):
                    changed.append((path, name, "changed"))
                continue
            kind = "added" if name not in a else "removed" if name not in b else "changed" if a[name] != b[name] else None
            if kind:
                changed.append((path, name, kind))
    with open(out / "symbols.tsv", "w") as fh:
        fh.write("path\tsymbol\tkind\n")
        for r in changed:
            fh.write("\t".join(r) + "\n")
    texts = {p: p.read_text(errors="replace") for p in lab_files()}
    with open(out / "lab_sites.tsv", "w") as fh:
        fh.write("vendored_path\tsymbol\tkind\tlab_site\n")
        for path, name, kind in changed:
            if name.startswith("<"):
                continue
            leaf = name.split(".")[-1]
            if leaf.startswith("__") or len(leaf) < 4:
                continue
            word = re.compile(r"(?<![A-Za-z0-9_])" + re.escape(leaf) + r"(?![A-Za-z0-9_])")
            for p, text in texts.items():
                for i, line in enumerate(text.splitlines(), 1):
                    if word.search(line):
                        fh.write("\t".join([path, name, kind, "%s:%d" % (p.relative_to(REPO).as_posix(), i)]) + "\n")


if __name__ == "__main__":
    main(*sys.argv[1:3])
