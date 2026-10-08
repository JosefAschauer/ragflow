"""Gate F slice F-a: testdata/fork_settings_golden.json is what the vendored fork settings helpers return.

CommittedGoldenTests read only JSON and the manifest and run anywhere: the source digests the golden was generated
from equal manifest.json's, so a re-vendor that changes any of those files fails here until the golden is
regenerated (and the Go ports re-checked against the new file).

GeneratorTests regenerate the golden in child interpreters and diff it. The generator is stdlib-only (it cuts the
helpers' source by `ast` and never imports the vendored tree), so this runs on the host as well as in the lab
runtime; two hash seeds show the output does not depend on set order. The digest gate and the drift diff are
themselves pinned on a scratch copy of the generator's inputs (a vendored file that disagrees with the manifest
refuses generation; a changed helper changes the output)."""
import hashlib
import json
import os
import re
from pathlib import Path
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
F_SET_1 = re.compile(r"F-SET-1\b")
SHAPE_LEAVES = {"null", "bool", "int", "float", "str", "list"}


def load(path):
    return json.loads(Path(path).read_bytes())


def generate(generator, seed="0"):
    proc = subprocess.run([sys.executable, "-B", str(generator)], capture_output=True, timeout=300,
                          env=dict(os.environ, PYTHONHASHSEED=seed))
    return proc.returncode, proc.stdout, proc.stderr.decode(errors="replace")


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

    def test_source_digests_equal_the_manifest(self):
        manifest = load(MANIFEST)
        self.assertEqual(self.header["manifest_source_head"], manifest["source_head"])
        self.assertTrue(self.header["sources"])
        for rel, digest in self.header["sources"].items():
            with self.subTest(file=rel):
                self.assertEqual(digest, manifest["files"][rel]["sha256"],
                                 "vendored %s changed: regenerate testdata/fork_settings_golden.json" % rel)
        self.assertEqual({p["file"] for p in self.header["extracted"].values()}, set(self.header["sources"]))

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
        for helper, body in self.helpers.items():
            names = [c["name"] for c in body["cases"]]
            self.assertEqual(len(names), len(set(names)), helper)
            for c in body["cases"]:
                self.assertEqual(("output" in c) + ("exception" in c), 1, (helper, c["name"]))

    def test_deviations_are_declared(self):
        declared = set(self.header["deviations"])
        for helper, body in self.helpers.items():
            for c in body["cases"]:
                for dev in filter(None, (c.get("deviation") or "").split(", ")):
                    self.assertIn(dev, declared, (helper, c["name"]))

    def test_vision_parser_config_keys(self):
        keys = self.case("VISION_PARSER_CONFIG_KEYS", "value")["output"]
        self.assertEqual(len(keys), 19)
        self.assertIn("enable_vision_rag", keys)

    def test_parser_ids(self):
        for pid in FORK_PARSER_IDS:
            self.assertIn("output", self.case("get_parser_config", "%s, no config" % pid))
        audio = self.case("get_parser_config", "audio, no config (F-SET-11)")
        self.assertEqual((audio["exception"], audio["deviation"]), ({"type": "KeyError", "str": "'audio'"}, "F-SET-11"))
        general = self.case("get_parser_config", "general (Go id, untranslated)")
        self.assertEqual(general["exception"], {"type": "KeyError", "str": "'general'"})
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

    def test_fork_defect_rows(self):
        f_set_5 = self.case("update_dataset parser_config block",
                            "parent_child absent over stored parent-child on (F-SET-5)")["output"]["parser_config"]
        self.assertEqual((f_set_5["children_delimiter"], f_set_5["enable_children"]), ("", False))
        # F-SET-1 is exactly the cases where the fork wrote method defaults (or raised trying to: audio)
        fired = 0
        for helper in ("document PATCH config path", "update_chunk_method"):
            for c in self.helpers[helper]["cases"]:
                with self.subTest(helper=helper, case=c["name"]):
                    defaults = "output" in c and any(x["call"] == "get_parser_config" for x in c["output"]["calls"])
                    audio = c.get("exception") == {"type": "KeyError", "str": "'audio'"}
                    self.assertEqual(bool(F_SET_1.search(c.get("deviation", ""))), defaults or audio)
                    self.assertEqual(bool(F_SET_1.search(c["name"])), defaults or audio)
                    fired += defaults
        self.assertGreater(fired, 10)
        self.assertNotIn("deviation", self.case("document PATCH config path", "chunk_method with empty parser_config: "
                                                                             "the merged config is written, no defaults"))
        refused = self.case("document PATCH config path", "ocr_override change, reset refuses (F-SET-10)")["output"]
        self.assertEqual(refused["return"], self.header["reset_refusal_fixture"])
        self.assertEqual(refused["stored_after"]["ocr_override"]["mode"], "explicit")  # written before the refusal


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

    def test_a_vendored_file_off_the_manifest_refuses_generation(self):
        root, _ = self.scratch_copy()
        target = root / "vendor" / "api" / "utils" / "api_utils.py"
        target.write_bytes(target.read_bytes() + b"\n")
        code, _, err = generate(root / "harness" / "gen_fork_settings_golden.py")
        self.assertNotEqual(code, 0)
        self.assertIn("api/utils/api_utils.py does not match manifest.json", err)

    def test_a_changed_helper_changes_the_golden(self):
        root, committed = self.scratch_copy()
        rel = "api/utils/api_utils.py"
        target = root / "vendor" / rel
        text = target.read_text()
        old = "            if key in base_dict and isinstance(val, dict) and isinstance(base_dict[key], dict):"
        self.assertEqual(text.count(old), 1)
        target.write_text(text.replace(old, "            if key in base_dict and isinstance(val, dict):"))
        manifest = load(root / "manifest.json")
        manifest["files"][rel]["sha256"] = hashlib.sha256(target.read_bytes()).hexdigest()
        (root / "manifest.json").write_text(json.dumps(manifest))
        code, out, err = generate(root / "harness" / "gen_fork_settings_golden.py")
        self.assertEqual(code, 0, err[-3000:])
        fresh = json.loads(out)
        moved = [c["name"] for new, old_body in zip(fresh["helpers"].values(), committed["helpers"].values())
                 for c, d in zip(new["cases"], old_body["cases"]) if c != d]
        self.assertIn("scalar replaced by a dict", moved)
        self.assertNotEqual(fresh["header"]["sources"][rel], committed["header"]["sources"][rel])


if __name__ == "__main__":
    unittest.main()
