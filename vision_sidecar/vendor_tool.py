"""Offline, tracked-source-only vendoring. Never imports the fork."""
import argparse
import ast
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import tempfile
import urllib.parse

BASE = Path(__file__).resolve().parent
ROOTS = ("api", "rag", "deepdoc", "common", "agent", "memory", "admin")
TEST_ROOTS = tuple("test/unit_test/" + p for p in (*ROOTS, "wiring"))
EXACT = {"LICENSE", "pyproject.toml", "uv.lock", "conf/llm_factories.json",
         "rag/res/ner.json", "rag/res/synonym.json", "test/__init__.py",
         "test/unit_test/__init__.py", "test/unit_test/conftest.py", "test/conftest.py",
         "scripts/corpus_gap_probe.py", "scripts/migrate_text_sparse_space.py",
         "scripts/migrate_qdrant_text_lexical.py", "scripts/backfill_vision_page_sizes.py",
         "scripts/migrate_pb3_text_vectors.py", "scripts/ensure_qdrant_filter_indexes.py",
         "scripts/reconcile_heading_prefix_sparse.py", "scripts/backfill_vision_frames.py",
         "scripts/backfill_vision_structural.py"}
FORBIDDEN = {".git", ".venv", "__pycache__", ".env", "logs", "credentials",
             "secrets", "node_modules"}
FORMAT = 2
COMMIT_RE = re.compile(r"[0-9a-f]{40}")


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
    # --no-optional-locks: the source tree is read-only for us; never let git refresh its index.
    return subprocess.check_output(["git", "--no-optional-locks", "-C", str(root), *args])


def git_blob_id(blob):
    return hashlib.sha1(b"blob %d\0" % len(blob) + blob).hexdigest()


def resolve_commit(source, commit):
    head = git(source, "rev-parse", "--verify", commit + "^{commit}").decode().strip()
    if not COMMIT_RE.fullmatch(head):
        raise ValueError("Commit does not resolve: " + commit)
    return head


def is_ancestor(source, older, newer):
    try:
        git(source, "merge-base", "--is-ancestor", older, newer)
    except subprocess.CalledProcessError as error:
        if error.returncode == 1:
            return False
        raise
    return True


def commit_tree(source, head):
    """{name: blob id} and {name: mode} of every allowlisted blob in the commit's tree."""
    tree, modes = {}, {}
    for record in git(source, "ls-tree", "-r", "-z", head).decode().split("\0"):
        if not record:
            continue
        meta, name = record.split("\t", 1)
        mode, kind, oid = meta.split()
        if kind == "blob" and safe_name(name):
            if mode not in ("100644", "100755"):
                raise ValueError("Links and special files forbidden: " + name)
            tree[name] = oid
            modes[name] = mode
    return tree, modes


def committed_blob(source, head, name, tree, modes):
    """The reviewed bytes of `name` at `head`, checked against the tree's blob id."""
    if name not in tree:
        raise ValueError("Not in commit: " + name)
    if modes[name] != "100644":
        # The manifest records no modes and the sidecar executes no vendored file.
        raise ValueError("Executable files are not vendored: " + name)
    blob = git(source, "show", head + ":" + name)
    if git_blob_id(blob) != tree[name]:
        raise ValueError("Blob hash mismatch: " + name)
    review_metadata(name, blob)
    return blob


def review_metadata(name, blob):
    # These are public dependency/catalog data, not mounted service config.
    if name in {"pyproject.toml", "uv.lock"}:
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


def check_format(manifest):
    """The format-2 shape every tool action requires: no format-1 path exists (design §2)."""
    if manifest.get("format") != FORMAT:
        raise ValueError("Manifest format %r is not supported; migrate it (vendor_per_file_commit_design.md §5)"
                         % manifest.get("format"))
    for name, entry in manifest["files"].items():
        if not isinstance(entry.get("commit"), str) or not COMMIT_RE.fullmatch(entry["commit"]):
            raise ValueError("Manifest format 2 needs a 40-hex commit per entry: " + name)


