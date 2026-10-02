from __future__ import annotations

import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest
from qdrant_client.http import models

from common.doc_store.doc_store_base import SparseVector
from rag.utils.text_lexical import TEXT_LEXICAL_GENERATION_FIELD, TEXT_LEXICAL_VECTOR_NAME
from rag.utils.text_lexical_migration import (
    SqlMigrationStateStore,
    TextLexicalMigrationError,
    TextLexicalMigrator,
    is_ordinary_text_collection,
    is_text_lexical_maintenance_fenced,
    is_text_lexical_runtime_ready,
    migration_state_name,
)


REPO_ROOT = Path(__file__).resolve().parents[4]
CLI_PATH = REPO_ROOT / "scripts" / "migrate_qdrant_text_lexical.py"


class MemoryStateStore:
    def __init__(self):
        self.values = {}

    def get(self, name):
        value = self.values.get(name)
        return None if value is None else dict(value)

    def put(self, name, value):
        self.values[name] = dict(value)

    def delete(self, name):
        self.values.pop(name, None)


class FailingFirstPutStateStore(MemoryStateStore):
    def __init__(self):
        super().__init__()
        self.failed = False

    def put(self, name, value):
        if not self.failed:
            self.failed = True
            raise RuntimeError("first durable state write failed")
        super().put(name, value)


def test_sql_state_store_inserts_by_name_without_common_service_id_injection():
    records = []
    inserted = []
    updated = []

    def get_records(_name):
        return records

    def insert_record(data):
        inserted.append(dict(data))
        records.append(SimpleNamespace(**data))

    def update_record(name, data):
        updated.append((name, dict(data)))
        records[0].value = data["value"]

    store = SqlMigrationStateStore(
        get_records=get_records,
        insert_record=insert_record,
        update_record=update_record,
    )
    store.put("qdrant.text_lexical_migration.ragflow_tenant", {"phase": "fenced"})
    assert inserted == [
        {
            "name": "qdrant.text_lexical_migration.ragflow_tenant",
            "value": '{"phase":"fenced"}',
            "source": "qdrant_text_lexical_migration",
            "data_type": "json",
        }
    ]
    assert store.get("qdrant.text_lexical_migration.ragflow_tenant") == {"phase": "fenced"}
    store.put("qdrant.text_lexical_migration.ragflow_tenant", {"phase": "validated"})
    assert updated[0][0] == "qdrant.text_lexical_migration.ragflow_tenant"


def test_raw_sql_state_mutations_release_the_database_connection(monkeypatch):
    from api.db import db_models

    events = []

    class _ConnectionContext:
        def __enter__(self):
            events.append("enter")

        def __exit__(self, *_args):
            events.append("exit")

    class _DB:
        @staticmethod
        def connection_context():
            return _ConnectionContext()

    class _Query:
        def where(self, *_args):
            return self

        def execute(self):
            events.append("execute")

    class _SystemSettings:
        name = "name"

        @staticmethod
        def insert(**_data):
            return _Query()

        @staticmethod
        def delete():
            return _Query()

    monkeypatch.setattr(db_models, "DB", _DB())
    monkeypatch.setattr(db_models, "SystemSettings", _SystemSettings)

    SqlMigrationStateStore._database_insert({"name": "state", "value": "{}"})
    SqlMigrationStateStore._database_delete("state")

    assert events == ["enter", "execute", "exit", "enter", "execute", "exit"]


