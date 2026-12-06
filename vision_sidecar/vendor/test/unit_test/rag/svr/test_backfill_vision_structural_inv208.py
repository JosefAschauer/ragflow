"""Invariant 208 backfill B2 (``scripts/backfill_vision_structural.py``): the writer's region-scope points, re-made.

Shape table: RC-28 design §16.14. The oracle is the writer itself: ``build_vision_points`` ingests a real (reportlab)
PDF into an in-memory Qdrant with the production vector set (dense, late multivector, global, sparse); a structural
point is then aged to its pre-208 form (no ``vision_crop_v``). B2 must plan, write, roll back, resume and purge
against that store exactly as the design says, with the writer's own units.
"""

import asyncio
import hashlib
import importlib.util
import json
import types
from io import BytesIO
from pathlib import Path

import numpy as np
import pytest
from PIL import Image
from qdrant_client import QdrantClient, models

from . import test_task_executor  # noqa: F401  (stubs the optional runtimes task_executor imports)
from .test_vision_frame_writer_inv208 import _BLOCK, _pdf, _render_in_process
from common.constants import TaskStatus
from rag.svr import task_executor
from rag.svr.task_executor_refactor import artifact_enrichment
from rag.utils import pdf_render_isolated, vision_provenance
from rag.utils.qdrant_conn import QdrantConnection
from rag.utils.sparse_vector import SPARSE_VECTOR_FIELD
from rag.utils.vision_frame import VISION_CROP_VERSION_FIELD

_PATH = Path(__file__).resolve().parents[4] / "scripts" / "backfill_vision_structural.py"
_SPEC = importlib.util.spec_from_file_location("backfill_vision_structural", _PATH)
b2 = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(b2)

_COL = "ragflow_tenant_kb_vision"
_TEXT = "ragflow_tenant"
_SID = QdrantConnection._to_qdrant_point_id


def _struct_id(page=1, chunk="parent", block="fig"):
    import xxhash

    return xxhash.xxh64(f"vision::doc::block::{chunk}::{block}::{page}".encode()).hexdigest()


class _Storage:
    def __init__(self):
        self.objects = {}
        self.stuck = set()   # objects whose removal silently fails, as MinIO's rm swallows errors
        self.broken = set()  # objects whose existence check fails with a storage error

    def obj_missing(self, bucket, filename, tenant_id=None):
        if f"{bucket}-{filename}" in self.broken:
            raise RuntimeError("AccessDenied")
        return f"{bucket}-{filename}" not in self.objects

    def put(self, bucket, name, binary, tenant_id=None):
        self.objects[f"{bucket}-{name}"] = binary

    def get(self, bucket, fnm, tenant_id=None):
        return self.objects.get(f"{bucket}-{fnm}")

    def rm(self, bucket, fnm, tenant_id=None):
        if f"{bucket}-{fnm}" not in self.stuck:
            self.objects.pop(f"{bucket}-{fnm}", None)

    def obj_exist(self, bucket, filename, tenant_id=None):
        return f"{bucket}-{filename}" in self.objects


class _Conn:
    """The QdrantConnection methods B2 uses, over an in-memory Qdrant with the production vector names."""

    _to_qdrant_point_id = staticmethod(QdrantConnection._to_qdrant_point_id)

    def __init__(self):
        self.client = QdrantClient(":memory:")
        multi = models.MultiVectorConfig(comparator=models.MultiVectorComparator.MAX_SIM)
        self.client.create_collection(
            _COL,
            vectors_config={"vision_dense": models.VectorParams(size=2, distance=models.Distance.COSINE),
                            "vision_global": models.VectorParams(size=2, distance=models.Distance.COSINE),
                            "vision_late": models.VectorParams(size=2, distance=models.Distance.COSINE,
                                                               multivector_config=multi)},
            sparse_vectors_config={"sparse": models.SparseVectorParams()})
        self.client.create_collection(_TEXT, vectors_config={})
        self.fail_delete = None
        self.die_after_insert = False
        self.max_rows = None
        self.inserts = []

    def _make_point(self, collection, row, kb_id):
        """As QdrantConnection._make_point for a vision row: kb_id and availability set, vectors moved out."""
        payload = dict(row, kb_id=kb_id or row.get("kb_id"))
        payload.setdefault("available_int", 1)
        vector = {name: payload.pop(field) for field, name in b2._VECTOR_NAMES.items() if field in payload}
        sparse = payload.pop(SPARSE_VECTOR_FIELD, None)
        if sparse:
            vector["sparse"] = models.SparseVector(indices=sparse["indices"], values=sparse["values"])
        return payload["id"], None, models.PointStruct(id=_SID(payload["id"]), vector=vector, payload=payload)

    def insert(self, rows, collection, kb_id=None):
        self.inserts.append(len(rows))
        if self.max_rows and len(rows) > self.max_rows:
            # As QdrantConnection.insert on a 400: the store's error, nothing written.
            return ["Unexpected Response: 400 (Bad Request) JSON payload is larger than allowed"]
        self.client.upsert(collection, points=[self._make_point(collection, row, kb_id)[2] for row in rows], wait=True)
        if self.die_after_insert:
            raise KeyboardInterrupt("process killed after the write landed")
        return []

    def delete(self, condition, collection, kb_id):
        if self.fail_delete:
            raise self.fail_delete
        self.client.delete(collection, points_selector=[_SID(i) for i in condition["id"]], wait=True)

    def set_payload_fields(self, collection, kb_id, point_id, fields, expect_doc_id):
        self.client.set_payload(collection, payload=fields, points=[_SID(point_id)], wait=True)
        return {}

    def collection_has_vision_global(self, collection):
        # As QdrantConnection.collection_has_vision_global (RC-247): the schema, read on every call.
        return "vision_global" in self.client.get_collection(collection).config.params.vectors

    def retrieve_vision_vectors(self, ids, collection):
        records = self.client.retrieve(collection, ids=[_SID(i) for i in ids], with_payload=True, with_vectors=["vision_late"])
        return {r.payload["id"]: {"vision_late": r.vector["vision_late"]} for r in records if "vision_late" in r.vector}

    def payload(self, pid):
        records = self.client.retrieve(_COL, ids=[_SID(pid)], with_payload=True)
        return records[0].payload if records else None

    def state(self):
        """Every vision point's stored state (payload and every vector), keyed by id."""
        points, _ = self.client.scroll(_COL, limit=1000, with_payload=True, with_vectors=True)
        return {p.payload["id"]: b2.point_state(p.payload, p.vector) for p in points}


class _Lock:
    def __init__(self, *, free=True, lease=10**6):
        self.free, self.lease = free, lease

    def acquire(self):
        return self.free

    def renew(self):
        self.lease -= 1
        return self.lease >= 0

    def release(self):
        pass


def _model():
    return types.SimpleNamespace(
        pool_multivector_toolkit=lambda vector, **_: np.mean(np.asarray(vector), axis=0),
        pool_multivector_rows=lambda concat, max_rows: np.asarray(concat)[:max_rows],
        # list[float], as the production model returns (the writer's insert batches size points as JSON)
        pool_multivector=lambda vector: np.max(np.asarray(vector), axis=0).tolist(),
    )


