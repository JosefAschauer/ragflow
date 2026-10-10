"""Gate F slice F-a: testdata/fork_settings_golden.json is what the vendored fork settings helpers return.

CommittedGoldenTests read only JSON and the manifest and run anywhere: the source digests the golden was generated
from equal manifest.json's, so a re-vendor that changes any of those files fails here until the golden is
regenerated (and the Go ports re-checked against the new file).

GeneratorTests regenerate the golden in child interpreters and diff it. The generator is stdlib-only (it cuts the
helpers' source by `ast` and never imports the vendored tree), so this runs on the host as well as in the lab
runtime; two hash seeds show the output does not depend on set order. The digest gate, the drift diff, the
harness-error rule and the block-adjacency rule are pinned on a scratch copy of the generator's inputs.

ForkValidatorTests run in the lab runtime only (production's pydantic): `validated: false` marks exactly the
route-path inputs the fork's own request models refuse."""
import copy
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
GOLDEN = HERE / "testdata" / "fork_settings_golden.json"
CORPUS = HERE / "testdata" / "fork_settings_corpus.json"
GENERATOR = HERE / "harness" / "gen_fork_settings_golden.py"
MANIFEST = HERE / "manifest.json"
FORK_PARSER_IDS = {"naive", "qa", "tag", "resume", "manual", "table", "paper", "book", "laws", "presentation", "one",
                   "knowledge_graph", "email", "picture"}
SHAPE_LEAVES = {"null", "bool", "int", "float", "str", "list"}
ENRICHMENT_KEYS = ("artifact_enrichment_enabled", "artifact_enrichment_vlm_model", "artifact_heading_prefix_enabled")
DOCUMENT_REQUEST_HELPERS = ("document PATCH config path", "update_chunk_method", "validate_document_update_fields")
DATASET_REQUEST_HELPERS = ("update_dataset ext + auto_metadata_config block", "update_dataset parser_config block",
                           "update_dataset chunk-method block")
PRODUCTION_PYDANTIC = "2.12.5"


def load(path):
    return json.loads(Path(path).read_bytes())


def generate(generator, seed="0"):
    proc = subprocess.run([sys.executable, "-B", str(generator)], capture_output=True, timeout=300,
                          env=dict(os.environ, PYTHONHASHSEED=seed))
    return proc.returncode, proc.stdout, proc.stderr.decode(errors="replace")


def result(case):
    return case.get("output", case.get("exception"))


def lab_result(case):
    return case.get("lab_output", case.get("lab_exception"))


class CommittedGoldenTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.golden = load(GOLDEN)
        cls.header = cls.golden["header"]
        cls.helpers = cls.golden["helpers"]

    def case(self, helper, name):
        hits = [c for c in self.helpers[helper]["cases"] if c["name"] == name]
        self.assertEqual(len(hits), 1, (helper, name))
        return hits[0]

    def all_cases(self):
        for helper, body in self.helpers.items():
            for c in body["cases"]:
                yield helper, c

    def test_source_digests_equal_the_manifest(self):
        manifest = load(MANIFEST)
        self.assertEqual(self.header["manifest_source_head"], manifest["source_head"])
        self.assertTrue(self.header["sources"])
        for rel, digest in self.header["sources"].items():
            with self.subTest(file=rel):
                self.assertEqual(digest, manifest["files"][rel]["sha256"],
                                 "vendored %s changed: regenerate testdata/fork_settings_golden.json" % rel)
        self.assertEqual({p["file"] for p in self.header["extracted"].values()}, set(self.header["sources"]))
        # the request models decide which inputs reach the helpers (`validated`): their file is digested and hashed
        self.assertIn("api/utils/validation_utils.py", self.header["sources"])
        self.assertEqual(self.header["extracted"]["UpdateDocumentReq (validation, F-b)"]["file"],
                         "api/utils/validation_utils.py")

    def test_corpus_digest(self):
        self.assertEqual(self.header["corpus"]["sha256"], hashlib.sha256(CORPUS.read_bytes()).hexdigest())

    def test_corpus_shapes_hold_no_values(self):
        corpus = load(CORPUS)

        def leaves(value):
            if isinstance(value, dict):
                for item in value.values():
                    yield from leaves(item)
            elif isinstance(value, list):
                for item in value:
                    yield from leaves(item)
            else:
                yield value
        for entry in corpus["production_kb_shapes"] + corpus["production_doc_shapes"]:
            self.assertLessEqual(set(leaves(entry["shape"])), SHAPE_LEAVES)

    def test_case_names_are_unique_and_results_present(self):
        lab_ids = re.compile(r"\b(%s)\b" % "|".join(map(re.escape, self.header["deviations"])))
        for helper, body in self.helpers.items():
            names = [c["name"] for c in body["cases"]]
            self.assertEqual(len(names), len(set(names)), helper)
            for c in body["cases"]:
                self.assertEqual(("output" in c) + ("exception" in c), 1, (helper, c["name"]))
                self.assertLessEqual(("lab_output" in c) + ("lab_exception" in c), 1, (helper, c["name"]))
                self.assertIsNone(lab_ids.search(c["name"]), "deviation ids live in `deviation`, not in names")

    def test_exception_records_are_matched_by_class(self):
        for helper, c in self.all_cases():
            for key in ("exception", "lab_exception"):
                if key in c and "lab_error" not in c[key]:
                    self.assertEqual(c[key]["match"], "class", (helper, c["name"]))
                    self.assertEqual(set(c[key]), {"type", "str", "match"}, (helper, c["name"]))
        self.assertIn("match: class", self.header["case_fields"]["exception"])

    def test_deviations_are_declared_and_used(self):
        declared = set(self.header["deviations"])
        self.assertEqual(declared, {"F-SET-1", "F-SET-10", "F-SET-11", "F-SET-12", "F-SET-13"})
        used = set()
        for helper, c in self.all_cases():
            for dev in filter(None, (c.get("deviation") or "").split(", ")):
                self.assertIn(dev, declared, (helper, c["name"]))
                used.add(dev)
        self.assertEqual(used, declared)

    def test_a_deviation_is_exactly_a_case_the_lab_rules_change(self):
        for helper, c in self.all_cases():
            with self.subTest(helper=helper, case=c["name"]):
                self.assertEqual("deviation" in c, lab_result(c) is not None)
                if "deviation" in c:
                    self.assertNotEqual(lab_result(c), result(c))

    def test_validated_tags_are_route_inputs(self):
        tagged = {(helper, c["name"]) for helper, c in self.all_cases() if "validated" in c}
        for helper, name in tagged:
            self.assertIn(helper, DOCUMENT_REQUEST_HELPERS + DATASET_REQUEST_HELPERS, name)
            self.assertIs(self.case(helper, name)["validated"], False)
        self.assertTrue({("document PATCH config path", "chunk_method only, switch to resume"),
                         ("update_chunk_method", "same method, case differs"),
                         ("update_dataset parser_config block", "parent_child null")} <= tagged)

    def test_vision_parser_config_keys(self):
        keys = self.case("VISION_PARSER_CONFIG_KEYS", "value")["output"]
        self.assertEqual(len(keys), 19)
        self.assertIn("enable_vision_rag", keys)

    def test_parser_ids(self):
        for pid in FORK_PARSER_IDS:
            self.assertIn("output", self.case("get_parser_config", "%s, no config" % pid))
        audio = self.case("get_parser_config", "audio, no config")
        self.assertEqual((audio["exception"]["type"], audio["deviation"], audio["lab_exception"]),
                         ("KeyError", "F-SET-11", {"lab_error": "F-SET-11"}))
        general = self.case("get_parser_config", "general (Go id, untranslated)")
        self.assertEqual(general["exception"]["type"], "KeyError")
        self.assertNotIn("deviation", general)
        naive = self.case("get_parser_config", "naive, no config")["output"]
        self.assertEqual((naive["vision_sparse_mode"], naive["vision_sparse_model_id"]),
                         ("sentence_transformers", "naver/splade-v3-distilbert"))
        unset = self.case("get_parser_config", "naive, env unset")["output"]
        self.assertEqual((unset["vision_sparse_mode"], unset["vision_sparse_model_id"]), ("off", None))

    def test_backfill_is_idempotent(self):
        cases = {c["name"]: c for c in self.helpers["get_parser_config"]["cases"]}
        reapplied = [n for n in cases if n.endswith(" re-applied")]
        self.assertGreaterEqual(len(reapplied), len(load(CORPUS)["production_kb_shapes"]))
        for name in reapplied:
            self.assertEqual(cases[name]["output"], cases[name[:-len(" re-applied")]]["output"], name)
        once = self.case("get_parser_config", "naive, re-applied to its own output (backfill idempotence)")
        self.assertEqual(once["output"], self.case("get_parser_config", "naive, no config")["output"])

    def test_f_set_1_marks_only_where_the_lab_rule_changes_the_row(self):
        f_set_5 = self.case("update_dataset parser_config block",
                            "parent_child absent over stored parent-child on (F-SET-5)")["output"]["parser_config"]
        self.assertEqual((f_set_5["children_delimiter"], f_set_5["enable_children"]), ("", False))
        fired = 0
        for helper in ("document PATCH config path", "update_chunk_method"):
            for c in self.helpers[helper]["cases"]:
                if "F-SET-1" not in (c.get("deviation") or "").split(", "):
                    continue
                with self.subTest(helper=helper, case=c["name"]):
                    stored, lab = c["input"]["stored"], c["lab_output"]["stored_after"]
                    self.assertTrue(any(x["call"] == "get_parser_config" for x in c["output"]["calls"]))
                    self.assertEqual({k: lab[k] for k in stored}, stored)  # the lab keeps every stored key
                    self.assertNotEqual(c["output"]["stored_after"], lab)
                    fired += 1
        self.assertGreater(fired, 10)
        # defaults written over an empty row: the lab rule gives the fork's result, so no mark (review finding 7)
        for helper, name in (("document PATCH config path", "stored config empty, chunk_method with empty parser_config"),
                             ("update_chunk_method", "stored config empty, method change")):
            c = self.case(helper, name)
            self.assertTrue(any(x["call"] == "get_parser_config" for x in c["output"]["calls"]), name)
            self.assertNotIn("deviation", c, name)
        self.assertNotIn("deviation", self.case("document PATCH config path", "chunk_method with empty parser_config: "
                                                                             "the merged config is written, no defaults"))

    def test_f_set_10_lab_refuses_before_writing(self):
        c = self.case("document PATCH config path", "ocr_override change, reset refuses")
        self.assertEqual(c["deviation"], "F-SET-10")
        self.assertIs(c.get("validated", True), True)  # reachable: `de` is an OcrLanguage
        self.assertEqual(c["output"]["return"], self.header["reset_refusal_fixture"])
        self.assertEqual(c["output"]["stored_after"]["ocr_override"]["mode"], "explicit")  # written before the refusal
        self.assertEqual(c["lab_output"]["return"], self.header["reset_refusal_fixture"])
        self.assertEqual(c["lab_output"]["stored_after"], c["input"]["stored"])
        self.assertEqual([x["call"] for x in c["lab_output"]["calls"]], ["reset_document_for_reparse"])
        self.assertNotIn("deviation", self.case("update_chunk_method", "method change, reset refuses"))

    def test_f_set_12_reset_to_inherit(self):
        c = self.case("document PATCH config path", "UI: enrichment override dialog, reset to inherit")
        reset_keys = c["input"]["req"]["parser_config_reset_keys"]
        self.assertTrue(reset_keys and all(k in c["input"]["stored"] for k in reset_keys))  # the snapshot has them
        self.assertEqual(c["deviation"], "F-SET-12")
        self.assertTrue(all(k in c["output"]["stored_after"] for k in reset_keys))  # fork: never persisted
        self.assertFalse(any(k in c["lab_output"]["stored_after"] for k in reset_keys))
        fork_queue, lab_queue = ([x for x in out["calls"] if x["call"] == "DocumentService._maybe_queue_artifact_enrichment"]
                                 for out in (c["output"], c["lab_output"]))
        self.assertEqual(fork_queue[0]["enrichment_config"],
                         {k: c["input"]["stored"][k] for k in ENRICHMENT_KEYS})  # the decision sees the stale override
        self.assertFalse(any(k in lab_queue[0]["enrichment_config"] for k in reset_keys))
        self.assertNotIn("deviation", self.case("document PATCH config path",
                                                "enrichment reset of keys the document lacks"))

    def test_f_set_13_raptor_is_dropped_only_implicitly(self):
        for helper, name in (("_propagate_vision_settings_to_unparsed_documents",
                              "vision enabled: an unparsed document gets the changed keys"),
                             ("update_metadata_config write", "metadata list over a snapshot with raptor"),
                             ("DocumentService.update_parser_config (pure part)",
                              "config without raptor deletes the stored raptor")):
            c = self.case(helper, name)
            with self.subTest(helper=helper):
                self.assertEqual(c["deviation"], "F-SET-13")
                after = c["output"].get("stored_after", c["output"].get("parser_config"))
                lab = c["lab_output"].get("stored_after", c["lab_output"].get("parser_config"))
                if helper.startswith("_propagate"):
                    after, lab = after["d1"], lab["d1"]
                self.assertNotIn("raptor", after)
                self.assertIn("raptor", lab)
        # plan v2.3: a sent `raptor` is stored as the fork's merge stores it; only the implicit deletion goes
        pure = "DocumentService.update_parser_config (pure part)"
        empty = self.case(pure, "config with empty raptor deletes the stored raptor")
        self.assertNotIn("raptor", empty["output"]["parser_config"])
        self.assertEqual((empty["deviation"], empty["lab_output"]["parser_config"]["raptor"]),
                         ("F-SET-13", empty["input"]["stored"]["raptor"]))  # {} merged into the stored dict
        for name, sent in (("config with null raptor stores null", None),
                           ("empty raptor over a row without raptor is stored", {}),
                           ("null raptor over a row without raptor is stored", None)):
            c = self.case(pure, name)
            self.assertEqual(c["output"]["parser_config"]["raptor"], sent, name)
            self.assertNotIn("deviation", c, name)
        self.assertNotIn("deviation", self.case("_propagate_vision_settings_to_unparsed_documents",
                                                "document without raptor"))

    def test_f_set_11_lab_refuses_before_the_reset(self):
        for helper, name in (("update_chunk_method", "switch to audio, no parser_config"),
                             ("document PATCH config path", "chunk_method only, switch to audio")):
            c = self.case(helper, name)
            with self.subTest(helper=helper):
                self.assertEqual(c["exception"]["type"], "KeyError")
                self.assertEqual(c["deviation"], "F-SET-11")
                self.assertEqual(c["lab_exception"], {"lab_error": "F-SET-11", "calls": [],
                                                      "stored_after": c["input"]["stored"]})

    def test_new_oracles(self):
        val = self.case("validate_document_update_fields", "chunk_method empty string")["output"]
        self.assertEqual((val["message"], val["code"]), ("`chunk_method` (empty string) is not valid", 102))
        for name in ("visual a.png: switch to naive refused", "aural a.mp3: switch to naive refused",
                     "doc a.pptx: switch to naive refused", "doc a.eml: switch to naive refused"):
            val = self.case("validate_document_update_fields", name)["output"]
            self.assertEqual((val["message"], val["code"]),
                             ("the automatically detected parser type cannot be changed", 102), name)
        trig = self.case("DocumentService.trigger_enrichment_backfill_on_config_change",
                         "change on a running document: not queued")["output"]["calls"]
        self.assertEqual([x["call"] for x in trig], ["DocumentService.get_by_id"])
        self.assertEqual(self.case("DocumentService.trigger_enrichment_backfill_on_config_change",
                                   "no change: no re-read")["output"]["calls"], [])
        guard = self.case("update_dataset vision guard block", "enable on a dataset with chunks: refused")["output"]
        self.assertEqual(guard["return"][0], False)
        ext = self.case("update_dataset ext + auto_metadata_config block",
                        "ext parser_config wins over the mapped auto_metadata_config")["output"]
        self.assertEqual(ext["parser_config"], {"chunk_token_num": 128})
        kb = self.case("_run_sync apply_kb block", "apply_kb copies the three keys")["output"]["stored_after"]
        self.assertEqual((kb["llm_id"], kb["enable_metadata"]), ("chat@inst@Provider", True))


