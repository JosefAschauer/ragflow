"""Offline migration support for Qdrant's ordinary TextRAG lexical vector.

This module deliberately owns no runtime retrieval or indexing path.  It is a
maintenance tool: its durable SQL fence lets the normal writer path reject
writes while an administrator backfills an existing collection.  Vision and
document-metadata collections are rejected before a Qdrant request is made.

The migration is intentionally two-step per point.  Qdrant has no atomic
"update this named vector and payload marker" operation, so it writes the
vector with ``wait=True`` and only then writes the generation marker with
``wait=True``.  A process crash between those operations leaves the point
unmarked, which is safe: the next run reprocesses it and validation refuses to
complete until every point is marked.
"""

from __future__ import annotations

import copy
import json
import re
from dataclasses import dataclass
from typing import Any, Callable, Protocol

from qdrant_client import models

from common.string_utils import is_chunk_row, row_has_evidence_text

from rag.utils.text_lexical import (
    TEXT_LEXICAL_GENERATION,
    TEXT_LEXICAL_GENERATION_FIELD,
    TEXT_LEXICAL_VECTOR_NAME,
    build_text_lexical_vector,
)
from rag.utils.dataset_language import payload_language
from rag.utils.vision_rag import VISION_COLLECTION_SUFFIX


METADATA_INDEX_PREFIX = "ragflow_doc_meta_"
STATE_PREFIX = "qdrant.text_lexical_migration."
STATE_SOURCE = "qdrant_text_lexical_migration"
STATE_DATA_TYPE = "json"
MIN_CREATE_NAMED_VECTOR_VERSION = (1, 18, 0)


class TextLexicalMigrationError(RuntimeError):
    """Raised when a migration cannot safely continue."""


class MigrationStateStore(Protocol):
    def get(self, name: str) -> dict[str, Any] | None: ...

    def put(self, name: str, value: dict[str, Any]) -> None: ...

    def delete(self, name: str) -> None: ...


class SqlMigrationStateStore:
    """A small adapter over ``system_settings``.

    State is stored in SQL rather than Qdrant so it cannot contaminate corpus
    counts, retrieval filters, or any Vision RAG collection.
    """

    def __init__(
        self,
        *,
        get_records: Callable[[str], list[Any]] | None = None,
        insert_record: Callable[[dict[str, str]], None] | None = None,
        update_record: Callable[[str, dict[str, str]], None] | None = None,
        delete_record: Callable[[str], None] | None = None,
    ):
        # These seams keep the SQL adapter testable without a database.  The
        # production defaults remain deferred so importing this module does not
        # create a DB connection.
        self._get_records = get_records or self._database_records
        self._insert_record = insert_record or self._database_insert
        self._update_record = update_record or self._database_update
        self._delete_record = delete_record or self._database_delete

    @staticmethod
    def _database_records(name: str) -> list[Any]:
        from api.db.services.system_settings_service import SystemSettingsService

        return list(SystemSettingsService.get_by_name(name))

    @staticmethod
    def _database_insert(data: dict[str, str]) -> None:
        # Do not use CommonService.insert here: it injects an ``id`` field,
        # while SystemSettings uses ``name`` as its primary key.
        from api.db.db_models import DB, SystemSettings

        with DB.connection_context():
            SystemSettings.insert(**data).execute()

    @staticmethod
    def _database_update(name: str, data: dict[str, str]) -> None:
        from api.db.services.system_settings_service import SystemSettingsService

        SystemSettingsService.update_by_name(name, data)

    @staticmethod
    def _database_delete(name: str) -> None:
        from api.db.db_models import DB, SystemSettings

        with DB.connection_context():
            SystemSettings.delete().where(SystemSettings.name == name).execute()

    def get(self, name: str) -> dict[str, Any] | None:
        records = self._get_records(name)
        if not records:
            return None
        if len(records) != 1:
            raise TextLexicalMigrationError(f"duplicate durable migration state for {name}")
        try:
            value = json.loads(records[0].value)
        except (TypeError, json.JSONDecodeError) as exc:
            raise TextLexicalMigrationError(f"invalid durable migration state for {name}") from exc
        if not isinstance(value, dict):
            raise TextLexicalMigrationError(f"invalid durable migration state shape for {name}")
        return value

    def put(self, name: str, value: dict[str, Any]) -> None:
        serialized = json.dumps(value, sort_keys=True, separators=(",", ":"))
        records = self._get_records(name)
        data = {"name": name, "value": serialized, "source": STATE_SOURCE, "data_type": STATE_DATA_TYPE}
        if not records:
            self._insert_record(data)
            return
        if len(records) != 1:
            raise TextLexicalMigrationError(f"duplicate durable migration state for {name}")
        self._update_record(name, data)

    def delete(self, name: str) -> None:
        records = self._get_records(name)
        if not records:
            return
        if len(records) != 1:
            raise TextLexicalMigrationError(f"duplicate durable migration state for {name}")
        self._delete_record(name)


