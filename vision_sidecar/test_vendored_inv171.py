"""The fork's own invariant-171 tests run in the lab runtime (Gate SV, slice SV-b).

Production's `scripts/verify_vision_rebase.sh` gates `d0cfeec38` with grep pins over the writers and a pytest run of
the two tests below. The grep pins are covered by the manifest byte pin (test_vendor.py); this runs the tests. They
exercise the vendored writers on the real `thread_pool_exec` and the real `TokenSparseEmbeddingModel`, so a lab change
to a vendored writer that drops the attach fails here.

The vendored unit-test conftest creates `ragflow_deps/nltk_data` under its repository root, and the vendor tree must
stay equal to manifest.json, so the tests run on a byte-checked copy of the vendor in a temporary directory, in a child
interpreter with an inert service configuration (no database or Redis is reachable) and the lab's NLTK data."""
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
VENDOR = HERE / "vendor"
LAB_RUNTIME = Path(sys.prefix).resolve() == Path("/lab-python") and Path("/lab-assets").is_dir()
TESTS = ("test/unit_test/rag/svr/task_executor_refactor/test_text_sparse_inv171.py",
         "test/unit_test/rag/svr/task_executor_refactor/test_embedding_service.py")
# 16 inv-171 pins and 13 embedding-service tests at d0cfeec38: a collection change shows up as a count change.
EXPECTED_PASSED = 29
INERT_CONFIG = "mysql:\n  name: isolated\n  host: 127.0.0.1\n  port: 1\n  user: denied\n  password: ''\nredis: {}\n"


def digests(root):
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


@unittest.skipUnless(LAB_RUNTIME, "the vendored fork imports only in the lab runtime")
class VendoredInv171Tests(unittest.TestCase):
    def test_vendored_inv171_tests_pass(self):
        work = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, work)
        copy = work / "vendor"
        shutil.copytree(VENDOR, copy)
        self.assertEqual(digests(copy), digests(VENDOR))
        config = work / "service_conf.yaml"
        config.write_text(INERT_CONFIG, encoding="utf-8")
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(work), "RAGFLOW_CONFIG": str(config),
               "RAG_PROJECT_BASE": "/lab-assets", "PYTHONDONTWRITEBYTECODE": "1",
               "NLTK_DATA": "/lab-assets/nltk_data:/lab-assets/ragflow_deps/nltk_data"}
        proc = subprocess.run([sys.executable, "-B", "-m", "pytest", "-p", "no:cacheprovider", "--color=no", "-q", *TESTS],
                              cwd=copy, env=env, capture_output=True, timeout=900)
        out = proc.stdout.decode(errors="replace")
        self.assertEqual(proc.returncode, 0, out[-4000:] + proc.stderr.decode(errors="replace")[-2000:])
        summary = out.strip().splitlines()[-1]
        self.assertRegex(summary, r"(?<!\d)%d passed\b" % EXPECTED_PASSED)
        self.assertNotRegex(summary, re.compile(r"failed|skipped|xfail|xpass|deselected|error"))


if __name__ == "__main__":
    unittest.main()
