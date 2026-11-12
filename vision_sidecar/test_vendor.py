"""Offline integrity/import boundary checks; no fork runtime imports."""
import importlib.machinery
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import lab_imports
import vendor_tool as vendor

BASE_COMMIT = "22bb643314478d4399b6a19b410c611ae38dfbf5"
RC135_COMMIT = "20f1a44f6ec4763abce955b5fe8349f37ab953a8"
# the one-shot format-2 migration (design §5); absent inside the lab image, where only vision_sidecar is mounted
MIGRATE = vendor.BASE.parent / "docs/develop/audits/vision_critical_path_20261018/vendor_per_file_commit/migrate_format2.py"


class VendorTests(unittest.TestCase):
    def miniature(self, root):
        (root / "rag").mkdir()
        (root / "rag/__init__.py").write_text("")
        blob = b"from rag import helper\n"
        (root / "rag/example.py").write_bytes(blob)
        names = ["rag/__init__.py", "rag/example.py"]
        return {"format": 2, "source_head": "f" * 40,
                "files": {n: {"sha256": vendor.sha((root / n).read_bytes()),
                              "bytes": (root / n).stat().st_size, "commit": "f" * 40} for n in names},
                "dependencies": vendor.dependencies(root, names)}

    def test_real_manifest_bytes_and_origins(self):
        manifest = json.loads((vendor.BASE / "manifest.json").read_text())
        result = vendor.verify(lab_imports.VENDOR, manifest)
        self.assertTrue(result["verified"])
        self.assertFalse(result["static_dependency_complete"])
        self.assertEqual(2, len(result["missing_local_imports"]))
        for path in lab_imports.origins().values():
            self.assertTrue(Path(path).is_relative_to(lab_imports.VENDOR))

    def test_real_manifest_is_format_2_with_a_commit_per_entry(self):
        # design pin 1: format 2, a 40-hex base, a 40-hex commit on every entry and no dirty flag anywhere
        manifest = json.loads((vendor.BASE / "manifest.json").read_text())
        self.assertEqual(2, manifest["format"])
        self.assertEqual(BASE_COMMIT, manifest["source_head"])
        for name, entry in manifest["files"].items():
            self.assertRegex(entry["commit"], r"^[0-9a-f]{40}$", name)
            self.assertNotIn("dirty", entry, name)
        broken = json.loads(json.dumps(manifest))
        del broken["files"]["LICENSE"]["commit"]
        with self.assertRaisesRegex(ValueError, "40-hex commit per entry: LICENSE"):
            vendor.verify(lab_imports.VENDOR, broken)

    def test_format_1_is_refused_by_every_action(self):
        # design pin 2: no format-1 path survives in verify, update (load_manifest) or provenance
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "vendor"
            root.mkdir()
            manifest = self.miniature(root)
            legacy = {"format": 1, "source_head": manifest["source_head"], "dependencies": manifest["dependencies"],
                      "files": {n: {"sha256": e["sha256"], "bytes": e["bytes"], "dirty": False}
                                for n, e in manifest["files"].items()}}
            path = Path(tmp) / "manifest.json"
            path.write_text(vendor.render_manifest(legacy))
            for call in (lambda: vendor.verify(root, legacy), lambda: vendor.load_manifest(path),
                         lambda: vendor.provenance(root, legacy)):
                with self.assertRaisesRegex(ValueError, "Manifest format 1 is not supported"):
                    call()
            self.assertTrue(vendor.verify(root, manifest)["verified"])

    def test_verify_is_offline(self):
        # design pin 13: verify runs at every sidecar start where no git exists; the commit is only a shape
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "vendor"
            root.mkdir()
            manifest = self.miniature(root)
            self.assertEqual("f" * 40, manifest["files"]["rag/example.py"]["commit"])
            (Path(tmp) / "manifest.json").write_text(vendor.render_manifest(manifest))
            empty = Path(tmp) / "no-bin"
            empty.mkdir()
            code = ("import json, sys; from pathlib import Path; import vendor_tool as v; root, m = sys.argv[1:]; "
                    "print(json.dumps(v.verify(Path(root), json.loads(Path(m).read_text()))))")
            env = {k: v for k, v in os.environ.items() if k not in ("PATH", "PYTHONPATH")}
            env["PATH"] = str(empty)
            result = subprocess.run([sys.executable, "-B", "-c", code, str(root), str(Path(tmp) / "manifest.json")],
                                    cwd=vendor.BASE, env=env, capture_output=True, text=True)
            self.assertEqual(0, result.returncode, result.stderr)
            self.assertTrue(json.loads(result.stdout)["verified"])
            manifest["files"]["rag/example.py"]["sha256"] = "0" * 64
            with self.assertRaisesRegex(ValueError, "Byte drift"):
                vendor.verify(root, manifest)

    # The lab changes recorded under the operator ruling of 2026-10-08 (L1), with the fork digests they replace.
    # The r34 re-vendor to fork e2261192e superseded every earlier record (revendor_r34_enumeration.md §3);
    # RC-49 (P2, every EPUB image its own image chunk) is the first since; the r36 re-vendor to fork 22bb64331
    # re-recorded all nine (the fork digests of task_executor.py and task_handler.py moved, revendor_r36.md).
    # RC-119 (update_dataset's echo guard and parent_child off object, rc119_parent_child_design.md) follows.
    # RC-135 (inv-234) is no lab change since format 2: symbol_lexicon.py and its test are plain entries at the
    # fork commit 20f1a44f6 (PER_FILE_COMMITS); the stopgap record of bbecac5b5 is superseded by the migration.
    LAB_CHANGES = {
        "api/apps/services/dataset_api_service.py": (
            "1ed9258bdd7a118eaf991a2d8eb05c355e046f64406e1b5bc300ad17cb9f8ff2", ["RC-119"]),
        "deepdoc/parser/epub_parser.py": ("aec46be06e0b3b754ec2c9a3f22b2a9229ef3b357fedb0a1aeaa03f548bd7fc5", ["RC-49"]),
        "deepdoc/parser/pdf_parser.py": (
            "fab6e8c462ad94bfad127a56769e284832d22c8b2d0a38e101b07f014058a523", ["RC-128"]),
        "deepdoc/parser/text_provenance.py": (
            "8d5aed0da0384deba36deb5383be9e8454b071673173fa56bb0744f32b07553a", ["RC-128"]),
        "rag/app/naive.py": ("b49f20f7d887259738b499890fbaedebb13fe5bc2454b79c2ac23462d4940e20", ["RC-49"]),
        "rag/svr/task_executor.py": ("d20c0c2a785877cd5826b68e74c671ad600f1e4273abf7a2142fa33209bdaa86", ["RC-49"]),
        "rag/svr/task_executor_refactor/chunk_builder.py": (
            "d6dffe9e08f58994ba826d73572a3a2dece1e1f1fc31b7f8f264289928d7061a", ["RC-49"]),
        "rag/svr/task_executor_refactor/task_handler.py": (
            "40e2e8f6b43a91589d6528a0266ff080a21554774bb515a311c4997cbc792790", ["RC-49"]),
        "rag/utils/base64_image.py": ("edd88b0fe0bd5333c5c80e1a06db395499274b5e012f5eac445b121fd52ba3be", ["RC-49"]),
        "test/unit_test/deepdoc/parser/test_pdf_garbled_detection.py": (
            "f524e0daa76d7043069a41734decad5666e3adacc38db3b3193e39cad5ea0ae3", ["RC-128"]),
        "test/unit_test/deepdoc/test_epub_images.py": (
            "9b3bf5de31bb3a9b5d7248fa32432627fa6d66f965e0ef71aa1a751d942f7319", ["RC-49"]),
        "test/unit_test/rag/svr/test_task_executor.py": (
            "506af612ced2841ec9188e7fd5b73b4302cb1a6aeadf8adeb532e4a7bb4d3709", ["RC-49"]),
        "test/unit_test/rag/utils/test_base64_image.py": (
            "daef87c1edecb68a7f6cec7fec5045d21ad27c80de09f73dac59b8c1cc304890", ["RC-49"]),
    }
    # Entries vendored from a fork commit after the base (design §2): path -> (commit, sha256 of that commit's blob).
    PER_FILE_COMMITS = {
        "rag/utils/symbol_lexicon.py": (
            RC135_COMMIT, "9d82d00fd61703025c30c5067db3c8af7bb4cb0a4c4655ed56b477fbc721eb0f"),
        "test/unit_test/rag/utils/test_symbol_lexicon.py": (
            RC135_COMMIT, "133c4a61e11d624721766ca8e35d0253b3f12187abc84750eff80cf64ef66544"),
    }

    def test_lab_changes_are_exactly_the_recorded_ones(self):
        manifest = json.loads((vendor.BASE / "manifest.json").read_text())
        changed = {n: e["lab_change"] for n, e in manifest["files"].items() if e.get("lab_change")}
        self.assertEqual(set(changed), set(self.LAB_CHANGES))
        for name, (fork, register) in self.LAB_CHANGES.items():
            self.assertEqual(changed[name]["fork_sha256"], fork, name)
            self.assertEqual(changed[name]["register"], register, name)
            self.assertNotEqual(manifest["files"][name]["sha256"], fork, name)
            self.assertEqual(set(changed[name]), set(vendor.LAB_CHANGE_KEYS))
            self.assertEqual(manifest["files"][name]["commit"], BASE_COMMIT, name)

    def test_per_file_commits_are_exactly_the_recorded_ones(self):
        # design pin 18: the RC-135 pair are plain entries at 20f1a44f6; everything else sits at the base
        manifest = json.loads((vendor.BASE / "manifest.json").read_text())
        ahead = {n: e for n, e in manifest["files"].items() if e["commit"] != manifest["source_head"]}
        self.assertEqual(set(ahead), set(self.PER_FILE_COMMITS))
        for name, (commit, digest) in self.PER_FILE_COMMITS.items():
            self.assertEqual({"commit": commit, "sha256": digest},
                             {"commit": ahead[name]["commit"], "sha256": ahead[name]["sha256"]}, name)
            self.assertNotIn("lab_change", ahead[name], name)

    def test_record_lab_changes_keeps_the_fork_digest_and_commit_and_refuses_bad_records(self):
        # design pin 20: a lab change is retired only by update, never by a record (commit untouched)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest = self.miniature(root)
            manifest["files"]["rag/example.py"]["commit"] = "a" * 40
            fork = manifest["files"]["rag/example.py"]["sha256"]
            (root / "rag/example.py").write_bytes(b"from rag import helper  # lab\n")
            info = {"reason": "r", "register": ["PB-0"], "plan": "p"}
            once = vendor.record_lab_changes(root, manifest, {"rag/example.py": info})
            self.assertEqual(once["files"]["rag/example.py"]["lab_change"]["fork_sha256"], fork)
            self.assertEqual(once["files"]["rag/example.py"]["commit"], "a" * 40)
            (root / "rag/example.py").write_bytes(b"from rag import helper  # lab 2\n")
            twice = vendor.record_lab_changes(root, once, {"rag/example.py": info})
            self.assertEqual(twice["files"]["rag/example.py"]["lab_change"]["fork_sha256"], fork)
            self.assertEqual(twice["files"]["rag/example.py"]["commit"], "a" * 40)
            self.assertTrue(vendor.verify(root, twice)["verified"])
            with self.assertRaisesRegex(ValueError, "reason, register and plan"):
                vendor.record_lab_changes(root, once, {"rag/example.py": {"reason": "", "register": [], "plan": "p"}})
            with self.assertRaisesRegex(ValueError, "Not a vendored file"):
                vendor.record_lab_changes(root, once, {"rag/other.py": info})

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
            manifest["files"]["rag/example.py"] = {"bytes": path.stat().st_size, "commit": "f" * 40,
                                                   "sha256": vendor.sha(path.read_bytes())}
            with self.assertRaisesRegex(ValueError, "Dependency closure differs"):
                vendor.verify(root, manifest)

    def test_path_allowlist(self):
        for name in (".env", "conf/service_conf.yaml", "rag/res/deepdoc/model.onnx",
                     "rag/__pycache__/a.py", "logs/a.py", "secrets/a.py", "untracked.py", "scripts/x.py",
                     "scripts/verify_vision_rebase.sh"):
            self.assertFalse(vendor.safe_name(name), name)
        # The fork's operator scripts the vendored pins and the lab data steps need (r34 decision 3).
        for name in ("scripts/backfill_vision_page_sizes.py", "scripts/migrate_pb3_text_vectors.py",
                     "scripts/ensure_qdrant_filter_indexes.py", "scripts/reconcile_heading_prefix_sparse.py"):
            self.assertTrue(vendor.safe_name(name), name)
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


