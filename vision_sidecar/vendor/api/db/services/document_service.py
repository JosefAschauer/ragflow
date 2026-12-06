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
import asyncio
import json
import logging
import random
import re
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime
from io import BytesIO
from time import monotonic

import xxhash
from peewee import fn, Case, JOIN, InterfaceError, OperationalError

from api.constants import IMG_BASE64_PREFIX, FILE_NAME_LEN_LIMIT
from api.db import KB_LEVEL_FAN_OUT_TASK_TYPES, PIPELINE_SPECIAL_PROGRESS_FREEZE_TASK_TYPES, STRUCTURE_MERGE_TASK_TYPES, FileType, UserTenantRole, CanvasCategory
from api.db.db_models import DB, Document, Knowledgebase, Task, Tenant, UserTenant, File2Document, File, UserCanvas, User
from api.db.db_utils import bulk_insert_into_db
from api.db.services.common_service import CommonService, retry_db_operation, retry_deadlock_operation
from api.db.services.knowledgebase_service import KnowledgebaseService
from api.db.services.doc_metadata_service import DocMetadataService

from common import settings
from common.constants import ARTIFACT_ENRICHMENT_TASK_TYPE, LLMType, ParserType, StatusEnum, TaskStatus, SVR_CONSUMER_GROUP_NAME, MAXIMUM_TASK_PAGE_NUMBER
from common.doc_store.doc_store_base import OrderByExpr
from common.misc_utils import get_uuid
from common.string_utils import row_has_evidence_text
from common.time_utils import current_timestamp, datetime_format, get_format_time
from rag.utils.chunk_identity import parse_chunk_id
from rag.utils.sparse_vector import attach_sparse_vector
from rag.nlp import rag_tokenizer, search
from rag.utils.vision_rag import VISION_SOURCE_CHUNK_IDS_FIELD, vision_index_name, is_vision_enabled_for_doc, is_artifact_enrichment_enabled_for_doc, is_artifact_heading_prefix_enabled_for_doc, expected_artifact_enrichment_version, artifact_enrichment_lock_key, artifact_enrichment_vlm_decisions_key
from rag.utils.redis_conn import REDIS_CONN


def merge_parser_config(stored: dict, config: dict | None, remove_keys=None) -> dict:
    """``update_parser_config``'s merge, with no database access (RC-120, invariant 232): ``config`` merged into
    ``stored`` (adds and overwrites only; ``stored`` is changed and returned), then ``remove_keys`` deleted.

    The reset's locked tail merges over the locked row with it; ``update_parser_config`` is
    ``@DB.connection_context()`` and cannot run inside that transaction.
    """
    config = config or {}

    def dfs_update(old, new):
        for k, v in new.items():
            if k not in old:
                old[k] = v
                continue
            if isinstance(v, dict) and isinstance(old[k], dict):
                dfs_update(old[k], v)
            else:
                old[k] = v

    dfs_update(stored, config)
    # Fork (F-SET-13): only an explicitly cleared `raptor` deletes the stored one. A
    # partial write that simply carries no raptor (vision propagation, metadata,
    # method defaults) used to delete the dataset owner's RAPTOR settings.
    if "raptor" in config and not config["raptor"] and stored.get("raptor"):
        del stored["raptor"]
    for key in remove_keys or ():
        stored.pop(key, None)
    return stored


class SettleGateLockError(RuntimeError):
    """RC-267: the settle gate of a virtual document still hit a lock error after its in-place retries
    (``update_progress_immediately``); raised to that caller instead of leaving the document unsettled silently."""


