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

from __future__ import annotations

from types import SimpleNamespace

import pytest

from api.db.services import storage_artifact_gc as gc_module


class _FakeLock:
    def __init__(self, lock_key, timeout=0, blocking_timeout=0):
        self.lock_key = lock_key
        self.timeout = timeout
        self.blocking_timeout = blocking_timeout
        self.acquired = False
        self.released = False

    def acquire(self):
        self.acquired = True
        return True

    def release(self):
        self.released = True


class _BusyLock(_FakeLock):
    def acquire(self):
        self.acquired = True
        return False


class _FakeDocStore:
    def search(self, fields, highlights, condition, sort, order, offset, limit, index_name, kb_ids):
        if index_name == "text-index":
            return ["text-1", "text-2", "text-3"] if offset == 0 else []
        if index_name == "vision-index":
            return ["vision-1"] if offset == 0 else []
        return []

    def get_fields(self, res, fields):
        mapping = {
            "text-1": {"doc_id": "doc-A", "img_id": "kb1-ref.jpg"},
            "text-2": {"doc_id": "doc-A", "img_id": "imagetemps-preview-1"},
            "text-3": {"doc_id": "doc-B", "img_id": "malformed"},
            "vision-1": {"doc_id": "doc-A", "img_id": "kb1-vision.jpg"},
        }
        return {key: mapping[key] for key in res}

    def get_doc_ids(self, res):
        return list(res)

    # Invariant 318 (C3-F5 U6): the GC probes strictly; the swallowing probe must not be called.
    def index_exist_strict(self, index_name, kb_id):
        return index_name == "vision-index"

    def index_exist(self, index_name, kb_id):
        raise AssertionError("storage GC must probe with index_exist_strict")


def test_collect_kb_artifact_gc_report_reports_orphans_and_global_references(monkeypatch):
    now_ts = 1_000_000.0
    fake_lock = _FakeLock("placeholder")
    fake_storage_entries = [
        {"bucket": "kb1", "key": "ref.jpg", "last_modified_ts": now_ts - 9_000_000, "size": 11, "etag": "a"},
        {"bucket": "kb1", "key": "vision.jpg", "last_modified_ts": now_ts - 9_000_000, "size": 12, "etag": "b"},
        {"bucket": "kb1", "key": "orphan.jpg", "last_modified_ts": now_ts - 9_000_000, "size": 13, "etag": "c"},
        {"bucket": "kb1", "key": "missing-ts.jpg", "last_modified_ts": None, "size": 14, "etag": "d"},
        {"bucket": "kb1", "key": "fresh.jpg", "last_modified_ts": now_ts - 60, "size": 15, "etag": "e"},
        {"bucket": "other-bucket", "key": "shadow.jpg", "last_modified_ts": now_ts - 9_000_000, "size": 16, "etag": "f"},
    ]

    monkeypatch.setattr(gc_module, "RedisDistributedLock", lambda *args, **kwargs: fake_lock)
    monkeypatch.setattr(gc_module.search, "index_name", lambda tenant_id: "text-index")
    monkeypatch.setattr(gc_module, "_vision_collection_names", lambda tenant_id, kb_id: ["vision-index", "legacy-index"])
    monkeypatch.setattr(gc_module.settings, "docStoreConn", _FakeDocStore())
    monkeypatch.setattr(
        gc_module.settings,
        "STORAGE_IMPL",
        SimpleNamespace(iter_objects=lambda bucket=None, prefix=None, tenant_id=None: iter(fake_storage_entries)),
    )
    monkeypatch.setattr(gc_module.settings, "DOC_ENGINE_QDRANT", True, raising=False)

    report = gc_module.collect_kb_artifact_gc_report("tenant-1", "kb1", min_age_seconds=3600, now_ts=now_ts)

    assert fake_lock.acquired is True
    assert fake_lock.released is True
    assert report["referenced"]["count"] == 3
    assert report["referenced"]["text_image_id_count"] == 3
    assert report["referenced"]["vision_image_id_count"] == 1
    assert report["referenced"]["normalization_error_count"] == 1
    assert report["referenced"]["outside_kb_count"] == 1
    assert report["referenced"]["outside_kb_sample"] == [{"bucket": "imagetemps", "key": "preview-1"}]
    assert report["stored_candidates"]["count"] == 4
    assert report["stored_candidates"]["too_new_count"] == 1
    assert report["stored_candidates"]["missing_timestamp_count"] == 1
    assert report["stored_candidates"]["bucket_mismatch_count"] == 1
    assert report["stored_candidates"]["bucket_mismatch_sample"] == [{"bucket": "other-bucket", "key": "shadow.jpg"}]
    assert report["orphans"]["count"] == 2
    assert report["orphans"]["sample"] == [
        {"bucket": "kb1", "key": "missing-ts.jpg"},
        {"bucket": "kb1", "key": "orphan.jpg"},
    ]
    # Dangling section: chunks reference these img_ids but storage doesn't
    # have them. In this fixture every kb1 reference IS present in storage,
    # so dangling is empty. The dedicated dangling test below exercises the
    # populated case.
    assert report["dangling"]["count"] == 0
    assert report["dangling"]["sample"] == []
    assert report["unsupported_namespaces"]["global_buckets"] == ["imagetemps", "sandbox-artifacts"]


