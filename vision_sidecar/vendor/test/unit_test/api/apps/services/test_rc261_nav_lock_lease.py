"""RC-261: every holder of the dataset navigation lock renews its 30 s lease, and a lost lease stops it.

Holders (the one lock ``_nav_lock_key(kb)``): ``delete_nav_node`` (dataset service), ``upsert_dataset_nav_doc``
and ``remove_dataset_nav_doc`` (rag/advanced_rag/knowlege_compile/dataset_nav.py). None renewed, so a subtree
delete or a placement (chat + embedding calls under the lock) longer than the lease let a second holder in.
Record: docs/develop/audits/prodbug_round4_20261025/rc261_nav_lock_lease_20261128.md.

Cells (holder x renewal answer):
  N1 delete_nav_node x renewals succeed over a long delete -> renewed, deleted, released once
  N2 delete_nav_node x a renewal fails mid-delete          -> refused with the loss named, no cluster delete, released
  N3 delete_nav_node x a delete shorter than an interval   -> the entry proof only, the result as before
  N4 delete_nav_node x the entry proof fails               -> refused before the first read, released
  H1 upsert          x renewals succeed over a slow model  -> renewed, rows written, released
  H2 upsert          x a renewal fails during the model    -> nothing written after, no exception, released
  H3 remove          x a renewal fails                     -> stopped, no exception, released
"""

import asyncio
import importlib.util
from pathlib import Path
from unittest.mock import MagicMock

import pytest

import rag.utils.lock_lease  # noqa: F401  (the real module, before the service loader stubs common.misc_utils)

_HERE = Path(__file__).resolve().parent
_SPEC = importlib.util.spec_from_file_location("_rc261_nav_loader", _HERE / "test_dataset_api_service_nav.py")
_NAV = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_NAV)

_LEASE_S = 0.06  # the lease renews every max(0.05, timeout / 3) seconds
_STEP_S = 0.07


class _Lock:
    """Stands in for RedisDistributedLock: scripted renewals (then True), counted releases."""

    instances: list = []
    script: list = []

    def __init__(self, lock_key, timeout=None, blocking_timeout=None, **_):
        self.lock_key, self.timeout = lock_key, timeout
        self.renewals = self.releases = 0
        type(self).instances.append(self)

    async def spin_acquire(self):
        return None

    def renew(self):
        self.renewals += 1
        return type(self).script.pop(0) if type(self).script else True

    def release(self):
        self.releases += 1


@pytest.fixture
def lock():
    _Lock.instances, _Lock.script = [], []
    return _Lock


_ROWS = {
    "c1": {"id": "c1", "name": "target", "type_kwd": "nav_cluster", "parent_kwd": "root"},
    "d1": {"id": "d1", "name": "doc one", "type_kwd": "nav_doc", "parent_kwd": "target", "doc_id": "doc-1"},
    "d2": {"id": "d2", "name": "doc two", "type_kwd": "nav_doc", "parent_kwd": "target", "doc_id": "doc-2"},
    "d3": {"id": "d3", "name": "doc three", "type_kwd": "nav_doc", "parent_kwd": "target", "doc_id": "doc-3"},
}


def _service(monkeypatch, lock, step_seconds):
    module, _kb_service, doc_store = _NAV._load_nav_module(monkeypatch, field_map=_ROWS)
    doc_store.delete = MagicMock(return_value=1)
    removed = []

    async def remove_locked(tenant_id, kb_id, doc_id):
        await asyncio.sleep(step_seconds)
        removed.append(doc_id)

    _NAV._stub(monkeypatch, "rag.advanced_rag.knowlege_compile.dataset_nav", _LOCK_BLOCKING_TIMEOUT_S=5,
               _LOCK_TIMEOUT_S=_LEASE_S, _nav_lock_key=lambda kb_id: f"nav:{kb_id}", _remove_dataset_nav_doc_locked=remove_locked)
    _NAV._stub(monkeypatch, "rag.utils.redis_conn", RedisDistributedLock=lock)
    return module, doc_store, removed


@pytest.mark.asyncio
async def test_n1_a_long_delete_renews_the_lease(monkeypatch, lock):
    module, doc_store, removed = _service(monkeypatch, lock, _STEP_S)
    ok, payload = await module.delete_nav_node("kb-1", "tenant-1", "target")
    assert (ok, payload) == (True, {"deleted": 4}) and removed == ["doc-1", "doc-2", "doc-3"]
    (held,) = lock.instances
    assert held.renewals >= 2 and held.releases == 1
    assert doc_store.delete.call_count == 1