class FakeClient:
    def __init__(self, points, *, fail_after_vector=False, server_version="1.18.0"):
        self.points = {point.id: point for point in points}
        self.calls = []
        self.fail_after_vector = fail_after_vector
        self._failed_once = False
        self.sparse_vectors = {}
        self.payload_indexes = {}
        self.collection_present = True
        self.server_version = server_version

    def info(self):
        self.calls.append(("info", None))
        return SimpleNamespace(version=self.server_version)

    def get_collection(self, collection_name):
        self.calls.append(("get_collection", collection_name))
        return SimpleNamespace(
            config=SimpleNamespace(params=SimpleNamespace(sparse_vectors=self.sparse_vectors)),
            payload_schema=self.payload_indexes,
        )

    def create_vector_name(self, **kwargs):
        self.calls.append(("create_vector_name", kwargs))
        self.sparse_vectors[kwargs["vector_name"]] = SimpleNamespace(
            index=SimpleNamespace(on_disk=None),
            modifier=kwargs["vector_name_config"].sparse.modifier,
        )

    def update_collection(self, **kwargs):
        self.calls.append(("update_collection", kwargs))
        self.sparse_vectors.update(kwargs.get("sparse_vectors_config") or {})

    def create_payload_index(self, **kwargs):
        self.calls.append(("create_payload_index", kwargs))
        self.payload_indexes[kwargs["field_name"]] = kwargs.get("field_schema")

    def collection_exists(self, *, collection_name):
        assert collection_name == "ragflow_tenant"
        return self.collection_present

    def delete_collection(self, *, collection_name):
        assert collection_name == "ragflow_tenant"
        self.calls.append(("delete_collection", collection_name))
        self.collection_present = False
        self.points.clear()

    def count(self, *, collection_name, count_filter=None, exact):
        assert collection_name == "ragflow_tenant"
        values = list(self.points.values())
        if count_filter is not None:
            condition = (count_filter.must or [])[0]
            marker = condition.match
            if marker.__class__.__name__ == "MatchValue":
                values = [p for p in values if p.payload.get(TEXT_LEXICAL_GENERATION_FIELD) == marker.value]
            else:
                excluded = getattr(marker, "except_")
                values = [p for p in values if TEXT_LEXICAL_GENERATION_FIELD in p.payload and p.payload[TEXT_LEXICAL_GENERATION_FIELD] not in excluded]
        return SimpleNamespace(count=len(values))

    def scroll(self, *, collection_name, scroll_filter, limit, with_payload, with_vectors):
        assert collection_name == "ragflow_tenant"
        assert with_payload is True and with_vectors is False
        marker = scroll_filter.must_not[0].match.value
        pending = [p for p in self.points.values() if p.payload.get(TEXT_LEXICAL_GENERATION_FIELD) != marker]
        return pending[:limit], None

    def update_vectors(self, **kwargs):
        self.calls.append(("update_vectors", kwargs))
        for update in kwargs["points"]:
            self.points[update.id].vector.update(update.vector)

    def set_payload(self, **kwargs):
        self.calls.append(("set_payload", kwargs))
        if self.fail_after_vector and not self._failed_once:
            self._failed_once = True
            raise RuntimeError("simulated crash after vector write")
        for point_id in kwargs["points"]:
            self.points[point_id].payload.update(kwargs["payload"])


def point(point_id, payload=None):
    return SimpleNamespace(id=point_id, payload=payload or {"content_ltks": f"document {point_id}"}, vector={})


def migrator(client, store=None):
    return TextLexicalMigrator(
        client,
        "ragflow_tenant",
        state_store=store or MemoryStateStore(),
        vector_builder=lambda payload: SparseVector(indices=[len(payload.get("content_ltks", ""))], values=[1.0]),
    )


def test_protects_vision_and_metadata_before_client_is_touched():
    assert not is_ordinary_text_collection("ragflow_tenant_kb_vision")
    assert not is_ordinary_text_collection("ragflow_doc_meta_tenant")
    with pytest.raises(TextLexicalMigrationError):
        TextLexicalMigrator(None, "ragflow_tenant_kb_vision", state_store=MemoryStateStore())
    with pytest.raises(TextLexicalMigrationError):
        TextLexicalMigrator(None, "ragflow_doc_meta_tenant", state_store=MemoryStateStore())


def test_dry_status_does_not_create_fence_or_schema():
    client = FakeClient([point("one")])
    store = MemoryStateStore()
    result = migrator(client, store).status()
    assert result["state"] is None
    assert result["counts"]["total"] == 1
    assert result["server"]["compatible"] is True
    assert not any(name in {"create_vector_name", "update_collection", "create_payload_index"} for name, _ in client.calls)
    assert store.values == {}


def test_apply_requires_acknowledgement_and_positive_batch_size():
    tool = migrator(FakeClient([point("one")]))
    with pytest.raises(TextLexicalMigrationError, match="writes-paused"):
        tool.apply(batch_size=1, writes_paused=False)
    with pytest.raises(TextLexicalMigrationError, match="positive"):
        tool.apply(batch_size=0, writes_paused=True)


def test_status_reports_incompatible_server_without_writing_state_or_schema():
    client = FakeClient([point("one")], server_version="1.17.0")
    store = MemoryStateStore()

    result = migrator(client, store).status()

    assert result["server"] == {
        "version": "1.17.0",
        "minimum_version": "1.18.0",
        "compatible": False,
        "reason": "Qdrant 1.18+ is required to add text_lexical; upgrade Qdrant or use an explicitly designed blue/green migration",
    }
    assert store.values == {}
    assert [name for name, _ in client.calls] == ["info"]