def test_collect_kb_artifact_gc_report_reports_dangling_references(monkeypatch):
    """Symmetric failure to orphans: chunks reference img_ids whose backing
    MinIO objects are missing. Common after a storage wipe / migration where
    the doc store kept its records but the bucket was reset. The dangling
    section identifies which references retrieval will hit NoSuchKey on so
    the operator can re-ingest the affected documents."""
    now_ts = 1_000_000.0
    fake_lock = _FakeLock("placeholder")

    # Storage has only one of the two kb-referenced objects. The other
    # reference is dangling — chunk says it exists, MinIO disagrees.
    fake_storage_entries = [
        {"bucket": "kb1", "key": "ref.jpg", "last_modified_ts": now_ts - 9_000_000, "size": 11, "etag": "a"},
    ]

    monkeypatch.setattr(gc_module, "RedisDistributedLock", lambda *args, **kwargs: fake_lock)
    monkeypatch.setattr(gc_module.search, "index_name", lambda tenant_id: "text-index")
    monkeypatch.setattr(gc_module, "_vision_collection_names", lambda tenant_id, kb_id: ["vision-index", "legacy-index"])
    monkeypatch.setattr(gc_module.settings, "docStoreConn", _FakeDocStore())
    monkeypatch.setattr(
        gc_module.settings,
        "STORAGE_IMPL",
        SimpleNamespace(iter_objects=lambda bucket=None, prefix=None, tenant_id=None: iter(fake_storage_entries)),
    )
    monkeypatch.setattr(gc_module.settings, "DOC_ENGINE_QDRANT", True, raising=False)

    report = gc_module.collect_kb_artifact_gc_report("tenant-1", "kb1", min_age_seconds=3600, now_ts=now_ts)

    # vision.jpg is referenced by a chunk but not in storage → dangling.
    # ref.jpg is referenced AND stored → not dangling.
    # imagetemps-preview-1 is referenced but outside kb1 → not in dangling
    # (dangling is restricted to entries whose bucket is the kb itself).
    assert report["dangling"]["count"] == 1
    assert report["dangling"]["sample"] == [
        {"bucket": "kb1", "key": "vision.jpg"},
    ]
    assert "Re-ingest the affected documents" in report["dangling"]["reason"]
    # The dangling vision.jpg ref is owned by doc-A in the fixture; the
    # by_doc breakdown lets the operator re-ingest the right documents
    # without an extra lookup step.
    assert report["dangling"]["by_doc"]["doc_count"] == 1
    assert report["dangling"]["by_doc"]["top_offenders"] == [
        {"doc_id": "doc-A", "stale_ref_count": 1},
    ]
    assert report["dangling"]["by_doc"]["all_doc_ids"] == ["doc-A"]