@pytest.mark.asyncio
async def test_n2_a_lost_lease_stops_the_delete(monkeypatch, lock):
    module, doc_store, removed = _service(monkeypatch, lock, _STEP_S)
    lock.script = [True, False]  # the entry proof succeeds; the first interval's renewal fails
    ok, message = await module.delete_nav_node("kb-1", "tenant-1", "target")
    assert ok is False and "lock was lost" in message and "may be incomplete" in message
    assert len(removed) < 3, "the delete stopped at the step it was in"
    assert doc_store.delete.call_count == 0, "the clusters were not deleted without the lock"
    (held,) = lock.instances
    assert held.releases == 1
    assert asyncio.current_task().cancelling() == 0


@pytest.mark.asyncio
async def test_n3_a_short_delete_is_unchanged(monkeypatch, lock):
    module, doc_store, removed = _service(monkeypatch, lock, 0)
    ok, payload = await module.delete_nav_node("kb-1", "tenant-1", "target")
    assert (ok, payload) == (True, {"deleted": 4}) and len(removed) == 3
    (held,) = lock.instances
    assert held.renewals == 1 and held.releases == 1, "only the entry proof"


@pytest.mark.asyncio
async def test_n4_a_lock_lost_before_the_delete_starts_refuses_it(monkeypatch, lock):
    module, doc_store, removed = _service(monkeypatch, lock, 0)
    lock.script = [False]
    ok, message = await module.delete_nav_node("kb-1", "tenant-1", "target")
    assert ok is False and "lock was lost" in message
    assert removed == [] and doc_store.search.call_count == 0 and doc_store.delete.call_count == 0
    (held,) = lock.instances
    assert held.releases == 1


def _nav(monkeypatch, lock):
    from rag.advanced_rag.knowlege_compile import dataset_nav

    written = []

    async def no_row(*_a, **_k):
        return None

    async def slow_summary(chat_mdl, summaries):
        await asyncio.sleep(_STEP_S * 3)
        return "Title", "Description"

    async def upsert(tenant_id, kb_id, row):
        written.append(row.get("type_kwd"))

    monkeypatch.setattr(dataset_nav, "RedisDistributedLock", lock)
    monkeypatch.setattr(dataset_nav, "_LOCK_TIMEOUT_S", _LEASE_S)
    monkeypatch.setattr(dataset_nav, "_store_get", no_row)
    monkeypatch.setattr(dataset_nav, "_llm_create_summary", slow_summary)
    monkeypatch.setattr(dataset_nav, "_store_upsert", upsert)
    return dataset_nav, written


@pytest.mark.asyncio
async def test_h1_a_slow_placement_renews_the_lease(monkeypatch, lock):
    dataset_nav, written = _nav(monkeypatch, lock)
    await dataset_nav.upsert_dataset_nav_doc("tenant-1", "kb-1", "doc-1", "a summary")
    assert written == ["nav_cluster", "nav_doc"]
    (held,) = lock.instances
    assert held.renewals >= 2 and held.releases == 1


@pytest.mark.asyncio
async def test_h2_a_lost_lease_stops_the_placement(monkeypatch, lock, caplog):
    dataset_nav, written = _nav(monkeypatch, lock)
    lock.script = [True, False]  # the entry proof succeeds; the first interval's renewal fails
    assert await dataset_nav.upsert_dataset_nav_doc("tenant-1", "kb-1", "doc-1", "a summary") is None
    assert written == [], "nothing is written without the lock"
    (held,) = lock.instances
    assert held.releases == 1
    assert "lost ownership of the navigation tree lock of dataset kb-1" in caplog.text
    assert asyncio.current_task().cancelling() == 0


@pytest.mark.asyncio
async def test_h3_a_lost_lease_stops_the_removal(monkeypatch, lock, caplog):
    dataset_nav, _ = _nav(monkeypatch, lock)
    finished = []

    async def slow_remove(tenant_id, kb_id, doc_id):
        await asyncio.sleep(_STEP_S * 3)
        finished.append(doc_id)

    monkeypatch.setattr(dataset_nav, "_remove_dataset_nav_doc_locked", slow_remove)
    lock.script = [True, False]  # the entry proof succeeds; the first interval's renewal fails
    assert await dataset_nav.remove_dataset_nav_doc("tenant-1", "kb-1", "doc-1") is None
    assert finished == []
    (held,) = lock.instances
    assert held.releases == 1 and "lost ownership" in caplog.text