def test_apply_rejects_incompatible_server_before_fence_or_schema_mutation():
    client = FakeClient([point("one")], server_version="1.17.0")
    store = MemoryStateStore()

    with pytest.raises(TextLexicalMigrationError, match="Qdrant 1.18"):
        migrator(client, store).apply(batch_size=1, writes_paused=True)

    assert store.values == {}
    assert [name for name, _ in client.calls] == ["info"]


def test_multi_batch_apply_validates_but_keeps_fence_until_explicit_complete():
    client = FakeClient([point("one"), point("two"), point("three")])
    store = MemoryStateStore()
    tool = migrator(client, store)
    counts = tool.apply(batch_size=1, writes_paused=True)
    assert counts.complete
    assert sum(name == "update_vectors" for name, _ in client.calls) == 3
    assert store.get(migration_state_name("ragflow_tenant"))["phase"] == "validated"
    assert is_text_lexical_maintenance_fenced("ragflow_tenant", store)
    tool.complete(writes_paused=True)
    assert store.get(migration_state_name("ragflow_tenant"))["phase"] == "complete"
    assert not is_text_lexical_maintenance_fenced("ragflow_tenant", store)


def test_absent_lexical_vector_uses_named_creation_then_configures_marker_once():
    client = FakeClient([point("one")])
    tool = migrator(client)

    tool.ensure_schema()

    create_calls = [kwargs for name, kwargs in client.calls if name == "create_vector_name"]
    assert len(create_calls) == 1
    assert create_calls[0]["collection_name"] == "ragflow_tenant"
    assert create_calls[0]["vector_name"] == TEXT_LEXICAL_VECTOR_NAME
    assert create_calls[0]["wait"] is True
    assert create_calls[0]["vector_name_config"] == models.SparseVectorNameConfig(
        sparse=models.SparseVectorConfig(modifier=models.Modifier.IDF)
    )
    names = [name for name, _ in client.calls]
    assert names.index("create_vector_name") < names.index("update_collection") < names.index("create_payload_index")

    tool.ensure_schema()
    assert sum(name == "create_vector_name" for name, _ in client.calls) == 1
    assert sum(name == "update_collection" for name, _ in client.calls) == 1


def test_crash_between_vector_and_marker_stays_fenced_and_resume_reprocesses_unmarked_point():
    client = FakeClient([point("one")], fail_after_vector=True)
    store = MemoryStateStore()
    tool = migrator(client, store)
    with pytest.raises(RuntimeError, match="simulated"):
        tool.apply(batch_size=1, writes_paused=True)
    assert TEXT_LEXICAL_VECTOR_NAME in client.points["one"].vector
    assert TEXT_LEXICAL_GENERATION_FIELD not in client.points["one"].payload
    assert store.get(migration_state_name("ragflow_tenant"))["phase"] == "failed"
    assert is_text_lexical_maintenance_fenced("ragflow_tenant", store)
    counts = tool.apply(batch_size=1, writes_paused=True, resume=True)
    assert counts.complete
    assert client.points["one"].payload[TEXT_LEXICAL_GENERATION_FIELD] == tool.generation


def test_recovered_state_does_not_keep_reporting_the_failure_it_resolved():
    """A live run left `"error": "UnexpectedResponse"` beside `phase: complete`,
    which reads as an unresolved fault. An error belongs to the phase that
    recorded it, so any non-failed transition must drop it."""
    client = FakeClient([point("one")], fail_after_vector=True)
    store = MemoryStateStore()
    tool = migrator(client, store)
    with pytest.raises(RuntimeError, match="simulated"):
        tool.apply(batch_size=1, writes_paused=True)
    assert store.get(migration_state_name("ragflow_tenant"))["error"] == "RuntimeError"

    tool.apply(batch_size=1, writes_paused=True, resume=True)
    recovered = store.get(migration_state_name("ragflow_tenant"))
    assert recovered["phase"] == "validated"
    assert "error" not in recovered

    tool.complete(writes_paused=True)
    completed = store.get(migration_state_name("ragflow_tenant"))
    assert completed["phase"] == "complete" and completed["fenced"] is False
    assert "error" not in completed


