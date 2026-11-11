"""WP9 U11 goldens: what CPython and the fork's own functions answer, for the Go ports.

  python -B harness/wp9_abstain_goldens.py indent  -> ../internal/pyvalue/testdata/indent_goldens.json (U11a)
  python -B harness/wp9_abstain_goldens.py merge   -> ../internal/forkeval/abstain/testdata/merge_goldens.json (U11b)
  python -B harness/wp9_abstain_goldens.py writes  -> ../internal/forkeval/abstain/testdata/write_goldens.json (U11e)
  python -B harness/wp9_abstain_goldens.py commands -> ../internal/forkeval/abstain/testdata/command_goldens.json (U11f)

`indent`: json.dumps(value, indent=2, ensure_ascii=...) for both ensure_ascii values over inputs carried as
json.dumps text (NaN/Infinity allowed, lone surrogates escaped), read on the Go side with pyvalue.JSONLoads.
`merge` (lab runtime: it imports the vendored artifact_gold_service): each cell is a prior and a fresh record list
and the set of scanned documents. A cell whose scanned set equals the fresh records' documents runs the vendored
merge_exported_candidates unchanged (parity); every other cell runs the vendored body with exactly one change, the
retention line testing `scanned` in place of `refreshed_docs` (the S5(a) fix, wp9_u11_design.md §3.3). An exception
is recorded as [type, str(exc)].
`writes` (lab runtime): the bytes the vendored _write_records_unlocked (S4) and save_ab_result (S5, its clock
frozen) leave on disk in a temporary ARTIFACT_GOLD_DIR, and the file modes.
`commands` (pure CPython json): what the two scripts leave for the command pins' fixtures (U11f): the S4 file after an
export that keeps a hand-edited prior record (NaN, 1.0) and adds one fresh record with non-ASCII text (AX-22), the
export's stdout f-string (AX-21), the S5 file of save_ab_result's payload in its key order with a model id kept as
typed and a microsecond clock (AB-7), and the A/B's stdout json.dumps(indent=2) with ensure_ascii (AB-10). The
writers are json.dump(indent=2, ensure_ascii=False), which `writes` pins against the vendored functions.
test_wp9_abstain_goldens.py reruns this generator and diffs.
"""
import json
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
SIDECAR = HERE.parent
sys.path.insert(0, str(SIDECAR))

INDENT_INPUTS = [
    [], {}, [[]], {"a": {}}, [{"b": [1, 2]}, {}],
    {"z": 1, "a": 2, "m": {"y": [True, False, None], "b": 0.5}},
    1.0, -0.0, 10**30, float("nan"), float("inf"), float("-inf"), [1.0, 2, 1e16, 1.5e-7],
    "plain", "café 中文", "\U0001F600 astral", "\ud800 lone", "ctl \x01\x1f\x7f tab\t nl\n \"q\" \\ /",
    "  <&>",
    {"é": "é", "": ""},
    [{"preview": "Müller — Abb. 3", "crops": ["kb-1", "kb-2"], "score": float("nan")}],
]


def indent():
    cells = []
    for value in INDENT_INPUTS:
        cells.append({"input": json.dumps(value), "ascii": json.dumps(value, indent=2, ensure_ascii=True),
                      "unicode": json.dumps(value, indent=2, ensure_ascii=False)})
    return {"cells": cells}


def _canon(doc, members, generation="g1", **extra):
    canonical = {"dataset_id": "ds", "doc_id": doc, "parse_generation": generation, "grouper_version": "v1",
                 "member_ids": list(members)}
    canonical.update(extra)
    return canonical


def _rec(key, canonical, label=None, **extra):
    record = {"candidate_key": key}
    if canonical is not _MISSING:
        record["canonical"] = canonical
    record.update({"reason": "r", "label": label, "labeler": "ann" if label else None,
                   "labeled_at": "2026-11-01T00:00:00+00:00" if label else None})
    record.update(extra)
    return record


_MISSING = object()

