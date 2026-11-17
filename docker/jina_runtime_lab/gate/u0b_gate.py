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
Exit 0 PASS, 1 JinaDrift, 2 GateInvalid (same URL, health mismatch, or runtime identity not proven: the native
/health must name its loader and instance and the reference must report neither the native loader nor the same
instance; bit-identical outputs from two proven-distinct runtimes are a PASS), 3 GateError (a request failed,
partial data kept; or the sides returned different item counts). The page top-5 check runs on the singleton cells
and on the batch cells.

The U0b verdict is the singleton run: the native instance at production's batch size 1. run_gate.sh also records a
padded run (native batch size 8, --allow-batch-mismatch) as a measurement: production serves at batch size 1, and
bf16 attention over padded batches rounds differently from singletons, so that run is not a pass condition.
`u0b_gate.py combine <singleton out> <padded out> <overall.json>` writes the overall verdict;
`u0b_gate.py reevaluate <run> <paired run> <out>` applies the current rules to a saved run offline.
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


NATIVE_LOADER = "jina_v4_native"


def bit_identical(native: Collected, reference: Collected) -> bool:
    """True when every output of both sides is exactly equal. Recorded in the report; not a verdict on its own:
    two proven-distinct runtimes may agree bit for bit (the native loader reproduces the 4.57 path exactly)."""
    if set(native.multivectors) != set(reference.multivectors) or set(native.singles) != set(reference.singles):
        return False
    for group_n, group_r in ((native.multivectors, reference.multivectors), (native.singles, reference.singles)):
        for name, items in group_r.items():
            if len(group_n[name]) != len(items):
                return False
            if not all(np.array_equal(np.asarray(a), np.asarray(b)) for a, b in zip(group_n[name], items)):
                return False
    return native.passage_scores == reference.passage_scores


def identity_problems(native_health: dict[str, Any], reference_health: dict[str, Any]) -> list[str]:
    """The two URLs must reach two different runtimes, decided by identity, not by output equality: the native
    runtime's /health names its loader and its process instance (host:pid:start); the reference must not report the
    native loader nor the same instance."""
    problems = []
    instance = native_health.get("instance")
    if native_health.get("loader") != NATIVE_LOADER or not instance:
        problems.append("native /health does not identify the native runtime (loader and instance)")
    if reference_health.get("loader") == NATIVE_LOADER:
        problems.append("reference /health reports the native loader: the reference is not production's runtime")
    if instance and reference_health.get("instance") == instance:
        problems.append("native and reference /health report the same instance: both URLs reach one runtime")
    return problems


def identity_from_paired_run(run: dict[str, Collected], paired: dict[str, Collected], paired_report: dict[str, Any]) -> dict[str, Any]:
    """Runtime identity for a run whose /health predates the identity field, from a second run against the same
    reference URL with a different native batch size: if the reference URL reached the native runtime, the
    reference's batch cells would change with the native's. Proven when the native batch cells differ between the
    runs, the reference's outputs are bit-identical between them, and the paired run's health shows different batch
    sizes."""
    health = paired_report.get("health") or {}
    native_batch = (health.get("native") or {}).get("batch_size")
    reference_batch = (health.get("reference") or {}).get("batch_size")
    native_changed = not bit_identical(run["native"], paired["native"])
    reference_stable = bit_identical(run["reference"], paired["reference"])
    proven = native_changed and reference_stable and native_batch != reference_batch
    return {"method": "paired run", "proven": proven, "native_outputs_changed": native_changed,
            "reference_outputs_bit_identical": reference_stable,
            "paired_health_batch_sizes": {"native": native_batch, "reference": reference_batch}}


def overall_verdict(singleton: dict[str, Any], padded: dict[str, Any] | None = None) -> dict[str, Any]:
    """The U0b verdict is the singleton run's: native at production's batch size (1) against production at 1. The
    padded run (native batch size > 1) is a recorded measurement, not a pass condition: production serves at batch
    size 1, and bf16 attention over padded batches rounds differently from singletons."""
    problems = []
    health = singleton.get("health")
    if health:
        native_batch = (health.get("native") or {}).get("batch_size")
        reference_batch = (health.get("reference") or {}).get("batch_size")
        if (native_batch, reference_batch) != (1, 1):
            problems.append(f"singleton run: batch sizes native {native_batch!r} reference {reference_batch!r}, expected 1/1")
    verdict = "GateInvalid" if problems else singleton.get("verdict", "GateError")
    result = {"verdict": verdict, "runs": {"singleton": singleton.get("verdict")}, "problems": problems}
    if padded is not None:
        result["measurements"] = {"padded": {"verdict": padded.get("verdict"), "failures": padded.get("failures", []),
                                             "summary": padded.get("summary")}}
    return result