def test_collect_kb_artifact_gc_report_does_not_mark_fresh_reingest_objects_dangling(monkeypatch):
    """The min-age guard applies to orphan candidates only.

    Freshly re-ingested images are intentionally too new to delete as orphans,
    but they still exist and must not be reported as dangling references.
    """
    now_ts = 1_000_000.0
    fake_lock = _FakeLock("placeholder")

    class FreshDocStore:
        def search(self, fields, highlights, condition, sort, order, offset, limit, index_name, kb_ids):
            return ["text-1"] if index_name == "text-index" and offset == 0 else []

        def get_fields(self, res, fields):
            return {"text-1": {"doc_id": "doc-fresh", "img_id": "kb1-fresh.jpg"}}

        def get_doc_ids(self, res):
            return list(res)

        def index_exist_strict(self, index_name, kb_id):
            return False

        def index_exist(self, index_name, kb_id):
            raise AssertionError("storage GC must probe with index_exist_strict")

    fake_storage_entries = [
        {"bucket": "kb1", "key": "fresh.jpg", "last_modified_ts": now_ts - 60, "size": 11, "etag": "a"},
    ]

    from api.db.services.knowledgebase_service import KnowledgebaseService

    monkeypatch.setattr(gc_module, "RedisDistributedLock", lambda *args, **kwargs: fake_lock)
    monkeypatch.setattr(gc_module.search, "index_name", lambda tenant_id: "text-index")
    # RC-267: the dataset is at vision generation 0.
    monkeypatch.setattr(KnowledgebaseService, "get_vision_generation", classmethod(lambda cls, kb_id: 0))
    monkeypatch.setattr(gc_module.settings, "docStoreConn", FreshDocStore())
    monkeypatch.setattr(
        gc_module.settings,
        "STORAGE_IMPL",
        SimpleNamespace(iter_objects=lambda bucket=None, prefix=None, tenant_id=None: iter(fake_storage_entries)),
    )
    monkeypatch.setattr(gc_module.settings, "DOC_ENGINE_QDRANT", True, raising=False)

    report = gc_module.collect_kb_artifact_gc_report("tenant-1", "kb1", min_age_seconds=3600, now_ts=now_ts)

    assert report["stored_candidates"]["count"] == 0
    assert report["stored_candidates"]["too_new_count"] == 1
    assert report["dangling"]["count"] == 0
    assert report["dangling"]["by_doc"]["all_doc_ids"] == []


def test_apply_kb_artifact_gc_cleanup_dry_run_does_not_delete(monkeypatch):
    """Dry-run mode (default) must enumerate orphans without invoking
    `STORAGE_IMPL.rm`. The lock must still be acquired and released."""
    now_ts = 1_000_000.0
    fake_lock = _FakeLock("placeholder")
    fake_storage_entries = [
        {"bucket": "kb1", "key": "ref.jpg", "last_modified_ts": now_ts - 9_000_000, "size": 11, "etag": "a"},
        {"bucket": "kb1", "key": "vision.jpg", "last_modified_ts": now_ts - 9_000_000, "size": 12, "etag": "b"},
        {"bucket": "kb1", "key": "orphan-1.jpg", "last_modified_ts": now_ts - 9_000_000, "size": 13, "etag": "c"},
        {"bucket": "kb1", "key": "orphan-2.jpg", "last_modified_ts": now_ts - 9_000_000, "size": 14, "etag": "d"},
    ]
    rm_calls = []

    monkeypatch.setattr(gc_module, "RedisDistributedLock", lambda *args, **kwargs: fake_lock)
    monkeypatch.setattr(gc_module.search, "index_name", lambda tenant_id: "text-index")
    monkeypatch.setattr(gc_module, "_vision_collection_names", lambda tenant_id, kb_id: ["vision-index"])
    monkeypatch.setattr(gc_module.settings, "docStoreConn", _FakeDocStore())
    monkeypatch.setattr(
        gc_module.settings,
        "STORAGE_IMPL",
        SimpleNamespace(
            iter_objects=lambda bucket=None, prefix=None, tenant_id=None: iter(fake_storage_entries),
            rm=lambda bucket, key: rm_calls.append((bucket, key)),
        ),
    )
    monkeypatch.setattr(gc_module.settings, "DOC_ENGINE_QDRANT", True, raising=False)

    summary = gc_module.apply_kb_artifact_gc_cleanup(
        "tenant-1", "kb1", min_age_seconds=3600, dry_run=True, now_ts=now_ts,
    )

    assert summary["mode"] == "dry-run"
    assert summary["orphans"]["count"] == 2  # orphan-1.jpg + orphan-2.jpg
    assert summary["deleted"]["count"] == 0
    assert rm_calls == []
    assert fake_lock.acquired is True
    assert fake_lock.released is True