@unittest.skipUnless(shutil.which("git"), "git required")
class RepoTests(unittest.TestCase):
    """A throwaway source repository: one commit, its vendor copy and its format-2 manifest."""

    FILES = {"rag/__init__.py": "", "rag/a.py": "import rag.b\n", "rag/b.py": "X = 1\n",
             "test/unit_test/rag/test_b.py": "import rag.b\n"}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.src, self.root, self.manifest = base / "src", base / "vendor", base / "manifest.json"
        self.src.mkdir()
        self.git("init", "-q")
        for name, text in self.FILES.items():
            self.write(name, text)
        self.first = self.commit("one")
        self.branch = self.git("rev-parse", "--abbrev-ref", "HEAD").strip()
        manifest = vendor.audit(self.src)
        for name in manifest["files"]:
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(self.src / name, self.root / name)
        self.save(manifest)

    def git(self, *args):
        env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
               "GIT_COMMITTER_EMAIL": "t@t"}
        return subprocess.run(["git", "-C", str(self.src), *args], env=env, check=True,
                              capture_output=True, text=True).stdout

    def write(self, name, text):
        path = self.src / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def commit(self, message):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)
        return self.git("rev-parse", "HEAD").strip()

    def side_commit(self, files, base=None, message="side"):
        """A commit off the branch: branched from `base` (a descendant of it, not of the branch head) or, with
        no base, an orphan root (a descendant of nothing, so not of the manifest's base either)."""
        head = self.git("rev-parse", "HEAD").strip()
        if base is None:
            self.git("checkout", "-q", "--orphan", message)
        else:
            self.git("checkout", "-q", "-b", message, base)
        for name, text in files.items():
            self.write(name, text)
        side = self.commit(message)
        self.git("checkout", "-q", self.branch)
        self.assertEqual(head, self.git("rev-parse", "HEAD").strip())
        return side

    def load(self):
        return json.loads(self.manifest.read_text())

    def save(self, manifest):
        self.manifest.write_text(vendor.render_manifest(manifest))

    def snapshot(self):
        return {p.relative_to(self.root).as_posix(): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}, \
            self.manifest.read_bytes()