_SPARSE = types.SimpleNamespace(encode=lambda texts: ([{"indices": [1, 7], "values": [0.5, 0.25]} for _ in texts], 0))


@pytest.fixture
def env(monkeypatch):
    storage, conn = _Storage(), _Conn()

    async def execute(fn, *args, **kwargs):
        return fn(*args, **kwargs)

    async def encode(_model, images, **_kwargs):
        # The late depends on the pixels, so a re-cut crop gets other vectors than the old one.
        return [np.array([[float(i.size[0]), float(i.size[1])], [float(i.size[1]), 1.0]]) for i in images]

    async def store_image(payload, put, identifier, kb):
        buf = BytesIO()
        payload.pop("image").convert("RGB").save(buf, format="PNG")
        put(kb, identifier, buf.getvalue())
        payload["img_id"] = f"{kb}-{identifier}"

    def page_count(_name, binary):
        from pypdf import PdfReader

        return len(PdfReader(BytesIO(binary)).pages)

    import deepdoc.parser

    monkeypatch.setattr(task_executor, "thread_pool_exec", execute)
    monkeypatch.setattr(pdf_render_isolated, "render_pdf_pages_isolated",
                        lambda binary, from_page, to_page, dpi, **kw: _render_in_process(binary, from_page, to_page, dpi, **kw))
    monkeypatch.setattr(vision_provenance, "inspect_pdf_regions", lambda *_: {})
    monkeypatch.setattr(task_executor, "_encode_visual_batch_resilient", encode)
    monkeypatch.setattr(task_executor, "image2id", store_image)
    monkeypatch.setattr(task_executor, "is_toolkit_available", lambda: True)
    monkeypatch.setattr(task_executor, "pool_multivector_tokens", lambda vector, _pool: vector)
    monkeypatch.setattr(task_executor.settings, "STORAGE_IMPL", storage)
    monkeypatch.setattr(task_executor.settings, "docStoreConn", conn)
    monkeypatch.setattr(deepdoc.parser.PdfParser, "total_page_number", staticmethod(page_count), raising=False)
    from api.db.services.knowledgebase_service import KnowledgebaseService

    state = types.SimpleNamespace(storage=storage, conn=conn, sources={}, generation=0)
    # RC-267: apply re-reads the dataset's generation strictly; a test bumps it through env.generation.
    monkeypatch.setattr(KnowledgebaseService, "get_vision_generation", classmethod(lambda cls, kb: state.generation))
    return state


def _doc(*, run=TaskStatus.DONE.value, status="1"):
    doc = types.SimpleNamespace(id="doc", kb_id="kb", type="pdf", parser_id="naive", name="source.pdf", run=run,
                                status=status, parser_config={"layout_recognize": "DeepDOC", "vision_search_stages": 3})
    kb = types.SimpleNamespace(tenant_id="tenant", parser_config={}, language="English", vision_generation=0)  # RC-267
    return doc, kb


def _chunks(*, region=False):
    chunks = [{"id": "parent", "doc_id": "doc", "content_with_weight": "Body text", "page_num_int": [1],
               "position_int": [list(_BLOCK)],
               "source_blocks_json": json.dumps([{"id": "fig", "layout": "figure", "text": "Figure OCR",
                                                  "positions": [list(_BLOCK)]}])}]
    if region:
        chunks.append({"id": "reg", "doc_id": "doc", "content_with_weight": "Region", "page_num_int": [1],
                       "position_int": [[1, 320, 500, 400, 500]], "doc_type_kwd": "figure", "img_id": "kb-regcrop",
                       "artifact_label": "Figure 2"})
    return chunks


def _ingest(env, monkeypatch, binary, *, chunks=None, age=True, run=TaskStatus.DONE.value, status="1"):
    """The writer's points for ``binary`` in the store, the structural one aged to its pre-208 form."""
    chunks = chunks or _chunks()
    if any(c.get("img_id") for c in chunks):
        buf = BytesIO()
        Image.new("RGB", (80, 40), "black").save(buf, format="PNG")
        env.storage.objects["kb-regcrop"] = buf.getvalue()
    doc, kb = _doc(run=run, status=status)
    env.doc = doc
    monkeypatch.setattr(b2, "document_source", lambda doc_id, storage: (doc, kb, env.sources.get("binary", binary), ""))
    monkeypatch.setattr(b2, "load_document", lambda doc_id: doc)
    task = b2.writer_task(doc, kb)
    points = asyncio.run(task_executor.build_vision_points(dict(task, from_page=0, to_page=12), binary,
                                                           [dict(c) for c in chunks], _model(), _SPARSE))
    env.conn.insert(points, _COL)
    env.conn.client.upsert(_TEXT, points=[models.PointStruct(id=_SID(c["id"]), vector={}, payload=c) for c in chunks])
    if age:
        env.conn.client.delete_payload(_COL, keys=[VISION_CROP_VERSION_FIELD], points=[_SID(_struct_id())], wait=True)
    return points


def _plan(env):
    return b2.plan_document("doc", _COL, conn=env.conn, storage=env.storage, te=task_executor, ae=artifact_enrichment)


def _log_path(tmp_path):
    return str(tmp_path / "b2.jsonl")


def _apply(env, plan, tmp_path, *, lock=None):
    log = b2.JsonlLog(_log_path(tmp_path))
    backup = tmp_path / "backup"
    backup.mkdir(exist_ok=True)
    try:
        return b2.apply_document(plan, conn=env.conn, storage=env.storage, log=log, backup_dir=backup,
                                 runtime=lambda task: (_model(), _SPARSE), te=task_executor, ae=artifact_enrichment,
                                 lock_factory=lambda d, k: lock or _Lock())
    finally:
        log.close()


def _run(env, tmp_path):
    log = b2.JsonlLog(_log_path(tmp_path))
    try:
        return b2.run(env.conn, env.storage, [_COL], te=task_executor, ae=artifact_enrichment, apply=True, docs=[],
                      limit=0, log=log, workers=1, runtime=lambda task: (_model(), _SPARSE),
                      lock_factory=lambda d, k: _Lock())
    finally:
        log.close()


def _rollback(env, tmp_path):
    return b2.rollback(env.conn, _log_path(tmp_path), storage=env.storage, lock_factory=lambda d, k: _Lock())


def _ops(tmp_path) -> list[str]:
    with open(_log_path(tmp_path), encoding="utf-8") as fh:
        return [json.loads(line)["op"] for line in fh]


def _point(pid, rid, **fields):
    return {"id": pid, "doc_id": "doc", "kb_id": "kb", "vision_scope_kwd": "region", "page_num_int": [1],
            "vision_region_chunk_id_kwd": rid, "vision_dense_vec": [1.0, 0.0], "vision_late_vec": [[1.0, 0.0]],
            **fields}


def _group(env, member_region_ids, *, gid="g1", members=("parent",), available=1):
    env.conn.insert([{"id": gid, "doc_id": "doc", "kb_id": "kb", "vision_scope_kwd": "group", "artifact_group_id": gid,
                      "source_chunk_ids_kwd": list(members), "artifact_group_region_ids": member_region_ids,
                      "display_img_id": "kb-g1.display.v3", "available_int": available,
                      "vision_dense_vec": [1.0, 0.0], "vision_late_vec": [[1.0, 0.0]],
                      # As the writer's groups: a sparse vector the pooled write leaves in place.
                      SPARSE_VECTOR_FIELD: {"indices": [3], "values": [0.4]}}], _COL)