def test_apply_kb_artifact_gc_cleanup_apply_mode_deletes_orphans(monkeypatch):
    """Apply mode must call `STORAGE_IMPL.rm(bucket, key)` once per orphan
    and record each deletion in the `deleted` summary."""
    now_ts = 1_000_000.0
    fake_lock = _FakeLock("placeholder")
    fake_storage_entries = [
        {"bucket": "kb1", "key": "ref.jpg", "last_modified_ts": now_ts - 9_000_000, "size": 11, "etag": "a"},
        {"bucket": "kb1", "key": "vision.jpg", "last_modified_ts": now_ts - 9_000_000, "size": 12, "etag": "b"},
        {"bucket": "kb1", "key": "orphan-1.jpg", "last_modified_ts": now_ts - 9_000_000, "size": 13, "etag": "c"},
        {"bucket": "kb1", "key": "orphan-2.jpg", "last_modified_ts": now_ts - 9_000_000, "size": 14, "etag": "d"},
    ]
    rm_calls = []

    monkeypatch.setattr(gc_module, "RedisDistributedLock", lambda *args, **kwargs: fake_lock)
    monkeypatch.setattr(gc_module.search, "index_name", lambda tenant_id: "text-index")
    monkeypatch.setattr(gc_module, "_vision_collection_names", lambda tenant_id, kb_id: ["vision-index"])
    monkeypatch.setattr(gc_module.settings, "docStoreConn", _FakeDocStore())
    monkeypatch.setattr(
        gc_module.settings,
        "STORAGE_IMPL",
        SimpleNamespace(
            iter_objects=lambda bucket=None, prefix=None, tenant_id=None: iter(fake_storage_entries),
            rm=lambda bucket, key: rm_calls.append((bucket, key)),
        ),
    )
    monkeypatch.setattr(gc_module.settings, "DOC_ENGINE_QDRANT", True, raising=False)

    summary = gc_module.apply_kb_artifact_gc_cleanup(
        "tenant-1", "kb1", min_age_seconds=3600, dry_run=False, now_ts=now_ts,
    )

    assert summary["mode"] == "apply"
    assert summary["deleted"]["count"] == 2
    assert sorted(rm_calls) == [("kb1", "orphan-1.jpg"), ("kb1", "orphan-2.jpg")]
    assert summary["failed"]["count"] == 0


