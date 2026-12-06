"""Offline, tracked-source-only vendoring. Never imports the fork."""
import argparse
from collections import Counter
import ast
import hashlib
import inspect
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
         "scripts/backfill_vision_structural.py", "scripts/audit_vision_image_refs.py",
         "scripts/purge_undeclared_metadata.py", "scripts/backfill_text_provenance.py",
         "docker/jina_runtime/server.py",
         # RC-166's database refusal for the unit tree (loaded by test/unit_test/conftest.py by path) and its pins.
         "test/unit_test/_db_isolation.py", "test/unit_test/test_db_isolation_rc166.py"}
# JSON test data the vendored tests read (RC-214). Code outside ROOTS stays in EXACT, one name at a time.
TEST_DATA_ROOTS = (*TEST_ROOTS, "test/fixtures")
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
    if path.suffix == ".json" and any(name.startswith(p + "/") for p in TEST_DATA_ROOTS):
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


def audit_report(source, commit, root, manifest):
    """The fork tree at `commit` against the manifest, per allowlisted file (design §3.4): `ahead` (the fork blob
    differs from the entry's fork digest), `same`, `new` (allowlisted at the commit, not vendored), `removed`
    (vendored, absent at the commit) and `lab_changed` (`unported` while the fork blob still equals fork_sha256,
    `fork moved` once it differs: the --retire-lab-change candidates). This is what picks a --path set."""
    verify(root, manifest)
    head = resolve_commit(source, commit)
    tree, modes = commit_tree(source, head)
    report = {"commit": head, "source_head": manifest["source_head"], "ahead": [], "same": 0, "new": sorted(set(tree) - set(manifest["files"])),
              "removed": sorted(set(manifest["files"]) - set(tree)), "lab_changed": {}}
    for name, entry in sorted(manifest["files"].items()):
        if name not in tree:
            continue
        if entry.get("lab_change"):
            fork = sha(committed_blob(source, head, name, tree, modes))
            report["lab_changed"][name] = "unported" if fork == entry["lab_change"]["fork_sha256"] else "fork moved"
        elif git_blob_id(regular(root, name).read_bytes()) == tree[name]:
            report["same"] += 1
        else:
            report["ahead"].append(name)
    return report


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


# ------------------------------------------------------------------ static-import closure (design §4)
# A pure function of a vendor tree. After a per-file update a file sits at one fork commit while its importers
# and importees sit at another; the closure proves that every statically named module (R1), name (R2/R3),
# attribute (R4), module-level call shape (R6) and prompt file (R5) exists at the mixed commits. Violations are
# a multiset keyed by (rule, importer, importee, name, detail) without line numbers or commit ids (§4.1), so a
# residue the base tree already carries never blocks an update; plan_update refuses only what an update adds.
TOP = set(ROOTS) | {"scripts"}
ALLOWED_DECORATORS = {"overload", "staticmethod", "classmethod"}
STAR_IMPORT = "*"
# attributes every module object carries without a binding in its source
MODULE_ATTRS = {"__name__", "__file__", "__doc__", "__dict__", "__spec__", "__loader__", "__package__", "__path__"}


def dotted_module(name):
    dotted = name[:-3].replace("/", ".")
    return dotted[:-9] if dotted.endswith(".__init__") else dotted


def decorator_name(node):
    if isinstance(node, ast.Call):
        node = node.func
    if isinstance(node, ast.Attribute):
        return node.attr
    return node.id if isinstance(node, ast.Name) else None


def target_names(target):
    if isinstance(target, ast.Name):
        yield target.id
    elif isinstance(target, (ast.Tuple, ast.List)):
        for element in target.elts:
            yield from target_names(element)
    elif isinstance(target, ast.Starred):
        yield from target_names(target.value)


def import_from_module(node, package):
    # relative imports resolve as dependencies() does
    prefix = ".".join(package[:len(package) - node.level + 1]) if node.level else ""
    return ".".join(x for x in (prefix, node.module) if x)


