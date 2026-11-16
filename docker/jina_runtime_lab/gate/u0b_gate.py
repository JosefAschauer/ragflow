"""U0b equivalence gate: the native-loader instance against production's 4.57 runtime, same revision.

Design: docs/develop/audits/deprecated_colpali_20261116/u0b_native_loader_design.md section 5 (and sol r1 F2).
Both endpoints get the same fixture requests, one at a time: queries and passages as single vectors (/embed),
queries and pages as multivectors (/pooling), passages as multivectors through /score (it returns only the
MaxSim score). Each fixture is sent as singleton requests and as multi-item requests (the runtime splits a request
into model batches of its HF_RUNTIME_MAX_BATCH_SIZE).

Criteria (design section 8, U0): equal token counts; per-token cosine mean >= 0.999 and min >= 0.99;
single-vector cosine >= 0.999; identical MaxSim top-5 per query over the pages. Passage multivectors are only
observable as /score values; this gate requires a relative score difference <= 1% and an identical top-5 over the
passages per query (the design sets no threshold for that cell). Any miss is the verdict JinaDrift.

Run it with run_gate.sh (a container on the native instance's network and the lab's model-egress network).
Writes <out>/u0b_gate_report.json (per-fixture metrics; page fixtures split image-token and text-token cosines and
name the worst token) and <out>/u0b_gate_vectors.npz (both sides' raw outputs), and prints the verdict.
Exit 0 PASS, 1 JinaDrift, 2 GateInvalid (same URL, health mismatch, or bit-identical outputs: both URLs reach one
runtime), 3 GateError (a request failed, partial data kept; or the sides returned different item counts).
The page top-5 check runs on the singleton cells and on the batch cells.

U0b needs two runs, both PASS: the native instance at production's batch size 1, and again at batch size 8 (padded
model batches, --allow-batch-mismatch). `u0b_gate.py combine <singleton out> <padded out> <overall.json>` gives the
overall verdict and refuses a pair whose batch sizes are not 1/1 and >1/1. run_gate.sh does all of it.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

TOKEN_COSINE_MEAN = 0.999
TOKEN_COSINE_MIN = 0.99
SINGLE_COSINE = 0.999
SCORE_RELATIVE = 0.01
TOP_K = 5
PAGE_BATCHES = [[0, 1, 2, 3, 4, 5, 6, 7], [8, 9, 10, 11], [12, 13, 14, 15, 16, 17, 18, 19]]
TEXT_BATCHES = [list(range(0, 8)), list(range(8, 16)), list(range(16, 20))]
IMAGE_PREFIX_TOKENS, IMAGE_SUFFIX_TOKENS = 4, 7


# ---- metrics (pure) -------------------------------------------------------------------------------------------


def _unit_rows(matrix: np.ndarray) -> np.ndarray:
    matrix = np.asarray(matrix, dtype=np.float64)
    return matrix / np.maximum(np.linalg.norm(matrix, axis=-1, keepdims=True), 1e-12)


def page_image_span(tokens: int) -> tuple[int, int]:
    """Rows of a page multivector that are image tokens: the fixed prompt has 4 tokens before them
    (<|im_start|> user \\n <|vision_start|>) and 7 after (<|vision_end|> Describe the image . <|im_end|> \\n)."""
    return IMAGE_PREFIX_TOKENS, tokens - IMAGE_SUFFIX_TOKENS


def multivector_metrics(
    native: np.ndarray, reference: np.ndarray, image_span: tuple[int, int] | None = None
) -> dict[str, Any]:
    native, reference = np.asarray(native, dtype=np.float64), np.asarray(reference, dtype=np.float64)
    if native.ndim != 2 or reference.ndim != 2 or native.shape != reference.shape:
        return {"tokens_native": int(native.shape[0]) if native.ndim == 2 else -1,
                "tokens_reference": int(reference.shape[0]) if reference.ndim == 2 else -1,
                "token_count_equal": False, "cosine_mean": None, "cosine_min": None}
    cosines = np.sum(_unit_rows(native) * _unit_rows(reference), axis=1)
    metrics = {"tokens_native": int(native.shape[0]), "tokens_reference": int(reference.shape[0]),
               "token_count_equal": True, "cosine_mean": float(cosines.mean()), "cosine_min": float(cosines.min()),
               "argmin_token": int(cosines.argmin())}
    if image_span is not None:
        # Localises a drift (design section 5): image-token rows only point at the 3D rope positions or the
        # vision tower, a uniform drift over both at the norm or the LoRA merge.
        start, end = image_span
        inside = np.zeros(len(cosines), dtype=bool)
        inside[start:end] = True
        metrics.update({"cosine_mean_image_tokens": float(cosines[inside].mean()) if inside.any() else None,
                        "cosine_mean_text_tokens": float(cosines[~inside].mean()) if (~inside).any() else None,
                        "argmin_in_image_span": bool(inside[cosines.argmin()])})
    return metrics


def single_metrics(native: np.ndarray, reference: np.ndarray) -> dict[str, Any]:
    native, reference = np.asarray(native, dtype=np.float64), np.asarray(reference, dtype=np.float64)
    if native.shape != reference.shape:
        return {"dim_equal": False, "cosine": None}
    return {"dim_equal": True, "cosine": float(np.sum(_unit_rows(native) * _unit_rows(reference)))}


def maxsim(query: np.ndarray, document: np.ndarray) -> float:
    """server.py's _maxsim_score: drop zero rows, normalise, sum over query tokens of the best document match."""

    def clean(matrix):
        matrix = np.asarray(matrix, dtype=np.float64)
        valid = matrix[np.linalg.norm(matrix, axis=1) > 0]
        return _unit_rows(valid if len(valid) else matrix)

    q, d = clean(query), clean(document)
    if q.size == 0 or d.size == 0:
        return 0.0
    return float((q @ d.T).max(axis=1).sum())