def test_apply_kb_artifact_gc_cleanup_records_storage_rm_failures(monkeypatch):
    """Per-object `rm` failures must not abort the sweep — log and record
    each, continue with the remaining orphans, summarise both deleted and
    failed counts."""
    now_ts = 1_000_000.0
    fake_lock = _FakeLock("placeholder")
    fake_storage_entries = [
        {"bucket": "kb1", "key": "ref.jpg", "last_modified_ts": now_ts - 9_000_000, "size": 11, "etag": "a"},
        {"bucket": "kb1", "key": "vision.jpg", "last_modified_ts": now_ts - 9_000_000, "size": 12, "etag": "b"},
        {"bucket": "kb1", "key": "orphan-good.jpg", "last_modified_ts": now_ts - 9_000_000, "size": 13, "etag": "c"},
        {"bucket": "kb1", "key": "orphan-bad.jpg", "last_modified_ts": now_ts - 9_000_000, "size": 14, "etag": "d"},
    ]

    def _flaky_rm(bucket, key):
        if key == "orphan-bad.jpg":
            raise RuntimeError("simulated MinIO failure")
        # success path: no-op

    monkeypatch.setattr(gc_module, "RedisDistributedLock", lambda *args, **kwargs: fake_lock)
    monkeypatch.setattr(gc_module.search, "index_name", lambda tenant_id: "text-index")
    monkeypatch.setattr(gc_module, "_vision_collection_names", lambda tenant_id, kb_id: ["vision-index"])
    monkeypatch.setattr(gc_module.settings, "docStoreConn", _FakeDocStore())
    monkeypatch.setattr(
        gc_module.settings,
        "STORAGE_IMPL",
        SimpleNamespace(
            iter_objects=lambda bucket=None, prefix=None, tenant_id=None: iter(fake_storage_entries),
            rm=_flaky_rm,
        ),
    )
    monkeypatch.setattr(gc_module.settings, "DOC_ENGINE_QDRANT", True, raising=False)

    summary = gc_module.apply_kb_artifact_gc_cleanup(
        "tenant-1", "kb1", min_age_seconds=3600, dry_run=False, now_ts=now_ts,
    )

    assert summary["mode"] == "apply"
    assert summary["deleted"]["count"] == 1
    assert summary["deleted"]["sample"] == [{"bucket": "kb1", "key": "orphan-good.jpg"}]
    assert summary["failed"]["count"] == 1
    assert summary["failed"]["sample"][0]["bucket"] == "kb1"
    assert summary["failed"]["sample"][0]["key"] == "orphan-bad.jpg"
    assert "simulated MinIO failure" in summary["failed"]["sample"][0]["error"]


def test_collect_kb_artifact_gc_report_raises_when_lock_is_busy(monkeypatch):
    monkeypatch.setattr(gc_module, "RedisDistributedLock", _BusyLock)

    try:
        gc_module.collect_kb_artifact_gc_report("tenant-1", "kb1")
    except RuntimeError as exc:
        assert "lock busy" in str(exc)
    else:
        raise AssertionError("Expected lock busy RuntimeError")


class _PagedDocStore:
    """Serves `pages` (a list of hit-id lists) by offset; `fields_by_id` maps a hit to its fields (a hit missing from
    it carries none of the requested fields, as Qdrant `get_fields` drops it)."""

    def __init__(self, pages, fields_by_id):
        self.pages = pages
        self.fields_by_id = fields_by_id
        self.offsets = []

    def search(self, fields, highlights, condition, sort, order, offset, limit, index_name, kb_ids):
        self.offsets.append(offset)
        page = offset // limit
        return list(self.pages[page]) if page < len(self.pages) else []

    def get_doc_ids(self, res):
        return list(res)

    def get_fields(self, res, fields):
        return {hit: self.fields_by_id[hit] for hit in res if hit in self.fields_by_id}


def _row_fields(hit):
    return {"doc_id": f"doc-{hit}", "img_id": f"kb1-{hit}.jpg"}


def test_page_img_ids_raises_at_the_page_cap_inv318(monkeypatch):
    """Invariant 318 (C3-F5 U6, F30): a scan past the cap raises instead of returning a partial list."""
    pages = [[f"row-{n}"] for n in range(4)]
    store = _PagedDocStore(pages, {hit: _row_fields(hit) for page in pages for hit in page})
    monkeypatch.setattr(gc_module.settings, "docStoreConn", store)
    monkeypatch.setattr(gc_module, "ARTIFACT_GC_MAX_PAGES", 3)

    with pytest.raises(RuntimeError, match="more than 3 pages"):
        gc_module._page_img_ids("text-index", "kb1", {"kb_id": "kb1"}, tenant_id="tenant-1")


