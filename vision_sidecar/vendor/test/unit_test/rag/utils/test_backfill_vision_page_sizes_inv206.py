#
#  Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
#
#  Licensed under the Apache License, Version 2.0 (the "License");
#  you may not use this file except in compliance with the License.
#  You may obtain a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
#  Unless required by applicable law or agreed to in writing, software
#  distributed under the License is distributed on an "AS IS" BASIS,
#  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
#  See the License for the specific language governing permissions and
#  limitations under the License.
#
"""Invariant 206 (RC-28): the page-size backfill writes only what it read, logs before it writes, and rolls back
only what it still owns. The store is a fake; nothing reaches Qdrant or MinIO."""

import importlib.util
import io
import json
from pathlib import Path
from types import SimpleNamespace

from PIL import Image

_PATH = Path(__file__).resolve().parents[4] / "scripts" / "backfill_vision_page_sizes.py"
_SPEC = importlib.util.spec_from_file_location("backfill_vision_page_sizes", _PATH)
script = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(script)

COL = "ragflow_t_kb_vision"


def _jpeg(width, height):
    buf = io.BytesIO()
    Image.new("RGB", (width, height)).save(buf, format="JPEG")
    return buf.getvalue()


def _point(pid, doc="doc", page=1, **extra):
    payload = {"id": pid, "kb_id": "kb", "doc_id": doc, "page_num_int": [page], "vision_scope_kwd": "page", **extra}
    payload.setdefault("img_id", script.derived_page_image_id(payload))
    return payload


class FakeConn:
    def __init__(self, points, *, refuse=(), sized_on_fetch=()):
        self.points = {p["id"]: dict(p) for p in points}
        self.refuse, self.sized_on_fetch = set(refuse), set(sized_on_fetch)
        self.writes, self.deletes = [], []
        self.client = SimpleNamespace(scroll=self._scroll)

    def _scroll(self, collection, **_kw):
        return [SimpleNamespace(payload=dict(p)) for p in self.points.values()], None

    def _fetch_scoped_payload(self, collection, kb_id, point_id, doc_id):
        if point_id in self.sized_on_fetch:
            self.points[point_id].update(image_width=1, image_height=1)
        payload = self.points.get(point_id)
        if payload is None or payload["kb_id"] != kb_id or payload["doc_id"] != doc_id:
            return point_id, None
        return point_id, dict(payload)

    def set_payload_fields(self, collection, kb_id, point_id, fields, doc_id):
        if point_id in self.refuse:
            return None
        payload = self.points[point_id]
        prior = {"present": {k: payload[k] for k in fields if k in payload}, "missing": [k for k in fields if k not in payload]}
        payload.update(fields)
        self.writes.append((point_id, dict(fields)))
        return prior

    def delete_payload_fields(self, collection, kb_id, point_id, keys, doc_id):
        for key in keys:
            self.points[point_id].pop(key, None)
        self.deletes.append((point_id, list(keys)))
        return True


class FakeStorage:
    """Like MinIO's connector: ``get`` answers None both for a missing key and for a swallowed store error."""

    def __init__(self, objects, *, failing=()):
        self.objects, self.failing, self.gets = objects, set(failing), 0

    def get(self, bucket, name):
        self.gets += 1
        key = f"{bucket}-{name}"
        return None if key in self.failing else self.objects.get(key)

    def obj_exist(self, bucket, name):
        return f"{bucket}-{name}" in self.objects


def _store(*points, sizes=None):
    sizes = sizes or {}
    return FakeStorage({p["img_id"]: _jpeg(*sizes.get(p["id"], (300, 500))) for p in points if p.get("img_id")})


def _run(conn, storage, tmp_path, **kw):
    log = script.JsonlLog(str(tmp_path / "log.jsonl"))
    try:
        counts = script.backfill(conn, storage, [COL], log=log, out=io.StringIO(), **kw)
    finally:
        log.close()
    return counts, [json.loads(line) for line in (tmp_path / "log.jsonl").read_text().splitlines()]


def test_dry_run_writes_nothing_and_counts_every_case(tmp_path):
    plain, sized = _point("a", page=1), _point("b", page=2, image_width=10, image_height=20)
    empty, gone = _point("c", page=3, img_id=""), _point("d", page=4)
    odd = _point("e", page=5, img_id="kb-somethingelse")
    conn = FakeConn([plain, sized, empty, gone, odd])
    storage = _store(plain, odd)
    counts, log = _run(conn, storage, tmp_path)
    assert conn.writes == [] and log == []
    assert counts == {"page_points": 5, "already_sized": 1, "empty_img_id": 1, "missing_object": 1,
                      "img_id_mismatch": 1, "would_write": 2}


def test_an_unreadable_or_undecodable_object_is_not_called_missing(tmp_path):
    flaky, broken = _point("a", page=1), _point("b", page=2)
    storage = _store(flaky)
    storage.objects[broken["img_id"]] = b"not an image"
    storage.failing.add(flaky["img_id"])  # the key exists; the read failed
    out = io.StringIO()
    counts = script.backfill(FakeConn([flaky, broken]), storage, [COL], out=out)
    assert counts["unreadable_object"] == 1 and counts["undecodable_object"] == 1 and "missing_object" not in counts
    assert "UnidentifiedImageError" in out.getvalue()