MERGE_CELLS = [
    # AE-2: label carried onto the fresh record, fresh's key order.
    ("carry", [_rec("k1", _canon("d1", ["a", "b"]), "merge", note="hand")],
     [{"candidate_key": "k1", "canonical": _canon("d1", ["a", "b"]), "label": None, "labeler": None,
       "labeled_at": None, "crop_img_ids": ["ds-x"], "generator_version": "p2-4a-2"}], ["d1"]),
    # AE-3: same key, the canonical differs in one field: no carry.
    ("key only", [_rec("k1", _canon("d1", ["a", "b"]), "merge")], [_rec("k1", _canon("d1", ["a", "b"], "g2"))], ["d1"]),
    # AE-4: no canonical / empty canonical / null canonical: kept.
    ("no canonical", [_rec("k0", _MISSING, "split"), _rec("k2", {}, "merge"), _rec("k3", None)],
     [_rec("k1", _canon("d1", ["a"]))], ["d1"]),
    # AE-5 (fix): a scanned document with zero fresh records loses its prior records.
    ("scanned zero fresh", [_rec("k1", _canon("d1", ["a"])), _rec("k2", _canon("d2", ["b"]), "merge")],
     [_rec("k1", _canon("d1", ["a"]))], ["d1", "d2"]),
    # AE-6: an unscanned document's records are kept verbatim.
    ("unscanned kept", [_rec("k5", _canon("d3", ["c"]), "split", extra=[1.0])], [_rec("k1", _canon("d1", ["a"]))],
     ["d1"]),
    # AE-7: a truthy non-dict canonical, a list canonical, an unhashable doc_id.
    ("canonical str", [_rec("k1", "x")], [], ["d1"]),
    ("canonical list", [_rec("k1", [1])], [], ["d1"]),
    ("doc_id list", [_rec("k1", {"doc_id": ["d1"]})], [], ["d1"]),
    # AE-3b: the same canonical with its keys reordered: carried (Python ==).
    ("reordered canonical", [_rec("k1", dict(reversed(list(_canon("d1", ["a", "b"]).items()))), "merge")],
     [_rec("k1", _canon("d1", ["a", "b"]))], ["d1"]),
    # 1 == 1.0 inside the canonical: carried.
    ("int float canonical", [_rec("k1", _canon("d1", ["a"], 1), "merge")], [_rec("k1", _canon("d1", ["a"], 1.0))],
     ["d1"]),
    # AE-8: duplicate prior key, the later wins; both kept by the doc rule.
    ("duplicate prior key", [_rec("k1", _canon("d3", ["a"]), "merge"), _rec("k1", _canon("d1", ["a"]), "split")],
     [_rec("k1", _canon("d1", ["a"]))], ["d1"]),
    # AE-8b: the later duplicate belongs to a scanned zero-fresh document; the lookup still sees it.
    ("duplicate key dropped doc", [_rec("k1", _canon("d1", ["a"]), "merge"), _rec("k1", _canon("d4", ["z"]), "split")],
     [_rec("k1", _canon("d1", ["a"]))], ["d1", "d4"]),
    # A prior label None is not carried; a labeler missing is carried as None.
    ("label none", [_rec("k1", _canon("d1", ["a"]))], [_rec("k1", _canon("d1", ["a"]))], ["d1"]),
    ("labeler missing", [{"candidate_key": "k1", "canonical": _canon("d1", ["a"]), "label": "merge"}],
     [_rec("k1", _canon("d1", ["a"]))], ["d1"]),
    # A canonical without doc_id is kept; an int prior key never matches a str fresh key; an unhashable key raises.
    ("no doc_id", [_rec("k1", {"member_ids": ["a"]}, "merge")], [_rec("k9", _canon("d1", ["a"]))], ["d1"]),
    ("int key", [_rec(1, _canon("d3", ["a"]), "merge")], [_rec("1", _canon("d3", ["a"]))], ["d3"]),
    ("list key", [_rec(["k"], _canon("d3", ["a"]))], [], ["d1"]),
    # Parity cells (scanned == the fresh records' documents): the unmodified function.
    ("parity two docs", [_rec("k1", _canon("d1", ["a"]), "merge"), _rec("k7", _canon("d2", ["q"]), "split")],
     [_rec("k1", _canon("d1", ["a"])), _rec("k8", _canon("d1", ["b"]))], ["d1"]),
    ("parity empty", [], [], []),
    # review r1 #2: the fork's refreshed_docs line raises on the fresh side, after prior_by_key and before retention.
    ("fresh canonical str", [], [_rec("k1", "x")], ["d1"]),
    ("fresh canonical list", [], [_rec("k1", [1])], ["d1"]),
    ("fresh canonical int", [], [_rec("k1", 5)], ["d1"]),
    ("fresh canonical no doc_id", [], [_rec("k1", {"member_ids": ["a"]})], ["d1"]),
    ("fresh doc_id list", [], [_rec("k1", {"doc_id": ["d1"]})], ["d1"]),
    ("fresh before retention", [_rec("k2", "x")], [_rec("k1", {"member_ids": ["a"]})], ["d1"]),
    ("prior before fresh", [{"canonical": _canon("d1", ["a"])}], [_rec("k1", "x")], ["d1"]),
    ("prior key missing", [{"canonical": _canon("d1", ["a"])}], [], ["d1"]),
    ("fresh key missing", [], [{"canonical": _canon("d1", ["a"])}], ["d1"]),
]