class GeneratorTests(unittest.TestCase):
    def test_golden_is_what_the_vendored_helpers_return(self):
        committed = load(GOLDEN)
        for seed in ("0", "1"):
            with self.subTest(seed=seed):
                code, out, err = generate(GENERATOR, seed)
                self.assertEqual(code, 0, err[-3000:])
                fresh = json.loads(out)
                self.assertEqual(list(fresh["helpers"]), list(committed["helpers"]))
                for helper, body in committed["helpers"].items():
                    new = fresh["helpers"][helper]
                    self.assertEqual([c["name"] for c in new["cases"]], [c["name"] for c in body["cases"]], helper)
                    for a, b in zip(new["cases"], body["cases"]):
                        with self.subTest(seed=seed, helper=helper, case=b["name"]):
                            self.assertEqual(a, b)
                self.assertEqual(fresh["header"], committed["header"])
                self.assertEqual(out, GOLDEN.read_bytes())

    def scratch_copy(self):
        """The generator's inputs in a temporary tree (it derives every path from its own location)."""
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root)
        committed = load(GOLDEN)
        for rel in ["harness/gen_fork_settings_golden.py", "manifest.json", "testdata/fork_settings_corpus.json"] + [
                "vendor/" + f for f in committed["header"]["sources"]]:
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(HERE / rel, root / rel)
        return root, committed

    def revendored(self, rel, old, new):
        """Generate from a scratch tree whose vendored `rel` has `old` replaced by `new` (manifest updated)."""
        root, committed = self.scratch_copy()
        target = root / "vendor" / rel
        text = target.read_text()
        self.assertEqual(text.count(old), 1)
        target.write_text(text.replace(old, new))
        manifest = load(root / "manifest.json")
        manifest["files"][rel]["sha256"] = hashlib.sha256(target.read_bytes()).hexdigest()
        (root / "manifest.json").write_text(json.dumps(manifest))
        return generate(root / "harness" / "gen_fork_settings_golden.py") + (committed,)

    def test_a_vendored_file_off_the_manifest_refuses_generation(self):
        root, _ = self.scratch_copy()
        target = root / "vendor" / "api" / "utils" / "api_utils.py"
        target.write_bytes(target.read_bytes() + b"\n")
        code, _, err = generate(root / "harness" / "gen_fork_settings_golden.py")
        self.assertNotEqual(code, 0)
        self.assertIn("api/utils/api_utils.py does not match manifest.json", err)

    def test_a_changed_helper_changes_the_golden(self):
        rel = "api/utils/api_utils.py"
        old = "            if key in base_dict and isinstance(val, dict) and isinstance(base_dict[key], dict):"
        code, out, err, committed = self.revendored(rel, old, old[:-1] + " and val:")  # an empty dict now replaces
        self.assertEqual(code, 0, err[-3000:])
        fresh = json.loads(out)
        moved = [c["name"] for new, old_body in zip(fresh["helpers"].values(), committed["helpers"].values())
                 for c, d in zip(new["cases"], old_body["cases"]) if c != d]
        self.assertIn("empty nested dict keeps the default", moved)
        self.assertNotEqual(fresh["header"]["sources"][rel], committed["header"]["sources"][rel])

    # A re-vendored helper that needs a name or attribute the harness does not provide must stop generation, also
    # inside the fork's own `except Exception: logging.exception(...)` (review F-a finding 6).
    QUEUE = 'cls._maybe_queue_artifact_enrichment({"id": doc.id, "priority": getattr(doc, "priority", 0) or 0}, doc)'

    def test_a_swallowed_harness_name_error_stops_generation(self):
        code, out, err, _ = self.revendored(
            "api/db/services/document_service.py", self.QUEUE,
            self.QUEUE.replace('getattr(doc, "priority", 0) or 0', "PRIORITY_FLOOR"))
        self.assertNotEqual(code, 0)
        self.assertEqual(out, b"")
        self.assertIn("NameError: name 'PRIORITY_FLOOR' is not defined", err)

    def test_a_swallowed_stub_attribute_error_stops_generation(self):
        code, out, err, _ = self.revendored("api/db/services/document_service.py", self.QUEUE,
                                            self.QUEUE.replace('"id": doc.id', '"id": doc.uuid'))
        self.assertNotEqual(code, 0)
        self.assertEqual(out, b"")
        self.assertIn("AttributeError", err)
        self.assertIn("uuid", err)

    def test_a_swallowed_stub_signature_mismatch_stops_generation(self):
        code, out, err, _ = self.revendored("api/db/services/document_service.py", self.QUEUE,
                                            self.QUEUE[:-1] + ', "config-change")')
        self.assertNotEqual(code, 0)
        self.assertEqual(out, b"")
        self.assertIn("TypeError: too many positional arguments", err)

    def test_a_statement_between_the_config_and_reparse_blocks_stops_generation(self):
        anchor = '    if "pipeline_id" in req:\n'
        code, out, err, _ = self.revendored(
            "api/apps/restful_apis/document_api.py", anchor,
            "    parser_config_ocr_override_changed = bool(parser_config_ocr_override_changed)\n" + anchor)
        self.assertNotEqual(code, 0)
        self.assertIn("the reparse block right after the parser_config block", err)