def test_page_img_ids_exactly_at_the_page_cap_completes_inv318(monkeypatch):
    """Exactly ARTIFACT_GC_MAX_PAGES full pages, then an empty page: complete, no false abort."""
    pages = [[f"row-{n}"] for n in range(3)]
    store = _PagedDocStore(pages, {hit: _row_fields(hit) for page in pages for hit in page})
    monkeypatch.setattr(gc_module.settings, "docStoreConn", store)
    monkeypatch.setattr(gc_module, "ARTIFACT_GC_MAX_PAGES", 3)

    pairs = gc_module._page_img_ids("text-index", "kb1", {"kb_id": "kb1"}, tenant_id="tenant-1")

    assert pairs == [("doc-row-0", "kb1-row-0.jpg"), ("doc-row-1", "kb1-row-1.jpg"), ("doc-row-2", "kb1-row-2.jpg")]


def test_page_img_ids_reads_past_a_page_of_field_less_hits_inv318(monkeypatch):
    """A full page of hits that carry no doc_id or image (graph rows) is not the end of the scan."""
    store = _PagedDocStore([["entity-1", "relation-1"], ["chunk-1"]], {"chunk-1": _row_fields("chunk-1")})
    monkeypatch.setattr(gc_module.settings, "docStoreConn", store)
    monkeypatch.setattr(gc_module, "ARTIFACT_GC_PAGE_SIZE", 2)

    pairs = gc_module._page_img_ids("text-index", "kb1", {"kb_id": "kb1"}, tenant_id="tenant-1")

    assert pairs == [("doc-chunk-1", "kb1-chunk-1.jpg")]
    assert store.offsets == [0, 2, 4]


def _apply_env(monkeypatch, doc_store):
    """Wire an apply run over `doc_store`; returns (rm_calls, lock). Storage holds one old unreferenced object."""
    now_ts = 1_000_000.0
    lock = _FakeLock("placeholder")
    rm_calls = []
    entries = [{"bucket": "kb1", "key": "vision.jpg", "last_modified_ts": now_ts - 9_000_000, "size": 1, "etag": "a"}]
    monkeypatch.setattr(gc_module, "RedisDistributedLock", lambda *args, **kwargs: lock)
    monkeypatch.setattr(gc_module.search, "index_name", lambda tenant_id: "text-index")
    monkeypatch.setattr(gc_module, "_vision_collection_names", lambda tenant_id, kb_id: ["vision-index", "legacy-index"])
    monkeypatch.setattr(gc_module.settings, "docStoreConn", doc_store)
    monkeypatch.setattr(
        gc_module.settings,
        "STORAGE_IMPL",
        SimpleNamespace(
            iter_objects=lambda bucket=None, prefix=None, tenant_id=None: iter(entries),
            rm=lambda bucket, key: rm_calls.append((bucket, key)),
        ),
    )
    monkeypatch.setattr(gc_module.settings, "DOC_ENGINE_QDRANT", True, raising=False)
    return rm_calls, lock, now_ts


def test_apply_deletes_nothing_when_the_vision_probe_raises_inv318(monkeypatch):
    class ProbeDown(_FakeDocStore):
        def index_exist_strict(self, index_name, kb_id):
            raise ConnectionError("qdrant down")

    rm_calls, lock, now_ts = _apply_env(monkeypatch, ProbeDown())

    with pytest.raises(ConnectionError, match="qdrant down"):
        gc_module.apply_kb_artifact_gc_cleanup("tenant-1", "kb1", min_age_seconds=3600, dry_run=False, now_ts=now_ts)

    assert rm_calls == []
    assert lock.released