def _fixed_merge():
    import inspect
    from api.db.services import artifact_gold_service as ag
    source = inspect.getsource(ag.merge_exported_candidates)
    old = 'if not r.get("canonical") or r["canonical"].get("doc_id") not in refreshed_docs'
    assert source.count(old) == 1, "the vendored retention line moved"
    source = source.replace(old, old.replace("refreshed_docs", "scanned"))
    old_sig = "fresh_records: list[dict[str, Any]]\n) -> list"
    assert source.count(old_sig) == 1, "the vendored signature moved"
    source = source.replace(old_sig, "fresh_records: list[dict[str, Any]], scanned: set\n) -> list")
    namespace = dict(vars(ag))
    exec(compile(source, ag.__file__, "exec"), namespace)
    return ag.merge_exported_candidates, namespace["merge_exported_candidates"]


def merge():
    from canonical_bootstrap import write_inert_config
    from lab_imports import activate
    write_inert_config()
    activate(resource_base="/lab-assets")
    vendored, fixed = _fixed_merge()
    cells = []
    for name, prior, fresh, scanned in MERGE_CELLS:
        prior_text, fresh_text = json.dumps(prior), json.dumps(fresh)
        prior, fresh = json.loads(prior_text), json.loads(fresh_text)
        try:
            refreshed = sorted({r["canonical"]["doc_id"] for r in fresh if r.get("canonical")})
            parity = refreshed == sorted(scanned)
        except Exception:
            # The fork's own line (gold:208) raises for this fresh list; the function below raises it in its own
            # order (prior_by_key first), identically in both bodies.
            parity = False
        try:
            out = vendored(prior, fresh) if parity else fixed(prior, fresh, set(scanned))
            result, error = json.dumps(out), None
        except Exception as exc:
            result, error = None, [type(exc).__name__, str(exc)]
        cells.append({"name": name, "prior": prior_text, "fresh": fresh_text, "scanned": scanned, "parity": parity,
                      "result": result, "error": error})
    return {"cells": cells}


WRITE_RECORDS = [
    ("ds-1", [{"candidate_key": "k1", "canonical": {"doc_id": "d", "member_ids": ["a", "b"]}, "reason": "r",
               "crop_img_ids": ["ds-1-x"], "crop_member_ids": ["b", "a"],
               "ocr_preview": "M\u00fcller \u2014 \u4e2d\U0001F600 \"q\"", "label": None, "score": float("nan"),
               "page_num": 1.0, "big": 10**20},
              {"candidate_key": ""}, {"no_key": 1}, "x", {"candidate_key": "k2", "label": "merge", "nested": {}}]),
    (" ds-2 ", []),
]
AB_PAYLOADS = [
    ("ds-1", " m ", {"k1": "merge", "k2": "lane_off"}, {"n": 2, "rate": None, "f1": 0.5, "x": float("inf")}, 0),
    # AB-7 (review r1 #4): every decision the eval lane answers, in record order.
    ("ds-1", "m", {"k3": "no_crop", "k1": "merge", "k2": "split", "k5": "abstain", "k4": "error"},
     {"n": 5, "rate": 0.2}, 7),
    ("ds-1", "\u6a21\u578b", {}, {}, 123456),
]