# Row 1: a pre-208 structural point on a frame page is re-cut: new object name, the writer's own pixels and vectors.
def test_an_aged_structural_point_is_recut_by_the_writer(env, monkeypatch, tmp_path):
    written = _ingest(env, monkeypatch, _pdf())
    writer_point = next(p for p in written if p["id"] == _struct_id())
    old_object = env.storage.objects[writer_point["img_id"]]
    plan = _plan(env)
    assert (plan["reason"], plan["failures"], plan["recut"], plan["minted"], plan["deleted"]) == ("", [], [_struct_id()], [], {})
    assert plan["verified"] == 0 and plan["groups"] == {}

    assert _apply(env, plan, tmp_path) == "written"
    stored = env.conn.payload(_struct_id())
    assert stored["img_id"] == f"kb-{_struct_id()}.c1" and stored[VISION_CROP_VERSION_FIELD] == 1
    assert env.storage.objects[writer_point["img_id"]] == old_object, "the live object is never overwritten"
    assert env.storage.objects[stored["img_id"]] == old_object, "the writer's own crop, under the new name"
    assert _ops(tmp_path) == ["intent", "prestep", "step", "done"]


# Row 2: an already-marked structural point is verified, not written.
def test_a_marked_structural_point_is_left_alone(env, monkeypatch):
    _ingest(env, monkeypatch, _pdf(), age=False)
    plan = _plan(env)
    assert (plan["recut"], plan["verified"], plan["failures"]) == ([], 1, [])


# Rows 3, 4 and 9: region points are verified on every writer-owned field; a difference or an unloadable crop fails.
@pytest.mark.parametrize("field, value", [("artifact_label", "stale"), ("content_with_weight", "edited"),
                                          ("navigation_kind_kwd", "toc")])
def test_region_points_are_verified_and_failures_are_reported(env, monkeypatch, field, value):
    _ingest(env, monkeypatch, _pdf(), chunks=_chunks(region=True))
    assert _plan(env)["verified"] == 1 and _plan(env)["failures"] == []
    rid = b2.region_id("doc", "reg")
    env.conn.set_payload_fields(_COL, "kb", rid, {field: value}, "doc")
    assert _plan(env)["failures"] == [f"region_differs {rid}: {field}"]
    del env.storage.objects["kb-regcrop"]
    assert "crop_not_loaded reg" in _plan(env)["failures"]


# Rows 5, 6, 7 and 8: every deletion carries the writer rule that excludes it; any other absence is a failure.
def test_deletions_carry_the_writer_rule(env, monkeypatch):
    _ingest(env, monkeypatch, _pdf())
    gone, now_cut, ghost = _struct_id(block="old-7"), b2.region_id("doc", "parent"), b2.region_id("doc", "ghost")
    env.conn.insert([_point(gone, "parent::old-7::1"), _point(now_cut, "parent"), _point(ghost, "ghost")], _COL)
    plan = _plan(env)
    assert plan["deleted"] == {gone: "block_gone", now_cut: "chunk_now_cut"}
    assert plan["failures"] == [f"unexplained_delete {ghost}"]


# Row 5 on a page the writer no longer frames (crop box != media box), and the group that would then fall back.
def test_an_off_frame_cut_is_deleted_and_a_falling_back_group_refuses(env, monkeypatch):
    _ingest(env, monkeypatch, _pdf(), chunks=_chunks(region=True))
    unframed = _pdf(cropbox=(0, 0, 600, 780))
    env.sources["binary"] = unframed
    for pid in env.conn.state():
        env.conn.set_payload_fields(_COL, "kb", pid, {"source_pdf_sha256": hashlib.sha256(unframed).hexdigest()}, "doc")
    plan = _plan(env)
    assert plan["deleted"] == {_struct_id(): "not_cut"} and plan["recut"] == [] and plan["failures"] == []
    # One member loses its only point while the other keeps its own: the writer still falls back.
    _group(env, [_struct_id(), b2.region_id("doc", "reg")], members=("parent", "reg"))
    assert _plan(env)["failures"] == ["group_would_fall_back g1"]


# Row 11b: the writer's other fallbacks: a kept member without a usable late, a group without any member point.
def test_group_fallbacks_mirror_the_writer(env, monkeypatch):
    _ingest(env, monkeypatch, _pdf(), chunks=_chunks(region=True))
    rid = b2.region_id("doc", "reg")
    _group(env, [_struct_id(), rid], members=("parent", "reg"))
    assert _plan(env)["failures"] == []
    env.conn.client.delete_vectors(_COL, vectors=["vision_late"], points=[_SID(rid)], wait=True)
    assert _plan(env)["failures"] == ["group_would_fall_back g1"]
    env.conn.client.delete(_COL, points_selector=[_SID("g1")], wait=True)
    _group(env, [], gid="g2", members=("text-only",))
    assert _plan(env)["failures"] == ["group_would_fall_back g2"]


# Row 12: a stored chunk without page numbers is placed by its positions; with no page anywhere, nothing is guessed.
def test_chunks_without_page_numbers(env, monkeypatch):
    chunks = _chunks(region=True)
    chunks[0]["page_num_int"] = []
    chunks[1]["page_num_int"] = []   # a region chunk: placed by its positions alone
    _ingest(env, monkeypatch, _pdf(), chunks=chunks)
    plan = _plan(env)
    assert (plan["recut"], plan["verified"], plan["failures"]) == ([_struct_id()], 1, [])
    env.conn.client.set_payload(_TEXT, payload={"position_int": [], "source_blocks_json": json.dumps(
        [{"id": "fig", "layout": "figure", "text": "Figure OCR", "positions": []}]), "img_id": "kb-x"},
        points=[_SID("parent")], wait=True)
    assert "chunk_without_page parent" in _plan(env)["failures"]


# Row 10: refusals before any replay.
@pytest.mark.parametrize("change, reason", [
    ("no_digest", "no_source_digest"),
    ("other_digest", "source_changed"),
    ("uncovered", "uncovered_pages ([1])"),
    ("not_done", "not_done"),
])
def test_refusals(env, monkeypatch, change, reason):
    binary = _pdf()
    _ingest(env, monkeypatch, binary, run=TaskStatus.RUNNING.value if change == "not_done" else TaskStatus.DONE.value)
    pages = [pid for pid in env.conn.state() if env.conn.payload(pid).get("vision_scope_kwd") == "page"]
    if change in ("no_digest", "other_digest"):
        for pid in pages:
            env.conn.set_payload_fields(_COL, "kb", pid, {"source_pdf_sha256": "" if change == "no_digest" else "x"}, "doc")
    if change == "uncovered":
        env.conn.client.delete(_COL, points_selector=[_SID(p) for p in pages], wait=True)
        env.conn.insert([{"id": "p2", "doc_id": "doc", "kb_id": "kb", "vision_scope_kwd": "page", "page_num_int": [2],
                          "source_pdf_sha256": hashlib.sha256(binary).hexdigest(), "vision_dense_vec": [1.0, 0.0],
                          "vision_late_vec": [[1.0, 0.0]]}], _COL)
    assert _plan(env)["reason"] == reason