class UpdateTests(RepoTests):
    """The verified update action against a throwaway source repository."""

    def second_commit(self):
        self.write("rag/b.py", "X = 2\n")
        self.write("test/unit_test/rag/test_new.py", "import rag.b\n")
        return self.commit("two")

    def run_update(self, commit, paths):
        return vendor.update(self.src, commit, paths, self.root, self.manifest)

    def test_audit_is_the_committed_tree_in_format_2(self):
        # design §6 commit 1 (R2-4): the bootstrap writer already emits the format-2 entry shape
        manifest = self.load()
        self.assertEqual(2, manifest["format"])
        self.assertEqual(self.first, manifest["source_head"])
        self.assertEqual({n: {"commit", "sha256", "bytes"} for n in self.FILES},
                         {n: set(e) for n, e in manifest["files"].items()})
        self.assertTrue(all(e["commit"] == self.first for e in manifest["files"].values()))
        # the working tree never leaks into an audit: only the committed blob counts
        self.write("rag/b.py", "X = 9\n")
        self.assertEqual(manifest, vendor.audit(self.src, "HEAD"))
        self.assertTrue(vendor.verify(self.root, manifest)["verified"])

    def test_update_rewrites_listed_blobs_and_manifest(self):
        head = self.second_commit()
        # A dirty working tree must not leak into the vendor: only committed blobs count.
        self.write("rag/b.py", "X = 3\n")
        result = self.run_update("HEAD", ["rag/b.py", "test/unit_test/rag/test_new.py"])
        self.assertEqual(head, result["source_head"])
        self.assertEqual(b"X = 2\n", (self.root / "rag/b.py").read_bytes())
        manifest = self.load()
        self.assertEqual(head, manifest["source_head"])
        self.assertEqual(5, len(manifest["files"]))
        self.assertEqual(vendor.render_manifest(manifest), self.manifest.read_text())
        self.assertTrue(all(e["commit"] == head and "dirty" not in e for e in manifest["files"].values()))
        self.assertEqual(vendor.sha(b"X = 2\n"), manifest["files"]["rag/b.py"]["sha256"])
        self.assertEqual(vendor.verify(self.root, manifest)["files"], 5)

    def test_written_files_keep_the_vendor_modes(self):
        # The sidecar reads the tree as another uid: a 0600 temp file must not survive the rename.
        (self.root / "rag/b.py").chmod(0o664)
        self.manifest.chmod(0o664)
        self.second_commit()
        self.run_update("HEAD", ["rag/b.py", "test/unit_test/rag/test_new.py"])
        modes = {p: (self.root / p).stat().st_mode & 0o777 for p in ("rag/b.py", "test/unit_test/rag/test_new.py")}
        self.assertEqual({"rag/b.py": 0o664, "test/unit_test/rag/test_new.py": 0o644}, modes)
        self.assertEqual(0o664, self.manifest.stat().st_mode & 0o777)

    def test_refuses_to_revendor_over_a_lab_change_without_the_flag(self):
        head = self.second_commit()
        manifest = self.load()
        manifest["files"]["rag/b.py"]["lab_change"] = {"fork_sha256": manifest["files"]["rag/b.py"]["sha256"],
                                                       "plan": "p", "reason": "r", "register": ["PB-0"]}
        self.save(manifest)
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, "Lab-changed files need an explicit decision"):
            self.run_update("HEAD", ["rag/b.py", "test/unit_test/rag/test_new.py"])
        self.assertEqual(before, self.snapshot())
        result = vendor.update(self.src, "HEAD", ["rag/b.py", "test/unit_test/rag/test_new.py"], self.root,
                               self.manifest, allow_lab_change=True)
        self.assertEqual(result["source_head"], head)

    def test_refuses_an_executable_blob(self):
        # The manifest records no modes: an executable blob would land non-executable.
        self.write("rag/b.py", "X = 2\n")
        (self.src / "rag/b.py").chmod(0o755)
        self.commit("two")
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, "Executable files are not vendored"):
            self.run_update("HEAD", ["rag/b.py"])
        self.assertEqual(before, self.snapshot())

    def test_refuses_unlisted_change_and_leaves_vendor_untouched(self):
        self.second_commit()
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, "Unlisted new file"):
            self.run_update("HEAD", ["rag/b.py"])
        with self.assertRaisesRegex(ValueError, "Unlisted file differs"):
            self.run_update("HEAD", ["test/unit_test/rag/test_new.py"])
        self.assertEqual(before, self.snapshot())

    def test_refuses_non_allowlisted_path_missing_blob_and_drifted_vendor(self):
        self.write("conf/service_conf.yaml", "secret: x\n")
        self.write("rag/b.py", "X = 2\n")
        self.commit("two")
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, "Not allowlisted"):
            self.run_update("HEAD", ["conf/service_conf.yaml"])
        with self.assertRaisesRegex(ValueError, "Not in commit"):
            self.run_update("HEAD", ["rag/nope.py"])
        with self.assertRaises(ValueError):
            self.run_update("HEAD", ["../rag/b.py"])
        with self.assertRaises(subprocess.CalledProcessError):
            self.run_update("no-such-commit", ["rag/b.py"])
        self.assertEqual(before, self.snapshot())
        (self.root / "rag/a.py").write_text("tampered\n")
        with self.assertRaisesRegex(ValueError, "Byte drift"):
            self.run_update("HEAD", ["rag/b.py"])

    def test_refuses_blob_hash_mismatch(self):
        self.second_commit()
        real = vendor.git

        def lying(root, *args):
            out = real(root, *args)
            return b"X = 9\n" if args[:1] == ("show",) else out
        vendor.git = lying
        self.addCleanup(setattr, vendor, "git", real)
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, "Blob hash mismatch"):
            self.run_update("HEAD", ["rag/b.py", "test/unit_test/rag/test_new.py"])
        self.assertEqual(before, self.snapshot())

    def test_git_calls_never_take_optional_locks(self):
        calls = []
        real = subprocess.check_output
        subprocess.check_output = lambda cmd, *a, **k: (calls.append(cmd), real(cmd, *a, **k))[1]
        self.addCleanup(setattr, subprocess, "check_output", real)
        self.second_commit()
        self.run_update("HEAD", ["rag/b.py", "test/unit_test/rag/test_new.py"])
        vendor.audit(self.src)
        vendor.provenance(self.src, self.load())
        self.assertGreater(len(calls), 4)
        for cmd in calls:
            self.assertEqual(["git", "--no-optional-locks"], cmd[:2], cmd)

    def test_dependency_block_is_recomputed(self):
        self.write("rag/b.py", "import rag.gone\n")
        self.commit("two")
        result = self.run_update("HEAD", ["rag/b.py"])
        self.assertEqual(["rag/b.py: rag.gone"], result["missing_local_imports"])

    def test_refuses_a_vendored_file_the_commit_no_longer_has(self):
        self.write("rag/b.py", "X = 2\n")
        (self.src / "rag/a.py").unlink()
        self.commit("two")
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, "missing from commit"):
            self.run_update("HEAD", ["rag/b.py"])
        self.assertEqual(before, self.snapshot())

    def test_refuses_link_in_commit(self):
        self.write("rag/b.py", "X = 2\n")
        (self.src / "rag/c.py").symlink_to("b.py")
        self.commit("two")
        with self.assertRaisesRegex(ValueError, "Links and special"):
            self.run_update("HEAD", ["rag/b.py"])