def writes():
    import datetime as real_datetime
    import tempfile
    from canonical_bootstrap import write_inert_config
    from lab_imports import activate
    write_inert_config()
    activate(resource_base="/lab-assets")
    root = tempfile.mkdtemp(prefix="wp9-abstain-")
    os.environ["ARTIFACT_GOLD_DIR"] = root
    from api.db.services import abstain_eval_service as ev
    from api.db.services import artifact_gold_service as gold
    out = {"records": [], "ab": []}
    for dataset_id, records in WRITE_RECORDS:
        gold._write_records_unlocked(dataset_id, json.loads(json.dumps(records)))
        path = gold._gold_path(dataset_id)
        out["records"].append({"dataset_id": dataset_id, "records": json.dumps(records),
                               "file": Path(path).read_text(encoding="utf-8"),
                               "mode": oct(os.stat(path).st_mode & 0o777)})
    for dataset_id, model_id, decisions, ab_result, micro in AB_PAYLOADS:
        fixed = real_datetime.datetime(2026, 11, 10, 12, 30, 5, micro, tzinfo=real_datetime.timezone.utc)

        class Frozen(real_datetime.datetime):
            @classmethod
            def now(cls, tz=None):
                return fixed

        ev.datetime = Frozen
        ev.save_ab_result(dataset_id, model_id, decisions, ab_result)
        path = ev._abtest_path(dataset_id)
        out["ab"].append({"dataset_id": dataset_id, "model_id": model_id, "decisions": json.dumps(decisions),
                          "ab_result": json.dumps(ab_result), "unix_micro": int(fixed.timestamp()) * 10**6 + micro,
                          "file": Path(path).read_text(encoding="utf-8"),
                          "mode": oct(os.stat(path).st_mode & 0o777)})
    return out


def command_record(doc, generation, crop):
    """A fresh export record as the command fixtures' fake sidecar builds it (S11 shape, p2-4a-2)."""
    member_ids = sorted(crop)
    return {"candidate_key": f"{doc}:{generation}:{','.join(member_ids)}",
            "canonical": {"dataset_id": "kb1", "doc_id": doc, "parse_generation": generation, "grouper_version": "7",
                          "member_ids": member_ids},
            "reason": "formula_split", "page_num": 1, "crop_img_ids": ["kb1-crop-" + m for m in crop],
            "crop_member_ids": crop, "ocr_preview": "Müller — 中", "label": None, "labeler": None, "labeled_at": None,
            "generator_version": "p2-4a-2", "exported_at": "2026-11-10T12:30:05+00:00"}


COMMAND_PRIOR = ('{"dataset_id": "kb1", "records": [{"candidate_key": "gone-1", "canonical": {"doc_id": "doc-gone"}, '
                 '"score": NaN, "label": "merge", "weight": 1.0}]}')
COMMAND_AB_RESULT = {"p1_only": {"n": 2, "coverage": 0.0},
                     "p1_vlm": {"n": 2, "false_merge_rate": None, "false_split_rate": 0.0, "correct_merge_rate": 1.0,
                                "coverage": 0.5},
                     "deltas": {"coverage": 0.5}}


def commands():
    prior = json.loads(COMMAND_PRIOR)
    s4 = json.dumps({"dataset_id": "kb1", "records": prior["records"] + [command_record("doc1", "log-1", ["b", "a"])]},
                    indent=2, ensure_ascii=False)
    summary = {"total": 3, "unlabelled": 1, "merge": 1, "split": 0, "unsure": 1}
    path = "<path>"
    export_stdout = (f"Abstain candidates exported: {summary['total']} total "
                     f"({summary['unlabelled']} unlabelled, {summary['merge']} merge, "
                     f"{summary['split']} split, {summary['unsure']} unsure). "
                     f"Label the 'label' field in {path}.\n")
    model = " Mod\u00e8l "
    payload = {"dataset_id": "kb1", "model_id": str(model or ""), "computed_at": "2026-11-10T12:30:05.000123+00:00",
               "decisions": {"k1": "merge", "k2": "no_crop"}, "ab_result": COMMAND_AB_RESULT}
    ab = COMMAND_AB_RESULT
    ab_stdout = json.dumps({"model": model, "n": ab["p1_vlm"]["n"], "deltas": ab["deltas"],
                            "p1_vlm": {k: ab["p1_vlm"][k] for k in
                                       ("false_merge_rate", "false_split_rate", "correct_merge_rate", "coverage")}},
                           indent=2) + "\n"
    return {"prior": COMMAND_PRIOR, "s4": s4, "export_stdout": export_stdout, "ab_result": json.dumps(ab),
            "model": model, "s5": json.dumps(payload, indent=2, ensure_ascii=False), "ab_stdout": ab_stdout}


SECTIONS = {"indent": indent, "merge": merge, "writes": writes, "commands": commands}

if __name__ == "__main__":
    sys.stdout.write(json.dumps(SECTIONS[sys.argv[1]](), indent=1) + "\n")