class Module:
    """One vendored .py: its AST, top-level bindings and star imports."""

    def __init__(self, name, blob):
        self.name = name
        self.dotted = dotted_module(name)
        parts = name[:-3].replace("/", ".").split(".")
        self.package = parts[:-1]
        self.tree = ast.parse(blob, filename=name)
        self.bindings = {}       # name -> [("import", module, attr) | ("def", node) | ("class", node) | ("other", None)]
        self.stars = []          # modules star-imported at top level
        self.all_names = None    # a literal __all__ (used only to expand star imports)
        self.dynamic = False     # globals()[...] assignment or a module-level __getattr__
        self.imports = Counter()  # modules named by static imports anywhere in the file, per occurrence (R1 counts)
        self.refs = set()        # module.name pairs of from-imports (submodule references for the import graph)
        self._top(self.tree.body)
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Global):
                for item in node.names:
                    self._bind(item, ("other", None))
            elif isinstance(node, ast.Import):
                self.imports.update(a.name for a in node.names)
            elif isinstance(node, ast.ImportFrom):
                module = import_from_module(node, self.package)
                if module:
                    self.imports[module] += 1
                    self.refs.update(module + "." + a.name for a in node.names if a.name != STAR_IMPORT)
            elif isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Store) and isinstance(node.value, ast.Call) \
                    and isinstance(node.value.func, ast.Name) and node.value.func.id == "globals":
                self.dynamic = True

    def _bind(self, name, binding):
        self.bindings.setdefault(name, []).append(binding)

    def _top(self, body):
        for stmt in body:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self._bind(stmt.name, ("def", stmt))
                if stmt.name == "__getattr__":
                    self.dynamic = True
            elif isinstance(stmt, ast.ClassDef):
                self._bind(stmt.name, ("class", stmt))
            elif isinstance(stmt, ast.Assign):
                for target in stmt.targets:
                    for item in target_names(target):
                        self._bind(item, ("other", None))
                if len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name) and stmt.targets[0].id == "__all__":
                    value = stmt.value
                    elements = value.elts if isinstance(value, (ast.List, ast.Tuple)) else None
                    literal = elements is not None and all(isinstance(e, ast.Constant) and isinstance(e.value, str) for e in elements)
                    self.all_names = [e.value for e in elements if isinstance(e, ast.Constant)] if literal and elements else None
            elif isinstance(stmt, (ast.AnnAssign, ast.AugAssign)):
                if not (isinstance(stmt, ast.AnnAssign) and stmt.value is None):
                    for item in target_names(stmt.target):
                        self._bind(item, ("other", None))
            elif isinstance(stmt, ast.Import):
                for alias in stmt.names:
                    if alias.asname:
                        self._bind(alias.asname, ("import", alias.name, None))
                    else:
                        self._bind(alias.name.split(".")[0], ("import", alias.name.split(".")[0], None))
            elif isinstance(stmt, ast.ImportFrom):
                module = import_from_module(stmt, self.package)
                for alias in stmt.names:
                    if alias.name == STAR_IMPORT:
                        self.stars.append(module)
                    else:
                        self._bind(alias.asname or alias.name, ("import", module, alias.name))
            elif isinstance(stmt, ast.If):
                self._top(stmt.body)
                self._top(stmt.orelse)
            elif isinstance(stmt, ast.Try):
                self._top(stmt.body)
                for handler in stmt.handlers:
                    if handler.name:
                        self._bind(handler.name, ("other", None))
                    self._top(handler.body)
                self._top(stmt.orelse)
                self._top(stmt.finalbody)
            elif isinstance(stmt, (ast.With, ast.AsyncWith)):
                for item in stmt.items:
                    if item.optional_vars is not None:
                        for name in target_names(item.optional_vars):
                            self._bind(name, ("other", None))
                self._top(stmt.body)
            elif isinstance(stmt, (ast.For, ast.AsyncFor)):
                for name in target_names(stmt.target):
                    self._bind(name, ("other", None))
                self._top(stmt.body)
                self._top(stmt.orelse)
            elif isinstance(stmt, ast.While):
                self._top(stmt.body)
                self._top(stmt.orelse)
            elif isinstance(stmt, ast.Match):
                for case in stmt.cases:
                    self._top(case.body)


def own_nodes(nodes):
    """Every node of one scope: descendants of `nodes` without entering nested function, lambda or class bodies."""
    stack = list(nodes)
    while stack:
        node = stack.pop()
        yield node
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            stack.extend(ast.iter_child_nodes(node))


def scope_locals(node, package):
    """Names a function, lambda or class body binds ("import" bindings keep their target; "outer" = global)."""
    found = {}

    def bind(name, binding):
        found.setdefault(name, []).append(binding)

    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
        args = node.args
        for arg in (*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg):
            if arg is not None:
                bind(arg.arg, ("other", None))
    if isinstance(node, ast.Lambda):
        return found
    for child in own_nodes(node.body):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            bind(child.name, ("other", None))
        elif isinstance(child, ast.Name) and isinstance(child.ctx, ast.Store):
            bind(child.id, ("other", None))
        elif isinstance(child, ast.ExceptHandler) and child.name:
            bind(child.name, ("other", None))
        elif isinstance(child, ast.Global):
            for item in child.names:
                bind(item, ("outer", None))
        elif isinstance(child, ast.Nonlocal):
            for item in child.names:
                bind(item, ("other", None))
        elif isinstance(child, ast.Import):
            for alias in child.names:
                bind(alias.asname or alias.name.split(".")[0],
                     ("import", alias.name if alias.asname else alias.name.split(".")[0], None))
        elif isinstance(child, ast.ImportFrom):
            module = import_from_module(child, package)
            for alias in child.names:
                if alias.name != STAR_IMPORT:
                    bind(alias.asname or alias.name, ("import", module, alias.name))
    return found