# Rows 11 and 13: a group on a re-cut member gets the writer's pooled vectors and nothing else.
def test_a_group_gets_new_vectors_only(env, monkeypatch, tmp_path):
    _ingest(env, monkeypatch, _pdf())
    _group(env, [_struct_id()], available=0)
    before = env.conn.payload("g1")
    plan = _plan(env)
    assert plan["groups"] == {"g1": [[_struct_id()]]}
    assert _apply(env, plan, tmp_path) == "written"
    record = env.conn.client.retrieve(_COL, ids=[_SID("g1")], with_payload=True, with_vectors=True)[0]
    assert record.payload == before, "membership, display and availability unchanged"
    # One member: pooled to its own row count, the group late is that member's late (RFC §5 F1).
    member_late = np.asarray(env.conn.retrieve_vision_vectors([_struct_id()], _COL)[_struct_id()]["vision_late"])
    assert np.shape(record.vector["vision_late"]) == member_late.shape
    assert np.allclose(record.vector["vision_late"], member_late, atol=1e-6)
    assert _ops(tmp_path) == ["intent", "prestep", "step", "prestep", "step", "step", "done"]


# Row 13: a disabled document's written points are unavailable; a structural display survives the re-cut.
def test_disabled_documents_and_displays(env, monkeypatch, tmp_path):
    _ingest(env, monkeypatch, _pdf(), status="0")
    env.conn.set_payload_fields(_COL, "kb", _struct_id(), {"display_img_id": "kb-caption.v1"}, "doc")
    assert _apply(env, _plan(env), tmp_path) == "written"
    stored = env.conn.payload(_struct_id())
    assert stored["available_int"] == 0 and stored["display_img_id"] == "kb-caption.v1"


# Row 14: the document must not change between the plan and the write, and the lock must be free.
def test_changed_since_scan_and_locked(env, monkeypatch, tmp_path):
    _ingest(env, monkeypatch, _pdf())
    plan = _plan(env)
    assert _apply(env, plan, tmp_path, lock=_Lock(free=False)) == "locked"
    env.conn.client.update_vectors(_COL, points=[models.PointVectors(id=_SID(_struct_id()), vector={"vision_dense": [0.0, 1.0]})])
    assert _apply(env, plan, tmp_path) == "changed_since_scan", "a vector-only change counts too"


# RC-267 (V9, invariant 291): the plan records the generation; apply re-reads it strictly before any write.
def test_rc267_a_generation_bump_since_the_plan_writes_nothing(env, monkeypatch, tmp_path):
    _ingest(env, monkeypatch, _pdf())
    plan = _plan(env)
    assert plan["task"]["vision_generation"] == 0 and plan["recut"]

    def stored():
        (point,) = env.conn.client.retrieve(_COL, ids=[_SID(_struct_id())], with_payload=True, with_vectors=True)
        return point.payload, point.vector

    before = stored()
    env.generation = 1
    assert _apply(env, plan, tmp_path) == "changed_since_scan"
    assert stored() == before


def test_rc267_a_collection_that_is_not_the_current_generation_is_not_planned(env, monkeypatch):
    doc, kb = _doc()
    kb.vision_generation = 2  # the scanned collection (_COL, generation 0) is an older generation
    monkeypatch.setattr(b2, "document_source", lambda doc_id, storage: (doc, kb, b"%PDF", ""))
    assert _plan(env)["reason"] == "not_the_datasets_current_generation"
    # sol r1 F-B: an older generation makes the run exit 1; the legacy collection is skipped, not a failure.
    assert "not_the_datasets_current_generation" in b2.FAILURES and "legacy_collection" not in b2.FAILURES
    legacy = b2.plan_document("doc", "ragflow_0123456789abcdef0123456789abcdef_vision", conn=env.conn, storage=env.storage,
                              te=task_executor, ae=artifact_enrichment)
    assert legacy["reason"] == "legacy_collection"


def _with_everything(env, monkeypatch):
    """A document whose B2 write re-cuts, mints, deletes and updates a group."""
    _ingest(env, monkeypatch, _pdf(), chunks=_chunks(region=True))
    env.conn.client.delete(_COL, points_selector=[_SID(b2.region_id("doc", "reg"))], wait=True)
    env.conn.insert([_point(_struct_id(block="old-7"), "parent::old-7::1")], _COL)
    _group(env, [_struct_id()])
    plan = _plan(env)
    assert (plan["recut"], plan["minted"], list(plan["deleted"]), list(plan["groups"])) == (
        [_struct_id()], [b2.region_id("doc", "reg")], [_struct_id(block="old-7")], ["g1"])
    return plan


# Rows 15 and 16: a failed write rolls the document back exactly (sparse and global vectors included).
def test_a_failed_write_rolls_back_exactly(env, monkeypatch, tmp_path):
    plan = _with_everything(env, monkeypatch)
    before = env.conn.state()
    env.conn.fail_delete = RuntimeError("store down")
    assert _apply(env, plan, tmp_path) == "write_failed"
    assert env.conn.state() == before
    assert _ops(tmp_path) == ["intent", "prestep", "step", "prestep", "step", "step", "rolling_back", "rolled_back"]


# Row 16: rollback refuses a point in a state its log does not record (payload or vectors), and a purged document.
def test_rollback_refuses_unrecorded_states(env, monkeypatch, tmp_path):
    _ingest(env, monkeypatch, _pdf())
    assert _apply(env, _plan(env), tmp_path) == "written"
    env.conn.set_payload_fields(_COL, "kb", _struct_id(), {"content_with_weight": "edited later"}, "doc")
    assert _rollback(env, tmp_path)["refused"] == 1
    assert _ops(tmp_path)[-1] == "rollback_refused"
    # Review r6 cells: a run stops at a refused rollback without writing; purge does not purge it.
    total = _run(env, tmp_path)
    assert (total["rollback_refused"], total["written"]) == (1, 0) and _ops(tmp_path)[-1] == "rollback_refused"
    assert b2.purge(_log_path(tmp_path), env.storage)["not_done"] == 1


def test_rollback_restores_a_finished_document_and_refuses_after_purge(env, monkeypatch, tmp_path):
    plan = _with_everything(env, monkeypatch)
    before = env.conn.state()
    assert _apply(env, plan, tmp_path) == "written"
    assert _rollback(env, tmp_path)["rolled_back"] == 1
    assert env.conn.state() == before
    objects = dict(env.storage.objects)
    assert b2.purge(_log_path(tmp_path), env.storage)["not_done"] == 1, "a rolled-back document is not purged"
    assert env.storage.objects == objects and _rollback(env, tmp_path)["rolled_back"] == 0
    assert _run(env, tmp_path)["written"] == 1, "the restored document is affected again and redone"
    b2.purge(_log_path(tmp_path), env.storage)
    assert _rollback(env, tmp_path)["refused"] == 1, "a purged document's old objects are gone"