class ProvenanceTests(RepoTests):
    """Design pin 14: every entry is the blob of its own commit; every commit descends from the base."""

    def test_passes_on_mixed_commits_and_names_the_file_and_both_digests(self):
        self.write("rag/b.py", "X = 2\n")
        second = self.commit("two")
        manifest = self.load()
        (self.root / "rag/b.py").write_bytes(b"X = 2\n")
        manifest["files"]["rag/b.py"] = {"commit": second, "sha256": vendor.sha(b"X = 2\n"), "bytes": 6}
        self.assertEqual({"checked": 4, "lab_changes": 0, "commits": {self.first: 3, second: 1}},
                         vendor.provenance(self.src, manifest))
        self.assertEqual(1, vendor.provenance(self.src, manifest, ["rag/b.py"])["checked"])
        with self.assertRaisesRegex(ValueError, "Not a vendored file: rag/nope.py"):
            vendor.provenance(self.src, manifest, ["rag/nope.py"])
        wrong = json.loads(json.dumps(manifest))
        wrong["files"]["rag/b.py"]["sha256"] = vendor.sha(b"X = 1\n")
        with self.assertRaisesRegex(ValueError, "Provenance: rag/b.py is not the blob of %s \\(sha256 %s, expected %s\\)"
                                    % (second, vendor.sha(b"X = 2\n"), vendor.sha(b"X = 1\n"))):
            vendor.provenance(self.src, wrong)

    def test_a_lab_change_is_checked_by_its_fork_digest(self):
        manifest = self.load()
        entry = manifest["files"]["rag/b.py"]
        entry["lab_change"] = {"fork_sha256": entry["sha256"], "plan": "p", "reason": "r", "register": ["PB-0"]}
        entry["sha256"] = vendor.sha(b"X = 1  # lab\n")
        self.assertEqual(1, vendor.provenance(self.src, manifest)["lab_changes"])
        entry["lab_change"]["fork_sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "Provenance: rag/b.py is not the blob"):
            vendor.provenance(self.src, manifest)

    def test_a_commit_off_the_base_line_is_refused(self):
        side = self.side_commit({"rag/side.py": "S = 1\n"})
        manifest = self.load()
        manifest["files"]["rag/b.py"]["commit"] = side
        with self.assertRaisesRegex(ValueError, "rag/b.py is at %s, which is not a descendant of the base %s" % (side, self.first)):
            vendor.provenance(self.src, manifest)


@unittest.skipUnless(MIGRATE.exists(), "the migration script lives in the lab repository's docs tree")
class MigrationTests(RepoTests):
    """Design pins 17a/17b: the one-shot format-1 to format-2 migration and its preconditions."""

    def setUp(self):
        super().setUp()
        self.write("rag/b.py", "X = 2\n")
        self.second = self.commit("two")
        manifest = self.load()
        self.legacy = {"format": 1, "source_head": self.first, "dependencies": manifest["dependencies"],
                       "excluded": "x", "runtime_resources": [],
                       "files": {n: {"sha256": e["sha256"], "bytes": e["bytes"], "dirty": False}
                                 for n, e in manifest["files"].items()}}
        # rag/a.py: a lab change over the base blob; rag/b.py: the RC-135 shape (bytes of a later commit,
        # fork_sha256 the base blob), convertible to a plain entry at that commit
        self.legacy["files"]["rag/a.py"].update(sha256=vendor.sha(b"lab\n"), bytes=4, lab_change={
            "fork_sha256": vendor.sha(b"import rag.b\n"), "plan": "p", "reason": "r", "register": ["PB-0"]})
        self.legacy["files"]["rag/b.py"].update(sha256=vendor.sha(b"X = 2\n"), bytes=6, lab_change={
            "fork_sha256": vendor.sha(b"X = 1\n"), "plan": "p", "reason": "r", "register": ["RC-135"]})
        self.save(self.legacy)

    def migrate(self, *convert):
        argv = ["--manifest", str(self.manifest), "--source", str(self.src), "--sidecar", str(vendor.BASE)]
        for item in convert:
            argv += ["--convert", item]
        return subprocess.run([sys.executable, "-B", str(MIGRATE), *argv], capture_output=True, text=True)

    def assert_refused(self, message, *convert):
        before = self.manifest.read_bytes()
        result = self.migrate(*convert)
        self.assertNotEqual(0, result.returncode)
        self.assertIn(message, result.stderr)
        self.assertEqual(before, self.manifest.read_bytes())

    def test_migration_keeps_lab_changes_sets_the_base_commit_and_converts_the_listed_entry(self):
        before = self.manifest.read_bytes()
        result = self.migrate("rag/b.py=" + self.second)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual({"entries": 4, "converted": ["rag/b.py"], "lab_changes": ["rag/a.py"],
                          "commits": {self.first: 3, self.second: 1}}, json.loads(result.stdout))
        new = self.load()
        self.assertNotEqual(before, self.manifest.read_bytes())
        self.assertEqual(2, new["format"])
        self.assertEqual(self.first, new["source_head"])
        self.assertEqual(self.legacy["dependencies"], new["dependencies"])
        self.assertFalse(any("dirty" in e for e in new["files"].values()))
        self.assertEqual({"commit": self.first, "bytes": 4, "sha256": vendor.sha(b"lab\n"),
                          "lab_change": self.legacy["files"]["rag/a.py"]["lab_change"]}, new["files"]["rag/a.py"])
        self.assertEqual({"commit": self.second, "bytes": 6, "sha256": vendor.sha(b"X = 2\n")}, new["files"]["rag/b.py"])
        self.assertEqual(self.first, new["files"]["rag/__init__.py"]["commit"])
        self.assertEqual(vendor.render_manifest(new), self.manifest.read_text())
        # a second run is refused: the per-file commits would be reset to the base
        self.assert_refused("Only a format-1 manifest is migrated")

    def test_migration_without_conversions_keeps_every_entry_at_the_base(self):
        del self.legacy["files"]["rag/b.py"]["lab_change"]
        self.legacy["files"]["rag/b.py"].update(sha256=vendor.sha(b"X = 1\n"), bytes=6)
        self.save(self.legacy)
        result = self.migrate()
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual({"entries": 4, "converted": [], "lab_changes": ["rag/a.py"], "commits": {self.first: 4}},
                         json.loads(result.stdout))

    def test_an_entry_off_the_base_blob_is_refused(self):
        # pin 17a: a plain entry, then a lab change, whose digest is not the base blob
        self.legacy["files"]["rag/__init__.py"]["sha256"] = "0" * 64
        self.save(self.legacy)
        self.assert_refused("rag/__init__.py: sha256 %s is not the blob of the base %s (%s)"
                            % ("0" * 64, self.first, vendor.sha(b"")), "rag/b.py=" + self.second)
        self.legacy["files"]["rag/__init__.py"]["sha256"] = vendor.sha(b"")
        self.legacy["files"]["rag/a.py"]["lab_change"]["fork_sha256"] = "1" * 64
        self.save(self.legacy)
        self.assert_refused("rag/a.py: fork_sha256 %s is not the blob of the base" % ("1" * 64), "rag/b.py=" + self.second)

    def test_conversion_preconditions_each_refuse_with_nothing_written(self):
        # pin 17b: six preconditions, each refused alone with the manifest untouched
        second = self.second
        del self.legacy["files"]["rag/b.py"]["lab_change"]
        self.save(self.legacy)
        self.assert_refused("Conversion of rag/b.py needs a lab_change record", "rag/b.py=" + second)
        self.legacy["files"]["rag/b.py"]["lab_change"] = {"fork_sha256": vendor.sha(b"X = 1\n"), "plan": "p",
                                                          "reason": "r", "register": ["RC-135"]}
        self.legacy["files"]["rag/b.py"]["sha256"] = vendor.sha(b"X = 3\n")
        self.save(self.legacy)
        self.assert_refused("rag/b.py: sha256 %s is not the blob of %s (%s)"
                            % (vendor.sha(b"X = 3\n"), second, vendor.sha(b"X = 2\n")), "rag/b.py=" + second)
        self.legacy["files"]["rag/b.py"]["sha256"] = vendor.sha(b"X = 2\n")
        self.legacy["files"]["rag/b.py"]["lab_change"]["fork_sha256"] = vendor.sha(b"X = 2\n")
        self.save(self.legacy)
        self.assert_refused("rag/b.py: fork_sha256 %s is not the blob of the base %s (%s)"
                            % (vendor.sha(b"X = 2\n"), self.first, vendor.sha(b"X = 1\n")), "rag/b.py=" + second)
        self.legacy["files"]["rag/b.py"]["lab_change"]["fork_sha256"] = vendor.sha(b"X = 1\n")
        self.save(self.legacy)
        side = self.side_commit({"rag/b.py": "X = 2\n"})
        self.assert_refused("Conversion commit %s of rag/b.py does not descend from the base %s" % (side, self.first),
                            "rag/b.py=" + side)
        self.assert_refused("Conversion path is not in the manifest: rag/nope.py", "rag/nope.py=" + second)
        self.assert_refused("Duplicated conversion path: rag/b.py", "rag/b.py=" + second, "rag/b.py=" + self.first)
        self.assert_refused("--convert takes <path>=<commit>", "rag/b.py")
        self.assertEqual(0, self.migrate("rag/b.py=" + second).returncode)


if __name__ == "__main__":
    unittest.main()
