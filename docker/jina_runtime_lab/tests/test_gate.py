"""Pins for gate/u0b_gate.py: the metric and verdict functions, and one end-to-end run against CPU stubs."""

from __future__ import annotations

import copy
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

import numpy as np

LAB = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(LAB / "gate"))
import u0b_gate as gate  # noqa: E402


def _collected(seed: int = 0, queries: int = 6, pages: int = 8, passages: int = 7) -> gate.Collected:
    rng = np.random.default_rng(seed)

    def mv(rows):
        return rng.standard_normal((rows, 128))

    return gate.Collected(
        multivectors={
            "query_mv_single": [mv(5 + i % 3) for i in range(queries)],
            "query_mv_batch": [mv(5 + i % 3) for i in range(queries)],
            "page_mv_single": [mv(40 + i) for i in range(pages)],
            "page_mv_batch": [mv(40 + i) for i in range(pages)],
        },
        singles={"query_sv_single": [rng.standard_normal(2048) for _ in range(queries)]},
        passage_scores=[list(rng.uniform(1, 5, passages)) for _ in range(queries)],
    )


class VerdictPin(unittest.TestCase):
    def test_identical_sides_pass(self):
        side = _collected()
        report = gate.evaluate(side, copy.deepcopy(side))
        self.assertEqual(report["verdict"], "PASS", report["failures"])
        self.assertAlmostEqual(report["summary"]["worst_token_cosine_min"], 1.0)

    def test_token_count_mismatch_is_drift(self):
        reference = _collected()
        native = copy.deepcopy(reference)
        native.multivectors["page_mv_batch"][2] = native.multivectors["page_mv_batch"][2][:-1]
        report = gate.evaluate(native, reference)
        self.assertEqual(report["verdict"], "JinaDrift")
        self.assertEqual(report["failures"], ["page_mv_batch[2]"])

    def test_one_drifting_token_fails_the_minimum(self):
        reference = _collected()
        native = copy.deepcopy(reference)
        native.multivectors["query_mv_single"][1][0] = -native.multivectors["query_mv_single"][1][0]
        report = gate.evaluate(native, reference)
        self.assertIn("query_mv_single[1]", report["failures"])

    def test_one_token_below_the_minimum_with_a_passing_mean(self):
        reference = _collected()
        native = copy.deepcopy(reference)
        page = native.multivectors["page_mv_single"][5]
        row = page[3] / np.linalg.norm(page[3])
        orth = np.random.default_rng(5).standard_normal(row.shape)
        orth -= orth.dot(row) * row
        orth /= np.linalg.norm(orth)
        page[3] = 0.98 * row + np.sqrt(1 - 0.98**2) * orth
        m = gate.multivector_metrics(page, reference.multivectors["page_mv_single"][5])
        self.assertGreater(m["cosine_mean"], gate.TOKEN_COSINE_MEAN)
        self.assertLess(m["cosine_min"], gate.TOKEN_COSINE_MIN)
        self.assertEqual(gate.evaluate(native, reference)["failures"], ["page_mv_single[5]"])

    def test_small_uniform_drift_fails_the_mean(self):
        reference = _collected()
        native = copy.deepcopy(reference)
        rng = np.random.default_rng(9)
        page = native.multivectors["page_mv_single"][0]
        native.multivectors["page_mv_single"][0] = page + 0.06 * np.linalg.norm(page, axis=1, keepdims=True) * rng.standard_normal(page.shape) / np.sqrt(128)
        m = gate.multivector_metrics(native.multivectors["page_mv_single"][0], page)
        self.assertGreater(m["cosine_min"], gate.TOKEN_COSINE_MIN)
        self.assertLess(m["cosine_mean"], gate.TOKEN_COSINE_MEAN)
        self.assertIn("page_mv_single[0]", gate.evaluate(native, reference)["failures"])

    def test_single_vector_drift(self):
        reference = _collected()
        native = copy.deepcopy(reference)
        v = native.singles["query_sv_single"][3]
        native.singles["query_sv_single"][3] = v + 0.05 * np.linalg.norm(v) * np.random.default_rng(4).standard_normal(v.shape) / np.sqrt(v.size)
        self.assertEqual(gate.evaluate(native, reference)["failures"], ["query_sv_single[3]"])

    def test_top5_order_change_is_drift(self):
        reference = _collected()
        native = copy.deepcopy(reference)
        q = native.multivectors["query_mv_single"][0]
        scores = [gate.maxsim(q, p) for p in native.multivectors["page_mv_single"]]
        first, second = gate.top_k(scores)[:2]
        pages = native.multivectors["page_mv_single"]
        pages[first], pages[second] = pages[second], pages[first]
        failures = gate.evaluate(native, reference)["failures"]
        self.assertIn("page_maxsim_top5[0]", failures)

    def test_passage_score_tolerance(self):
        reference = _collected()
        native = copy.deepcopy(reference)
        native.passage_scores[2] = [s * 1.005 for s in native.passage_scores[2]]
        self.assertEqual(gate.evaluate(native, reference)["verdict"], "PASS")
        native.passage_scores[2] = [s * 1.02 for s in reference.passage_scores[2]]
        self.assertEqual(gate.evaluate(native, reference)["failures"], ["passage_score[2]"])

    def test_page_image_span_matches_the_processor_prompt(self):
        golden = json.loads((LAB / "tests" / "fixtures" / "rope_golden.json").read_text())
        for ids, mask in zip(golden["input_ids"], golden["attention_mask"]):
            ids = ids[: sum(mask)]
            image = [i for i, token in enumerate(ids) if token == 151655]
            self.assertEqual(gate.page_image_span(len(ids)), (image[0], image[-1] + 1))

    def test_page_metrics_localise_an_image_token_drift(self):
        rng = np.random.default_rng(6)
        reference = rng.standard_normal((30, 128))
        native = reference.copy()
        start, end = gate.page_image_span(30)
        native[start:end] += 0.3 * rng.standard_normal((end - start, 128))
        m = gate.multivector_metrics(native, reference, (start, end))
        self.assertTrue(m["argmin_in_image_span"])
        self.assertAlmostEqual(m["cosine_mean_text_tokens"], 1.0)
        self.assertLess(m["cosine_mean_image_tokens"], 0.99)

    def test_maxsim_matches_hand_computation(self):
        q = np.array([[1.0, 0.0], [0.0, 2.0], [0.0, 0.0]])
        d = np.array([[3.0, 0.0], [1.0, 1.0]])
        self.assertAlmostEqual(gate.maxsim(q, d), 1.0 + 1.0 / np.sqrt(2))

    def test_health_mismatches_invalidate(self):
        ok = {"status": "ok", "model": "jinaai/jina-embeddings-v4", "device": "cuda", "dtype": "bfloat16", "batch_size": 1}
        self.assertEqual(gate.check_health(ok, dict(ok), False), [])
        self.assertTrue(gate.check_health({**ok, "batch_size": 8}, ok, False))
        self.assertEqual(gate.check_health({**ok, "batch_size": 8}, ok, True), [])
        self.assertTrue(gate.check_health({**ok, "dtype": "float32"}, ok, True))
        self.assertTrue(gate.check_health({**ok, "device": "cpu"}, ok, True))