def load_vectors(path: Path) -> dict[str, Collected]:
    """The inverse of save_vectors."""
    sides: dict[str, Collected] = {}
    with np.load(path) as saved:
        entries = {key: saved[key] for key in saved.files}
    for key, value in entries.items():
        side, rest = key.split("/", 1)
        collected = sides.setdefault(side, Collected(multivectors={}, singles={}, passage_scores=[]))
        if rest == "passage_scores":
            collected.passage_scores = value.tolist()
            continue
        name, index = rest.rsplit("/", 1)
        group = collected.multivectors if "_mv_" in name else collected.singles
        items = group.setdefault(name, [])
        items.append((int(index), value))
    for collected in sides.values():
        for group in (collected.multivectors, collected.singles):
            for name, items in group.items():
                group[name] = [value for _, value in sorted(items, key=lambda item: item[0])]
    return sides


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
    """`u0b_gate.py combine <singleton out dir> <padded out dir> <overall json>`: the U0b verdict is the singleton
    run's; the padded run is recorded as a measurement (its directory may be missing)."""
    singleton_dir, padded_dir, overall_path = argv
    singleton = json.loads((Path(singleton_dir) / "u0b_gate_report.json").read_text())
    padded_path = Path(padded_dir) / "u0b_gate_report.json"
    padded = json.loads(padded_path.read_text()) if padded_path.exists() else None
    overall = overall_verdict(singleton, padded)
    overall["production"] = singleton.get("production")
    Path(overall_path).write_text(json.dumps(overall, indent=1) + "\n")
    print(json.dumps(overall))
    return EXIT_CODES[overall["verdict"]]


def reevaluate(argv: list[str]) -> int:
    """`u0b_gate.py reevaluate <run dir> <paired run dir> <out dir>`: the current verdict rules over a saved run's
    report and vectors, offline. For a run whose /health predates the identity field, runtime identity comes from
    the paired run against the same reference URL (identity_from_paired_run)."""
    run_dir, paired_dir, out_dir = (Path(a) for a in argv)
    original = json.loads((run_dir / "u0b_gate_report.json").read_text())
    paired_report = json.loads((paired_dir / "u0b_gate_report.json").read_text())
    run, paired = load_vectors(run_dir / "u0b_gate_vectors.npz"), load_vectors(paired_dir / "u0b_gate_vectors.npz")
    health = original.get("health") or {}
    keep = ("native", "reference", "pages", "queries", "passages", "production", "health", "seconds")
    report: dict[str, Any] = {key: original[key] for key in keep if key in original}
    report["reevaluated"] = {"from": str(run_dir), "paired_run": str(paired_dir), "original_verdict": original.get("verdict"),
                             "original_problems": original.get("problems")}
    problems = [] if not _same_url(original.get("native", ""), original.get("reference", "")) else ["native and reference URLs are the same"]
    problems += check_health(health.get("native") or {}, health.get("reference") or {}, False)
    if (health.get("native") or {}).get("instance"):
        problems += identity_problems(health["native"], health.get("reference") or {})
        report["identity"] = {"method": "/health"}
    else:
        evidence = identity_from_paired_run(run, paired, paired_report)
        report["identity"] = evidence
        if not evidence["proven"]:
            problems.append("runtime identity not proven by the paired run")
    out_dir.mkdir(parents=True, exist_ok=True)
    if problems:
        report.update({"verdict": "GateInvalid", "problems": problems})
        return _finish(out_dir, report, {"verdict": "GateInvalid", "problems": problems})
    report["bit_identical"] = bit_identical(run["native"], run["reference"])
    report.update(evaluate(run["native"], run["reference"]))
    return _finish(out_dir, report, {"verdict": report["verdict"], "failures": report["failures"],
                                     "bit_identical": report["bit_identical"], "identity": report["identity"]})


def _same_url(a: str, b: str) -> bool:
    return a.strip().rstrip("/").lower() == b.strip().rstrip("/").lower()


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["combine"]:
        return combine(argv[1:])
    if argv[:1] == ["reevaluate"]:
        return reevaluate(argv[1:])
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
    problems += identity_problems(health["native"], health["reference"])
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
    report["bit_identical"] = bit_identical(sides["native"], sides["reference"])
    try:
        report.update(evaluate(sides["native"], sides["reference"]))
    except ValueError as error:  # the sides returned different item counts: not comparable
        report.update({"verdict": "GateError", "error": f"item counts differ: {error}"[:2000]})
        return _finish(out, report, {"verdict": "GateError", "error": report["error"]})
    return _finish(out, report, {"verdict": report["verdict"], "failures": report["failures"], "summary": report["summary"]})


if __name__ == "__main__":
    sys.exit(main())