# Row 3 (lease): a lapsed lock stops the document without a rollback; the next run rolls it back, then redoes it.
def test_a_lapsed_lease_stops_and_the_next_run_resumes(env, monkeypatch, tmp_path):
    plan = _with_everything(env, monkeypatch)
    before = env.conn.state()
    assert _apply(env, plan, tmp_path, lock=_Lock(lease=2)) == "lease_lost"
    assert env.conn.state() != before
    total = _run(env, tmp_path)
    assert total["written"] == 1
    ops = _ops(tmp_path)
    at = ops.index("lease_lost")
    assert ops[at + 1:at + 3] == ["rolling_back", "rolled_back"] and ops[-1] == "done"


# Row 17: a crash between intent and done is rolled back first, then the document is redone in the same run.
def test_a_crashed_document_is_rolled_back_then_redone(env, monkeypatch, tmp_path):
    plan = _with_everything(env, monkeypatch)
    env.conn.fail_delete = KeyboardInterrupt()
    with pytest.raises(KeyboardInterrupt):
        _apply(env, plan, tmp_path)
    env.conn.fail_delete = None
    assert _run(env, tmp_path)["written"] == 1
    ops = _ops(tmp_path)
    assert ops[:8] == ["intent", "prestep", "step", "prestep", "step", "step", "rolling_back", "rolled_back"]
    assert ops[-1] == "done"
    assert env.conn.payload(_struct_id())["img_id"].endswith(".c1")


# Row 18: purge deletes only old structural crops, never a chunk's own crop, and reports a removal that failed.
def test_purge_deletes_only_old_structural_crops(env, monkeypatch, tmp_path):
    written = _ingest(env, monkeypatch, _pdf(), chunks=_chunks(region=True))
    old = next(p for p in written if p["id"] == _struct_id())["img_id"]
    env.conn.insert([_point(b2.region_id("doc", "parent"), "parent", img_id="kb-regcrop")], _COL)
    plan = _plan(env)
    assert plan["deleted"] == {b2.region_id("doc", "parent"): "chunk_now_cut"}
    assert _apply(env, plan, tmp_path) == "written"
    env.storage.stuck.add(old)
    assert b2.purge(_log_path(tmp_path), env.storage)["delete_failed"] == 1
    env.storage.stuck.clear()
    assert b2.purge(_log_path(tmp_path), env.storage)["objects_deleted"] == 1
    assert old not in env.storage.objects and "kb-regcrop" in env.storage.objects
    assert f"kb-{_struct_id()}.c1" in env.storage.objects


# Review r2 #1: a write that lands but whose step line is never written (the process dies) is still recognised.
def test_a_write_that_landed_before_its_step_line_is_rolled_back(env, monkeypatch, tmp_path):
    plan = _with_everything(env, monkeypatch)
    before = env.conn.state()
    env.conn.die_after_insert = True
    with pytest.raises(KeyboardInterrupt):
        _apply(env, plan, tmp_path)
    env.conn.die_after_insert = False
    assert _ops(tmp_path) == ["intent", "prestep"]
    objects = dict(env.storage.objects)
    assert b2.purge(_log_path(tmp_path), env.storage)["not_done"] == 1, "an open write is never purged (review r6)"
    assert env.storage.objects == objects
    assert _rollback(env, tmp_path)["rolled_back"] == 1
    assert env.conn.state() == before


def _one_point_batches(monkeypatch):
    batches = task_executor._iter_vision_insert_batches
    monkeypatch.setattr(task_executor, "_iter_vision_insert_batches", lambda points: batches(points, max_points=1))


# Production apply 2026-10-29: one upsert of a large document exceeded the store's request limit, so the insert is
# sent in the writer's batches.
def test_the_insert_is_sent_in_the_writers_batches(env, monkeypatch, tmp_path):
    plan = _with_everything(env, monkeypatch)
    _one_point_batches(monkeypatch)
    env.conn.max_rows = 1
    env.conn.inserts.clear()
    assert _apply(env, plan, tmp_path) == "written"
    assert env.conn.inserts == [1, 1]
    assert env.conn.payload(_struct_id())["img_id"].endswith(".c1")
    assert env.conn.payload(b2.region_id("doc", "reg")) is not None


# A batch the store rejects fails the document, which is rolled back exactly.
def test_a_rejected_insert_batch_is_rolled_back(env, monkeypatch, tmp_path):
    plan = _with_everything(env, monkeypatch)
    before = env.conn.state()
    env.conn.max_rows = 1
    assert _apply(env, plan, tmp_path) == "write_failed"
    assert env.conn.state() == before
    assert _ops(tmp_path) == ["intent", "prestep", "rolling_back", "rolled_back"]


# The lease is renewed before every batch: a lease that lapses between two batches stops the document there.
def test_a_lease_lapsing_between_insert_batches_stops_the_document(env, monkeypatch, tmp_path):
    plan = _with_everything(env, monkeypatch)
    _one_point_batches(monkeypatch)
    env.conn.inserts.clear()
    assert _apply(env, plan, tmp_path, lock=_Lock(lease=2)) == "lease_lost"
    assert env.conn.inserts == [1]
    assert _ops(tmp_path) == ["intent", "prestep", "lease_lost"]


def _count_restores(env, monkeypatch, *, die_after=None):
    """Every upsert the rollback sends (the restore), as its point count; optionally die after the Nth."""
    sizes, upsert = [], env.conn.client.upsert

    def counted(collection, points, **kwargs):
        result = upsert(collection, points=points, **kwargs)
        sizes.append(len(points))
        if die_after and len(sizes) == die_after:
            raise KeyboardInterrupt("process killed between two restore batches")
        return result

    monkeypatch.setattr(env.conn.client, "upsert", counted)
    return sizes


# Review r7: the restore is sent in requests under the store's limit, each sized as the JSON the client sends.
def test_the_restore_is_sent_in_batches_under_the_limit(env, monkeypatch, tmp_path):
    plan = _with_everything(env, monkeypatch)
    before = env.conn.state()
    assert _apply(env, plan, tmp_path) == "written"
    monkeypatch.setattr(b2, "_RESTORE_MAX_BYTES", 1)
    sizes = _count_restores(env, monkeypatch)
    assert _rollback(env, tmp_path)["rolled_back"] == 1
    assert env.conn.state() == before
    assert len(sizes) > 1 and set(sizes) == {1}


# A stop between two restore batches leaves the journal at rolling_back (open); resume restores the rest and redoes.
def test_a_stop_between_restore_batches_is_resumed(env, monkeypatch, tmp_path):
    plan = _with_everything(env, monkeypatch)
    before = env.conn.state()
    assert _apply(env, plan, tmp_path) == "written"
    monkeypatch.setattr(b2, "_RESTORE_MAX_BYTES", 1)
    _count_restores(env, monkeypatch, die_after=1)
    with pytest.raises(KeyboardInterrupt):
        _rollback(env, tmp_path)
    assert _ops(tmp_path)[-1] == "rolling_back"
    monkeypatch.setattr(env.conn.client, "upsert", type(env.conn.client).upsert.__get__(env.conn.client))
    assert _rollback(env, tmp_path)["rolled_back"] == 1
    assert env.conn.state() == before


