"""F-Q-21 remedy B (production bug register PB-3), pin B7 (fq21_remedy_b_plan.md §4, Q5).

The query-time clause (c1c88e247) is gone: apart from the write path (`_make_point`, `insert`, `update`) and the one
import it needs, the vendored `rag/utils/qdrant_conn.py` is the fork's file (manifest lab_change.fork_sha256), compared
as syntax trees, so `search()` builds exactly the fork's filters.

Stdlib only; runs on the host. The fork blob is read with git and checked against the recorded digest; the test is
skipped where the repository is not available (the lab-runtime container mounts vision_sidecar/ alone).
FQ21B_QDRANT_CONN overrides the checked file (harness/fq21b_host_mutation_check.py runs mutated copies)."""
import ast
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import unittest

HERE = Path(__file__).resolve().parent
REL = "vision_sidecar/vendor/rag/utils/qdrant_conn.py"
PATH = Path(os.environ.get("FQ21B_QDRANT_CONN") or HERE / "vendor" / "rag" / "utils" / "qdrant_conn.py")
WRITE_PATH = {"_make_point", "insert", "update"}
WRITE_IMPORT = "from common.string_utils import is_chunk_row, row_has_evidence_text"


def fork_blob():
    if not shutil.which("git") or not (HERE.parent / ".git").exists():
        return None
    fork = json.loads((HERE / "manifest.json").read_text())["files"]["rag/utils/qdrant_conn.py"]["lab_change"][
        "fork_sha256"]
    revs = subprocess.run(["git", "-C", str(HERE.parent), "log", "--format=%H", "--", REL], capture_output=True,
                          text=True, check=True).stdout.split()
    for rev in revs:
        blob = subprocess.run(["git", "-C", str(HERE.parent), "show", "%s:%s" % (rev, REL)], capture_output=True)
        if blob.returncode == 0 and hashlib.sha256(blob.stdout).hexdigest() == fork:
            return blob.stdout.decode()
    raise AssertionError("no commit holds the fork blob of qdrant_conn.py")


def parts(source):
    tree = ast.parse(source)
    module, methods = [], {}
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == "QdrantConnection":
            for item in node.body:
                key = item.name if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) else ast.dump(item)
                methods[key] = ast.dump(item)
            module.append(("class", [ast.dump(b) for b in node.bases]))
        else:
            module.append(ast.dump(node))
    return module, methods


class B7ForkEqualTests(unittest.TestCase):
    def setUp(self):
        self.fork = fork_blob()
        if self.fork is None:
            self.skipTest("the repository (git) is not available")
        self.current = PATH.read_text()

    def test_b7_everything_but_the_write_path_is_the_forks(self):
        fork_module, fork_methods = parts(self.fork)
        module, methods = parts(self.current)
        import_dump = ast.dump(ast.parse(WRITE_IMPORT).body[0])
        self.assertEqual([n for n in module if n != import_dump], fork_module)
        self.assertEqual(module.count(import_dump), 1)
        self.assertEqual(set(methods), set(fork_methods))
        for name in sorted(set(methods) - WRITE_PATH):
            self.assertEqual(methods[name], fork_methods[name], name)

    def test_b7_no_trace_of_the_clause(self):
        for word in ("UNEMBEDDED", "unembedded", "blank_text_class", "_log_cleared_content"):
            self.assertNotIn(word, self.current)


if __name__ == "__main__":
    unittest.main()