def test_apply_deletes_nothing_when_the_vision_scan_raises_inv318(monkeypatch):
    """The swallow edit: the probe passes and the scan itself raises; restoring the `except` fails this cell."""
    class ScanDown(_FakeDocStore):
        def search(self, fields, highlights, condition, sort, order, offset, limit, index_name, kb_ids):
            if index_name == "vision-index":
                raise ConnectionError("vision scroll failed")
            return super().search(fields, highlights, condition, sort, order, offset, limit, index_name, kb_ids)

    rm_calls, lock, now_ts = _apply_env(monkeypatch, ScanDown())

    with pytest.raises(ConnectionError, match="vision scroll failed"):
        gc_module.apply_kb_artifact_gc_cleanup("tenant-1", "kb1", min_age_seconds=3600, dry_run=False, now_ts=now_ts)

    assert rm_calls == []
    assert lock.released


def test_report_raises_when_the_vision_scan_raises_inv318(monkeypatch):
    """Report mode aborts too (advisor-ruled, R2-6a): a partial list overstates orphans and understates dangling refs."""
    class ScanDown(_FakeDocStore):
        def search(self, fields, highlights, condition, sort, order, offset, limit, index_name, kb_ids):
            if index_name == "vision-index":
                raise ConnectionError("vision scroll failed")
            return super().search(fields, highlights, condition, sort, order, offset, limit, index_name, kb_ids)

    _rm_calls, lock, now_ts = _apply_env(monkeypatch, ScanDown())

    with pytest.raises(ConnectionError, match="vision scroll failed"):
        gc_module.collect_kb_artifact_gc_report("tenant-1", "kb1", min_age_seconds=3600, now_ts=now_ts)

    assert lock.released


def test_apply_deletes_nothing_at_the_page_cap_inv318(monkeypatch):
    class EndlessVision(_FakeDocStore):
        def search(self, fields, highlights, condition, sort, order, offset, limit, index_name, kb_ids):
            if index_name == "vision-index":
                return ["vision-1"]
            return super().search(fields, highlights, condition, sort, order, offset, limit, index_name, kb_ids)

    rm_calls, lock, now_ts = _apply_env(monkeypatch, EndlessVision())
    monkeypatch.setattr(gc_module, "ARTIFACT_GC_MAX_PAGES", 2)

    with pytest.raises(RuntimeError, match="more than 2 pages"):
        gc_module.apply_kb_artifact_gc_cleanup("tenant-1", "kb1", min_age_seconds=3600, dry_run=False, now_ts=now_ts)

    assert rm_calls == []
    assert lock.released


def test_apply_keeps_an_object_referenced_by_the_present_vision_collection_inv318(monkeypatch):
    """Probe True → scanned (its image is kept); probe False (legacy) → skipped with success, never searched."""
    class Recording(_FakeDocStore):
        def __init__(self):
            self.searched = []

        def search(self, fields, highlights, condition, sort, order, offset, limit, index_name, kb_ids):
            self.searched.append(index_name)
            return super().search(fields, highlights, condition, sort, order, offset, limit, index_name, kb_ids)

    store = Recording()
    rm_calls, lock, now_ts = _apply_env(monkeypatch, store)

    summary = gc_module.apply_kb_artifact_gc_cleanup(
        "tenant-1", "kb1", min_age_seconds=3600, dry_run=False, now_ts=now_ts,
    )

    assert "vision-index" in store.searched
    assert "legacy-index" not in store.searched
    assert rm_calls == []
    assert summary["orphans"]["count"] == 0
    assert lock.released


def test_page_img_ids_retains_canonical_and_display_companions(monkeypatch):
    class OnePageDocStore:
        def search(self, fields, highlights, condition, sort, order, offset, limit, index_name, kb_ids):
            return ["row"] if offset == 0 else []

        def get_doc_ids(self, res):
            return list(res)

        def get_fields(self, res, fields):
            if not res:
                return {}
            return {"row": {"doc_id": "doc-1", "img_id": "kb1-canonical.jpg", "display_img_id": "kb1-display.jpg"}}

    monkeypatch.setattr(gc_module.settings, "docStoreConn", OnePageDocStore())

    assert gc_module._page_img_ids("text-index", "kb1", {"kb_id": "kb1"}, tenant_id="tenant-1") == [
        ("doc-1", "kb1-canonical.jpg"),
        ("doc-1", "kb1-display.jpg"),
    ]