def audit(source, commit="HEAD"):
    """A fresh format-2 manifest of the committed tree at `commit`: every entry at that commit."""
    head = resolve_commit(source, commit)
    tree, modes = commit_tree(source, head)
    files = {}
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp) / "vendor"
        for name in sorted(tree):
            blob = committed_blob(source, head, name, tree, modes)
            files[name] = {"commit": head, "sha256": sha(blob), "bytes": len(blob)}
            replace_file(scratch / name, blob)
        deps = dependencies(scratch, sorted(files))
    return {"format": FORMAT, "source_head": head, "files": files, "dependencies": deps,
            "excluded": "All untracked files; configs except reviewed llm_factories; credentials/environment; logs/data; models/native/generated assets; links",
            "runtime_resources": ["DeepDOC models", "tokenizer dictionaries/BPE", "NLTK data", "native renderers", "installed third-party dependencies"]}


def verify(root, manifest):
    """Offline: file set, bytes and digests, dependency closure. Needs no git (every sidecar start runs it)."""
    check_format(manifest)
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


def provenance(source, manifest, paths=()):
    """Per-file check against the fork (host only): every entry is the blob of its own commit.

    A plain entry's sha256, or a lab change's fork_sha256, equals sha256(git show commit:name) and the
    blob id equals the tree entry; every commit is the base (source_head) or a descendant of it."""
    check_format(manifest)
    base = manifest["source_head"]
    names = sorted(set(paths) or manifest["files"])
    for name in names:
        if name not in manifest["files"]:
            raise ValueError("Not a vendored file: " + name)
    trees, commits, lab_changes = {}, {}, 0
    for name in names:
        entry = manifest["files"][name]
        head = entry["commit"]
        if head not in trees:
            if head != base and not is_ancestor(source, base, head):
                raise ValueError("Provenance: %s is at %s, which is not a descendant of the base %s" % (name, head, base))
            trees[head] = commit_tree(source, head)
        tree, modes = trees[head]
        blob = committed_blob(source, head, name, tree, modes)
        expected = entry["lab_change"]["fork_sha256"] if entry.get("lab_change") else entry["sha256"]
        lab_changes += bool(entry.get("lab_change"))
        if sha(blob) != expected:
            raise ValueError("Provenance: %s is not the blob of %s (sha256 %s, expected %s)" % (name, head, sha(blob), expected))
        commits[head] = commits.get(head, 0) + 1
    return {"checked": len(names), "lab_changes": lab_changes, "commits": dict(sorted(commits.items()))}


def render_manifest(manifest):
    return json.dumps(manifest, indent=2, sort_keys=True) + "\n"


def load_manifest(path):
    manifest = json.loads(path.read_text())
    check_format(manifest)
    return manifest


def replace_file(path, blob):
    path.parent.mkdir(parents=True, exist_ok=True)
    # mkstemp creates 0600; the vendor tree is read by the sidecar's other uid, so keep the
    # target's mode (0644 for a new file).
    mode = path.stat().st_mode & 0o777 if path.exists() else 0o644
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".update-")
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(blob)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def plan_update(source, commit, paths, root, manifest, allow_lab_change=False):
    """Check everything and return (new manifest, {path: blob}) without writing to the vendor.

    The vendor must equal the old manifest. Blobs come only from the committed tree of
    `commit` (git show), never the working tree, and each is checked against the tree's blob id.
    Every other allowlisted file at the commit must already match the vendor, so the new
    manifest is exactly the audit of that commit."""
    verify(root, manifest)
    changed = sorted(n for n, e in manifest["files"].items() if e.get("lab_change"))
    if changed and not allow_lab_change:
        # A re-vendor would silently replace a recorded lab fix with the fork's bytes.
        raise ValueError("Lab-changed files need an explicit decision: " + repr(changed))
    head = resolve_commit(source, commit)
    paths = sorted(set(paths))
    if not paths:
        raise ValueError("update requires at least one path")
    for name in paths:
        if not safe_name(name):
            raise ValueError("Not allowlisted: " + name)
    tree, modes = commit_tree(source, head)
    blobs = {name: committed_blob(source, head, name, tree, modes) for name in paths}
    files = {}
    for name, oid in sorted(tree.items()):
        if name in blobs:
            blob = blobs[name]
        else:
            if name not in manifest["files"]:
                raise ValueError("Unlisted new file in commit: " + name)
            blob = regular(root, name).read_bytes()
            if git_blob_id(blob) != oid:
                raise ValueError("Unlisted file differs from commit: " + name)
        files[name] = {"commit": head, "sha256": sha(blob), "bytes": len(blob)}
    if set(manifest["files"]) - set(tree):
        raise ValueError("Vendored file missing from commit: " + repr(sorted(set(manifest["files"]) - set(tree))))
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp) / "vendor"
        shutil.copytree(root, scratch, symlinks=True)
        for name, blob in blobs.items():
            replace_file(scratch / name, blob)
        deps = dependencies(scratch, sorted(files))
    new = dict(manifest)
    new.update({"format": FORMAT, "source_head": head, "files": files, "dependencies": deps})
    return new, blobs


