"""Fork-side oracle of the metadata replay (P-PARSERS T2 U4, design 4.4, pins M7, M10, M13, M14).

Prints testdata/metadata_writes_cases.json: per case a stored record, the ranges' metadata writes (the parse result's
document_metadata_writes, one list per range in range order), the fork's final record ("fork") and the record Go's
store write may hold ("go"). "fork" applies the vendored functions in the fork's order, per range per write: the
outline as update_metadata_to(meta, stored), the extracted metadata as enforce_declared_keys(stored, meta, schema), the
built-in fields as update_metadata_to(stored, meta), each followed by DocMetadataService._split_combined_values.
"go" is "fork" with the three registered limits of the store path applied by name (design D4, deviation X7), each
only where its case shows it: RC-395 (a list's dicts deduplicated with sorted keys), RC-397 (integers past int64
deduplicated through a float), and the store read of an integral float (an int). A case that needs none of them has
two equal records. Readers: Go internal/ingestion/forkrun/metadata_test.go (the replay against "fork", the replay
and the setter's split against "go"); the lab regeneration test in test_canonical_extras.py.

Run in the lab image (the vendored functions, no store):
    docker run --rm --network none --volumes-from ragflow-go-app-ingestor-1 --user 0:1000 \
      --cap-drop ALL --security-opt no-new-privileges --tmpfs /tmp -w /sidecar \
      --entrypoint /lab-python/bin/python ragflow-go-lab-app:local -B harness/gen_metadata_writes.py
"""
import contextlib
import copy
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

with contextlib.redirect_stdout(sys.stderr):
    import canonical_bootstrap as b  # noqa: E402
    cwd = os.getcwd()
    b.write_inert_config()
    from lab_imports import activate  # noqa: E402
    activate(resource_base="/lab-assets")
    os.chdir(cwd)
    from common.metadata_utils import enforce_declared_keys, turn2jsonschema, update_metadata_to  # noqa: E402
    from api.db.services.doc_metadata_service import DocMetadataService  # noqa: E402

split = DocMetadataService._split_combined_values


def fork(stored, ranges):
    record = copy.deepcopy(stored)
    for writes in ranges:
        for write in writes:
            meta = copy.deepcopy(write["meta"])
            if write["writer"] == "outline":
                record = update_metadata_to(meta, record)
            elif write["writer"] == "extracted":
                record = enforce_declared_keys(record, meta, copy.deepcopy(write["schema"]))
            else:
                record = update_metadata_to(record, meta)
            record = split(record) or record
    return record


def sorted_key(item):
    """RC-395: the setter's dedupe key renders a dict with sorted keys (Go's map has no order)."""
    if isinstance(item, dict):
        return "{" + ", ".join(repr(k) + ": " + sorted_key(item[k]) for k in sorted(item)) + "}"
    if isinstance(item, list):
        return "[" + ", ".join(sorted_key(i) for i in item) + "]"
    return str(item)


def float_key(item):
    """RC-397: an integer past int64 reaches the setter's dedupe key through a float."""
    if isinstance(item, int) and not isinstance(item, bool) and not -2 ** 63 <= item < 2 ** 63:
        return repr(float(item))
    return str(item)


def store_read(value):
    """The store read: an integral float reads as an int (normalizeNumbers' float64, rendered by Go as an int)."""
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, list):
        return [store_read(v) for v in value]
    if isinstance(value, dict):
        return {k: store_read(v) for k, v in value.items()}
    return value


def deduped(record, key):
    out = {}
    for k, v in record.items():
        if isinstance(v, list):
            seen, kept = set(), []
            for item in v:
                if key(item) not in seen:
                    seen.add(key(item))
                    kept.append(item)
            out[k] = kept
        else:
            out[k] = v
    return out


LIMITS = {"RC-395": lambda r: deduped(r, sorted_key), "RC-397": lambda r: deduped(r, float_key),
          "stored-float": store_read}

SCHEMA = turn2jsonschema([{"key": "author", "description": "a"}, {"key": "topic", "description": "t"},
                          {"key": "domain", "description": "d", "enum": ["TCM", "Law"]},
                          {"key": "file_name", "description": ""}, {"key": "update_time", "description": ""}])
OUTLINE = [{"ord": 0, "title": "A", "depth": 1, "page": 1}]


def ext(meta, schema=SCHEMA):
    return {"writer": "extracted", "meta": meta, "schema": schema}


def out(meta):
    return {"writer": "outline", "meta": meta}


def bi(meta):
    return {"writer": "built_in", "meta": meta}