def signature_of(args, drop_first=False):
    parameters, empty = [], inspect.Parameter.empty
    positional = [*args.posonlyargs, *args.args]
    defaults = [empty] * (len(positional) - len(args.defaults)) + [0] * len(args.defaults)
    for index, arg in enumerate(positional):
        kind = inspect.Parameter.POSITIONAL_ONLY if index < len(args.posonlyargs) else inspect.Parameter.POSITIONAL_OR_KEYWORD
        parameters.append(inspect.Parameter(arg.arg, kind, default=defaults[index]))
    if args.vararg:
        parameters.append(inspect.Parameter(args.vararg.arg, inspect.Parameter.VAR_POSITIONAL))
    for arg, default in zip(args.kwonlyargs, args.kw_defaults):
        parameters.append(inspect.Parameter(arg.arg, inspect.Parameter.KEYWORD_ONLY, default=empty if default is None else 0))
    if args.kwarg:
        parameters.append(inspect.Parameter(args.kwarg.arg, inspect.Parameter.VAR_KEYWORD))
    if drop_first and parameters and parameters[0].kind in (inspect.Parameter.POSITIONAL_ONLY,
                                                            inspect.Parameter.POSITIONAL_OR_KEYWORD):
        parameters = parameters[1:]
    return inspect.Signature(parameters)


def bind_call(signature, call):
    """Why the call cannot bind to the signature under Python's rules: (key reason, message reason), None when it binds.

    The rules of inspect.Signature.bind, applied here directly so the reason text is the same under every
    Python version (inspect's own messages differ between 3.10 and 3.13; the text is part of the residue key).
    The key reason names only the violation and the names involved, never the importee's parameter list: an
    unrelated signature change of an importee must not turn a residue key into an introduced one (review r1 F1).
    The message reason adds the parameter list for the operator."""
    parameters = list(signature.parameters.values())
    kinds = inspect.Parameter
    names = ", ".join(("*" if p.kind == kinds.VAR_POSITIONAL else "**" if p.kind == kinds.VAR_KEYWORD else "") + p.name
                      for p in parameters)
    var_keyword = any(p.kind == kinds.VAR_KEYWORD for p in parameters)
    var_positional = any(p.kind == kinds.VAR_POSITIONAL for p in parameters)
    positional = [p for p in parameters if p.kind in (kinds.POSITIONAL_ONLY, kinds.POSITIONAL_OR_KEYWORD)]
    by_name = {p.name: p for p in parameters if p.kind not in (kinds.VAR_POSITIONAL, kinds.VAR_KEYWORD)}
    keywords = [k.arg for k in call.keywords if k.arg is not None]
    unpacking = any(isinstance(a, ast.Starred) for a in call.args) or any(k.arg is None for k in call.keywords)
    bound = set() if unpacking else {p.name for p in positional[:len(call.args)]}
    if not unpacking and len(call.args) > len(positional) and not var_positional:
        return ("too many positional arguments (%d given)" % len(call.args),
                "too many positional arguments (%d given; parameters %s)" % (len(call.args), names))
    for keyword in keywords:
        parameter = by_name.get(keyword)
        if parameter is None:
            if var_keyword:
                continue
            return "keyword %s is not a parameter" % keyword, "keyword %s is not a parameter (%s)" % (keyword, names)
        if parameter.kind == kinds.POSITIONAL_ONLY:
            if var_keyword:
                continue
            return ("%s is positional-only" % keyword,) * 2
        if keyword in bound:
            return ("%s bound twice" % keyword,) * 2
        bound.add(keyword)
    if unpacking:
        # unpacking: only keyword names and positional-only parameters are checkable
        return None
    for parameter in parameters:
        if parameter.kind in (kinds.VAR_POSITIONAL, kinds.VAR_KEYWORD) or parameter.default is not kinds.empty:
            continue
        if parameter.name not in bound:
            return ("missing required argument %s" % parameter.name,) * 2
    return None


def render_call(call):
    parts = [ast.unparse(a)[:40] for a in call.args] + [
        ("**" + ast.unparse(k.value)[:40]) if k.arg is None else k.arg + "=" + ast.unparse(k.value)[:40] for k in call.keywords]
    return ", ".join(parts)