def update(source, commit, paths, root, manifest_path, allow_lab_change=False):
    manifest = load_manifest(manifest_path)
    new, blobs = plan_update(source, commit, paths, root, manifest, allow_lab_change)
    for name, blob in blobs.items():
        replace_file(root / name, blob)
    replace_file(manifest_path, render_manifest(new).encode())
    result = verify(root, new)
    result.update({"source_head": new["source_head"], "updated": sorted(blobs)})
    return result


LAB_CHANGE_KEYS = ("fork_sha256", "plan", "reason", "register")


def record_lab_changes(root, manifest, changes):
    """The manifest with lab edits of vendored files recorded (operator ruling 2026-10-08, L1).

    `changes` maps a vendored path to {"reason", "register", "plan"}. The entry keeps the fork's
    digest as `lab_change.fork_sha256` (an existing record keeps its original fork digest) and its
    `commit`, takes the working file's bytes and digest, and the dependency closure is recomputed.
    Every other file must still verify."""
    new = json.loads(json.dumps(manifest))
    for name, info in changes.items():
        if name not in new["files"]:
            raise ValueError("Not a vendored file: " + name)
        if set(info) != {"reason", "register", "plan"} or not info["reason"] or not info["register"]:
            raise ValueError("A lab change needs reason, register and plan: " + name)
        entry = new["files"][name]
        fork = entry.get("lab_change", {}).get("fork_sha256", entry["sha256"])
        blob = regular(root, name).read_bytes()
        entry.update({"sha256": sha(blob), "bytes": len(blob),
                      "lab_change": {"fork_sha256": fork, "plan": info["plan"], "reason": info["reason"],
                                     "register": list(info["register"])}})
    new["dependencies"] = dependencies(root, sorted(new["files"]))
    verify(root, new)
    return new


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("audit", "copy", "verify", "update", "provenance"))
    parser.add_argument("--source", type=Path)
    parser.add_argument("--commit")
    parser.add_argument("--path", action="append", default=[])
    parser.add_argument("--manifest", type=Path, default=BASE / "manifest.json")
    parser.add_argument("--allow-lab-change", action="store_true",
                        help="update: re-vendor although the manifest records lab changes (an operator decision)")
    args = parser.parse_args()
    if args.action == "audit":
        if args.source is None:
            parser.error("audit requires --source")
        manifest = audit(args.source, args.commit or "HEAD")
        with args.manifest.open("x") as stream:
            stream.write(render_manifest(manifest))
        print(json.dumps({"files": len(manifest["files"]), "dependencies": manifest["dependencies"]}))
    elif args.action == "update":
        if args.source is None or not args.commit:
            parser.error("update requires --source, --commit and --path")
        print(json.dumps(update(args.source, args.commit, args.path, BASE / "vendor", args.manifest,
                                args.allow_lab_change)))
    elif args.action == "provenance":
        if args.source is None:
            parser.error("provenance requires --source")
        print(json.dumps(provenance(args.source, load_manifest(args.manifest), args.path)))
    else:
        manifest = load_manifest(args.manifest)
        root = BASE / "vendor"
        if args.action == "copy":
            if args.source is None or root.exists():
                parser.error("copy requires --source and a nonexistent vendor root")
            # Verify the reviewed plan against the complete selected source before writing.
            if audit(args.source, manifest["source_head"]) != manifest:
                raise ValueError("Source differs from reviewed plan")
            for name, entry in manifest["files"].items():
                blob = git(args.source, "show", entry["commit"] + ":" + name)
                if sha(blob) != entry["sha256"]:
                    raise ValueError("Source changed during copy: " + name)
                target = root / name
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open("xb") as stream:
                    stream.write(blob)
        print(json.dumps(verify(root, manifest)))


if __name__ == "__main__":
    main()