def enum_schema(key, enum):
    return {"type": "object", "properties": {key: {"type": "array", "items": {"enum": enum}}}}


def scalar_enum(key, enum):
    """A property whose enum is the given value itself (a str, a dict, a number): Python's `in` decides."""
    return {"type": "object", "properties": {key: {"enum": enum}}}


CASES = [
    # The probe of design section 2.4 (C1 to C10).
    ("C1 empty store, two ranges, scalar and built-in", {}, [
        [out({"outline": OUTLINE}), ext({"author": "Ann"}), bi({"update_time": "T1", "file_name": "f.pdf"})],
        [out({"outline": OUTLINE}), ext({"author": "Bob"}), bi({"update_time": "T2", "file_name": "f.pdf"})]], ()),
    ("C2 empty store, two ranges, string lists", {}, [[ext({"topic": ["x", "y"]})], [ext({"topic": ["z", "x"]})]], ()),
    ("C3 stored scalar under a declared key", {"author": "Old", "note": "keep"}, [[ext({"author": "Ann"})]], ()),
    ("C4 stored list with a value outside the enum", {"domain": ["TCM", "Junk"]}, [[ext({"domain": ["Law"]})]], ()),
    ("C5 stored enum violation, no fresh value", {"domain": "Junk"}, [[ext({"author": "Ann"})]], ()),
    ("C6 stored update_time, one range", {"update_time": "T0"}, [[ext({"author": "Ann"}), bi({"update_time": "T1"})]], ()),
    ("C7 stored list, fresh scalar", {"topic": ["a"]}, [[ext({"topic": "b"})]], ()),
    ("C8 outline only", {"note": "keep"}, [[out({"outline": OUTLINE})], [out({"outline": OUTLINE})]], ()),
    ("C9 the model answers file_name, built-in sets it", {}, [[ext({"file_name": "guess.pdf"}), bi({"file_name": "f.pdf"})]], ()),
    ("C10 a combined value split between two ranges", {}, [[ext({"topic": ["a,b"]})], [ext({"topic": "c"})]], ()),
    # The value model (design D4, review F3, F-R2-3).
    ("M13 dicts that differ only in key order", {}, [[ext({"pairs": [{"a": 1, "b": 2}, {"b": 2, "a": 1}]},
                                                          {"type": "object", "properties": {}})]], ("RC-395",)),
    ("M13 identical dicts", {}, [[ext({"pairs": [{"a": 1, "b": 2}, {"a": 1, "b": 2}]}, {"type": "object", "properties": {}})]], ()),
    ("M13 1, '1', 1.0 and true", {}, [[ext({"mixed": [1, "1", 1.0, True]}, {"type": "object", "properties": {}})]], ()),
    ("M10 enum: 1 against [1.0]", {}, [[ext({"n": [1]}, enum_schema("n", [1.0]))]], ()),
    ("M10 enum: true against [1]", {}, [[ext({"n": [True]}, enum_schema("n", [1]))]], ()),
    ("M10 enum: '1' against [1]", {}, [[ext({"n": ["1"]}, enum_schema("n", [1]))]], ()),
    ("M10 stored 1 under an enum of [1.0]", {"n": 1}, [[ext({"other": "x"}, enum_schema("n", [1.0]))]], ()),
    ("M10 stored 1 under an enum of [1]", {"n": 1}, [[ext({"other": "x"}, enum_schema("n", [1]))]], ()),
    ("M10 stored big integer under an enum listing it", {"n": 9007199254740993},
     [[ext({"other": "x"}, enum_schema("n", [9007199254740993]))]], ()),
    ("M10 stored big integer under an enum of its neighbour", {"n": 9007199254740993},
     [[ext({"other": "x"}, enum_schema("n", [9007199254740992]))]], ()),
    ("M10 stored true under an enum of [1]", {"n": True}, [[ext({"other": "x"}, enum_schema("n", [1]))]], ()),
    ("M10 stored '1' under an enum of [1]", {"n": "1"}, [[ext({"other": "x"}, enum_schema("n", [1]))]], ()),
    ("M10 stored list against [1.0, 2.5]", {"n": [1, "x", 2.5]}, [[ext({"other": "x"}, enum_schema("n", [1.0, 2.5]))]], ()),
    ("M10 stored dict under an enum holding it in another key order", {"n": {"a": 1, "b": 2}},
     [[ext({"other": "x"}, enum_schema("n", [{"b": 2, "a": 1}]))]], ()),
    ("M10b fresh numbers keep their spelling", {}, [[ext({"one": 1, "float": 1.0, "big": 123456789012345678901234567890},
                                                          {"type": "object", "properties": {}})]], ()),
    # Review F1: an enum that is no list; Python's `value in allowed` on the stored value under the key.
    ("F1 str enum, a substring value", {"d": "CM"}, [[ext({"other": "x"}, scalar_enum("d", "TCM"))]], ()),
    ("F1 str enum, a value that is no substring", {"d": "XY"}, [[ext({"other": "x"}, scalar_enum("d", "TCM"))]], ()),
    ("F1 str enum, a list value", {"d": ["CM", "XY"]}, [[ext({"other": "x"}, scalar_enum("d", "TCM"))]], ()),
    ("F1 str enum, a number value", {"d": 5}, [[ext({"other": "x"}, scalar_enum("d", "TCM"))]], ()),
    ("F1 dict enum, a key value", {"d": "a"}, [[ext({"other": "x"}, scalar_enum("d", {"a": 1}))]], ()),
    ("F1 dict enum, a value that is no key", {"d": "b"}, [[ext({"other": "x"}, scalar_enum("d", {"a": 1}))]], ()),
    ("F1 dict enum, a number value", {"d": 1}, [[ext({"other": "x"}, scalar_enum("d", {"a": 1}))]], ()),
    ("F1 dict enum, a list of keys", {"d": ["a", "b"]}, [[ext({"other": "x"}, scalar_enum("d", {"a": 1}))]], ()),
    ("F1 dict enum, a list holding a list", {"d": ["a", ["x"]]}, [[ext({"other": "x"}, scalar_enum("d", {"a": 1}))]], ()),
    ("F1 number enum", {"d": "x"}, [[ext({"other": "x"}, scalar_enum("d", 5))]], ()),
    # Sol review of the F1 fix, F3: the remaining value types against non-list enums.
    ("F3 str enum, an empty str value", {"d": ""}, [[ext({"other": "x"}, scalar_enum("d", "TCM"))]], ()),
    ("F3 str enum, a null value", {"d": None}, [[ext({"other": "x"}, scalar_enum("d", "TCM"))]], ()),
    ("F3 str enum, a bool value", {"d": True}, [[ext({"other": "x"}, scalar_enum("d", "TCM"))]], ()),
    ("F3 dict enum, a null value", {"d": None}, [[ext({"other": "x"}, scalar_enum("d", {"a": 1}))]], ()),
    ("F3 dict enum, a bool value", {"d": True}, [[ext({"other": "x"}, scalar_enum("d", {"a": 1}))]], ()),
    ("F3 dict enum, a dict value", {"d": {"a": 1}}, [[ext({"other": "x"}, scalar_enum("d", {"a": 1}))]], ()),
    ("F3 a truthy bool enum", {"d": "x"}, [[ext({"other": "x"}, scalar_enum("d", True))]], ()),
    ("F3 an empty list value under a number enum", {"d": []}, [[ext({"other": "x"}, scalar_enum("d", 5))]], ()),
    ("M14 two integers past int64 in one list", {}, [[ext({"big": [9223372036854775808, 9223372036854775809]},
                                                          {"type": "object", "properties": {}})]], ("RC-397",)),
    ("M14 a stored 1.0", {"ratio": 1.0, "note": "keep"}, [[bi({"file_name": "f.pdf"})]], ("stored-float",)),
    ("M14 an ordinary two-range extraction", {"note": "keep"}, [
        [out({"outline": OUTLINE}), ext({"author": "Ann", "topic": ["a; b"], "domain": ["TCM", "Junk"]}), bi({"file_name": "f.pdf"})],
        [ext({"author": "Bob", "topic": ["c"], "domain": "Law"}), bi({"file_name": "f.pdf"})]], ()),
]


def main():
    output = []
    for name, stored, ranges, limits in CASES:
        try:
            record = fork(stored, ranges)
        except TypeError:
            # The fork's write raises (no handler around it: the range's task fails); Go's replay must refuse it.
            output.append({"name": name, "stored": stored, "ranges": ranges, "fork": None, "go": None, "limits": [],
                           "fork_error": "TypeError"})
            continue
        go = copy.deepcopy(record)
        for limit in limits:
            go = LIMITS[limit](go)
        output.append({"name": name, "stored": stored, "ranges": ranges, "fork": record, "go": go, "limits": list(limits)})
    return json.dumps(output, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    with contextlib.redirect_stdout(sys.stderr):
        text = main()
    print(text)