class Closure:
    """The static-import closure of one vendor tree (design §4); `violations` is the multiset of §4.1."""

    def __init__(self, root, names):
        self.modules = {}
        for name in sorted(names):
            if name.endswith(".py"):
                module = Module(name, regular(root, name).read_bytes())
                self.modules[module.dotted] = module
        self.files = set(names)
        self.violations = {}
        self.examples = {}
        self.unchecked = set()
        self.checked_calls = 0
        self.dynamic_prompt_loads = set()
        self._stars = {}
        self.uses = {}           # importer file -> files its R4/R6 checks resolved against (re-exports included)
        for module in self.modules.values():
            self._check(module)

    # ----- bindings
    def module_of(self, dotted):
        return self.modules.get(dotted)

    def is_local(self, dotted):
        return dotted.split(".")[0] in TOP

    def exists(self, dotted):
        return dotted in self.modules or any(m.startswith(dotted + ".") for m in self.modules)

    def exported(self, source, seen=()):
        """The names `from source import *` binds: a literal __all__, else the public top-level and star names."""
        if source.all_names is not None:
            return set(source.all_names)
        return {n for n in (*source.bindings, *self.star_names(source, seen)) if not n.startswith("_")}

    def star_names(self, module, seen=()):
        if module.name in self._stars:
            return self._stars[module.name]
        names = set()
        for dotted in module.stars:
            source = self.module_of(dotted)
            if source is None or source.name in seen:
                continue
            names.update(self.exported(source, (*seen, module.name)))
        self._stars[module.name] = names
        return names

    def star_source(self, module, name):
        """The vendored module a top-level star import of `module` takes `name` from (None if none does); the last
        star import that exports it wins, as in Python (code review r2 R2-1)."""
        for dotted in reversed(module.stars):
            source = self.module_of(dotted)
            if source is not None and not source.dynamic and name in self.exported(source):
                return dotted
        return None

    def defines(self, module, name):
        return (name in module.bindings or name in MODULE_ATTRS or name in self.star_names(module)
                or (module.dotted + "." + name) in self.modules)

    def submodule(self, module, name):
        """The vendored submodule that `name` of package `module` stands for: unbound there, or bound only by
        importing that same submodule (`from . import b`, `import pkg.b as b`); else None (review r1 F2)."""
        dotted = module.dotted + "." + name
        if dotted not in self.modules:
            return None
        bindings = module.bindings.get(name, [])
        if all(b[0] == "import" and (b[1] if b[2] is None else b[1] + "." + b[2]) == dotted for b in bindings):
            return dotted
        return None

    def callable_of(self, module, name, depth=0, trail=None):
        """What `name` of `module` stands for at a call: ("def", signature, file) or ("unchecked", reason, file) or
        None; `file` is the vendored file the resolution ended in (re-exports followed). `trail` collects every
        module the resolution passes through (code review r2 R2-4: all of them feed tests_required)."""
        if trail is not None:
            trail.append(module.name)
        if self.submodule(module, name):
            return None
        bindings = module.bindings.get(name)
        if not bindings:
            # a star-bound name: the last star import that exports it (R2-1, R2-2), never a name it only binds
            star = self.star_source(module, name)
            if star is not None and depth < 8:
                return self.callable_of(self.modules[star], name, depth + 1, trail)
            return None
        if len(bindings) > 1:
            defs = [b for b in bindings if b[0] == "def"]
            if len(defs) == len(bindings) and all("overload" in map(decorator_name, d[1].decorator_list) for d in defs[:-1]):
                bindings = [defs[-1]]
            else:
                return ("unchecked", "bound more than once at module level", module.name)
        kind, node = bindings[0][0], bindings[0][1]
        if kind == "import":
            target, attr = node, bindings[0][2]
            if attr is None or not self.is_local(target):
                return None
            source = self.module_of(target)
            if source is None or source.dynamic or depth >= 8:
                return ("unchecked", "re-exported from " + target, module.name)
            return self.callable_of(source, attr, depth + 1, trail)
        if kind == "other":
            return ("unchecked", "bound by assignment", module.name)
        if kind == "def":
            decorators = [decorator_name(d) for d in node.decorator_list]
            if "overload" in decorators:
                return ("unchecked", "only @overload definitions", module.name)
            if any(d not in ALLOWED_DECORATORS for d in decorators):
                return ("unchecked", "decorated def", module.name)
            return ("def", signature_of(node.args), module.name)
        if node.decorator_list:
            return ("unchecked", "decorated class", module.name)
        inits = [s for s in node.body if isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef)) and s.name == "__init__"]
        if not inits:
            return ("unchecked", "class without an __init__ of its own", module.name)
        if inits[-1].decorator_list:
            return ("unchecked", "decorated __init__", module.name)
        return ("def", signature_of(inits[-1].args, drop_first=True), module.name)

    # ----- recording
    def violate(self, rule, importer, importee, name, detail, example=("", "")):
        """`example` is (call text, message reason) for an R6 call; the key holds neither."""
        key = (rule, importer, importee, name, detail)
        self.violations[key] = self.violations.get(key, 0) + 1
        self.examples.setdefault(key, example)

    # ----- the per-file pass
    def _check(self, module):
        importer = module.name
        for dotted, count in sorted(module.imports.items()):
            # R1: every static local import names a vendored module or package (the gap list of dependencies())
            if self.is_local(dotted) and not self.exists(dotted):
                for _ in range(count):
                    self.violate("module", importer, dotted, "", "")
        for node in ast.walk(module.tree):
            if isinstance(node, ast.ImportFrom):
                target = import_from_module(node, module.package)
                source = self.module_of(target) if target and self.is_local(target) else None
                if source is None or source.dynamic:
                    continue
                for alias in node.names:
                    # R2/R3: the name is a top-level binding of the vendored importee (a literal __all__ is not one)
                    if alias.name != STAR_IMPORT and not self.defines(source, alias.name):
                        self.violate("name", importer, source.name, alias.name, "")
        self._visit(module, module.tree, [])

    def resolve(self, module, name, scopes):
        """The binding a Name sees: ("import", target, attr), "other" or None (builtin, unbound)."""
        for index in range(len(scopes) - 1, -1, -1):
            kind, found = scopes[index]
            if kind == "class" and index != len(scopes) - 1:
                continue
            bindings = found.get(name)
            if not bindings:
                continue
            if any(b[0] == "outer" for b in bindings):
                break
            if len(bindings) == 1 and bindings[0][0] == "import":
                return bindings[0]
            return "other"
        bindings = module.bindings.get(name)
        if not bindings:
            star = self.star_source(module, name)
            return ("import", star, name) if star else None
        if len(bindings) == 1 and bindings[0][0] == "import":
            return bindings[0]
        return "other"

    def chain(self, module, node, scopes):
        """(base dotted module, attributes) of an attribute chain rooted in an import-bound Name, else None."""
        attrs = []
        while isinstance(node, ast.Attribute):
            attrs.insert(0, node.attr)
            node = node.value
        if not isinstance(node, ast.Name):
            return None
        binding = self.resolve(module, node.id, scopes)
        if not isinstance(binding, tuple):
            return None
        _, target, attr = binding
        if not self.is_local(target):
            return None
        if attr is None:
            return target, attrs
        source = self.module_of(target)
        submodule = self.submodule(source, attr) if source is not None else None
        if submodule:
            return submodule, attrs
        return None

    def check_chain(self, module, base, attrs, call=None):
        """R4: the next attribute after the longest vendored module prefix is bound there; R6 for a call of it."""
        parts = base.split(".") + attrs
        for length in range(len(parts), len(base.split(".")) - 1, -1):
            prefix = ".".join(parts[:length])
            if prefix in self.modules:
                break
        else:
            return
        source = self.modules[prefix]
        if length == len(parts) or source.dynamic:
            return
        self.uses.setdefault(module.name, set()).add(source.name)
        name = parts[length]
        if not self.defines(source, name):
            self.violate("attribute", module.name, source.name, name, "")
            return
        if call is not None and length == len(parts) - 1:
            self.check_call(module, source, name, call)

    def check_call(self, module, source, name, call):
        trail = []
        target = self.callable_of(source, name, trail=trail)
        self.uses.setdefault(module.name, set()).update(trail)
        if target is None:
            return
        kind, value, _ = target
        if kind == "unchecked":
            self.unchecked.add((module.name, source.name, name, value))
            return
        self.checked_calls += 1
        reason = bind_call(value, call)
        if reason:
            self.violate("call", module.name, source.name, name, reason[0], (render_call(call), reason[1]))

    def _visit(self, module, node, scopes):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for child in (*node.decorator_list, *node.args.defaults, *[d for d in node.args.kw_defaults if d is not None]):
                self._visit(module, child, scopes)
            inner = scopes + [("function", scope_locals(node, module.package))]
            for child in node.body:
                self._visit(module, child, inner)
        elif isinstance(node, ast.Lambda):
            for child in (*node.args.defaults, *[d for d in node.args.kw_defaults if d is not None]):
                self._visit(module, child, scopes)
            self._visit(module, node.body, scopes + [("function", scope_locals(node, module.package))])
        elif isinstance(node, ast.ClassDef):
            for child in (*node.decorator_list, *node.bases, *[k.value for k in node.keywords]):
                self._visit(module, child, scopes)
            inner = scopes + [("class", scope_locals(node, module.package))]
            for child in node.body:
                self._visit(module, child, inner)
        elif isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
            found = {}
            for generator in node.generators:
                for name in target_names(generator.target):
                    found.setdefault(name, []).append(("other", None))
            self._visit(module, node.generators[0].iter, scopes)
            inner = scopes + [("function", found)]
            for index, generator in enumerate(node.generators):
                if index:
                    self._visit(module, generator.iter, inner)
                for condition in generator.ifs:
                    self._visit(module, condition, inner)
            for child in (node.key, node.value) if isinstance(node, ast.DictComp) else (node.elt,):
                self._visit(module, child, inner)
        elif isinstance(node, ast.Call):
            self._call(module, node, scopes)
        elif isinstance(node, ast.Attribute):
            chain = self.chain(module, node, scopes)
            if chain is not None:
                self.check_chain(module, chain[0], chain[1])
            else:
                self._visit(module, node.value, scopes)
        else:
            for child in ast.iter_child_nodes(node):
                self._visit(module, child, scopes)

    def _call(self, module, call, scopes):
        func = call.func
        # R5: a prompt loaded by its literal name must be vendored next to the template loader
        if (isinstance(func, ast.Name) and func.id == "load_prompt") or (isinstance(func, ast.Attribute) and func.attr == "load_prompt"):
            if call.args and isinstance(call.args[0], ast.Constant) and isinstance(call.args[0].value, str):
                prompt = "rag/prompts/%s.md" % call.args[0].value
                if prompt not in self.files:
                    self.violate("prompt", module.name, prompt, call.args[0].value, "")
            else:
                self.dynamic_prompt_loads.add(module.name)
        if isinstance(func, ast.Name):
            binding = self.resolve(module, func.id, scopes)
            if isinstance(binding, tuple) and binding[2] is not None and self.is_local(binding[1]):
                source = self.module_of(binding[1])
                if source is not None and not source.dynamic and not self.submodule(source, binding[2]):
                    self.check_call(module, source, binding[2], call)
        elif isinstance(func, ast.Attribute):
            chain = self.chain(module, func, scopes)
            if chain is not None:
                self.check_chain(module, chain[0], chain[1], call)
            else:
                self._visit(module, func.value, scopes)
        else:
            self._visit(module, func, scopes)
        for child in (*call.args, *[k.value for k in call.keywords]):
            self._visit(module, child, scopes)

    # ----- reports
    def imports_of(self):
        """{file: set of vendored files it names statically or its R4/R6 checks resolved against} (tests_required)."""
        graph = {}
        for module in self.modules.values():
            found = set()
            for dotted in set(module.imports) | module.refs:
                for candidate in (dotted, dotted.rpartition(".")[0]):
                    if candidate in self.modules:
                        found.add(self.modules[candidate].name)
            graph[module.name] = (found | self.uses.get(module.name, set())) - {module.name}
        return graph

    def record(self):
        return {"dynamic_exporters": sorted(m.name for m in self.modules.values() if m.dynamic),
                "dynamic_prompt_loads": sorted(self.dynamic_prompt_loads),
                "checked_calls": self.checked_calls,
                "unchecked": sorted(" ".join(u) for u in self.unchecked)}


