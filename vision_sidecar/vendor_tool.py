"""Offline, tracked-source-only vendoring. Never imports the fork."""
import argparse
import ast
import hashlib
import json
from pathlib import Path, PurePosixPath
import subprocess
import urllib.parse

BASE = Path(__file__).resolve().parent
ROOTS = ("api", "rag", "deepdoc", "common", "agent", "memory", "admin")
TEST_ROOTS = tuple("test/unit_test/" + p for p in (*ROOTS, "wiring"))
EXACT = {"LICENSE", "pyproject.toml", "uv.lock", "conf/llm_factories.json",
         "rag/res/ner.json", "rag/res/synonym.json", "test/__init__.py",
         "test/unit_test/__init__.py", "test/unit_test/conftest.py", "test/conftest.py",
         "scripts/corpus_gap_probe.py", "scripts/migrate_text_sparse_space.py",
         "scripts/migrate_qdrant_text_lexical.py"}
FORBIDDEN = {".git", ".venv", "__pycache__", ".env", "logs", "credentials",
             "secrets", "node_modules"}


def safe_name(name):
    path = PurePosixPath(name)
    if path.is_absolute() or ".." in path.parts:
        raise ValueError("Unsafe vendor path: " + name)
    if any(p in FORBIDDEN for p in path.parts):
        return False
    # Standalone sandbox service has its own top-level api/core package namespace.
    if name.startswith("agent/sandbox/executor_manager/") or name.startswith("agent/sandbox/tests/"):
        return False
    if name in EXACT:
        return True
    if path.suffix == ".py" and (path.parts[0] in ROOTS or any(
            name.startswith(p + "/") for p in TEST_ROOTS)):
        return True
    return (name.startswith("rag/prompts/") and path.suffix in {".md", ".jinja", ".jinja2"}
            or name.startswith("rag/res/symbol_maps/") and path.suffix == ".json")


def regular(root, name):
    if not safe_name(name):
        raise ValueError("Not allowlisted: " + name)
    root = root.resolve()
    path = root / name
    current = path
    while current != root:
        if current.is_symlink():
            raise ValueError("Links forbidden: " + name)
        current = current.parent
    if not path.is_file() or not path.resolve().is_relative_to(root):
        raise ValueError("Missing/escaping regular file: " + name)
    return path


def sha(blob):
    return hashlib.sha256(blob).hexdigest()


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args])


def review_metadata(name, blob):
    # These are public dependency/catalog data, not mounted service config.
    if name in {"pyproject.toml", "uv.lock"}:
        import re
        for url in re.findall(r'https?://[^\s"\]]+', blob.decode()):
            parsed = urllib.parse.urlsplit(url)
            # uv records a public Git revision as ?rev=main#<40-hex-commit>.
            public_revision = (parsed.hostname == "github.com" and
                               parsed.query in {"", "rev=main"} and
                               (not parsed.fragment or re.fullmatch(r"[0-9a-f]{40}", parsed.fragment)))
            if parsed.username or parsed.password or ((parsed.query or parsed.fragment) and not public_revision):
                raise ValueError("Unreviewed dependency URL in " + name)
        if "file://" in blob.decode() or "/home/" in blob.decode():
            raise ValueError("Local dependency path in " + name)
    if name == "conf/llm_factories.json":
        def walk(value):
            if isinstance(value, dict):
                for key, child in value.items():
                    if any(s in key.lower() for s in ("password", "secret", "api_key", "credential", "access_token")) and child:
                        raise ValueError("Unreviewed sensitive catalog field")
                    walk(child)
            elif isinstance(value, list):
                for child in value:
                    walk(child)
        walk(json.loads(blob))


