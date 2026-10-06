"""Gate D6 self-consistency oracle (plan v3.1, N1/N3).

Compares what the sidecar produced for an indexed run (two recordings by
TestManualRecordTheIndexedRun) with what the lab stored: Qdrant text points and
the inventoried MinIO objects. Every field of a recorded row must be present in
the lab payload with an equal value, except the volatile creation-time fields.
Fields only the lab payload carries are the applier's own additions; they are
listed, and any addition outside ADDITIONS is a mismatch. Prints no document
text. Exit 0 only on SELF-CONSISTENT.

    python3 d6_selfcheck.py <record-1.json> <record-2.json> <lab points.json> <audit.txt>

The audit file is d6_audit.sh's output; its inventory object lines are "bucket/key size
sha256", its bucket listing must end with "unaccounted 0", and no inventory row of the
dataset may lie outside that bucket. Values compare by JSON
type as well as value, so True never equals 1 and 1 never equals 1.0.
"""
import json
import re
import sys

# Fields that differ between two recordings of the same run (creation time).
VOLATILE = {"create_time", "create_timestamp_flt"}
# Fields the applier adds to a stored point; vector fields match VECTOR.
ADDITIONS = {"available_int", "text_lexical_generation_kwd"}
VECTOR = re.compile(r"^q_\d+_vec$")


def chunks(record):
    return {row["id"]: row for rng in record for row in (json.loads(r) if isinstance(r, str) else r for r in rng["chunks"] or [])}


def objects(record):
    return {f'{o["bucket"]}/{o["key"]}': (o["size"], o["sha256"]) for rng in record for o in rng["objects"] or []}


def strip(row):
    return {k: v for k, v in row.items() if k not in VOLATILE}


def same(x, y):
    """Equal in value and JSON type at every level (Python's == has True == 1 == 1.0)."""
    if type(x) is not type(y):
        return False
    if isinstance(x, dict):
        return x.keys() == y.keys() and all(same(x[k], y[k]) for k in x)
    if isinstance(x, list):
        return len(x) == len(y) and all(same(i, j) for i, j in zip(x, y))
    return x == y


def compare(rec, lab):
    """(recorded fields absent or unequal in the lab payload, lab-only fields)."""
    differ = sorted(k for k in rec if k not in VOLATILE and (k not in lab or not same(rec[k], lab[k])))
    return differ, sorted(k for k in lab if k not in rec and k not in VOLATILE)


def additions_ok(field):
    return field in ADDITIONS or bool(VECTOR.match(field))