def closure(root, names):
    return Closure(root, names)


def key_text(key, count=None):
    text = " ".join(x for x in key if x)
    return text if count is None else "%s x%d" % (text, count)


def closure_message(key, commits, updated, head, present, example=("", "")):
    rule, importer, importee, name, detail = key

    def at(path):
        return "%s@%s" % (path, commits.get(path, head))
    if rule == "module":
        return "Closure: %s imports %s, present in the fork at %s but not vendored; add --path %s" % (
            at(importer), importee, head, present)
    if rule in ("name", "attribute"):
        if importee in updated and importer not in updated:
            return "Closure: vendored %s imports %s from %s, which %s no longer defines" % (
                at(importer), name, importee, at(importee))
        return "Closure: %s imports %s from %s, which the vendored %s does not define" % (
            at(importer), name, dotted_module(importee) if importee.endswith(".py") else importee, at(importee))
    if rule == "call":
        call, reason = example
        return "Closure: %s calls %s(%s) from %s: %s" % (at(importer), name, call, at(importee), reason)
    return "Closure: %s loads prompt %s, not vendored; add --path %s" % (at(importer), name, importee)


def is_test_file(name):
    return name.startswith("test/") and name.endswith(".py") and PurePosixPath(name).name.startswith("test_")


def tests_required(graph, changed):
    """Vendored test files of the updated modules and of every importer the reverse passes touched."""
    touched = set(changed) | {g for g, deps in graph.items() if deps & set(changed)}
    tests = {t for t in touched if is_test_file(t)}
    tests |= {t for t, deps in graph.items() if is_test_file(t) and deps & touched}
    return sorted(tests)