class DocumentService(CommonService):
    model = Document

    @classmethod
    @DB.connection_context()
    def get_disabled_doc_ids_by_kb_id(cls, kb_id) -> set[str]:
        """Return document ids excluded from dataset-derived products."""
        return {
            str(doc_id)
            for (doc_id,) in cls.model.select(cls.model.id)
            .where((cls.model.kb_id == kb_id) & (cls.model.status == StatusEnum.INVALID.value))
            .tuples()
        }

    @classmethod
    def _vision_collection_names(cls, tenant_id: str, kb_id: str, *, generation) -> list[str]:
        """RC-267 (invariant 291): the per-dataset collection of ``generation`` plus the legacy tenant-wide one.
        The caller names the generation: the dataset's current one (API readers, the settle purge) or the task's
        stamp (the executor's own cleanup). ``None`` means the dataset row is gone: legacy only (the sweep drops every
        per-dataset generation of a gone dataset)."""
        legacy = vision_index_name(tenant_id)
        if generation is None or not kb_id:
            return [legacy]
        return list(dict.fromkeys([vision_index_name(tenant_id, kb_id, generation=generation), legacy]))

    @staticmethod
    def _split_image_id(image_id: str | None):
        if not image_id:
            return None, None
        arr = image_id.split("-", 1)
        if len(arr) != 2:
            return None, None
        return arr[0], arr[1]

    @classmethod
    def _delete_image_objects(cls, image_ids: list[str]):
        # Invariant 318 (C3-F5, S8): every id is attempted, then any failure raises, so a caller cannot report a
        # leaked image as deleted. A backend whose obj_exist / rm swallow errors stays silent here (B2, unit U5).
        failures = []
        for image_id in image_ids:
            bucket, obj_name = cls._split_image_id(image_id)
            if not bucket or not obj_name:
                continue
            try:
                if settings.STORAGE_IMPL.obj_exist(bucket, obj_name):
                    settings.STORAGE_IMPL.rm(bucket, obj_name)
            except Exception as e:
                logging.warning(f"Failed to delete image object {image_id}: {e}")
                failures.append(f"{image_id}: {e}")
        if failures:
            raise RuntimeError(f"{len(failures)} image object(s) were not deleted: {'; '.join(failures)}")

    @classmethod
    def delete_vision_points_by_doc_id(
        cls,
        doc_id: str,
        tenant_id: str,
        kb_id: str,
        raise_on_error: bool = False,
        *,
        generation,
    ) -> int:
        if not getattr(settings, "DOC_ENGINE_QDRANT", False):
            return 0
        deleted = 0
        errors = []
        for collection_name in cls._vision_collection_names(tenant_id, kb_id, generation=generation):
            if not settings.docStoreConn.index_exist(collection_name, kb_id):
                continue
            try:
                current_deleted = settings.docStoreConn.delete({"doc_id": doc_id}, collection_name, kb_id)
                if current_deleted == 0 and collection_name == vision_index_name(tenant_id):
                    current_deleted = settings.docStoreConn.delete({"doc_id": doc_id}, collection_name, None)
                deleted += int(current_deleted or 0)
            except Exception as e:
                errors.append(f"{collection_name}: {e}")
                logging.warning(
                    f"Vision delete by doc_id failed for document {doc_id} in {collection_name}: {e}"
                )
        if errors and raise_on_error:
            raise RuntimeError(
                f"Vision delete by doc_id failed for document {doc_id}: {'; '.join(errors)}"
            )
        return deleted

    @classmethod
    def update_vision_doc_availability(cls, doc_id: str, tenant_id: str, kb_id: str, available_int: int, *, generation) -> bool:
        if not getattr(settings, "DOC_ENGINE_QDRANT", False):
            return True
        all_succeeded = True
        for collection_name in cls._vision_collection_names(tenant_id, kb_id, generation=generation):
            if not settings.docStoreConn.index_exist(collection_name, kb_id):
                continue
            try:
                current_updated = settings.docStoreConn.update(
                    {"doc_id": doc_id},
                    {"available_int": available_int},
                    collection_name,
                    kb_id,
                )
                if not current_updated and collection_name == vision_index_name(tenant_id):
                    current_updated = settings.docStoreConn.update(
                        {"doc_id": doc_id},
                        {"available_int": available_int},
                        collection_name,
                        None,
                    )
                if current_updated is False:
                    all_succeeded = False
            except Exception as e:
                all_succeeded = False
                logging.warning(
                    f"Vision availability update failed for document {doc_id} in {collection_name}: {e}"
                )
        return all_succeeded

    @classmethod
    def delete_vision_regions_by_chunk_ids(cls, tenant_id: str, kb_id: str, chunk_ids: list[str], *, generation) -> bool:
        if not getattr(settings, "DOC_ENGINE_QDRANT", False) or not chunk_ids:
            return True
        condition = {VISION_SOURCE_CHUNK_IDS_FIELD: list(dict.fromkeys(chunk_ids))}
        all_succeeded = True
        for collection_name in cls._vision_collection_names(tenant_id, kb_id, generation=generation):
            try:
                # Invariant 318 (C3-F5, F22): a failed probe is a failed collection; the siblings still run.
                if not settings.docStoreConn.index_exist_strict(collection_name, kb_id):
                    continue
                current_deleted = settings.docStoreConn.delete(condition, collection_name, kb_id)
                if current_deleted == 0 and collection_name == vision_index_name(tenant_id):
                    settings.docStoreConn.delete(condition, collection_name, None)
            except Exception as e:
                all_succeeded = False
                logging.warning(
                    f"Vision delete by chunk_ids failed for {chunk_ids} in {collection_name}: {e}"
                )
        return all_succeeded

    @classmethod
    def update_vision_regions_availability(
        cls,
        tenant_id: str,
        kb_id: str,
        chunk_ids: list[str],
        available_int: int,
        *,
        generation,
    ) -> bool:
        if not getattr(settings, "DOC_ENGINE_QDRANT", False) or not chunk_ids:
            return True
        condition = {VISION_SOURCE_CHUNK_IDS_FIELD: list(dict.fromkeys(chunk_ids))}
        all_succeeded = True
        for collection_name in cls._vision_collection_names(tenant_id, kb_id, generation=generation):
            if not settings.docStoreConn.index_exist(collection_name, kb_id):
                continue
            try:
                current_updated = settings.docStoreConn.update(
                    condition,
                    {"available_int": available_int},
                    collection_name,
                    kb_id,
                )
                if not current_updated and collection_name == vision_index_name(tenant_id):
                    current_updated = settings.docStoreConn.update(
                        condition,
                        {"available_int": available_int},
                        collection_name,
                        None,
                    )
                if current_updated is False:
                    all_succeeded = False
            except Exception as e:
                all_succeeded = False
                logging.warning(
                    f"Vision availability update failed for chunk_ids {chunk_ids} in {collection_name}: {e}"
                )
        return all_succeeded

    @classmethod
    def _vision_points_fed_by_chunk(cls, collection_name: str, kb_id: str | None, chunk_id: str, fields: list[str]) -> dict:
        """Every vision point listing ``chunk_id`` as a source, read page by page."""
        points: dict = {}
        page_size = 256
        offset = 0
        while True:
            res = settings.docStoreConn.search(
                fields, [], {VISION_SOURCE_CHUNK_IDS_FIELD: [chunk_id]}, [], OrderByExpr(),
                offset, page_size, collection_name, [kb_id] if kb_id else [],
            )
            batch = settings.docStoreConn.get_fields(res, fields) or {}
            points.update(batch)
            if len(batch) < page_size:
                return points
            offset += page_size

    @classmethod
    def sync_vision_points_to_chunk(cls, tenant_id: str, doc, chunk_id: str) -> bool:
        """Re-derive the vision points a text chunk feeds after its text changed.

        Vision points are copies derived from text chunks at ingestion
        (``rag/svr/task_executor``): a region point linked to the chunk carries
        its text and keywords; a page point carries ``vision_page_text`` of every
        chunk on the page. Both also carry a vision sparse vector of
        ``document name + text``. Editing the chunk left all of that stale, so
        vision retrieval matched and showed the old text (invariant 168). The
        image and its vectors do not change. A structural child crop keeps its
        own block OCR text. Call after the text chunk is written."""
        if not getattr(settings, "DOC_ENGINE_QDRANT", False):
            return True
        from rag.utils.vision_rag import (
            VISION_PARSER_CONFIG_KEYS,
            VISION_REGION_CHUNK_ID_FIELD,
            VISION_SCOPE_FIELD,
            VISION_SCOPE_PAGE,
            combine_sparse_text,
            vision_page_text,
            vision_sparse_mode,
            vision_sparse_model_id,
        )
        from rag.utils.vision_sparse import get_vision_sparse_model

        # RC-267 (invariant 291, N9; sol r1 F-G): the dataset's settings and its current generation come from ONE strict
        # read (a failed read must not fall back to the document snapshot's sparse model); the generation is compared
        # again before every vector write.
        state = KnowledgebaseService.get_vision_state(doc.kb_id)
        kb_parser_config, generation = state if state is not None else ({}, None)
        # The dataset's vision settings win over the document snapshot, as at ingestion.
        parser_config = dict(doc.parser_config or {})
        for key in VISION_PARSER_CONFIG_KEYS:
            if kb_parser_config.get(key) is not None:
                parser_config[key] = kb_parser_config[key]
        sparse_mode = vision_sparse_mode(parser_config)
        try:
            sparse_model = get_vision_sparse_model(sparse_mode, vision_sparse_model_id(parser_config)) if sparse_mode != "off" else None
        except Exception as e:
            # A misconfigured or unavailable sparse model must surface as the
            # route's vision failure, not escape after the text write.
            logging.warning(f"Vision resync for chunk {chunk_id}: sparse model '{sparse_mode}' unavailable: {e}")
            return False

        text_index = search.index_name(tenant_id)
        fields = ["id", VISION_SCOPE_FIELD, VISION_REGION_CHUNK_ID_FIELD, VISION_SOURCE_CHUNK_IDS_FIELD]
        all_succeeded = True
        for collection_name in cls._vision_collection_names(tenant_id, doc.kb_id, generation=generation):
            if not settings.docStoreConn.index_exist(collection_name, doc.kb_id):
                continue
            legacy = collection_name == vision_index_name(tenant_id)
            try:
                points = cls._vision_points_fed_by_chunk(collection_name, doc.kb_id, chunk_id, fields)
                if legacy:
                    # Older legacy points may carry no kb_id; read those too.
                    points = {**cls._vision_points_fed_by_chunk(collection_name, None, chunk_id, fields), **points}
                for point_id, point in points.items():
                    is_region = point.get(VISION_REGION_CHUNK_ID_FIELD) == chunk_id
                    is_page = str(point.get(VISION_SCOPE_FIELD) or "").lower() == VISION_SCOPE_PAGE
                    if not is_region and not is_page:
                        continue  # structural child crop: its text is its own block OCR
                    source_ids = [chunk_id] if is_region else list(point.get(VISION_SOURCE_CHUNK_IDS_FIELD) or [])
                    chunks = [c for c in (settings.docStoreConn.get(cid, text_index, [doc.kb_id]) for cid in source_ids) if c]
                    if is_region:
                        chunk = chunks[0] if chunks else {}
                        text = chunk.get("content_with_weight") or ""
                        new_value = {
                            "content_with_weight": text,
                            "content_ltks": chunk.get("content_ltks") or rag_tokenizer.tokenize(text),
                            "important_kwd": chunk.get("important_kwd") or [],
                        }
                    else:
                        text = vision_page_text(chunks)
                        new_value = {"content_with_weight": text, "content_ltks": rag_tokenizer.tokenize(text)}
                    if not text:
                        continue  # nothing to derive from: keep what ingestion wrote
                    # RC-267 (V10): the legacy collection gets the text only, no sparse vector: the dataset's sparse
                    # settings name the current generation's vocabulary, not the legacy one's.
                    if sparse_model is not None and not legacy:
                        sparse_vectors, _ = sparse_model.encode([combine_sparse_text([doc.name, text])])
                        if sparse_vectors:
                            attach_sparse_vector(new_value, sparse_vectors[0])
                    if not legacy and KnowledgebaseService.get_vision_generation(doc.kb_id) != generation:
                        logging.warning(f"Vision resync for chunk {chunk_id}: the dataset's vision settings changed during the update; refused")
                        all_succeeded = False
                        break
                    updated = settings.docStoreConn.update({"id": point_id}, new_value, collection_name, doc.kb_id)
                    if not updated and legacy:
                        updated = settings.docStoreConn.update({"id": point_id}, new_value, collection_name, None)
                    if updated is False:
                        all_succeeded = False
            except Exception as e:
                all_succeeded = False
                logging.warning(f"Vision resync failed for chunk {chunk_id} in {collection_name}: {e}")
        return all_succeeded

    @classmethod
    def get_cls_model_fields(cls):
        return [
            cls.model.id,
            cls.model.thumbnail,
            cls.model.kb_id,
            cls.model.parser_id,
            cls.model.pipeline_id,
            cls.model.parser_config,
            cls.model.source_type,
            cls.model.type,
            cls.model.created_by,
            cls.model.name,
            cls.model.location,
            cls.model.size,
            cls.model.token_num,
            cls.model.chunk_num,
            cls.model.progress,
            cls.model.progress_msg,
            cls.model.process_begin_at,
            cls.model.process_duration,
            cls.model.suffix,
            cls.model.run,
            cls.model.status,
            # Stamp of the last successful artifact-GROUP enrichment run (NULL/"" =
            # not done). The files-view indicator and parse-details line read this;
            # skip-queue already uses the same column. Keep it on the list whitelist
            # or the UI cannot tell grouped from ungrouped without a SQL round-trip.
            cls.model.artifact_enrichment_version,
            cls.model.create_time,
            cls.model.create_date,
            cls.model.update_time,
            cls.model.update_date,
        ]

    @classmethod
    @DB.connection_context()
    def get_list(cls, kb_id, page_number, items_per_page, orderby, desc, keywords, id, name, suffix=None, run=None, doc_ids=None):
        fields = cls.get_cls_model_fields()
        docs = (
            cls.model.select(*[*fields, UserCanvas.title])
            .join(File2Document, on=(File2Document.document_id == cls.model.id))
            .join(File, on=(File.id == File2Document.file_id))
            .join(UserCanvas, on=((cls.model.pipeline_id == UserCanvas.id) & (UserCanvas.canvas_category == CanvasCategory.DataFlow.value)), join_type=JOIN.LEFT_OUTER)
            .where(cls.model.kb_id == kb_id)
        )
        if id:
            docs = docs.where(cls.model.id == id)
        if name:
            docs = docs.where(cls.model.name == name)
        if keywords:
            docs = docs.where(fn.LOWER(cls.model.name).contains(keywords.lower()))
        if doc_ids is not None:
            docs = docs.where(cls.model.id.in_(doc_ids))
        if suffix:
            docs = docs.where(cls.model.suffix.in_(suffix))
        if run:
            docs = docs.where(cls.model.run.in_(run))
        if desc:
            docs = docs.order_by(cls.model.getter_by(orderby).desc())
        else:
            docs = docs.order_by(cls.model.getter_by(orderby).asc())

        count = docs.count()
        docs = docs.paginate(page_number, items_per_page)

        docs_list = list(docs.dicts())
        doc_ids_on_page = [doc["id"] for doc in docs_list]
        metadata_map = DocMetadataService.get_metadata_for_documents(doc_ids_on_page, kb_id) if doc_ids_on_page else {}
        for doc in docs_list:
            doc["meta_fields"] = metadata_map.get(doc["id"], {})
        return docs_list, count

    @classmethod
    @DB.connection_context()
    def check_doc_health(cls, tenant_id: str, filename):
        import os

        MAX_FILE_NUM_PER_USER = int(os.environ.get("MAX_FILE_NUM_PER_USER", 0))
        if 0 < MAX_FILE_NUM_PER_USER <= DocumentService.get_doc_count(tenant_id):
            raise RuntimeError("Exceed the maximum file number of a free user!")
        if len(filename.encode("utf-8")) > FILE_NAME_LEN_LIMIT:
            raise RuntimeError("Exceed the maximum length of file name!")
        return True

    @classmethod
    @DB.connection_context()
    def get_by_kb_id(cls, kb_id, page_number, items_per_page, orderby, desc, keywords, run_status, types, suffix, name=None, doc_ids=None, return_empty_metadata=False):
        fields = cls.get_cls_model_fields()
        if keywords:
            docs = (
                cls.model.select(*[*fields, UserCanvas.title.alias("pipeline_name"), User.nickname])
                .join(File2Document, on=(File2Document.document_id == cls.model.id))
                .join(File, on=(File.id == File2Document.file_id))
                .join(UserCanvas, on=(cls.model.pipeline_id == UserCanvas.id), join_type=JOIN.LEFT_OUTER)
                .join(User, on=(cls.model.created_by == User.id), join_type=JOIN.LEFT_OUTER)
                .where((cls.model.kb_id == kb_id), (fn.LOWER(cls.model.name).contains(keywords.lower())))
            )
        else:
            docs = (
                cls.model.select(*[*fields, UserCanvas.title.alias("pipeline_name"), User.nickname])
                .join(File2Document, on=(File2Document.document_id == cls.model.id))
                .join(UserCanvas, on=(cls.model.pipeline_id == UserCanvas.id), join_type=JOIN.LEFT_OUTER)
                .join(File, on=(File.id == File2Document.file_id))
                .join(User, on=(cls.model.created_by == User.id), join_type=JOIN.LEFT_OUTER)
                .where(cls.model.kb_id == kb_id)
            )
        if doc_ids is not None:
            docs = docs.where(cls.model.id.in_(doc_ids))
        if run_status:
            docs = docs.where(cls.model.run.in_(run_status))
        if types:
            docs = docs.where(cls.model.type.in_(types))
        if suffix:
            docs = docs.where(cls.model.suffix.in_(suffix))
        if name:
            docs = docs.where(cls.model.name == name)

        if return_empty_metadata:
            metadata_map = DocMetadataService.get_metadata_for_documents(None, kb_id)
            doc_ids_with_metadata = set(metadata_map.keys())
            if doc_ids_with_metadata:
                docs = docs.where(cls.model.id.not_in(doc_ids_with_metadata))

        count = docs.count()
        if desc:
            docs = docs.order_by(cls.model.getter_by(orderby).desc())
        else:
            docs = docs.order_by(cls.model.getter_by(orderby).asc())

        if page_number and items_per_page:
            docs = docs.paginate(page_number, items_per_page)

        docs_list = list(docs.dicts())
        if return_empty_metadata:
            for doc in docs_list:
                doc["meta_fields"] = {}
        else:
            doc_ids_on_page = [doc["id"] for doc in docs_list]
            metadata_map = DocMetadataService.get_metadata_for_documents(doc_ids_on_page, kb_id) if doc_ids_on_page else {}
            for doc in docs_list:
                doc["meta_fields"] = metadata_map.get(doc["id"], {})
        return docs_list, count

    @classmethod
    @DB.connection_context()
    def get_filter_by_kb_id(cls, kb_id, keywords, run_status, types, suffix):
        """
        returns:
        {
            "suffix": {
                "ppt": 1,
                "doxc": 2
            },
            "run_status": {
             "1": 2,
             "2": 2
            }
            "metadata": {
                "key1": {
                 "key1_value1": 1,
                 "key1_value2": 2,
                },
                "key2": {
                 "key2_value1": 2,
                 "key2_value2": 1,
                },
            }
        }, total
        where "1" => RUNNING, "2" => CANCEL
        """
        fields = cls.get_cls_model_fields()
        if keywords:
            query = (
                cls.model.select(*fields)
                .join(File2Document, on=(File2Document.document_id == cls.model.id))
                .join(File, on=(File.id == File2Document.file_id))
                .where((cls.model.kb_id == kb_id), (fn.LOWER(cls.model.name).contains(keywords.lower())))
            )
        else:
            query = cls.model.select(*fields).join(File2Document, on=(File2Document.document_id == cls.model.id)).join(File, on=(File.id == File2Document.file_id)).where(cls.model.kb_id == kb_id)

        if run_status:
            query = query.where(cls.model.run.in_(run_status))
        if types:
            query = query.where(cls.model.type.in_(types))
        if suffix:
            query = query.where(cls.model.suffix.in_(suffix))

        rows = query.select(cls.model.run, cls.model.suffix, cls.model.id)
        total = rows.count()

        suffix_counter = {}
        run_status_counter = {}
        metadata_counter = {}
        empty_metadata_count = 0

        doc_ids = [row.id for row in rows]
        metadata = {}
        if doc_ids:
            try:
                metadata = DocMetadataService.get_metadata_for_documents(doc_ids, kb_id)
            except Exception as e:
                logging.warning(f"Failed to fetch metadata from ES/Infinity: {e}")

        for row in rows:
            suffix_counter[row.suffix] = suffix_counter.get(row.suffix, 0) + 1
            run_status_counter[str(row.run)] = run_status_counter.get(str(row.run), 0) + 1
            meta_fields = metadata.get(row.id, {})
            if not meta_fields:
                empty_metadata_count += 1
                continue
            has_valid_meta = False
            for key, value in meta_fields.items():
                values = value if isinstance(value, list) else [value]
                for vv in values:
                    if vv is None:
                        continue
                    if isinstance(vv, str) and not vv.strip():
                        continue
                    sv = str(vv)
                    if key not in metadata_counter:
                        metadata_counter[key] = {}
                    metadata_counter[key][sv] = metadata_counter[key].get(sv, 0) + 1
                    has_valid_meta = True
            if not has_valid_meta:
                empty_metadata_count += 1

        metadata_counter["empty_metadata"] = {"true": empty_metadata_count}
        return {
            "suffix": suffix_counter,
            "run_status": run_status_counter,
            "metadata": metadata_counter,
        }, total

    @classmethod
    @DB.connection_context()
    def get_parsing_status_by_kb_ids(cls, kb_ids: list[str]) -> dict[str, dict[str, int]]:
        """Return aggregated document parsing status counts grouped by dataset (kb_id).

        For each kb_id, counts documents in each run-status bucket:
            - unstart_count  (run == "0")
            - running_count   (run == "1")
            - cancel_count    (run == "2")
            - done_count      (run == "3")
            - fail_count      (run == "4")

        Returns a dict keyed by kb_id, e.g.
            {"kb-abc": {"unstart_count": 10, "running_count": 2, ...}, ...}
        """
        if not kb_ids:
            return {}

        status_field_map = {
            TaskStatus.UNSTART.value: "unstart_count",
            TaskStatus.RUNNING.value: "running_count",
            TaskStatus.CANCEL.value: "cancel_count",
            TaskStatus.DONE.value: "done_count",
            TaskStatus.FAIL.value: "fail_count",
        }

        empty_status = {v: 0 for v in status_field_map.values()}
        result: dict[str, dict[str, int]] = {kb_id: dict(empty_status) for kb_id in kb_ids}

        rows = (
            cls.model.select(
                cls.model.kb_id,
                cls.model.run,
                fn.COUNT(cls.model.id).alias("cnt"),
            )
            .where(cls.model.kb_id.in_(kb_ids))
            .group_by(cls.model.kb_id, cls.model.run)
            .dicts()
        )

        for row in rows:
            kb_id = row["kb_id"]
            run_val = str(row["run"])
            field_name = status_field_map.get(run_val)
            if field_name and kb_id in result:
                result[kb_id][field_name] = int(row["cnt"])

        return result

    @classmethod
    @DB.connection_context()
    def count_by_kb_id(cls, kb_id, keywords, run_status, types):
        if keywords:
            docs = cls.model.select().where((cls.model.kb_id == kb_id), (fn.LOWER(cls.model.name).contains(keywords.lower())))
        else:
            docs = cls.model.select().where(cls.model.kb_id == kb_id)

        if run_status:
            docs = docs.where(cls.model.run.in_(run_status))
        if types:
            docs = docs.where(cls.model.type.in_(types))

        count = docs.count()

        return count

    @classmethod
    @DB.connection_context()
    def get_total_size_by_kb_id(cls, kb_id, keywords="", run_status=[], types=[]):
        query = cls.model.select(fn.COALESCE(fn.SUM(cls.model.size), 0)).where(cls.model.kb_id == kb_id)

        if keywords:
            query = query.where(fn.LOWER(cls.model.name).contains(keywords.lower()))
        if run_status:
            query = query.where(cls.model.run.in_(run_status))
        if types:
            query = query.where(cls.model.type.in_(types))

        return int(query.scalar()) or 0

    @classmethod
    @DB.connection_context()
    def get_all_doc_ids_by_kb_ids(cls, kb_ids):
        fields = [cls.model.id, cls.model.kb_id]
        docs = cls.model.select(*fields).where(cls.model.kb_id.in_(kb_ids))
        docs = docs.order_by(cls.model.create_time.asc())
        # maybe cause slow query by deep paginate, optimize later
        offset, limit = 0, 100
        res = []
        while True:
            doc_batch = docs.offset(offset).limit(limit)
            _temp = list(doc_batch.dicts())
            if not _temp:
                break
            res.extend(_temp)
            offset += limit
        return res

    @classmethod
    @DB.connection_context()
    def list_doc_headers_by_kb_and_source_type(cls, kb_id, source_type, page_size=500):
        fields = [cls.model.id, cls.model.kb_id, cls.model.source_type, cls.model.name]
        docs = (
            cls.model.select(*fields)
            .where(
                cls.model.kb_id == kb_id,
                cls.model.source_type == source_type,
            )
            .order_by(cls.model.create_time.asc())
        )
        offset = 0
        res = []
        while True:
            doc_batch = docs.offset(offset).limit(page_size)
            _temp = list(doc_batch.dicts())
            if not _temp:
                break
            res.extend(_temp)
            offset += page_size
        return res

    @classmethod
    @DB.connection_context()
    def list_id_content_hash_map_by_kb_and_source_type(cls, kb_id, source_type, page_size=500):
        """Return {doc_id: content_hash} for the connector's existing docs.

        Used by the fingerprint-bypass path to decide which keys can skip a
        re-fetch -- if the connector's listing fingerprint equals content_hash,
        the body hasn't changed since the last sync.

        Ordered by create_time so LIMIT/OFFSET pagination is stable under
        concurrent writes; without this, page boundaries can drop or duplicate
        rows and the resulting map would silently miss entries.
        """
        fields = [cls.model.id, cls.model.content_hash]
        docs = (
            cls.model.select(*fields)
            .where(
                cls.model.kb_id == kb_id,
                cls.model.source_type == source_type,
            )
            .order_by(cls.model.create_time.asc())
        )
        offset = 0
        result: dict[str, str] = {}
        while True:
            batch = list(docs.offset(offset).limit(page_size).dicts())
            if not batch:
                break
            for row in batch:
                result[row["id"]] = row.get("content_hash") or ""
            offset += page_size
        return result

    @classmethod
    @DB.connection_context()
    def get_all_docs_by_creator_id(cls, creator_id):
        fields = [cls.model.id, cls.model.kb_id, cls.model.token_num, cls.model.chunk_num, Knowledgebase.tenant_id]
        docs = cls.model.select(*fields).join(Knowledgebase, on=(Knowledgebase.id == cls.model.kb_id)).where(cls.model.created_by == creator_id)
        docs = docs.order_by(cls.model.create_time.asc())
        # maybe cause slow query by deep paginate, optimize later
        offset, limit = 0, 100
        res = []
        while True:
            doc_batch = docs.offset(offset).limit(limit)
            _temp = list(doc_batch.dicts())
            if not _temp:
                break
            res.extend(_temp)
            offset += limit
        return res

    @classmethod
    @DB.connection_context()
    def insert(cls, doc):
        # RC-172: one transaction, model-level statements (a service method's connection context cannot close inside
        # it). A dataset that is gone rolls the Document back; it used to stay as a row without a dataset.
        with DB.atomic():
            if not cls.model(**doc).save(force_insert=True):
                raise RuntimeError("Database error (Document)!")
            counted = (
                Knowledgebase.update(doc_num=Knowledgebase.doc_num + 1, update_time=current_timestamp(), update_date=datetime_format(datetime.now()))
                .where(Knowledgebase.id == doc["kb_id"])
                .execute()
            )
            if counted != 1:
                raise RuntimeError("Database error (Knowledgebase)!")
        return Document(**doc)

    @classmethod
    @DB.connection_context()
    def remove_document(cls, doc, tenant_id):
        from api.db.services.task_service import TaskService, cancel_all_task_of

        # Preserve the SQL owner until every writer has drained and every
        # external artifact has been removed. If a worker is still active,
        # transition to CANCEL and let the settle loop perform the verified
        # purge; the caller can retry deletion once the barrier rows are gone.
        try:
            cancel_all_task_of(doc.id)
        except Exception as e:
            logging.error(f"Failed to cancel tasks for document {doc.id}: {e}")
            return False

        tasks = list(TaskService.query(doc_id=doc.id))
        if any(0 <= (task.progress or 0) < 1 for task in tasks):
            cls.update_by_id(doc.id, {"run": TaskStatus.CANCEL.value, "progress": 0})
            logging.info("Document %s deletion is waiting for ingestion workers to settle", doc.id)
            return False
        # RC-51 (invariant 216): a re-parse deletes the task rows without cancelling a running
        # enrichment, which keeps its lease and would recreate the decision hash after the drop below.
        if cls._cancel_lease_holding_enrichment(doc):
            return False

        # Invariant 230: no deletion marker. The next dataset structure build recomputes every pair from the
        # remaining doc rows.
        if not cls._purge_document_chunks(doc, tenant_id):
            return False

        try:
            if doc.thumbnail and not doc.thumbnail.startswith(IMG_BASE64_PREFIX):
                if settings.STORAGE_IMPL.obj_exist(doc.kb_id, doc.thumbnail):
                    settings.STORAGE_IMPL.rm(doc.kb_id, doc.thumbnail)
        except Exception as e:
            logging.error(f"Failed to delete thumbnail for document {doc.id}: {e}")
            return False

        cls.drop_artifact_enrichment_vlm_decisions(doc.kb_id, doc.id)
        return bool(cls.delete_document_and_update_kb_counts(doc.id))

    @classmethod
    def removal_failure_reason(cls, doc_id) -> str:
        """Why remove_document answered False, for the caller's message (fork, F-L-4 follow-up):
        workers still settling (retry later) or a real failure (the cause is in the server log)."""
        from api.db.services.task_service import TaskService

        if any(0 <= (task.progress or 0) < 1 for task in TaskService.query(doc_id=doc_id)):
            return "is still being processed; retry the delete shortly"
        doc = cls.model.get_or_none(cls.model.id == doc_id)
        try:
            if doc is not None and REDIS_CONN.REDIS.exists(artifact_enrichment_lock_key(doc.kb_id, doc_id)):
                return "is still being enriched; the run was asked to stop, retry the delete shortly"
        except Exception:
            logging.warning("RC-51: could not read the enrichment lease of %s", doc_id, exc_info=True)
        return "could not be removed (cancel, purge or delete failed; see the server log)"

    @classmethod
    @DB.connection_context()
    def delete_chunk_images(cls, doc, tenant_id, *, generation):
        image_ids = []
        page_size = 1000
        # Invariant 318 (C3-F5, F25/F26/S10): the probes raise and a failed scan raises, so an unreachable store is
        # not read as "no images". R2-1 (amended after sol U3 r1): each collection is probed and scanned on its own, so
        # a failure in one still lets its siblings be scanned (the callers' later point and text deletes would make
        # their ids unfindable). Every gathered id is deleted, then the first failure is raised; a cleanup failure is
        # logged and never replaces it.
        collections = [search.index_name(tenant_id)]
        if getattr(settings, "DOC_ENGINE_QDRANT", False):
            # Search both per-KB (the caller's generation, RC-267) and legacy tenant-wide vision collections
            collections.extend(cls._vision_collection_names(tenant_id, doc.kb_id, generation=generation))
        scan_errors = []
        for index_name in collections:
            try:
                if not settings.docStoreConn.index_exist_strict(index_name, doc.kb_id):
                    continue
                page = 0
                while True:
                    chunks = settings.docStoreConn.search(["img_id", "display_img_id"], [], {"doc_id": doc.id}, [], OrderByExpr(), page * page_size, page_size, index_name, [doc.kb_id])
                    fields = settings.docStoreConn.get_fields(chunks, ["img_id", "display_img_id"])
                    if not fields:
                        break
                    image_ids.extend(v.get("img_id", "") for v in fields.values() if v.get("img_id"))
                    image_ids.extend(v.get("display_img_id", "") for v in fields.values() if v.get("display_img_id"))
                    page += 1
            except Exception as e:
                logging.warning(f"Image-id scan of {index_name} for document {doc.id} failed: {e}")
                scan_errors.append(e)

        if not scan_errors:
            cls._delete_image_objects(list(dict.fromkeys(image_ids)))
            return
        try:
            cls._delete_image_objects(list(dict.fromkeys(image_ids)))
        except Exception as cleanup_error:
            logging.warning(f"Image cleanup after a failed scan of document {doc.id} also failed: {cleanup_error}")
        raise scan_errors[0]

    @classmethod
    def remove_wiki_products(cls, doc, tenant_id):
        """Reference-counted cleanup of KB-scoped wiki/artifact products
        in the doc store when a document is deleted.

        Every derived artifact row (pages, entities, relations, drafts,
        topics, reduce/plan aggregates) carries a ``source_doc_ids`` list
        of the documents that contributed to it. On delete we detach
        ``doc.id`` from that list and drop the row only when this document
        was its sole contributor — a product shared by other docs
        survives. ``wiki_map_extract`` resume rows are 1:1 with a
        document and are removed directly by ``doc_id``.

        The compile_kwd set is pulled from the wiki generator so new
        artifact row types are covered automatically (single source of
        truth). Deletion is not a hot path, so the module import cost is
        acceptable here.
        """
        from rag.svr.task_executor_refactor.dataset_wiki_generator import (
            WIKI_MAP_COMPILE_KWD,
            WIKI_DERIVED_COMPILE_KWDS,
        )

        index = search.index_name(tenant_id)
        if not settings.docStoreConn.index_exist(index, doc.kb_id):
            return

        # 1. Per-doc MAP resume rows are keyed by the real doc_id.
        settings.docStoreConn.delete(
            {"compile_kwd": [WIKI_MAP_COMPILE_KWD], "doc_id": doc.id},
            index,
            doc.kb_id,
        )

        # 2. Derived KB-scoped rows: reference-counted via source_doc_ids.
        # Read every row this doc contributed to, partitioning into rows it
        # solely owned (delete by id) vs. rows shared with other docs
        # (detach this doc). Reading first — rather than a blanket
        # ``must_not exists`` sweep — avoids deleting rows that legitimately
        # carry no source_doc_ids.
        derived_kwds = list(WIKI_DERIVED_COMPILE_KWDS)
        select_fields = ["id", "source_doc_ids"]
        sole_owner_ids: list[str] = []
        shared_seen = False
        offset = 0
        page_size = 1000
        while True:
            res = settings.docStoreConn.search(
                select_fields,
                [],
                {"compile_kwd": derived_kwds, "source_doc_ids": [doc.id]},
                [],
                OrderByExpr(),
                offset,
                page_size,
                index,
                [doc.kb_id],
            )
            field_map = settings.docStoreConn.get_fields(res, select_fields) or {}
            if not field_map:
                break
            for row_id, row in field_map.items():
                raw = row.get("source_doc_ids")
                if isinstance(raw, str):
                    owners = [raw] if raw else []
                elif isinstance(raw, list):
                    owners = [d for d in raw if isinstance(d, str) and d]
                else:
                    owners = []
                if any(d != doc.id for d in owners):
                    shared_seen = True
                else:
                    sole_owner_ids.append(row_id)
            if len(field_map) < page_size:
                break
            offset += page_size

        # Drop rows this document solely owned (delete by id in batches).
        for i in range(0, len(sole_owner_ids), page_size):
            settings.docStoreConn.delete(
                {"id": sole_owner_ids[i : i + page_size]},
                index,
                doc.kb_id,
            )

        # Detach this document from rows still owned by others. The filter
        # guarantees source_doc_ids contains doc.id, so the store's
        # list-remove is safe; any sole-owner rows already deleted above are
        # simply not matched.
        if shared_seen:
            settings.docStoreConn.update(
                {"compile_kwd": derived_kwds, "source_doc_ids": doc.id},
                {"remove": {"source_doc_ids": doc.id}},
                index,
                doc.kb_id,
            )

        # 3. Clean up doc_page_source tracking rows (new incremental design).
        try:
            doc_page_kwd = "wiki_doc_page_source"
            res = settings.docStoreConn.search(
                ["id"],
                [],
                {"compile_kwd": [doc_page_kwd], "doc_id": [doc.id]},
                [],
                OrderByExpr(),
                0,
                10,
                index,
                doc.kb_id,
            )
            if settings.docStoreConn.get_fields(res, ["id"]):
                settings.docStoreConn.delete(
                    {"compile_kwd": [doc_page_kwd], "doc_id": [doc.id]},
                    index,
                    doc.kb_id,
                )
        except Exception:
            logging.exception(
                "DocumentService.remove_wiki_products: doc_page_source cleanup failed for doc %s",
                doc.id,
            )

    @classmethod
    def detach_document_qdrant_ownership(cls, doc, tenant_id):
        """Remove a document identity from every derived row in the main index.

        Rows solely owned by the document are deleted. Shared rows retain the
        remaining owners. This is deliberately field-generic because wiki,
        structure, navigation, GraphRAG, and visual-graph use different
        provenance keys.
        """
        from rag.advanced_rag.knowlege_compile.dataset_nav import remove_dataset_nav_doc_sync

        remove_dataset_nav_doc_sync(tenant_id, doc.kb_id, doc.id)
        index = search.index_name(tenant_id)
        # Invariant 318 (C3-F5, F28): a failed probe raises, so the purge's cleanup_ok turns False (S12).
        if not settings.docStoreConn.index_exist_strict(index, doc.kb_id):
            return True

        for owner_field in ("source_doc_ids", "source_id", "doc_ids_kwd"):
            rows = []
            offset = 0
            page_size = 1000
            while True:
                result = settings.docStoreConn.search(
                    ["id", owner_field],
                    [],
                    {"kb_id": doc.kb_id, owner_field: [doc.id]},
                    [],
                    OrderByExpr(),
                    offset,
                    page_size,
                    index,
                    [doc.kb_id],
                )
                fields = settings.docStoreConn.get_fields(result, ["id", owner_field]) or {}
                batch = list(fields.values())
                rows.extend(batch)
                if len(batch) < page_size:
                    break
                offset += page_size

            for row in rows:
                row_id = row.get("id")
                raw_owners = row.get(owner_field)
                owners = raw_owners if isinstance(raw_owners, list) else [raw_owners]
                remaining = [owner for owner in owners if owner and owner != doc.id]
                if remaining:
                    if settings.docStoreConn.update(
                        {"id": [row_id]},
                        {owner_field: remaining},
                        index,
                        doc.kb_id,
                    ) is False:
                        raise RuntimeError(
                            f"Failed to detach {doc.id} from {owner_field} on {row_id}"
                        )
                else:
                    settings.docStoreConn.delete({"id": [row_id]}, index, doc.kb_id)

            verification = settings.docStoreConn.search(
                ["id"],
                [],
                {"kb_id": doc.kb_id, owner_field: [doc.id]},
                [],
                OrderByExpr(),
                0,
                1,
                index,
                [doc.kb_id],
            )
            if settings.docStoreConn.get_fields(verification, ["id"]):
                raise RuntimeError(
                    f"Derived Qdrant ownership cleanup left {owner_field}={doc.id}"
                )
        return True

    @classmethod
    @DB.connection_context()
    def get_newly_uploaded(cls):
        fields = [
            cls.model.id,
            cls.model.kb_id,
            cls.model.parser_id,
            cls.model.parser_config,
            cls.model.name,
            cls.model.type,
            cls.model.location,
            cls.model.size,
            Knowledgebase.tenant_id,
            Tenant.embd_id,
            Tenant.img2txt_id,
            Tenant.asr_id,
            cls.model.update_time,
        ]
        docs = (
            cls.model.select(*fields)
            .join(Knowledgebase, on=(cls.model.kb_id == Knowledgebase.id))
            .join(Tenant, on=(Knowledgebase.tenant_id == Tenant.id))
            .where(
                cls.model.status == StatusEnum.VALID.value,
                ~(cls.model.type == FileType.VIRTUAL.value),
                cls.model.progress == 0,
                cls.model.update_time >= current_timestamp() - 1000 * 600,
                cls.model.run == TaskStatus.RUNNING.value,
            )
            .order_by(cls.model.update_time.asc())
        )
        return list(docs.dicts())

    @classmethod
    @DB.connection_context()
    def get_unfinished_docs(cls):
        return cls._unfinished_docs_query()

    @classmethod
    def _unfinished_docs_query(cls):
        # The query body lives here, undecorated, so the settle-set filter can be exercised
        # directly against an in-memory DB without opening the production connection.
        # kb_id: the settle loop's batch-tail visual-graph auto-queue reads d["kb_id"]; without it
        # every settle raised KeyError (caught, "non-fatal") and the auto-build never fired.
        fields = [cls.model.id, cls.model.kb_id, cls.model.process_begin_at, cls.model.parser_config, cls.model.progress_msg, cls.model.run, cls.model.parser_id]
        unfinished_task_query = Task.select(Task.doc_id).where((Task.progress >= 0) & (Task.progress < 1))
        # Failed documents retain task rows until the cross-store purge has
        # succeeded. Include even the one-page/all-failed case so a transient
        # Qdrant cleanup error is retried instead of becoming permanent state.
        docs_with_cleanup_tasks = Task.select(Task.doc_id).distinct()

        docs = cls.model.select(*fields).where(
            cls.model.status == StatusEnum.VALID.value,
            ~(cls.model.type == FileType.VIRTUAL.value),
            (
                ((cls.model.progress < 1) & (cls.model.progress > 0))
                | (cls.model.id.in_(unfinished_task_query))
                # Re-sync ANY not-yet-DONE doc that still holds task rows, regardless of its
                # (possibly stale) run label. A doc whose ingestion tasks all settled to -1 via the
                # cancel-drop path (task_executor: task row -> -1 written directly, bypassing
                # TaskService.update_progress's doc-FAIL propagation) never gets run=FAIL, so it
                # would otherwise escape this set the instant its last task leaves [0,1) and stay
                # stranded at run=RUNNING/progress<1 with orphan chunks. _sync_progress is the
                # drain barrier that stamps FAIL and purges; it must keep seeing such a doc until
                # the purge deletes its task rows. DONE docs (progress==1) are excluded.
                | ((cls.model.progress < 1) & (cls.model.id.in_(docs_with_cleanup_tasks)))
                | ((cls.model.run == TaskStatus.CANCEL.value) & (cls.model.id.in_(docs_with_cleanup_tasks)))
            ),
        )  # including GraphRAG/RAPTOR/Mindmap; re-sync failed docs
        return list(docs.dicts())

    @classmethod
    @DB.connection_context()
    def increment_chunk_num(cls, doc_id, kb_id, token_num, chunk_num, duration):
        """Atomically add chunk/token counters on the document and its knowledge base."""
        with DB.atomic():
            return cls._add_chunk_counts(doc_id, kb_id, token_num, chunk_num, duration)

    @classmethod
    def _add_chunk_counts(cls, doc_id, kb_id, token_num, chunk_num, duration):
        """The counter UPDATEs, for callers already inside a transaction. Must stay
        undecorated: a nested ``connection_context`` closes the connection on exit
        and peewee refuses to close it while a transaction is open (invariant 170)."""
        num = (
            cls.model.update(
                token_num=cls.model.token_num + token_num,
                chunk_num=cls.model.chunk_num + chunk_num,
                process_duration=cls.model.process_duration + duration,
            )
            .where((cls.model.id == doc_id) & (cls.model.kb_id == kb_id))
            .execute()
        )
        if num == 0:
            logging.error(
                "increment_chunk_num: no document matched doc_id=%s kb_id=%s token_num=%s chunk_num=%s duration=%s",
                doc_id,
                kb_id,
                token_num,
                chunk_num,
                duration,
            )
            raise LookupError("Document not found which is supposed to be there")
        num = (
            Knowledgebase.update(
                token_num=Knowledgebase.token_num + token_num,
                chunk_num=Knowledgebase.chunk_num + chunk_num,
            )
            .where(Knowledgebase.id == kb_id)
            .execute()
        )
        if num == 0:
            logging.error(
                "increment_chunk_num: no knowledgebase matched kb_id=%s for doc_id=%s token_num=%s chunk_num=%s duration=%s",
                kb_id,
                doc_id,
                token_num,
                chunk_num,
                duration,
            )
            raise LookupError("Knowledgebase not found which is supposed to be there")
        return num

    @classmethod
    @DB.connection_context()
    def decrement_chunk_num(cls, doc_id, kb_id, token_num, chunk_num, duration):
        """Atomically subtract chunk/token counters on the document and its knowledge base."""
        with DB.atomic():
            num = (
                cls.model.update(
                    token_num=cls.model.token_num - token_num,
                    chunk_num=cls.model.chunk_num - chunk_num,
                    process_duration=cls.model.process_duration + duration,
                )
                .where((cls.model.id == doc_id) & (cls.model.kb_id == kb_id))
                .execute()
            )
            if num == 0:
                raise LookupError("Document not found which is supposed to be there")
            num = (
                Knowledgebase.update(
                    token_num=Knowledgebase.token_num - token_num,
                    chunk_num=Knowledgebase.chunk_num - chunk_num,
                )
                .where(Knowledgebase.id == kb_id)
                .execute()
            )
            if num == 0:
                logging.error(
                    "decrement_chunk_num: no knowledgebase matched kb_id=%s for doc_id=%s token_num=%s chunk_num=%s duration=%s",
                    kb_id,
                    doc_id,
                    token_num,
                    chunk_num,
                    duration,
                )
                raise LookupError("Knowledgebase not found which is supposed to be there")
        return num

    @classmethod
    @retry_deadlock_operation()
    @DB.connection_context()
    def delete_document_and_update_kb_counts(cls, doc_id) -> bool:
        """Atomically delete the document row and update KB counters.

        Returns True if the document was deleted by this call, False if it was
        already deleted by a concurrent request (idempotent).
        """
        with DB.atomic():
            doc = (
                cls.model.select(
                    cls.model.id,
                    cls.model.kb_id,
                    cls.model.parser_id,
                    cls.model.token_num,
                    cls.model.chunk_num,
                )
                .where(cls.model.id == doc_id)
                .for_update()
                .get_or_none()
            )
            if doc is None:
                return False
            deleted = cls.model.delete().where(cls.model.id == doc_id).execute()
            if not deleted:
                return False
            Knowledgebase.update(
                token_num=Knowledgebase.token_num - doc.token_num,
                chunk_num=Knowledgebase.chunk_num - doc.chunk_num,
                doc_num=Knowledgebase.doc_num - 1,
            ).where(Knowledgebase.id == doc.kb_id).execute()
            # RC-280: the table map goes with its last holder, decided in this transaction (every deleter of a
            # document row comes through here), after the counter update has locked the dataset row.
            if doc.parser_id == ParserType.TABLE.value:
                cls._drop_field_map_without_holder(doc.kb_id)
        return True

    @classmethod
    def _drop_field_map_without_holder(cls, kb_id, exclude_doc_id=None) -> bool:
        """Drop the dataset's ``parser_config.field_map`` when no table document holds it (RC-280).

        A holder is a table document that is DONE, or RUNNING (it may have published its columns already and
        does not publish them again). Runs inside the caller's transaction: the dataset row is locked first, so
        the count is the transaction's first plain read and sees every delete committed before the lock (two
        concurrent deletes of the last two holders: the second one drops the map). Returns True if it dropped
        the map."""
        kb = Knowledgebase.select(Knowledgebase.id, Knowledgebase.parser_config).where(Knowledgebase.id == kb_id).for_update().get_or_none()
        if kb is None or not isinstance(kb.parser_config, dict) or "field_map" not in kb.parser_config:
            return False
        holders = cls.model.select().where(
            (cls.model.kb_id == kb_id),
            (cls.model.parser_id == ParserType.TABLE.value),
            (cls.model.run.in_([TaskStatus.DONE.value, TaskStatus.RUNNING.value])),
        )
        if exclude_doc_id:
            holders = holders.where(cls.model.id != exclude_doc_id)
        if holders.count():
            return False
        parser_config = dict(kb.parser_config)
        parser_config.pop("field_map")
        Knowledgebase.update(parser_config=parser_config).where(Knowledgebase.id == kb_id).execute()
        return True

    @classmethod
    @retry_deadlock_operation()
    @DB.connection_context()
    def drop_field_map_without_holder(cls, kb_id, exclude_doc_id=None) -> bool:
        """``_drop_field_map_without_holder`` in its own transaction (RC-280): the run reset, and deleters that
        remove document rows without ``delete_document_and_update_kb_counts``."""
        with DB.atomic():
            return cls._drop_field_map_without_holder(kb_id, exclude_doc_id)

    @classmethod
    @retry_deadlock_operation()
    @DB.connection_context()
    def reset_chunk_counts(cls, doc_id, chunk_num=0, token_num=0) -> bool:
        """Set the document's chunk/token counters and move the KB totals by the
        same delta in one transaction (invariant 170). A bare document write
        leaves the knowledge base counting chunks that no longer exist."""
        with DB.atomic():
            doc = (
                cls.model.select(cls.model.id, cls.model.kb_id, cls.model.token_num, cls.model.chunk_num)
                .where(cls.model.id == doc_id)
                .for_update()
                .get_or_none()
            )
            if doc is None:
                return False
            chunk_delta = chunk_num - (doc.chunk_num or 0)
            token_delta = token_num - (doc.token_num or 0)
            cls.model.update(chunk_num=chunk_num, token_num=token_num).where(cls.model.id == doc_id).execute()
            if chunk_delta or token_delta:
                Knowledgebase.update(
                    chunk_num=Knowledgebase.chunk_num + chunk_delta,
                    token_num=Knowledgebase.token_num + token_delta,
                ).where(Knowledgebase.id == doc.kb_id).execute()
        return True

    @classmethod
    @retry_deadlock_operation()
    @DB.connection_context()
    def credit_task_chunks(cls, task_id, doc_id, kb_id, phase, chunk_num, token_num, duration=0):
        """Credit what one phase of a task wrote to its document and knowledge
        base counters exactly once (invariant 170).

        The task row records each phase's credited ``[chunk_num, token_num]``.
        A call sets that phase's totals and moves the counters only by the
        difference, so a redelivered or retried task re-crediting the same work
        does not count it twice, and one phase never overwrites another's."""
        with DB.atomic():
            task = Task.select(Task.id, Task.chunk_credit).where(Task.id == task_id).for_update().get_or_none()
            if task is None:
                raise LookupError(f"Task {task_id} not found while crediting chunk counts")
            credit = dict(task.chunk_credit or {})
            already_credited = phase in credit
            old_chunks, old_tokens = credit.get(phase) or (0, 0)
            credit[phase] = [chunk_num, token_num]
            Task.update(chunk_credit=credit).where(Task.id == task_id).execute()
            chunk_delta = chunk_num - old_chunks
            token_delta = token_num - old_tokens
            # Duration counts once per phase too: a replayed, unchanged phase adds nothing.
            duration = 0 if already_credited and not (chunk_delta or token_delta) else duration
            if chunk_delta or token_delta or duration:
                cls._add_chunk_counts(doc_id, kb_id, token_delta, chunk_delta, duration)
        return chunk_delta, token_delta

    @classmethod
    @DB.connection_context()
    def clear_chunk_num(cls, doc_id):
        """Deprecated: use delete_document_and_update_kb_counts instead."""
        doc = cls.model.get_by_id(doc_id)
        assert doc, "Can't find document in database."

        num = (
            Knowledgebase.update(token_num=Knowledgebase.token_num - doc.token_num, chunk_num=Knowledgebase.chunk_num - doc.chunk_num, doc_num=Knowledgebase.doc_num - 1)
            .where(Knowledgebase.id == doc.kb_id)
            .execute()
        )
        return num

    @classmethod
    @DB.connection_context()
    def clear_chunk_num_when_rerun(cls, doc_id):
        doc = cls.model.get_by_id(doc_id)
        assert doc, "Can't find document in database."

        num = (
            Knowledgebase.update(
                token_num=Knowledgebase.token_num - doc.token_num,
                chunk_num=Knowledgebase.chunk_num - doc.chunk_num,
            )
            .where(Knowledgebase.id == doc.kb_id)
            .execute()
        )
        return num

    @classmethod
    @DB.connection_context()
    def key_named_by_other_document(cls, kb_id, key, exclude_ids=()):
        """RC-146/147 (U0): does another document of ``kb_id`` resolve its source to ``(kb_id, key)``?

        Counts a document naming ``key`` unless it is LOCAL-linked: ``get_storage_address`` resolves a LOCAL File
        (empty ``source_type``) to ``(file.parent_id, file.location)``, never the dataset key; every other source type
        falls through to ``(doc.kb_id, doc.location)`` and counts. A document with no mapping, or with a mapping to a
        missing File, counts (fail safe: its object is kept). ``key == ""`` (virtual document) is never named.
        Raises on a query error; callers keep the object or refuse."""
        if not key:
            return False
        query = (
            cls.model.select(cls.model.id, File.id.alias("file_id"), File.source_type)
            .join(File2Document, JOIN.LEFT_OUTER, on=(File2Document.document_id == cls.model.id))
            .join(File, JOIN.LEFT_OUTER, on=(File.id == File2Document.file_id))
            .where(cls.model.kb_id == kb_id, cls.model.location == key)
        )
        if exclude_ids:
            query = query.where(cls.model.id.not_in(list(exclude_ids)))
        for row in query.dicts():
            if row["file_id"] is None or row["source_type"]:
                return True
        return False

    @classmethod
    @DB.connection_context()
    def get_tenant_id(cls, doc_id):
        docs = cls.model.select(Knowledgebase.tenant_id).join(Knowledgebase, on=(Knowledgebase.id == cls.model.kb_id)).where(cls.model.id == doc_id, Knowledgebase.status == StatusEnum.VALID.value)
        docs = docs.dicts()
        if not docs:
            return None
        return docs[0]["tenant_id"]

    @classmethod
    @DB.connection_context()
    def get_knowledgebase_id(cls, doc_id):
        docs = cls.model.select(cls.model.kb_id).where(cls.model.id == doc_id)
        docs = docs.dicts()
        if not docs:
            return None
        return docs[0]["kb_id"]

    @classmethod
    @DB.connection_context()
    def get_tenant_id_by_name(cls, name):
        docs = cls.model.select(Knowledgebase.tenant_id).join(Knowledgebase, on=(Knowledgebase.id == cls.model.kb_id)).where(cls.model.name == name, Knowledgebase.status == StatusEnum.VALID.value)
        docs = docs.dicts()
        if not docs:
            return None
        return docs[0]["tenant_id"]

    @classmethod
    @DB.connection_context()
    def accessible(cls, doc_id, user_id):
        e, doc = cls.get_by_id(doc_id)
        if not e:
            return False
        return KnowledgebaseService.accessible(doc.kb_id, user_id)

    @classmethod
    @DB.connection_context()
    def accessible4deletion(cls, doc_id, user_id):
        docs = (
            cls.model.select(cls.model.id)
            .join(Knowledgebase, on=(Knowledgebase.id == cls.model.kb_id))
            .join(UserTenant, on=((UserTenant.tenant_id == Knowledgebase.created_by) & (UserTenant.user_id == user_id)))
            .where(cls.model.id == doc_id, UserTenant.status == StatusEnum.VALID.value, ((UserTenant.role == UserTenantRole.NORMAL) | (UserTenant.role == UserTenantRole.OWNER)))
            .paginate(0, 1)
        )
        docs = docs.dicts()
        if not docs:
            return False
        return True

    @classmethod
    @DB.connection_context()
    def get_embd_id(cls, doc_id):
        docs = cls.model.select(Knowledgebase.embd_id).join(Knowledgebase, on=(Knowledgebase.id == cls.model.kb_id)).where(cls.model.id == doc_id, Knowledgebase.status == StatusEnum.VALID.value)
        docs = docs.dicts()
        if not docs:
            return None
        return docs[0]["embd_id"]

    @classmethod
    @DB.connection_context()
    def get_tenant_embd_id(cls, doc_id):
        docs = (
            cls.model.select(Knowledgebase.tenant_embd_id).join(Knowledgebase, on=(Knowledgebase.id == cls.model.kb_id)).where(cls.model.id == doc_id, Knowledgebase.status == StatusEnum.VALID.value)
        )
        docs = docs.dicts()
        if not docs:
            return None
        return docs[0]["tenant_embd_id"]

    @classmethod
    @DB.connection_context()
    def get_chunking_config(cls, doc_id):
        configs = (
            cls.model.select(
                cls.model.id,
                cls.model.kb_id,
                cls.model.parser_id,
                cls.model.parser_config,
                cls.model.size,
                cls.model.content_hash,
                Knowledgebase.language,
                Knowledgebase.embd_id,
                Tenant.id.alias("tenant_id"),
                Tenant.img2txt_id,
                Tenant.asr_id,
                Tenant.llm_id,
            )
            .join(Knowledgebase, on=(cls.model.kb_id == Knowledgebase.id))
            .join(Tenant, on=(Knowledgebase.tenant_id == Tenant.id))
            .where(cls.model.id == doc_id)
        )
        configs = configs.dicts()
        if not configs:
            return None
        return configs[0]

    @classmethod
    @DB.connection_context()
    def get_doc_id_by_doc_name(cls, doc_name):
        fields = [cls.model.id]
        doc_id = cls.model.select(*fields).where(cls.model.name == doc_name)
        doc_id = doc_id.dicts()
        if not doc_id:
            return None
        return doc_id[0]["id"]

    @classmethod
    @DB.connection_context()
    def get_doc_ids_by_doc_names(cls, doc_names):
        if not doc_names:
            return []

        query = cls.model.select(cls.model.id).where(cls.model.name.in_(doc_names))
        return list(query.scalars().iterator())

    @classmethod
    @DB.connection_context()
    def get_thumbnails(cls, docids):
        fields = [cls.model.id, cls.model.kb_id, cls.model.thumbnail]
        return list(cls.model.select(*fields).where(cls.model.id.in_(docids)).dicts())

    @classmethod
    @DB.connection_context()
    def update_parser_config(cls, id, config, remove_keys=None):
        """Merge ``config`` into the stored document config (adds and overwrites only).

        ``remove_keys`` (fork, F-SET-6/F-SET-12): top-level keys to delete after the merge;
        a merge cannot remove a key by omission (an enrichment-override reset, a legacy
        ``ext`` envelope).
        """
        if not config and not remove_keys:
            return
        e, d = cls.get_by_id(id)
        if not e:
            raise LookupError(f"Document({id}) not found.")
        cls.update_by_id(id, {"parser_config": merge_parser_config(d.parser_config, config, remove_keys)})

    @classmethod
    @DB.connection_context()
    def get_doc_count(cls, tenant_id):
        docs = cls.model.select(cls.model.id).join(Knowledgebase, on=(Knowledgebase.id == cls.model.kb_id)).where(Knowledgebase.tenant_id == tenant_id)
        return len(docs)

    @classmethod
    @DB.connection_context()
    def begin2parse(cls, doc_id, keep_progress=False):
        info = {
            "progress_msg": "Task is queued...",
            "process_begin_at": get_format_time(),
        }
        if not keep_progress:
            info["progress"] = random.random() * 1 / 100.0
            info["run"] = TaskStatus.RUNNING.value
            # keep the doc in DONE state when keep_progress=True for GraphRAG, RAPTOR and Mindmap tasks
            # Reparse stamps artifact-enrichment stale (RFC §4, slice 3b-2): a real
            # parse start (queue_tasks / queue_dataflow / connector / SDK) clears
            # the stored analysis version so the settle loop re-queues enrichment
            # on the freshly parsed content. keep_progress=True (raptor/graph/
            # mindmap) is NOT a reparse and must leave the version intact.
            info["artifact_enrichment_version"] = ""

        updated = cls.model.update(info).where((cls.model.id == doc_id) & ((cls.model.run.is_null(True)) | (cls.model.run != TaskStatus.CANCEL.value))).execute()
        if updated and not keep_progress:
            # RC-51 (invariant 216): the new process_begin_at is a new parse generation, which every
            # §3c decision field hashes, so no stored answer can hit again.
            kb_id = cls.get_knowledgebase_id(doc_id)
            if kb_id:
                cls.drop_artifact_enrichment_vlm_decisions(kb_id, doc_id)

    @staticmethod
    def _cancel_lease_holding_enrichment(doc) -> bool:
        """RC-51 (invariant 216): True when an enrichment run holds the document's lease; that run is
        asked to stop through the cancel flag of the task its lease value names ("<task id>:<uuid>",
        invariant 215), and the caller refuses the delete for now. The run releases the lease when it
        stops; a dead worker's lease expires (1800 s). A Redis error answers False: the delete goes on."""
        key = artifact_enrichment_lock_key(doc.kb_id, doc.id)
        try:
            holder = REDIS_CONN.REDIS.get(key)
        except Exception:
            logging.warning("RC-51: could not read the enrichment lease %s", key, exc_info=True)
            return False
        if holder is None:
            return False
        holder = holder.decode() if isinstance(holder, bytes) else str(holder)
        task_id = holder.split(":", 1)[0]
        if task_id:
            REDIS_CONN.set(f"{task_id}-cancel", "x")
        logging.info("Document %s deletion is waiting for enrichment run %s to stop", doc.id, holder)
        return True

    @staticmethod
    def _enrichment_lease_task_id(doc_id, kb_id):
        """The task id the document's enrichment lease names ("<task id>:<uuid>", invariant 215), or None.
        Read through REDIS_CONN.REDIS: RedisDB.get swallows errors as None, which would read as "no lease".
        A Redis error raises."""
        holder = REDIS_CONN.REDIS.get(artifact_enrichment_lock_key(kb_id, doc_id))
        if holder is None:
            return None
        holder = holder.decode() if isinstance(holder, bytes) else str(holder)
        return holder.split(":", 1)[0] or None

    @classmethod
    def stop_additive_runs_for_reparse(cls, doc) -> bool:
        """RC-59 (invariant 219), step A of a re-parse, called after the site's guard and before its first
        mutation: sets the cancel flag of every additive row (artifact_enrichment, per-doc RAPTOR) still in
        flight (0 <= progress < 1) and of the task the enrichment lease names (its row may be gone).
        False when the lease could not be read or a flag not written; the caller refuses the re-parse.
        RedisDB.set never raises, so its return value is the only failure signal."""
        from api.db.services.task_service import TaskService, is_document_ingestion_task

        doc_id, kb_id = (doc["id"], doc["kb_id"]) if isinstance(doc, dict) else (doc.id, doc.kb_id)
        task_ids = [
            t.id for t in TaskService.query(doc_id=doc_id)
            if not is_document_ingestion_task(t.task_type) and 0 <= (t.progress or 0) < 1
        ]
        try:
            lease_task_id = cls._enrichment_lease_task_id(doc_id, kb_id)
        except Exception:
            logging.warning("RC-59: could not read the enrichment lease of document %s", doc_id, exc_info=True)
            return False
        if lease_task_id and lease_task_id not in task_ids:
            task_ids.append(lease_task_id)
        stopped = True
        for task_id in task_ids:
            if not REDIS_CONN.set(f"{task_id}-cancel", "x"):
                logging.warning("RC-59: could not set the cancel flag of task %s (document %s)", task_id, doc_id)
                stopped = False
        return stopped

    @classmethod
    def flag_lease_holder_for_reparse(cls, doc):
        """RC-59 (invariant 219), the Redis half of step B: flags the enrichment lease holder again (a run that
        took the lease after step A). Best effort: a Redis failure is logged and the caller deletes the rows anyway.
        C3 (invariant 317): the reset calls it before its transaction, then deletes the rows inside it."""
        doc_id, kb_id = (doc["id"], doc["kb_id"]) if isinstance(doc, dict) else (doc.id, doc.kb_id)
        try:
            lease_task_id = cls._enrichment_lease_task_id(doc_id, kb_id)
            if lease_task_id and not REDIS_CONN.set(f"{lease_task_id}-cancel", "x"):
                logging.warning("RC-59: could not flag enrichment run %s of document %s", lease_task_id, doc_id)
        except Exception:
            logging.warning("RC-59: could not read the enrichment lease of document %s", doc_id, exc_info=True)

    @staticmethod
    def delete_task_rows_in_transaction(task_ids):
        """C3 (invariant 317), the row half of step B inside the caller's open transaction: a bare DELETE, no
        connection context (closing one inside a transaction raises). ``task_ids`` are the rows the caller read
        FOR UPDATE; that read's gap lock makes them every row of the document."""
        if not task_ids:
            return 0
        return Task.delete().where(Task.id.in_(list(task_ids))).execute()

    @classmethod
    def delete_tasks_for_reparse(cls, doc):
        """RC-59 (invariant 219), step B: deletes the document's task rows for a re-parse after flagging the
        enrichment lease holder again (a run that took the lease after step A). The flag is best effort: a
        Redis failure is logged and the rows are deleted anyway."""
        from api.db.services.task_service import TaskService

        doc_id = doc["id"] if isinstance(doc, dict) else doc.id
        cls.flag_lease_holder_for_reparse(doc)
        TaskService.filter_delete([Task.doc_id == doc_id])

    @staticmethod
    def drop_artifact_enrichment_vlm_decisions(kb_id, doc_id):
        """RC-51 (invariant 216): delete the document's §3c residual-VLM decision hash when its answers
        can no longer hit (document delete, re-parse). Best-effort: a Redis failure is logged and
        leaves the hash; it never fails the delete or the parse. No TTL — invariant 156 keeps the
        answers across complete enrichment runs of one parse."""
        key = artifact_enrichment_vlm_decisions_key(kb_id, doc_id)
        try:
            REDIS_CONN.REDIS.delete(key)
        except Exception:
            logging.warning("RC-51: could not delete the residual-VLM decision hash %s", key, exc_info=True)

    @staticmethod
    def _is_vision_enabled_for_doc(doc, kb) -> bool:
        """Effective vision-enable for a document (thin wrapper over the vision
        SSoT). Gates the vision-only all-or-nothing failure purge below."""
        return is_vision_enabled_for_doc(
            getattr(doc, "parser_config", None),
            getattr(kb, "parser_config", None),
        )

    @classmethod
    def _purge_document_chunks(cls, doc, tenant_id):
        """Wipe every indexed artifact for a document by doc_id: images,
        text chunks, vision points, and document metadata. Used for
        doc-level all-or-nothing when standard ingestion ends in FAIL.
        A per-task failure cleanup cannot achieve this: a PDF is split into
        many page-tasks, so a mid-document failure leaves chunks from the
        page-tasks that ran after the failing one, plus dangling image/region
        references. Each step logs and continues; the doc is failed regardless."""
        cleanup_ok = True
        try:
            cls.detach_document_qdrant_ownership(doc, tenant_id)
        except Exception as e:
            cleanup_ok = False
            logging.warning(f"Failed-doc cleanup: derived Qdrant ownership for {doc.id}: {e}")
        # RC-267 (invariant 291): the purge acts on the dataset's current generation plus legacy; a stale task's
        # points in an older generation are the sweep's. A failed read skips both vision steps (cleanup_ok False).
        vision_generation_known = True
        try:
            vision_generation = KnowledgebaseService.get_vision_generation(doc.kb_id)
        except Exception as e:
            vision_generation_known = False
            cleanup_ok = False
            logging.warning(f"Failed-doc cleanup: vision generation of dataset {doc.kb_id} for {doc.id}: {e}")
        try:
            if vision_generation_known:
                cls.delete_chunk_images(doc, tenant_id, generation=vision_generation)
        except Exception as e:
            cleanup_ok = False
            logging.warning(f"Failed-doc cleanup: images for {doc.id}: {e}")
        try:
            settings.docStoreConn.delete({"doc_id": doc.id}, search.index_name(tenant_id), doc.kb_id)
        except Exception as e:
            cleanup_ok = False
            logging.warning(f"Failed-doc cleanup: text chunks for {doc.id}: {e}")
        try:
            if vision_generation_known:
                cls.delete_vision_points_by_doc_id(doc.id, tenant_id, doc.kb_id, raise_on_error=True, generation=vision_generation)
        except Exception as e:
            cleanup_ok = False
            logging.warning(f"Failed-doc cleanup: vision points for {doc.id}: {e}")
        try:
            if DocMetadataService.delete_document_metadata(doc.id, doc.kb_id, tenant_id) is False:
                cleanup_ok = False
                logging.warning(f"Failed-doc cleanup: metadata for {doc.id} was not deleted")
        except Exception as e:
            cleanup_ok = False
            logging.warning(f"Failed-doc cleanup: metadata for {doc.id}: {e}")
        # Reuse invalidation: an index wipe MUST also drop the doc's task rows.
        # reuse_prev_task_chunks trusts any prev row with progress==1.0 without
        # checking the index, so a re-run after this purge would otherwise
        # "resume" into a DONE doc whose index only holds the re-executed pages
        # (observed live 2026-07-02). Same rule as cleanup_partial_document_index.
        if cleanup_ok:
            try:
                from api.db.services.task_service import TaskService
                TaskService.filter_delete([Task.doc_id == doc.id])
            except Exception as e:
                cleanup_ok = False
                logging.warning(f"Failed-doc cleanup: task rows for {doc.id}: {e}")
        return cleanup_ok

    # document.progress_msg is a MySQL TEXT column (65,535 bytes). The
    # aggregated per-task messages of a large vision doc exceed that (a
    # 490-page book produced >64KB), and MySQL silently keeps the HEAD — so
    # the NEWEST progress lines vanish from the GUI (observed 2026-07-02:
    # log "truncated after page 277"). Keep the tail (latest status) and say
    # so explicitly instead of letting the DB cut silently.
    _PROGRESS_MSG_MAX_CHARS = 60000

    @classmethod
    def _cap_progress_msg(cls, msg: str) -> str:
        if len(msg) <= cls._PROGRESS_MSG_MAX_CHARS:
            return msg
        tail = msg[-cls._PROGRESS_MSG_MAX_CHARS:]
        cut = tail.find("\n")
        if 0 <= cut < len(tail) - 1:
            tail = tail[cut + 1:]
        return "[...older progress lines trimmed (message exceeded the 64KB display column)...]\n" + tail

    @classmethod
    @DB.connection_context()
    def update_progress(cls):
        docs = cls.get_unfinished_docs()

        cls._sync_progress(docs)
        # A settled-DONE doc whose enrichment FAILED is not in get_unfinished_docs, so re-fire the
        # enrichment queue for it here (review A / finding 1). Never raises.
        cls._resweep_artifact_enrichment()

    @classmethod
    @DB.connection_context()
    def update_progress_immediately(cls, docs: list[dict]):
        if not docs:
            return

        cls._sync_progress(docs, immediate=True)

    @classmethod
    @DB.connection_context()
    def _sync_progress(cls, docs: list[dict], immediate: bool = False):
        """``immediate``: the executor-side settle (``update_progress_immediately``); the settle gate then retries a
        lock error in place and, for a virtual document (never revisited by the periodic loop), raises it."""
        from api.db.services.task_service import TaskService, is_document_ingestion_task

        for d in docs:
            try:
                tsks = TaskService.query(doc_id=d["id"], order_by=Task.create_time)
                if not tsks:
                    continue
                # Additive tier1 artifact-enrichment tasks must never drag the
                # document's parse/settle state: exclude them from finished/bad/
                # prg and the divisor so an in-flight or failed enrichment cannot
                # flip a DONE doc to RUNNING, FAIL a parsed doc, or divide by zero
                # on a backfill-only doc. Enrichment status is tracked separately.
                # (No such rows exist in production until slice 2 wires queueing,
                # so this is a no-op there; it is exercised by injected-row tests.)
                settle_tsks = [t for t in tsks if (t.task_type or "").lower() != ARTIFACT_ENRICHMENT_TASK_TYPE]
                if not settle_tsks:
                    continue
                msg = []
                prg = 0
                finished = True
                bad = 0
                e, doc = DocumentService.get_by_id(d["id"])
                status = doc.run  # TaskStatus.RUNNING.value
                cancelled = status == TaskStatus.CANCEL.value
                doc_progress = doc.progress if doc and doc.progress else 0.0
                special_task_running = False
                priority = 0
                has_ingestion_task = False
                # Count this document's own not-yet-started tasks per priority so
                # they can be excluded from the "tasks ahead in the queue" figure
                # for the matching priority queue.
                own_queued_by_priority = {}
                for t in settle_tsks:
                    task_type = (t.task_type or "").lower()
                    has_ingestion_task = has_ingestion_task or is_document_ingestion_task(t.task_type)
                    if task_type in PIPELINE_SPECIAL_PROGRESS_FREEZE_TASK_TYPES:
                        special_task_running = True
                    if 0 <= t.progress < 1:
                        finished = False
                    if t.progress == -1:
                        bad += 1
                    if (t.progress or 0) == 0:
                        own_queued_by_priority[t.priority] = own_queued_by_priority.get(t.priority, 0) + 1
                    prg += t.progress if t.progress >= 0 else 0
                    if (t.progress_msg or "").strip():
                        msg.append(t.progress_msg)
                    priority = max(priority, t.priority)
                prg /= len(settle_tsks)
                purged_failed_doc = False
                if finished and (bad or cancelled):
                    prg = 0 if cancelled else -1
                    status = TaskStatus.CANCEL.value if cancelled else TaskStatus.FAIL.value
                    # Doc-level all-or-nothing for every standard ingestion: when a document
                    # ends FAIL, wipe every artifact by doc_id. A per-task
                    # cleanup can't achieve this — a PDF is many page-tasks, so a
                    # mid-document failure leaves later pages' chunks plus a stale
                    # chunk_num. "finished" means every task has settled, so this
                    # is the retry-safe boundary (no re-insertion can follow).
                    # Do not gate on chunk_num: a batch can commit Qdrant rows
                    # before the SQL counters are incremented. Keep task rows
                    # until every store deletion succeeds so this settle loop
                    # can retry a transient cleanup failure.
                    #
                    # B3 (artifact-enrichment slice 3a): do NOT wipe a parsed
                    # doc when the CANCEL is only stopping additive enrichment.
                    # `settle_tsks` already excludes artifact_enrichment rows, so
                    # `bad`/`finished` are parse+raptor only; `cancelled` is
                    # doc-level. Skip the purge iff the doc was cancelled while
                    # every INGESTION task had already completed AND an
                    # artifact_enrichment row exists (that row is in `tsks`, not
                    # `settle_tsks`); RC-45 below widens this to any additive row. Parse FAIL (`bad`) and cancel-mid-parse
                    # (some ingestion task not complete) still purge. 3b invariant:
                    # enrichment is only queued after parse is DONE, so no
                    # enrichment row coexists with an in-flight parse.
                    #
                    # RC-45: the same holds for every additive (non-ingestion)
                    # row, not only enrichment, as `TaskService.update_progress`
                    # already says. When every ingestion task completed and the
                    # document is not cancelled, a -1 can only come from an
                    # additive row: the parse stands, so the document ends DONE
                    # unpurged. A cancelled document stays CANCEL (a stop or a
                    # pending delete may already have discarded the parse);
                    # only the purge is skipped, as B3 did for enrichment.
                    ingestion_settle_tsks = [t for t in settle_tsks if is_document_ingestion_task(t.task_type)]
                    all_ingestion_complete = bool(ingestion_settle_tsks) and all((t.progress or 0) >= 1 for t in ingestion_settle_tsks)
                    additive_row_exists = len(tsks) != len(ingestion_settle_tsks)
                    parse_stands = all_ingestion_complete and additive_row_exists
                    if parse_stands and not cancelled:
                        prg = 1
                        status = TaskStatus.DONE.value
                    elif has_ingestion_task and not parse_stands:
                        try:
                            ok_kb, kb = KnowledgebaseService.get_by_id(doc.kb_id)
                            if ok_kb:
                                purged_failed_doc = cls._purge_document_chunks(doc, kb.tenant_id)
                        except Exception as e:
                            logging.exception(f"Doc-level failure cleanup error for {doc.id}: {e}")
                elif finished:
                    prg = 1
                    status = TaskStatus.DONE.value
                elif not finished:
                    # CANCEL is the durable drain barrier. Do not temporarily
                    # publish RUNNING while sibling page workers are settling:
                    # that can make a cancelled document reusable or allow a
                    # second parse request before the final purge.
                    status = TaskStatus.CANCEL.value if cancelled else TaskStatus.RUNNING.value

                # only for special task and parsed docs and unfinished
                freeze_progress = special_task_running and doc_progress >= 1 and not finished
                msg = "\n".join(sorted(msg))
                begin_at = d.get("process_begin_at")
                if not begin_at:
                    begin_at = datetime.now()
                    # fallback
                    cls.update_by_id(d["id"], {"process_begin_at": begin_at})

                info = {"process_duration": max(datetime.timestamp(datetime.now()) - begin_at.timestamp(), 0), "run": status}
                if purged_failed_doc:
                    # Chunks were wiped — zero the document's counters and take
                    # them back out of the knowledge base totals (invariant 170).
                    # The purge already dropped the task rows, so this settle
                    # write is the last chance: on failure still zero the
                    # document rather than leave it unsettled.
                    try:
                        cls.reset_chunk_counts(doc.id, 0, 0)
                    except Exception:
                        logging.exception("Failed-doc cleanup: knowledge base counters for %s were not adjusted", doc.id)
                        info["chunk_num"] = 0
                        info["token_num"] = 0
                if prg != 0 and not freeze_progress:
                    info["progress"] = prg
                if msg:
                    info["progress_msg"] = cls._cap_progress_msg(msg)
                    if msg.endswith("created task graphrag") or msg.endswith("created task raptor") or msg.endswith("created task mindmap"):
                        # Exclude this document's own queued tasks in the same
                        # priority queue: they are not "ahead" of itself, they
                        # ARE the work being waited on.
                        queue_ahead = max(0, get_queue_length(priority) - own_queued_by_priority.get(priority, 0))
                        info["progress_msg"] += "\n%d tasks are ahead in the queue..." % queue_ahead
                else:
                    queue_ahead = max(0, get_queue_length(priority) - own_queued_by_priority.get(priority, 0))
                    info["progress_msg"] = "%d tasks are ahead in the queue..." % queue_ahead
                info["update_time"] = current_timestamp()
                info["update_date"] = get_format_time()
                stored_run = doc.run
                if status == TaskStatus.DONE.value and stored_run != TaskStatus.DONE.value:
                    # RC-267 (invariant 291; N-A, V2, V3): the transition into DONE goes through the settle gate.
                    if not cls._settle_into_done(doc, stored_run, info, immediate=immediate):
                        continue
                elif status == TaskStatus.DONE.value:
                    # Revisit of a DONE document (additive rows): write only if it is still DONE, so a re-parse that
                    # flipped it to RUNNING since the read above is never overwritten (N-A, narrowed).
                    if not cls.model.update(info).where((cls.model.id == d["id"]) & (cls.model.run == TaskStatus.DONE.value)).execute():
                        continue
                elif status == TaskStatus.RUNNING.value and stored_run == TaskStatus.UNSTART.value:
                    # C3 (invariant 317): a stored UNSTART cannot tell a reset that committed after the row read above
                    # from a connector window; the RUNNING gate re-reads the rows under the document lock.
                    if not cls._settle_into_running(doc, info, immediate=immediate):
                        continue
                else:
                    update_condition = cls.model.id == d["id"]
                    if cancelled:
                        update_condition &= cls.model.run == TaskStatus.CANCEL.value
                    else:
                        update_condition &= (cls.model.run.is_null(True)) | (cls.model.run != TaskStatus.CANCEL.value)
                    if status == TaskStatus.RUNNING.value and stored_run != TaskStatus.FAIL.value:
                        # C3 (invariant 317): a stale RUNNING never lands over a reset that committed after the
                        # document read (the reset only writes UNSTART). Not for FAIL: a concurrent purge writes FAIL
                        # without the reset (pre-existing, G3), and the CAS cannot tell it apart.
                        update_condition &= cls.model.run.is_null(True) if stored_run is None else (cls.model.run == stored_run)
                    cls.model.update(info).where(update_condition).execute()
                if finished and not bad and not cancelled:
                    # Batch-tail visual-graph auto-run (opt-in per KB). Fully
                    # exception-proofed: this settle loop is a hot invariant
                    # path and must never break on an optional feature.
                    cls._maybe_queue_visual_graph(d)
                    # Per-document tier1 artifact-group enrichment (opt-in per
                    # KB/doc, off by default). `finished` here is over settle_tsks
                    # (parse+raptor, enrichment excluded), so this is exactly the
                    # settle-to-DONE moment. Idempotent via the version +
                    # in-flight skip-queue guards inside the helper.
                    cls._maybe_queue_artifact_enrichment(d, doc)
            except SettleGateLockError:
                raise
            except Exception as e:
                if str(e).find("'0'") < 0:
                    logging.exception("fetch task exception")

    # ---- RC-267 settle gate (invariant 291) -----------------------------------------------------------------------

    @staticmethod
    def _computes_done(tasks) -> bool:
        """Whether a non-cancelled document's task rows settle it DONE, by the same rules as ``_sync_progress``:
        every settle row (artifact enrichment excluded) finished, and either none failed or every ingestion row
        completed with an additive row present (RC-45: a failed additive row does not fail the parse)."""
        from api.db.services.task_service import is_document_ingestion_task

        settle = [t for t in tasks if (t.task_type or "").lower() != ARTIFACT_ENRICHMENT_TASK_TYPE]
        if not settle or any(0 <= t.progress < 1 for t in settle):
            return False
        if not any(t.progress == -1 for t in settle):
            return True
        ingestion = [t for t in settle if is_document_ingestion_task(t.task_type)]
        return bool(ingestion) and all((t.progress or 0) >= 1 for t in ingestion) and len(tasks) != len(ingestion)

    @classmethod
    def _gate_lock_document(cls, doc_id):
        # Primary-key equality: a record lock, no gap lock (V3: document first, as reset_chunk_counts and
        # credit_task_chunks take it).
        return cls.model.select(cls.model.id, cls.model.kb_id, cls.model.run).where(cls.model.id == doc_id).for_update().first()

    @classmethod
    def _gate_share_dataset(cls, kb_id):
        # FOR SHARE on the primary key: two settlers share it; the bump's FOR UPDATE waits for both and is waited on.
        return Knowledgebase.select(Knowledgebase.id, Knowledgebase.vision_generation).where(Knowledgebase.id == kb_id).for_update("FOR SHARE").first()

    @classmethod
    def _gate_task_rows(cls, doc_id):
        # The first plain read after the locks: its REPEATABLE READ snapshot starts here, after both locks were taken.
        return list(Task.select(Task.id, Task.task_type, Task.progress, Task.vision_generation).where(Task.doc_id == doc_id))

    @classmethod
    def _settle_done_gate(cls, doc_id, stored_run, info):
        """One transaction: the document row FOR UPDATE, then its dataset row FOR SHARE; re-read ``run`` and the task
        rows under them (N-A); DONE only if they still settle DONE and every ingestion task's stamp equals the
        dataset's generation; the write is conditional on the ``run`` read. Writes nothing else (the FAIL purge and the
        counters stay outside). Returns ``("done", None)``, ``("changed", None)`` (nothing written: a newer state
        wins, the next settle cycle decides) or ``("stale", (stamps, generation))``."""
        from api.db.services.task_service import is_document_ingestion_task

        if DB.in_transaction():
            raise RuntimeError("the settle gate must be the outermost transaction")
        with DB.atomic():
            row = cls._gate_lock_document(doc_id)
            if row is None or row.run != stored_run:
                return "changed", None
            kb = cls._gate_share_dataset(row.kb_id)
            if kb is None:
                return "changed", None
            tasks = cls._gate_task_rows(doc_id)
            if not cls._computes_done(tasks):
                return "changed", None
            generation = int(kb.vision_generation)
            stamps = sorted({int(t.vision_generation) for t in tasks if is_document_ingestion_task(t.task_type)})
            if any(stamp != generation for stamp in stamps):
                return "stale", (stamps, generation)
            run_matches = cls.model.run.is_null(True) if stored_run is None else (cls.model.run == stored_run)
            written = cls.model.update(info).where((cls.model.id == doc_id) & run_matches).execute()
            return ("done" if written else "changed"), None

    @classmethod
    def _settle_into_done(cls, doc, stored_run, info, immediate=False) -> bool:
        """The transition into DONE through ``_settle_done_gate``. True only when the DONE write matched (the caller
        then runs the DONE hooks). A stale stamp ends the document FAIL through the existing purge (current generation
        plus legacy), outside the gate's transaction. A deadlock or lock-wait timeout inside the gate rolls back and is
        retried by the next settle cycle; on the executor-side settle (``immediate``) it is retried in place first and,
        for a virtual document, which the periodic loop never revisits, raised as ``SettleGateLockError``."""
        gate = retry_db_operation(cls._settle_done_gate) if immediate else cls._settle_done_gate
        try:
            outcome, detail = gate(doc.id, stored_run, info)
        except (OperationalError, InterfaceError) as e:
            if immediate and getattr(doc, "type", None) == FileType.VIRTUAL.value:
                raise SettleGateLockError(f"settle gate of virtual document {doc.id} failed after retries: {e}") from e
            logging.warning("settle gate of document %s rolled back (%s); the next settle cycle retries", doc.id, e)
            return False
        if outcome == "stale":
            stamps, generation = detail
            cls._fail_stale_generation(doc, stored_run, info, stamps, generation)
            return False
        return outcome == "done"

    @classmethod
    def _settle_into_running(cls, doc, info, immediate=False) -> bool:
        """C3 (invariant 317): the RUNNING write over a stored UNSTART, through ``_settle_running_gate``. True only when
        it matched. Lock errors are handled as in ``_settle_into_done``: rolled back and left to the next settle cycle,
        retried in place on the executor-side settle and, for a virtual document, raised as ``SettleGateLockError``."""
        gate = retry_db_operation(cls._settle_running_gate) if immediate else cls._settle_running_gate
        try:
            return gate(doc.id, info)
        except (OperationalError, InterfaceError) as e:
            if immediate and getattr(doc, "type", None) == FileType.VIRTUAL.value:
                raise SettleGateLockError(f"running gate of virtual document {doc.id} failed after retries: {e}") from e
            logging.warning("running gate of document %s rolled back (%s); the next settle cycle retries", doc.id, e)
            return False

    @classmethod
    def _settle_running_gate(cls, doc_id, info) -> bool:
        """One transaction: the document row FOR UPDATE, ``run`` still UNSTART, then the task rows (plain read, its
        snapshot taken after the lock); RUNNING only while a settle row (artifact enrichment excluded) still exists,
        conditional on ``run == UNSTART``. A reset that committed after the settle's row read deleted the rows, so
        nothing is written and the reset document stays UNSTART. Takes no task-row lock (no cycle with the reset)."""
        if DB.in_transaction():
            raise RuntimeError("the running gate must be the outermost transaction")
        with DB.atomic():
            row = cls._gate_lock_document(doc_id)
            if row is None or row.run != TaskStatus.UNSTART.value:
                return False
            if not any((t.task_type or "").lower() != ARTIFACT_ENRICHMENT_TASK_TYPE for t in cls._gate_task_rows(doc_id)):
                return False
            written = cls.model.update(info).where((cls.model.id == doc_id) & (cls.model.run == TaskStatus.UNSTART.value)).execute()
            return bool(written)

    @classmethod
    def _fail_stale_generation(cls, doc, stored_run, info, stamps, generation):
        """A parse whose tasks were stamped with an older vision generation than its dataset's ends FAIL: its points
        are in a collection nothing reads. Purged like any failed parse (current generation plus legacy; the stale
        generation is the sweep's); the write is conditional on the ``run`` read, so a newer parse is never failed."""
        purged = False
        try:
            ok_kb, kb = KnowledgebaseService.get_by_id(doc.kb_id)
            if ok_kb:
                purged = cls._purge_document_chunks(doc, kb.tenant_id)
        except Exception as e:
            logging.exception(f"Stale-generation cleanup error for {doc.id}: {e}")
        reason = (f"{datetime.now().strftime('%H:%M:%S')} The dataset's vision settings changed during this parse "
                  f"(vision generation {', '.join(str(s) for s in stamps)} -> {generation}); re-parse the document.")
        fail_info = {k: v for k, v in info.items() if k in ("process_duration", "update_time", "update_date")}
        fail_info.update(run=TaskStatus.FAIL.value, progress=-1,
                         progress_msg=cls._cap_progress_msg("\n".join(m for m in (info.get("progress_msg"), reason) if m)))
        if purged:
            try:
                cls.reset_chunk_counts(doc.id, 0, 0)
            except Exception:
                logging.exception("Stale-generation cleanup: knowledge base counters for %s were not adjusted", doc.id)
                fail_info["chunk_num"] = 0
                fail_info["token_num"] = 0
        run_matches = cls.model.run.is_null(True) if stored_run is None else (cls.model.run == stored_run)
        cls.model.update(fail_info).where((cls.model.id == doc.id) & run_matches).execute()
        logging.warning("document %s: tasks stamped vision generation %s, dataset at %s: FAIL", doc.id, stamps, generation)

    @classmethod
    def _maybe_queue_visual_graph(cls, doc_row: dict):
        """Auto-queue a visual-graph build at the tail of an ingestion batch.

        Fires only when (a) the KB opted in via
        ``parser_config.visual_graph_enabled``, (b) this doc is the batch's
        last finisher (no sibling doc still RUNNING), and (c) no build task is
        already in flight. Rebuilds are idempotent, so the benign race (two
        finishers passing (b) together) costs a duplicate build, never
        corruption. Never raises: an optional feature must not break the
        settle loop.
        """
        try:
            ok_kb, kb = KnowledgebaseService.get_by_id(doc_row["kb_id"])
            if not ok_kb or not ((kb.parser_config or {}).get("visual_graph_enabled") or False):
                return
            running = (
                cls.model.select(cls.model.id)
                .where(
                    (cls.model.kb_id == kb.id)
                    & (cls.model.run == TaskStatus.RUNNING.value)
                    & (cls.model.id != doc_row["id"])
                )
                .count()
            )
            if running:
                return
            from api.db.services.task_service import GRAPH_RAPTOR_FAKE_DOC_ID, TaskService

            existing = getattr(kb, "visual_graph_task_id", None)
            if existing:
                ok_task, task = TaskService.get_by_id(existing)
                if ok_task and task and task.progress not in (-1, 1):
                    return
            # `doc_ids` is not what the build reads — the visual graph is
            # KB-scoped — but the executor needs one REAL document id to join
            # through to the tenant. Queued without it, the task row is looked
            # up by the sentinel doc id, resolves to nothing, and the build
            # dies at startup as "collect task ... is unknown".
            task_id = queue_raptor_o_graphrag_tasks(
                sample_doc=doc_row, ty="visual_graph", priority=0, fake_doc_id=GRAPH_RAPTOR_FAKE_DOC_ID, doc_ids=[doc_row["id"]]
            )
            KnowledgebaseService.update_by_id(kb.id, {"visual_graph_task_id": task_id})
            logging.info("visual_graph: auto-queued build %s for KB %s (batch tail)", task_id, kb.id)
        except Exception:
            logging.exception("visual_graph auto-queue failed (non-fatal)")

    @classmethod
    def _maybe_queue_artifact_enrichment(cls, doc_row: dict, doc):
        """Queue a PER-DOCUMENT tier1 artifact-group enrichment task at the moment
        a document settles DONE (RFC §4, slice 3b-2). Off by default.

        Unlike ``_maybe_queue_visual_graph`` this is NOT KB fan-out: it queues one
        task onto the ``common`` stream with the REAL doc_id (so ``get_task``'s
        JOIN hydrates parser_config / kb_parser_config / tenant_id / language),
        never via ``queue_raptor_o_graphrag_tasks`` / a typed stream, and never
        seeds the chunking counter (the row has a task_type) or writes
        ``doc.run`` / ``doc.progress`` (the settle loop excludes enrichment rows,
        so the doc stays DONE). Never raises: an optional feature must not break
        the settle loop.

        Two skip-queue guards keep the unbounded settle poll from re-queueing
        (RFC §4 H2): the stored ``artifact_enrichment_version`` equalling the
        current analysis version (post-success no-op), and a live enrichment task
        for this doc whose progress is not terminal (-1 / 1) already in flight.
        """
        try:
            from api.db.services.task_service import TaskService

            ok_kb, kb = KnowledgebaseService.get_by_id(doc.kb_id)
            if not ok_kb:
                return
            # Gate: RAW doc + KB configs (never the merged effective-vision dict,
            # which would let the KB clobber a doc-level opt-out).
            if not is_artifact_enrichment_enabled_for_doc(getattr(doc, "parser_config", None), kb.parser_config):
                return
            # Skip-queue #1 (post-success): the doc was already enriched at the
            # current EXPECTED version — the SSoT that also folds in the §3c VLM lane
            # (a model change / lane toggle advances it → re-enrich; nothing else does).
            # Reparse clears this (begin2parse).
            expected_version = expected_artifact_enrichment_version(getattr(doc, "parser_config", None), kb.parser_config)
            if (getattr(doc, "artifact_enrichment_version", None) or "") == expected_version:
                return
            # Skip-queue #2 (in-flight): a queued/running enrichment row exists.
            # progress 0 / partial is in-flight; -1 (failed/abandoned) and 1
            # (done) are terminal and do not block a re-queue.
            for t in TaskService.query(doc_id=doc.id):
                if (t.task_type or "").lower() != ARTIFACT_ENRICHMENT_TASK_TYPE:
                    continue
                prog = t.progress if t.progress is not None else 0.0
                if prog != -1 and prog != 1:
                    return
            # Skip-queue #3 (in-flight, lock): the single-flight lock is the ground truth for
            # "a run owns this doc". It outlives its task row — a worker killed by a restart
            # leaves the row terminal while its lease still runs — and every task queued
            # meanwhile abandoned at the lock (-1, terminal) and was re-queued on the next
            # poll: 2,171 abandoned tasks for one doc in 6 minutes (2026-09-23). A Redis error
            # propagates to the non-fatal handler below, so nothing is queued blind.
            if REDIS_CONN.REDIS.exists(artifact_enrichment_lock_key(doc.kb_id, doc.id)):
                return
            priority = doc_row.get("priority", 0) or 0
            hasher = xxhash.xxh64()
            hasher.update(f"{doc.id}:{expected_version}".encode("utf-8"))
            task = {
                "id": get_uuid(),
                "doc_id": doc.id,
                "task_type": ARTIFACT_ENRICHMENT_TASK_TYPE,
                "from_page": MAXIMUM_TASK_PAGE_NUMBER,
                "to_page": MAXIMUM_TASK_PAGE_NUMBER,
                "progress": 0.0,
                "priority": priority,
                "digest": hasher.hexdigest(),
                "progress_msg": datetime.now().strftime("%H:%M:%S") + " created task " + ARTIFACT_ENRICHMENT_TASK_TYPE,
                "begin_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                # RC-267 (T3, invariant 291): the generation of the dataset row the gate above decided on.
                "vision_generation": int(kb.vision_generation),
            }
            bulk_insert_into_db(Task, [task], True)
            # RC-48 (invariant 217): a row left at 0.0 without a message would block skip #2 forever,
            # so a failed enqueue deletes the row and the next settle or resweep re-queues. Deleted, not
            # -1: a persistent fault would add a -1 row per poll, and a False can hide a landed XADD,
            # whose message the executor drops when the row is gone.
            try:
                queued = REDIS_CONN.queue_product(settings.get_svr_queue_name(priority, "common"), message=task)
                error = None if queued else "queue_product returned False"
            except Exception as e:
                error = repr(e)
            if error:
                TaskService.filter_delete([Task.id == task["id"]])
                logging.error("artifact_enrichment: enqueue of task %s for doc %s failed (%s); row deleted, the next poll re-queues", task["id"], doc.id, error)
                return
            logging.info("artifact_enrichment: queued task %s for doc %s (batch tail)", task["id"], doc.id)
        except Exception:
            logging.exception("artifact_enrichment auto-queue failed (non-fatal)")

    # The doc-level enrichment override keys. A change to any of these on a settled doc must
    # re-enrich it (config-change backfill), so the write site triggers on their change.
    _ENRICHMENT_CONFIG_KEYS = ("artifact_enrichment_enabled", "artifact_enrichment_vlm_model", "artifact_heading_prefix_enabled")

    @classmethod
    def apply_enrichment_override_reset(cls, parser_config, reset_keys):
        """Delete requested per-document enrichment-override keys from ``parser_config`` IN PLACE so
        the document inherits the dataset again (RFC §10). Restricted to the enrichment override
        allowlist (``_ENRICHMENT_CONFIG_KEYS``) — other requested keys are ignored — because a merge
        cannot remove a key by omission and the gate fields ``exclude_if=None`` (a null can't reach
        the merge). Returns True if anything was removed (so the caller knows a change occurred)."""
        if not reset_keys or not isinstance(parser_config, dict):
            return False
        removed = False
        for key in reset_keys:
            if key in cls._ENRICHMENT_CONFIG_KEYS and key in parser_config:
                parser_config.pop(key, None)
                removed = True
        return removed

    @classmethod
    def trigger_enrichment_backfill_on_config_change(cls, doc_id, old_parser_config, new_parser_config):
        """Event-driven per-DOCUMENT enrichment backfill (user 2026-09-15). When a document's
        enrichment override (enable / VLM model / heading-prefix) CHANGES via a per-doc config write
        (``update_document``), re-enrich the doc WITHOUT a reparse — enrichment is a tier-1 layer over
        existing tier0 chunks. This is the write-site trigger, NOT a standing scan: it covers exactly
        the cases the settle resweep's KB-level clause misses (a per-doc override whose stored version
        coincidentally equals the KB's, or an opt-in in a KB that has enrichment off), with no
        starvation risk (nothing is scanned repeatedly).

        Only a real value CHANGE to one of the 3 keys triggers (mirrors
        ``_propagate_vision_settings_to_unparsed_documents``), so unrelated doc saves (rename/metadata/
        chunk-method) never re-queue. REFETCHES the doc so the gate + expected-version see the PERSISTED
        merged config (the caller's in-memory ``doc`` is pre-update — codex review HIGH), and only fires
        for a settled DONE doc (a mid-parse doc's own settle will enrich the fresh content). The guarded
        ``_maybe_queue_artifact_enrichment`` (enabled + version-stale + in-flight) makes the exact
        decision, so a conservative over-trigger (e.g. doc ``false`` while the KB is already off) safely
        no-ops. Never raises — an optional feature must not break the document update."""
        try:
            old_pc = old_parser_config or {}
            new_pc = new_parser_config or {}
            if not any(old_pc.get(k) != new_pc.get(k) for k in cls._ENRICHMENT_CONFIG_KEYS):
                return
            ok, doc = cls.get_by_id(doc_id)  # refetch: authoritative post-write merged config
            if not ok or doc is None or str(doc.run) != TaskStatus.DONE.value:
                return  # not DONE → its own parse settle will enrich the fresh content
            cls._maybe_queue_artifact_enrichment({"id": doc.id, "priority": getattr(doc, "priority", 0) or 0}, doc)
        except Exception:
            logging.exception("artifact_enrichment: per-doc config-change backfill trigger failed for %s (non-fatal)", doc_id)

    @staticmethod
    def _enrichment_eligible_kbs(kbs):
        """PURE (testable): from KB rows, the ``[(kb_id, kb_expected_version)]`` whose parser_config
        enables enrichment OR heading-prefix at the KB level (the exact gate, not just a key match).
        ``kb_expected_version`` is what an INHERITING doc (no doc-level override) should carry once
        enriched — an inheriting doc whose stored version differs is stale and must be re-swept."""
        eligible = []
        for kb in kbs:
            pc = getattr(kb, "parser_config", None) or {}
            if is_artifact_enrichment_enabled_for_doc(None, pc) or is_artifact_heading_prefix_enabled_for_doc(None, pc):
                eligible.append((kb.id, expected_artifact_enrichment_version(None, pc)))
        return eligible

    @classmethod
    @DB.connection_context()
    def get_docs_needing_enrichment_resweep(cls):
        """VALID + non-VIRTUAL + DONE documents whose STORED ``artifact_enrichment_version`` no longer
        matches what their CURRENT config expects — i.e. enrichment is due. These are NOT selected by
        ``get_unfinished_docs`` (they are DONE, progress 1), so without this the settle poll never
        re-fires them (review A / finding 1). This covers BOTH:
          - CONFIG-CHANGE BACKFILL: enabling enrichment / picking a VLM model / toggling heading-prefix
            on an EXISTING dataset re-enriches its already-parsed docs WITHOUT a full reparse
            (enrichment is a tier-1 layer over existing tier0 chunks — no re-OCR/chunk/embed of tier0);
          - FAILED-TASK RETRY: a failed enrichment leaves the version stale, so it is the same condition.

        SELECTION is a superset; the EXACT per-doc decision stays with ``_maybe_queue_artifact_enrichment``
        (enabled gate + version-stale skip #1 + in-flight skip #2): for each KB enabled at the KB level,
        DONE docs whose stored version is NULL or != that KB's expected version (an inheriting doc that
        is stale). Because an inheriting doc's true expected IS the KB's, every selected doc is genuinely
        stale — the helper enqueues it, so the set strictly SHRINKS as docs get enriched and cannot
        starve (no permanent no-op occupies the batch). In-flight docs are excluded (a live
        0<=progress<1 enrichment task) so the batch budget advances; ``is_null(False)`` avoids the
        NOT-IN-with-NULL trap. Capped at ``ARTIFACT_ENRICHMENT_RESWEEP_BATCH`` per pass so enabling on a
        huge dataset drains over several ticks instead of flooding the queue. Ordered oldest-first.
        DISABLE semantics = RETAIN (user decision 2026-09-15): turning enrichment off just stops
        selecting the KB; existing GROUP points / prefixes stay and keep working (no rollback here).

        SCOPE — PER-DOC overrides: there is currently NO write path for a per-document enrichment
        override (the GUI/API expose only dataset-level enrichment settings), so a doc whose expected
        version differs from its KB's cannot exist, and a standing doc-level scan is deliberately NOT
        added — it would guard an unreachable case at the cost of a starving no-op selection (codex diff
        review HIGH). If per-doc override UI is ever added, the correct no-starvation trigger is to CLEAR
        the doc's ``artifact_enrichment_version`` at that config-write site (event-driven, as
        ``begin2parse`` already does for a reparse), NOT a standing scan — see
        vision_rag_enrichment_p4_DESIGN.md."""
        from common.constants import ARTIFACT_ENRICHMENT_RESWEEP_BATCH

        eligible = cls._enrichment_eligible_kbs(
            Knowledgebase.select(Knowledgebase.id, Knowledgebase.parser_config).where(
                Knowledgebase.status == StatusEnum.VALID.value,
                Knowledgebase.parser_config.contains("artifact_enrichment_enabled")
                | Knowledgebase.parser_config.contains("artifact_heading_prefix_enabled"),
            )
        )
        if not eligible:
            return []  # no enrichment-enabled KB → nothing to backfill (steady state is a no-op)

        # Per-eligible-KB version mismatch: an inheriting DONE doc whose stored version is stale.
        selection = None
        for kb_id, kb_expected in eligible:
            clause = (cls.model.kb_id == kb_id) & (
                cls.model.artifact_enrichment_version.is_null(True) | (cls.model.artifact_enrichment_version != kb_expected)
            )
            selection = clause if selection is None else (selection | clause)

        live_enrichment_docs = Task.select(Task.doc_id).where(
            (fn.LOWER(Task.task_type) == ARTIFACT_ENRICHMENT_TASK_TYPE)
            & (Task.progress >= 0) & (Task.progress < 1)
            & (Task.doc_id.is_null(False))
        )
        docs = (
            cls.model.select(cls.model.id)
            .where(
                cls.model.status == StatusEnum.VALID.value,
                ~(cls.model.type == FileType.VIRTUAL.value),
                cls.model.run == TaskStatus.DONE.value,
                selection,
                cls.model.id.not_in(live_enrichment_docs),
            )
            .order_by(cls.model.update_time.asc())
            .limit(ARTIFACT_ENRICHMENT_RESWEEP_BATCH)
        )
        return list(docs.dicts())

    @classmethod
    def _resweep_artifact_enrichment(cls):
        """Re-fire the enrichment queue for DONE docs whose enrichment is DUE — a config-change
        backfill (enable / model pick / heading toggle on an existing dataset, no reparse) or a
        failed-task retry (see ``get_docs_needing_enrichment_resweep``). Selection-only:
        ``_maybe_queue_artifact_enrichment``'s enabled + version-stale + in-flight guards decide
        whether to actually re-queue. Re-checks ``run == DONE`` per doc to narrow the
        reparse TOCTOU (a doc that started reparsing since selection is left to its own run — and the
        enrichment handler re-checks DONE + fences on the parse generation anyway). A duplicate task
        from a concurrent poller is benign: the handler's per-doc single-flight lock (RFC §5e) lets
        only one run. Never raises — an optional feature must not break the poll.

        Persistent failure is not a hot loop: a re-queued task is in-flight (skip #2 blocks further
        re-queue) until it terminates, so retries run at task-duration cadence and self-heal when the
        cause clears; there is deliberately no magic-number backoff or hard retry cap. The exception is a
        failed enqueue (RC-48, invariant 217): its row is deleted, so the doc is retried on every poll with
        one error log each, and no rows accumulate."""
        for d in cls.get_docs_needing_enrichment_resweep():
            try:
                ok, doc = cls.get_by_id(d["id"])
                if not ok or doc is None or str(doc.run) != TaskStatus.DONE.value:
                    continue  # reparsed / removed since selection → its own run handles it
                cls._maybe_queue_artifact_enrichment(d, doc)
            except Exception:
                logging.exception("artifact_enrichment resweep failed for doc %s (non-fatal)", d.get("id"))

    @classmethod
    @DB.connection_context()
    def get_kb_doc_count(cls, kb_id):
        return cls.model.select().where(cls.model.kb_id == kb_id).count()

    @classmethod
    @DB.connection_context()
    def get_all_kb_doc_count(cls):
        result = {}
        rows = cls.model.select(cls.model.kb_id, fn.COUNT(cls.model.id).alias("count")).group_by(cls.model.kb_id)
        for row in rows:
            result[row.kb_id] = row.count
        return result

    @classmethod
    @DB.connection_context()
    def do_cancel(cls, doc_id):
        try:
            _, doc = DocumentService.get_by_id(doc_id)
            return doc.run == TaskStatus.CANCEL.value or doc.progress < 0
        except Exception:
            pass
        return False

    @classmethod
    @DB.connection_context()
    def knowledgebase_basic_info(cls, kb_id: str) -> dict[str, int]:
        # cancelled: run == "2"
        cancelled = cls.model.select(fn.COUNT(1)).where((cls.model.kb_id == kb_id) & (cls.model.run == TaskStatus.CANCEL)).scalar()
        downloaded = cls.model.select(fn.COUNT(1)).where(cls.model.kb_id == kb_id, cls.model.source_type != "local").scalar()

        row = (
            cls.model.select(
                # finished: progress == 1
                fn.COALESCE(fn.SUM(Case(None, [(cls.model.progress == 1, 1)], 0)), 0).alias("finished"),
                # failed: progress == -1
                fn.COALESCE(fn.SUM(Case(None, [(cls.model.progress == -1, 1)], 0)), 0).alias("failed"),
                # processing: 0 <= progress < 1
                fn.COALESCE(
                    fn.SUM(
                        Case(
                            None,
                            [
                                (((cls.model.progress == 0) | ((cls.model.progress > 0) & (cls.model.progress < 1))), 1),
                            ],
                            0,
                        )
                    ),
                    0,
                ).alias("processing"),
            )
            .where((cls.model.kb_id == kb_id) & ((cls.model.run.is_null(True)) | (cls.model.run != TaskStatus.CANCEL)))
            .dicts()
            .get()
        )

        return {"processing": int(row["processing"]), "finished": int(row["finished"]), "failed": int(row["failed"]), "cancelled": int(cancelled), "downloaded": int(downloaded)}

    @classmethod
    def run(cls, tenant_id: str, doc: dict, kb_table_num_map: dict, user_id: str | None = None):
        from api.db.services.task_service import queue_dataflow, queue_tasks
        from api.db.services.file2document_service import File2DocumentService

        doc["tenant_id"] = tenant_id
        llm_user_id = user_id or doc.get("llm_user_id")
        doc_parser = doc.get("parser_id", ParserType.NAIVE)
        if doc_parser == ParserType.TABLE:
            kb_id = doc.get("kb_id")
            if not kb_id:
                return
            if kb_id not in kb_table_num_map:
                from api.db.services.task_service import TaskService

                # RC-280: a fresh map unless another table document still holds it (once per dataset and batch:
                # a later document of the batch would see the earlier ones RUNNING with their new columns). This
                # document holds it too while it keeps a completed task row with chunks: queue_tasks may reuse it
                # (reuse_prev_task_chunks), and a reused task does not publish its columns again.
                reusable = any((task.progress or 0) >= 1 and task.chunk_ids for task in TaskService.query(doc_id=doc.get("id")))
                kb_table_num_map[kb_id] = DocumentService.drop_field_map_without_holder(kb_id, exclude_doc_id=None if reusable else doc.get("id"))
        try:
            if doc.get("pipeline_id", ""):
                queue_dataflow(tenant_id, flow_id=doc["pipeline_id"], task_id=get_uuid(), doc_id=doc["id"], user_id=llm_user_id)
                return
            bucket, name = File2DocumentService.get_storage_address(doc_id=doc["id"])
        except Exception as exc:
            # Fork (F-L-8 follow-up): the caller already stamped the document RUNNING; a failure
            # that leaves no unfinished task row would keep it RUNNING forever.
            from api.db.services.task_service import TaskService

            if not any(0 <= (task.progress or 0) < 1 for task in TaskService.query(doc_id=doc["id"])):
                DocumentService.update_by_id(doc["id"], {
                    "run": TaskStatus.FAIL.value,
                    "progress": -1,
                    "progress_msg": f"{datetime.now().strftime('%H:%M:%S')} Could not start parsing: {exc}",
                })
            raise
        queue_tasks(doc, bucket, name, 0, user_id=llm_user_id)