@dataclass(frozen=True)
class MigrationCounts:
    total: int
    marked: int
    conflicting: int

    @property
    def complete(self) -> bool:
        return self.total == self.marked and self.conflicting == 0


def is_ordinary_text_collection(collection_name: str) -> bool:
    """Return whether a collection is eligible for the TextRAG migration."""
    return bool(collection_name) and not collection_name.endswith(VISION_COLLECTION_SUFFIX) and not collection_name.startswith(METADATA_INDEX_PREFIX)


def migration_state_name(collection_name: str) -> str:
    if not is_ordinary_text_collection(collection_name):
        raise TextLexicalMigrationError(
            f"text lexical migration only supports ordinary text collections, not {collection_name!r}"
        )
    name = f"{STATE_PREFIX}{collection_name}"
    # ``system_settings.name`` is varchar(128).  Failing closed is better than
    # silently truncating two collections onto the same durable fence.
    if len(name) > 128:
        raise TextLexicalMigrationError(f"collection name is too long for durable migration state: {collection_name!r}")
    return name


def is_text_lexical_maintenance_fenced(collection_name: str, store: MigrationStateStore | None = None) -> bool:
    """Return true for every non-complete durable state (including corrupt state).

    Runtime writers should call this helper before mutating ordinary collections.
    Keeping this independent of ``QdrantConnection`` avoids a circular import
    and makes the fail-closed boundary explicit.
    """
    if not is_ordinary_text_collection(collection_name):
        return False
    try:
        state = (store or SqlMigrationStateStore()).get(migration_state_name(collection_name))
    except TextLexicalMigrationError:
        # Corrupt / duplicate durable state: fence.
        return True
    # Any other error (DB unreachable, pool exhausted, ...) PROPAGATES: the write
    # still fails closed, but with its real cause. Returning True here reported a
    # pool exhaustion as "Text lexical migration is active" on a completed migration.
    return state is not None and state.get("phase") != "complete"