def top_k(scores: list[float], k: int = TOP_K) -> list[int]:
    return [int(i) for i in np.argsort(-np.asarray(scores), kind="stable")[:k]]


def multivector_ok(m: dict[str, Any]) -> bool:
    return bool(m["token_count_equal"]) and m["cosine_mean"] >= TOKEN_COSINE_MEAN and m["cosine_min"] >= TOKEN_COSINE_MIN


def single_ok(m: dict[str, Any]) -> bool:
    return bool(m["dim_equal"]) and m["cosine"] >= SINGLE_COSINE


def score_ok(native: float, reference: float) -> bool:
    return abs(native - reference) <= SCORE_RELATIVE * max(abs(reference), 1e-9)


@dataclass
class Collected:
    """Everything the gate compares, per side: name -> list of arrays / floats."""

    multivectors: dict[str, list[np.ndarray]]
    singles: dict[str, list[np.ndarray]]
    passage_scores: list[list[float]]  # [query][passage]


def evaluate(native: Collected, reference: Collected) -> dict[str, Any]:
    fixtures: list[dict[str, Any]] = []
    failures: list[str] = []
    for name in sorted(reference.multivectors):
        for index, (n, r) in enumerate(zip(native.multivectors[name], reference.multivectors[name], strict=True)):
            span = page_image_span(len(r)) if name.startswith("page_") else None
            m = multivector_metrics(n, r, span)
            ok = multivector_ok(m)
            fixtures.append({"fixture": f"{name}[{index}]", "kind": "multivector", "pass": ok, **m})
            if not ok:
                failures.append(f"{name}[{index}]")
    for name in sorted(reference.singles):
        for index, (n, r) in enumerate(zip(native.singles[name], reference.singles[name], strict=True)):
            m = single_metrics(n, r)
            ok = single_ok(m)
            fixtures.append({"fixture": f"{name}[{index}]", "kind": "single", "pass": ok, **m})
            if not ok:
                failures.append(f"{name}[{index}]")

    rankings = []
    for cell in ("single", "batch"):
        queries_n, queries_r = native.multivectors[f"query_mv_{cell}"], reference.multivectors[f"query_mv_{cell}"]
        pages_n, pages_r = native.multivectors[f"page_mv_{cell}"], reference.multivectors[f"page_mv_{cell}"]
        kind = "page_maxsim_top5" if cell == "single" else "page_maxsim_top5_batch"
        for qi in range(len(queries_r)):
            top_n = top_k([maxsim(queries_n[qi], page) for page in pages_n])
            top_r = top_k([maxsim(queries_r[qi], page) for page in pages_r])
            ok = top_n == top_r
            rankings.append({"query": qi, "kind": kind, "native": top_n, "reference": top_r, "pass": ok})
            if not ok:
                failures.append(f"{kind}[{qi}]")
    for qi, (row_n, row_r) in enumerate(zip(native.passage_scores, reference.passage_scores, strict=True)):
        worst = max(abs(a - b) / max(abs(b), 1e-9) for a, b in zip(row_n, row_r, strict=True))
        ok = all(score_ok(a, b) for a, b in zip(row_n, row_r, strict=True)) and top_k(row_n) == top_k(row_r)
        rankings.append({"query": qi, "kind": "passage_score", "max_relative_diff": worst,
                         "native": top_k(row_n), "reference": top_k(row_r), "pass": ok})
        if not ok:
            failures.append(f"passage_score[{qi}]")

    def worst(kind: str, key: str):
        values = [f[key] for f in fixtures if f["kind"] == kind and f.get(key) is not None]
        return min(values) if values else None

    return {
        "verdict": "PASS" if not failures else "JinaDrift",
        "failures": failures,
        "summary": {
            "fixtures": len(fixtures),
            "worst_token_cosine_mean": worst("multivector", "cosine_mean"),
            "worst_token_cosine_min": worst("multivector", "cosine_min"),
            "worst_single_cosine": worst("single", "cosine"),
            "rankings": len(rankings),
        },
        "fixtures": fixtures,
        "rankings": rankings,
    }


