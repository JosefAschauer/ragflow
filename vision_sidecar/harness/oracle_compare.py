"""Gate V acceptance 3: compare two exports (oracle vs lab, or oracle vs oracle for determinism).

    python oracle_compare.py <export A> <export B> [--ignore-payload f1,f2] [--sparse exact|bounded]
                             [--sparse-atol X] [--report report.json]

A and B are directories written by oracle_export.py / lab_export.py. Exit 0 only if every check
passes. Checks (each reports counts and the first mismatches):
  collections      same collection names; same create-time config (the full `config` dict)
  text_points      same point ids; payloads equal field by field; every vector equal (float32, exact)
  vision_points    same, per vision collection
  objects          same (bucket, key) sets per phase; size, sha256 and the bytes equal
  vectors          dense, multivector (vision_dense, vision_late) and vision_global arrays exactly equal
  sparse           exactly equal by default (calibration: SPLADE on CPU in one image is bitwise
                   reproducible, runtime-calibration.md). `--sparse bounded` requires identical index sets
                   and |value difference| <= --sparse-atol (for a recording whose calibration says otherwise).
Payload fields in --ignore-payload are the only exclusions; list them in the evidence with the reason.
"""
import argparse
import json
import sys
from pathlib import Path


def load(directory):
    import numpy as np

    d = Path(directory)
    manifest = json.loads((d / "manifest.json").read_text())
    vision = json.loads((d / "vision_points.json").read_text())
    return {"dir": d, "manifest": manifest, "text": json.loads((d / "text_points.json").read_text()),
            "vision": vision, "vectors": np.load(d / "vectors.npz"),
            "objects": {(o["bucket"], o["key"]): o for o in manifest["objects"]}}


def first(items, n=10):
    return sorted(items)[:n]


def drop_nested(payload, ignore):
    """The payload without the dotted ignore paths: `a.b` removes key `b` inside the dict at key `a` (P-PARSERS T2
    10.6, pin F-O3b); a plain name is left to compare_payloads. The input is not modified."""
    out = dict(payload)
    for path in ignore:
        if "." not in path:
            continue
        outer, inner = path.split(".", 1)
        if isinstance(out.get(outer), dict):
            out[outer] = {k: v for k, v in out[outer].items() if k != inner}
    return out


def compare_payloads(a, b, ignore):
    """Field-by-field difference of two payload dicts; a dotted ignore path drops one nested key on both sides."""
    a, b = drop_nested(a, ignore), drop_nested(b, ignore)
    out = []
    for key in sorted((set(a) | set(b)) - ignore):
        if key not in a:
            out.append([key, "<missing in A>", b[key]])
        elif key not in b:
            out.append([key, a[key], "<missing in B>"])
        elif a[key] != b[key]:
            out.append([key, a[key], b[key]])
    return out


def compare_vectors(collection, ids, rows_a, rows_b, va, vb, sparse_mode, atol):
    import numpy as np

    result = {"checked": 0, "mismatch": [], "kinds": {}}
    for pid in ids:
        names_a, names_b = rows_a[pid]["vectors"], rows_b[pid]["vectors"]
        if names_a != names_b:
            result["mismatch"].append([pid, "vector names/kinds differ", names_a, names_b])
            continue
        for name, kind in names_a.items():
            key = f"{collection}|{pid}|{name}"
            result["kinds"][kind] = result["kinds"].get(kind, 0) + 1
            result["checked"] += 1
            if kind == "sparse":
                ia, ib, xa, xb = va[key + ".idx"], vb[key + ".idx"], va[key + ".val"], vb[key + ".val"]
                if sparse_mode == "exact":
                    same = np.array_equal(ia, ib) and np.array_equal(xa, xb)
                    detail = None if same else "indices or values differ"
                else:
                    same = np.array_equal(ia, ib) and (len(xa) == 0 or float(np.max(np.abs(xa - xb))) <= atol)
                    detail = None if same else "index set differs or |dv| > atol"
            else:
                xa, xb = va[key], vb[key]
                same = xa.shape == xb.shape and np.array_equal(xa, xb)
                detail = None if same else f"shape {xa.shape} vs {xb.shape}" if xa.shape != xb.shape else \
                    f"max|d|={float(np.max(np.abs(xa - xb))):.3g}"
            if not same:
                result["mismatch"].append([pid, name, kind, detail])
    return result