def main():
    first, second = json.load(open(sys.argv[1])), json.load(open(sys.argv[2]))
    lab = {p["payload"]["id"]: p["payload"] for p in json.load(open(sys.argv[3]))}
    audit = open(sys.argv[4]).read()
    stored = {m.group(1): (int(m.group(2)), m.group(3))
              for m in re.finditer(r"^(\S+/\S+) (\d+) ([0-9a-f]{64})$", audit, re.MULTILINE)}
    a, b = chunks(first), chunks(second)
    objs1, objs2 = objects(first), objects(second)

    drift = sorted({k for i in set(a) & set(b) for k in set(a[i]) | set(b[i])
                    if k not in VOLATILE and (k not in a[i] or k not in b[i] or not same(a[i][k], b[i][k]))})
    recordings_differ = set(a) != set(b) or bool(drift) or objs1 != objs2
    print(f"recordings: {len(a)} and {len(b)} chunks; same ids {set(a) == set(b)}; "
          f"non-volatile fields that differ {drift}; objects {len(objs1)} and {len(objs2)}, equal {objs1 == objs2}")

    lab_failures = []
    print(f"chunk ids: recorded {len(a)}, lab points {len(lab)}, equal {set(a) == set(lab)}")
    if set(a) != set(lab):
        lab_failures.append(f"ids recorded only {sorted(set(a) - set(lab))[:5]}, lab only {sorted(set(lab) - set(a))[:5]}")
    unequal, added, bad_added = {}, {}, {}
    for cid in set(a) & set(lab):
        differ, lab_only = compare(a[cid], lab[cid])
        for field in differ:
            unequal[field] = unequal.get(field, 0) + 1
        for field in lab_only:
            added[field] = added.get(field, 0) + 1
            if not additions_ok(field):
                bad_added[field] = bad_added.get(field, 0) + 1
    print(f"recorded fields absent or unequal in the lab over {len(set(a) & set(lab))} common chunks: {dict(sorted(unequal.items()))}")
    print(f"applier additions (lab-only fields) by name and chunk count: {dict(sorted(added.items()))}")
    if unequal:
        lab_failures.append(f"stored fields differ from the sidecar's rows: {dict(sorted(unequal.items()))}")
    if bad_added:
        lab_failures.append(f"unexpected lab-only fields: {dict(sorted(bad_added.items()))}")

    recorded = objs1
    print(f"objects: recorded {len(recorded)}, stored {len(stored)}, keys equal {set(recorded) == set(stored)}, "
          f"bytes equal {recorded == stored}")
    if recorded != stored:
        lab_failures.append("stored objects differ from the sidecar's objects")
    listing = re.search(r"^listed (\d+) object\(s\); unaccounted (\d+)$", audit, re.MULTILINE)
    print(f"bucket listing: {listing.group(0) if listing else 'absent'}")
    if not listing or listing.group(2) != "0":
        lab_failures.append("the bucket holds unaccounted objects, or the audit has no bucket listing")
    outside_bucket = re.search(r"^inventory rows of the dataset outside its bucket: (\d+)$", audit, re.MULTILINE)
    print(f"inventory rows outside the dataset bucket: {outside_bucket.group(1) if outside_bucket else 'absent'}")
    if not outside_bucket or outside_bucket.group(1) != "0":
        lab_failures.append("inventory rows outside the listed bucket, or the audit does not count them")

    stable = sorted(i for i in set(a) & set(b) if same(strip(a[i]), strip(b[i])))
    stable_equal, stable_bad = 0, {}
    stable_missing = []
    for cid in stable:
        if cid not in lab:
            stable_missing.append(cid)
            continue
        differ, lab_only = compare(a[cid], lab[cid])
        if not differ and all(additions_ok(f) for f in lab_only):
            stable_equal += 1
        else:
            stable_bad[cid] = differ + [f for f in lab_only if not additions_ok(f)]
    outside = sorted(set(lab) - set(stable))
    matching = 0
    for cid in outside:
        for rec in (a.get(cid), b.get(cid)):
            if rec is not None:
                differ, lab_only = compare(rec, lab[cid])
                if not differ and all(additions_ok(f) for f in lab_only):
                    matching += 1
                    break
    stable_objs = {k for k in objs1 if objs2.get(k) == objs1[k]}
    print("determinism:")
    print(f"  stable chunks (identical minus volatile in both recordings): {len(stable)} of {len(a)} and {len(b)}")
    print(f"  stable chunks in the lab with all fields equal: {stable_equal} of {len(stable)}")
    print(f"  stable ids missing from the lab: {stable_missing}")
    print(f"  stable ids that differ from the lab (field names): {stable_bad}")
    print(f"  lab chunks outside the stable set: {len(outside)}; matching a variant of either recording exactly: {matching}")
    print(f"  stable objects (same key, size, sha in both recordings): {len(stable_objs)} of {len(objs1)} and {len(objs2)}; "
          f"of those stored identically: {sum(1 for k in stable_objs if stored.get(k) == objs1[k])}")

    if not recordings_differ and not lab_failures:
        print("SELF-CONSISTENT")
        return 0
    if recordings_differ:
        print("UNRESOLVED (recordings differ: determinism limit not separable)")
    else:
        print("LAB DEFECT: " + "; ".join(lab_failures))
    return 1


if __name__ == "__main__":
    sys.exit(main())