def test_verify_rejects_late_unmarked_legacy_write_and_conflicting_generation():
    client = FakeClient([point("one")])
    tool = migrator(client)
    tool.apply(batch_size=1, writes_paused=True)
    client.points["late"] = point("late")
    with pytest.raises(TextLexicalMigrationError, match="incomplete"):
        tool.verify()
    client.points["late"].payload[TEXT_LEXICAL_GENERATION_FIELD] = "old-generation"
    with pytest.raises(TextLexicalMigrationError, match="conflicting=1"):
        tool.verify()


def test_completed_previous_generation_can_be_explicitly_refenced_for_upgrade():
    client = FakeClient([point("one")])
    store = MemoryStateStore()
    old = migrator(client, store)
    old.apply(batch_size=1, writes_paused=True)
    old.complete(writes_paused=True)

    upgraded = TextLexicalMigrator(
        client,
        "ragflow_tenant",
        state_store=store,
        generation="next-generation",
        vector_builder=lambda _payload: SparseVector(indices=[99], values=[1.0]),
    )
    state = upgraded.fence(writes_paused=True)
    assert state["phase"] == "fenced"
    assert state["previous_generation"] == old.generation
    assert is_text_lexical_maintenance_fenced("ragflow_tenant", store)


def test_verify_rejects_missing_or_incompatible_schema():
    client = FakeClient([point("one")])
    tool = migrator(client)
    with pytest.raises(TextLexicalMigrationError, match="schema"):
        tool.verify()

    client.sparse_vectors[TEXT_LEXICAL_VECTOR_NAME] = SimpleNamespace(
        index=SimpleNamespace(on_disk=False),
        modifier="not-idf",
    )
    client.payload_indexes[TEXT_LEXICAL_GENERATION_FIELD] = "keyword"
    with pytest.raises(TextLexicalMigrationError, match="schema"):
        tool.verify()


@pytest.mark.parametrize(
    "marker",
    [
        "integer",
        SimpleNamespace(data_type="text"),
        {"data_type": "float"},
    ],
)
def test_schema_ready_requires_keyword_marker_type(marker):
    client = FakeClient([point("one")])
    client.sparse_vectors[TEXT_LEXICAL_VECTOR_NAME] = SimpleNamespace(
        index=SimpleNamespace(on_disk=True),
        modifier="idf",
    )
    client.payload_indexes[TEXT_LEXICAL_GENERATION_FIELD] = marker
    assert not migrator(client).schema_ready()


def test_schema_ready_accepts_payload_index_info_shape():
    client = FakeClient([point("one")])
    client.sparse_vectors[TEXT_LEXICAL_VECTOR_NAME] = SimpleNamespace(
        index=SimpleNamespace(on_disk=True),
        modifier="idf",
    )
    client.payload_indexes[TEXT_LEXICAL_GENERATION_FIELD] = SimpleNamespace(data_type=SimpleNamespace(value="keyword"))
    assert migrator(client).schema_ready()


def test_empty_collection_initialization_requires_ready_schema_and_creates_complete_state():
    client = FakeClient([])
    client.sparse_vectors[TEXT_LEXICAL_VECTOR_NAME] = SimpleNamespace(
        index=SimpleNamespace(on_disk=True),
        modifier="idf",
    )
    client.payload_indexes[TEXT_LEXICAL_GENERATION_FIELD] = "keyword"
    store = MemoryStateStore()
    tool = migrator(client, store)
    tool.begin_empty_collection_creation()
    assert tool.initialize_empty_collection().complete
    assert store.get(migration_state_name("ragflow_tenant"))["phase"] == "complete"
    assert is_text_lexical_runtime_ready(client, "ragflow_tenant", state_store=store)


def test_new_collection_intent_failure_does_not_leave_false_resumable_state():
    store = FailingFirstPutStateStore()
    tool = migrator(FakeClient([]), store)

    with pytest.raises(RuntimeError, match="durable state write"):
        tool.begin_empty_collection_creation()

    assert tool.state() is None
    assert not tool.has_resumable_empty_collection_creation()


def test_failed_empty_initialization_is_resumable_only_with_durable_creation_intent():
    client = FakeClient([])
    store = MemoryStateStore()
    tool = migrator(client, store)
    tool.begin_empty_collection_creation()

    with pytest.raises(TextLexicalMigrationError, match="schema"):
        tool.initialize_empty_collection()

    assert tool.has_resumable_empty_collection_creation()
    tool.ensure_schema()
    assert tool.initialize_empty_collection().complete
    assert is_text_lexical_runtime_ready(client, "ragflow_tenant", state_store=store)


