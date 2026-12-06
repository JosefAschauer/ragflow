#
#  Copyright 2024 The InfiniFlow Authors. All Rights Reserved.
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
import copy
import json
import logging
from datetime import datetime

from peewee import JOIN, fn

from api.constants import DATASET_NAME_LIMIT
from api.db import TenantPermission
from api.db.db_models import DB, Document, Knowledgebase, Tenant, User, UserCanvas
from api.db.joint_services.tenant_model_service import get_composite_model_name_by_ids
from api.db.services import duplicate_name
from api.db.services.common_service import CommonService, retry_db_operation, retry_deadlock_operation
from api.db.services.user_service import TenantService
from api.utils.api_utils import get_data_error_result, get_parser_config
from common.constants import StatusEnum
from common.misc_utils import get_uuid
from common.time_utils import current_timestamp, datetime_format


def _base_model_name(embd_id: str) -> str:
    """Return the base model name by stripping provider/instance suffix from an embd_id."""
    parts = embd_id.rsplit("@", 2)
    return parts[0]


def _kb_embedding_base_name(kb, resolved_names) -> str:
    """Resolve a dataset's embedding reference to its base model name.

    ``tenant_embd_id`` — or ``embd_id`` itself when it stores a raw
    tenant_model id — is resolved through ``resolved_names`` (id to
    ``model@instance@provider``). An id that no longer resolves falls back to
    the composite base name when ``embd_id`` holds one, otherwise to the id
    itself so only exact matches group together.
    """
    embd_id = (kb.embd_id or "").strip()
    ref = (getattr(kb, "tenant_embd_id", None) or "").strip()
    if not ref and "@" not in embd_id:
        ref = embd_id
    if not ref:
        return _base_model_name(embd_id)
    composite = resolved_names.get(ref)
    if composite:
        return _base_model_name(composite)
    if embd_id and embd_id != ref:
        return _base_model_name(embd_id)
    return ref


def validate_dataset_embedding_models(kbs):
    """Validate that all given datasets use the same embedding model (or all use none).

    Embedding references are resolved through tenant_model first, so datasets
    storing a raw tenant_model id and datasets storing a legacy
    ``model@instance@provider`` composite compare equal when they point at the
    same model.

    Returns an error message string on failure, or ``None`` on success.
    """
    # Either all datasets have an embedding model, or none do. Mixing is not allowed.
    embd_ids = [kb.embd_id for kb in kbs if kb.embd_id]
    has_embd = len(embd_ids) > 0
    if has_embd and len(embd_ids) != len(kbs):
        return "Cannot search across datasets where some have embedding models and others do not."
    if has_embd:
        candidates = []
        for kb in kbs:
            if not kb.embd_id:
                continue
            ref = (getattr(kb, "tenant_embd_id", None) or "").strip()
            if not ref and "@" not in kb.embd_id:
                ref = kb.embd_id.strip()
            if ref:
                candidates.append(ref)
        try:
            resolved_names = get_composite_model_name_by_ids(candidates)
        except Exception:  # noqa: BLE001 - resolution is best-effort; unresolvable ids keep their raw value
            resolved_names = {}
        embd_nms = {_kb_embedding_base_name(kb, resolved_names) for kb in kbs if kb.embd_id}
        if len(embd_nms) > 1:
            return f"Datasets use different embedding models: {[kb.embd_id for kb in kbs]}"
    return None


class GenerationMoved(Exception):
    """RC-267: the vision generation bump's compare-and-set matched no row; the transaction rolls back."""

    MESSAGE = "The dataset's settings changed concurrently; nothing was saved. Retry."


