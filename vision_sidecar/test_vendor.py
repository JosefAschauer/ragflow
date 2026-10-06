"""Offline integrity/import boundary checks; no fork runtime imports."""
import importlib.machinery
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import lab_imports
import vendor_tool as vendor


class VendorTests(unittest.TestCase):
    def miniature(self, root):
        (root / "rag").mkdir()
        (root / "rag/__init__.py").write_text("")
        blob = b"from rag import helper\n"
        (root / "rag/example.py").write_bytes(blob)
        names = ["rag/__init__.py", "rag/example.py"]
        return {"files": {n: {"sha256": vendor.sha((root / n).read_bytes()),
                               "bytes": (root / n).stat().st_size} for n in names},
                "dependencies": vendor.dependencies(root, names)}

    def test_real_manifest_bytes_and_origins(self):
        manifest = json.loads((vendor.BASE / "manifest.json").read_text())
        result = vendor.verify(lab_imports.VENDOR, manifest)
        self.assertTrue(result["verified"])
        self.assertFalse(result["static_dependency_complete"])
        self.assertEqual(3, len(result["missing_local_imports"]))
        for path in lab_imports.origins().values():
            self.assertTrue(Path(path).is_relative_to(lab_imports.VENDOR))

    def test_byte_drift_and_missing_and_unexpected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest = self.miniature(root)
            path = root / "rag/example.py"
            original = path.read_bytes()
            path.write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "Byte drift"):
                vendor.verify(root, manifest)
            path.unlink()
            with self.assertRaisesRegex(ValueError, "File set differs"):
                vendor.verify(root, manifest)
            path.write_bytes(original)
            (root / "unexpected.txt").write_text("bad")
            with self.assertRaisesRegex(ValueError, "unexpected"):
                vendor.verify(root, manifest)

    def test_all_links_forbidden_including_internal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest = self.miniature(root)
            (root / "link").symlink_to("rag")
            with self.assertRaisesRegex(ValueError, "link"):
                vendor.verify(root, manifest)
            (root / "link").unlink()
            (root / "link").symlink_to("/etc")
            with self.assertRaisesRegex(ValueError, "link"):
                vendor.verify(root, manifest)

    def test_dependency_drift(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest = self.miniature(root)
            path = root / "rag/example.py"
            path.write_text("import rag.missing\n")
            manifest["files"]["rag/example.py"] = {"bytes": path.stat().st_size,
                "sha256": vendor.sha(path.read_bytes())}
            with self.assertRaisesRegex(ValueError, "Dependency closure differs"):
                vendor.verify(root, manifest)

    def test_path_allowlist(self):
        for name in (".env", "conf/service_conf.yaml", "rag/res/deepdoc/model.onnx",
                     "rag/__pycache__/a.py", "logs/a.py", "secrets/a.py", "untracked.py"):
            self.assertFalse(vendor.safe_name(name), name)
        for name in ("../rag/a.py", "/rag/a.py"):
            with self.assertRaises(ValueError):
                vendor.safe_name(name)

    def test_metadata_sensitive_urls_and_catalog(self):
        for blob in (b'url="https://user:password@example.org/p"', b'url="https://example.org/?token=x"'):
            with self.assertRaises(ValueError):
                vendor.review_metadata("uv.lock", blob)
        with self.assertRaises(ValueError):
            vendor.review_metadata("conf/llm_factories.json", b'{"api_key":"not-empty"}')

    def test_escaping_spec_fails(self):
        spec = importlib.machinery.ModuleSpec("rag", None, origin="/oracle/rag/__init__.py")
        with self.assertRaises(ImportError):
            lab_imports.check_spec("rag", spec)
        with self.assertRaises(ImportError):
            lab_imports.VendorFinder().find_spec("rag.missing", [str(lab_imports.VENDOR / "rag")])

    def test_cached_foreign_module_fails(self):
        code = "import sys,types,importlib.machinery; import lab_imports; m=types.ModuleType('rag'); m.__spec__=importlib.machinery.ModuleSpec('rag',None,origin='/oracle/rag/__init__.py'); sys.modules['rag']=m; lab_imports.activate()"
        result = subprocess.run([sys.executable, "-B", "-c", code], cwd=vendor.BASE,
                                capture_output=True, text=True)
        self.assertNotEqual(0, result.returncode)
        self.assertIn("Fork import escapes vendor", result.stderr)

    def test_origins_entrypoint_does_not_import_executor(self):
        # A fresh entrypoint process: no project base another test's in-process
        # activation exported (lab_imports refuses a foreign one).
        env = {k: v for k, v in os.environ.items() if k not in ("RAG_PROJECT_BASE", "RAG_DEPLOY_BASE")}
        result = subprocess.run([sys.executable, "-B", "lab_imports.py"], cwd=vendor.BASE, env=env,
                                capture_output=True, text=True, check=True)
        output = json.loads(result.stdout)
        self.assertFalse(output["runtime_imported"])
        vendored = (vendor.BASE / "vendor").resolve()
        self.assertTrue(all(Path(p).resolve().is_relative_to(vendored) for p in output["imported_origins"].values()))


if __name__ == "__main__":
    unittest.main()