# The lease is renewed before every restore batch: one that lapses between two stops the rollback there, open.
def test_a_lease_lapsing_between_restore_batches_stops_the_rollback(env, monkeypatch, tmp_path):
    plan = _with_everything(env, monkeypatch)
    before = env.conn.state()
    assert _apply(env, plan, tmp_path) == "written"
    monkeypatch.setattr(b2, "_RESTORE_MAX_BYTES", 1)
    # One renewal for the minted deletion and one for the first restore batch; the second batch's renewal fails.
    b2.rollback(env.conn, _log_path(tmp_path), storage=env.storage, lock_factory=lambda d, k: _Lock(lease=2))
    assert _ops(tmp_path)[-2:] == ["rolling_back", "lease_lost"]
    assert env.conn.state() != before
    assert _rollback(env, tmp_path)["rolled_back"] == 1
    assert env.conn.state() == before


# A stop between two insert batches leaves one point written and one not; both are recorded states.
def test_a_stop_between_insert_batches_is_rolled_back_then_redone(env, monkeypatch, tmp_path):
    plan = _with_everything(env, monkeypatch)
    before = env.conn.state()
    _one_point_batches(monkeypatch)
    env.conn.die_after_insert = True
    with pytest.raises(KeyboardInterrupt):
        _apply(env, plan, tmp_path)
    env.conn.die_after_insert = False
    assert _ops(tmp_path) == ["intent", "prestep"]
    assert env.conn.state() != before, "the first batch landed"
    assert _rollback(env, tmp_path)["rolled_back"] == 1
    assert env.conn.state() == before
    assert _run(env, tmp_path)["written"] == 1
    assert _ops(tmp_path)[-1] == "done"


_FOREIGN = {
    "dense": {"vision_dense": [0.0, 1.0], "vision_late": [[0.0, 1.0], [1.0, 1.0], [1.0, 0.0]]},
    "sparse-values": {"sparse": models.SparseVector(indices=[1, 7], values=[0.9, 0.1])},
    "sparse-added": {"sparse": models.SparseVector(indices=[2], values=[0.9])},
}


def _foreign_vectors(env, pid, kind="dense"):
    """Another owner's vector write that leaves the payload as it was."""
    if kind == "sparse-removed":
        env.conn.client.delete_vectors(_COL, vectors=["sparse"], points=[_SID(pid)], wait=True)
        return
    env.conn.client.update_vectors(_COL, wait=True, points=[models.PointVectors(id=_SID(pid), vector=_FOREIGN[kind])])


# Review r3: a planned payload is accepted only with the vectors written ahead for it, so a foreign vector write on
# a point whose own write landed unrecorded is refused, not overwritten.
@pytest.mark.parametrize("kind", ["dense", "sparse-values"])
def test_a_foreign_vector_write_on_a_landed_point_is_refused(env, monkeypatch, tmp_path, kind):
    plan = _with_everything(env, monkeypatch)
    env.conn.die_after_insert = True
    with pytest.raises(KeyboardInterrupt):
        _apply(env, plan, tmp_path)
    env.conn.die_after_insert = False
    _foreign_vectors(env, _struct_id(), kind)
    foreign = env.conn.state()[_struct_id()]
    assert _rollback(env, tmp_path)["refused"] == 1
    assert env.conn.state()[_struct_id()] == foreign
    with open(_log_path(tmp_path), encoding="utf-8") as fh:
        last = json.loads(fh.readlines()[-1])
    assert (last["why"], last["points"]) == ("state_not_recorded", [_struct_id()])


# Review r3, groups: their vectors are replaced while the payload stays (so the old payload is planned too); a pooled
# write that landed before its step line is recovered, another owner's vectors on the group are refused.
@pytest.mark.parametrize("foreign", [None, "dense", "sparse-added", "sparse-removed"])
def test_a_group_vector_write_that_landed_unrecorded(env, monkeypatch, tmp_path, foreign):
    plan = _with_everything(env, monkeypatch)
    before = env.conn.state()
    update_vectors = env.conn.client.update_vectors

    def die_after(*args, **kwargs):
        update_vectors(*args, **kwargs)
        raise KeyboardInterrupt("process killed after the write landed")

    monkeypatch.setattr(env.conn.client, "update_vectors", die_after)
    with pytest.raises(KeyboardInterrupt):
        _apply(env, plan, tmp_path)
    monkeypatch.setattr(env.conn.client, "update_vectors", update_vectors)
    assert _ops(tmp_path) == ["intent", "prestep", "step", "prestep"]
    assert env.conn.state()["g1"] != before["g1"]
    if foreign:
        _foreign_vectors(env, "g1", foreign)
        assert _rollback(env, tmp_path)["refused"] == 1
        assert env.conn.state() != before
    else:
        assert _rollback(env, tmp_path)["rolled_back"] == 1
        assert env.conn.state() == before


# Review r4: a journal that ends in a ``prestep`` line (the process died after a write landed, before its step line)
# is resumed by the next run: rolled back, then redone. The landed insert marks the crop, so discovery alone would
# skip the document and leave its groups and deletions unfinished.
@pytest.mark.parametrize("crash", ["insert", "group"])
def test_a_run_resumes_a_journal_that_ends_in_a_prestep(env, monkeypatch, tmp_path, crash):
    plan = _with_everything(env, monkeypatch)
    update_vectors = env.conn.client.update_vectors

    def die_after(*args, **kwargs):
        update_vectors(*args, **kwargs)
        raise KeyboardInterrupt("process killed after the write landed")

    if crash == "insert":
        env.conn.die_after_insert = True
    else:
        monkeypatch.setattr(env.conn.client, "update_vectors", die_after)
    with pytest.raises(KeyboardInterrupt):
        _apply(env, plan, tmp_path)
    env.conn.die_after_insert = False
    monkeypatch.setattr(env.conn.client, "update_vectors", update_vectors)
    assert _ops(tmp_path)[-1] == "prestep"
    assert _run(env, tmp_path)["written"] == 1
    ops = _ops(tmp_path)
    at = ops.index("rolled_back")
    assert ops[at - 2:at] == ["prestep", "rolling_back"] and ops[-1] == "done"
    assert env.conn.payload("g1")["artifact_group_region_ids"] == [r for rids in plan["groups"]["g1"] for r in rids]
    assert env.conn.payload(_struct_id(block="old-7")) is None, "the planned deletion ran on the redo"


# Review r2 #2: rollback renews the lease before each write; a lapse stops it, and the next run finishes it.
@pytest.mark.parametrize("lease", [5, 6], ids=["lapse-before-minted-delete", "lapse-before-restore"])
def test_rollback_stops_when_its_lease_lapses(env, monkeypatch, tmp_path, lease):
    plan = _with_everything(env, monkeypatch)
    before = env.conn.state()
    env.conn.fail_delete = RuntimeError("store down")
    # 5 renewals cover the writes; the rollback's own renewals then lapse before one of its writes.
    outcome = _apply(env, plan, tmp_path, lock=_Lock(lease=lease))
    assert outcome.startswith("write_failed") and "lease_lost" in outcome
    assert _ops(tmp_path)[-1] == "lease_lost" and env.conn.state() != before
    env.conn.fail_delete = None
    assert _run(env, tmp_path)["written"] == 1
    ops = _ops(tmp_path)
    at = ops.index("lease_lost")
    assert ops[at - 1:at + 3] == ["rolling_back", "lease_lost", "rolling_back", "rolled_back"] and ops[-1] == "done"