class ReviewR1Pin(unittest.TestCase):
    """Code review r1: F2 bit-identical sides, F3 overall verdict over both runs, F4 batch top-5."""

    def test_bit_identical(self):
        side = _collected()
        self.assertTrue(gate.bit_identical(side, copy.deepcopy(side)))
        near = copy.deepcopy(side)
        near.singles["query_sv_single"][0] = near.singles["query_sv_single"][0] * (1 + 1e-7)
        self.assertFalse(gate.bit_identical(near, side))
        scores = copy.deepcopy(side)
        scores.passage_scores[0][0] += 1e-9
        self.assertFalse(gate.bit_identical(scores, side))

    def test_batch_top5_order_change_is_drift(self):
        reference = _collected()
        native = copy.deepcopy(reference)
        q = native.multivectors["query_mv_batch"][0]
        scores = [gate.maxsim(q, p) for p in native.multivectors["page_mv_batch"]]
        first, second = gate.top_k(scores)[:2]
        pages = native.multivectors["page_mv_batch"]
        pages[first], pages[second] = pages[second], pages[first]
        failures = gate.evaluate(native, reference)["failures"]
        self.assertIn("page_maxsim_top5_batch[0]", failures)
        self.assertNotIn("page_maxsim_top5[0]", failures)

    @staticmethod
    def _report(verdict, native_batch, reference_batch=1):
        return {"verdict": verdict, "health": {"native": {"batch_size": native_batch}, "reference": {"batch_size": reference_batch}}}

    def test_overall_verdict_is_the_singleton_run(self):
        r = self._report
        self.assertEqual(gate.overall_verdict(r("PASS", 1), r("JinaDrift", 8))["verdict"], "PASS")
        self.assertEqual(gate.overall_verdict(r("PASS", 1))["verdict"], "PASS")
        self.assertEqual(gate.overall_verdict(r("JinaDrift", 1), r("PASS", 8))["verdict"], "JinaDrift")
        self.assertEqual(gate.overall_verdict(r("PASS", 8))["verdict"], "GateInvalid")
        self.assertEqual(gate.overall_verdict(r("PASS", 1, 8))["verdict"], "GateInvalid")
        self.assertEqual(gate.overall_verdict({"verdict": "GateError"})["verdict"], "GateError")
        self.assertEqual(gate.overall_verdict(r("PASS", 1), r("JinaDrift", 8))["measurements"]["padded"]["verdict"], "JinaDrift")

    def test_identity_rules(self):
        native = {"loader": "jina_v4_native", "instance": "h:1:2"}
        self.assertEqual(gate.identity_problems(native, {}), [])
        self.assertEqual(gate.identity_problems(native, {"instance": "h:9:9"}), [])
        self.assertTrue(gate.identity_problems({}, {}))
        self.assertTrue(gate.identity_problems({"loader": "jina_v4_native"}, {}))
        self.assertTrue(gate.identity_problems(native, {"loader": "jina_v4_native", "instance": "x"}))
        self.assertTrue(gate.identity_problems(native, {"instance": "h:1:2"}))

    def test_paired_run_identity(self):
        run = {"native": _collected(1), "reference": _collected(2)}
        moved = {"native": _collected(3), "reference": copy.deepcopy(run["reference"])}
        report = {"health": {"native": {"batch_size": 8}, "reference": {"batch_size": 1}}}
        self.assertTrue(gate.identity_from_paired_run(run, moved, report)["proven"])
        looped = {"native": _collected(3), "reference": _collected(4)}  # the reference moved with the native
        self.assertFalse(gate.identity_from_paired_run(run, looped, report)["proven"])
        self.assertFalse(gate.identity_from_paired_run(run, copy.deepcopy(run), report)["proven"])
        same_batch = {"health": {"native": {"batch_size": 1}, "reference": {"batch_size": 1}}}
        self.assertFalse(gate.identity_from_paired_run(run, moved, same_batch)["proven"])

    def test_vectors_round_trip(self):
        sides = {"native": _collected(5), "reference": _collected(6)}
        with tempfile.TemporaryDirectory() as tmp:
            gate.save_vectors(Path(tmp) / "v.npz", sides)
            loaded = gate.load_vectors(Path(tmp) / "v.npz")
        for side in sides:
            self.assertEqual(set(loaded[side].multivectors), set(sides[side].multivectors))
            self.assertEqual(set(loaded[side].singles), set(sides[side].singles))
            for name, items in sides[side].multivectors.items():
                self.assertTrue(all(np.array_equal(a.astype(np.float32), b) for a, b in zip(items, loaded[side].multivectors[name])))
            np.testing.assert_allclose(loaded[side].passage_scores, sides[side].passage_scores)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class GateEndToEndPin(unittest.TestCase):
    """The whole script over HTTP against two stub runtimes and the real fixtures."""

    def _stub(self, noise: str, batch: str = "1", fail: str = "", drop_image: bool = False, native: bool = False,
              instance: str = ""):
        port = _free_port()
        env = {**os.environ, "STUB_NOISE": noise, "STUB_BATCH": batch, "STUB_FAIL": fail,
               "STUB_DROP_IMAGE": "1" if drop_image else "", "STUB_LOADER": "jina_v4_native" if native else "",
               "STUB_INSTANCE": instance}
        proc = subprocess.Popen(
            [sys.executable, "-B", "-m", "uvicorn", "gate_stub:app", "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"],
            cwd=str(Path(__file__).resolve().parent), env=env,
        )
        self.addCleanup(proc.wait, 10)
        self.addCleanup(proc.terminate)
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", port), 0.2).close()
                return f"http://127.0.0.1:{port}"
            except OSError:
                time.sleep(0.1)
        self.fail("stub did not start")

    def _run(self, native: str, reference: str, *extra: str, vectors: list | None = None, out: str | None = None):
        with tempfile.TemporaryDirectory() as tmp:
            out = out or tmp
            code = gate.main(["--native", native, "--reference", reference, "--out", out, "--fixtures", str(LAB / "gate"), *extra])
            if vectors is not None and (Path(out) / "u0b_gate_vectors.npz").exists():
                with np.load(Path(out) / "u0b_gate_vectors.npz") as saved:
                    vectors.extend(saved.files)
            return code, json.loads((Path(out) / "u0b_gate_report.json").read_text())

    def test_bit_identical_outputs_of_distinct_runtimes_pass_and_a_drifting_one_fails(self):
        reference = self._stub("0")
        saved: list[str] = []
        with tempfile.NamedTemporaryFile("w", suffix=".json") as facts:
            json.dump({"started_at": "2026-10-29T13:58:59Z", "refs_main": "853c867b"}, facts)
            facts.flush()
            code, report = self._run(self._stub("0", native=True), reference, "--production-facts", facts.name, vectors=saved)
        self.assertEqual((code, report["verdict"]), (0, "PASS"), report.get("failures") or report.get("problems"))
        self.assertTrue(report["bit_identical"])
        self.assertEqual(report["production"]["refs_main"], "853c867b")
        self.assertIn("native/page_mv_batch/19", saved)
        self.assertIn("reference/passage_scores", saved)
        page = next(f for f in report["fixtures"] if f["fixture"] == "page_mv_single[0]")
        self.assertIn("argmin_in_image_span", page)
        self.assertEqual(report["summary"]["fixtures"], 20 * 4 + 20 * 4)
        self.assertEqual(report["summary"]["rankings"], 20 + 20 + 20)
        code, report = self._run(self._stub("0.05", native=True), reference)
        self.assertEqual((code, report["verdict"]), (1, "JinaDrift"))
        self.assertFalse(report["bit_identical"])

    def test_one_runtime_behind_both_urls_is_invalid(self):
        native = self._stub("0", native=True, instance="host-a:7:1")
        code, report = self._run(native + "/", native)
        self.assertEqual((code, report["verdict"]), (2, "GateInvalid"))
        self.assertIn("same", report["problems"][0])
        # a second address of the same runtime: a different URL, the same /health identity
        alias = self._stub("0", native=True, instance="host-a:7:1")
        code, report = self._run(native, alias)
        self.assertEqual((code, report["verdict"]), (2, "GateInvalid"))
        self.assertTrue(any("native loader" in p for p in report["problems"]))
        self.assertTrue(any("same instance" in p for p in report["problems"]))

    def test_native_without_identity_is_invalid(self):
        code, report = self._run(self._stub("0"), self._stub("0"))
        self.assertEqual((code, report["verdict"]), (2, "GateInvalid"))
        self.assertIn("does not identify", report["problems"][0])

    def test_item_count_mismatch_is_gate_error_with_report(self):
        code, report = self._run(self._stub("0", drop_image=True, native=True), self._stub("0"))
        self.assertEqual((code, report["verdict"]), (3, "GateError"))
        self.assertIn("item counts differ", report["error"])

    def test_failed_request_is_gate_error_with_partial_data(self):
        saved: list[str] = []
        code, report = self._run(self._stub("0", fail="/score", native=True), self._stub("0"), vectors=saved)
        self.assertEqual((code, report["verdict"], report["side"]), (3, "GateError", "native"))
        self.assertIn("500", report["error"])
        self.assertIn("reference/passage_scores", saved)
        self.assertIn("native/passage_sv_batch/19", saved)
        code, report = self._run("http://127.0.0.1:1", self._stub("0"))
        self.assertEqual((code, report["verdict"]), (3, "GateError"))

    def test_singleton_run_decides_and_the_padded_run_is_recorded(self):
        reference = self._stub("0")
        native_padded = self._stub("0.05", batch="8", native=True)  # drifts, like the bf16 padded run
        code, report = self._run(native_padded, reference)
        self.assertEqual((code, report["verdict"]), (2, "GateInvalid"))  # batch mismatch needs the flag
        with tempfile.TemporaryDirectory() as root:
            singleton, padded, overall = f"{root}/b1", f"{root}/b8", f"{root}/overall.json"
            self.assertEqual(self._run(self._stub("0", native=True), reference, out=singleton)[0], 0)
            self.assertEqual(self._run(native_padded, reference, "--allow-batch-mismatch", out=padded)[0], 1)
            self.assertEqual(gate.main(["combine", singleton, padded, overall]), 0)
            result = json.loads(Path(overall).read_text())
            self.assertEqual(result["verdict"], "PASS")
            self.assertEqual(result["measurements"]["padded"]["verdict"], "JinaDrift")
            self.assertEqual(gate.main(["combine", padded, singleton, overall]), 2)  # a padded run cannot decide

    def test_reevaluate_proves_identity_from_a_paired_run(self):
        reference = self._stub("0")
        with tempfile.TemporaryDirectory() as root:
            singleton, padded, out = f"{root}/b1", f"{root}/b8", f"{root}/re"
            self._run(self._stub("0", native=True), reference, out=singleton)
            self._run(self._stub("0.05", batch="8", native=True), reference, "--allow-batch-mismatch", out=padded)
            for directory in (singleton, padded):  # a run whose /health predates the identity field
                path = Path(directory) / "u0b_gate_report.json"
                saved = json.loads(path.read_text())
                for side in ("native", "reference"):
                    saved["health"][side].pop("loader", None)
                    saved["health"][side].pop("instance", None)
                path.write_text(json.dumps(saved))
            self.assertEqual(gate.main(["reevaluate", singleton, padded, out]), 0)
            report = json.loads((Path(out) / "u0b_gate_report.json").read_text())
            self.assertTrue(report["identity"]["proven"])
            self.assertTrue(report["bit_identical"])
            # the same run paired with itself proves nothing
            self.assertEqual(gate.main(["reevaluate", singleton, singleton, out]), 2)


if __name__ == "__main__":
    unittest.main()
