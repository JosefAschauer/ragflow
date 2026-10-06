"""Gate D6 self-consistency oracle (plan v3.1, N1/N3).

Compares what the sidecar produced for an indexed run (two recordings by
TestManualRecordTheIndexedRun) with what the lab stored: Qdrant text points and
the inventoried MinIO objects. Prints no document text. Exit 1 on any mismatch.

    python3 d6_selfcheck.py <record-1.json> <record-2.json> <lab points.json> <audit.txt>

The audit file is d6_audit.sh's output; its object lines are "bucket/key size sha256".
"""
import json
import re
import sys

# Fields that differ between two recordings of the same run (creation time);
# they are the determinism limit and are excluded from the lab comparison.
VOLATILE = {"create_time", "create_timestamp_flt"}
COMPARED = ("content_with_weight", "content_ltks", "content_sm_ltks", "title_tks", "title_sm_tks",
            "page_num_int", "position_int", "top_int", "img_id", "doc_type_kwd", "docnm_kwd", "kb_id", "doc_id")


def chunks(record):
    return {row["id"]: row for rng in record for row in (json.loads(r) if isinstance(r, str) else r for r in rng["chunks"] or [])}


def objects(record):
    return {f'{o["bucket"]}/{o["key"]}': (o["size"], o["sha256"]) for rng in record for o in rng["objects"] or []}


def strip(row):
    return {k: v for k, v in row.items() if k not in VOLATILE}


def main():
    first, second = json.load(open(sys.argv[1])), json.load(open(sys.argv[2]))
    lab = {p["payload"]["id"]: p["payload"] for p in json.load(open(sys.argv[3]))}
    audit = open(sys.argv[4]).read()
    stored = {m.group(1): (int(m.group(2)), m.group(3))
              for m in re.finditer(r"^(\S+/\S+) (\d+) ([0-9a-f]{64})$", audit, re.MULTILINE)}
    failures = []

    a, b = chunks(first), chunks(second)
    drift = sorted({k for i in set(a) & set(b) for k in set(a[i]) | set(b[i]) if a[i].get(k) != b[i].get(k)} - VOLATILE)
    print(f"recordings: {len(a)} and {len(b)} chunks; same ids {set(a) == set(b)}; non-volatile fields that differ {drift}")
    if set(a) != set(b) or drift or objects(first) != objects(second):
        failures.append("the two recordings differ beyond the volatile fields")

    print(f"chunk ids: recorded {len(a)}, lab points {len(lab)}, equal {set(a) == set(lab)}")
    if set(a) != set(lab):
        failures.append(f"ids recorded only {sorted(set(a) - set(lab))[:5]}, lab only {sorted(set(lab) - set(a))[:5]}")
    unequal = {}
    for cid in set(a) & set(lab):
        for field in COMPARED:
            if a[cid].get(field) != lab[cid].get(field):
                unequal[field] = unequal.get(field, 0) + 1
    print(f"fields unequal over {len(set(a) & set(lab))} common chunks: {unequal}")
    if unequal:
        failures.append(f"stored fields differ from the sidecar's rows: {unequal}")

    recorded = objects(first)
    print(f"objects: recorded {len(recorded)}, stored {len(stored)}, keys equal {set(recorded) == set(stored)}, "
          f"bytes equal {recorded == stored}")
    if recorded != stored:
        failures.append("stored objects differ from the sidecar's objects")

    print("SELF-CONSISTENT" if not failures else "LAB DEFECT: " + "; ".join(failures))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