# Rollback refuses when an old object it would point back to is gone (e.g. collected by artifact GC), and when the
# restore did not land as saved.
def test_rollback_refuses_a_missing_old_object_and_a_differing_restore(env, monkeypatch, tmp_path):
    written = _ingest(env, monkeypatch, _pdf())
    old = next(p for p in written if p["id"] == _struct_id())["img_id"]
    assert _apply(env, _plan(env), tmp_path) == "written"
    blob = env.storage.objects.pop(old)
    assert _rollback(env, tmp_path)["refused"] == 1
    env.storage.objects[old] = blob
    upsert = env.conn.client.upsert

    def upsert_without_sparse(collection, points, **kw):
        return upsert(collection, points=[models.PointStruct(id=p.id, payload=p.payload,
                                                             vector={k: v for k, v in p.vector.items() if k != "sparse"})
                                          for p in points], **kw)

    monkeypatch.setattr(env.conn.client, "upsert", upsert_without_sparse)
    assert _rollback(env, tmp_path)["refused"] == 1
    with open(_log_path(tmp_path), encoding="utf-8") as fh:
        records = [json.loads(line) for line in fh]
    assert [r.get("why") for r in records if r["op"] == "rollback_refused"] == ["object_missing", "restore_differs"]
    assert [r["op"] for r in records][-2:] == ["rolling_back", "rollback_refused"], "refused after its first write"


# Review r2 #3: a deletion counts only when the store proves the object absent; a purge that began blocks rollback.
def test_purge_requires_proven_absence_and_blocks_rollback(env, monkeypatch, tmp_path):
    written = _ingest(env, monkeypatch, _pdf())
    old = next(p for p in written if p["id"] == _struct_id())["img_id"]
    assert _apply(env, _plan(env), tmp_path) == "written"
    env.storage.stuck.add(old)
    env.storage.broken.add(old)
    counts = b2.purge(_log_path(tmp_path), env.storage)
    assert (counts["delete_failed"], counts["objects_deleted"]) == (1, 0)
    assert _ops(tmp_path)[-1] == "purging" and old in env.storage.objects
    assert _rollback(env, tmp_path)["refused"] == 1, "a purge that began is never rolled back"


def test_a_purge_killed_midway_still_blocks_rollback(env, monkeypatch, tmp_path):
    _ingest(env, monkeypatch, _pdf())
    assert _apply(env, _plan(env), tmp_path) == "written"
    monkeypatch.setattr(env.storage, "rm", lambda *a, **k: (_ for _ in ()).throw(KeyboardInterrupt()))
    with pytest.raises(KeyboardInterrupt):
        b2.purge(_log_path(tmp_path), env.storage)
    assert _ops(tmp_path)[-1] == "purging"
    assert _rollback(env, tmp_path)["refused"] == 1


# Review r5 F1: an explicit rollback of a finished document that dies after a restore write stays open: the next run
# finishes it, and purge does not delete the old objects it put back.
@pytest.mark.parametrize("boundary", ["minted-delete", "partial-restore", "restore"])
def test_an_interrupted_rollback_stays_open(env, monkeypatch, tmp_path, boundary):
    plan = _with_everything(env, monkeypatch)
    before = env.conn.state()
    assert _apply(env, plan, tmp_path) == "written"
    objects = dict(env.storage.objects)
    name = "delete" if boundary == "minted-delete" else "upsert"
    original = getattr(env.conn.client, name)

    def die_after(collection, **kwargs):
        if boundary == "partial-restore":
            kwargs["points"] = kwargs["points"][:1]
        original(collection, **kwargs)
        raise KeyboardInterrupt("process killed after the write landed")

    monkeypatch.setattr(env.conn.client, name, die_after)
    with pytest.raises(KeyboardInterrupt):
        _rollback(env, tmp_path)
    monkeypatch.setattr(env.conn.client, name, original)
    assert env.conn.state() != before or boundary == "restore"
    assert _ops(tmp_path)[-1] == "rolling_back"
    assert b2.purge(_log_path(tmp_path), env.storage)["not_done"] == 1
    assert env.storage.objects == objects
    _run(env, tmp_path)
    ops = _ops(tmp_path)
    assert ops[ops.index("rolling_back") + 1:ops.index("rolling_back") + 3] == ["rolling_back", "rolled_back"]


# Review r5 F2: each attempt has its own backup file, so a later attempt that dies before its intent leaves the
# earlier intent's backup as it was; and a backup file is never written twice.
@pytest.mark.parametrize("same_name", [False, True])
def test_a_later_attempt_leaves_the_earlier_backup(env, monkeypatch, tmp_path, same_name):
    plan = _with_everything(env, monkeypatch)
    before = env.conn.state()
    assert _apply(env, plan, tmp_path) == "written"
    backup = Path(b2.read_log(_log_path(tmp_path))["doc"][0]["backup"])
    saved = backup.read_bytes()
    later = _struct_id(block="later-orphan")
    env.conn.insert([_point(later, "parent::later-orphan::1")], _COL)
    again = _plan(env)
    assert later in again["deleted"]
    if same_name:
        monkeypatch.setattr(b2.uuid, "uuid4", lambda: types.SimpleNamespace(hex=backup.name.split(".")[1]))
        with pytest.raises(FileExistsError):
            _apply(env, again, tmp_path)
    else:
        write = b2.JsonlLog.write

        def die_at_intent(self, record):
            if record["op"] == "intent":
                raise KeyboardInterrupt("process killed before the intent line")
            write(self, record)

        monkeypatch.setattr(b2.JsonlLog, "write", die_at_intent)
        with pytest.raises(KeyboardInterrupt):
            _apply(env, again, tmp_path)
        monkeypatch.setattr(b2.JsonlLog, "write", write)
    assert backup.read_bytes() == saved
    assert _ops(tmp_path).count("intent") == 1
    assert _rollback(env, tmp_path)["rolled_back"] == 1
    assert env.conn.state() == dict(before, **{later: env.conn.state()[later]})


# Review r5 F3: a rollback refused once a purge began writes no journal line, so the purge stays retryable and the
# next run is not blocked.
def test_a_refused_rollback_leaves_the_purge_retryable(env, monkeypatch, tmp_path):
    written = _ingest(env, monkeypatch, _pdf())
    old = next(p["img_id"] for p in written if p["id"] == _struct_id())
    assert _apply(env, _plan(env), tmp_path) == "written"
    env.storage.stuck.add(old)
    assert b2.purge(_log_path(tmp_path), env.storage)["delete_failed"] == 1
    assert _rollback(env, tmp_path)["refused"] == 1
    assert _ops(tmp_path)[-1] == "purging"
    env.storage.stuck.clear()
    assert b2.purge(_log_path(tmp_path), env.storage)["objects_deleted"] == 1
    assert _rollback(env, tmp_path)["refused"] == 1
    assert _ops(tmp_path)[-1] == "purged"
    assert _run(env, tmp_path)["rollback_refused"] == 0
    assert b2.purge(_log_path(tmp_path), env.storage) == {}, "a purged document is skipped"