def test_state_cleanup_is_exact_and_enables_clean_recreation():
    client = FakeClient([])
    store = MemoryStateStore()
    tool = migrator(client, store)
    tool.begin_empty_collection_creation()
    tool.ensure_schema()
    tool.initialize_empty_collection()
    store.values["unrelated"] = {"phase": "complete"}

    tool.begin_collection_deletion()
    tool.clear_state_after_collection_delete()

    assert tool.state() is None
    assert store.values == {"unrelated": {"phase": "complete"}}
    assert tool.begin_empty_collection_creation()["phase"] == "creating"


def test_collection_deletion_rejects_active_non_deletion_fence_before_cleanup():
    store = MemoryStateStore()
    tool = migrator(FakeClient([]), store)
    tool.fence(writes_paused=True)

    with pytest.raises(TextLexicalMigrationError, match="refusing collection deletion"):
        tool.begin_collection_deletion()
    with pytest.raises(TextLexicalMigrationError, match="delete_collection intent"):
        tool.clear_state_after_collection_delete()


def test_collection_deletion_intent_is_idempotent_and_cleanup_requires_it():
    store = MemoryStateStore()
    tool = migrator(FakeClient([]), store)

    first = tool.begin_collection_deletion()
    second = tool.begin_collection_deletion()

    assert first == second
    assert second["phase"] == "deleting"
    assert second["intent"] == "delete_collection"
    tool.clear_state_after_collection_delete()
    assert tool.state() is None


def test_operator_can_resume_only_exact_preexisting_collection_deletion():
    client = FakeClient([point("one")])
    store = MemoryStateStore()
    tool = migrator(client, store)

    with pytest.raises(TextLexicalMigrationError, match="exact deleting"):
        tool.resume_collection_deletion(writes_paused=True)

    tool.begin_collection_deletion()
    with pytest.raises(TextLexicalMigrationError, match="writes-paused"):
        tool.resume_collection_deletion(writes_paused=False)

    assert tool.resume_collection_deletion(writes_paused=True) is True
    assert client.collection_present is False
    assert tool.state() is None


def test_operator_deletion_resume_clears_state_when_collection_is_already_absent():
    client = FakeClient([])
    client.collection_present = False
    store = MemoryStateStore()
    tool = migrator(client, store)
    tool.begin_collection_deletion()

    assert tool.resume_collection_deletion(writes_paused=True) is False
    assert tool.state() is None


def test_empty_collection_initialization_refuses_existing_state_or_nonempty_collection():
    client = FakeClient([point("one")])
    client.sparse_vectors[TEXT_LEXICAL_VECTOR_NAME] = SimpleNamespace(
        index=SimpleNamespace(on_disk=True),
        modifier="idf",
    )
    client.payload_indexes[TEXT_LEXICAL_GENERATION_FIELD] = "keyword"
    store = MemoryStateStore()
    tool = migrator(client, store)
    tool.begin_empty_collection_creation()
    with pytest.raises(TextLexicalMigrationError, match="nonempty"):
        tool.initialize_empty_collection()
    assert store.get(migration_state_name("ragflow_tenant"))["phase"] == "failed"
    with pytest.raises(TextLexicalMigrationError, match="nonempty"):
        tool.initialize_empty_collection()


def test_runtime_readiness_rejects_wrong_generation_or_incompatible_schema():
    client = FakeClient([])
    client.sparse_vectors[TEXT_LEXICAL_VECTOR_NAME] = SimpleNamespace(
        index=SimpleNamespace(on_disk=True),
        modifier="idf",
    )
    client.payload_indexes[TEXT_LEXICAL_GENERATION_FIELD] = "keyword"
    store = MemoryStateStore()
    tool = migrator(client, store)
    tool.begin_empty_collection_creation()
    tool.initialize_empty_collection()
    assert not is_text_lexical_runtime_ready(client, "ragflow_tenant", state_store=store, generation="next")
    client.payload_indexes[TEXT_LEXICAL_GENERATION_FIELD] = "integer"
    assert not is_text_lexical_runtime_ready(client, "ragflow_tenant", state_store=store)