def dependencies(root, names):
    modules = {n[:-3].replace("/", ".").removesuffix(".__init__") for n in names if n.endswith(".py")}
    top = set(ROOTS) | {"scripts"}
    missing, external, dynamic = set(), set(), set()
    for name in names:
        if not name.endswith(".py"):
            continue
        tree = ast.parse(regular(root, name).read_bytes(), filename=name)
        package = name[:-3].replace("/", ".").split(".")
        if package[-1] == "__init__":
            package = package[:-1]
        else:
            package = package[:-1]
        for node in ast.walk(tree):
            imports = []
            if isinstance(node, ast.Import):
                imports = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                prefix = ".".join(package[:len(package) - node.level + 1]) if node.level else ""
                module = ".".join(x for x in (prefix, node.module) if x)
                imports = [module] if module else []
            elif isinstance(node, ast.Call) and ((isinstance(node.func, ast.Attribute) and node.func.attr == "import_module") or (isinstance(node.func, ast.Name) and node.func.id == "__import__")):
                dynamic.add(name)
            for module in imports:
                if module.split(".")[0] in top:
                    if module not in modules and not any(m.startswith(module + ".") for m in modules):
                        missing.add(name + ": " + module)
                elif module:
                    external.add(module.split(".")[0])
    return {"missing_local_imports": sorted(missing), "external_import_roots": sorted(external),
            "dynamic_import_files": sorted(dynamic), "scope": "AST static imports; dynamic imports and runtime resources need execution"}


def audit(source):
    tracked = git(source, "ls-files", "-z").decode().split("\0")
    names = sorted(n for n in tracked if n and safe_name(n))
    dirty = set(git(source, "diff", "HEAD", "--name-only", "-z").decode().split("\0"))
    files = {}
    for name in names:
        blob = regular(source, name).read_bytes()
        review_metadata(name, blob)
        files[name] = {"sha256": sha(blob), "bytes": len(blob), "dirty": name in dirty}
    deps = dependencies(source, names)
    return {"format": 1, "source_head": git(source, "rev-parse", "HEAD").decode().strip(),
            "files": files, "dependencies": deps,
            "excluded": "All untracked files; configs except reviewed llm_factories; credentials/environment; logs/data; models/native/generated assets; links",
            "runtime_resources": ["DeepDOC models", "tokenizer dictionaries/BPE", "NLTK data", "native renderers", "installed third-party dependencies"]}


def verify(root, manifest):
    if root.is_symlink():
        raise ValueError("Vendor root must not be a link")
    names = set(manifest["files"])
    actual = set()
    for path in root.rglob("*"):
        if path.is_symlink():
            raise ValueError("Unexpected link: " + str(path))
        if path.is_file():
            actual.add(path.relative_to(root).as_posix())
    if actual != names:
        raise ValueError(f"File set differs: missing={sorted(names-actual)}, unexpected={sorted(actual-names)}")
    for name, entry in manifest["files"].items():
        blob = regular(root, name).read_bytes()
        if len(blob) != entry["bytes"] or sha(blob) != entry["sha256"]:
            raise ValueError("Byte drift: " + name)
    deps = dependencies(root, names)
    if deps != manifest["dependencies"]:
        raise ValueError("Dependency closure differs: " + repr(deps["missing_local_imports"]))
    return {"files": len(names), "bytes": sum(e["bytes"] for e in manifest["files"].values()),
            "verified": True, "static_dependency_complete": not deps["missing_local_imports"],
            "missing_local_imports": deps["missing_local_imports"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("audit", "copy", "verify"))
    parser.add_argument("--source", type=Path)
    parser.add_argument("--manifest", type=Path, default=BASE / "manifest.json")
    args = parser.parse_args()
    if args.action == "audit":
        if args.source is None:
            parser.error("audit requires --source")
        manifest = audit(args.source)
        with args.manifest.open("x") as stream:
            json.dump(manifest, stream, indent=2, sort_keys=True)
            stream.write("\n")
        print(json.dumps({"files": len(manifest["files"]), "dependencies": manifest["dependencies"]}))
    else:
        manifest = json.loads(args.manifest.read_text())
        root = BASE / "vendor"
        if args.action == "copy":
            if args.source is None or root.exists():
                parser.error("copy requires --source and a nonexistent vendor root")
            # Verify the reviewed plan against the complete selected source before writing.
            if audit(args.source) != manifest:
                raise ValueError("Source differs from reviewed plan")
            for name, entry in manifest["files"].items():
                blob = regular(args.source, name).read_bytes()
                if sha(blob) != entry["sha256"]:
                    raise ValueError("Source changed during copy: " + name)
                target = root / name
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open("xb") as stream:
                    stream.write(blob)
        print(json.dumps(verify(root, manifest)))


if __name__ == "__main__":
    main()