def bit_identical(native: Collected, reference: Collected) -> bool:
    """True when every output of both sides is exactly equal: the 5.23 merged-bf16 path cannot reproduce the 4.57
    unmerged path bit for bit, so this means both URLs reach the same runtime (an alias or a proxy loop)."""
    if set(native.multivectors) != set(reference.multivectors) or set(native.singles) != set(reference.singles):
        return False
    for group_n, group_r in ((native.multivectors, reference.multivectors), (native.singles, reference.singles)):
        for name, items in group_r.items():
            if len(group_n[name]) != len(items):
                return False
            if not all(np.array_equal(np.asarray(a), np.asarray(b)) for a, b in zip(group_n[name], items)):
                return False
    return native.passage_scores == reference.passage_scores


def overall_verdict(singleton: dict[str, Any], padded: dict[str, Any]) -> dict[str, Any]:
    """U0b passes only when both runs pass: native at production's batch size (1) and native with padded model
    batches (batch size > 1), both against production at batch size 1."""
    problems = []
    for label, report, want_padded in (("singleton", singleton, False), ("padded", padded, True)):
        health = report.get("health")
        if not health:  # the run failed before /health answered; its own verdict says why
            continue
        native_batch = (health.get("native") or {}).get("batch_size")
        reference_batch = (health.get("reference") or {}).get("batch_size")
        if reference_batch != 1:
            problems.append(f"{label} run: reference batch_size {reference_batch!r}, expected 1")
        if want_padded and not (isinstance(native_batch, int) and native_batch > 1):
            problems.append(f"padded run: native batch_size {native_batch!r}, expected > 1")
        if not want_padded and native_batch != 1:
            problems.append(f"singleton run: native batch_size {native_batch!r}, expected 1")
    verdicts = {"singleton": singleton.get("verdict"), "padded": padded.get("verdict")}
    if problems:
        verdict = "GateInvalid"
    elif all(v == "PASS" for v in verdicts.values()):
        verdict = "PASS"
    else:
        # a measured drift in either run outranks a run that could not be measured
        order = ["JinaDrift", "GateError", "GateInvalid"]
        verdict = next((v for v in order if v in verdicts.values()), "GateError")
    return {"verdict": verdict, "runs": verdicts, "problems": problems}


EXIT_CODES = {"PASS": 0, "JinaDrift": 1, "GateInvalid": 2, "GateError": 3}


# ---- collection (HTTP) ----------------------------------------------------------------------------------------


class Endpoint:
    def __init__(self, base: str, api_key: str, timeout: float) -> None:
        import requests

        self.base = base.rstrip("/")
        self.session = requests.Session()
        if api_key:
            self.session.headers["Authorization"] = f"Bearer {api_key}"
        self.timeout = timeout

    def get(self, path: str) -> dict[str, Any]:
        response = self.session.get(self.base + path, timeout=self.timeout)
        response.raise_for_status()
        return response.json()

    def post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        response = self.session.post(self.base + path, json=body, timeout=self.timeout)
        if response.status_code != 200:
            raise RuntimeError(f"{self.base}{path} -> {response.status_code}: {response.text[:500]}")
        return response.json()


