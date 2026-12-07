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
        lab_ids = re.compile(r"\b(%s)\b" % "|".join(map(re.escape, self.header["deviations"]))) \
            if self.header["deviations"] else None
        for helper, body in self.helpers.items():
            names = [c["name"] for c in body["cases"]]
            self.assertEqual(len(names), len(set(names)), helper)
            for c in body["cases"]:
                self.assertEqual(("output" in c) + ("exception" in c), 1, (helper, c["name"]))
                self.assertLessEqual(("lab_output" in c) + ("lab_exception" in c), 1, (helper, c["name"]))
                if lab_ids is not None:
                    self.assertIsNone(lab_ids.search(c["name"]), "deviation ids live in `deviation`, not in names")

    def test_exception_records_are_matched_by_class(self):
        for helper, c in self.all_cases():
            for key in ("exception", "lab_exception"):
                if key in c and "lab_error" not in c[key]:
                    self.assertEqual(c[key]["match"], "class", (helper, c["name"]))
                    self.assertEqual(set(c[key]), {"type", "str", "match"}, (helper, c["name"]))
        self.assertIn("match: class", self.header["case_fields"]["exception"])

    def test_deviations_are_declared_and_used(self):
        # The r34 re-vendor (fork e2261192e) superseded F-SET-1, -10, -11, -12 and -13; the RC-267 re-vendor retired
        # RC-120 (the fork's reset carries the config write). The measured set (U7-G): two lab rules (RC-333 the stage
        # rule, RC-538 the update_chunk_method port boundary) and two declared journals (RC-539, RC-540).
        declared = {dev: entry["kind"] for dev, entry in self.header["deviations"].items()}
        self.assertEqual(declared, {"RC-333": "rule", "RC-538": "rule", "RC-539": "declared journal (pure call)",
                                    "RC-540": "declared journal (no-op write)"})
        used = {}
        for helper, c in self.all_cases():
            for dev in filter(None, (c.get("deviation") or "").split(", ")):
                self.assertIn(dev, declared, (helper, c["name"]))
                used.setdefault(dev, set()).add((helper, c["name"]))
        self.assertEqual(set(used), set(declared))
        self.assertEqual(used["RC-538"], {
            ("update_chunk_method", "method change with parser_config: the reset carries the write"),
            ("update_chunk_method", "same method, document on a pipeline")})
        self.assertEqual(used["RC-539"], {("document PATCH config path",
                                           "chunk_method only, switch to book, reparse blocked")})
        self.assertEqual(used["RC-540"], {
            ("document PATCH config path", "stored config empty, method switch with an empty parser_config"),
            ("document PATCH config path", "pipeline_id with an empty parser_config over a stored empty config")})
        self.assertEqual(len(used["RC-333"]), 4)

    def test_a_deviation_is_exactly_a_case_the_lab_rules_or_declarations_change(self):
        for helper, c in self.all_cases():
            with self.subTest(helper=helper, case=c["name"]):
                self.assertEqual("deviation" in c, lab_result(c) is not None)
                if "deviation" in c:
                    self.assertNotEqual(lab_result(c), result(c))

    def test_a_declared_journal_changes_only_the_calls(self):
        for helper, c in self.all_cases():
            kind = self.header["deviations"].get(c.get("deviation"), {}).get("kind", "")
            if kind.startswith("declared journal"):
                with self.subTest(helper=helper, case=c["name"]):
                    self.assertEqual({k: v for k, v in c["lab_output"].items() if k != "calls"},
                                     {k: v for k, v in c["output"].items() if k != "calls"})
                    self.assertNotEqual(c["lab_output"]["calls"], c["output"]["calls"])

    def test_two_resets_carry_the_write_in_the_last(self):
        # G3 (RC-120 at the tip): same method on a pipeline document plus a config reset: update_chunk_method's
        # pipeline reset carries nothing (carry_config false), the config reset after it carries the write.
        c = self.case("document PATCH config path",
                      "same chunk_method on a pipeline document with an ocr_override change: two resets")
        self.assertNotIn("deviation", c)
        out = c["output"]
        self.assertEqual(out["calls"], [{"call": "reparse_blocked"},
                                        {"call": "reset_document_for_reparse", "pipeline_id": ""},
                                        {"call": "reset_document_for_reparse"},
                                        {"call": "DocumentService.update_parser_config"}])
        self.assertEqual(out["stored_after"]["ocr_override"], c["input"]["req"]["parser_config"]["ocr_override"])
        self.assertIsNone(out["return"])

    def test_vision_change_decision_cases(self):
        # G10: the fixed case list of the _vision_change_decision helper (design R9).
        changes = ("enable on to off", "enable off to on", "model", "model, provider part only", "quantization",
                   "sparse mode", "sparse model", "stages 2 to 3", "stages 3 to 2", "enable off to on at 3 stages")
        raises = ("stages 2 to 3", "enable off to on at 3 stages")
        names = []
        for change in changes:
            for count in ("no points", "legacy points only", "current points"):
                if change in raises and count == "current points":
                    names += ["%s, %s, global vector present" % (change, count),
                              "%s, %s, global vector absent" % (change, count)]
                else:
                    names.append("%s, %s" % (change, count))
        names += ["no change, current points", "non-V7 key change, current points",
                  "inert: vision off, quantization change, current points",
                  "inert: vision off, stages change, current points",
                  "not inert: vision off, model change, current points",
                  "not inert: vision off, sparse change, no points",
                  "sparse off to on, no points", "sparse off to on, legacy points only",
                  "sparse off to on, current points", "current and legacy points add up"]
        cases = self.helpers["_vision_change_decision"]["cases"]
        self.assertEqual([c["name"] for c in cases], names)
        stage = [c for c in cases if c.get("deviation") == "RC-333"]
        self.assertEqual([c["name"] for c in stage], [n for n in names if "global vector" in n])
        for c in stage:
            self.assertEqual(c["lab_output"][0], "refuse")
            self.assertEqual(c["output"][0], "in_place" if c["input"]["has_global"] else "refuse")
        self.assertEqual(self.case("_vision_change_decision", "model, provider part only, current points")["output"][0],
                         "refuse")
        self.assertEqual(self.case("_vision_change_decision", "sparse off to on, current points")["output"],
                         ["in_place", None])

    def test_converge_cases(self):
        # RC-357 / RC-377 (P-RC267 U8-G): the fixed case lists of the four converge families.
        names = lambda helper: [c["name"] for c in self.helpers[helper]["cases"]]  # noqa: E731
        self.assertEqual(names("_converge_failure_text"),
                         ["%s, %s" % (mode, read) for mode in ("none", "int8", "binary")
                          for read in ("not read", "mismatch", "collection level")])
        shapes = ("no handle", "CONVERGED", "UNCONVERGED", "UNCONVERGED on a mode the saved config does not hold",
                  "UNKNOWN, the reader failed", "UNKNOWN, the first row read failed", "UNKNOWN, collection level",
                  "not finished", "not finished, saved config without the key")
        self.assertEqual(names("_converge_response_text, _post_commit_result"),
                         ["%s, over a %s" % (shape, result) for shape in shapes for result in ("success", "failure")])
        self.assertEqual(names("_converge"), [
            "collection absent", "collection equal", "generation 1, collection equal", "the reader fails",
            "the row read fails", "row gone", "vision off: false", "vision off: null", "vision off: absent",
            "vision off: 0", "vision off: empty config", "vision on: 1", "vision on: the string false",
            "collection level", "differing mode: one write, then the read confirms",
            "mismatch: one write, then the read confirms", "null mode reads none: one write",
            "absent mode reads none: equal", "an unknown mode reads none: equal",
            "the write does not take: two writes, then UNCONVERGED",
            "the mode changed between passes: the stall count starts again",
            "the generation moved with the same mode: the stall count starts again",
            "the write fails but was applied",
            "the write fails and did not apply: written again, then the read confirms",
            "a bump before the write: the write gets a 404, the next pass reads the new generation",
            "a row delete before the write: the next pass finds the row gone",
            "a stale overwrite between passes: repaired, ends on the newest row",
            "many new passes in a row: no cap",
            "vision off on a later pass: the earlier read is kept",
            "the row read fails on a later pass: the earlier mode and read are kept",
            "the reader fails on a later pass: the earlier read is kept",
            "collection level on a later pass",
            "collection level on the third pass: UNKNOWN before the stall rule"])
        self.assertEqual(names("update_dataset PageRank failure text"), [
            "a positive value, a store error", "a positive value, the store refused", "0, a store error",
            "0, the store refused"])
        stall = self.case("_converge", "the write does not take: two writes, then UNCONVERGED")["output"]
        self.assertEqual([call[0] for call in stall["calls"]].count("write"), 2)
        self.assertEqual(stall["outcome"][0], "UNCONVERGED")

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
        self.assertEqual(len(keys), 25)
        self.assertIn("enable_vision_rag", keys)
        # RC-247 (invariant 262): the six vision ingestion keys follow the dataset.
        self.assertTrue({"vision_use_toolkit", "vision_pool_strategy", "vision_pool_max_rows", "vision_autocrop",
                         "vision_autocrop_threshold", "vision_search_stages"} <= set(keys))

    def test_method_independent_fork_keys(self):
        # RC-239 (fork 540a3fffb): the 19 keys a chunk-method switch carries besides VISION_PARSER_CONFIG_KEYS
        # (RC-247 moved the six vision ingestion keys into that set).
        keys = self.case("METHOD_INDEPENDENT_FORK_KEYS", "value")["output"]
        self.assertEqual(len(keys), 19)
        self.assertFalse(set(keys) & set(self.case("VISION_PARSER_CONFIG_KEYS", "value")["output"]))
        switched = self.case("update_dataset chunk-method block",
                             "RC-239: method change keeps every method-independent fork key")
        stored = switched["input"]["kb"]["parser_config"]
        self.assertEqual({k: switched["output"]["parser_config"].get(k, "absent") for k in keys},
                         {k: stored[k] for k in keys})

    def test_parser_ids(self):
        for pid in FORK_PARSER_IDS:
            self.assertIn("output", self.case("get_parser_config", "%s, no config" % pid))
        # F-SET-11: audio gets the base defaults; an unknown method is ValueError.
        audio = self.case("get_parser_config", "audio, no config")["output"]
        self.assertEqual((audio["vision_topk"], "chunk_token_num" in audio), (20, False))
        general = self.case("get_parser_config", "general (Go id, untranslated)")
        self.assertEqual(general["exception"]["type"], "ValueError")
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

    def test_f_set_5_only_a_child_chunking_request_flattens(self):
        block = "update_dataset parser_config block"
        kept = self.case(block, "parent_child absent over stored parent-child on (F-SET-5)")["output"]["parser_config"]
        self.assertEqual((kept["children_delimiter"], kept["enable_children"]), ("\n\n", True))
        off = self.case(block, "enable_children false without parent_child (the settings page's off)")["output"]
        self.assertEqual((off["parser_config"]["children_delimiter"], off["parser_config"]["enable_children"]),
                         ("", False))

    def test_f_set_1_stored_keys_win_over_the_method_defaults(self):
        fired = 0
        for helper in ("document PATCH config path", "update_chunk_method"):
            for c in self.helpers[helper]["cases"]:
                calls = [x for x in c.get("output", {}).get("calls", []) if x["call"] == "get_parser_config"]
                if not calls or not isinstance(c["input"]["stored"], dict):
                    continue
                with self.subTest(helper=helper, case=c["name"]):
                    stored = dict(c["input"]["stored"])
                    ext = stored.pop("ext", None)
                    flat = dict(ext, **stored) if isinstance(ext, dict) else stored
                    after = c["output"]["stored_after"]
                    self.assertNotIn("ext", after)
                    for key, value in flat.items():
                        if isinstance(value, dict) and isinstance(after.get(key), dict):
                            self.assertLessEqual(value.items(), after[key].items(), key)
                        else:
                            self.assertEqual(after.get(key), value, key)
                    fired += 1
        self.assertGreater(fired, 10)
        nested = self.case("update_chunk_method", "method change over a partial raptor: nested defaults added")
        raptor = nested["output"]["stored_after"]["raptor"]
        self.assertEqual((raptor["use_raptor"], raptor["max_token"]), (False, 256))
        folded = self.case("update_chunk_method", "stored legacy ext folded and removed")["output"]["stored_after"]
        self.assertEqual((folded["toc_extraction"], folded["layout_recognize"], "ext" in folded), (True, "Docling", False))

    def test_f_set_6_document_ext_is_flattened_and_removed(self):
        merged = self.case("merge_document_parser_config", "submitted ext merged top level, not kept as a key")["output"]
        self.assertEqual((merged["ocr_override"]["mode"], "ext" in merged), ("explicit", False))
        legacy = self.case("merge_document_parser_config", "stored legacy ext folded, the stored top level wins")["output"]
        self.assertEqual(legacy, {"a": 1, "b": 3, "c": 4})
        patch = self.case("document PATCH config path", "stored legacy ext removed by a config change (F-SET-6)")["output"]
        self.assertEqual(("ext" in patch["stored_after"], patch["stored_after"]["toc_extraction"],
                          patch["stored_after"]["chunk_token_num"]), (False, True, 256))

    def test_f_set_10_refuses_before_writing(self):
        c = self.case("document PATCH config path", "ocr_override change, reset refuses")
        self.assertNotIn("deviation", c)
        self.assertIs(c.get("validated", True), True)  # reachable: `de` is an OcrLanguage
        self.assertEqual(c["output"]["return"], self.header["reset_refusal_fixture"])
        self.assertEqual(c["output"]["stored_after"], c["input"]["stored"])
        self.assertEqual(c["output"]["calls"], [{"call": "reparse_blocked", "refused": True}])
        # RC-120 at the tip: update_chunk_method computes the defaults before its reset, which refuses.
        chunk = self.case("update_chunk_method", "method change, reset refuses")["output"]
        self.assertEqual([x["call"] for x in chunk["calls"]], ["get_parser_config", "reset_document_for_reparse"])

    def test_f_set_12_reset_to_inherit_is_persisted(self):
        c = self.case("document PATCH config path", "UI: enrichment override dialog, reset to inherit")
        reset_keys = c["input"]["req"]["parser_config_reset_keys"]
        self.assertTrue(reset_keys and all(k in c["input"]["stored"] for k in reset_keys))  # the snapshot has them
        self.assertFalse(any(k in c["output"]["stored_after"] for k in reset_keys))
        queue = [x for x in c["output"]["calls"] if x["call"] == "DocumentService._maybe_queue_artifact_enrichment"]
        self.assertFalse(any(k in queue[0]["enrichment_config"] for k in reset_keys))

    def test_f_set_13_only_an_explicit_clear_drops_raptor(self):
        for helper, name in (("_propagate_vision_settings_to_unparsed_documents",
                              "vision enabled: an unparsed document gets the changed keys"),
                             ("update_metadata_config write", "metadata list over a snapshot with raptor"),
                             ("DocumentService.update_parser_config (pure part)",
                              "config without raptor keeps the stored raptor")):
            c = self.case(helper, name)
            with self.subTest(helper=helper):
                after = c["output"].get("stored_after", c["output"].get("parser_config"))
                if helper.startswith("_propagate"):
                    after = after["d1"]
                self.assertIn("raptor", after)
        pure = "DocumentService.update_parser_config (pure part)"
        self.assertNotIn("raptor", self.case(pure, "config with empty raptor deletes the stored raptor")["output"][
            "parser_config"])
        for name, sent in (("config with null raptor stores null", None), ("config with false raptor stores false", False),
                           ("empty raptor over a row without raptor is stored", {}),
                           ("null raptor over a row without raptor is stored", None)):
            self.assertEqual(self.case(pure, name)["output"]["parser_config"]["raptor"], sent, name)

    def test_f_set_11_audio_gets_the_base_defaults(self):
        for helper, name in (("update_chunk_method", "switch to audio, no parser_config"),
                             ("document PATCH config path", "chunk_method only, switch to audio")):
            c = self.case(helper, name)
            with self.subTest(helper=helper):
                self.assertIn({"call": "get_parser_config", "chunk_method": "audio"}, c["output"]["calls"])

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
                        "ext refusal before the auto_metadata_config mapping")["output"]
        self.assertEqual(ext, [False, "'ext' may only set similarity_threshold, vector_similarity_weight; refused: "
                                      "parser_config"])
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

    def test_a_statement_between_the_reset_setup_and_the_reset_block_stops_generation(self):
        anchor = '    if "pipeline_id" in req:\n'
        code, out, err, _ = self.revendored(
            "api/apps/restful_apis/document_api.py", anchor,
            "    parser_config_ocr_override_changed = bool(parser_config_ocr_override_changed)\n" + anchor)
        self.assertNotEqual(code, 0)
        self.assertIn("the reset block right after the reset setup", err)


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