class ForkValidatorTests(unittest.TestCase):
    """Lab tier: run against production's pydantic and the vendored request models."""

    @classmethod
    def setUpClass(cls):
        try:
            import pydantic
        except ImportError:
            raise unittest.SkipTest("pydantic is not installed (lab runtime only)")
        if pydantic.VERSION != PRODUCTION_PYDANTIC:
            raise unittest.SkipTest("pydantic %s is not production's %s (lab runtime only)" % (
                pydantic.VERSION, PRODUCTION_PYDANTIC))
        import lab_imports
        from unittest.mock import patch
        # activate() sets the vendor tree as the project base; restored when the class ends, so a later class
        # that loads plan mode under /lab-assets does not find a foreign project base.
        environ = patch.dict(os.environ)
        environ.start()
        cls.addClassCleanup(environ.stop)
        lab_imports.activate()
        from api.utils.validation_utils import UpdateDatasetReq, UpdateDocumentReq
        cls.document_model, cls.dataset_model, cls.error = UpdateDocumentReq, UpdateDatasetReq, pydantic.ValidationError
        spec = importlib.util.spec_from_file_location("gen_fork_settings_golden", GENERATOR)
        generator = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(generator)
        generator.extract()
        cls.normalise = staticmethod(generator.NS["_normalize_legacy_raptor_config"])
        cls.golden = load(GOLDEN)["helpers"]

    def accepts(self, model, body):
        try:
            model(**body)
        except self.error:
            return False
        return True

    def test_validated_tags_match_the_fork_request_models(self):
        checked = 0
        for helper in DOCUMENT_REQUEST_HELPERS + DATASET_REQUEST_HELPERS:
            for c in self.golden[helper]["cases"]:
                body = copy.deepcopy(c["input"]["req"])
                if helper in DOCUMENT_REQUEST_HELPERS:
                    self.normalise(body)  # the route runs it on the raw body before validation
                    accepted = self.accepts(self.document_model, body)
                else:  # the dump's aliases back to field names, plus the injected path id
                    body = {{"parser_id": "chunk_method", "embd_id": "embedding_model"}.get(k, k): v
                            for k, v in body.items()}
                    accepted = self.accepts(self.dataset_model, dict(body, dataset_id="0123456789ab11ef8123456789abcdef"))
                with self.subTest(helper=helper, case=c["name"]):
                    self.assertEqual(c.get("validated", True), accepted)
                checked += 1
        self.assertGreater(checked, 200)


if __name__ == "__main__":
    unittest.main()