def plan_update(source, commit, paths, root, manifest, all_files=False, retire=(), retire_unmoved=(), re_port=None,
                accept=None):
    """Check everything and return (new manifest, {path: blob}, report) without writing to the vendor (§3.1).

    Only the named paths change (every allowlisted file of the commit under `all_files`). Fork blobs come
    only from the committed tree of `commit` (git show), never the working tree, each checked against the
    tree's blob id. A lab change whose fork blob at the commit still equals its fork_sha256 keeps the lab
    bytes unless `retire_unmoved` names it; one the fork moved needs `retire` or `re_port`. `re_port` maps a
    vendored path to (bytes, {reason, register, plan}): those bytes land as a lab change over the fork blob
    at the commit, under the supplied record. `source_head` moves only under `all_files`. The closure of
    the tree that lands may add no violation to the closure of the current tree, except one `accept` names
    by its key text at exactly its introduced count (never a `module` key)."""
    re_port, accept = dict(re_port or {}), dict(accept or {})
    verify(root, manifest)
    base = manifest["source_head"]
    head = resolve_commit(source, commit)
    if head != base and not is_ancestor(source, base, head):
        raise ValueError("Commit %s is not a descendant of the base %s" % (head, base))
    tree, modes = commit_tree(source, head)
    if all_files:
        if paths:
            raise ValueError("--all takes no --path")
        missing = sorted(set(manifest["files"]) - set(tree))
        if missing:
            raise ValueError("Vendored file missing from commit: " + repr(missing))
        paths = sorted(tree)
    else:
        paths = sorted(set(paths))
        if not paths:
            raise ValueError("update requires at least one path")
        for name in paths:
            if not safe_name(name):
                raise ValueError("Not allowlisted: " + name)
    retire, unmoved = sorted(set(retire)), sorted(set(retire_unmoved))
    decisions = (("--retire-lab-change", retire), ("--retire-unmoved-lab-change", unmoved), ("--re-port", sorted(re_port)))
    for flag, names in decisions:
        if set(names) - set(paths):
            raise ValueError("%s names a path the update does not take: %r" % (flag, sorted(set(names) - set(paths))))
    twice = sorted(n for n, c in Counter(n for _, names in decisions for n in names).items() if c > 1)
    if twice:
        raise ValueError("One decision per path: %r is named by more than one of --retire-lab-change, "
                         "--retire-unmoved-lab-change, --re-port" % twice)
    for name, (data, record) in sorted(re_port.items()):
        if name not in manifest["files"]:
            raise ValueError("--re-port names a path that is not vendored: " + name)
        check_lab_change_record(name, record)
        if not (isinstance(record["reason"], str) and isinstance(record["plan"], str) and isinstance(record["register"], list)
                and all(isinstance(r, str) and r for r in record["register"])):
            raise ValueError("A re-port record needs string reason and plan and a list of register ids: " + name)
        review_metadata(name, data)
    for text, count in sorted(accept.items()):
        if text.split(" ", 1)[0] == "module":
            raise ValueError("A module closure key is never accepted: " + text)
        if type(count) is not int or count < 1:
            raise ValueError("--accept-closure needs a positive count: %s=%r" % (text, count))
    files = json.loads(json.dumps(manifest["files"]))
    blobs, updated, added, retired, unchanged, re_ported = {}, [], [], [], [], []
    for name in paths:
        entry = files.get(name)
        if entry is not None and entry["commit"] != head and not is_ancestor(source, entry["commit"], head):
            raise ValueError("File %s is at %s, which %s does not descend from (backward or sideways move)"
                             % (name, entry["commit"], head))
        blob = committed_blob(source, head, name, tree, modes)
        digest = sha(blob)
        plain = {"commit": head, "sha256": digest, "bytes": len(blob)}
        if name in re_port:
            data, record = re_port[name]
            if data == blob:
                raise ValueError("--re-port %s: the file equals the fork blob at %s; that is a retire" % (name, head))
            # the supplied record replaces any earlier one; the fork side is the blob at this commit
            files[name] = {"commit": head, "sha256": sha(data), "bytes": len(data),
                           "lab_change": {"fork_sha256": digest, "plan": record["plan"], "reason": record["reason"],
                                          "register": list(record["register"])}}
            blobs[name] = data
            re_ported.append(name)
        elif entry is None:
            files[name] = plain
            blobs[name] = blob
            added.append(name)
        elif entry.get("lab_change"):
            if digest == entry["lab_change"]["fork_sha256"]:
                if name in retire:
                    raise ValueError("nothing to retire: the fork blob of %s at %s still equals the recorded fork_sha256"
                                     % (name, head))
                if name in unmoved:
                    files[name] = plain
                    blobs[name] = blob
                    retired.append(name)
                elif entry["commit"] == head:
                    unchanged.append(name)
                else:
                    entry["commit"] = head
                    updated.append(name)
            elif name in retire:
                files[name] = plain
                blobs[name] = blob
                retired.append(name)
            elif name in unmoved:
                raise ValueError("--retire-unmoved-lab-change %s: the fork moved it at %s; that retire is "
                                 "--retire-lab-change" % (name, head))
            else:
                raise ValueError("Lab-changed file needs an explicit decision: %s (register %s): the fork moved it at %s; "
                                 "re-run with --retire-lab-change %s to replace the lab bytes by the fork blob at %s"
                                 % (name, ", ".join(entry["lab_change"]["register"]), head, name, head))
        elif entry["commit"] == head:
            if digest != entry["sha256"]:
                raise ValueError("Provenance: %s is not the blob of %s (entry sha256 %s, blob %s)" % (name, head, entry["sha256"], digest))
            unchanged.append(name)
        else:
            if digest != entry["sha256"]:
                blobs[name] = blob
            files[name] = plain
            updated.append(name)
    for name in retire:
        if name not in retired:
            raise ValueError("nothing to retire: %s carries no lab change" % name)
    for name in unmoved:
        if name not in retired:
            raise ValueError("--retire-unmoved-lab-change %s: it carries no lab change" % name)
    changed = sorted(set(updated) | set(added) | set(retired) | set(re_ported))
    before = closure(root, sorted(manifest["files"]))
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp) / "vendor"
        shutil.copytree(root, scratch, symlinks=True)
        for name, blob in blobs.items():
            replace_file(scratch / name, blob)
        deps = dependencies(scratch, sorted(files))
        after = closure(scratch, sorted(files))
    commits = {n: e["commit"] for n, e in files.items()}
    introduced, refusals, accepted, seen = [], [], [], set()
    for key in sorted(after.violations):
        excess = after.violations[key] - before.violations.get(key, 0)
        if key[0] == "module":
            present = next((p for p in (key[2].replace(".", "/") + ".py", key[2].replace(".", "/") + "/__init__.py")
                            if p in tree), None)
            if present is None:
                continue  # absent from the fork too: stays a recorded missing_local_imports gap
            # present in the fork at the commit: demanded, residue or not (review r1 F6)
            excess = max(excess, after.violations[key])
        else:
            present = None
        if excess <= 0:
            continue
        text = key_text(key)
        introduced.append(key_text(key, excess))
        if text in accept:  # never a module key: refused above
            seen.add(text)
            if accept[text] == excess:
                accepted.append(key_text(key, excess))
                continue
            refusals.append("Closure: --accept-closure %s=%d does not match the introduced count [key: %s=%d]"
                            % (text, accept[text], text, excess))
            continue
        refusals.append("%s [key: %s=%d]" % (closure_message(key, commits, changed, head, present,
                                                             after.examples.get(key, ("", ""))), text, excess))
    for text in sorted(set(accept) - seen):
        refusals.append("Closure: --accept-closure %s=%d names no violation this update introduces" % (text, accept[text]))
    if refusals:
        raise ValueError("\n".join(refusals))
    resolved = [key_text(k, before.violations[k] - after.violations.get(k, 0)) for k in sorted(before.violations)
                if after.violations.get(k, 0) < before.violations[k]]
    new = dict(manifest)
    new.update({"format": FORMAT, "source_head": head if all_files else base, "files": files, "dependencies": deps})
    report = {"source_head": new["source_head"], "updated": sorted(updated), "new": sorted(added),
              "retired": sorted(retired), "re_ported": sorted(re_ported), "unchanged": sorted(unchanged),
              "missing_local_imports": deps["missing_local_imports"],
              "closure": {"introduced": introduced, "accepted": accepted, "resolved": resolved,
                          "residue": [key_text(k, c) for k, c in sorted(after.violations.items())], **after.record()},
              "tests_required": tests_required(after.imports_of(), changed)}
    return new, blobs, report