class KnowledgebaseService(CommonService):
    """Service class for managing dataset operations.

    This class extends CommonService to provide specialized functionality for dataset
    management, including document parsing status tracking, access control, and configuration
    management. It handles operations such as listing, creating, updating, and deleting
    knowledge bases, as well as managing their associated documents and permissions.

    The class implements a comprehensive set of methods for:
    - Document parsing status verification
    - Knowledge base access control
    - Parser configuration management
    - Tenant-based dataset organization

    Attributes:
        model: The Knowledgebase model class for database operations.
    """

    model = Knowledgebase

    @classmethod
    @DB.connection_context()
    def get_structure_published(cls, kb_id: str) -> list[dict]:
        """The published dataset structure pairs of ``kb_id`` (invariant 230), read fresh from the KB row.

        Each entry is ``{"template_id", "compile_kwd", "kind"}``. A missing KB or an unset column reads as ``[]``; a
        database error raises."""
        row = cls.model.select(cls.model.structure_published).where(cls.model.id == kb_id).first()
        raw = row.structure_published if row else None
        if not raw:
            return []
        try:
            entries = json.loads(raw)
        except (TypeError, ValueError):
            logging.warning("structure_published of kb=%s is not JSON; reading it as empty", kb_id)
            return []
        if not isinstance(entries, list):
            return []
        return [e for e in entries if isinstance(e, dict) and e.get("template_id") and e.get("compile_kwd")]

    @classmethod
    @DB.connection_context()
    def set_structure_published(cls, kb_id: str, entries: list[dict]) -> None:
        """Replace the published dataset structure pairs of ``kb_id``. Callers hold the KB structure lease
        (invariant 230)."""
        cls.model.update(structure_published=json.dumps(entries, ensure_ascii=False)).where(cls.model.id == kb_id).execute()

    @classmethod
    def _visibility_and_status_filter(cls, joined_tenant_ids, user_id):
        """
        Build a Peewee filter expression representing knowledgebase visibility
        for a given user, combined with a valid-status constraint.

        Visibility rules:
        - Team KBs (`permission == TenantPermission.TEAM`) owned by any tenant in `joined_tenant_ids`
        - KBs owned by the current user (`tenant_id == user_id`)
        Always constrained to `StatusEnum.VALID`.
        """
        return ((cls.model.tenant_id.in_(joined_tenant_ids) & (cls.model.permission == TenantPermission.TEAM.value)) | (cls.model.tenant_id == user_id)) & (cls.model.status == StatusEnum.VALID.value)

    @classmethod
    @DB.connection_context()
    def accessible4deletion(cls, kb_id, user_id):
        """Check if a dataset can be deleted by a specific user.

        This method verifies whether a user has permission to delete a dataset
        by checking if they are the creator of that dataset.

        Args:
            kb_id (str): The unique identifier of the dataset to check.
            user_id (str): The unique identifier of the user attempting the deletion.

        Returns:
            bool: True if the user has permission to delete the dataset,
                  False if the user doesn't have permission or the dataset doesn't exist.

        Example:
            >>> KnowledgebaseService.accessible4deletion("kb123", "user456")
            True

        Note:
            - This method only checks creator permissions
            - A return value of False can mean either:
                1. The dataset doesn't exist
                2. The user is not the creator of the dataset
        """
        # Check if a dataset can be deleted by a user
        docs = cls.model.select(cls.model.id).where(cls.model.id == kb_id, cls.model.created_by == user_id).paginate(0, 1)
        docs = docs.dicts()
        if not docs:
            return False
        return True

    @classmethod
    @DB.connection_context()
    def is_parsed_done(cls, kb_id):
        # Check if all documents in the dataset have completed parsing
        #
        # Args:
        #     kb_id: Knowledge base ID
        #
        # Returns:
        #     If all documents are parsed successfully, returns (True, None)
        #     If any document is not fully parsed, returns (False, error_message)
        from api.db.services.document_service import DocumentService
        from common.constants import TaskStatus

        # Get dataset information
        kbs = cls.query(id=kb_id)
        if not kbs:
            return False, "Knowledge base not found"
        kb = kbs[0]

        # Get all documents in the dataset
        docs, _ = DocumentService.get_by_kb_id(kb_id, 1, 1000, "create_time", True, "", [], [])

        # Check parsing status of each document
        for doc in docs:
            # If document is being parsed, don't allow chat creation
            if doc["run"] == TaskStatus.RUNNING.value or doc["run"] == TaskStatus.CANCEL.value or doc["run"] == TaskStatus.FAIL.value:
                return False, f"Document '{doc['name']}' in dataset '{kb.name}' is still being parsed. Please wait until all documents are parsed before starting a chat."
            # If document is not yet parsed and has no chunks, don't allow chat creation
            if doc["run"] == TaskStatus.UNSTART.value and doc["chunk_num"] == 0:
                return False, f"Document '{doc['name']}' in dataset '{kb.name}' has not been parsed yet. Please parse all documents before starting a chat."

        return True, None

    @classmethod
    @DB.connection_context()
    def list_documents_by_ids(cls, kb_ids):
        # Get document IDs associated with given dataset IDs
        # Args:
        #     kb_ids: List of dataset IDs
        # Returns:
        #     List of document IDs
        doc_ids = cls.model.select(Document.id.alias("document_id")).join(Document, on=(cls.model.id == Document.kb_id)).where(cls.model.id.in_(kb_ids))
        doc_ids = list(doc_ids.dicts())
        doc_ids = [doc["document_id"] for doc in doc_ids]
        return doc_ids

    @classmethod
    @DB.connection_context()
    def get_by_tenant_ids(cls, joined_tenant_ids, user_id, page_number, items_per_page, orderby, desc, keywords, parser_id=None):
        # Get knowledge bases by tenant IDs with pagination and filtering
        # Args:
        #     joined_tenant_ids: List of tenant IDs
        #     user_id: Current user ID
        #     page_number: Page number for pagination
        #     items_per_page: Number of items per page
        #     orderby: Field to order by
        #     desc: Boolean indicating descending order
        #     keywords: Search keywords
        #     parser_id: Optional parser ID filter
        # Returns:
        #     Tuple of (knowledge_base_list, total_count)
        fields = [
            cls.model.id,
            cls.model.avatar,
            cls.model.name,
            cls.model.language,
            cls.model.description,
            cls.model.tenant_id,
            cls.model.permission,
            cls.model.doc_num,
            cls.model.token_num,
            cls.model.chunk_num,
            cls.model.parser_id,
            cls.model.embd_id,
            cls.model.parser_config,
            User.nickname,
            User.avatar.alias("tenant_avatar"),
            cls.model.update_time,
        ]
        if keywords:
            kbs = (
                cls.model.select(*fields)
                .join(User, on=(cls.model.tenant_id == User.id))
                .where(
                    cls._visibility_and_status_filter(joined_tenant_ids, user_id),
                    fn.LOWER(cls.model.name).contains(keywords.lower()),
                )
            )
        else:
            kbs = (
                cls.model.select(*fields)
                .join(User, on=(cls.model.tenant_id == User.id))
                .where(
                    cls._visibility_and_status_filter(joined_tenant_ids, user_id),
                )
            )
        if parser_id:
            kbs = kbs.where(cls.model.parser_id == parser_id)
        if desc:
            kbs = kbs.order_by(cls.model.getter_by(orderby).desc())
        else:
            kbs = kbs.order_by(cls.model.getter_by(orderby).asc())

        count = kbs.count()

        if page_number and items_per_page:
            kbs = kbs.paginate(page_number, items_per_page)

        return list(kbs.dicts()), count

    @classmethod
    @DB.connection_context()
    def get_all_kb_by_tenant_ids(cls, tenant_ids, user_id):
        # will get all permitted kb, be cautious.
        fields = [
            cls.model.name,
            cls.model.avatar,
            cls.model.language,
            cls.model.permission,
            cls.model.doc_num,
            cls.model.token_num,
            cls.model.chunk_num,
            cls.model.status,
            cls.model.create_date,
            cls.model.update_date,
        ]
        # find team kb and owned kb
        kbs = cls.model.select(*fields).where(cls._visibility_and_status_filter(tenant_ids, user_id))
        # sort by create_time asc
        kbs = kbs.order_by(cls.model.create_time.asc())
        # maybe cause slow query by deep paginate, optimize later.
        offset, limit = 0, 50
        res = []
        while True:
            kb_batch = kbs.offset(offset).limit(limit)
            _temp = list(kb_batch.dicts())
            if not _temp:
                break
            res.extend(_temp)
            offset += limit
        return res

    @classmethod
    @DB.connection_context()
    def get_kb_ids(cls, tenant_id):
        # Get all dataset IDs for a tenant
        # Args:
        #     tenant_id: Tenant ID
        # Returns:
        #     List of dataset IDs
        fields = [
            cls.model.id,
        ]
        kbs = cls.model.select(*fields).where(cls.model.tenant_id == tenant_id)
        kb_ids = [kb.id for kb in kbs]
        return kb_ids

    @classmethod
    @DB.connection_context()
    def get_detail(cls, kb_id):
        # Get detailed information about a dataset
        # Args:
        #     kb_id: Knowledge base ID
        # Returns:
        #     Dictionary containing dataset details
        fields = [
            cls.model.id,
            cls.model.embd_id,
            cls.model.avatar,
            cls.model.name,
            cls.model.language,
            cls.model.description,
            cls.model.permission,
            cls.model.doc_num,
            cls.model.token_num,
            cls.model.chunk_num,
            cls.model.parser_id,
            cls.model.pipeline_id,
            UserCanvas.title.alias("pipeline_name"),
            UserCanvas.avatar.alias("pipeline_avatar"),
            cls.model.parser_config,
            cls.model.pagerank,
            cls.model.graphrag_task_id,
            cls.model.graphrag_task_finish_at,
            cls.model.raptor_task_id,
            cls.model.raptor_task_finish_at,
            cls.model.mindmap_task_id,
            cls.model.mindmap_task_finish_at,
            cls.model.wiki_task_id,
            cls.model.wiki_task_finish_at,
            cls.model.skill_task_id,
            cls.model.skill_task_finish_at,
            cls.model.structure_graph_task_id,
            cls.model.structure_graph_task_finish_at,
            cls.model.structure_mindmap_task_id,
            cls.model.structure_mindmap_task_finish_at,
            cls.model.timeline_task_id,
            cls.model.timeline_task_finish_at,
            cls.model.session_graph_task_id,
            cls.model.session_graph_task_finish_at,
            cls.model.session_essence_task_id,
            cls.model.session_essence_task_finish_at,
            cls.model.structure_task_id,
            cls.model.structure_task_finish_at,
            cls.model.create_time,
            cls.model.update_time,
        ]
        kbs = (
            cls.model.select(*fields)
            .join(UserCanvas, on=(cls.model.pipeline_id == UserCanvas.id), join_type=JOIN.LEFT_OUTER)
            .where((cls.model.id == kb_id), (cls.model.status == StatusEnum.VALID.value))
            .dicts()
        )
        if not kbs:
            return None
        return kbs[0]

    @classmethod
    @DB.connection_context()
    def get_vision_generation(cls, kb_id):
        """RC-267 (invariant 291): the dataset's current ``vision_generation``, read strictly: a database error
        propagates (never a silent 0), and ``None`` means the row is gone. Not for use inside an open transaction
        (the connection context closes on exit); a transaction reads the column in its own locked select."""
        row = cls.model.select(cls.model.vision_generation).where(cls.model.id == kb_id).first()
        return None if row is None else int(row.vision_generation)

    @classmethod
    @DB.connection_context()
    def get_vision_state(cls, kb_id):
        """RC-267: ``(parser_config, vision_generation)`` of the dataset in one strict select (errors propagate),
        ``None`` when the row is gone. For a task-row creator: the stamp and the settings it decides on come from
        the same read."""
        row = cls.model.select(cls.model.parser_config, cls.model.vision_generation).where(cls.model.id == kb_id).first()
        return None if row is None else (row.parser_config or {}, int(row.vision_generation))

    @classmethod
    def lock_dataset_for_update(cls, kb_id):
        """RC-267: inside a transaction, the dataset row FOR UPDATE (primary key) with the columns a settings save
        decides on. ``None``: no such row."""
        return (cls.model.select(cls.model.id, cls.model.name, cls.model.tenant_id, cls.model.parser_config, cls.model.vision_generation)
                .where(cls.model.id == kb_id).for_update().first())

    @classmethod
    def write_locked_dataset(cls, kb_id, data, bump_from=None):
        """RC-267 (invariant 291): the row write of a settings save, inside the caller's transaction after
        ``lock_dataset_for_update``. ``bump_from``: the generation read under the lock; the write then also sets
        ``vision_generation = vision_generation + 1``, conditional on it (compare-and-set). Returns the row count."""
        if bump_from is None:
            return cls.update_by_id_in_transaction(kb_id, data)
        data = dict(data)
        data["update_time"] = current_timestamp()
        data["update_date"] = datetime_format(datetime.now())
        prepare_update = getattr(DB, "prepare_update_by_id", None)
        if prepare_update is not None:
            data = prepare_update(cls.model, kb_id, data)
        data[cls.model.vision_generation] = cls.model.vision_generation + 1
        return cls.model.update(data).where((cls.model.id == kb_id) & (cls.model.vision_generation == bump_from)).execute()

    @classmethod
    def update_dataset_locked(cls, kb_id, data, prepare):
        """RC-267: the row write of a settings save without a name change, decided on the locked row. ``prepare(row)``
        (called under the dataset row lock) returns ``(data, refusal, bump_from)``. Returns ``(rows, refusal, row)``;
        a refusal or a compare-and-set miss writes nothing (the transaction rolls back)."""
        if DB.in_transaction():
            raise RuntimeError("a dataset settings save must be the outermost transaction")
        try:
            with DB.connection_context():
                with DB.atomic():
                    row = cls.lock_dataset_for_update(kb_id)
                    if row is None:
                        return 0, None, None
                    data, refusal, bump_from = prepare(row, dict(data))
                    if refusal:
                        return 0, refusal, row
                    rows = cls.write_locked_dataset(kb_id, data, bump_from=bump_from)
                    if bump_from is not None and rows != 1:
                        raise GenerationMoved()
                    return rows, None, row
        except GenerationMoved:
            return 0, GenerationMoved.MESSAGE, None

    @classmethod
    def current_vision_collections(cls, names):
        """RC-267: of the vision collection ``names`` (an operator script's ``*_vision`` listing), the ones a writer may
        still touch: every legacy tenant-wide name, and each per-dataset name whose generation is its dataset's current
        one (one strict select). An older generation or a gone dataset is the sweep's; anything unparseable is left out."""
        from rag.utils.vision_rag import parse_vision_collection_name

        parsed = {name: parse_vision_collection_name(name) for name in names}
        current = cls.get_vision_generations([p["kb_id"] for p in parsed.values() if p["kind"] == "per_kb"])
        return [name for name, p in parsed.items()
                if p["kind"] == "legacy" or (p["kind"] == "per_kb" and current.get(p["kb_id"]) == p["generation"])]

    @classmethod
    @DB.connection_context()
    def get_vision_generations(cls, kb_ids):
        """RC-267: ``{kb_id: vision_generation}`` for the rows that exist, one strict select (errors propagate)."""
        ids = list(dict.fromkeys(k for k in (kb_ids or []) if k))
        if not ids:
            return {}
        return {row.id: int(row.vision_generation) for row in cls.model.select(cls.model.id, cls.model.vision_generation).where(cls.model.id.in_(ids))}

    @classmethod
    def patch_parser_config(cls, kb_id, mutate):
        """RC-346 (D-D): change ``parser_config`` on the row-locked current value, so a save that commits between a
        caller's earlier read and this write is kept.

        ``mutate(config) -> dict | None`` gets a deep copy of the locked config (a falsy stored value reads as ``{}``)
        and returns the new config, or ``None`` for "no change" (nothing is written). It must be pure and idempotent
        up to list order: a retry after a lost commit reply runs it again on a fresh read.

        Returns ``(rows, config)``: ``(0, None)`` when the row is missing, ``(0, config)`` when nothing changed,
        ``(rows_written, new)`` after a write. ``config`` is always a copy, never the stored object.

        Must be the outermost transaction of the calling thread (a savepoint, a connection-context exit under an open
        transaction and a retry inside an aborted outer transaction are all wrong): refused with ``RuntimeError``
        before any connection is touched. Record: docs/develop/audits/prodbug_round4_20261025/dd_parser_config_patch_20261129.md."""
        if DB.in_transaction():
            raise RuntimeError("patch_parser_config must not run inside an open transaction")
        return cls._patch_parser_config_locked(kb_id, mutate)

    @classmethod
    @retry_db_operation
    @DB.connection_context()
    def _patch_parser_config_locked(cls, kb_id, mutate):
        return cls._patch_parser_config_txn(kb_id, mutate)

    @classmethod
    def _patch_parser_config_txn(cls, kb_id, mutate):
        with DB.atomic():
            row = Knowledgebase.select(Knowledgebase.id, Knowledgebase.parser_config).where(Knowledgebase.id == kb_id).for_update().first()
            if row is None:
                return 0, None
            stored = row.parser_config or {}
            if not isinstance(stored, dict):
                raise TypeError(f"dataset({kb_id}) parser_config is not a JSON object: {type(stored).__name__}")
            current = copy.deepcopy(stored)
            new = mutate(copy.deepcopy(current))
            if new is None:
                return 0, current
            rows = cls.update_by_id_in_transaction(kb_id, {"parser_config": new})
            return rows, copy.deepcopy(new)

    @classmethod
    def enable_parser_config_section(cls, kb_id, section, flag, defaults):
        """RC-346: the RAPTOR/GraphRAG task start. ``defaults`` (``{section: {...}}``) is applied only when the
        row-locked config does not already have ``config[section][flag]`` true, so a concurrent save of that section
        (a custom prompt, say) is not replaced by the defaults. Returns ``patch_parser_config``'s ``(rows, config)``."""

        def _enable(locked):
            if (locked.get(section) or {}).get(flag, False):
                return None
            locked.update(copy.deepcopy(defaults))
            return locked

        return cls.patch_parser_config(kb_id, _enable)

    @classmethod
    def update_parser_config(cls, id, config):
        # Update parser configuration for a dataset
        # Args:
        #     id: Knowledge base ID
        #     config: New parser configuration
        # RC-346: merged on the row-locked current config (patch_parser_config), not on an unlocked earlier read.

        def dfs_update(old, new):
            # Deep update of nested configuration
            for k, v in new.items():
                if k not in old:
                    old[k] = v
                    continue
                if isinstance(v, dict) and isinstance(old[k], dict):
                    dfs_update(old[k], v)
                elif isinstance(v, list) and isinstance(old[k], list):
                    old[k] = list(set(old[k] + v))
                else:
                    old[k] = v

        def _merge(locked):
            dfs_update(locked, copy.deepcopy(config))
            return locked

        _rows, merged = cls.patch_parser_config(id, _merge)
        if merged is None:
            raise LookupError(f"dataset({id}) not found.")

    @classmethod
    def delete_field_map(cls, id):
        # RC-346: popped on the row-locked current config (patch_parser_config).
        def _pop(locked):
            if "field_map" not in locked:
                return None
            locked.pop("field_map")
            return locked

        _rows, config = cls.patch_parser_config(id, _pop)
        if config is None:
            raise LookupError(f"dataset({id}) not found.")

    @classmethod
    @DB.connection_context()
    def get_field_map(cls, ids):
        # Get field mappings for knowledge bases
        # Args:
        #     ids: List of dataset IDs
        # Returns:
        #     Dictionary of field mappings
        conf = {}
        for k in cls.get_by_ids(ids):
            if k.parser_config and "field_map" in k.parser_config:
                conf.update(k.parser_config["field_map"])
        return conf

    @classmethod
    @DB.connection_context()
    def get_by_name(cls, kb_name, tenant_id):
        # Get dataset by name and tenant ID
        # Args:
        #     kb_name: Knowledge base name
        #     tenant_id: Tenant ID
        # Returns:
        #     Tuple of (exists, knowledge_base)
        kb = cls.model.select().where((cls.model.name == kb_name) & (cls.model.tenant_id == tenant_id) & (cls.model.status == StatusEnum.VALID.value))
        if kb:
            return True, kb[0]
        return False, None

    @classmethod
    @DB.connection_context()
    def get_all_ids(cls):
        # Get all dataset IDs
        # Returns:
        #     List of all dataset IDs
        return [m["id"] for m in cls.model.select(cls.model.id).dicts()]

    @classmethod
    @DB.connection_context()
    def create_with_name(cls, *, name: str, tenant_id: str, parser_id: str | None = None, **kwargs):
        """Create a dataset (knowledgebase) by name with kb_app defaults.

        This encapsulates the creation logic used in kb_app.create so other callers
        (including RESTFul endpoints) can reuse the same behavior.

        Returns:
            (ok: bool, model_or_msg): On success, returns (True, Knowledgebase model instance);
                                      on failure, returns (False, error_message).
        """
        # Validate name
        if not isinstance(name, str):
            return False, get_data_error_result(message="Dataset name must be string.")
        dataset_name = name.strip()
        if dataset_name == "":
            return False, get_data_error_result(message="dataset name can't be empty")
        if len(dataset_name.encode("utf-8")) > DATASET_NAME_LIMIT:
            return False, get_data_error_result(message=f"Dataset name length is {len(dataset_name)} which is large than {DATASET_NAME_LIMIT}")

        # Deduplicate name within tenant
        dataset_name = duplicate_name(
            cls.query,
            name=dataset_name,
            tenant_id=tenant_id,
            status=StatusEnum.VALID.value,
        )

        # Verify tenant exists
        ok, _t = TenantService.get_by_id(tenant_id)
        if not ok:
            return False, get_data_error_result(message="Tenant not found.")

        # Build payload
        kb_id = get_uuid()
        payload = {
            **kwargs,  # Includes optional fields such as description, language, permission, avatar, parser_config, etc.
            # Server-owned identity: set after kwargs so a request can never override it.
            "id": kb_id,
            "name": dataset_name,
            "tenant_id": tenant_id,
            "created_by": tenant_id,
            "parser_id": (parser_id or "naive"),
        }

        # Update parser_config (always override with validated default/merged config)
        payload["parser_config"] = get_parser_config(parser_id, kwargs.get("parser_config"))
        if not (payload["parser_config"].get("llm_id") or payload["parser_config"].get("tenant_llm_id")):
            payload["parser_config"]["llm_id"] = _t.llm_id

        return True, payload

    # ------------------------------------------------------------------------------------------------------------
    # RC-172 G-1: a dataset name is unique per tenant because both writers of the name (create, rename) check and
    # write under the tenant's row lock (``SELECT ... FROM tenant WHERE id = ? FOR UPDATE``, primary key). The tenant
    # row is the outermost lock: it is taken before the knowledgebase row, and no transaction that holds a
    # Knowledgebase, Document or File lock asks for it. The name check is a plain read and comes after the lock, so
    # its REPEATABLE READ snapshot contains every name the previous holder committed.
    # ------------------------------------------------------------------------------------------------------------

    @staticmethod
    def lock_tenant_for_dataset_names(tenant_id) -> bool:
        """Inside a transaction, before any plain read: lock the tenant row. ``False``: no such tenant (a locking
        read that finds no row serialises nothing, so the caller must not write a name)."""
        return Tenant.select(Tenant.id).where(Tenant.id == tenant_id).for_update().first() is not None

    @classmethod
    def dataset_name_taken_query(cls, tenant_id, name, exclude_id=None):
        """Another valid dataset of the tenant has this name. The database compares the name (its collation is case-
        and accent-insensitive on MySQL), so a rename excludes its own row by id, never by name. Plain read."""
        cond = (cls.model.tenant_id == tenant_id) & (cls.model.name == name) & (cls.model.status == StatusEnum.VALID.value)
        if exclude_id is not None:
            cond = cond & (cls.model.id != exclude_id)
        return cls.model.select(cls.model.id).where(cond)

    @classmethod
    @DB.connection_context()
    def dataset_name_taken(cls, tenant_id, name, exclude_id=None) -> bool:
        """The unlocked form of the name check, for a refusal before any store step."""
        return cls.dataset_name_taken_query(tenant_id, name, exclude_id).exists()

    @classmethod
    @retry_deadlock_operation()
    def save_with_unique_name(cls, payload: dict, requested_name: str | None = None):
        """RC-172 G-1: insert a dataset row under the tenant's row lock, with the name chosen there.

        ``requested_name`` is the validated name the caller asked for (``payload["name"]`` when omitted); the suffix
        rule of ``create_with_name`` runs again on it under the lock, so two concurrent creates never get one name and
        the result is the name an unraced create would get. Returns ``(True, name)`` or ``(False, message)``. Retried
        only when the database aborted the transaction as a deadlock victim (it is rolled back then)."""
        tenant_id = payload["tenant_id"]
        with DB.connection_context():
            with DB.atomic():
                if not cls.lock_tenant_for_dataset_names(tenant_id):
                    return False, "Tenant not found"
                name = duplicate_name(
                    lambda **kw: cls.dataset_name_taken_query(kw["tenant_id"], kw["name"]).exists(),
                    name=requested_name or payload["name"],
                    tenant_id=tenant_id,
                )
                cls.model(**{**payload, "name": name}).save(force_insert=True)
        return True, name

    @classmethod
    @DB.connection_context()
    def get_list(cls, joined_tenant_ids, user_id, page_number, items_per_page, orderby, desc, id, name, keywords, parser_id=None, ids=None):
        # Get list of knowledge bases with filtering and pagination
        # Args:
        #     joined_tenant_ids: List of tenant IDs
        #     user_id: Current user ID
        #     page_number: Page number for pagination
        #     items_per_page: Number of items per page
        #     orderby: Field to order by
        #     desc: Boolean indicating descending order
        #     id: Optional ID filter
        #     name: Optional name filter
        #     keywords: Optional keywords filter
        #     parser_id: Optional parser ID filter
        # Returns:
        #     List of knowledge bases
        #     Total count of knowledge bases
        kbs = cls.model.select()
        if id:
            kbs = kbs.where(cls.model.id == id)
        if ids:
            kbs = kbs.where(cls.model.id.in_(ids))
        if name:
            kbs = kbs.where(cls.model.name == name)
        if keywords:
            kbs = kbs.where(fn.LOWER(cls.model.name).contains(keywords.lower()))
        if parser_id:
            kbs = kbs.where(cls.model.parser_id == parser_id)

        kbs = kbs.where(cls._visibility_and_status_filter(joined_tenant_ids, user_id))

        if desc:
            kbs = kbs.order_by(cls.model.getter_by(orderby).desc())
        else:
            kbs = kbs.order_by(cls.model.getter_by(orderby).asc())

        total = kbs.count()
        kbs = kbs.paginate(page_number, items_per_page)

        return list(kbs.dicts()), total

    @classmethod
    @DB.connection_context()
    def get_accessible_ids(cls, joined_tenant_ids, user_id, ids):
        kbs = cls.model.select(cls.model.id).where(cls.model.id.in_(ids), cls._visibility_and_status_filter(joined_tenant_ids, user_id))
        return {kb.id for kb in kbs}

    @classmethod
    @DB.connection_context()
    def get_owner_filter(cls, joined_tenant_ids, user_id):
        owners = (
            cls.model.select(
                cls.model.tenant_id.alias("id"),
                User.nickname.alias("label"),
                fn.COUNT(cls.model.id).alias("count"),
            )
            .join(User, on=(cls.model.tenant_id == User.id))
            .where(cls._visibility_and_status_filter(joined_tenant_ids, user_id))
            .group_by(cls.model.tenant_id, User.nickname)
        )
        return list(owners.dicts())

    @classmethod
    @DB.connection_context()
    def accessible(cls, kb_id, user_id):
        # Check if a dataset is accessible by a user
        # Args:
        #     kb_id: Knowledge base ID
        #     user_id: User ID
        # Returns:
        #     Boolean indicating accessibility
        e, kb = cls.get_by_id(kb_id)
        if not e:
            return False

        if kb.status != StatusEnum.VALID.value:
            return False

        if kb.tenant_id == user_id:
            return True

        if kb.permission != TenantPermission.TEAM.value:
            return False

        joined_tenants = TenantService.get_joined_tenants_by_user_id(user_id)
        return any(tenant["tenant_id"] == kb.tenant_id for tenant in joined_tenants)

    @classmethod
    @DB.connection_context()
    def get_kb_by_id(cls, kb_id, user_id):
        # Get dataset by ID and user ID
        # Args:
        #     kb_id: Knowledge base ID
        #     user_id: User ID
        # Returns:
        #     List containing dataset information
        e, kb = cls.get_by_id(kb_id)
        if not e or not cls.accessible(kb_id, user_id):
            return []
        return [kb.to_dict()]

    @classmethod
    @DB.connection_context()
    def get_kb_by_name(cls, kb_name, user_id):
        # Get dataset by name and user ID
        # Args:
        #     kb_name: Knowledge base name
        #     user_id: User ID
        # Returns:
        #     List containing dataset information
        kbs = cls.query(name=kb_name, status=StatusEnum.VALID.value)
        for kb in kbs:
            if cls.accessible(kb.id, user_id):
                return [kb.to_dict()]
        return []

    @classmethod
    @DB.connection_context()
    def atomic_increase_doc_num_by_id(cls, kb_id):
        data = {}
        data["update_time"] = current_timestamp()
        data["update_date"] = datetime_format(datetime.now())
        data["doc_num"] = cls.model.doc_num + 1
        num = cls.model.update(data).where(cls.model.id == kb_id).execute()
        return num

    @classmethod
    @DB.connection_context()
    def update_document_number_in_init(cls, kb_id, doc_num):
        """
        Only use this function when init system
        """
        ok, kb = cls.get_by_id(kb_id)
        if not ok:
            return
        kb.doc_num = doc_num

        dirty_fields = kb.dirty_fields
        if cls.model._meta.combined.get("update_time") in dirty_fields:
            dirty_fields.remove(cls.model._meta.combined["update_time"])

        if cls.model._meta.combined.get("update_date") in dirty_fields:
            dirty_fields.remove(cls.model._meta.combined["update_date"])

        try:
            kb.save(only=dirty_fields)
        except ValueError as e:
            if str(e) == "no data to save!":
                pass  # that's OK
            else:
                raise e

    @classmethod
    @DB.connection_context()
    def decrease_document_num_in_delete(cls, kb_id, doc_num_info: dict):
        kb_row = cls.model.get_by_id(kb_id)
        if not kb_row:
            raise RuntimeError(f"kb_id {kb_id} does not exist")
        update_dict = {
            "doc_num": kb_row.doc_num - doc_num_info["doc_num"],
            "chunk_num": kb_row.chunk_num - doc_num_info["chunk_num"],
            "token_num": kb_row.token_num - doc_num_info["token_num"],
            "update_time": current_timestamp(),
            "update_date": datetime_format(datetime.now()),
        }
        return cls.model.update(update_dict).where(cls.model.id == kb_id).execute()

    @classmethod
    @DB.connection_context()
    def get_null_tenant_embd_id_row(cls):
        fields = [cls.model.id, cls.model.tenant_id, cls.model.embd_id]
        objs = cls.model.select(*fields).where(cls.model.tenant_embd_id.is_null())
        return list(objs)