def queue_raptor_o_graphrag_tasks(sample_doc, ty, priority, fake_doc_id="", doc_ids=None):
    """
    You can provide a fake_doc_id to bypass the restriction of tasks at the knowledgebase level.
    Optionally, specify a list of doc_ids to determine which documents participate in the task.
    """
    if doc_ids is None:
        doc_ids = []
    assert ty in KB_LEVEL_FAN_OUT_TASK_TYPES, f"unsupported knowledge-base task type: {ty}"

    chunking_config = DocumentService.get_chunking_config(sample_doc["id"])
    hasher = xxhash.xxh64()
    for field in sorted(chunking_config.keys()):
        hasher.update(str(chunking_config[field]).encode("utf-8"))

    def new_task():
        return {
            "id": get_uuid(),
            "doc_id": fake_doc_id,
            "from_page": MAXIMUM_TASK_PAGE_NUMBER,
            "to_page": MAXIMUM_TASK_PAGE_NUMBER,
            "task_type": ty,
            "progress_msg": datetime.now().strftime("%H:%M:%S") + " created task " + ty,
            "begin_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }

    task = new_task()
    for field in ["doc_id", "from_page", "to_page"]:
        hasher.update(str(task.get(field, "")).encode("utf-8"))
    hasher.update(ty.encode("utf-8"))
    task["digest"] = hasher.hexdigest()
    # RC-267 (T4, invariant 291): stamped from a strict dataset read. The KB-level readers use the dataset's
    # current generation, so for them the stamp is informational; a failed read refuses the queue.
    vision_generation = KnowledgebaseService.get_vision_generation(sample_doc["kb_id"])
    if vision_generation is None:
        raise LookupError(f"Knowledge base {sample_doc['kb_id']} not found")
    task["vision_generation"] = vision_generation
    bulk_insert_into_db(Task, [task], True)

    task["doc_ids"] = doc_ids
    queue_suffix = ty
    if ty in STRUCTURE_MERGE_TASK_TYPES:
        # Invariant 230: the common executors consume structure merges, and the message names the KB so the task
        # still hydrates when every anchor document was deleted while it was queued.
        queue_suffix = "common"
        ok, kb = KnowledgebaseService.get_by_id(sample_doc["kb_id"])
        assert ok and kb, f"Knowledge base {sample_doc['kb_id']} not found"
        task["kb_id"] = kb.id
        task["tenant_id"] = kb.tenant_id
    DocumentService.begin2parse(task["doc_id"], keep_progress=True)
    assert REDIS_CONN.queue_product(settings.get_svr_queue_name(priority, queue_suffix), message=task), "Can't access Redis. Please check the Redis' status."
    return task["id"]


def queue_per_doc_raptor_task(doc, priority):
    """Queue a doc-scoped RAPTOR task.

    Distinct from :func:`queue_raptor_o_graphrag_tasks` (which is KB-scoped
    and uses ``GRAPH_RAPTOR_FAKE_DOC_ID`` as the task's ``doc_id`` so it
    fans out across the dataset). Here the task's ``doc_id`` is the real
    document id, so ``TaskHandler._run_raptor`` runs only on this doc's
    chunks and the RAPTOR summaries it produces are scoped to this doc.

    Triggered automatically at the tail of standard chunking when the
    doc's ``parser_config["raptor"]["use_raptor"]`` is true. No
    cross-task dedup — within one chunking-task execution this helper is
    called at most once, which is the only invariant the caller needs.
    """
    chunking_config = DocumentService.get_chunking_config(doc["id"])
    hasher = xxhash.xxh64()
    for field in sorted(chunking_config.keys()):
        hasher.update(str(chunking_config[field]).encode("utf-8"))

    task = {
        "id": get_uuid(),
        "doc_id": doc["id"],
        "from_page": MAXIMUM_TASK_PAGE_NUMBER,
        "to_page": MAXIMUM_TASK_PAGE_NUMBER,
        "task_type": "raptor",
        "progress_msg": datetime.now().strftime("%H:%M:%S") + " created task raptor",
        "begin_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    for field in ["doc_id", "from_page", "to_page"]:
        hasher.update(str(task[field]).encode("utf-8"))
    hasher.update(b"raptor")
    task["digest"] = hasher.hexdigest()
    # RC-267 (T5): stamped like T4 (kept, not deleted: an upstream merge would bring the old body back unstamped).
    vision_generation = KnowledgebaseService.get_vision_generation(doc["kb_id"])
    if vision_generation is None:
        raise LookupError(f"Knowledge base {doc['kb_id']} not found")
    task["vision_generation"] = vision_generation
    bulk_insert_into_db(Task, [task], True)

    # Redis message carries ``doc_ids`` for downstream consumers
    # (TaskHandler._run_raptor reads it). Identical to the fake-doc
    # path's convention so we don't have to special-case the executor.
    task["doc_ids"] = [doc["id"]]
    assert REDIS_CONN.queue_product(
        settings.get_svr_queue_name(priority, "raptor"),
        message=task,
    ), "Can't access Redis. Please check the Redis' status."
    return task["id"]


# Short-lived per-priority cache for the genuine queued-task backlog so the
# per-document progress sync does not issue a COUNT query for every document
# each cycle. Keyed by priority (None means "all priorities").
_PENDING_TASK_COUNT_CACHE = {}
_PENDING_TASK_COUNT_TTL_SECONDS = 3.0


def get_pending_task_count(priority=None):
    """Count tasks that are genuinely still waiting to be processed.

    A task counts as "waiting" when it has not started yet (progress == 0) and
    its document is neither cancelled nor failed. We deliberately do NOT require
    the document to be RUNNING with progress in [0, 1): special tasks (graphrag/
    raptor/mindmap) are queued via ``begin2parse(keep_progress=True)`` while the
    document's own progress may already be 1, so requiring RUNNING/progress<1
    would undercount them and wrongly drop the cap to 0 while Redis lag is still
    non-zero. Only cancelled documents (run == CANCEL) and failed ones
    (progress < 0) are excluded, plus soft-deleted (invalid) documents.

    When ``priority`` is given, only tasks queued at that priority are counted,
    so the figure stays consistent with the per-priority Redis queue it caps.

    Returns None when the count cannot be determined, so callers can fall back
    to the raw Redis stream lag.
    """
    now = monotonic()
    cached = _PENDING_TASK_COUNT_CACHE.get(priority)
    if cached and cached.get("expire_at", 0.0) > now:
        return cached["value"]
    try:
        query = (
            Task.select(fn.COUNT(Task.id))
            .join(Document, on=(Task.doc_id == Document.id))
            .where((Task.progress == 0) & ((Document.run.is_null(True)) | (Document.run != TaskStatus.CANCEL.value)) & (Document.progress >= 0) & (Document.status == StatusEnum.VALID.value))
        )
        if priority is not None:
            query = query.where(Task.priority == priority)
        count = int(query.scalar() or 0)
    except Exception:
        logging.exception("get_pending_task_count failed")
        return None
    _PENDING_TASK_COUNT_CACHE[priority] = {"value": count, "expire_at": now + _PENDING_TASK_COUNT_TTL_SECONDS}
    return count


def get_queue_length(priority, suffix="common"):
    """Return how many tasks are ahead in the processing queue.

    The Redis stream consumer-group ``lag`` counts every message that has not
    yet been delivered to a task executor, including messages whose tasks were
    already cancelled/stopped. Those messages only stop counting once an
    executor happens to read them, so after a user stops parsing the lag can
    stay inflated indefinitely and parsing appears to hang forever
    ("N tasks are ahead in the queue...").

    To keep the figure honest, the raw lag is capped by the number of tasks
    that are genuinely still waiting in the database, which self-heals the
    moment work is cancelled or completes.
    """
    group_info = REDIS_CONN.queue_info(settings.get_svr_queue_name(priority, suffix), SVR_CONSUMER_GROUP_NAME)
    lag = int(group_info.get("lag", 0) or 0) if group_info else 0

    # Nothing queued in Redis: the answer is 0 regardless of the DB backlog, so
    # short-circuit to avoid a COUNT/JOIN on every progress-sync cycle.
    if lag <= 0:
        return 0
    pending = get_pending_task_count(priority)
    if pending is None:
        return lag
    return min(lag, pending)


def embed_upload_chunks(embd_mdl, cks, title, batch_size=16):
    """Give the uploaded chunks with evidence text a dense vector of their content; a chunk
    without evidence text gets none (PB-3). The sparse vector is attached afterwards by
    ``EmbeddingUtils.attach_sparse_vectors`` (invariant 172), which skips the same rows.
    Returns the vector size (the title's when no chunk has text) and the token count."""
    embedded = [c for c in cks if row_has_evidence_text(c)]
    texts = [c["content_with_weight"] for c in embedded]
    vectors, tokens = [], 0
    for i in range(0, len(texts), batch_size):
        vts, c = embd_mdl.encode(texts[i : i + batch_size])
        vectors.extend(vts.tolist())
        tokens += c
    assert len(embedded) == len(vectors)
    for i, d in enumerate(embedded):
        d["q_%d_vec" % len(vectors[i])] = vectors[i]
    if vectors:
        return len(vectors[0]), tokens
    vts, c = embd_mdl.encode([title])
    return len(vts[0]), tokens + c


def doc_upload_and_parse(conversation_id, file_objs, user_id):
    from api.db.services.api_service import API4ConversationService
    from api.db.services.conversation_service import ConversationService
    from api.db.services.dialog_service import DialogService
    from api.db.services.file_service import FileService
    from api.db.services.llm_service import LLMBundle
    from api.db.services.user_service import TenantService
    from api.db.joint_services.tenant_model_service import get_model_config_by_id, get_model_config_by_type_and_name, get_tenant_default_model_by_type
    from rag.app import audio, email, naive, picture, presentation

    e, conv = ConversationService.get_by_id(conversation_id)
    if not e:
        e, conv = API4ConversationService.get_by_id(conversation_id)
    assert e, "Conversation not found!"

    e, dia = DialogService.get_by_id(conv.dialog_id)
    if not dia.kb_ids:
        raise LookupError("No dataset associated with this conversation. Please add a dataset before uploading documents")
    kb_id = dia.kb_ids[0]
    e, kb = KnowledgebaseService.get_by_id(kb_id)
    if not e:
        raise LookupError("Can't find this dataset!")
    if kb.tenant_embd_id:
        embd_model_config = get_model_config_by_id(
            kb.tenant_id,
            LLMType.EMBEDDING,
            str(kb.tenant_embd_id),
        )
    else:
        embd_model_config = get_model_config_by_type_and_name(kb.tenant_id, LLMType.EMBEDDING, kb.embd_id)
    embd_mdl = LLMBundle(kb.tenant_id, embd_model_config, lang=kb.language)

    err, files = FileService.upload_document(kb, file_objs, user_id)
    assert not err, "\n".join(err)

    def dummy(prog=None, msg=""):
        pass

    FACTORY = {ParserType.PRESENTATION.value: presentation, ParserType.PICTURE.value: picture, ParserType.AUDIO.value: audio, ParserType.EMAIL.value: email}
    parser_config = {"chunk_token_num": 4096, "delimiter": "\n!?;。；！？", "layout_recognize": "Plain Text", "table_context_size": 0, "image_context_size": 0}
    exe = ThreadPoolExecutor(max_workers=12)
    threads = []
    doc_nm = {}
    for d, blob in files:
        doc_nm[d["id"]] = d["name"]
    for d, blob in files:
        kwargs = {"callback": dummy, "parser_config": parser_config, "from_page": 0, "to_page": 100000, "tenant_id": kb.tenant_id, "lang": kb.language}
        threads.append(exe.submit(FACTORY.get(d["parser_id"], naive).chunk, d["name"], blob, **kwargs))

    for (docinfo, _), th in zip(files, threads):
        docs = []
        doc = {"doc_id": docinfo["id"], "kb_id": [kb.id]}
        for index, ck in enumerate(th.result()):
            d = deepcopy(doc)
            d.update(ck)
            d["id"] = parse_chunk_id(ck, d["doc_id"], index)
            d["create_time"] = str(datetime.now()).replace("T", " ")[:19]
            d["create_timestamp_flt"] = datetime.now().timestamp()
            if not d.get("image"):
                docs.append(d)
                continue

            output_buffer = BytesIO()
            if isinstance(d["image"], bytes):
                output_buffer = BytesIO(d["image"])
            else:
                d["image"].save(output_buffer, format="JPEG")

            settings.STORAGE_IMPL.put(kb.id, d["id"], output_buffer.getvalue())
            d["img_id"] = "{}-{}".format(kb.id, d["id"])
            d.pop("image", None)
            docs.append(d)

    parser_ids = {d["id"]: d["parser_id"] for d, _ in files}
    docids = [d["id"] for d, _ in files]
    chunk_counts = {id: 0 for id in docids}
    token_counts = {id: 0 for id in docids}
    es_bulk_size = 64

    idxnm = search.index_name(kb.tenant_id)
    try_create_idx = True

    _, tenant = TenantService.get_by_id(kb.tenant_id)
    tenant_llm_config = get_tenant_default_model_by_type(kb.tenant_id, LLMType.CHAT)
    llm_bdl = LLMBundle(kb.tenant_id, tenant_llm_config)
    for doc_id in docids:
        cks = [c for c in docs if c["doc_id"] == doc_id]

        if parser_ids[doc_id] != ParserType.PICTURE.value:
            from rag.advanced_rag.knowlege_compile.mind_map_extractor import MindMapExtractor

            mindmap = MindMapExtractor(llm_bdl)
            try:
                mind_map = asyncio.run(mindmap([c["content_with_weight"] for c in docs if c["doc_id"] == doc_id]))
                mind_map = json.dumps(mind_map.output, ensure_ascii=False, indent=2)
                if len(mind_map) < 32:
                    raise Exception("Few content: " + mind_map)
                cks.append(
                    {
                        "id": get_uuid(),
                        "doc_id": doc_id,
                        "kb_id": [kb.id],
                        "docnm_kwd": doc_nm[doc_id],
                        "title_tks": rag_tokenizer.tokenize(re.sub(r"\.[a-zA-Z]+$", "", doc_nm[doc_id])),
                        "content_ltks": rag_tokenizer.tokenize("summary summarize 总结 概况 file 文件 概括"),
                        "content_with_weight": mind_map,
                        "knowledge_graph_kwd": "mind_map",
                    }
                )
            except Exception:
                logging.exception("Mind map generation error")

        vector_size, token_counts[doc_id] = embed_upload_chunks(embd_mdl, cks, doc_nm[doc_id])
        chunk_counts[doc_id] = len(cks)
        # Invariant 172: the canonical text sparse vector (title + embedding text of the stored row,
        # as ingestion and the sparse migration build it), not bare content.
        from rag.svr.task_executor_refactor.embedding_utils import EmbeddingUtils

        EmbeddingUtils.attach_sparse_vectors(cks)
        for b in range(0, len(cks), es_bulk_size):
            if try_create_idx:
                if not settings.docStoreConn.index_exist(idxnm, kb_id):
                    settings.docStoreConn.create_idx(idxnm, kb_id, vector_size, kb.parser_id)
                try_create_idx = False
            settings.docStoreConn.insert(cks[b : b + es_bulk_size], idxnm, kb_id)

        DocumentService.increment_chunk_num(doc_id, kb.id, token_counts[doc_id], chunk_counts[doc_id], 0)

    return [d["id"] for d, _ in files]