def _image_part(data: bytes) -> dict[str, Any]:
    return {"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(data).decode()}}


def collect(
    endpoint: Endpoint, queries: list[str], passages: list[str], pages: list[bytes], into: Collected | None = None
) -> Collected:
    """Fill `into` step by step, so a transport error leaves what was already collected in it."""
    collected = into if into is not None else Collected(multivectors={}, singles={}, passage_scores=[])
    mv, sv, scores = collected.multivectors, collected.singles, collected.passage_scores

    def pooling_text(items):
        return [np.asarray(d["data"]) for d in endpoint.post("/pooling", {"input": items})["data"]]

    def pooling_pages(items):
        body = {"messages": [{"role": "user", "content": [_image_part(p) for p in items]}]}
        return [np.asarray(d["data"]) for d in endpoint.post("/pooling", body)["data"]]

    def embed(items, mode):
        return [np.asarray(v) for v in endpoint.post("/embed", {"inputs": items, "mode": mode})["data"]]

    mv["query_mv_single"] = [pooling_text([q])[0] for q in queries]
    mv["query_mv_batch"] = [v for batch in TEXT_BATCHES for v in pooling_text([queries[i] for i in batch])]
    mv["page_mv_single"] = [pooling_pages([p])[0] for p in pages]
    mv["page_mv_batch"] = [v for batch in PAGE_BATCHES for v in pooling_pages([pages[i] for i in batch])]
    for mode, texts in (("query", queries), ("passage", passages)):
        sv[f"{mode}_sv_single"] = [embed([t], mode)[0] for t in texts]
        sv[f"{mode}_sv_batch"] = [v for batch in TEXT_BATCHES for v in embed([texts[i] for i in batch], mode)]
    for query in queries:
        body = {"text_1": query, "text_2": [{"content": [{"type": "text", "text": p}]} for p in passages]}
        results = endpoint.post("/score", body)["results"]
        by_index = {r["index"]: float(r["relevance_score"]) for r in results}
        scores.append([by_index[i] for i in range(len(passages))])
    return collected


def save_vectors(path: Path, sides: dict[str, Collected]) -> None:
    """Both sides' raw outputs, for diagnosing a JinaDrift without another production GPU window."""
    arrays: dict[str, np.ndarray] = {}
    for side, collected in sides.items():
        for group in (collected.multivectors, collected.singles):
            for name, items in group.items():
                for index, item in enumerate(items):
                    arrays[f"{side}/{name}/{index}"] = np.asarray(item, dtype=np.float32)
        if collected.passage_scores:
            arrays[f"{side}/passage_scores"] = np.asarray(collected.passage_scores, dtype=np.float64)
    np.savez_compressed(path, **arrays)


def check_health(native: dict[str, Any], reference: dict[str, Any], allow_batch_mismatch: bool) -> list[str]:
    problems = []
    for side, health in (("native", native), ("reference", reference)):
        if health.get("status") != "ok":
            problems.append(f"{side} status {health.get('status')!r}")
        if not str(health.get("device", "")).startswith("cuda"):
            problems.append(f"{side} device {health.get('device')!r}")
    for key in ("model", "dtype"):
        if native.get(key) != reference.get(key):
            problems.append(f"{key} differs: native {native.get(key)!r} reference {reference.get(key)!r}")
    if native.get("batch_size") != reference.get("batch_size") and not allow_batch_mismatch:
        problems.append(f"batch_size differs: native {native.get('batch_size')} reference {reference.get('batch_size')}")
    return problems


def load_fixtures(fixtures: Path) -> tuple[list[str], list[str], list[bytes], list[dict[str, Any]]]:
    import hashlib

    texts = json.loads((fixtures / "texts.json").read_text())
    manifest = json.loads((fixtures / "pages" / "pages_manifest.json").read_text())
    pages = []
    for entry in manifest:
        data = (fixtures / "pages" / entry["file"]).read_bytes()
        if hashlib.sha256(data).hexdigest() != entry["sha256"]:
            raise SystemExit(f"fixture {entry['file']} does not match pages_manifest.json")
        pages.append(data)
    return texts["queries"], texts["passages"], pages, manifest


def _finish(out: Path, report: dict[str, Any], summary: dict[str, Any]) -> int:
    (out / "u0b_gate_report.json").write_text(json.dumps(report, indent=1) + "\n")
    print(json.dumps(summary))
    return EXIT_CODES[report["verdict"]]


def combine(argv: list[str]) -> int:
    """`u0b_gate.py combine <singleton out dir> <padded out dir> <overall json>`: the U0b verdict over both runs."""
    singleton_dir, padded_dir, overall_path = argv
    reports = [json.loads((Path(d) / "u0b_gate_report.json").read_text()) for d in (singleton_dir, padded_dir)]
    overall = overall_verdict(*reports)
    overall["production"] = reports[0].get("production")
    Path(overall_path).write_text(json.dumps(overall, indent=1) + "\n")
    print(json.dumps(overall))
    return EXIT_CODES[overall["verdict"]]


def _same_url(a: str, b: str) -> bool:
    return a.strip().rstrip("/").lower() == b.strip().rstrip("/").lower()


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["combine"]:
        return combine(argv[1:])
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--native", default="http://ragflow-go-jina-native:8080")
    parser.add_argument("--reference", default="http://model-egress:18080")
    parser.add_argument("--fixtures", default=str(Path(__file__).resolve().parent))
    parser.add_argument("--out", required=True)
    parser.add_argument("--api-key-env", default="JINA_RUNTIME_API_KEY")
    parser.add_argument("--timeout", type=float, default=600.0)
    parser.add_argument("--allow-batch-mismatch", action="store_true",
                        help="compare a native instance with a larger HF_RUNTIME_MAX_BATCH_SIZE (padded model batches)")
    parser.add_argument("--production-facts", help="JSON written by run_gate.sh: production's StartedAt and refs/main")
    args = parser.parse_args(argv)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    queries, passages, pages, manifest = load_fixtures(Path(args.fixtures))
    api_key = os.environ.get(args.api_key_env, "")
    native = Endpoint(args.native, api_key, args.timeout)
    reference = Endpoint(args.reference, api_key, args.timeout)
    report: dict[str, Any] = {"native": args.native, "reference": args.reference,
                              "pages": manifest, "queries": len(queries), "passages": len(passages)}
    if args.production_facts:
        report["production"] = json.loads(Path(args.production_facts).read_text())
    if _same_url(args.native, args.reference):
        report.update({"verdict": "GateInvalid", "problems": ["native and reference URLs are the same"]})
        return _finish(out, report, {"verdict": "GateInvalid", "problems": report["problems"]})
    health: dict[str, Any] = {}
    for side, endpoint in (("native", native), ("reference", reference)):
        try:
            health[side] = endpoint.get("/health")
        except Exception as error:
            report.update({"verdict": "GateError", "side": side, "error": f"{type(error).__name__}: {error}"[:2000]})
            return _finish(out, report, {"verdict": "GateError", "side": side, "error": report["error"]})
    report["health"] = health
    problems = check_health(health["native"], health["reference"], args.allow_batch_mismatch)
    if problems:
        report.update({"verdict": "GateInvalid", "problems": problems})
        return _finish(out, report, {"verdict": "GateInvalid", "problems": problems})

    sides = {side: Collected(multivectors={}, singles={}, passage_scores=[]) for side in ("reference", "native")}
    seconds: dict[str, float] = {}
    for side, endpoint in (("reference", reference), ("native", native)):
        started = time.time()
        try:
            collect(endpoint, queries, passages, pages, into=sides[side])
        except Exception as error:  # transport or HTTP failure: no verdict on equivalence
            save_vectors(out / "u0b_gate_vectors.npz", sides)
            report.update({"verdict": "GateError", "side": side, "error": f"{type(error).__name__}: {error}"[:2000],
                           "seconds": seconds})
            return _finish(out, report, {"verdict": "GateError", "side": side, "error": report["error"]})
        seconds[side] = round(time.time() - started, 1)
    save_vectors(out / "u0b_gate_vectors.npz", sides)
    report["seconds"] = seconds
    if bit_identical(sides["native"], sides["reference"]):
        report.update({"verdict": "GateInvalid", "problems": ["every native output is bit-identical to the reference: both URLs reach one runtime"]})
        return _finish(out, report, {"verdict": "GateInvalid", "problems": report["problems"]})
    try:
        report.update(evaluate(sides["native"], sides["reference"]))
    except ValueError as error:  # the sides returned different item counts: not comparable
        report.update({"verdict": "GateError", "error": f"item counts differ: {error}"[:2000]})
        return _finish(out, report, {"verdict": "GateError", "error": report["error"]})
    return _finish(out, report, {"verdict": report["verdict"], "failures": report["failures"], "summary": report["summary"]})


if __name__ == "__main__":
    sys.exit(main())
