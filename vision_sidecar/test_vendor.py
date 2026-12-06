"""Offline integrity/import boundary checks; no fork runtime imports."""
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

import lab_imports
import vendor_tool as vendor

BASE_COMMIT = "22bb643314478d4399b6a19b410c611ae38dfbf5"
RC135_COMMIT = "20f1a44f6ec4763abce955b5fe8349f37ab953a8"
# the RC-144 port (docs/develop/audits/rc144_lab_port_20261118/port.md): its closure at the fork's follow-up commit
RC144_COMMIT = "488e7379ca3101a80f0790d9bd8e33e500ca6735"
# RC-224 (fork invariant 246): referenced answers keep their paragraph breaks (audits/rc224_vendor_20261119/)
RC224_COMMIT = "3aad236e8a8ac00a1caf285d2b42f11b8c697169"
# RC-210/212 and RC-211/218 (fork invariants 243, 245): a stream is retried only before visible output, and every
# provider stream is closed by its owner (audits/rc211_vendor_20261119/)
RC211_COMMIT = "1d2360ebc3b3f99389038d5a1dae4fc1cb107f96"
# RC-209 and RC-232a (fork invariants 250, 251): a streaming final carries the text appended after the body as
# `answer_tail`, and the grounded Stage-2 answer honours quote=False (audits/rc209_232a_vendor_20261121/)
RC232A_COMMIT = "606afdaa50519b5bdaa0de0412812e797a1ad30c"
# RC-230 (fork invariant 253): a revisable turn sends only the finished answer, which speaks the revised text
# (audits/rc230_vendor_20261122/)
RC230_COMMIT = "ef1a26db7a9f6a52d089663ecbbccdb000a706ce"
# RC-233/237 (fork invariant 254): coverage Auto answers its own map, and a detection read error is not "no domain"
# (audits/rc233_vendor_20261122/)
RC233_COMMIT = "1a9bd566059e693e39d30039947715589cc2b506"
# RC-239 (fork invariant 255): a chunk-method switch keeps the method-independent fork keys; the pin file only, the
# service hunks are part of the dataset_api_service.py lab change (audits/rc239_port_20261122/)
RC239_COMMIT = "540a3fffb8bf78d22cc49b437f67566f003f54e0"
# RC-241 (fork invariant 256): structured_citation_attribution is read through the coerced toggle state
# (audits/rc241_vendor_20261123/)
RC241_COMMIT = "c6a22f151ea84ff38d178b6947ac28a3a8424ec5"
# RC-242 (fork invariant 257): TTS speaks the whole text sentence by sentence, off the event loop
# (audits/rc242_vendor_20261123/)
RC242_COMMIT = "e71a89ee4c92a30d4ff5c895117e19600c70b34c"
# RC-243 (fork invariant 258): a provider stream read inside a non-stream call reports liveness per chunk, and tool
# rounds per reply and tool batch (audits/rc243_vendor_20261123/)
RC243_COMMIT = "c3b07bc96a6d48c6cf5d088002d634dced37f379"
# RC-244 (fork invariant 259): a cancelled thread_pool_exec drains its worker off the event loop; cancel_and_wait at
# the graphrag lock lease and the rag_agent stream finally (audits/rc244_vendor_20261124/)
RC244_COMMIT = "395392803618f08de1d1b6730e1181b8141fa0d3"
# RC-258 (fork invariant 260): the chat REST routes refuse a body carrying tools or toolcall_session; chat_api.py
# stays at base (audits/rc251_rc258_vendor_20261125/)
RC258_COMMIT = "41ef6466e46207ba52985b1b0d9cfb23a07561f5"
# RC-251 (fork invariant 261): one reasoning predicate (reasoning_enabled) for async_chat and rag_agent
# (audits/rc251_rc258_vendor_20261125/)
RC251_COMMIT = "8985087ccf55b206a7372129d296b248487771cf"
# RC-247 (fork invariant 262, 7639b5cf2 and its follow-up 121177aa2): the six vision ingestion keys follow the
# dataset, a 3-stage query asks only for vectors a collection has; vision_rag.py and dataset_api_service.py take only
# the 7639b5cf2 hunks as lab changes (audits/rc247_lab_port_20261126/)
RC247_COMMIT = "121177aa2037cf2910c8e11cfb31e91f95127d64"
# 2026-11-28 re-vendor at the fork's 317a1ee02 (batches 1-2): RC-127 keyed evidence merge (invariant 271), RC-265
# think-log sink context (274), RC-131 unscored feedback weight (265), RC-284 thread-independent lock token (282),
# with their pins; vision_pipeline.py also carries fc9848db9's backward-compatible `lexicon=None`
# (audits/vendor_1128_20261128/plan.md unit A)
VENDOR1128_COMMIT = "317a1ee0213bc66c23185f5267c1f33e67592f90"
# 2026-12-06 R1 re-vendor at the fork's de13f98db: the parser component (RC-129 c1, RC-389/393/394, RC-344, RC-408),
# RC-410 (chunk_service.py, sections.py; task_executor.py and vision_rag.py take only 5166002f3's hunks) and the
# RC-417 detector (page_orientation.py, landscape.py), with their pins (audits/r1_revendor_20261206/)
R1_COMMIT = "de13f98db067d12eaf29cdf8e9f6323d1c228a39"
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
        # design pin 2: no format-1 path survives in verify, update (load_manifest), provenance or the audit report
        # (copy is deleted, design Q2)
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
                         lambda: vendor.provenance(root, legacy), lambda: vendor.audit_report(root, "HEAD", root, legacy)):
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
    # RC-119 (update_dataset's echo guard and parent_child off object, rc119_parent_child_design.md) follows; RC-239
    # (fork 540a3fffb's two hunks on the same base, rc239_port_20261122/plan.md) joins that record, and RC-247 (fork
    # 7639b5cf2's hunks, rc247_lab_port_20261126/plan.md) joins it and records vision_rag.py (the fork blob also
    # carries c4ac83413, held at base with its test). RC-269 (fork b92b6e154's hunks, vendor_1128_20261128/plan.md
    # unit B) joins the task_executor.py and vision_rag.py records.
    # RC-135 (inv-234) is no lab change since format 2: symbol_lexicon.py (at 317a1ee02 since R-10, unit C) and its
    # test (at 20f1a44f6) are plain entries (PER_FILE_COMMITS); the stopgap record of bbecac5b5 is superseded by the
    # migration.
    # RC-139 (P-XLANG U2, audits/p_xlang_20261201/ENUMERATION.md) is the first lab change on files ahead of the base:
    # dialog_service.py (317a1ee02) and its pin file (c6a22f151) keep their PER_FILE_COMMITS commit, whose blob is the
    # recorded fork digest.
    LAB_CHANGES = {
        "api/db/services/dialog_service.py": (
            "fbc18089ae2bbb251cbe96181e070f2e7ff4d36e23eedfb2538de38ff8d497ed", ["RC-139"]),
        "test/unit_test/api/db/services/test_dialog_service_final_answer.py": (
            "9bf1d5711575e67a970d2f177c19e8579d226ee843311ac65de19e1016de3c7b", ["RC-139"]),
        "api/apps/services/dataset_api_service.py": (
            "1ed9258bdd7a118eaf991a2d8eb05c355e046f64406e1b5bc300ad17cb9f8ff2", ["RC-119", "RC-239", "RC-247"]),
        "deepdoc/parser/epub_parser.py": ("aec46be06e0b3b754ec2c9a3f22b2a9229ef3b357fedb0a1aeaa03f548bd7fc5", ["RC-49"]),
        "deepdoc/parser/pdf_parser.py": (
            "bdb497d08fd93bc3dab690caa4803bc083af1b6415497657f07a98b2c9863a1a", ["RC-128", "RC-285", "RC-329", "RC-344", "RC-408"]),
        "deepdoc/parser/text_provenance.py": (
            "8d5aed0da0384deba36deb5383be9e8454b071673173fa56bb0744f32b07553a", ["RC-128"]),
        "rag/app/naive.py": ("89431450664936ef0b64ea77881307c3752de4afcaeba68ea6d0053d1556dd77", ["RC-49"]),
        "rag/llm/cv_model.py": ("74bae051e25d4f6cec11f89a4e61c4bd65dc2dc3fe7ada7963c26d574e74ddee", ["RC-154"]),
        "rag/svr/task_executor.py": (
            "d20c0c2a785877cd5826b68e74c671ad600f1e4273abf7a2142fa33209bdaa86", ["RC-49", "RC-269", "RC-410"]),
        "rag/svr/task_executor_refactor/chunk_builder.py": (
            "d6dffe9e08f58994ba826d73572a3a2dece1e1f1fc31b7f8f264289928d7061a", ["RC-49"]),
        "rag/svr/task_executor_refactor/task_handler.py": (
            "40e2e8f6b43a91589d6528a0266ff080a21554774bb515a311c4997cbc792790", ["RC-49"]),
        "rag/utils/base64_image.py": ("edd88b0fe0bd5333c5c80e1a06db395499274b5e012f5eac445b121fd52ba3be", ["RC-49"]),
        "rag/utils/vision_rag.py": (
            "3442b036f22596af4cb50148437074711d8be167060fa398c25a63e1d157e7f8", ["RC-247", "RC-269", "RC-410"]),
        "test/unit_test/deepdoc/parser/test_pdf_garbled_detection.py": (
            "af247cef3c8a5041ddfe3585135313351e1b8f27820fffadb3d3c981246ba4f2", ["RC-128"]),
        "test/unit_test/deepdoc/parser/test_rc344_geometric_word_space.py": (
            "0d394cf8a740c35c3e37d92d4ce1706c08790b288b9a77cc0fc80cbf953407df", ["RC-344", "RC-128"]),
        "test/unit_test/deepdoc/parser/test_text_layer_space_rc129c1.py": (
            "847929571ec2aef6ac15745ce70ad1cc126d2cf1a398594e8e7d2f0b2e8ca9c3", ["RC-285", "RC-128"]),
        "test/unit_test/rag/svr/test_rc410_chunk_order.py": (
            "5ca63d48d962ebc2142e3274e3e523e2db23dd3962fb70c4a5140de132b2fa1f", ["RC-410", "RC-267"]),
        "test/unit_test/deepdoc/test_epub_images.py": (
            "9b3bf5de31bb3a9b5d7248fa32432627fa6d66f965e0ef71aa1a751d942f7319", ["RC-49"]),
        "test/unit_test/rag/svr/test_task_executor.py": (
            "506af612ced2841ec9188e7fd5b73b4302cb1a6aeadf8adeb532e4a7bb4d3709", ["RC-49"]),
        "test/unit_test/rag/utils/test_base64_image.py": (
            "daef87c1edecb68a7f6cec7fec5045d21ad27c80de09f73dac59b8c1cc304890", ["RC-49"]),
    }
    # Entries vendored from a fork commit after the base (design §2): path -> (commit, sha256 of that commit's blob).
    PER_FILE_COMMITS = {
        "test/unit_test/rag/utils/test_symbol_lexicon.py": (
            RC135_COMMIT, "133c4a61e11d624721766ca8e35d0253b3f12187abc84750eff80cf64ef66544"),
        "api/db/services/citation_attribution.py": (
            RC144_COMMIT, "4713c2a7738c3ff9b85b1de191c35e46c76c089b5d34050c69b526a8bb053db4"),
        "api/db/services/evidence_units.py": (
            RC144_COMMIT, "e7450743564002bfced2088c23969860eb9c27d629c5ab0a9fadc994e3fa2656"),
        "api/db/services/follow_up.py": (
            RC144_COMMIT, "7569affccfea7b0fd6abb374180a04b9c33032b4e2cc10aac83d38df88e68f1c"),
        "api/db/services/grounding_fragments.py": (
            RC144_COMMIT, "e6411f3386e8cd8986384bf638a0fb05e29675436968918c83091752daf9c0d2"),
        "api/db/services/grounding_waves.py": (
            RC144_COMMIT, "5148e6ac651c7647ea7d8cce3020562535364c8d435a4a81fc065b30e2f45592"),
        "api/db/services/llm_service.py": (
            RC211_COMMIT, "a9ce0495ef79813196ae5de98677a8f4f779bda8e40eb71c5d9ed60f8873877b"),
        "api/db/services/section_evidence.py": (
            RC144_COMMIT, "5fa368ab45e2b7ec3e9d33bfdb950579d70ffa3f6c88e509a4e731970644f38c"),
        "common/llm_call_kind.py": (
            RC144_COMMIT, "629826c848c4b4c9ad329c295b34798210326de168c8c8a2d73cd756b35b6d6e"),
        "common/text_repetition.py": (
            RC144_COMMIT, "d910ecb7ba1facbb9d5e2e5b727e1658899f6c2b41a82b2e48f452859100d850"),
        "common/token_utils.py": (
            RC144_COMMIT, "a9d361b6f0438bb499e2f50aac7c1cadc0e657f40efc20dbb803845152c417f4"),
        "rag/prompts/grounder_unit_locator.md": (
            RC144_COMMIT, "4fc51ed8bcdc3a1576dc7572167c97d03cea5411753df7e38795959a31c6bb8f"),
        "rag/prompts/prior_section_unit_header.md": (
            RC144_COMMIT, "e88197d02d3161b96ede73a38af34024b207a3297f3726e824a6cae3c52e91da"),
        "rag/prompts/section_note_units.md": (
            RC144_COMMIT, "2b690471a4480b5e670648ebab62fac5e2c8e83ab1bd90cbdc8a4961793f674f"),
        "rag/prompts/section_unit_block.md": (
            RC144_COMMIT, "9399729096a820b67a9118ff7c8333ed0755eb4563d84722f1381a5b2042cfa1"),
        "rag/prompts/vision_multimodal_grounding.md": (
            RC144_COMMIT, "efc5300c468e4c8ac84ff702da0a1a0cf97640c0d2bacc1fa15193d5257181de"),
        "test/unit_test/api/db/services/test_answer_faithfulness.py": (
            RC144_COMMIT, "31b6ca9a974faf2b64ba9ee5cd966dd231ed7ca36d835fe25b91cb821615b5b7"),
        "test/unit_test/api/db/services/test_citation_attribution.py": (
            RC144_COMMIT, "4eaf089ddb2fd17bf2af536c331d60aae42bd275261313c903ee10ee3012376e"),
        "test/unit_test/api/db/services/inv231_stub_turn_golden.json": (  # RC-214, at its reader's commit
            RC144_COMMIT, "c8c3c8b1935159dfb9ba552985dd6a1104b4ea9e46c532a528aebd1de5393490"),
        "test/unit_test/api/db/services/test_dialog_service_chat_tail_round3.py": (
            RC144_COMMIT, "62da1a44d28f52f5613a62cb426af93f3a65e153dc3b79354eec2273877f6677"),
        "test/unit_test/api/db/services/test_dialog_service_nonstream_first_event.py": (
            RC144_COMMIT, "d26987e52b193a832c9ba4054ada9c4feccdd9e233a46fe3cefac6ae5e3f1420"),
        "test/unit_test/api/db/services/test_follow_up_policy.py": (
            RC144_COMMIT, "61a2a0e5df4ea97cc00459c9d5554df23bde936f1dcea7e326a410399cb8e670"),
        "test/unit_test/api/db/services/test_normalize_markdown_structure.py": (  # RC-134's pins (fork 20f1a44f6)
            RC144_COMMIT, "e4a48450221c656a2d236738601d77d73b4db9f760fbbc4f53e3629ae1b1f355"),
        "test/unit_test/api/db/services/test_dialog_service_prompt_sanitization.py": (
            RC144_COMMIT, "35217e5a9d7c5f4361f0f51b81ca923c969a140baa792754c1d256787c9a7945"),
        "test/unit_test/api/db/services/test_dialog_service_use_sql_source_columns.py": (
            RC144_COMMIT, "6ea55eb7cb1f0f5f73dd09ac63bed7c413563f22e2677c59c98bf35e40d02c52"),
        "test/unit_test/api/db/services/test_grounding_route_inv231.py": (
            RC144_COMMIT, "33ef1d96eff7a1ddb7aea177beb20f6208c214fbdecb41c4e6b6b448c309a0f5"),
        "test/unit_test/api/db/services/test_mixed_evidence_grounding.py": (
            RC144_COMMIT, "b19afd3f54e4a7cb849cc98a8b3374c07a6a15757e96ef2be7ecc5ed7dab4d89"),
        "test/unit_test/api/db/services/test_rc144_answer_sites.py": (
            RC144_COMMIT, "85bfb14dfc1aea622c85c7bcc3ea126140fea2da587b0b38f13695addca06ae5"),
        "test/unit_test/api/db/services/test_section_evidence.py": (
            RC144_COMMIT, "bcecc9ca64846d0f0367503eff0c7c65e66d43b8bdba08ccbecdb1077a3791a4"),
        "test/unit_test/api/db/services/test_section_span_evidence.py": (
            RC144_COMMIT, "10e2ecb5840687a08e2effd302df3f4a066e0e51c66e07cba62124b8532ab3c5"),
        "test/unit_test/api/db/services/test_vision_page_image_docs_inv205.py": (
            RC144_COMMIT, "1ec34de89c130163960658e57dc677cee9ab544b70d68b861605fd1be430be4c"),
        "test/unit_test/common/test_text_repetition_rc144.py": (
            RC144_COMMIT, "d2aa91671f564b6c6414bb75f34adf12a5a94a1ebac2440273a3eadea891cb8d"),
        "test/unit_test/rag/llm/test_chat_model_rc144_stop.py": (
            RC144_COMMIT, "4223ae01c2567ff9c80d52426d6ad8c8861d7af4c701d57c8c05f17ce6152250"),
        "test/unit_test/rag/prompts/test_section_groups_kb_prompt.py": (
            RC144_COMMIT, "9a1d8e101a53f63246e45cea2fa116ed1a9cca089c26c8345d2070ac73b2d668"),
        # RC-216: the fork tests of code already at 488e7379c, and RC-166's unit-tree isolation (design.md).
        "test/unit_test/_db_isolation.py": (
            RC144_COMMIT, "a0a2a377de1cf3ff83d90b866e1580d1fc0cadb2293e0552fecdd6a3f39a95a7"),
        "test/unit_test/api/apps/services/test_ingest_prodbug_fixes.py": (
            RC144_COMMIT, "94b122515678753969edf537d8a708aa63e5e4fb194e77f7a89464487f57a25d"),
        "test/unit_test/api/db/services/conftest.py": (
            RC144_COMMIT, "1dd160470dd688bd4f21b64856fa1f711c02bbf88e40dccc9df29e38ace09534"),
        "test/unit_test/api/db/services/test_evidence_unit_stage2_inv231.py": (
            RC144_COMMIT, "0a58cdd5eb7c0f6725217367215529d344f73cd94c32a06526f8eff6377042c7"),
        "test/unit_test/api/db/services/test_evidence_units_inv231.py": (
            RC144_COMMIT, "4187cfc22830c54d500aacad0dae67bc1f2458f2f333c6e6456eb7bf960e34a8"),
        "test/unit_test/api/db/services/test_follow_up_units_inv231.py": (
            RC144_COMMIT, "370f36013011bd1968d65331ea774f55c89535c699e77765083ac53641d355a0"),
        "test/unit_test/api/db/services/test_grounding_admission_inv231.py": (
            RC144_COMMIT, "72fffa92e6a0bb7d559ede5222e106d7367df6b75a6b7187c776c2a6b7fcb4fa"),
        "test/unit_test/api/db/services/test_grounding_fragments_inv231.py": (
            RC144_COMMIT, "3878ed8363d36dad7fbc315d2726f4019074696c93245cd6e6f2da3fc862a223"),
        "test/unit_test/api/db/services/test_grounding_packing_inv231.py": (
            RC144_COMMIT, "67c694791e6825ac60b14a5053c45cc1129b8d9b1928932e6453446eb288e81b"),
        "test/unit_test/api/db/services/test_grounding_waves_inv231.py": (
            RC144_COMMIT, "bad921511b551113106a24d1882047fd790878b799c9e8b939803461aba820d9"),
        "test/unit_test/api/db/services/test_llm_call_kind_inv231.py": (
            RC144_COMMIT, "eb02bd8eb9c8a1f371da290a7d2625639859099824124edc4f83b052f1740e1f"),
        "test/unit_test/api/db/services/test_task_service_queue_tasks.py": (
            RC144_COMMIT, "4ae9106336205455b80f15092bdd8836b137f4e77e35b60e181fa4b4aa5c9b36"),
        "test/unit_test/api/utils/test_tenant_utils.py": (
            RC144_COMMIT, "b5df8eb36a79d9354e346641299d0eace57d2c82f7dafad20326481bb1ef1bb5"),
        "test/unit_test/conftest.py": (
            RC144_COMMIT, "04896531db8e5c490dda71c2a54dd7a31c22d1864a1e0304c7e6ec02409eca5c"),
        "test/unit_test/rag/advanced_rag/knowlege_compile/test_wiki_incremental.py": (
            RC144_COMMIT, "1e21e6a3ed77af66d1d1869403f1a4351bd68e1b1ea91d8318212941f75bedb8"),
        "test/unit_test/rag/graphrag/test_extractor_reliability.py": (
            RC144_COMMIT, "9b5b6143d911e8e9cd59b561494d31d4025266501a194c5e5c86038a7916f758"),
        "test/unit_test/rag/prompts/test_kb_prompt_metadata.py": (
            RC144_COMMIT, "7d82b4e1d528515fb199a226f328c28ebccc2f13e25ea39a193d163db940aa68"),
        "test/unit_test/rag/svr/task_executor_refactor/test_dataflow_service.py": (
            RC144_COMMIT, "584aa853b62ba63e936d995493dc60353dec122eae817fc902c347e124d7fa21"),
        "test/unit_test/rag/svr/task_executor_refactor/test_post_processor.py": (
            RC144_COMMIT, "584042904332100707815a8fb08c8feed5502a84fbd3b36e3ef75fedac97ca53"),
        "test/unit_test/rag/svr/task_executor_refactor/test_task_handler.py": (
            RC144_COMMIT, "f3266a715d02d1ad8e183e08d152f6354c5af1872dbde107c71de1027272bc18"),
        "test/unit_test/rag/test_visual_graph_harvest.py": (
            RC144_COMMIT, "13e549eb20dde8ea829e192983edbf945f91ea1c1b7de8030af0ad2bbf182b45"),
        "test/unit_test/rag/utils/test_heading_prefix_sparse_reconcile.py": (
            RC144_COMMIT, "66e76b71ce49cf9d49ecb50772f16ee738796a99911938db871da4aae64e02f2"),
        "test/unit_test/rag/utils/test_text_sparse_migration.py": (
            RC144_COMMIT, "86d008b4d2bf913c4e86fc5647049a7ffe93de5913c45e3c2745d907cbe11b69"),
        "test/unit_test/test_db_isolation_rc166.py": (
            RC144_COMMIT, "1c3ade577c2d4bbb67acc1b605703f7701def7e3d06671053af984d45f765455"),
        "test/unit_test/api/db/services/test_strip_fallback_answer_rc224.py": (
            RC224_COMMIT, "35559fc4dbf91d180963ac60bf3e878a2d1ead8f4c7b29000189d45566d294ca"),
        "agent/component/agent_with_tools.py": (
            RC211_COMMIT, "680ccb7201096cb0f3e3405b9071589444575cf699e65db7472259a612d71744"),
        "agent/component/llm.py": (
            RC211_COMMIT, "79a7fa96253e9640495d280146d6709be583fe237b3d9cb5d2ba133cee5fbd42"),
        "agent/component/message.py": (
            RC211_COMMIT, "99af6c247a6d9f6e6269fef58d1e5d80de3dd988586f5c00d461da9de0345446"),
        "api/apps/services/provider_api_service.py": (
            RC211_COMMIT, "461a2f7cbf1c8a1d190a1367c4c0b37659662ce5270d5c585d7680a368454227"),
        "rag/advanced_rag/harness/stats.py": (
            RC211_COMMIT, "2e01d9e204ef93a92b7dd778a20896a0260467c5a801e14dd09a72f5858fc068"),
        "test/unit_test/agent/component/test_stream_close_rc211.py": (
            RC211_COMMIT, "511a34fe49f970fa512c43b823bc3ea676845a3095c4fc38b1640686c81fe044"),
        "test/unit_test/rag/llm/test_chat_model_rc210_stream_retry.py": (
            RC211_COMMIT, "e47f38cd60eab0687eb0ff94469f95b7edbf3f55d3b3fa06ddd75eda5160ec10"),
        "test/unit_test/rag/llm/test_chat_model_rc211_stream_close.py": (
            RC211_COMMIT, "3d19a102d5af5a0da965124d188762aa4d220d7089466905f4b81db4431fda7f"),
        "api/apps/restful_apis/openai_api.py": (
            RC232A_COMMIT, "0b7cd48faf109be6357c0ed0097009f978d0c7b8f28433a2e669e8bdbf1ca217"),
        "api/db/services/answer_faithfulness.py": (
            RC232A_COMMIT, "2b28b39c4645f6b75719faa617dba732ffea389d8ef8552f115661f6f767f7c5"),
        "rag/prompts/answer_revision.md": (
            RC232A_COMMIT, "37a7bad4d25e3894759d9f490be22cc24b4920bf78ebdd8bfa671f0f1aa0516f"),
        "rag/prompts/generator.py": (
            RC232A_COMMIT, "60e44ea47fd60b918f9b41b0765afe729e5f748b7d3ec9295749020a9a08cfdb"),
        "rag/prompts/grounded_evidence_with_prior.md": (
            RC232A_COMMIT, "5bfaf8aa0c01129f77b876857cb05ced3feff095b1181b15136a51b38152a5a6"),
        "rag/prompts/vision_grounded_answer.md": (
            RC232A_COMMIT, "76034466e756d7d26afa412e9c779ebbd7e9b5943298b08e18ecb1b8d825a4da"),
        "test/unit_test/api/apps/restful_apis/test_openai_stream_no_duplicate.py": (
            RC232A_COMMIT, "110b3087629ac6030bd40ce9a30d9e0a77914ea06072d759403dc5108812ab02"),
        "test/unit_test/api/db/services/test_rc209_answer_tail.py": (
            RC232A_COMMIT, "8e927bb6ffe0a9c44388a02535f91d442420b48555f65c8465d66a077f218c65"),
        "test/unit_test/api/db/services/test_rc232a_quote_off_grounded.py": (
            RC232A_COMMIT, "a5348d9e0b8969db3c49934e2bbe639f2c4c8ba48d5f2879af7456bb0c584dab"),
        "test/unit_test/api/db/services/test_rc230_revision_stream.py": (
            RC230_COMMIT, "2560e27b876116b02d11f24342cdb20f95d4effdd0e9c4811087472f35b9d924"),
        "rag/utils/corpus_coverage.py": (
            RC233_COMMIT, "8b31bab5f466ebf072516007f563d2dca6781351ae48d0f929d26b475763496d"),
        "test/unit_test/api/apps/services/test_dataset_api_service.py": (
            RC247_COMMIT, "f44fda138d9a7603ac50063621b4fce7d3617fb859ea62a3c08057cd5a201fb7"),
        "api/db/services/vision_toggles.py": (
            RC241_COMMIT, "0cd5e51fe1b54ea4797954c21810fbc213dd6666a1d00bf13ca569070ebd200e"),
        "test/unit_test/api/db/services/test_dialog_service_final_answer.py": (
            RC241_COMMIT, "9bf1d5711575e67a970d2f177c19e8579d226ee843311ac65de19e1016de3c7b"),
        "test/unit_test/api/db/services/test_vision_toggles.py": (
            RC241_COMMIT, "908799e6c8e0d108e54b207ddcb19d5c650b5de61bc7eae0939776be1ee6289d"),
        "agent/canvas.py": (
            RC242_COMMIT, "a1615733506dffecc28f7d04ec51fb527113328fc61dec60d83eee7d2aeb9e18"),
        "rag/utils/tts_cache.py": (
            RC242_COMMIT, "97f11d1233031a0b25120442d279e3f694eff9776cc7d889bd6e138eae1ca7ca"),
        "test/unit_test/agent/test_canvas_at_split.py": (
            RC242_COMMIT, "fe318435defff0cc7f5d0dca5a3e3f5abc4fea1774f48d71deade34d80b9f4b5"),
        "test/unit_test/agent/test_canvas_batch_readiness.py": (
            RC242_COMMIT, "d157d1c9c23cf5fbf887ecdb640b2a0023f540094b056147962fa3d8b6539ab7"),
        "test/unit_test/agent/test_canvas_session_reset.py": (
            RC242_COMMIT, "4dd42a6d89ee932d88ba8a84b8ee4c8b6d7be555c00683e92f0904ad2045c0f7"),
        "test/unit_test/agent/test_graph_load_missing_path.py": (
            RC242_COMMIT, "d302934f00514a73d234b7549456840b28a526df1c294db4c1615735138d4df3"),
        "test/unit_test/api/db/services/test_gaussdb_dialog_sql.py": (
            RC242_COMMIT, "faeaa2ac6fc68390a47cd16bcc271913360b1b8d5dfa856f658e85aada393e12"),
        "test/unit_test/api/db/services/test_rc242_tts_sentences.py": (
            RC242_COMMIT, "f5db337c2e747bf1a805dd1075873cc16c8310006da3f295ea1aad70b4a05c22"),
        "rag/llm/chat_model.py": (
            RC243_COMMIT, "3888a8fc2e48ecd240233a69bfc294bf35d8c6f39d854c9efd6e58d7261b1780"),
        "test/unit_test/rag/llm/test_rc243_guarded_liveness.py": (
            RC243_COMMIT, "aaf1790523f608648ba7be401039eda49a15e799f7c9b6a58b0bf5e75229eca4"),
        "test/unit_test/common/test_misc_utils.py": (
            RC244_COMMIT, "3a05c7cd52217324a76b45b8fa1aac8bcf47743ef3c8e5ff01aa117ccdbd9332"),
        "api/apps/restful_apis/bot_api.py": (
            RC258_COMMIT, "b2cdbf5d4b57d62df9912b174cd7f5c9333921792bd3dff96caf56742b277355"),
        "api/utils/chat_request_refusals.py": (
            RC258_COMMIT, "f47176d7c3ec4aca603f34442855059b477efb1c220e90a52b6764eeede6dc8a"),
        "test/unit_test/api/apps/restful_apis/test_rc258_refuse_client_tools.py": (
            RC258_COMMIT, "1b7c127082cbc2d14836fafcb10aae020f135771f89a01a981c9d4be0e0aa277"),
        "test/unit_test/api/db/services/test_rc251_reasoning_predicate.py": (
            RC251_COMMIT, "059b49a4179c664f1c1ca39797b85796998b4f0301cc8de72493e610ae040f8d"),
        "rag/svr/task_executor_refactor/artifact_enrichment.py": (
            RC247_COMMIT, "9d321761af50fd13d0b162d6e6333022838d4158d1bf18f9a9a3ba5667d3f958"),
        "rag/utils/qdrant_conn.py": (
            RC247_COMMIT, "809a36d777af0110e7d60e201efbfa2a8e821560f2f2c3b108979c5e59f778e4"),
        "scripts/backfill_vision_frames.py": (
            RC247_COMMIT, "2f5e2932e7d910f41036426470d8ff0983135a04d3632f4a2f347c4ad2632dad"),
        "scripts/backfill_vision_structural.py": (
            RC247_COMMIT, "754a49d79c94f9bd9f834a7802036300687e4295244f17e0a8c8f5f5a4efef8a"),
        "test/unit_test/api/apps/services/test_rc247_stage_guard.py": (
            RC247_COMMIT, "7eed5856b638b1ec856b69185a1f53b7d2f948158c849956dcde652b0122c625"),
        "test/unit_test/api/apps/services/test_settings_prodbug_fixes.py": (
            RC247_COMMIT, "9c616693615fb08cf82b4405cea39bbbcab2ad5974109561b2103e1007db526f"),
        "test/unit_test/rag/svr/test_backfill_vision_structural_inv208.py": (
            RC247_COMMIT, "634f99b67e7135878c3eee12983351ce2c383b23cc55d8e59e7b34f26dc1b370"),
        "test/unit_test/rag/utils/test_qdrant_conn.py": (
            RC247_COMMIT, "3df0bad1c20fe8fa44f0ebd944238a19672c64e80a1e9c5fca93a13cedd7208c"),
        "test/unit_test/rag/utils/test_rc247_query_vectors.py": (
            RC247_COMMIT, "1fda66fb5241e68f4ff3fc6feff46cf9752a31f70dd779db80949467653afab5"),
        "api/db/services/chunk_feedback_service.py": (
            VENDOR1128_COMMIT, "aea6653a2348f0887dbacd38cdbedbaaaf940af9ad6dacacb5e221d62634dee4"),
        "api/db/services/dialog_service.py": (
            VENDOR1128_COMMIT, "fbc18089ae2bbb251cbe96181e070f2e7ff4d36e23eedfb2538de38ff8d497ed"),
        "api/db/services/vision_pipeline.py": (
            VENDOR1128_COMMIT, "2a233de0e0428573077bff9e2bf380f07cbd781f8a477bbd5626ef69e2a1da25"),
        "rag/advanced_rag/think_log.py": (
            VENDOR1128_COMMIT, "a5cffaa6163fc142f0f23283b657d5c4208c262138f27b5f68376f845815ad33"),
        "rag/utils/redis_conn.py": (
            VENDOR1128_COMMIT, "94e991068aab2756a709a4cd5d9b1a1dbe9caac54c984e5fb27e0f6662725469"),
        "test/unit_test/api/db/services/test_chunk_feedback_unscored_rc131.py": (
            VENDOR1128_COMMIT, "6f2711b990374c52bba470de06a31316e64122b0fd594345b99ddd3d28ee9a73"),
        "test/unit_test/api/db/services/test_dialog_service_rag_agent_messages.py": (
            VENDOR1128_COMMIT, "e614dcf9629be118e92a376be166d0b8cbcc664d63389508aae4aeea2e709aa9"),
        "test/unit_test/api/db/services/test_evidence_header_anchor_rc127.py": (
            VENDOR1128_COMMIT, "ae77296d9ac27dd02d7876a7f171db19c5566a8dcb4efe36bb3229813c6bbc01"),
        "test/unit_test/rag/advanced_rag/test_rc265_think_log_sink_context.py": (
            VENDOR1128_COMMIT, "fc3506d4c13ddbd5657948b5ba24090c4b9c8d260b4716c3ea9300ffd7690f9f"),
        "test/unit_test/rag/utils/test_rc284_lock_token_threads.py": (
            VENDOR1128_COMMIT, "ef86b5b7819cebdea234ca8f75cf89062145ac6c299a488532b2719f5330190b"),
        # unit A, RC-284's test_lock_lease.py stub (b92b6e154) at the fork blob: it also carries 32e0cbfe3's RC-263/264
        # lease cases, so the GraphRAG lease chain moves with it (index.py, utils.py with 71044b47b's RC-259 soft
        # sites, misc_utils.py's gather_settled), with the fork's RC-259 graphrag pins
        "common/misc_utils.py": (
            VENDOR1128_COMMIT, "095fab14351a24d3de9f424fcbc1c21ef5eab24e9108a5dcee788f2fdd417f2a"),
        "rag/graphrag/general/index.py": (
            VENDOR1128_COMMIT, "e8cc0a7234054bc70cffdcef46b24638fe63667c22e68eb8e05eeabbfe1b383e"),
        "rag/graphrag/utils.py": (
            VENDOR1128_COMMIT, "f0a8895e510041801a937a04fbecd7a326aaa034b1bfdc43f9030ff3ace30c03"),
        "test/unit_test/common/test_rc259_gather_settled.py": (
            VENDOR1128_COMMIT, "7bc89055636aabe5ef4f0fb8d87dac09474aec6f4b2feba898169efab031ad99"),
        "test/unit_test/rag/graphrag/test_lock_lease.py": (
            VENDOR1128_COMMIT, "c27146e14f804db73280b6783d9e0292a3968363ab3d15a1bed6becaf99fa36d"),
        "test/unit_test/rag/graphrag/test_rc259_soft_sites_graphrag.py": (
            VENDOR1128_COMMIT, "1631d0862c4c928a6fde5533e7fb4cb7d7232348767bb1f10693423856e945c1"),
        # unit B (RC-269): the fork's pin, and the RC-247 ingest-key test whose o7 cells b92b6e154 moved
        "test/unit_test/rag/svr/test_rc247_ingest_keys.py": (
            VENDOR1128_COMMIT, "9eed48d7427f163eda1ca7c0dde95d72c4a3d4327470d3f3cadc5603655e9338"),
        "test/unit_test/rag/svr/test_rc269_dataset_defaulted_keys.py": (
            VENDOR1128_COMMIT, "c26a553e15623783b4538810762ebfa509909b61dc0ee2561ed73ab93e999930"),
        # unit C (R-10, fork fc9848db9): a symbol-map location that cannot be listed is a failed read, not "no map"
        "api/apps/restful_apis/coverage_api.py": (
            VENDOR1128_COMMIT, "4da5d7eca7017271c32b6b7790eaf780a61d557518e71699d119240324f4e1fe"),
        "rag/utils/symbol_lexicon.py": (
            VENDOR1128_COMMIT, "e0ab9ea6bfbdeca5811e5c62027ac93203cccbc0aebc21f8416c41f55bde1445"),
        "test/unit_test/api/apps/restful_apis/test_coverage_rc233_237.py": (
            VENDOR1128_COMMIT, "e2d530bd0fb63b621e04fe9232ef5f8db2328b953d70f893160d5b7d6c00b00d"),
        "test/unit_test/rag/utils/test_symbol_map_listing_r10.py": (
            VENDOR1128_COMMIT, "a467aa75ffd241c6256f59cdc9ffa34f1cd0a053b8ece08e33e66b073a527b36"),
        # R1 (fork de13f98db); the pdf_parser/naive/garbled-test and three pin entries are lab changes (LAB_CHANGES)
        "deepdoc/parser/figure_parser.py": (
            R1_COMMIT, "26fe175640a70f516cc14def4dbabc2263b00541ce6449ee684770d384fce2e9"),
        "deepdoc/parser/landscape.py": (
            R1_COMMIT, "4668c946290588fb0818a668a1ab2b07688efb027bb98eeed2d06839e8b9a946"),
        "deepdoc/parser/mineru_parser.py": (
            R1_COMMIT, "8174043f855a00fa252782cef62a1196b7b534bb561f196bf627c13a8555e884"),
        "deepdoc/parser/pdf_parser.py": (
            R1_COMMIT, "bdb497d08fd93bc3dab690caa4803bc083af1b6415497657f07a98b2c9863a1a"),
        "deepdoc/vision/layout_recognizer.py": (
            R1_COMMIT, "7f8c0c99f22290d2e6fad2d43cb41b1194e15211bac8acefad550ae2dafaa4ea"),
        "rag/app/book.py": (
            R1_COMMIT, "8e7ecfb49558788e18aff15a9d7639600c493648e2d8aab312b1a90240c037bd"),
        "rag/app/manual.py": (
            R1_COMMIT, "ba7c8b13b4ba04fa161a0a27fafa73e94a4952a1b9afcebfbfe9f46ee85fe6f6"),
        "rag/app/naive.py": (
            R1_COMMIT, "89431450664936ef0b64ea77881307c3752de4afcaeba68ea6d0053d1556dd77"),
        "rag/app/paper.py": (
            R1_COMMIT, "ba179c722863eeaaa153abc377ef2039de8e454821d07af0be0d8cf164779c57"),
        "rag/nlp/__init__.py": (
            R1_COMMIT, "3b3ca6e281ddc1c1dd5aa6506a5ef663fae0de547f5ab0b11e8f5ad583ddc1f7"),
        "rag/svr/task_executor_refactor/chunk_service.py": (
            R1_COMMIT, "0ac7993b989427082ccc0820e738d65ee6356b85cd50f5e2ec9fec034825a6f7"),
        "rag/utils/page_orientation.py": (
            R1_COMMIT, "7bee4d7d412ee9c9d7eb1593b9fa8483ffb4752189f6bd15a10db4630424e996"),
        "rag/utils/sections.py": (
            R1_COMMIT, "7ddd9d3d989e6591fc3c95cd9b6d7a5d90842b4760d11d6e86af4650df19e264"),
        "test/unit_test/deepdoc/parser/test_pdf_garbled_detection.py": (
            R1_COMMIT, "af247cef3c8a5041ddfe3585135313351e1b8f27820fffadb3d3c981246ba4f2"),
        "test/unit_test/deepdoc/parser/test_pdf_parser_table_coordinates.py": (
            R1_COMMIT, "f75e98780c883c815022d4b6700fd8489486a7e6ac33f3d8fc838bc272f58afc"),
        "test/unit_test/deepdoc/parser/test_rc344_geometric_word_space.py": (
            R1_COMMIT, "0d394cf8a740c35c3e37d92d4ce1706c08790b288b9a77cc0fc80cbf953407df"),
        "test/unit_test/deepdoc/parser/test_rc408_wrap_separator.py": (
            R1_COMMIT, "1b21a8147033731f7872ad3542bb71abb4eaae6405a871f4a8e89f143a024176"),
        "test/unit_test/deepdoc/parser/test_text_layer_space_rc129c1.py": (
            R1_COMMIT, "847929571ec2aef6ac15745ce70ad1cc126d2cf1a398594e8e7d2f0b2e8ca9c3"),
        "test/unit_test/deepdoc/vision/test_rc389_placeholder_page_number.py": (
            R1_COMMIT, "0da767d716b43ea4d5e7d42e3c808f69484f721a93ca98546bfe4d914839e160"),
        "test/unit_test/rag/svr/test_rc410_chunk_order.py": (
            R1_COMMIT, "5ca63d48d962ebc2142e3274e3e523e2db23dd3962fb70c4a5140de132b2fa1f"),
        "test/unit_test/rag/test_naive_dispatch.py": (
            R1_COMMIT, "c3368bc6a09f3c3d9054516c99a79a1d0ec71afbf004a164ac756fbc320c2f8e"),
        "test/unit_test/rag/test_rc394_context_page_base.py": (
            R1_COMMIT, "81cb7aeec0f6bc1ed79307805f0e3e6771f4d0d0a16aa98a089ea95c484d80d2"),
        "test/unit_test/rag/utils/test_sideways_detector_inv316.py": (
            R1_COMMIT, "5f14c68cbe9ddcd975d6622cbc43736e9f46aed70d3bb817ffc526de4d180a75"),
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
            commit = self.PER_FILE_COMMITS[name][0] if name in self.PER_FILE_COMMITS else BASE_COMMIT
            self.assertEqual(manifest["files"][name]["commit"], commit, name)

    def test_per_file_commits_are_exactly_the_recorded_ones(self):
        # design pin 18: the RC-135 pair are plain entries at 20f1a44f6 and the RC-144 closure at 488e7379c;
        # everything else sits at the base. A lab change among them (LAB_CHANGES) keeps its commit's blob digest as
        # its fork digest; every other entry is that blob.
        manifest = json.loads((vendor.BASE / "manifest.json").read_text())
        ahead = {n: e for n, e in manifest["files"].items() if e["commit"] != manifest["source_head"]}
        self.assertEqual(set(ahead), set(self.PER_FILE_COMMITS))
        for name, (commit, digest) in self.PER_FILE_COMMITS.items():
            entry = ahead[name]
            blob = entry["lab_change"]["fork_sha256"] if name in self.LAB_CHANGES else entry["sha256"]
            self.assertEqual({"commit": commit, "sha256": digest}, {"commit": entry["commit"], "sha256": blob}, name)
            if name not in self.LAB_CHANGES:
                self.assertNotIn("lab_change", entry, name)

    # The static-import closure residue of the base tree (design §4.1, pin 21a): violations the fork carries at
    # 22bb643, as (rule, importer, importee, name, detail) -> count. RC-140: ensure_mistral_ocr_from_env (2 sites);
    # RC-141: the skill generator's RAPTOR constructor keywords; the graphrag smoke scripts and a wiki test import
    # names their importees no longer define; the two missing_local_imports gaps (counted per import site). The call
    # key carries the violation and the names involved, never the importee's parameter list (review r1 F1).
    # Any change is a reviewed edit here. U0 (fork de13f98db): the RAPTOR keyword is resolved; the two accepted
    # keys are checker false positives, ENUMERATION.md §3 R2 / sol r2 F6 (a hasattr-guarded attribute; a positional
    # call under pytest.raises(TypeError)).
    CLOSURE_RESIDUE = {
        ("attribute", "test/unit_test/api/db/services/test_rc267_u8_settle_gate.py", "api/db/services/document_service.py",
         "TaskService", ""): 1,
        ("call", "test/unit_test/rag/utils/test_rc267_vision_collection_names.py", "rag/utils/vision_rag.py",
         "vision_index_name", "too many positional arguments (3 given)"): 1,
        ("module", "deepdoc/vision/layout_recognizer.py", "deepdoc.vision.dla_cli", "", ""): 1,
        ("module", "rag/llm/chat_model.py", "rag.svr.jina_server", "", ""): 2,  # two import sites (review r1 F6)
        ("name", "rag/app/naive.py", "api/db/joint_services/tenant_model_service.py", "ensure_mistral_ocr_from_env", ""): 1,
        ("name", "rag/flow/parser/parser.py", "api/db/joint_services/tenant_model_service.py", "ensure_mistral_ocr_from_env", ""): 1,
        ("name", "rag/graphrag/general/smoke.py", "rag/graphrag/general/index.py", "update_graph", ""): 1,
        ("name", "rag/graphrag/general/smoke.py", "rag/graphrag/general/index.py", "with_community", ""): 1,
        ("name", "rag/graphrag/general/smoke.py", "rag/graphrag/general/index.py", "with_resolution", ""): 1,
        ("name", "rag/graphrag/light/smoke.py", "rag/graphrag/general/index.py", "update_graph", ""): 1,
        ("name", "test/unit_test/rag/advanced_rag/knowlege_compile/test_wiki_incremental.py",
         "rag/advanced_rag/knowlege_compile/structure.py", "CONCEPT_MIN_CLAIMS", ""): 1,
        ("name", "test/unit_test/rag/advanced_rag/knowlege_compile/test_wiki_incremental.py",
         "rag/advanced_rag/knowlege_compile/structure.py", "CONCEPT_MIN_SOURCES", ""): 1,
    }

    def test_real_tree_closure_residue_is_exactly_the_recorded_one(self):
        # design pin 21a: the residue multiset of the vendored tree; agent/component/__init__.py exports dynamically
        manifest = json.loads((vendor.BASE / "manifest.json").read_text())
        closure = vendor.closure(lab_imports.VENDOR, sorted(manifest["files"]))
        self.assertEqual(self.CLOSURE_RESIDUE, closure.violations)
        record = closure.record()
        self.assertIn("agent/component/__init__.py", record["dynamic_exporters"])
        self.assertEqual(["rag/app/resume.py"], record["dynamic_prompt_loads"])
        self.assertGreater(record["checked_calls"], 1000)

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

    def test_test_data_allowlist(self):
        """RC-214: JSON test data under the test roots and test/fixtures/, and the scripts the vendored tests read."""
        for name in ("test/unit_test/api/db/services/inv231_stub_turn_golden.json", "test/fixtures/term_weight_oov.json",
                     "test/fixtures/mineru/bmw_page_chrome_content_list.json", "test/fixtures/a/b.json",
                     "scripts/audit_vision_image_refs.py", "scripts/purge_undeclared_metadata.py",
                     "scripts/backfill_text_provenance.py", "docker/jina_runtime/server.py",
                     *(root + "/x.json" for root in vendor.TEST_ROOTS)):
            self.assertTrue(vendor.safe_name(name), name)
        for name in ("test/fixtures/a.pdf", "test/unit_test/rag/a.txt", "test/x.json", "test/unit_test_x/a.json",
                     "test/unit_test/a.json", "test/unit_test/unlisted/a.json", "test/fixtures_x/a.json",
                     "test/benchmark/eval_floors.json", "test/fixtures/secrets/a.json", "rag/a.json", "docker/x.py",
                     "docker/jina_runtime/other.py", "docker/jina_runtime/server.py.bak"):
            self.assertFalse(vendor.safe_name(name), name)

    def test_unit_tree_isolation_allowlist(self):
        """RC-216: RC-166's isolation module and its pins, by name; the rest of test/unit_test/ stays closed."""
        for name in ("test/unit_test/_db_isolation.py", "test/unit_test/test_db_isolation_rc166.py"):
            self.assertTrue(vendor.safe_name(name), name)
        for name in ("test/unit_test/other.py", "test/unit_test/benchmark/test_x.py",
                     "test/unit_test/jina_runtime/test_x.py", "test/unit_test/_db_isolation.py.bak",
                     "test/benchmark/eu_harness/checks.py"):
            self.assertFalse(vendor.safe_name(name), name)

    def test_unit_conftest_and_its_isolation_module_move_together(self):
        """RC-216: the root conftest loads _db_isolation.py by path, which neither the closure nor `dependencies` sees."""
        files = json.loads((vendor.BASE / "manifest.json").read_text())["files"]
        conftest, isolation = files["test/unit_test/conftest.py"], files["test/unit_test/_db_isolation.py"]
        self.assertEqual(conftest["commit"], isolation["commit"])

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
        if self.FILES:
            self.bootstrap(self.FILES)

    def bootstrap(self, files):
        """Commit `files` as the first commit and vendor it: the manifest's base."""
        for name, text in files.items():
            self.write(name, text)
        self.first = self.commit("one")
        self.branch = self.git("rev-parse", "--abbrev-ref", "HEAD").strip()
        manifest = vendor.audit(self.src)
        for name in manifest["files"]:
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(self.src / name, self.root / name)
        self.save(manifest)
        return self.first

    def second(self, files, delete=(), message="two"):
        for name, text in files.items():
            self.write(name, text)
        for name in delete:
            (self.src / name).unlink()
        return self.commit(message)

    def lab_change(self, name, text):
        """Record a lab edit of the vendored `name` (the fork digest stays the first commit's blob)."""
        (self.root / name).write_text(text)
        self.save(vendor.record_lab_changes(self.root, self.load(), {name: {"reason": "r", "register": ["PB-0"], "plan": "p"}}))

    def run_update(self, commit, paths, all_files=False, retire=(), **decisions):
        return vendor.update(self.src, commit, paths, self.root, self.manifest, all_files, retire, **decisions)

    def refuses(self, pattern, commit, paths, all_files=False, retire=(), **decisions):
        """The update is refused with `pattern` and leaves vendor and manifest byte-identical."""
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, pattern) as caught:
            self.run_update(commit, paths, all_files, retire, **decisions)
        self.assertEqual(before, self.snapshot())
        return str(caught.exception)

    def cli(self, *argv):
        """main() in-process with this vendor as BASE/vendor: (exit code, stdout, stderr)."""
        out, err, code = io.StringIO(), io.StringIO(), 0
        real_base, real_argv = vendor.BASE, sys.argv
        vendor.BASE, sys.argv = Path(self.tmp.name), ["vendor_tool.py", *argv]
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                vendor.main()
        except SystemExit as exit:
            code = exit.code
        finally:
            vendor.BASE, sys.argv = real_base, real_argv
        return code, out.getvalue(), err.getvalue()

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
    """The per-file update (design §3.1) against a throwaway source repository."""

    def second_commit(self):
        return self.second({"rag/b.py": "X = 2\n", "test/unit_test/rag/test_new.py": "import rag.b\n"})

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

    def test_per_file_update_moves_only_the_named_files(self):
        # design pin 3: rag/a.py and rag/b.py both differ at two; only rag/b.py moves, source_head stays
        two = self.second({"rag/a.py": "import rag.b\nA = 2\n", "rag/b.py": "X = 2\n"})
        self.write("rag/b.py", "X = 3\n")  # a dirty working tree never leaks: only committed blobs count
        result = self.run_update("HEAD", ["rag/b.py"])
        self.assertEqual({"source_head": self.first, "updated": ["rag/b.py"], "new": [], "retired": [], "unchanged": []},
                         {k: result[k] for k in ("source_head", "updated", "new", "retired", "unchanged")})
        self.assertEqual([], result["closure"]["introduced"])
        self.assertEqual(b"X = 2\n", (self.root / "rag/b.py").read_bytes())
        self.assertEqual(b"import rag.b\n", (self.root / "rag/a.py").read_bytes())
        manifest = self.load()
        self.assertEqual(vendor.render_manifest(manifest), self.manifest.read_text())
        self.assertEqual(self.first, manifest["source_head"])
        self.assertEqual({"commit": two, "sha256": vendor.sha(b"X = 2\n"), "bytes": 6}, manifest["files"]["rag/b.py"])
        self.assertEqual({"commit": self.first, "sha256": vendor.sha(b"import rag.b\n"), "bytes": 13}, manifest["files"]["rag/a.py"])
        self.assertTrue(all("dirty" not in e for e in manifest["files"].values()))
        self.assertEqual(4, vendor.verify(self.root, manifest)["files"])
        # naming every file per path still leaves the base where it is
        result = self.run_update("HEAD", list(self.FILES))
        self.assertEqual(self.first, result["source_head"])
        self.assertEqual(["rag/__init__.py", "rag/a.py", "test/unit_test/rag/test_b.py"], result["updated"])
        self.assertEqual(["rag/b.py"], result["unchanged"])
        manifest = self.load()
        self.assertEqual(self.first, manifest["source_head"])
        self.assertTrue(all(e["commit"] == two for e in manifest["files"].values()))

    def test_whole_tree_update_moves_the_base(self):
        # design pin 4: --all sets every commit and source_head to the commit; a vendored file absent there refuses
        two = self.second({"rag/a.py": "import rag.b\nA = 2\n", "rag/b.py": "X = 2\n"})
        result = self.run_update("HEAD", [], all_files=True)
        self.assertEqual(two, result["source_head"])
        self.assertEqual(sorted(self.FILES), result["updated"])  # every record moves to two, bytes changed or not
        self.assertEqual([], result["unchanged"])
        manifest = self.load()
        self.assertEqual(two, manifest["source_head"])
        self.assertTrue(all(e["commit"] == two for e in manifest["files"].values()))
        self.second({}, delete=["rag/a.py"], message="three")
        self.refuses("Vendored file missing from commit: \\['rag/a.py'\\]", "HEAD", [], all_files=True)
        with self.assertRaisesRegex(ValueError, "--all takes no --path"):
            self.run_update("HEAD", ["rag/b.py"], all_files=True)

    def test_a_new_entry_is_added_at_the_commit(self):
        # design pin 5: a path absent from the manifest and present at two becomes an entry at two
        two = self.second_commit()
        result = self.run_update("HEAD", ["test/unit_test/rag/test_new.py"])
        self.assertEqual(["test/unit_test/rag/test_new.py"], result["new"])
        self.assertEqual([], result["updated"])
        manifest = self.load()
        self.assertEqual({"commit": two, "sha256": vendor.sha(b"import rag.b\n"), "bytes": 13},
                         manifest["files"]["test/unit_test/rag/test_new.py"])
        self.assertEqual(self.first, manifest["files"]["rag/b.py"]["commit"])  # the unlisted change at two stays out
        self.assertEqual(5, vendor.verify(self.root, manifest)["files"])

    def test_a_lab_change_the_fork_moved_needs_the_retire_flag(self):
        # design pin 6a (R2-5): the fork blob at two differs from fork_sha256
        self.lab_change("rag/b.py", "X = 1  # lab\n")
        two = self.second_commit()
        self.refuses("Lab-changed file needs an explicit decision: rag/b.py \\(register PB-0\\): the fork moved it at %s; "
                     "re-run with --retire-lab-change rag/b.py" % two, "HEAD", ["rag/b.py"])
        self.refuses("Lab-changed file needs an explicit decision: rag/b.py", "HEAD", [], all_files=True)
        self.refuses("--retire-lab-change names a path the update does not take: \\['rag/b.py'\\]", "HEAD",
                     ["test/unit_test/rag/test_new.py"], retire=["rag/b.py"])
        result = self.run_update("HEAD", ["rag/b.py"], retire=["rag/b.py"])
        self.assertEqual(["rag/b.py"], result["retired"])
        self.assertEqual({"commit": two, "sha256": vendor.sha(b"X = 2\n"), "bytes": 6}, self.load()["files"]["rag/b.py"])
        self.assertEqual(b"X = 2\n", (self.root / "rag/b.py").read_bytes())
        # the argparse shape of the same rule
        cli = subprocess.run([sys.executable, "-B", str(vendor.BASE / "vendor_tool.py"), "update", "--source", str(self.src),
                              "--commit", "HEAD", "--path", "rag/a.py", "--retire-lab-change", "rag/b.py",
                              "--manifest", str(self.manifest)], capture_output=True, text=True)
        self.assertEqual(2, cli.returncode)
        self.assertIn("--retire-lab-change names a path not given as --path", cli.stderr)

    def test_a_lab_change_the_fork_left_alone_keeps_its_bytes(self):
        # design pin 6b: the fork blob at two equals fork_sha256; the lab bytes and record stay, commit moves
        self.lab_change("rag/b.py", "X = 1  # lab\n")
        record = self.load()["files"]["rag/b.py"]
        two = self.second({"rag/a.py": "import rag.b\nA = 2\n"})
        for paths, all_files, expected in ((["rag/b.py"], False, "updated"), ([], True, "unchanged")):
            result = self.run_update("HEAD", paths, all_files=all_files)
            self.assertIn("rag/b.py", result[expected])
            self.assertEqual(dict(record, commit=two), self.load()["files"]["rag/b.py"])
            self.assertEqual(b"X = 1  # lab\n", (self.root / "rag/b.py").read_bytes())
        self.refuses("nothing to retire: the fork blob of rag/b.py at %s still equals the recorded fork_sha256" % two,
                     "HEAD", ["rag/b.py"], retire=["rag/b.py"])
        self.refuses("nothing to retire: rag/a.py carries no lab change", "HEAD", ["rag/a.py"], retire=["rag/a.py"])

    RECORD = {"reason": "re-ported", "register": ["RC-2"], "plan": "p2"}
    TEST_B, TEST_NEW = "test/unit_test/rag/test_b.py", "test/unit_test/rag/test_new.py"

    def test_a_re_port_lands_its_bytes_over_the_fork_blob_under_the_supplied_record(self):
        # U0 design §2.1 item 1: a lab change the fork moved; the old record (PB-0) is replaced, not carried
        self.lab_change("rag/b.py", "X = 1  # lab\n")
        two = self.second_commit()
        lab = b"X = 2  # lab\n"
        result = self.run_update("HEAD", ["rag/b.py"], re_port={"rag/b.py": (lab, self.RECORD)})
        self.assertEqual((["rag/b.py"], [], [], []), (result["re_ported"], result["retired"], result["updated"], result["unchanged"]))
        self.assertEqual([self.TEST_B], result["tests_required"])
        self.assertEqual({"commit": two, "sha256": vendor.sha(lab), "bytes": len(lab),
                          "lab_change": dict(self.RECORD, fork_sha256=vendor.sha(b"X = 2\n"))}, self.load()["files"]["rag/b.py"])
        self.assertEqual(lab, (self.root / "rag/b.py").read_bytes())
        self.assertEqual(1, vendor.provenance(self.src, self.load())["lab_changes"])

    def test_a_re_port_of_a_plain_entry_and_of_an_unmoved_lab_change_under_all(self):
        # decided cells: a plain entry becomes a lab change; an unmoved lab change takes the new record
        self.lab_change("rag/a.py", "import rag.b  # lab\n")
        two = self.second_commit()
        a, b = b"import rag.b  # lab 2\n", b"X = 2  # lab\n"
        result = self.run_update("HEAD", [], all_files=True, re_port={"rag/a.py": (a, self.RECORD), "rag/b.py": (b, self.RECORD)})
        self.assertEqual((two, ["rag/a.py", "rag/b.py"]), (result["source_head"], result["re_ported"]))
        files = self.load()["files"]
        for name, data, fork in (("rag/a.py", a, b"import rag.b\n"), ("rag/b.py", b, b"X = 2\n")):
            self.assertEqual({"commit": two, "sha256": vendor.sha(data), "bytes": len(data),
                              "lab_change": dict(self.RECORD, fork_sha256=vendor.sha(fork))}, files[name])
            self.assertEqual(data, (self.root / name).read_bytes())
        self.assertEqual(2, vendor.provenance(self.src, self.load())["lab_changes"])

    def test_a_re_port_is_refused_without_its_preconditions(self):
        self.lab_change("rag/b.py", "X = 1  # lab\n")
        self.second_commit()
        lab = (b"X = 2  # lab\n", self.RECORD)
        self.refuses("^One decision per path: \\['rag/b.py'\\] is named by more than one of", "HEAD", ["rag/b.py"],
                     retire=["rag/b.py"], re_port={"rag/b.py": lab})
        self.refuses("^--re-port names a path the update does not take: \\['rag/b.py'\\]$", "HEAD", ["rag/a.py"],
                     re_port={"rag/b.py": lab})
        self.refuses("^--re-port names a path that is not vendored: %s$" % self.TEST_NEW, "HEAD", [self.TEST_NEW],
                     re_port={self.TEST_NEW: lab})
        self.refuses("^--re-port rag/b.py: the file equals the fork blob at \\w+; that is a retire$", "HEAD", ["rag/b.py"],
                     re_port={"rag/b.py": (b"X = 2\n", self.RECORD)})
        for record in ({}, dict(self.RECORD, reason=""), dict(self.RECORD, register=[]),
                       {"reason": "r", "register": ["RC-2"]}, dict(self.RECORD, extra="x")):
            self.refuses("^A lab change needs reason, register and plan: rag/b.py$", "HEAD", ["rag/b.py"],
                         re_port={"rag/b.py": (lab[0], record)})
        # review sol r1 #1: a JSON string register would land as a list of characters
        for record in (dict(self.RECORD, register="RC-2"), dict(self.RECORD, register=["RC-2", ""]),
                       dict(self.RECORD, reason=["r"]), dict(self.RECORD, plan=1)):
            self.refuses("^A re-port record needs string reason and plan and a list of register ids: rag/b.py$", "HEAD",
                         ["rag/b.py"], re_port={"rag/b.py": (lab[0], record)})

    def test_re_ported_bytes_pass_the_metadata_review(self):
        # the only bytes an update lands that are not a fork blob get the same review a fork blob gets
        self.second({"pyproject.toml": "[project]\nname = 'x'\n"})
        self.run_update("HEAD", ["pyproject.toml"])
        self.second({"pyproject.toml": "[project]\nname = 'y'\n"}, message="three")
        self.refuses("^Local dependency path in pyproject.toml$", "HEAD", ["pyproject.toml"],
                     re_port={"pyproject.toml": (b"[project]\ndependencies = ['x @ file:///home/x']\n", self.RECORD)})
        result = self.run_update("HEAD", ["pyproject.toml"],
                                 re_port={"pyproject.toml": (b"[project]\nname = 'y'\nversion = '1'\n", self.RECORD)})
        self.assertEqual(["pyproject.toml"], result["re_ported"])

    def test_an_unmoved_lab_change_is_retired_only_by_its_own_flag(self):
        # U0 design §2.1 item 2: the fork blob lands, the entry turns plain, the path is retired and changed;
        # cells: the entry still at the first commit (rag/b.py) and already at the update's commit (test_b.py)
        self.lab_change("rag/b.py", "X = 1  # lab\n")
        self.lab_change(self.TEST_B, "import rag.b  # lab\n")
        two = self.second({"rag/a.py": "import rag.b\nA = 2\n"})
        self.run_update("HEAD", [self.TEST_B])
        self.assertEqual(two, self.load()["files"][self.TEST_B]["commit"])
        result = self.run_update("HEAD", ["rag/b.py", self.TEST_B], retire_unmoved=["rag/b.py", self.TEST_B])
        self.assertEqual((["rag/b.py", self.TEST_B], [], []), (result["retired"], result["updated"], result["unchanged"]))
        self.assertEqual([self.TEST_B], result["tests_required"])
        for name, data in (("rag/b.py", b"X = 1\n"), (self.TEST_B, b"import rag.b\n")):
            self.assertEqual({"commit": two, "sha256": vendor.sha(data), "bytes": len(data)}, self.load()["files"][name])
            self.assertEqual(data, (self.root / name).read_bytes())

    def test_an_unmoved_retire_is_refused_for_anything_else(self):
        self.lab_change("rag/b.py", "X = 1  # lab\n")
        self.lab_change("rag/a.py", "import rag.b  # lab\n")
        two = self.second_commit()  # moves rag/b.py, leaves rag/a.py
        self.refuses("^--retire-unmoved-lab-change rag/b.py: the fork moved it at %s; that retire is --retire-lab-change$" % two,
                     "HEAD", ["rag/b.py"], retire_unmoved=["rag/b.py"])
        self.refuses("^--retire-unmoved-lab-change rag/__init__.py: it carries no lab change$", "HEAD", ["rag/__init__.py"],
                     retire_unmoved=["rag/__init__.py"])
        self.refuses("^--retire-unmoved-lab-change %s: it carries no lab change$" % self.TEST_NEW, "HEAD", [self.TEST_NEW],
                     retire_unmoved=[self.TEST_NEW])
        self.refuses("^--retire-unmoved-lab-change names a path the update does not take: \\['rag/a.py'\\]$", "HEAD",
                     ["rag/__init__.py"], retire_unmoved=["rag/a.py"])
        twice = "^One decision per path: \\['rag/a.py'\\] is named by more than one of --retire-lab-change, " \
                "--retire-unmoved-lab-change, --re-port$"
        self.refuses(twice, "HEAD", ["rag/a.py"], retire=["rag/a.py"], retire_unmoved=["rag/a.py"])
        self.refuses(twice, "HEAD", ["rag/a.py"], retire_unmoved=["rag/a.py"], re_port={"rag/a.py": (b"A = 1\n", self.RECORD)})
        # pin 6b holds: --retire-lab-change still refuses the same unmoved lab change
        self.refuses("^nothing to retire: the fork blob of rag/a.py at %s still equals the recorded fork_sha256$" % two,
                     "HEAD", ["rag/a.py"], retire=["rag/a.py"])

    def test_the_decision_flags_on_the_command_line(self):
        self.lab_change("rag/b.py", "X = 1  # lab\n")
        self.lab_change("rag/a.py", "import rag.b  # lab\n")
        two = self.second_commit()
        lab, spec = Path(self.tmp.name) / "b.py", Path(self.tmp.name) / "records.json"
        lab.write_bytes(b"X = 2  # lab\n")
        spec.write_text(json.dumps({"rag/b.py": self.RECORD}))
        base = ["update", "--source", str(self.src), "--commit", "HEAD", "--manifest", str(self.manifest)]
        port = ["--re-port", "rag/b.py=%s" % lab]
        for argv, message in (
                (["--path", "rag/b.py", "--re-port", "rag/b.py"], "--re-port takes PATH=FILE"),
                (["--path", "rag/b.py", *port], "--re-port-records must hold exactly one record per --re-port PATH"),
                (["--path", "rag/b.py", "--re-port-records", str(spec)], "--re-port-records must hold exactly one record"),
                (["--path", "rag/b.py", *port, *port, "--re-port-records", str(spec)], "--re-port names rag/b.py twice"),
                (["--path", "rag/a.py", *port, "--re-port-records", str(spec)], "--re-port names a path not given as --path"),
                (["--path", "rag/b.py", "--retire-unmoved-lab-change", "rag/a.py"],
                 "--retire-unmoved-lab-change names a path not given as --path"),
                (["--path", "rag/b.py", "--accept-closure", "name rag/a.py rag/b.py X"], "--accept-closure takes KEY=COUNT"),
                (["--path", "rag/b.py", "--accept-closure", "k=x"], "--accept-closure takes KEY=COUNT"),
                (["--path", "rag/b.py", "--accept-closure", "k=²"], "--accept-closure takes KEY=COUNT"),
                (["--path", "rag/b.py", "--accept-closure", "k=1", "--accept-closure", "k=2"], "--accept-closure names k twice")):
            before = self.snapshot()
            code, _, err = self.cli(*base, *argv)
            self.assertEqual((2, True), (code, message in err), (argv, err))
            self.assertEqual(before, self.snapshot())
        code, out, err = self.cli(*base, "--path", "rag/a.py", "--path", "rag/b.py", *port, "--re-port-records", str(spec),
                                  "--retire-unmoved-lab-change", "rag/a.py")
        self.assertEqual(0, code, err)
        self.assertEqual((["rag/b.py"], ["rag/a.py"]), (json.loads(out)["re_ported"], json.loads(out)["retired"]))
        files = self.load()["files"]
        self.assertEqual(dict(self.RECORD, fork_sha256=vendor.sha(b"X = 2\n")), files["rag/b.py"]["lab_change"])
        self.assertEqual({"commit": two, "sha256": vendor.sha(b"import rag.b\n"), "bytes": 13}, files["rag/a.py"])

    def test_the_commit_must_descend_from_the_base(self):
        # design pin 7a: after --all to two, an update at the first commit or at an orphan is refused
        two = self.second_commit()
        self.run_update("HEAD", [], all_files=True)
        self.refuses("Commit %s is not a descendant of the base %s" % (self.first, two), self.first, ["rag/b.py"])
        orphan = self.side_commit({"rag/b.py": "X = 5\n"})
        self.refuses("Commit %s is not a descendant of the base %s" % (orphan, two), orphan, ["rag/b.py"])

    def test_an_entry_never_moves_backward_or_sideways(self):
        # design pin 7b (F7): rag/b.py at two, a sibling two-b branched from the first commit
        two = self.second_commit()
        self.run_update("HEAD", ["rag/b.py"])
        side = self.side_commit({"rag/b.py": "X = 4\n"}, base=self.first, message="two-b")
        pattern = "File rag/b.py is at %s, which %s does not descend from \\(backward or sideways move\\)" % (two, side)
        self.refuses(pattern, side, ["rag/b.py"])
        self.refuses(pattern, side, [], all_files=True)
        before = self.snapshot()
        result = self.run_update(two, ["rag/b.py"])
        self.assertEqual(["rag/b.py"], result["unchanged"])
        self.assertEqual([], result["updated"])
        self.assertEqual(before, self.snapshot())

    def test_audit_reports_the_fork_against_the_manifest(self):
        # design pin 16: ahead / same / new / removed / lab_changed (unported or fork moved) at --commit
        self.lab_change("test/unit_test/rag/test_b.py", "import rag.b  # lab\n")
        self.lab_change("rag/__init__.py", "# lab\n")
        two = self.second({"rag/b.py": "X = 2\n", "test/unit_test/rag/test_new.py": "import rag.b\n", "rag/__init__.py": "# fork\n"},
                          delete=["rag/a.py"])
        report = vendor.audit_report(self.src, "HEAD", self.root, self.load())
        self.assertEqual({"commit": two, "source_head": self.first, "ahead": ["rag/b.py"], "same": 0,
                          "new": ["test/unit_test/rag/test_new.py"], "removed": ["rag/a.py"],
                          "lab_changed": {"rag/__init__.py": "fork moved", "test/unit_test/rag/test_b.py": "unported"}}, report)
        self.assertEqual({"ahead": [], "same": 2, "new": [], "removed": []},
                         {k: vendor.audit_report(self.src, self.first, self.root, self.load())[k] for k in ("ahead", "same", "new", "removed")})
        # without a manifest the CLI bootstraps a fresh format-2 manifest of the commit (§3.4)
        fresh = Path(self.tmp.name) / "fresh.json"
        cli = subprocess.run([sys.executable, "-B", str(vendor.BASE / "vendor_tool.py"), "audit", "--source", str(self.src),
                              "--commit", self.first, "--manifest", str(fresh)], capture_output=True, text=True)
        self.assertEqual(0, cli.returncode, cli.stderr)
        self.assertEqual(vendor.render_manifest(vendor.audit(self.src, self.first)), fresh.read_text())
        # copy is gone (design Q2): the vendor tree is tracked, reconstruction is a checkout plus provenance
        cli = subprocess.run([sys.executable, "-B", str(vendor.BASE / "vendor_tool.py"), "copy", "--source", str(self.src)],
                             capture_output=True, text=True)
        self.assertEqual(2, cli.returncode)
        self.assertIn("invalid choice: 'copy'", cli.stderr)

    def test_written_files_keep_the_vendor_modes(self):
        # The sidecar reads the tree as another uid: a 0600 temp file must not survive the rename.
        (self.root / "rag/b.py").chmod(0o664)
        self.manifest.chmod(0o664)
        self.second_commit()
        self.run_update("HEAD", ["rag/b.py", "test/unit_test/rag/test_new.py"])
        modes = {p: (self.root / p).stat().st_mode & 0o777 for p in ("rag/b.py", "test/unit_test/rag/test_new.py")}
        self.assertEqual({"rag/b.py": 0o664, "test/unit_test/rag/test_new.py": 0o644}, modes)
        self.assertEqual(0o664, self.manifest.stat().st_mode & 0o777)

    def test_refuses_an_executable_blob(self):
        # The manifest records no modes: an executable blob would land non-executable.
        self.write("rag/b.py", "X = 2\n")
        (self.src / "rag/b.py").chmod(0o755)
        self.commit("two")
        self.refuses("Executable files are not vendored", "HEAD", ["rag/b.py"])

    def test_refuses_non_allowlisted_path_missing_blob_and_drifted_vendor(self):
        self.write("conf/service_conf.yaml", "secret: x\n")
        self.write("rag/b.py", "X = 2\n")
        self.commit("two")
        self.refuses("Not allowlisted", "HEAD", ["conf/service_conf.yaml"])
        self.refuses("Not in commit", "HEAD", ["rag/nope.py"])
        with self.assertRaises(ValueError):
            self.run_update("HEAD", ["../rag/b.py"])
        with self.assertRaises(subprocess.CalledProcessError):
            self.run_update("no-such-commit", ["rag/b.py"])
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
        self.refuses("Blob hash mismatch", "HEAD", ["rag/b.py", "test/unit_test/rag/test_new.py"])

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
        self.assertEqual(self.load()["dependencies"], vendor.dependencies(self.root, sorted(self.load()["files"])))

    def test_refuses_link_in_commit(self):
        self.write("rag/b.py", "X = 2\n")
        (self.src / "rag/c.py").symlink_to("b.py")
        self.commit("two")
        self.refuses("Links and special", "HEAD", ["rag/b.py"])