class TextLexicalMigrator:
    """Resumable, offline Qdrant lexical-vector migration.

    ``client`` and ``state_store`` are injected for testability.  The caller
    must drain old writers and pass an explicit acknowledgement before calling
    :meth:`apply` or :meth:`complete`.
    """

    def __init__(
        self,
        client: Any,
        collection_name: str,
        *,
        state_store: MigrationStateStore | None = None,
        generation: str = TEXT_LEXICAL_GENERATION,
        vector_builder: Callable[[dict], Any] = build_text_lexical_vector,
    ):
        self.collection_name = collection_name
        self.state_name = migration_state_name(collection_name)  # Validate before any client call.
        self.client = client
        self.state_store = state_store or SqlMigrationStateStore()
        self.generation = generation
        self.vector_builder = vector_builder

    def state(self) -> dict[str, Any] | None:
        state = self.state_store.get(self.state_name)
        if state is not None and state.get("collection") != self.collection_name:
            raise TextLexicalMigrationError("durable migration state belongs to a different collection")
        return copy.deepcopy(state) if state is not None else None

    def _write_state(self, phase: str, **extra: Any) -> dict[str, Any]:
        current = self.state() or {}
        # An error describes the phase that recorded it.  Carrying it forward
        # made a recovered, completed migration keep reporting the failure it
        # had already resolved, which is indistinguishable from a live fault.
        if phase != "failed":
            current.pop("error", None)
        state = {
            **current,
            "collection": self.collection_name,
            "generation": self.generation,
            "phase": phase,
            "fenced": phase != "complete",
            **extra,
        }
        self.state_store.put(self.state_name, state)
        return state

    def begin_empty_collection_creation(self) -> dict[str, Any]:
        """Durably record application ownership before creating a collection.

        Only this intent allows ``create_idx`` to repair a partially-created
        collection.  An arbitrary legacy collection has no such state and can
        therefore never self-certify as a new empty collection.
        """
        state = self.state()
        if state is None:
            return self._write_state("creating", intent="new_empty_collection")
        if (
            state.get("generation") == self.generation
            and state.get("intent") == "new_empty_collection"
            and state.get("phase") in {"creating", "failed"}
        ):
            return state
        raise TextLexicalMigrationError("refusing new-collection initialization over existing migration state")

    def has_resumable_empty_collection_creation(self) -> bool:
        state = self.state()
        return bool(
            state
            and state.get("generation") == self.generation
            and state.get("intent") == "new_empty_collection"
            and state.get("phase") in {"creating", "failed"}
        )

    def begin_collection_deletion(self) -> dict[str, Any]:
        """Fence an ordinary collection before checking or deleting Qdrant.

        A missing state or a completed state may transition to deletion.  Only
        the exact deletion intent is idempotent; an active migration or partial
        creation must be resolved rather than silently destroyed.
        """
        state = self.state()
        if state is None or state.get("phase") == "complete":
            return self._write_state("deleting", intent="delete_collection")
        if state.get("phase") == "deleting" and state.get("intent") == "delete_collection":
            return state
        raise TextLexicalMigrationError(
            f"refusing collection deletion while durable state is phase={state.get('phase')!r}, intent={state.get('intent')!r}"
        )

    def fence(self, *, writes_paused: bool) -> dict[str, Any]:
        if not writes_paused:
            raise TextLexicalMigrationError("--writes-paused acknowledgement is required before establishing a migration fence")
        state = self.state()
        if state is not None:
            if state.get("generation") != self.generation:
                if state.get("phase") != "complete":
                    raise TextLexicalMigrationError("existing fence uses a different lexical generation")
                return self._write_state(
                    "fenced",
                    writes_paused_acknowledged=True,
                    previous_generation=state.get("generation"),
                    counts=None,
                    error=None,
                )
            if state.get("phase") == "complete":
                raise TextLexicalMigrationError("migration is already complete; refuse to silently re-fence")
            return state
        # This state is intentionally written before schema changes/backfill.
        return self._write_state("fenced", writes_paused_acknowledged=True)

    @staticmethod
    def _version_tuple(value: Any) -> tuple[int, int, int] | None:
        """Parse Qdrant's stable ``major.minor.patch`` server version."""
        match = re.match(r"^(\d+)\.(\d+)(?:\.(\d+))?", str(value or ""))
        if not match:
            return None
        return tuple(int(part or 0) for part in match.groups())

    def server_capability(self) -> dict[str, Any]:
        """Report whether this server can add a named vector to a collection.

        Qdrant 1.18 introduced the dedicated create-vector-name API.  Older
        servers accept ``update_collection`` only for names that already
        exist, so attempting a legacy backfill against them would fence a
        collection and then fail before any useful work can begin.
        """
        try:
            version = str(self.client.info().version)
        except Exception as exc:
            raise TextLexicalMigrationError("could not determine Qdrant server version before migration") from exc
        parsed = self._version_tuple(version)
        compatible = parsed is not None and parsed >= MIN_CREATE_NAMED_VECTOR_VERSION
        return {
            "version": version,
            "minimum_version": ".".join(str(part) for part in MIN_CREATE_NAMED_VECTOR_VERSION),
            "compatible": compatible,
            "reason": None
            if compatible
            else "Qdrant 1.18+ is required to add text_lexical; upgrade Qdrant or use an explicitly designed blue/green migration",
        }

    def require_named_vector_creation_capability(self) -> None:
        capability = self.server_capability()
        if not capability["compatible"]:
            raise TextLexicalMigrationError(str(capability["reason"]))

    @staticmethod
    def _sparse_vector_params():
        return models.SparseVectorParams(
            index=models.SparseIndexParams(on_disk=True),
            modifier=models.Modifier.IDF,
        )

    @staticmethod
    def _sparse_vector(values: Any):
        return models.SparseVector(indices=list(values.indices), values=list(values.values or []))

    @staticmethod
    def _sparse_vector_names(info: Any) -> set[str]:
        params = getattr(getattr(info, "config", None), "params", None)
        sparse = getattr(params, "sparse_vectors", None)
        if isinstance(sparse, dict):
            return set(sparse)
        return set()

    @staticmethod
    def _payload_schema(info: Any) -> dict[str, Any]:
        schema = getattr(info, "payload_schema", None)
        if isinstance(schema, dict):
            return schema
        return {}

    @staticmethod
    def _schema_type_value(value: Any) -> str | None:
        """Return Qdrant's declared payload type across client response forms."""
        if isinstance(value, str):
            return value.lower()
        data_type = getattr(value, "data_type", None)
        if data_type is not None:
            return TextLexicalMigrator._schema_type_value(data_type)
        enum_value = getattr(value, "value", None)
        if isinstance(enum_value, str):
            return enum_value.lower()
        if isinstance(value, dict):
            return TextLexicalMigrator._schema_type_value(value.get("data_type") or value.get("type"))
        return None

    @classmethod
    def _marker_index_is_keyword(cls, info: Any) -> bool:
        # Qdrant client versions expose payload schemas as a direct enum/string
        # or as PayloadIndexInfo(data_type=PayloadSchemaType.KEYWORD, ...).
        marker = cls._payload_schema(info).get(TEXT_LEXICAL_GENERATION_FIELD)
        return cls._schema_type_value(marker) == models.PayloadSchemaType.KEYWORD.value

    @staticmethod
    def _lexical_sparse_config(info: Any) -> Any:
        params = getattr(getattr(info, "config", None), "params", None)
        sparse = getattr(params, "sparse_vectors", None)
        return sparse.get(TEXT_LEXICAL_VECTOR_NAME) if isinstance(sparse, dict) else None

    @classmethod
    def _schema_compatible(cls, info: Any) -> bool:
        config = cls._lexical_sparse_config(info)
        if config is None:
            return False
        modifier = getattr(config, "modifier", None)
        index = getattr(config, "index", None)
        return modifier == models.Modifier.IDF and getattr(index, "on_disk", None) is True

    def schema_ready(self) -> bool:
        info = self.client.get_collection(self.collection_name)
        return self._schema_compatible(info) and self._marker_index_is_keyword(info)

    def ensure_schema(self) -> None:
        """Create only the ordinary collection's lexical schema and marker index."""
        info = self.client.get_collection(self.collection_name)
        lexical_config = self._lexical_sparse_config(info)
        if lexical_config is None:
            self.client.create_vector_name(
                collection_name=self.collection_name,
                vector_name=TEXT_LEXICAL_VECTOR_NAME,
                vector_name_config=models.SparseVectorNameConfig(
                    sparse=models.SparseVectorConfig(modifier=models.Modifier.IDF)
                ),
                wait=True,
            )
            # The create-vector-name API establishes the name.  Configure the
            # newly-existing sparse vector separately so its disk/index contract
            # remains identical to newly-created ordinary collections.
            self.client.update_collection(
                collection_name=self.collection_name,
                sparse_vectors_config={TEXT_LEXICAL_VECTOR_NAME: self._sparse_vector_params()},
            )
        elif not self._schema_compatible(info):
            raise TextLexicalMigrationError("existing text_lexical sparse schema is incompatible with the required IDF/on-disk contract")
        elif TEXT_LEXICAL_GENERATION_FIELD in self._payload_schema(info) and not self._marker_index_is_keyword(info):
            raise TextLexicalMigrationError("existing text lexical generation-marker payload index is not KEYWORD")
        # Keyword markers make exact readiness counts a server-side operation.
        self.client.create_payload_index(
            collection_name=self.collection_name,
            field_name=TEXT_LEXICAL_GENERATION_FIELD,
            field_schema=models.PayloadSchemaType.KEYWORD,
            wait=True,
        )

    def initialize_empty_collection(self) -> MigrationCounts:
        """Mark a newly-created, empty ordinary collection ready for runtime.

        A short durable ``initializing`` fence closes the race between the exact
        zero count and the complete state.  It deliberately stays fenced on an
        error; an operator must investigate rather than allowing an unknown
        collection to become query-ready.
        """
        state = self.state()
        if not (
            state
            and state.get("generation") == self.generation
            and state.get("intent") == "new_empty_collection"
            and state.get("phase") in {"creating", "failed"}
        ):
            raise TextLexicalMigrationError("empty-collection initialization requires durable new-collection intent")
        self._write_state("creating", intent="new_empty_collection", error=None)
        try:
            if not self.schema_ready():
                raise TextLexicalMigrationError("new collection text lexical schema or generation-marker payload index is not ready")
            counts = self.counts()
            if counts.total != 0 or counts.marked != 0 or counts.conflicting != 0:
                raise TextLexicalMigrationError(
                    f"refusing to initialize nonempty collection: total={counts.total}, marked={counts.marked}, conflicting={counts.conflicting}"
                )
            self._write_state("complete", intent="new_empty_collection", counts=counts.__dict__, error=None)
            return counts
        except Exception as exc:
            self._write_state("failed", intent="new_empty_collection", error=type(exc).__name__)
            raise

    def clear_state_after_collection_delete(self) -> None:
        """Remove only this collection's exact durable state record."""
        state = self.state()
        if not (state and state.get("phase") == "deleting" and state.get("intent") == "delete_collection"):
            raise TextLexicalMigrationError("state cleanup requires durable delete_collection intent")
        self.state_store.delete(self.state_name)

    def resume_collection_deletion(self, *, writes_paused: bool) -> bool:
        """Finish an already-recorded deletion without creating new intent.

        This is the operator recovery path for a process that failed after
        recording ``delete_collection`` intent.  It is deliberately unable to
        initiate deletion, and it retains the durable fence on every failure.
        """
        if not writes_paused:
            raise TextLexicalMigrationError("--writes-paused acknowledgement is required before resuming collection deletion")
        state = self.state()
        if not (
            state
            and state.get("generation") == self.generation
            and state.get("phase") == "deleting"
            and state.get("intent") == "delete_collection"
        ):
            raise TextLexicalMigrationError("collection deletion recovery requires exact deleting/delete_collection state")
        existed = bool(self.client.collection_exists(collection_name=self.collection_name))
        if existed:
            self.client.delete_collection(collection_name=self.collection_name)
        self.clear_state_after_collection_delete()
        return existed

    def _filter_marked(self):
        return models.Filter(
            must=[
                models.FieldCondition(
                    key=TEXT_LEXICAL_GENERATION_FIELD,
                    match=models.MatchValue(value=self.generation),
                )
            ]
        )

    def _filter_conflicting(self):
        return models.Filter(
            must=[
                models.FieldCondition(
                    key=TEXT_LEXICAL_GENERATION_FIELD,
                    match=models.MatchExcept(**{"except": [self.generation]}),
                )
            ]
        )

    def _filter_pending(self):
        return models.Filter(
            must_not=[
                models.FieldCondition(
                    key=TEXT_LEXICAL_GENERATION_FIELD,
                    match=models.MatchValue(value=self.generation),
                )
            ]
        )

    def counts(self) -> MigrationCounts:
        return MigrationCounts(
            total=int(self.client.count(collection_name=self.collection_name, exact=True).count),
            marked=int(self.client.count(collection_name=self.collection_name, count_filter=self._filter_marked(), exact=True).count),
            conflicting=int(self.client.count(collection_name=self.collection_name, count_filter=self._filter_conflicting(), exact=True).count),
        )

    def status(self) -> dict[str, Any]:
        state = self.state()
        capability = self.server_capability()
        counts = self.counts()
        return {
            "state": state,
            "server": capability,
            "counts": {"total": counts.total, "marked": counts.marked, "conflicting": counts.conflicting, "complete": counts.complete},
        }

    def _next_pending_batch(self, batch_size: int) -> list[Any]:
        # Never retain a scroll cursor while mutating the selection filter.  A
        # completed batch becomes ineligible, then the next scan starts anew.
        points, _unused_offset = self.client.scroll(
            collection_name=self.collection_name,
            scroll_filter=self._filter_pending(),
            limit=batch_size,
            with_payload=True,
            with_vectors=False,
        )
        return list(points)

    def _backfill_point(self, point: Any) -> None:
        payload = dict(getattr(point, "payload", None) or {})
        # A chunk row without evidence text carries no text similarity vector (PB-3): only the
        # marker is stamped, so a title-only lexical vector is never written.
        without_text = is_chunk_row(payload) and not row_has_evidence_text(payload)
        if without_text:
            vector = models.SparseVector(indices=[], values=[])
        else:
            with payload_language(payload):  # F-Q-15: the point's dataset language, not the process default
                vector = self._sparse_vector(self.vector_builder(payload))
        # A chunk carrying none of the tokenized lexical source fields encodes
        # to an empty sparse vector.  That is ordinary: a GraphRAG artifact
        # chunk holds only raw serialized content.  update_vectors rejects an
        # empty vector with 422, while the writer path stores one through
        # upsert, so skip only the vector write and still mark the point.  For
        # retrieval the two are equivalent -- an absent named vector and an
        # empty one both match nothing.
        if vector.indices:
            self.client.update_vectors(
                collection_name=self.collection_name,
                points=[models.PointVectors(id=point.id, vector={TEXT_LEXICAL_VECTOR_NAME: vector})],
                wait=True,
            )
        # Do not combine this with update_vectors: crash safety relies on an
        # absent marker causing a deterministic retry rather than false-ready.
        self.client.set_payload(
            collection_name=self.collection_name,
            payload={TEXT_LEXICAL_GENERATION_FIELD: self.generation},
            points=[point.id],
            wait=True,
        )

    def apply(self, *, batch_size: int, writes_paused: bool, resume: bool = False) -> MigrationCounts:
        if not isinstance(batch_size, int) or isinstance(batch_size, bool) or batch_size <= 0:
            raise TextLexicalMigrationError("batch_size must be a positive integer")
        # This must happen before the durable fence: Qdrant < 1.18 cannot add
        # the required vector name and should leave both SQL and Qdrant intact.
        self.require_named_vector_creation_capability()
        state = self.fence(writes_paused=writes_paused)
        if state.get("phase") == "failed" and not resume:
            raise TextLexicalMigrationError("migration previously failed; use the explicit resume workflow after investigating")
        if state.get("phase") == "validated":
            return self.verify()
        if state.get("phase") == "complete":
            raise TextLexicalMigrationError("migration is complete; refuse to write")
        try:
            self.ensure_schema()
            self._write_state("backfilling", writes_paused_acknowledged=True)
            while points := self._next_pending_batch(batch_size):
                for point in points:
                    self._backfill_point(point)
                self._write_state("backfilling", writes_paused_acknowledged=True)
            counts = self.verify()
            self._write_state("validated", writes_paused_acknowledged=True, counts=counts.__dict__)
            return counts
        except Exception as exc:
            # Remain fenced; never convert an uncertain run into an unfenced
            # collection.  The stored error is deliberately terse/no secrets.
            self._write_state("failed", writes_paused_acknowledged=True, error=type(exc).__name__)
            raise

    def verify(self) -> MigrationCounts:
        if not self.schema_ready():
            raise TextLexicalMigrationError("text lexical schema or generation-marker payload index is not ready")
        counts = self.counts()
        if not counts.complete:
            raise TextLexicalMigrationError(
                f"lexical migration is incomplete: total={counts.total}, marked={counts.marked}, conflicting={counts.conflicting}"
            )
        return counts

    def complete(self, *, writes_paused: bool) -> MigrationCounts:
        if not writes_paused:
            raise TextLexicalMigrationError("--writes-paused acknowledgement is required before completing a migration")
        state = self.state()
        if state is None or state.get("phase") not in {"validated", "complete"}:
            raise TextLexicalMigrationError("complete requires a previously validated, still-fenced migration")
        counts = self.verify()  # Fresh exact read protects against later legacy writes.
        if state.get("phase") != "complete":
            self._write_state("complete", writes_paused_acknowledged=True, counts=counts.__dict__)
        return counts


def is_text_lexical_runtime_ready(
    client: Any,
    collection_name: str,
    *,
    state_store: MigrationStateStore | None = None,
    generation: str = TEXT_LEXICAL_GENERATION,
) -> bool:
    """Fail closed unless SQL state and Qdrant schema agree for this generation.

    This is the runtime readiness hook for the connector.  It intentionally
    performs no point counts: exact counts remain an offline migration concern.
    """
    if not is_ordinary_text_collection(collection_name):
        return False
    try:
        migrator = TextLexicalMigrator(
            client,
            collection_name,
            state_store=state_store,
            generation=generation,
        )
        state = migrator.state()
        return bool(state and state.get("phase") == "complete" and state.get("generation") == generation and migrator.schema_ready())
    except Exception:
        return False