def update(source, commit, paths, root, manifest_path, all_files=False, retire=(), retire_unmoved=(), re_port=None,
           accept=None):
    manifest = load_manifest(manifest_path)
    new, blobs, report = plan_update(source, commit, paths, root, manifest, all_files, retire, retire_unmoved, re_port,
                                     accept)
    if blobs or new != manifest:
        for name, blob in blobs.items():
            replace_file(root / name, blob)
        replace_file(manifest_path, render_manifest(new).encode())
    result = verify(root, new)
    result.update(report)
    return result


LAB_CHANGE_KEYS = ("fork_sha256", "plan", "reason", "register")


def check_lab_change_record(name, info):
    if set(info) != {"reason", "register", "plan"} or not info["reason"] or not info["register"]:
        raise ValueError("A lab change needs reason, register and plan: " + name)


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
        check_lab_change_record(name, info)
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
    parser.add_argument("action", choices=("audit", "verify", "update", "provenance"))
    parser.add_argument("--source", type=Path)
    parser.add_argument("--commit")
    parser.add_argument("--path", action="append", default=[])
    parser.add_argument("--all", action="store_true", help="update: every allowlisted file of the commit (moves source_head)")
    parser.add_argument("--retire-lab-change", action="append", default=[], metavar="PATH",
                        help="update: replace this lab-changed file by the fork blob at --commit (an operator decision)")
    parser.add_argument("--retire-unmoved-lab-change", action="append", default=[], metavar="PATH",
                        help="update: replace this lab change, whose fork blob did not move, by the fork blob at --commit")
    parser.add_argument("--re-port", action="append", default=[], metavar="PATH=FILE",
                        help="update: land FILE's bytes as a lab change over the fork blob of PATH at --commit")
    parser.add_argument("--re-port-records", type=Path, metavar="JSON",
                        help="update: {PATH: {reason, register, plan}}, one reviewed record per --re-port PATH")
    parser.add_argument("--accept-closure", action="append", default=[], metavar="KEY=COUNT",
                        help="update: accept this reviewed closure violation at exactly this introduced count")
    parser.add_argument("--manifest", type=Path, default=BASE / "manifest.json")
    args = parser.parse_args()
    if args.action == "audit":
        if args.source is None:
            parser.error("audit requires --source")
        if args.manifest.exists():
            # the normal case: a status report of the fork at --commit against the vendored manifest
            print(json.dumps(audit_report(args.source, args.commit or "HEAD", BASE / "vendor", load_manifest(args.manifest))))
        else:
            # bootstrap: a fresh format-2 manifest of the commit, never overwriting
            manifest = audit(args.source, args.commit or "HEAD")
            with args.manifest.open("x") as stream:
                stream.write(render_manifest(manifest))
            print(json.dumps({"files": len(manifest["files"]), "dependencies": manifest["dependencies"]}))
    elif args.action == "update":
        if args.source is None or not args.commit or not (args.path or args.all) or (args.path and args.all):
            parser.error("update requires --source, --commit and either --path (repeatable) or --all")
        re_port = {}
        for item in args.re_port:
            name, sep, file = item.partition("=")
            if not sep or not name or not file:
                parser.error("--re-port takes PATH=FILE")
            if name in re_port:
                parser.error("--re-port names %s twice" % name)
            re_port[name] = file
        records = json.loads(args.re_port_records.read_text()) if args.re_port_records else {}
        if not isinstance(records, dict) or set(records) != set(re_port):
            parser.error("--re-port-records must hold exactly one record per --re-port PATH")
        accept = {}
        for item in args.accept_closure:
            text, sep, count = item.rpartition("=")
            if not sep or not text or not re.fullmatch(r"[0-9]+", count):
                parser.error("--accept-closure takes KEY=COUNT")
            if text in accept:
                parser.error("--accept-closure names %s twice" % text)
            accept[text] = int(count)
        for flag, names in (("--retire-lab-change", args.retire_lab_change),
                            ("--retire-unmoved-lab-change", args.retire_unmoved_lab_change), ("--re-port", re_port)):
            if set(names) - set(args.path) and not args.all:
                parser.error("%s names a path not given as --path" % flag)
        re_port = {name: (Path(file).read_bytes(), records[name]) for name, file in re_port.items()}
        print(json.dumps(update(args.source, args.commit, args.path, BASE / "vendor", args.manifest,
                                args.all, args.retire_lab_change, args.retire_unmoved_lab_change, re_port, accept)))
    elif args.action == "provenance":
        if args.source is None:
            parser.error("provenance requires --source")
        print(json.dumps(provenance(args.source, load_manifest(args.manifest), args.path)))
    else:
        print(json.dumps(verify(BASE / "vendor", load_manifest(args.manifest))))


if __name__ == "__main__":
    main()