# Review r5 F4: an earlier attempt's purge does not govern a later attempt on the same document in the same journal.
@pytest.mark.parametrize("action", ["rollback", "purge"])
def test_an_earlier_purge_does_not_govern_a_later_attempt(env, monkeypatch, tmp_path, action):
    _ingest(env, monkeypatch, _pdf())
    assert _apply(env, _plan(env), tmp_path) == "written"
    assert b2.purge(_log_path(tmp_path), env.storage)["objects_deleted"] == 1
    _ingest(env, monkeypatch, _pdf())   # the document is affected again, its old crop stored again
    before = env.conn.state()
    assert _run(env, tmp_path)["written"] == 1
    assert _ops(tmp_path).count("intent") == 2
    if action == "rollback":
        assert _rollback(env, tmp_path)["rolled_back"] == 1
        assert env.conn.state() == before
    else:
        assert b2.purge(_log_path(tmp_path), env.storage)["objects_deleted"] == 1
        assert _ops(tmp_path)[-1] == "purged"


# Review r5 G1: --apply refuses while another journal has a document left open or refused (main wires this; gate).
@pytest.mark.parametrize("last", ["intent", "prestep", "step", "lease_lost", "rolling_back", "rollback_refused",
                                  "done", "rolled_back", "purging", "purged"])
def test_an_open_journal_elsewhere_is_found(tmp_path, last):
    def journal(name, docs):
        with open(tmp_path / name, "w", encoding="utf-8") as fh:
            for doc_id, ops in docs.items():
                fh.writelines(json.dumps({"op": op, "doc_id": doc_id}) + "\n" for op in ops)
        return str(tmp_path / name)

    other = journal("backfill_vision_structural_a.jsonl", {"d1": ["intent", "done"], "d2": ["intent", last]})
    current = journal("backfill_vision_structural_b.jsonl", {"d3": ["intent", "step"]})
    journal("elsewhere.jsonl", {"d4": ["intent", "step"]})
    is_open = last not in ("done", "rolled_back", "purging", "purged")
    assert b2.open_journals(tmp_path, current) == ([other] if is_open else [])


# Review r6 N1: the re-cut crop is stored during encode, before the intent line. A kill there leaves the `.c1`
# object unreferenced (the point still names its old object); the next attempt stores it again and only its insert
# makes it live.
def test_a_kill_after_the_crop_put_leaves_nothing_live(env, monkeypatch, tmp_path):
    written = _ingest(env, monkeypatch, _pdf())
    old = next(p["img_id"] for p in written if p["id"] == _struct_id())
    new = f"kb-{_struct_id()}.c1"
    put = env.storage.put

    def put_and_die(bucket, name, binary, tenant_id=None):
        put(bucket, name, binary, tenant_id)
        raise KeyboardInterrupt("process killed after the crop was stored")

    monkeypatch.setattr(env.storage, "put", put_and_die)
    with pytest.raises(KeyboardInterrupt):
        _apply(env, _plan(env), tmp_path)
    monkeypatch.setattr(env.storage, "put", put)
    assert _ops(tmp_path) == [] and new in env.storage.objects
    points, _ = env.conn.client.scroll(_COL, limit=1000, with_payload=True)
    assert new not in {p.payload.get("img_id") for p in points} and env.conn.payload(_struct_id())["img_id"] == old
    assert _run(env, tmp_path)["written"] == 1
    assert env.conn.payload(_struct_id())["img_id"] == new


def _tear(tmp_path):
    """Cut the journal's last line in half, newline included: the process died inside ``write``."""
    path = Path(_log_path(tmp_path))
    data = path.read_bytes()
    start = data.rstrip(b"\n").rfind(b"\n") + 1
    path.write_bytes(data[:start + (len(data) - start) // 2])


# Review r6 N2: a torn last line is not read, and the next journal writer cuts it before appending. Every action
# starts only after its line's write returned, so the action after a torn line never began.
@pytest.mark.parametrize("ops", [["intent"], ["intent", "prestep"], ["intent", "step", "done"],
                                 ["intent", "done", "rolling_back", "rolled_back"], ["intent", "done", "purging"]])
def test_a_torn_last_line_is_not_read(tmp_path, ops):
    log = b2.JsonlLog(_log_path(tmp_path))
    for op in ops:
        log.write({"op": op, "doc_id": "doc"})
    log.close()
    _tear(tmp_path)
    assert [r["op"] for r in b2.read_log(_log_path(tmp_path)).get("doc", [])] == ops[:-1]
    log = b2.JsonlLog(_log_path(tmp_path))
    log.write({"op": "lease_lost", "doc_id": "doc"})
    log.close()
    assert [r["op"] for r in b2.read_log(_log_path(tmp_path))["doc"]] == ops[:-1] + ["lease_lost"]


# Review r6 N2 end to end: a torn ``done`` is a finished write without its line (rolled back, then redone); a torn
# ``rolled_back`` is a finished rollback without its line (rolled back again, idempotently); a torn ``intent`` is an
# attempt that never wrote (redone).
@pytest.mark.parametrize("torn", ["done", "rolled_back", "intent"])
def test_a_run_after_a_torn_line(env, monkeypatch, tmp_path, torn):
    plan = _with_everything(env, monkeypatch)
    if torn == "intent":
        write = b2.JsonlLog.write

        def die_inside_intent(self, record):
            if record["op"] == "intent":
                self._file.write(json.dumps(record)[:40])
                self._file.flush()
                raise KeyboardInterrupt("process killed inside the intent write")
            write(self, record)

        monkeypatch.setattr(b2.JsonlLog, "write", die_inside_intent)
        with pytest.raises(KeyboardInterrupt):
            _apply(env, plan, tmp_path)
        monkeypatch.setattr(b2.JsonlLog, "write", write)
    else:
        assert _apply(env, plan, tmp_path) == "written"
        if torn == "rolled_back":
            assert _rollback(env, tmp_path)["rolled_back"] == 1
        _tear(tmp_path)
    total = _run(env, tmp_path)
    assert (total["written"], total["rollback_refused"]) == (1, 0)
    ops = _ops(tmp_path)
    assert ops[-1] == "done" and ops.count("intent") == (1 if torn == "intent" else 2)
    if torn != "intent":
        assert ["rolling_back", "rolled_back"] == ops[ops.index("intent", 1) - 2:ops.index("intent", 1)]


# Seam: one definition of the parse-task windows for ingest and B2.
@pytest.mark.parametrize("parser_id, config, pages, expected", [
    ("naive", {}, 30, [(0, 12), (12, 24), (24, 30)]),
    ("paper", {}, 30, [(0, 22), (22, 30)]),
    ("naive", {"task_page_size": 5, "pages": [[3, 9]]}, 30, [(2, 7), (7, 8)]),
    ("one", {}, 30, [(0, 30)]),
])
def test_pdf_task_page_ranges(parser_id, config, pages, expected):
    from api.db.services.task_service import pdf_task_page_ranges

    assert pdf_task_page_ranges({"id": "d", "parser_id": parser_id, "parser_config": config}, pages) == expected