class ClosureTests(RepoTests):
    """Design §4: the static-import closure at mixed commits (pins 8-12, 21a/b, 22). Each test bootstraps its
    own first commit; messages name importer@commit and importee@commit."""

    FILES = None

    def test_r1_a_module_present_in_the_fork_must_be_vendored(self):
        # pin 8: rag.c is new at two and not named; a module absent from the fork too stays a recorded gap
        self.bootstrap({"rag/__init__.py": "", "rag/b.py": "B = 1\n"})
        two = self.second({"rag/b.py": "import rag.c\n", "rag/c.py": "C = 1\n"})
        self.refuses("^Closure: rag/b.py@%s imports rag.c, present in the fork at %s but not vendored; add --path rag/c.py \\[key: module rag/b.py rag.c=1\\]$"
                     % (two, two), "HEAD", ["rag/b.py"])
        result = self.run_update("HEAD", ["rag/b.py", "rag/c.py"])
        self.assertEqual(["rag/c.py"], result["new"])
        self.second({"rag/b.py": "import rag.c\nimport rag.gone\n"}, message="three")
        result = self.run_update("HEAD", ["rag/b.py"])
        self.assertEqual(["rag/b.py: rag.gone"], result["missing_local_imports"])
        self.assertEqual(["module rag/b.py rag.gone x1"], result["closure"]["residue"])
        # review r1 F6: counted per import site; a residue module that appears in the fork is demanded
        self.second({"rag/b.py": "import rag.c\nimport rag.gone\n\n\ndef f():\n    import rag.gone\n"}, message="four")
        result = self.run_update("HEAD", ["rag/b.py"])
        self.assertEqual(["module rag/b.py rag.gone x2"], result["closure"]["residue"])
        five = self.second({"rag/gone.py": "G = 1\n", "rag/c.py": "C = 5\n"}, message="five")
        self.refuses("^Closure: rag/b.py@\\w+ imports rag.gone, present in the fork at %s but not vendored; add --path rag/gone.py \\[key: module rag/b.py rag.gone=2\\]$"
                     % five, "HEAD", ["rag/c.py"])
        result = self.run_update("HEAD", ["rag/c.py", "rag/gone.py"])
        self.assertEqual((["rag/c.py"], ["rag/gone.py"], []), (result["updated"], result["new"], result["closure"]["residue"]))

    def test_r2_a_name_must_be_bound_by_the_vendored_importee(self):
        # pin 9: NEW from rag/a.py@one; a literal __all__ is no binding (F4); try-body, submodule, relative and
        # function-local forms
        self.bootstrap({"rag/__init__.py": "", "rag/a.py": "OLD = 1\n", "rag/b.py": "B = 1\n", "rag/sub.py": "S = 1\n"})
        two = self.second({"rag/b.py": "from rag.a import NEW\n"})
        pattern = ("^Closure: rag/b.py@%s imports NEW from rag.a, which the vendored rag/a.py@%s does not define "
                   "\\[key: name rag/b.py rag/a.py NEW=1\\]$" % (two, self.first))
        self.refuses(pattern, "HEAD", ["rag/b.py"])
        self.second({"rag/b.py": "from . import a\nfrom .a import NEW\n"}, message="three")
        self.refuses("imports NEW from rag.a, which the vendored rag/a.py@%s does not define" % self.first, "HEAD", ["rag/b.py"])
        self.second({"rag/b.py": "def f():\n    from rag.a import NEW\n"}, message="four")
        self.refuses("imports NEW from rag.a, which the vendored rag/a.py@%s does not define" % self.first, "HEAD", ["rag/b.py"])
        self.second({"rag/b.py": "from rag import sub\nfrom rag.a import OLD\n"}, message="five")
        self.assertEqual(["rag/b.py"], self.run_update("HEAD", ["rag/b.py"])["updated"])
        # __all__ alone: still refused
        self.bootstrap_again({"rag/__init__.py": "", "rag/a.py": "__all__ = ['NEW']\nOLD = 1\n", "rag/b.py": "B = 1\n"})
        self.second({"rag/b.py": "from rag.a import NEW\n"}, message="six")
        self.refuses("imports NEW from rag.a, which the vendored rag/a.py@%s does not define" % self.first, "HEAD", ["rag/b.py"])
        # bound inside a top-level try body: a binding
        self.bootstrap_again({"rag/__init__.py": "", "rag/a.py": "try:\n    NEW = 1\nexcept Exception:\n    pass\n", "rag/b.py": "B = 1\n"})
        self.second({"rag/b.py": "from rag.a import NEW\n"}, message="seven")
        self.assertEqual(["rag/b.py"], self.run_update("HEAD", ["rag/b.py"])["updated"])

    def bootstrap_again(self, files):
        shutil.rmtree(self.root)
        for path in self.src.iterdir():
            if path.name != ".git":
                shutil.rmtree(path) if path.is_dir() else path.unlink()
        self.git("checkout", "-q", "--orphan", "base-%d" % len(self.git("branch").splitlines()))
        self.bootstrap(files)

    def test_r3_an_importer_keeps_the_names_it_takes(self):
        # pin 10: rag/a.py@one imports GONE from rag.b; rag/b.py@two dropped it
        self.bootstrap({"rag/__init__.py": "", "rag/a.py": "from rag.b import GONE\n", "rag/b.py": "GONE = 1\n"})
        two = self.second({"rag/b.py": "KEPT = 1\n"})
        self.refuses("^Closure: vendored rag/a.py@%s imports GONE from rag/b.py, which rag/b.py@%s no longer defines \\[key: name rag/a.py rag/b.py GONE=1\\]$"
                     % (self.first, two), "HEAD", ["rag/b.py"])

    def test_r4_attribute_reads_of_a_module_are_bound(self):
        # pin 11a: a.NEW() on the module rag.a; a rebound name is not checked
        self.bootstrap({"rag/__init__.py": "", "rag/a.py": "OLD = 1\n", "rag/b.py": "B = 1\n"})
        two = self.second({"rag/b.py": "from rag import a\na.NEW()\n"})
        self.refuses("^Closure: rag/b.py@%s imports NEW from rag.a, which the vendored rag/a.py@%s does not define "
                     "\\[key: attribute rag/b.py rag/a.py NEW=1\\]$" % (two, self.first), "HEAD", ["rag/b.py"])
        self.second({"rag/b.py": "from rag import a\na = object()\na.NEW()\n"}, message="three")
        self.assertEqual(["rag/b.py"], self.run_update("HEAD", ["rag/b.py"])["updated"])
        self.second({"rag/b.py": "from rag import a\nprint(a.OLD, a.__name__)\n"}, message="four")
        self.assertEqual(["rag/b.py"], self.run_update("HEAD", ["rag/b.py"])["updated"])

    def test_r4_r6_reach_a_submodule_its_package_binds(self):
        # pin 11a, review r1 F2: `from . import a` in the package __init__ still leaves rag.a a module for R4/R6
        self.bootstrap({"rag/__init__.py": "from . import a\n", "rag/a.py": "OLD = 1\n\n\ndef f(x):\n    pass\n",
                        "rag/b.py": "B = 1\n"})
        two = self.second({"rag/b.py": "from rag import a\na.NEW()\n"})
        self.refuses("^Closure: rag/b.py@%s imports NEW from rag.a, which the vendored rag/a.py@%s does not define "
                     "\\[key: attribute rag/b.py rag/a.py NEW=1\\]$" % (two, self.first), "HEAD", ["rag/b.py"])
        three = self.second({"rag/b.py": "from rag import a\na.f(1, 2)\n"}, message="three")
        self.refuses("^Closure: rag/b.py@%s calls f\\(1, 2\\) from rag/a.py@%s: too many positional arguments "
                     "\\(2 given; parameters x\\) \\[key: call rag/b.py rag/a.py f too many positional arguments \\(2 given\\)=1\\]$"
                     % (three, self.first), "HEAD", ["rag/b.py"])
        self.second({"rag/b.py": "from rag import a\na.f(1)\nprint(a.OLD)\n"}, message="four")
        self.assertEqual([], self.run_update("HEAD", ["rag/b.py"])["closure"]["introduced"])

    def test_r4_dotted_chains_resolve_by_the_longest_vendored_prefix(self):
        # pin 11b (F5): import rag.sub.c then rag.sub.c.NEW()
        self.bootstrap({"rag/__init__.py": "", "rag/sub/__init__.py": "", "rag/sub/c.py": "def OLD():\n    pass\n", "rag/b.py": "B = 1\n"})
        two = self.second({"rag/b.py": "import rag.sub.c\nrag.sub.c.NEW()\n"})
        self.refuses("^Closure: rag/b.py@%s imports NEW from rag.sub.c, which the vendored rag/sub/c.py@%s does not define "
                     "\\[key: attribute rag/b.py rag/sub/c.py NEW=1\\]$" % (two, self.first), "HEAD", ["rag/b.py"])
        self.second({"rag/b.py": "import rag.sub.c\nrag.sub.c.OLD()\nrag.sub.c.OLD(1)\n"}, message="three")
        self.refuses("^Closure: rag/b.py@\\w+ calls OLD\\(1\\) from rag/sub/c.py@%s: too many positional arguments \\(1 given; parameters \\) "
                     "\\[key: call rag/b.py rag/sub/c.py OLD too many positional arguments \\(1 given\\)=1\\]$" % self.first, "HEAD", ["rag/b.py"])
        self.second({"rag/b.py": "import rag.sub.c\nrag.sub.c.OLD()\n"}, message="four")
        self.assertEqual(["rag/b.py"], self.run_update("HEAD", ["rag/b.py"])["updated"])

    def test_r6_call_shapes_bind_in_both_directions(self):
        # pin 11c (F2): the dialog_service shape; **kw passes; unpacking checks names only; updated importer too
        self.bootstrap({"rag/__init__.py": "", "rag/a.py": "from rag.b import f\nf(x, max_images=3)\n",
                        "rag/b.py": "def f(chunks, max_images=3):\n    pass\n"})
        two = self.second({"rag/b.py": "def f(chunks, max_units=3):\n    pass\n"})
        self.refuses("^Closure: rag/a.py@%s calls f\\(x, max_images=3\\) from rag/b.py@%s: keyword max_images is not a parameter "
                     "\\(chunks, max_units\\) \\[key: call rag/a.py rag/b.py f keyword max_images is not a parameter=1\\]$"
                     % (self.first, two), "HEAD", ["rag/b.py"])
        self.second({"rag/b.py": "def f(chunks, **kw):\n    pass\n"}, message="three")
        self.assertEqual(["rag/b.py"], self.run_update("HEAD", ["rag/b.py"])["updated"])
        self.second({"rag/a.py": "from rag.b import f\nf(*args)\n", "rag/b.py": "def f(chunks, new_required):\n    pass\n"}, message="four")
        self.assertEqual(["rag/a.py", "rag/b.py"], self.run_update("HEAD", ["rag/a.py", "rag/b.py"])["updated"])
        five = self.second({"rag/a.py": "from rag.b import f\nf(1, 2, 3)\n"}, message="five")
        self.refuses("^Closure: rag/a.py@%s calls f\\(1, 2, 3\\) from rag/b.py@\\w+: too many positional arguments "
                     "\\(3 given; parameters chunks, new_required\\) "
                     "\\[key: call rag/a.py rag/b.py f too many positional arguments \\(3 given\\)=1\\]$" % five, "HEAD", ["rag/a.py"])
        self.second({"rag/a.py": "from rag.b import f\nf = None\nf(1, 2, 3)\n"}, message="six")
        self.assertEqual(["rag/a.py"], self.run_update("HEAD", ["rag/a.py"])["updated"])
        # review r1 F3: a function-local relative import resolves against the module's package
        seven = self.second({"rag/a.py": "def g():\n    from .b import f\n    f(1, 2, 3)\n"}, message="seven")
        self.refuses("^Closure: rag/a.py@%s calls f\\(1, 2, 3\\) from rag/b.py@\\w+: too many positional arguments" % seven,
                     "HEAD", ["rag/a.py"])
        # review r1 F4: a name bound by a star import is resolved for R6
        eight = self.second({"rag/a.py": "from rag.b import *\nf(1, 2, 3)\n"}, message="eight")
        self.refuses("^Closure: rag/a.py@%s calls f\\(1, 2, 3\\) from rag/b.py@\\w+: too many positional arguments" % eight,
                     "HEAD", ["rag/a.py"])
        self.second({"rag/a.py": "from rag.b import *\nf(1, 2)\n"}, message="nine")
        self.assertEqual([], self.run_update("HEAD", ["rag/a.py"])["closure"]["introduced"])

    def test_r6_star_imports_bind_like_python(self):
        # pin 11c, code review r2 R2-1/R2-2: the last star import that exports a name binds it; a name a module
        # binds but does not export (its __all__) is never taken through a star
        self.bootstrap({"rag/__init__.py": "", "rag/a.py": "A = 1\n", "rag/b.py": "def f(x):\n    pass\n",
                        "rag/c.py": "def f(x, y):\n    pass\n", "rag/d.py": "def f(x, y):\n    pass\n",
                        "rag/e.py": "__all__ = ['other']\nother = 1\n\n\ndef f(x):\n    pass\n",
                        "rag/m.py": "from rag.e import *\nfrom rag.d import *\n", "rag/n.py": "N = 1\n"})
        self.second({"rag/a.py": "from rag.b import *\nfrom rag.c import *\nf(1, 2)\n"})
        self.assertEqual([], self.run_update("HEAD", ["rag/a.py"])["closure"]["introduced"])
        three = self.second({"rag/a.py": "from rag.b import *\nfrom rag.c import *\nf(1)\n"}, message="three")
        self.refuses("^Closure: rag/a.py@%s calls f\\(1\\) from rag/c.py@%s: missing required argument y "
                     "\\[key: call rag/a.py rag/c.py f missing required argument y=1\\]$" % (three, self.first),
                     "HEAD", ["rag/a.py"])
        self.second({"rag/n.py": "from rag.m import *\nf(1, 2)\n"}, message="four")
        self.assertEqual([], self.run_update("HEAD", ["rag/n.py"])["closure"]["introduced"])
        five = self.second({"rag/n.py": "from rag.m import *\nf(1)\n"}, message="five")
        self.refuses("^Closure: rag/n.py@%s calls f\\(1\\) from rag/m.py@%s: missing required argument y "
                     "\\[key: call rag/n.py rag/m.py f missing required argument y=1\\]$" % (five, self.first),
                     "HEAD", ["rag/n.py"])

    def test_tests_required_follows_every_re_export_hop(self):
        # pin 22, code review r2 R2-4: rag.c calls f through rag.a -> rag.mid -> rag.end; moving rag/mid.py lists c's test
        self.bootstrap({"rag/__init__.py": "", "rag/end.py": "def f(x):\n    pass\n", "rag/mid.py": "from rag.end import f\n",
                        "rag/a.py": "from rag.mid import f\n", "rag/c.py": "from rag.a import f\nf(1)\n",
                        "test/unit_test/rag/test_c.py": "import rag.c\n\n\ndef test_c():\n    pass\n"})
        self.second({"rag/mid.py": "from rag.end import f\n\nMID = 2\n"})
        result = self.run_update("HEAD", ["rag/mid.py"])
        self.assertEqual(["test/unit_test/rag/test_c.py"], result["tests_required"])

    def test_r6_follows_pythons_binding_rules(self):
        # pin 11d (R2-2): duplicate binding, positional-only, keyword-only, a passing mix, parameter shadowing
        self.bootstrap({"rag/__init__.py": "", "rag/a.py": "A = 1\n",
                        "rag/b.py": "def f(x):\n    pass\n\n\ndef p(x, /):\n    pass\n\n\ndef k(*, k):\n    pass\n\n\ndef m(a, *, k=1):\n    pass\n"})
        cases = [("from rag.b import f\nf(1, x=2)\n", "calls f\\(1, x=2\\) from rag/b.py@%s: x bound twice" % self.first),
                 ("from rag.b import p\np(x=1)\n", "calls p\\(x=1\\) from rag/b.py@%s: x is positional-only" % self.first),
                 ("from rag.b import k\nk(1)\n", "calls k\\(1\\) from rag/b.py@%s: too many positional arguments" % self.first),
                 ("from rag.b import f\nf()\n", "calls f\\(\\) from rag/b.py@%s: missing required argument x" % self.first)]
        for index, (text, pattern) in enumerate(cases):
            self.second({"rag/a.py": text}, message="c%d" % index)
            self.refuses(pattern, "HEAD", ["rag/a.py"])
        self.second({"rag/a.py": "from rag.b import m, f\nm(1, k=2)\n\n\ndef g(f):\n    f(1, 2)\n"}, message="ok")
        self.assertEqual(["rag/a.py"], self.run_update("HEAD", ["rag/a.py"])["updated"])

    def test_r6_resolves_what_a_name_stands_for(self):
        # pin 11e (R2-2): a class with its own __init__ (receiver dropped); dataclass, NamedTuple, BaseModel,
        # inherited and exception constructors unchecked; overload stack; decorated def; functools.partial
        b = ("import functools\nfrom dataclasses import dataclass\nfrom typing import NamedTuple, overload\n"
             "from pydantic import BaseModel\n\n\n"
             "class C:\n    def __init__(self, a):\n        pass\n\n\n"
             "@dataclass\nclass D:\n    a: int\n\n\n"
             "class N(NamedTuple):\n    a: int\n\n\n"
             "class M(BaseModel):\n    a: int\n\n\n"
             "class I(C):\n    pass\n\n\n"
             "class E(Exception):\n    pass\n\n\n"
             "@overload\ndef f(x: int):\n    ...\n\n\n@overload\ndef f(x: str):\n    ...\n\n\ndef f(x, y=0):\n    pass\n\n\n"
             "def some_wrapper(fn):\n    return fn\n\n\n@some_wrapper\ndef w(x):\n    pass\n\n\n"
             "g = functools.partial(f, 1)\n")
        self.bootstrap({"rag/__init__.py": "", "rag/a.py": "A = 1\n", "rag/b.py": b})
        self.second({"rag/a.py": "from rag.b import C, D, N, M, I, E, f, w, g\nC(1)\nD(1)\nD(1, 2, 3)\nN(1, 2, 3)\nM(1, 2, 3)\n"
                                 "I(1, 2, 3)\nE(1, 2, 3)\nf(1, 2)\nw(1, 2)\ng(2)\n"})
        result = self.run_update("HEAD", ["rag/a.py"])
        self.assertEqual(["rag/a.py"], result["updated"])
        self.assertEqual([], result["closure"]["introduced"])
        self.assertEqual(["rag/a.py rag/b.py D decorated class", "rag/a.py rag/b.py E class without an __init__ of its own",
                          "rag/a.py rag/b.py I class without an __init__ of its own",
                          "rag/a.py rag/b.py M class without an __init__ of its own",
                          "rag/a.py rag/b.py N class without an __init__ of its own",
                          "rag/a.py rag/b.py g bound by assignment", "rag/a.py rag/b.py w decorated def"],
                         result["closure"]["unchecked"])
        self.assertEqual(2, result["closure"]["checked_calls"])  # C(1) and f(1, 2)
        self.second({"rag/a.py": "from rag.b import C\nC(1, 2)\n"}, message="three")
        self.refuses("calls C\\(1, 2\\) from rag/b.py@%s: too many positional arguments \\(2 given; parameters a\\)" % self.first,
                     "HEAD", ["rag/a.py"])
        self.second({"rag/a.py": "from rag.b import f\nf(1, 2, 3)\n"}, message="four")
        self.refuses("calls f\\(1, 2, 3\\) from rag/b.py@%s: too many positional arguments \\(3 given; parameters x, y\\)" % self.first,
                     "HEAD", ["rag/a.py"])

    def test_r5_prompts_loaded_by_literal_name_must_be_vendored(self):
        # pin 12: load_prompt("x") needs rag/prompts/x.md; a non-literal load is recorded, not in dependencies (F6)
        self.bootstrap({"rag/__init__.py": "", "rag/prompts/__init__.py": "", "rag/prompts/template.py": "def load_prompt(name):\n    pass\n",
                        "rag/b.py": "B = 1\n"})
        two = self.second({"rag/b.py": "from rag.prompts.template import load_prompt\nX = load_prompt('x')\n", "rag/prompts/x.md": "hi\n"})
        self.refuses("^Closure: rag/b.py@%s loads prompt x, not vendored; add --path rag/prompts/x.md \\[key: prompt rag/b.py rag/prompts/x.md x=1\\]$" % two, "HEAD", ["rag/b.py"])
        result = self.run_update("HEAD", ["rag/b.py", "rag/prompts/x.md"])
        self.assertEqual(["rag/prompts/x.md"], result["new"])
        self.second({"rag/b.py": "from rag.prompts import template\nX = template.load_prompt(var)\n"}, message="three")
        result = self.run_update("HEAD", ["rag/b.py"])
        self.assertEqual(["rag/b.py"], result["closure"]["dynamic_prompt_loads"])
        manifest = self.load()
        self.assertEqual([], manifest["dependencies"]["dynamic_import_files"])
        self.assertEqual(manifest["dependencies"], vendor.dependencies(self.root, sorted(manifest["files"])))

    def test_the_residue_never_blocks_and_only_the_introduced_violation_is_named(self):
        # pin 21a (F1): a base-tree residue passes through an unrelated update; an introduced violation is named alone
        self.bootstrap({"rag/__init__.py": "", "rag/a.py": "from rag.b import MISSING\n", "rag/b.py": "B = 1\n"})
        two = self.second({"rag/b.py": "B = 2\n"})
        result = self.run_update("HEAD", ["rag/b.py"])
        self.assertEqual(["name rag/a.py rag/b.py MISSING x1"], result["closure"]["residue"])
        self.assertEqual([], result["closure"]["introduced"])
        three = self.second({"rag/b.py": "B = 3\nfrom rag.a import NOPE\n"}, message="three")
        message = self.refuses("imports NOPE from rag.a", "HEAD", ["rag/b.py"])
        self.assertEqual(1, len(message.splitlines()))
        self.assertNotIn("MISSING", message)
        self.assertEqual(two, self.load()["files"]["rag/b.py"]["commit"])

    def test_the_residue_is_a_multiset(self):
        # pin 21b (R2-3): a second occurrence of a known violation is introduced; a moved line is not
        self.bootstrap({"rag/__init__.py": "", "rag/a.py": "def f():\n    from rag.b import G\n", "rag/b.py": "B = 1\n"})
        two = self.second({"rag/a.py": "from rag.b import G\n\n\ndef f():\n    from rag.b import G\n"})
        message = self.refuses("imports G from rag.b, which the vendored rag/b.py@%s does not define" % self.first, "HEAD", ["rag/a.py"])
        self.assertEqual(1, len(message.splitlines()))
        self.second({"rag/a.py": "X = 1\n\n\ndef unrelated():\n    pass\n\n\ndef f():\n    y = 2\n    from rag.b import G\n"}, message="three")
        result = self.run_update("HEAD", ["rag/a.py"])
        self.assertEqual(["name rag/a.py rag/b.py G x1"], result["closure"]["residue"])
        self.assertEqual([], result["closure"]["introduced"])

    def test_a_call_residue_survives_an_unrelated_signature_change(self):
        # pin 21b, review r1 F1: the key names the violation, not the importee's parameter list
        self.bootstrap({"rag/__init__.py": "", "rag/a.py": "from rag.b import f\nf(1, bad=2)\n", "rag/b.py": "def f(x):\n    pass\n"})
        self.second({"rag/b.py": "def f(x, extra=0):\n    pass\n"})
        result = self.run_update("HEAD", ["rag/b.py"])
        self.assertEqual(["call rag/a.py rag/b.py f keyword bad is not a parameter x1"], result["closure"]["residue"])
        self.assertEqual([], result["closure"]["introduced"])

    def test_tests_required_lists_the_updated_tests_and_the_importers_tests(self):
        # pin 22: the importer's test and the updated test file; after moving the importer, its test too
        self.bootstrap({"rag/__init__.py": "", "rag/a.py": "from rag.b import f\nf(1)\n", "rag/b.py": "def f(x):\n    pass\n",
                        "rag/c.py": "C = 1\n",
                        "test/unit_test/rag/test_a.py": "import rag.a\n\n\ndef test_a():\n    pass\n",
                        "test/unit_test/rag/test_b.py": "from rag import b\n\n\ndef test_b():\n    pass\n",
                        "test/unit_test/rag/test_c.py": "import rag.c\n\n\ndef test_c():\n    pass\n"})
        self.second({"rag/b.py": "def f(x, y=0):\n    pass\n", "test/unit_test/rag/test_b.py": "from rag import b\n\n\ndef test_b2():\n    pass\n"})
        first = self.run_update("HEAD", ["rag/b.py", "test/unit_test/rag/test_b.py"])
        self.assertEqual(["test/unit_test/rag/test_a.py", "test/unit_test/rag/test_b.py"], first["tests_required"])
        self.second({"rag/a.py": "from rag.b import f\nf(1, 2)\n", "rag/c.py": "C = 2\n"}, message="three")
        second = self.run_update("HEAD", ["rag/a.py"])
        self.assertEqual(["test/unit_test/rag/test_a.py"], second["tests_required"])
        third = self.run_update("HEAD", ["rag/c.py"])
        self.assertEqual(["test/unit_test/rag/test_c.py"], third["tests_required"])
        lists = [first, second, third]
        # review r1 F5: rag.d calls rag.b.f through rag.a's re-export; updating rag/b.py lists rag.d's test
        self.second({"rag/d.py": "from rag.a import f\nf(1)\n", "test/unit_test/rag/test_d.py": "import rag.d\n\n\ndef test_d():\n    pass\n"},
                    message="four")
        self.run_update("HEAD", ["rag/d.py", "test/unit_test/rag/test_d.py"])
        self.second({"rag/b.py": "def f(x, y=1):\n    pass\n"}, message="five")
        fourth = self.run_update("HEAD", ["rag/b.py"])
        self.assertIn("test/unit_test/rag/test_d.py", fourth["tests_required"])
        lists.append(fourth)
        for result in lists:
            for name in result["tests_required"]:
                self.assertTrue(vendor.is_test_file(name), name)
                self.assertIn("def test_", (self.root / name).read_text())
        if importlib.util.find_spec("pytest") is None:
            self.skipTest("pytest collects the listed files only in the lab image")
        # review r1 F7: every list collects, each file on its own
        for result in lists:
            for name in result["tests_required"]:
                collected = subprocess.run([sys.executable, "-B", "-m", "pytest", "-p", "no:cacheprovider", "--collect-only", "-q",
                                            name], cwd=self.root, capture_output=True, text=True)
                self.assertEqual(0, collected.returncode, collected.stdout + collected.stderr)
                self.assertRegex(collected.stdout, r"[1-9]\d* tests? collected", name)

    RECORD = {"reason": "r", "register": ["RC-49"], "plan": "p"}

    def test_a_re_port_is_closed_over_the_bytes_that_land(self):
        # U0 design §2.1 item 1 (refusal 1's shape): a lab-only function the fork blob lacks, imported by another lab
        # change; the retire refuses, the re-port that keeps it lands, a re-port that drops it still refuses
        self.bootstrap({"rag/__init__.py": "", "rag/a.py": "def keep():\n    pass\n", "rag/b.py": "B = 1\n"})
        self.lab_change("rag/a.py", "def keep():\n    pass\n\n\ndef lab():\n    pass\n")
        self.lab_change("rag/b.py", "from rag.a import lab\n")
        two = self.second({"rag/a.py": "def keep(x=0):\n    pass\n"})
        refusal = ("^Closure: vendored rag/b.py@%s imports lab from rag/a.py, which rag/a.py@%s no longer defines "
                   "\\[key: name rag/b.py rag/a.py lab=1\\]$" % (self.first, two))
        self.refuses(refusal, "HEAD", ["rag/a.py"], retire=["rag/a.py"])
        self.refuses(refusal, "HEAD", ["rag/a.py"], re_port={"rag/a.py": (b"def keep(x=0):\n    pass\n\n\nLAB = 1\n", self.RECORD)})
        landed = b"def keep(x=0):\n    pass\n\n\ndef lab():\n    pass\n"
        result = self.run_update("HEAD", ["rag/a.py"], re_port={"rag/a.py": (landed, self.RECORD)})
        self.assertEqual((["rag/a.py"], []), (result["re_ported"], result["closure"]["introduced"]))
        self.assertEqual(landed, (self.root / "rag/a.py").read_bytes())

    def test_an_accepted_closure_key_is_exact(self):
        # U0 design §2.1 item 3: the printed key round-trips; count, prefix and absent keys refuse; others still refuse
        self.bootstrap({"rag/__init__.py": "", "rag/a.py": "OLD = 1\n", "rag/b.py": "B = 1\n", "rag/c.py": "C = 1\n"})
        self.second({"rag/b.py": "from rag.a import NEW\n", "rag/c.py": "from rag.a import NEWER\n"})
        both = ["rag/b.py", "rag/c.py"]
        message = self.refuses("imports NEW from rag.a", "HEAD", both)
        keys = {k: int(n) for k, n in (re.findall(r" \[key: (.+)=(\d+)\]$", line)[0] for line in message.splitlines())}
        b, c = "name rag/b.py rag/a.py NEW", "name rag/c.py rag/a.py NEWER"
        self.assertEqual({b: 1, c: 1}, keys)
        message = self.refuses("imports NEWER from rag.a", "HEAD", both, accept={b: 1})
        self.assertEqual(1, len(message.splitlines()))
        self.refuses("^Closure: --accept-closure %s=2 does not match the introduced count \\[key: %s=1\\]$" % (b, b),
                     "HEAD", ["rag/b.py"], accept={b: 2})
        self.refuses("^Closure: rag/b.py@\\w+ imports NEW .*\\[key: %s=1\\]\nClosure: --accept-closure %s=1 names no violation "
                     "this update introduces$" % (b, b[:-1]), "HEAD", ["rag/b.py"], accept={b[:-1]: 1})
        self.refuses("^Closure: --accept-closure %s=1 names no violation this update introduces$" % c, "HEAD", ["rag/b.py"],
                     accept={b: 1, c: 1})
        self.refuses("^--accept-closure needs a positive count: %s=0$" % b, "HEAD", ["rag/b.py"], accept={b: 0})
        result = self.run_update("HEAD", both, accept=keys)
        self.assertEqual(["%s x1" % b, "%s x1" % c], result["closure"]["accepted"])
        self.assertEqual(result["closure"]["accepted"], result["closure"]["introduced"])
        self.assertEqual(result["closure"]["accepted"], result["closure"]["residue"])

    def test_an_accepted_count_is_the_excess_over_the_residue(self):
        # a key already in the residue at 1 rises to 2: the acceptance names the excess, 1, never the total
        self.bootstrap({"rag/__init__.py": "", "rag/a.py": "from rag.b import G\n", "rag/b.py": "B = 1\n"})
        self.second({"rag/a.py": "from rag.b import G\n\n\ndef f():\n    from rag.b import G\n"})
        key = "name rag/a.py rag/b.py G"
        self.refuses(" \\[key: %s=1\\]$" % key, "HEAD", ["rag/a.py"])
        self.refuses("^Closure: --accept-closure %s=2 does not match the introduced count \\[key: %s=1\\]$" % (key, key),
                     "HEAD", ["rag/a.py"], accept={key: 2})
        result = self.run_update("HEAD", ["rag/a.py"], accept={key: 1})
        self.assertEqual((["%s x1" % key], ["%s x2" % key]), (result["closure"]["accepted"], result["closure"]["residue"]))
        # review sol r1 #4: an excess of 2 is accepted at 2, refused at 1
        sites = "".join("\n\ndef f%d():\n    from rag.b import G\n" % i for i in range(3))
        self.second({"rag/a.py": "from rag.b import G\n" + sites}, message="three")
        self.refuses("does not match the introduced count \\[key: %s=2\\]$" % key, "HEAD", ["rag/a.py"], accept={key: 1})
        result = self.run_update("HEAD", ["rag/a.py"], accept={key: 2})
        self.assertEqual((["%s x2" % key], ["%s x4" % key]), (result["closure"]["accepted"], result["closure"]["residue"]))

    def test_a_module_key_is_never_accepted(self):
        # review r1 F6 stands: the printed module key itself is refused as an acceptance
        self.bootstrap({"rag/__init__.py": "", "rag/b.py": "B = 1\n"})
        self.second({"rag/b.py": "import rag.c\n", "rag/c.py": "C = 1\n"})
        self.refuses("add --path rag/c.py \\[key: module rag/b.py rag.c=1\\]$", "HEAD", ["rag/b.py"])
        self.refuses("^A module closure key is never accepted: module rag/b.py rag.c$", "HEAD", ["rag/b.py"],
                     accept={"module rag/b.py rag.c": 1})

    def test_an_accepted_key_on_the_command_line(self):
        self.bootstrap({"rag/__init__.py": "", "rag/a.py": "OLD = 1\n", "rag/b.py": "B = 1\n"})
        self.second({"rag/b.py": "from rag.a import NEW\n"})
        code, out, err = self.cli("update", "--source", str(self.src), "--commit", "HEAD", "--path", "rag/b.py",
                                  "--manifest", str(self.manifest), "--accept-closure", "name rag/b.py rag/a.py NEW=1")
        self.assertEqual(0, code, err)
        self.assertEqual(["name rag/b.py rag/a.py NEW x1"], json.loads(out)["closure"]["accepted"])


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
        self.two = self.second({"rag/b.py": "X = 2\n"})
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
        result = self.migrate("rag/b.py=" + self.two)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual({"entries": 4, "converted": ["rag/b.py"], "lab_changes": ["rag/a.py"],
                          "commits": {self.first: 3, self.two: 1}}, json.loads(result.stdout))
        new = self.load()
        self.assertNotEqual(before, self.manifest.read_bytes())
        self.assertEqual(2, new["format"])
        self.assertEqual(self.first, new["source_head"])
        self.assertEqual(self.legacy["dependencies"], new["dependencies"])
        self.assertFalse(any("dirty" in e for e in new["files"].values()))
        self.assertEqual({"commit": self.first, "bytes": 4, "sha256": vendor.sha(b"lab\n"),
                          "lab_change": self.legacy["files"]["rag/a.py"]["lab_change"]}, new["files"]["rag/a.py"])
        self.assertEqual({"commit": self.two, "bytes": 6, "sha256": vendor.sha(b"X = 2\n")}, new["files"]["rag/b.py"])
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
                            % ("0" * 64, self.first, vendor.sha(b"")), "rag/b.py=" + self.two)
        self.legacy["files"]["rag/__init__.py"]["sha256"] = vendor.sha(b"")
        self.legacy["files"]["rag/a.py"]["lab_change"]["fork_sha256"] = "1" * 64
        self.save(self.legacy)
        self.assert_refused("rag/a.py: fork_sha256 %s is not the blob of the base" % ("1" * 64), "rag/b.py=" + self.two)

    def test_conversion_preconditions_each_refuse_with_nothing_written(self):
        # pin 17b: six preconditions, each refused alone with the manifest untouched
        second = self.two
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
