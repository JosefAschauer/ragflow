"""Sol r1 F1 acceptance check: resolve every conflict of lab/deepdoc__parser__pdf_parser.py.merged on the lab side,
then assert the invariants R1's pdf_parser re-port must meet.

Usage: python3 -B check_f1_resolution.py <merged_file>
Resolution rule: lab side on every conflict, then drop the fork-placed AST-equal duplicate helpers.
Invariants: the file parses; each helper is defined exactly once in RAGFlowPdfParser; no call or definition of
_insert_word_spaces remains; _chars_text is present (RC-128) and its body equals the lab bytes' (no edit, RC-343).
"""
import ast
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
HELPERS = ["_keeps_text_layer_space", "_wrap_separator", "_has_unspaced_script", "_naive_vertical_merge", "_chars_text",
           "_UNSPACED_SCRIPT_CHAR"]


def member_name(n):
    """Name of a class-body method or single-target class assignment (sol r2 F1: class attributes dedupe too)."""
    if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return n.name
    if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
        return n.targets[0].id
    if isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name):
        return n.target.id
    return None


def resolve_lab_side(text):
    out, state = [], None
    for line in text.splitlines(keepends=True):
        if line.startswith("<<<<<<< "):
            state = "lab"
        elif line.startswith("||||||| ") and state:
            state = "base"
        elif line.startswith("=======") and state:
            state = "fork"
        elif line.startswith(">>>>>>> ") and state:
            state = None
        elif state in (None, "lab"):
            out.append(line)
    return "".join(out)


def drop_equal_duplicates(src):
    """Remove a later RAGFlowPdfParser method or class assignment whose AST equals an earlier one of the same name (the
    fork's clean-merged copy of a helper the lab side already defines). A duplicate that differs is left, so the check
    fails."""
    tree = ast.parse(src)
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "RAGFlowPdfParser")
    seen, drop = {}, []
    for n in cls.body:
        name = member_name(n)
        if name is None:
            continue
        if name in seen and seen[name] == ast.dump(n):
            start = min([n.lineno] + [d.lineno for d in getattr(n, "decorator_list", [])])
            drop.append((start, n.end_lineno))
        seen.setdefault(name, ast.dump(n))
    lines = src.splitlines(keepends=True)
    for start, end in sorted(drop, reverse=True):
        del lines[start - 1:end]
    return "".join(lines), len(drop)


def methods(src):
    tree = ast.parse(src)
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "RAGFlowPdfParser")
    defs = {}
    for n in cls.body:
        name = member_name(n)
        if name is not None:
            defs.setdefault(name, []).append(ast.dump(n))
    # sol r2 F2: every reference shape, attribute or bare name, plus module-level and nested defs.
    refs = [n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)]
    refs += [n.id for n in ast.walk(tree) if isinstance(n, ast.Name)]
    refs += [n.name for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    return defs, refs


def main(merged):
    src, dropped = drop_equal_duplicates(resolve_lab_side(Path(merged).read_text()))
    print(f"AST-equal duplicate helpers dropped: {dropped}")
    defs, calls = methods(src)
    lab_defs, _ = methods((REPO / "vision_sidecar/vendor/deepdoc/parser/pdf_parser.py").read_text())
    ok = True
    for h in HELPERS:
        n = len(defs.get(h, []))
        print(f"{h}: defined {n}x")
        ok &= n == 1
    iws = len(defs.get("_insert_word_spaces", [])) + calls.count("_insert_word_spaces")
    print(f"_insert_word_spaces defs+refs: {iws}")
    ok &= iws == 0
    same = defs.get("_chars_text") == lab_defs.get("_chars_text")
    print(f"_chars_text equals lab bytes (AST): {same}")
    ok &= same
    print("PASS" if ok else "FAIL")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main(sys.argv[1])