def test_cli_initializes_settings_and_uses_nondefault_qdrant_options_without_printing_secret(monkeypatch):
    spec = importlib.util.spec_from_file_location("test_migrate_qdrant_text_lexical_cli", CLI_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)

    initialized = []
    captured = {}
    monkeypatch.setattr(module.settings, "init_settings", lambda: initialized.append(True))
    api_key = object()
    monkeypatch.setattr(
        module.settings,
        "QDRANT",
        {"url": "https://qdrant.example:7443", "api_key": api_key, "timeout": 47, "prefer_grpc": "false"},
        raising=False,
    )

    class Client:
        def __init__(self, **kwargs):
            captured.update(kwargs)

    monkeypatch.setattr(module, "QdrantClient", Client)
    module._client()
    assert initialized == [True]
    assert captured["url"] == "https://qdrant.example:7443"
    assert captured["api_key"] is api_key
    assert captured["prefer_grpc"] is False
    assert captured["timeout"] == 47


def test_cli_uses_tls_host_port_when_url_is_not_configured(monkeypatch):
    spec = importlib.util.spec_from_file_location("test_migrate_qdrant_text_lexical_tls", CLI_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)

    captured = {}
    monkeypatch.setattr(module.settings, "init_settings", lambda: None)
    monkeypatch.setattr(
        module.settings,
        "QDRANT",
        {"host": "qdrant.internal", "http_port": 7443, "https": "true", "timeout": 19, "prefer_grpc": "true"},
        raising=False,
    )

    class Client:
        def __init__(self, **kwargs):
            captured.update(kwargs)

    monkeypatch.setattr(module, "QdrantClient", Client)
    module._client()
    assert captured["url"] == "https://qdrant.internal:7443"
    assert captured["api_key"] is None
    assert captured["prefer_grpc"] is True
    assert captured["timeout"] == 19


def test_cli_resume_delete_is_explicit_and_uses_existing_intent_only(monkeypatch, capsys):
    spec = importlib.util.spec_from_file_location("test_migrate_qdrant_text_lexical_delete", CLI_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)

    client = object()
    calls = []

    class _Migrator:
        def __init__(self, actual_client, collection):
            assert actual_client is client
            assert collection == "ragflow_tenant"

        def resume_collection_deletion(self, *, writes_paused):
            calls.append(writes_paused)
            return True

    monkeypatch.setattr(module, "_client", lambda: client)
    monkeypatch.setattr(module, "TextLexicalMigrator", _Migrator)

    assert module.main(["ragflow_tenant", "--resume-delete", "--apply", "--writes-paused"]) == 0
    assert calls == [True]
    assert '"deletion_resumed": true' in capsys.readouterr().out


def test_backfill_skips_vector_write_for_chunks_with_no_lexical_content():
    """A GraphRAG artifact chunk carries none of the tokenized source fields, so
    it encodes to an empty sparse vector.  Qdrant's update_vectors rejects that
    with 422, which aborted a live migration at 155,565/518,072 points.  Such a
    point must still be marked, and must not reach update_vectors at all."""
    lexical = point("lexical", {"content_ltks": "real text"})
    artifact = point("artifact", {"content_with_weight": "{graph json}", "knowledge_graph_kwd": "graph"})
    client = FakeClient([lexical, artifact])
    tool = TextLexicalMigrator(
        client,
        "ragflow_tenant",
        state_store=MemoryStateStore(),
        # Mirrors encode_document: only tokenized source fields contribute.
        vector_builder=lambda payload: SparseVector(indices=[1], values=[1.0])
        if payload.get("content_ltks")
        else SparseVector(indices=[], values=[]),
    )

    tool.apply(batch_size=10, writes_paused=True)

    updated = [kwargs for name, kwargs in client.calls if name == "update_vectors"]
    assert len(updated) == 1, "only the chunk with lexical content may be written"
    assert updated[0]["points"][0].id == "lexical"

    marked = {kwargs["points"][0] for name, kwargs in client.calls if name == "set_payload"}
    assert marked == {"lexical", "artifact"}, "every scanned point must be marked, or the migration never completes"


def test_fence_check_propagates_state_read_errors_but_fences_corrupt_state():
    # Regression pin (2026-09-23): a DB pool exhaustion while reading the fence
    # state was reported as "Text lexical migration is active" on a COMPLETED
    # migration. Read failures must surface their real cause; corrupt durable
    # state still fences.
    class _Unreadable(MemoryStateStore):
        def get(self, name):
            raise ConnectionError("pool exhausted")

    class _Corrupt(MemoryStateStore):
        def get(self, name):
            raise TextLexicalMigrationError("duplicate durable migration state")

    with pytest.raises(ConnectionError, match="pool exhausted"):
        is_text_lexical_maintenance_fenced("ragflow_tenant", _Unreadable())
    assert is_text_lexical_maintenance_fenced("ragflow_tenant", _Corrupt())