def compare_points(collection, rows_a, rows_b, va, vb, ignore, sparse_mode, atol):
    ids_a, ids_b = set(rows_a), set(rows_b)
    report = {"points_a": len(ids_a), "points_b": len(ids_b), "only_a": first(ids_a - ids_b), "only_b": first(ids_b - ids_a)}
    both = sorted(ids_a & ids_b)
    payload = [[pid, compare_payloads(rows_a[pid]["payload"], rows_b[pid]["payload"], ignore)] for pid in both]
    payload = [p for p in payload if p[1]]
    report["payload_mismatch_count"] = len(payload)
    report["payload_mismatch"] = payload[:10]
    report["vectors"] = compare_vectors(collection, both, rows_a, rows_b, va, vb, sparse_mode, atol)
    report["ok"] = not (report["only_a"] or report["only_b"] or payload or report["vectors"]["mismatch"])
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("a")
    parser.add_argument("b")
    parser.add_argument("--ignore-payload", default="")
    parser.add_argument("--ignore-collections", default="",
                        help="comma list of collection names present on one side only by design (e.g. the oracle's doc-metadata index)")
    parser.add_argument("--sparse", choices=("exact", "bounded"), default="exact")
    parser.add_argument("--sparse-atol", type=float, default=0.0)
    parser.add_argument("--report")
    args = parser.parse_args()
    ignore = {f for f in args.ignore_payload.split(",") if f}
    a, b = load(args.a), load(args.b)
    report = {"ignored_payload_fields": sorted(ignore), "sparse": args.sparse}

    skip = {c for c in args.ignore_collections.split(",") if c}
    names_a, names_b = set(a["manifest"]["collections"]) - skip, set(b["manifest"]["collections"]) - skip
    config_diff = sorted(n for n in names_a & names_b
                         if a["manifest"]["collections"][n]["config"] != b["manifest"]["collections"][n]["config"])
    report["collections"] = {"only_a": sorted(names_a - names_b), "only_b": sorted(names_b - names_a), "config_differs": config_diff,
                             "ok": names_a == names_b and not config_diff}

    scope = a["manifest"]["scope"]
    text_name = "ragflow_" + scope["tenant_id"]
    report["text_points"] = compare_points(text_name, a["text"], b["text"], a["vectors"], b["vectors"], ignore, args.sparse, args.sparse_atol)
    report["vision_points"] = {}
    for name in sorted((set(a["vision"]["points"]) | set(b["vision"]["points"])) - skip):
        report["vision_points"][name] = compare_points(name, a["vision"]["points"].get(name, {}), b["vision"]["points"].get(name, {}),
                                                       a["vectors"], b["vectors"], ignore, args.sparse, args.sparse_atol)

    keys_a, keys_b = set(a["objects"]), set(b["objects"])
    phase_diff = sorted(k for k in keys_a & keys_b if a["objects"][k]["phase"] != b["objects"][k]["phase"])
    byte_diff = []
    for key in sorted(keys_a & keys_b):
        x, y = a["objects"][key], b["objects"][key]
        if x["size"] != y["size"] or x["sha256"] != y["sha256"] or \
                (a["dir"] / x["file"]).read_bytes() != (b["dir"] / y["file"]).read_bytes():
            byte_diff.append(key)
    report["objects"] = {"a": len(keys_a), "b": len(keys_b), "only_a": first(keys_a - keys_b), "only_b": first(keys_b - keys_a),
                         "phase_differs": phase_diff, "bytes_differ": byte_diff,
                         "ok": keys_a == keys_b and not phase_diff and not byte_diff}
    report["ok"] = (report["collections"]["ok"] and report["text_points"]["ok"] and report["objects"]["ok"]
                    and all(v["ok"] for v in report["vision_points"].values()))
    text = json.dumps(report, indent=1, sort_keys=True, default=str)
    if args.report:
        Path(args.report).write_text(text)
    print(text if not report["ok"] else json.dumps({"ok": True, "text_points": report["text_points"]["points_a"],
          "vision_points": {k: v["points_a"] for k, v in report["vision_points"].items()}, "objects": report["objects"]["a"],
          "vectors_checked": report["text_points"]["vectors"]["checked"] + sum(v["vectors"]["checked"] for v in report["vision_points"].values())}))
    sys.exit(0 if report["ok"] else 1)


if __name__ == "__main__":
    main()
