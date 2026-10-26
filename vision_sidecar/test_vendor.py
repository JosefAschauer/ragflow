"""Offline integrity/import boundary checks; no fork runtime imports."""
import importlib.machinery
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

    # The lab changes recorded under the operator ruling of 2026-10-08 (L1), with the fork digests they replace
    # (q1e3_prodbug_fix_plan.md §4.1, fq21_remedy_b_plan.md Q10; production bug register PB-1..PB-3).
    LAB_CHANGES = {
        "rag/llm/rerank_model.py": ("dd2c4fbd09c2704b263d8c590e28742fbcde9db782159aec639d05e87faa94a2", ["PB-1"]),
        "api/db/services/llm_service.py": ("931cdffe8596a8ff8742104328e77effd4e5e2c6630894bfa6ddd710fba525e4",
                                           ["PB-1"]),
        "rag/nlp/search.py": ("608d113b4e2db0d4e865c7d841f05673fdc03e159260c769f31d749fb848c8af",
                              ["PB-1", "PB-2", "PB-3", "RC-3"]),
        "rag/nlp/synonym.py": ("e2050486003b8c0cd8c0f16b2b00da560374c81366fd896ea731c0562da4dd1a", ["PB-2"]),
        "rag/utils/qdrant_conn.py": ("dcaba51340845752080cb6cef949621e5c12867c0d01cb76e4e6cd987bf1f410", ["PB-3"]),
        "common/string_utils.py": ("41e220d1d352b197d936f3f81373cad935dbe012fb7b608f9e62871d52caae54",
                                   ["PB-3", "PB-4"]),
        "rag/utils/sparse_vector.py": ("fa04b35472a4b20baedcb83a5237896b5d7d0ccfc7671cddcd1ee61c45c548c5", ["PB-3"]),
        "rag/utils/text_sparse_migration.py": ("f2cc1b265976dbb300dfb23e7c5f9fe0271297addf170d770ddc309a9a41313c",
                                               ["PB-3"]),
        "rag/utils/text_lexical_migration.py": ("6a1edc2998c9b1a40b4ab0308c37acd98597048a6c5daad999a153e0118f0b67",
                                                ["PB-3"]),
        "rag/svr/task_executor.py": ("c8a054c83eabb6529b9cd6a3da5105c7ea7a9a6990cb8ec1a995e08c8e4ba58a",
                                     ["PB-3", "RC-13", "RC-14"]),
        "rag/svr/task_executor_refactor/embedding_utils.py": (
            "b4821d10ebcfb18a648371d904f1aa4554aef9534dc7303bc984e9b5161597cd", ["PB-3", "RC-13", "RC-15", "RC-22"]),
        "api/db/joint_services/tenant_model_service.py": (
            "8fa01a1326e0d16627bca0e0261e403bf3f4cc475921aeaa69ea051694cdab4f", ["RC-23"]),
        "test/unit_test/api/db/joint_services/test_tenant_model_service.py": (
            "75c2db5350662d0c5d210653a22700148b5dbee133459f12080d27ecdc792ddd", ["RC-23"]),
        "rag/svr/task_executor_refactor/embedding_service.py": (
            "4b28bee7609281984967f60c34ddbecf1712cae72ef4d3267037c34ff506bdb6", ["PB-3"]),
        "rag/svr/task_executor_refactor/chunk_post_processor.py": (
            "ad4331f7ed03bb6ef5fd56a798ab5b84ea1f560517b08cf8fccfb05f60d420ba", ["PB-3"]),
        "rag/svr/task_executor_refactor/artifact_enrichment.py": (
            "a6ea54092d698ea400c60be55ee96ba05cb44f8a3ec3ce3e59d094d81b123c7a", ["PB-3"]),
        "rag/svr/task_executor_refactor/task_handler.py": (
            "226dab5ecf1cbbfda893504f87c2058843d8e4dbd7163db5a9432d0d1c2cab9b", ["PB-3"]),
        "api/db/services/document_service.py": ("819345c388f2eb35813cb78a853e855aa8c9bc3cf4f1960d9e7d1b6714c52169",
                                                ["PB-3"]),
        "api/apps/restful_apis/chunk_api.py": ("f85b09144ed7098823d94c7c546e7bb48ab5fbce8104988ffc430ef5294c22be", ["PB-3"]),
        "test/unit_test/rag/svr/task_executor_refactor/test_embedding_utils.py": (
            "66044e337f8971d9fc75592afb50c536ef3ef99ad1a6fff8c528b7894612022d", ["PB-3"]),
        "rag/svr/task_executor_refactor/dataflow_service.py": (
            "00402854bc7aa8cf3588b0847b877d48751c9d33e768f3ef634a4f92019e3f45", ["PB-3", "RC-13", "RC-14"]),
        "test/unit_test/rag/svr/task_executor_refactor/test_dataflow_service.py": (
            "5aec8b0245d5ffb101113d4867484d58cb267c6d33e038fbdb1e4bc6a13b4b96", ["RC-14"]),
        "rag/flow/parser/parser.py": ("88b5b87c64ed5ab7b814e29c88e5f3ba56ec9cc4e27e5441d70af8944ec5fb79",
                                      ["RC-14", "RC-17", "RC-18"]),
        "rag/flow/extractor/extractor.py": ("0d71837d2270b829a31e17bf3c14a2cc9d5c002726cffc596713bdf66571a632",
                                            ["RC-16"]),
        "rag/flow/tokenizer/tokenizer.py": ("d995bed6f7d9fcc7a1fbb87e448ab464f4edd3c70362c7a7246c8f2d3ff866ad", ["PB-3"]),
        "rag/advanced_rag/knowlege_compile/raptor.py": (
            "557034ba134d3e466924b86e3cb8fbad1298c997b4160798fe2d7ee65876150b", ["PB-3"]),
        "rag/svr/task_executor_refactor/raptor_service.py": (
            "895dfd555a5c165c3b9f2363fbb3f857e80a881280322837785cc920ac9797a3", ["PB-3"]),
        "test/unit_test/rag/svr/task_executor_refactor/test_text_sparse_inv171.py": (
            "95f248f3b93f17bf3698d0097f5a75c44e66fde13203ce33339d9350f91a5fcd", ["PB-3"]),
        # fork 109e9bfbf's rollback stand-in, re-vendored 2026-10-19 (L1)
        "test/unit_test/rag/svr/task_executor_refactor/test_artifact_enrichment.py": (
            "48f54fa0d66470ec43dbbbbb84795ff501b0b594334c5e01e4f22a01be4e59ff", ["PB-3"]),
        # section walk page fetches (w2a/section_prefetch_design.md v2.1)
        "api/db/services/section_evidence.py": (
            "837ef9484c49ce224bc1a516388cd623242f6513287b9f9c01d18764725a49c0", ["PB-5"]),
        "rag/utils/sections.py": ("f012611d26a23c255ba7dc72f1ad7fb7578bdc2dea9747264bc033e7fe52c8b2", ["PB-5"]),
        "test/unit_test/api/db/services/test_section_evidence.py": (
            "e7eadcb02871e7dfad998e837c171673823c18a08223b46f003423e65e4daec0", ["PB-5"]),
        # grounding request timeout (w2a/paid/grounding_timeout_design.md v2); RC-25 = grounding per region
        # (w2a/paid/grounding_dup_design.md v2); RC-26 = answer penalties (w2a/paid/answer_penalty_design.md v2)
        "rag/utils/vision_rag.py": ("02c7396e62a65a01526c7e7ff83c550894bb8173e3e62e1b05feeade08d50d41", ["RC-24"]),
        "api/apps/restful_apis/chat_api.py": ("9314cce224450c17e279faa8fb204f59f870ad109d4548f4c31a69ffa6975c19",
                                              ["RC-24"]),
        "api/db/services/vision_pipeline.py": ("80d86769070ec2b54dbe255588fd83248980afcbdf47184b4a91683bdb7ba056",
                                               ["RC-24", "RC-25", "RC-29"]),
        "api/db/services/dialog_service.py": ("a0365d4191129fd87db880263dd1f4eef5062c53dfcc59f56945e4478f534111",
                                              ["RC-24", "RC-25", "RC-26"]),
        "rag/llm/chat_model.py": ("e99a532dd7e5b9631c6391cc3add62ef8669c471ec673cd621d13d9a7e49a0e4", ["RC-24"]),
        "test/unit_test/api/db/services/test_grounding_table_glue.py": (
            "d3b2e87f604a7ce83ad4e369ccdcc20c84a4dcebd8d642a6dae3654557a762d7", ["RC-24"]),
        "test/unit_test/api/db/services/test_vision_toggles.py": (
            "404e96fa0a34248ad3ab24b4e4c49d28572fd802aa4a9fcf59d6180351dcf5e9", ["RC-24"]),
        "test/unit_test/api/db/services/test_dialog_service_prompt_sanitization.py": (
            "afc7063d469d6e301741f879ed8ca9696467f425cec701371e6b3f1d6f33d1a7", ["RC-24"]),
        "test/unit_test/api/db/services/test_dialog_service_final_answer.py": (
            "2ab7b8a3a0dc1f961e45b2be75e80019d404bb683333a02805e1ac0b81e9011e", ["RC-24", "RC-25", "RC-26"]),
        "rag/prompts/vision_multimodal_grounding.md": (
            "95e50d08f54d5f69369191ae27a18aa6dac95a7b84b4e5f65a1263dfa633b954", ["RC-25"]),
        "test/unit_test/api/db/services/test_mixed_evidence_grounding.py": (
            "c8669db496eeda9a20cf654c79f596d4c02659ea730a03cbed4aabd0ace4867e", ["RC-25"]),
        "test/unit_test/api/db/services/test_dialog_service_rag_agent_messages.py": (
            "a651e32d067cf84af692879c052c8dbd100faaf7c786cdedd6d0414ad95191c9", ["RC-26"]),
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

    def test_record_lab_changes_keeps_the_fork_digest_and_refuses_bad_records(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest = self.miniature(root)
            fork = manifest["files"]["rag/example.py"]["sha256"]
            (root / "rag/example.py").write_bytes(b"from rag import helper  # lab\n")
            info = {"reason": "r", "register": ["PB-0"], "plan": "p"}
            once = vendor.record_lab_changes(root, manifest, {"rag/example.py": info})
            self.assertEqual(once["files"]["rag/example.py"]["lab_change"]["fork_sha256"], fork)
            (root / "rag/example.py").write_bytes(b"from rag import helper  # lab 2\n")
            twice = vendor.record_lab_changes(root, once, {"rag/example.py": info})
            self.assertEqual(twice["files"]["rag/example.py"]["lab_change"]["fork_sha256"], fork)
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


@unittest.skipUnless(shutil.which("git"), "git required")
class UpdateTests(unittest.TestCase):
    """The verified update action against a throwaway source repository."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.src, self.root, self.manifest = base / "src", base / "vendor", base / "manifest.json"
        self.src.mkdir()
        self.git("init", "-q")
        for name, text in {"rag/__init__.py": "", "rag/a.py": "import rag.b\n", "rag/b.py": "X = 1\n",
                           "test/unit_test/rag/test_b.py": "import rag.b\n"}.items():
            self.write(name, text)
        self.commit("one")
        self.first = self.git("rev-parse", "HEAD").strip()
        manifest = vendor.audit(self.src)
        for name in manifest["files"]:
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(self.src / name, self.root / name)
        self.manifest.write_text(vendor.render_manifest(manifest))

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

    def second_commit(self):
        self.write("rag/b.py", "X = 2\n")
        self.write("test/unit_test/rag/test_new.py", "import rag.b\n")
        self.commit("two")
        return self.git("rev-parse", "HEAD").strip()

    def run_update(self, commit, paths):
        return vendor.update(self.src, commit, paths, self.root, self.manifest)

    def snapshot(self):
        return {p.relative_to(self.root).as_posix(): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}, \
            self.manifest.read_bytes()

    def test_update_rewrites_listed_blobs_and_manifest(self):
        head = self.second_commit()
        # A dirty working tree must not leak into the vendor: only committed blobs count.
        self.write("rag/b.py", "X = 3\n")
        result = self.run_update("HEAD", ["rag/b.py", "test/unit_test/rag/test_new.py"])
        self.assertEqual(head, result["source_head"])
        self.assertEqual(b"X = 2\n", (self.root / "rag/b.py").read_bytes())
        manifest = json.loads(self.manifest.read_text())
        self.assertEqual(head, manifest["source_head"])
        self.assertEqual(5, len(manifest["files"]))
        self.assertEqual(vendor.render_manifest(manifest), self.manifest.read_text())
        self.assertFalse(any(e["dirty"] for e in manifest["files"].values()))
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
        manifest = json.loads(self.manifest.read_text())
        manifest["files"]["rag/b.py"]["lab_change"] = {"fork_sha256": manifest["files"]["rag/b.py"]["sha256"],
                                                       "plan": "p", "reason": "r", "register": ["PB-0"]}
        self.manifest.write_text(vendor.render_manifest(manifest))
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


if __name__ == "__main__":
    unittest.main()