def test_apply_writes_the_stored_objects_size_with_intent_before_done(tmp_path):
    plain = _point("a")
    conn = FakeConn([plain])
    counts, log = _run(conn, _store(plain, sizes={"a": (704, 1122)}), tmp_path, apply=True)
    assert conn.writes == [("a", {"image_width": 704, "image_height": 1122})]
    assert [r["op"] for r in log] == ["intent", "done"]
    assert log[1]["prior"] == {"present": {}, "missing": ["image_width", "image_height"]}
    assert counts["written"] == 1


def test_a_point_sized_since_the_scan_and_a_refused_write_are_not_done(tmp_path):
    fresh, refused = _point("a", page=1), _point("b", page=2)
    conn = FakeConn([fresh, refused], refuse={"b"}, sized_on_fetch={"a"})
    counts, log = _run(conn, _store(fresh, refused), tmp_path, apply=True)
    assert conn.writes == []
    assert counts["sized_since_scan"] == 1 and counts["refused"] == 1
    assert [(r["op"], r["id"]) for r in log] == [("intent", "b")]


def test_limit_caps_the_writes_and_stops_reading(tmp_path):
    points = [_point(pid, page=n) for n, pid in enumerate("abcdef", start=1)]
    conn, storage = FakeConn(points), _store(*points)
    counts, _ = _run(conn, storage, tmp_path, apply=True, limit=2)
    assert len(conn.writes) == 2 and counts["stopped_at_limit"] == 1
    assert storage.gets == 2  # no image read after the limit


def test_a_rerun_writes_nothing(tmp_path):
    plain = _point("a")
    conn = FakeConn([plain])
    storage = _store(plain)
    _run(conn, storage, tmp_path, apply=True)
    counts, _ = _run(conn, storage, tmp_path, apply=True)
    assert len(conn.writes) == 1 and counts["already_sized"] == 1


def test_rollback_restores_the_prior_and_only_what_it_still_owns(tmp_path):
    zeroed = _point("a", page=1, image_width=0)          # prior: width present (0), height missing
    plain, rewritten = _point("b", page=2), _point("c", page=3)
    conn = FakeConn([zeroed, plain, rewritten])
    _run(conn, _store(zeroed, plain, rewritten), tmp_path, apply=True)
    conn.points["c"].update(image_width=999, image_height=999)  # a later re-parse owns c now
    log_path = str(tmp_path / "log.jsonl")
    counts = script.rollback(conn, log_path, out=io.StringIO())
    assert counts == {"restored": 2, "changed_since": 1}
    assert conn.points["a"].get("image_width") == 0 and "image_height" not in conn.points["a"]
    assert "image_width" not in conn.points["b"] and "image_height" not in conn.points["b"]
    assert conn.points["c"]["image_width"] == 999
    again = script.rollback(conn, log_path, out=io.StringIO())
    assert again == {"already_restored": 2, "changed_since": 1}


def test_a_refused_rollback_write_is_counted_not_restored(tmp_path):
    plain = _point("a")
    conn = FakeConn([plain])
    _run(conn, _store(plain), tmp_path, apply=True)
    conn.delete_payload_fields = lambda *a, **k: False
    counts = script.rollback(conn, str(tmp_path / "log.jsonl"), out=io.StringIO())
    assert counts == {"refused": 1}


def test_an_interrupted_partial_rollback_resumes(tmp_path):
    zeroed = _point("a", image_width=0)    # prior: width 0 present, height missing
    conn = FakeConn([zeroed])
    _run(conn, _store(zeroed), tmp_path, apply=True)
    conn.points["a"]["image_width"] = 0     # the restore of `present` landed, the delete did not
    assert conn.points["a"]["image_height"] == 500
    assert script.rollback(conn, str(tmp_path / "log.jsonl"), out=io.StringIO()) == {"restored": 1}
    assert conn.points["a"]["image_width"] == 0 and "image_height" not in conn.points["a"]
    assert script.rollback(conn, str(tmp_path / "log.jsonl"), out=io.StringIO()) == {"already_restored": 1}


def test_an_intent_without_done_restores_the_intent_prior(tmp_path):
    zeroed = _point("a", image_width=0)
    conn = FakeConn([zeroed])
    _run(conn, _store(zeroed, sizes={"a": (300, 500)}), tmp_path, apply=True)
    log_path = tmp_path / "log.jsonl"
    log_path.write_text(log_path.read_text().splitlines()[0] + "\n")  # the done line was lost
    assert script.rollback(conn, str(log_path), out=io.StringIO()) == {"restored": 1}
    assert conn.points["a"].get("image_width") == 0 and "image_height" not in conn.points["a"]


def test_an_intent_without_done_rolls_back_both_keys(tmp_path):
    plain = _point("a")
    conn = FakeConn([plain])
    conn.points["a"].update(image_width=300, image_height=500)  # the write landed, the done line did not
    log_path = tmp_path / "log.jsonl"
    log_path.write_text(json.dumps({"op": "intent", "collection": COL, "kb_id": "kb", "doc_id": "doc", "id": "a",
                                    "w": 300, "h": 500}) + "\n")
    assert script.rollback(conn, str(log_path), out=io.StringIO()) == {"restored": 1}
    assert "image_width" not in conn.points["a"] and "image_height" not in conn.points["a"]
