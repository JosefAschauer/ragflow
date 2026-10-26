"""F-Q-21 remedy B (production bug register PB-3), pin B7 (fq21_remedy_b_plan.md §4, Q5).

The query-time clause (c1c88e247) is gone, and since the r34 re-vendor the vendored `rag/utils/qdrant_conn.py` is
the fork's own file (fork 109e9bfbf ported PB-3 with the write-path import below): its bytes are the manifest's, with
no lab record, so `search()` builds exactly the fork's filters.

Stdlib only; runs on the host and in the lab runtime. FQ21B_QDRANT_CONN overrides the checked file
(harness/fq21b_host_mutation_check.py runs mutated copies)."""
import ast
import hashlib
import json
import os
from pathlib import Path
import unittest

HERE = Path(__file__).resolve().parent
PATH = Path(os.environ.get("FQ21B_QDRANT_CONN") or HERE / "vendor" / "rag" / "utils" / "qdrant_conn.py")
WRITE_IMPORT = "from common.string_utils import is_chunk_row, row_has_evidence_text"


class B7ForkEqualTests(unittest.TestCase):
    def setUp(self):
        self.current = PATH.read_bytes()

    def test_b7_the_file_is_the_forks(self):
        entry = json.loads((HERE / "manifest.json").read_text())["files"]["rag/utils/qdrant_conn.py"]
        self.assertNotIn("lab_change", entry)
        self.assertEqual(hashlib.sha256(self.current).hexdigest(), entry["sha256"])
        tree = ast.parse(self.current.decode())
        import_dump = ast.dump(ast.parse(WRITE_IMPORT).body[0])
        self.assertEqual([ast.dump(n) for n in tree.body].count(import_dump), 1)

    def test_b7_no_trace_of_the_clause(self):
        for word in ("UNEMBEDDED", "unembedded", "blank_text_class", "_log_cleared_content"):
            self.assertNotIn(word, self.current.decode())


if __name__ == "__main__":
    unittest.main()
