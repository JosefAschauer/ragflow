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
import argparse
import time

from rag.svr.task_executor_refactor.embedding_utils import (
    EmbeddingUtils,
    attach_mother_vectors,
    dataflow_chunk_content,
    dataflow_chunk_questions,
    dataflow_chunks_to_embed,
    mother_embedding_text,
    mother_texts_to_embed,
    toc_source_row,
)
from rag.svr.task_executor_refactor.raptor_service import RAPTOR_SOURCE_FIELDS, raptor_source_rows
from rag.svr.task_executor_refactor.task_manager import TaskManager
from rag.svr.task_executor_refactor.recording_context import timed_with_recording, get_recording_context, RecordingContext, set_recording_context, NullRecordingContext

start_ts = time.time()

# LiteLLM fetches a model cost map from GitHub during import unless this is set.
# Parser pods should not block startup on external network access.
import os

os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")  # no internet, save about 10s

from common.misc_utils import thread_pool_exec
from common.string_utils import chunk_embedding_text

import asyncio
import socket

# from beartype import BeartypeConf
# from beartype.claw import beartype_all  # <-- you didn't sign up for this
# beartype_all(conf=BeartypeConf(violation_type=UserWarning))    # <-- emit warnings from all code
import random
import sys
import threading
from collections import defaultdict

from api.db import FileType, KB_LEVEL_FAN_OUT_TASK_TYPES, STRUCTURE_MERGE_TASK_TYPES
from api.db.services.knowledgebase_service import KnowledgebaseService
from api.db.services.pipeline_operation_log_service import PipelineOperationLogService
from api.db.joint_services.memory_message_service import handle_save_to_memory_task
from common.connection_utils import timeout
from common.metadata_utils import enforce_metadata_schema, metadata_extraction_enabled, schema_enforcement_gaps, turn2jsonschema, update_metadata_to
from rag.utils.base64_image import image2id, id2image, img_id_exists
from rag.utils.chunk_identity import dataflow_chunk_id, parse_chunk_id
from rag.utils.raptor_utils import (
    RAPTOR_LEAF_EXCLUDED_FIELDS,
    RAPTOR_TREE_BUILDER,
    collect_raptor_chunk_ids,
    collect_raptor_methods,
    get_raptor_clustering_method,
    get_raptor_scope,
    get_raptor_tree_builder,
    get_skip_reason,
    make_raptor_summary_chunk_id,
    should_skip_raptor,
)
from common.log_utils import init_root_logger
from common.config_utils import show_configs
from rag.graphrag.utils import get_llm_cache, set_llm_cache, get_tags_from_cache, set_tags_to_cache
from rag.prompts.generator import keyword_extraction, question_proposal, content_tagging, run_toc_from_text, gen_metadata
import gc
import logging
import os
from datetime import datetime
import json
import math
import xxhash
import copy
import re
from functools import partial
from multiprocessing.context import TimeoutError
from timeit import default_timer as timer
from types import SimpleNamespace
import signal
import exceptiongroup
import faulthandler
import numpy as np
from peewee import DoesNotExist
from common.constants import ARTIFACT_ENRICHMENT_TASK_TYPE, LLMType, ParserType, PipelineTaskType
from api.db.services.document_service import DocumentService
from api.db.services.doc_metadata_service import DocMetadataService
from api.db.services.llm_service import LLMBundle
from api.db.services.task_service import TaskService, cancel_all_task_of, has_canceled, is_document_ingestion_task, CANVAS_DEBUG_DOC_ID, GRAPH_RAPTOR_FAKE_DOC_ID
from api.db.services.task_service import CANCEL_FLAG_TTL_SECONDS, cancel_flag_key
from rag.svr.cancel_flag_keeper import CancelFlagKeeper, make_keeper_client
from api.db.services.file2document_service import File2DocumentService
from api.db.joint_services.tenant_model_service import (
    get_model_config_by_id,
    get_tenant_default_model_by_type,
    resolve_model_config,
    get_vision_model_config_by_name,
    get_text_generation_model_config_by_name,
)
from common.versions import get_ragflow_version
from api.db.db_models import close_connection
from rag.app import laws, paper, presentation, manual, qa, table, book, resume, picture, naive, one, audio, email, tag
from rag.nlp import search, rag_tokenizer, add_positions, DEFAULT_DELIMITER
from rag.utils.sparse_vector import attach_sparse_vector, build_sparse_text
from rag.utils.vision_rag import (
    VISION_PARSER_CONFIG_KEYS,
    VISION_DATASET_DEFAULTED_KEYS,
    VISION_DENSE_VECTOR_FIELD,
    VISION_GLOBAL_VECTOR_FIELD,
    VISION_LATE_VECTOR_FIELD,
    VISION_REGION_CHUNK_ID_FIELD,
    VISION_SCOPE_FIELD,
    VISION_SCOPE_PAGE,
    VISION_SCOPE_REGION,
    VISION_SOURCE_CHUNK_IDS_FIELD,
    NAVIGATION_KIND_FIELD,
    combine_sparse_text,
    vision_page_order,
    vision_page_text,
    stamp_navigation_units,
    is_toolkit_available,
    is_vision_enabled,
    vision_adaptive_scope,
    vision_autocrop,
    vision_autocrop_threshold,
    vision_index_name,
    task_vision_generation,
    pool_multivector_tokens,
    vision_pool_max_rows,
    vision_pool_strategy,
    vision_quantization,
    vision_search_stages,
    vision_token_pool,
    vision_sparse_mode,
    vision_sparse_model_id,
    vision_use_toolkit,
)
from rag.utils.vision_sparse import get_vision_sparse_model
from rag.utils.vision_frame import (
    CROP_VERSION,
    DEEPDOC_RASTER_DPI,
    FRAME_PARSERS,
    VISION_CROP_VERSION_FIELD,
    VISION_FRAME_FIELD,
    page_frame,
    page_frame_support,
)

from common.token_utils import num_tokens_from_string, truncate
from rag.utils.redis_conn import REDIS_CONN, RedisDistributedLock
from rag.graphrag.utils import chat_limiter
from common.signal_utils import start_tracemalloc_and_snapshot, stop_tracemalloc
from common.exceptions import TaskCanceledException
from rag.svr.task_executor_limiter import (
    task_limiter,
    chunk_limiter,
    embed_limiter,
    minio_limiter,
    kg_limiter,
)
from common import settings
from common.constants import PAGERANK_FLD, TAG_FLD, SVR_CONSUMER_GROUP_NAME
from common.llm_request_context import normalize_llm_user_id, reset_llm_request_context, set_llm_request_context
from rag.utils.table_es_metadata import (
    aggregate_table_doc_metadata,
    merge_table_parser_config_from_kb,
    table_parser_strip_doc_metadata_keys,
)
from rag.utils.ocr_config import merge_ocr_parser_config_from_kb
from rag.nlp import search as nlp_search

BATCH_SIZE = 64


FACTORY = {
    "general": naive,
    ParserType.NAIVE.value: naive,
    ParserType.PAPER.value: paper,
    ParserType.BOOK.value: book,
    ParserType.PRESENTATION.value: presentation,
    ParserType.MANUAL.value: manual,
    ParserType.LAWS.value: laws,
    ParserType.QA.value: qa,
    ParserType.TABLE.value: table,
    ParserType.RESUME.value: resume,
    ParserType.PICTURE.value: picture,
    ParserType.ONE.value: one,
    ParserType.AUDIO.value: audio,
    ParserType.EMAIL.value: email,
    ParserType.KG.value: naive,
    ParserType.TAG.value: tag,
}

TASK_TYPE_TO_PIPELINE_TASK_TYPE = {
    "dataflow": PipelineTaskType.PARSE,
    "raptor": PipelineTaskType.RAPTOR,
    "graphrag": PipelineTaskType.GRAPH_RAG,
    "mindmap": PipelineTaskType.MINDMAP,
    "memory": PipelineTaskType.MEMORY,
    "wiki": PipelineTaskType.ARTIFACT,
    # Persisted fork tasks used ``artifact`` before upstream renamed the
    # feature to Wiki. Keep the wire alias while routing new work as ``wiki``.
    "artifact": PipelineTaskType.ARTIFACT,
    "skill": PipelineTaskType.SKILL,
    "visual_graph": PipelineTaskType.GRAPH_RAG,
    # Additive tier1 artifact-GROUP enrichment. Explicit entry so it is NOT
    # defaulted to PARSE (~:3221) — which would re-chunk the document.
    ARTIFACT_ENRICHMENT_TASK_TYPE: PipelineTaskType.ARTIFACT_ENRICHMENT,
}

UNACKED_ITERATOR = None
# Task type and executor index (consistent with SAAS version)
TASK_TYPE = "common"
TE_IDX = "0"
CONSUMER_NAME = f"task_executor_{TE_IDX}"

BOOT_AT = datetime.now().astimezone().isoformat(timespec="milliseconds")
PENDING_TASKS = 0
LAG_TASKS = 0
DONE_TASKS = 0
FAILED_TASKS = 0

CURRENT_TASKS = {}


def _redact_task_user(task: dict) -> dict:
    """Copy a task dict for logs/heartbeat without the raw end-user identifier."""
    payload = dict(task)
    if "user_id" in payload:
        payload["user_id"] = True
    return payload


WORKER_HEARTBEAT_TIMEOUT = int(os.environ.get("WORKER_HEARTBEAT_TIMEOUT", "120"))
# Recycle the worker process after this many completed tasks to release memory
# that long-lived libraries cannot reclaim on their own -- notably ONNX
# Runtime's BFCArena, which holds every chunk it allocates until the
# InferenceSession is destroyed. The supervisor loop in `docker/entrypoint.sh`
# (`while true; do ... task_executor.py & wait; sleep 1; done`) restarts the
# process automatically after a clean exit.
# 0 disables recycling and preserves the existing behaviour. A small value such
# as 20 helps on lower-VRAM consumer GPUs where cumulative arena fragmentation
# eventually surfaces as "Available memory of 0" allocation failures.
# The threshold is a soft one: tasks already in flight when it is reached are
# allowed to finish, so a worker may complete up to MAX_CONCURRENT_TASKS - 1
# extra tasks before it exits.
MAX_TASKS_PER_WORKER = int(os.environ.get("MAX_TASKS_PER_WORKER", "0"))
# Only used when recycling is enabled: how long to let in-flight task_managers
# finish before cancelling them, so a single hung task cannot block the exit.
RECYCLE_SHUTDOWN_TIMEOUT = float(os.environ.get("RECYCLE_SHUTDOWN_TIMEOUT", "300"))
_completed_task_count = 0
stop_event = threading.Event()
# RC-442 / invariant 307: while handle_task holds a task, the keeper's own thread and client re-arm its cancel flag,
# so a cancel set during a phase with no cancel check outlives the flag's TTL. main stops it with its own event.
CANCEL_FLAG_KEEPER = CancelFlagKeeper(
    cancel_flag_key,
    CANCEL_FLAG_TTL_SECONDS,
    lambda: make_keeper_client(REDIS_CONN.connection_params(), CANCEL_FLAG_KEEPER.interval),
)


def signal_handler(sig, frame):
    logging.info("Received interrupt signal, shutting down...")
    stop_event.set()
    time.sleep(1)
    sys.exit(0)


def set_progress(task_id, from_page=0, to_page=-1, prog=None, msg="Processing..."):
    try:
        if prog is not None and prog < 0:
            msg = "[ERROR]" + msg
            # Standard and dataflow ingestion are document-atomic. Stop sibling
            # writers before the settle sweep; specialized enrichment failures
            # must not erase a successfully parsed base document.
            try:
                task = TaskService.model.get_by_id(task_id)
                if is_document_ingestion_task(task.task_type):
                    cancel_all_task_of(task.doc_id)
            except Exception as e:
                logging.exception("Failed to cascade-cancel tasks after hard ingestion failure: %s", e)
        cancel = has_canceled(task_id)

        if cancel:
            msg += " [Canceled]"
            prog = -1

        if to_page > 0:
            if msg:
                if from_page < to_page:
                    msg = f"Page({from_page + 1}~{to_page}): " + msg
        if msg:
            msg = datetime.now().strftime("%H:%M:%S") + " " + msg
        d = {"progress_msg": msg}
        if prog is not None:
            d["progress"] = prog
            # Receipt already moves a retried task back to positive progress.
            # Once an active executor sees -1, it was stopped after receipt and
            # a stale completion must not resurrect it.
            d["respect_stopped"] = True

        TaskService.update_progress(task_id, d)

        close_connection()
        if cancel:
            raise TaskCanceledException(msg)
        logging.info(f"set_progress({task_id}), progress: {prog}, progress_msg: {msg}")
    except TaskCanceledException:
        raise
    except DoesNotExist:
        logging.warning(f"set_progress({task_id}) got exception DoesNotExist")
    except Exception as e:
        logging.exception(f"set_progress({task_id}), progress: {prog}, progress_msg: {msg}, got exception: {e}")


def receive_generation_fence(task_id) -> bool:
    """RC-267 (N-C): the receive check of a normal document task. ``True`` = the task is settled (fenced now or
    already terminal) and its message is acknowledged without running; ``False`` = continue with ``get_task``.

    (a) progress >= 1: no check (a redelivered completed task is RC-334's, unchanged); (b) stamp equals the
    dataset's generation: continue; (c) differs and progress < 1: ``settle_stalled_task`` (1 row = fenced, 0 rows =
    already terminal), ACK; (d) a read or write error: log and continue with today's path. (d) is safe because the
    check is an early exit, not the safety boundary: a stale task writes only its stamped generation and the settle
    gate fails its document. A missing task, document or dataset row also continues (``get_task`` settles it)."""
    try:
        state = TaskService.receive_generation_state(task_id)
    except Exception:
        logging.exception("collect: vision generation check of task %s failed; continuing without it", task_id)
        return False
    if state is None:
        return False
    progress, stamp, current = state
    if progress >= 1 or stamp == current:
        return False
    msg = f"{datetime.now().strftime('%H:%M:%S')} The dataset's vision settings changed after this task was queued (vision generation {stamp} -> {current}); re-parse the document."
    try:
        rows = TaskService.settle_stalled_task(task_id, msg, append=True)
    except Exception:
        logging.exception("collect: settling the stale-generation task %s failed; continuing without the check", task_id)
        return False
    logging.warning("collect: task %s stamped vision generation %s, dataset at %s: %s", task_id, stamp, current, "fenced" if rows else "already terminal")
    return True


async def collect():
    global CONSUMER_NAME, DONE_TASKS, FAILED_TASKS
    global UNACKED_ITERATOR

    svr_queue_names = settings.get_svr_queue_names(TASK_TYPE)

    redis_msg = None
    try:
        if not UNACKED_ITERATOR:
            UNACKED_ITERATOR = REDIS_CONN.get_unacked_iterator(svr_queue_names, SVR_CONSUMER_GROUP_NAME, CONSUMER_NAME)
        try:
            redis_msg = next(UNACKED_ITERATOR)
        except StopIteration:
            for svr_queue_name in svr_queue_names:
                redis_msg = REDIS_CONN.queue_consumer(svr_queue_name, SVR_CONSUMER_GROUP_NAME, CONSUMER_NAME)
                if redis_msg:
                    break
    except Exception as e:
        logging.exception(f"collect got exception: {e}")
        return None, None

    if not redis_msg:
        return None, None
    msg = redis_msg.get_message()
    if not msg:
        logging.error(f"collect got empty message of {redis_msg.get_msg_id()}")
        redis_msg.ack()
        return None, None

    # A Redis cancel marker is intentionally short-lived, but a paused queue
    # item can remain unconsumed longer than that (for example when its typed
    # executor is offline). The task row is the durable cancellation record;
    # reject it before get_task() can mark receipt and restore positive progress.
    task_exists, queued_task = TaskService.get_by_id(msg["id"])
    if task_exists and queued_task.progress < 0:
        logging.info("collect task %s is durably stopped", msg["id"])
        redis_msg.ack()
        return None, None

    canceled = False
    if msg.get("doc_id", "") in [GRAPH_RAPTOR_FAKE_DOC_ID, CANVAS_DEBUG_DOC_ID]:
        task = msg
        if task["task_type"] in KB_LEVEL_FAN_OUT_TASK_TYPES:
            # A structure merge message names its KB (invariant 230), so the task still hydrates when every
            # anchor document was deleted while it was queued.
            task = TaskService.get_task(msg["id"], msg["doc_ids"], kb_id=msg.get("kb_id"), tenant_id=msg.get("tenant_id"))
            if task:
                task["doc_id"] = msg["doc_id"]
                task["doc_ids"] = msg.get("doc_ids", []) or []
    elif msg.get("task_type") == PipelineTaskType.MEMORY.lower():
        _, task_obj = TaskService.get_by_id(msg["id"])
        task = task_obj.to_dict()
    else:
        # RC-267 (N-C, invariant 291): a document task stamped with an older vision generation than its dataset's
        # fails here, before get_task writes its receipt and before anything is encoded.
        if receive_generation_fence(msg["id"]):
            redis_msg.ack()
            return None, None
        task = TaskService.get_task(msg["id"])

    if task:
        canceled = has_canceled(task["id"])
    if not task or canceled:
        state = "is unknown" if not task else "has been cancelled"
        FAILED_TASKS += 1
        logging.warning(f"collect task {msg['id']} {state}")
        if not task:
            # Settle an unresolvable task too. Dropping the message without
            # settling leaves the row at progress=0 forever, and a KB-level
            # guard that treats "not yet -1 or 1" as "still running" — e.g.
            # _maybe_queue_visual_graph — then refuses to queue that KB again,
            # permanently. Before the fan-out fix such a task at least reached
            # the executor and failed loudly.
            try:
                TaskService.model.update(progress=-1, progress_msg="Task could not be resolved (document gone?).").where(
                    TaskService.model.id == msg["id"]
                ).execute()
            except Exception:
                logging.exception(f"collect: failed to settle unresolvable task {msg['id']}")
        if canceled:
            # Settle the dropped task's ROW (not via TaskService.update_progress,
            # which also force-writes the DOC to FAIL and would overwrite a
            # user-canceled doc's CANCEL status). get_task receipt already set a
            # small positive progress; dropping the message here without settling
            # leaves the row at 0<p<1 FOREVER, so the document never reaches
            # `finished` in DocumentService._sync_progress and the doc-level FAIL
            # purge (all-or-nothing backstop) can never fire — observed live
            # 2026-07-02: doc stuck RUNNING/0.44 with 22 cancel-dropped rows
            # after a vision hard-fail cascade.
            try:
                TaskService.model.update(progress=-1, progress_msg="Task has been canceled.").where(
                    TaskService.model.id == msg["id"]
                ).execute()
            except Exception:
                logging.exception(f"collect: failed to settle canceled task {msg['id']}")
        redis_msg.ack()
        return None, None

    task_type = msg.get("task_type", "")
    task["task_type"] = task_type
    # Per-doc fan-out task types (today: doc-scoped raptor) carry their
    # participating doc id list on the Redis message but not on the DB
    # row. The KB-scoped branch above already does this for FAKE doc
    # tasks; mirror here so ``ctx.doc_ids`` is populated for the
    # per-doc path too.
    if "doc_ids" in msg and not task.get("doc_ids"):
        task["doc_ids"] = msg.get("doc_ids", []) or []
    if task_type[:8] == "dataflow":
        task["tenant_id"] = msg["tenant_id"]
        task["dataflow_id"] = msg["dataflow_id"]
        task["kb_id"] = msg.get("kb_id", "")
    if task_type[:6] == "memory":
        task["memory_id"] = msg["memory_id"]
        if msg.get("tenant_id"):
            task["tenant_id"] = msg["tenant_id"]
        task["source_id"] = msg["source_id"]
        task["message_dict"] = msg["message_dict"]
    # Redis-only: Task rows have no user_id column. Copy it onto the in-memory
    # task so handle_task can install LLM request context for embedding calls.
    if msg.get("user_id"):
        task["user_id"] = msg["user_id"]
    return redis_msg, task


async def get_storage_binary(bucket, name):
    return await thread_pool_exec(settings.STORAGE_IMPL.get, bucket, name)


def _effective_vision_parser_config(task: dict) -> dict:
    doc_parser_config = task.get("parser_config", {}) or {}
    parser_config = copy.deepcopy(doc_parser_config)
    kb_parser_config = task.get("kb_parser_config", {}) or {}
    # Per-document skip-vision backdoor: an explicit doc-level opt-out
    # (enable_vision_rag=False) wins over the KB toggle. Opt-out only — a
    # document cannot force vision on in a non-vision KB, so the KB stays the
    # single source of truth for enabling vision. Captured before the KB
    # override loop below (which otherwise clobbers it with the KB value).
    doc_vision_optout = doc_parser_config.get("enable_vision_rag") is False
    vision_keys = VISION_PARSER_CONFIG_KEYS
    for key in vision_keys:
        kb_value = kb_parser_config.get(key)
        if kb_value is not None:
            parser_config[key] = kb_value
        elif kb_parser_config and key in VISION_DATASET_DEFAULTED_KEYS:
            # RC-269: the query and the settings route read these keys from the dataset alone, so
            # the snapshot's value must not outlive a dataset that has none. The dataset's entry is
            # mirrored exactly (a stored None stays None, a missing key stays missing): whatever an
            # accessor makes of the dataset's config, it makes of this one. A task that carries no
            # dataset config at all keeps the document's config.
            parser_config.pop(key, None)
            if key in kb_parser_config:
                parser_config[key] = None
    if doc_vision_optout:
        if kb_parser_config.get("enable_vision_rag"):
            # The dataset enables vision and this document disables it. That is a
            # legitimate per-document opt-out — and it is ALSO what a stale
            # snapshot looks like, because a document's config is deep-copied
            # from the dataset at upload and never updated afterwards. The two
            # are indistinguishable here, so the one thing that must not happen
            # is silence: a dataset reporting vision as on while a document
            # ingests text-only, with no vision units and no error, is how 25 of
            # 25 documents were quietly indexed without vision.
            logging.warning(
                "Vision RAG is enabled on dataset %s but document %s opts out; it will be indexed WITHOUT vision units. "
                "If that is not deliberate, its parser_config predates the dataset setting — re-apply the dataset's vision settings and re-parse.",
                task.get("kb_id"),
                task.get("doc_id"),
            )
        parser_config["enable_vision_rag"] = False
    return parser_config


async def resolve_vision_runtime(task):
    parser_config = _effective_vision_parser_config(task)
    if not settings.DOC_ENGINE_QDRANT or not is_vision_enabled(parser_config):
        return None, None
    model_name = parser_config.get("vision_retrieval_id")
    tenant_model_id = parser_config.get("tenant_vision_retrieval_id")
    # Name first: the stored model name is the KB's current selection (the KB
    # config overrides doc snapshots), while tenant_vision_retrieval_id is a
    # legacy tenant_llm int id that may be a stale snapshot. Canonical
    # model@instance@provider refs resolve via the provider-instance tables.
    if model_name:
        model_config = get_vision_model_config_by_name(task["tenant_id"], LLMType.VISION_RETRIEVAL, model_name)
    elif tenant_model_id:
        model_config = get_model_config_by_id(task["tenant_id"], LLMType.VISION_RETRIEVAL, str(tenant_model_id))
    else:
        raise RuntimeError("Vision RAG is enabled but parser_config.vision_retrieval_id is missing.")
    vision_model = LLMBundle(task["tenant_id"], model_config, lang=task["language"])
    sparse_model = None
    sparse_mode = vision_sparse_mode(parser_config)
    if sparse_mode != "off":
        sparse_model = get_vision_sparse_model(sparse_mode, vision_sparse_model_id(parser_config))
    return vision_model, sparse_model


async def cleanup_partial_document_index(task_tenant_id: str, task_dataset_id: str, task_doc_id: str, *, vision_generation: int):
    """The executor's own error cleanup of one document. RC-267 (N17, invariant 291): its vision deletes target the
    task's stamped generation (the collection this task wrote) plus legacy, never the dataset's current one."""
    cleanup_doc = SimpleNamespace(id=task_doc_id, kb_id=task_dataset_id)
    try:
        await thread_pool_exec(DocumentService.delete_chunk_images, cleanup_doc, task_tenant_id, generation=vision_generation)
    except Exception as e:
        logging.warning(
            "Partial indexing cleanup failed to delete images for doc %s: %s",
            task_doc_id,
            e,
        )
    try:
        await thread_pool_exec(
            settings.docStoreConn.delete,
            {"doc_id": task_doc_id},
            search.index_name(task_tenant_id),
            task_dataset_id,
        )
    except Exception as e:
        logging.warning(
            "Partial indexing cleanup failed to delete text chunks for doc %s: %s",
            task_doc_id,
            e,
        )
    try:
        await thread_pool_exec(
            DocumentService.delete_vision_points_by_doc_id,
            task_doc_id,
            task_tenant_id,
            task_dataset_id,
            False,
            generation=vision_generation,
        )
    except Exception as e:
        logging.warning(
            "Partial indexing cleanup failed to delete vision points for doc %s: %s",
            task_doc_id,
            e,
        )
    try:
        deleted_metadata = await thread_pool_exec(
            DocMetadataService.delete_document_metadata,
            task_doc_id,
            task_dataset_id,
            task_tenant_id,
        )
        if deleted_metadata is False:
            logging.warning(
                "Partial indexing cleanup failed to delete metadata for doc %s",
                task_doc_id,
            )
    except Exception as e:
        logging.warning(
            "Partial indexing cleanup failed to delete metadata for doc %s: %s",
            task_doc_id,
            e,
        )
    # Task rows are deliberately NOT deleted here. This cleanup runs mid-flight
    # (siblings may still be inserting past their last cancel check), and
    # DocumentService._sync_progress needs the rows to (a) settle the doc and
    # (b) run the doc-level purge that catches those late inserts, zeroes
    # chunk_num, and performs the reuse invalidation (deleting the rows) once
    # every task has settled. Deleting rows here starves that backstop —
    # observed live 2026-07-02: 90 vision points leaked past this cleanup and
    # chunk_num stayed at 358 because the settle purge could never fire.
    # Reuse safety does not depend on this: vision docs never reuse prior task
    # rows at queue time (see the vision gate in task_service.queue_tasks).


def _vision_batch_size(parser_config: dict, total_units: int) -> int:
    raw_value = parser_config.get("vision_batch_size", 8)
    try:
        batch_size = int(raw_value or 8)
    except (TypeError, ValueError):
        batch_size = 8
    batch_size = max(batch_size, 1)
    return min(batch_size, total_units) if total_units > 0 else batch_size


def _cleanup_vision_batch_memory():
    gc.collect()
    try:
        import torch
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:
        pass


def _text_generation_llm_bundle(tenant_id: str, llm_id: str, language: str) -> LLMBundle:
    model_config = get_text_generation_model_config_by_name(tenant_id, llm_id)
    return LLMBundle(tenant_id, model_config, lang=language)


def _chunk_pages(chunk):
    value = chunk.get("page_num_int")
    if isinstance(value, list):
        return [int(v) for v in value if v is not None]
    if value is None:
        positions = chunk.get("position_int") or []
        pages = []
        for pos in positions:
            if isinstance(pos, (list, tuple)) and pos:
                try:
                    pages.append(int(pos[0]))
                except Exception:
                    continue
        return pages
    try:
        return [int(value)]
    except Exception:
        return []




def _region_position_int(chunk: dict) -> list:
    positions = chunk.get("position_int") or []
    if not isinstance(positions, list):
        return []
    normalized = []
    for pos in positions:
        if not isinstance(pos, (list, tuple)) or len(pos) < 5:
            continue
        try:
            normalized.append((int(pos[0]), int(pos[1]), int(pos[2]), int(pos[3]), int(pos[4])))
        except Exception:
            continue
    return normalized


def _region_chunk_candidates(chunks: list[dict]) -> list[dict]:
    candidates = []
    seen_chunk_ids = set()
    for chunk in chunks:
        chunk_id = chunk.get("id")
        if not chunk_id or chunk_id in seen_chunk_ids:
            continue
        if not chunk.get("img_id"):
            continue
        # A parser preview is not evidence that prose came from pixels.
        # Structural artifacts remain vision evidence in native PDFs.
        if (chunk.get("source_region_provenance", {}).get("kind") == "native"
                and str(chunk.get("doc_type_kwd") or "").strip().lower()
                not in {"image", "picture", "figure", "table", "formula", "equation"}):
            continue
        positions = _region_position_int(chunk)
        if not positions:
            continue
        seen_chunk_ids.add(chunk_id)
        candidates.append(chunk)
    return candidates


def _parse_chunk_source_blocks(chunk: dict) -> list[dict]:
    raw_value = chunk.get("source_blocks_json")
    if not raw_value:
        return []
    if isinstance(raw_value, str):
        try:
            blocks = json.loads(raw_value)
        except Exception:
            return []
    elif isinstance(raw_value, list):
        blocks = raw_value
    else:
        return []

    parsed = []
    for idx, block in enumerate(blocks):
        if not isinstance(block, dict):
            continue
        text = re.sub(r"\s+", " ", str(block.get("text") or "")).strip()
        layout = str(block.get("layout") or "")
        positions = []
        raw_positions = block.get("positions") or []
        positions_unresolved = not isinstance(raw_positions, (list, tuple))
        if not isinstance(raw_positions, (list, tuple)):
            raw_positions = []
        for pos in raw_positions:
            if not isinstance(pos, (list, tuple)) or len(pos) < 5:
                positions_unresolved = True
                continue
            try:
                positions.append((int(pos[0]), int(pos[1]), int(pos[2]), int(pos[3]), int(pos[4])))
            except Exception:
                positions_unresolved = True
                continue
        if not text and not positions:
            continue
        parsed.append(
            {
                "id": str(block.get("id") or f"block-{idx}"),
                "text": text,
                "layout": layout,
                "positions": positions,
                **({"positions_unresolved": True} if positions_unresolved else {}),
            }
        )
    return parsed


# Vision encoders reject images whose absolute aspect ratio reaches 200 (the
# Qwen2-VL image processor limit jina enforces server-side with a 500: "absolute
# aspect ratio must be smaller than 200"). Thin structural blocks (a rule, a
# single text row) can produce such crops; pad the short side instead of
# dropping the evidence. 199 = the encoder's own bound minus a safety unit —
# an interoperability constant, not a tuning dial.
_MAX_CROP_ASPECT_RATIO = 199


def _pad_bbox_to_aspect_limit(left: int, top: int, right: int, bottom: int, page_size: tuple[int, int] | None):
    width = right - left
    height = bottom - top
    if width <= 0 or height <= 0:
        return left, top, right, bottom
    if width > height * _MAX_CROP_ASPECT_RATIO:
        needed = -(-width // _MAX_CROP_ASPECT_RATIO)  # ceil division
        grow = needed - height
        top -= grow // 2 + grow % 2
        bottom += grow // 2
        if page_size:
            page_h = page_size[1]
            if top < 0:
                bottom = min(page_h, bottom - top)
                top = 0
            if bottom > page_h:
                top = max(0, top - (bottom - page_h))
                bottom = page_h
    elif height > width * _MAX_CROP_ASPECT_RATIO:
        needed = -(-height // _MAX_CROP_ASPECT_RATIO)
        grow = needed - width
        left -= grow // 2 + grow % 2
        right += grow // 2
        if page_size:
            page_w = page_size[0]
            if left < 0:
                right = min(page_w, right - left)
                left = 0
            if right > page_w:
                left = max(0, left - (right - page_w))
                right = page_w
    return left, top, right, bottom


_CROP_MARGIN_PX = 24


def _positions_bbox(positions: list[tuple[int, int, int, int, int]], *, scale: float, page_size: tuple[int, int] | None = None):
    """The render-pixel crop box of parser positions (PDF points) on a render at ``scale`` px per point.

    Invariant 208: the points are scaled before the pixel margin is added; reading them as pixels cut every
    structural crop at half scale on a 144-dpi render (RC-28 design §16.1).
    """
    if not positions:
        return None
    left = math.floor(min(pos[1] for pos in positions) * scale) - _CROP_MARGIN_PX
    right = math.ceil(max(pos[2] for pos in positions) * scale) + _CROP_MARGIN_PX
    top = math.floor(min(pos[3] for pos in positions) * scale) - _CROP_MARGIN_PX
    bottom = math.ceil(max(pos[4] for pos in positions) * scale) + _CROP_MARGIN_PX
    if page_size:
        width, height = page_size
        left = max(0, min(left, width))
        right = max(0, min(right, width))
        top = max(0, min(top, height))
        bottom = max(0, min(bottom, height))
    if right <= left or bottom <= top:
        return None
    left, top, right, bottom = _pad_bbox_to_aspect_limit(left, top, right, bottom, page_size)
    return int(left), int(top), int(right), int(bottom)


def _crop_page_region(image, bbox):
    if image is None or not bbox:
        return None
    try:
        return image.crop(bbox)
    except Exception:
        return None


# Element types whose blocks warrant their OWN cropped vision unit: visual
# structure the grounder benefits from zooming into. Plain text blocks stay
# as source_blocks_json metadata only — their pixels are already covered by
# the page unit, and materializing a crop per paragraph exploded a 650-page
# book from ~1.9k to ~14k vision units (~7x encode cost, measured
# 2026-07-03). This is a closed set of parser ELEMENT TYPES (layout labels),
# not a topical wordlist.
_VISUAL_BLOCK_LAYOUTS = frozenset({"caption", "formula", "equation", "image", "picture", "table", "figure"})


def _is_visual_block(block: dict) -> bool:
    return str(block.get("layout") or "").strip().lower() in _VISUAL_BLOCK_LAYOUTS


async def _load_structural_region_vision_units(
    task: dict, chunks: list[dict], page_image_map: dict[int, object], *, frame_pages: set[int], scale: float,
) -> tuple[list[dict], set[str]]:
    """Cut each visual source block from its page render.

    Invariant 208: only on ``frame_pages``, where the parser's coordinates are the render's page; elsewhere no
    structural crop is cut, so no wrong one is created, and the chunk's parser crop (if any) stays its region.
    """
    if not page_image_map:
        return [], set()

    units = []
    chunk_ids_with_structural_regions = set()
    seen = set()
    for chunk in chunks:
        chunk_id = chunk.get("id")
        if not chunk_id:
            continue
        source_blocks = _parse_chunk_source_blocks(chunk)
        if not source_blocks:
            continue
        for block in source_blocks:
            if not _is_visual_block(block):
                continue
            positions_by_page = defaultdict(list)
            for pos in block.get("positions") or []:
                if not isinstance(pos, (list, tuple)) or len(pos) < 5:
                    continue
                positions_by_page[int(pos[0])].append(
                    (int(pos[0]), int(pos[1]), int(pos[2]), int(pos[3]), int(pos[4]))
                )
            for page_num, page_positions in positions_by_page.items():
                page_image = page_image_map.get(page_num)
                if page_image is None or page_num not in frame_pages:
                    continue
                bbox = _positions_bbox(page_positions, scale=scale, page_size=getattr(page_image, "size", None))
                if not bbox:
                    continue
                region_key = (chunk_id, block.get("id"), page_num, bbox)
                if region_key in seen:
                    continue
                seen.add(region_key)
                region_image = await thread_pool_exec(_crop_page_region, page_image, bbox)
                if region_image is None:
                    continue
                chunk_ids_with_structural_regions.add(chunk_id)
                # The crop covers this structural block, not the containing
                # text chunk. Missing block OCR must not borrow its paragraphs.
                block_text = block.get("text") or ""
                layout = (block.get("layout") or chunk.get("doc_type_kwd") or "text").strip()
                units.append(
                    {
                        "id": xxhash.xxh64(
                            f"vision::{task['doc_id']}::block::{chunk_id}::{block.get('id')}::{page_num}".encode(
                                "utf-8", "surrogatepass"
                            )
                        ).hexdigest(),
                        "page_num_int": [page_num],
                        "position_int": page_positions,
                        "content_with_weight": block_text,
                        "content_ltks": rag_tokenizer.tokenize(block_text),
                        "important_kwd": chunk.get("important_kwd") or [],
                        "doc_type_kwd": layout,
                        # This child has different canonical pixels and OCR.
                        # Parent companions have no proven ownership here.
                        "available_int": 1,
                        "image": region_image,
                        VISION_SCOPE_FIELD: VISION_SCOPE_REGION,
                        VISION_REGION_CHUNK_ID_FIELD: f"{chunk_id}::{block.get('id')}::{page_num}",
                        VISION_SOURCE_CHUNK_IDS_FIELD: [chunk_id],
                        # Invariant 208: the marker of a crop cut in the render's frame; older ones are not sent.
                        VISION_CROP_VERSION_FIELD: CROP_VERSION,
                    }
                )

    return units, chunk_ids_with_structural_regions


def new_region_skip_report() -> dict:
    """The count of a vision run's stored region images: candidates, those skipped because
    their image could not be read, and the skipped ones without text (unretrievable)."""
    return {"candidates": 0, "skipped": 0, "skipped_without_text": 0}


def region_skip_message(report: dict | None) -> str:
    """The progress text of skipped region images; "" when none was skipped."""
    if not report or not report.get("skipped"):
        return ""
    return (f"{report['skipped']} of {report['candidates']} region images skipped: image unavailable "
            f"({report['skipped_without_text']} without text, unretrievable)")


# The WARNING names at most this many skipped img_ids (lab index mode keeps stderr within its budget).
REGION_SKIP_LOG_IDS = 20


async def _load_region_vision_units(task: dict, chunks: list[dict], skip_source_chunk_ids: set[str] | None = None,
                                    report: dict | None = None) -> list[dict]:
    """Region vision units of the chunks' stored images. A chunk whose image cannot be read
    (id2image None) is skipped and counted in `report` (filled in place, when given), with
    one WARNING naming the first REGION_SKIP_LOG_IDS img_ids."""
    skip_source_chunk_ids = skip_source_chunk_ids or set()
    region_chunks = [chunk for chunk in _region_chunk_candidates(chunks) if chunk.get("id") not in skip_source_chunk_ids]
    counts = new_region_skip_report()
    counts["candidates"] = len(region_chunks)
    # Filled in place as each skip happens, so a later failure in the loop keeps the earlier skips.
    report = report if report is not None else {}
    report.update(counts)
    if not region_chunks:
        return []

    storage_get = partial(settings.STORAGE_IMPL.get)
    units = []
    skipped = []
    for chunk in region_chunks:
        image = await thread_pool_exec(id2image, chunk.get("img_id"), storage_get)
        if image is None:
            empty = not str(chunk.get("content_with_weight") or "").strip()
            skipped.append(chunk.get("img_id"))
            report["skipped"] += 1
            report["skipped_without_text"] += empty
            continue
        positions = _region_position_int(chunk)
        pages = _chunk_pages(chunk)
        page_num = pages[0] if pages else positions[0][0]
        units.append(
            {
                "id": xxhash.xxh64(
                    f"vision::{task['doc_id']}::region::{chunk['id']}".encode("utf-8", "surrogatepass")
                ).hexdigest(),
                "page_num_int": [page_num],
                "position_int": positions,
                "content_with_weight": chunk.get("content_with_weight") or "",
                "content_ltks": chunk.get("content_ltks") or rag_tokenizer.tokenize(chunk.get("content_with_weight") or ""),
                "important_kwd": chunk.get("important_kwd") or [],
                "doc_type_kwd": chunk.get("doc_type_kwd") or "image",
                "artifact_label": chunk.get("artifact_label", ""),
                "artifact_relation": chunk.get("artifact_relation", ""),
                "artifact_relation_ver": chunk.get("artifact_relation_ver"),
                "artifact_boundary_json": chunk.get("artifact_boundary_json", ""),
                "display_img_id": chunk.get("display_img_id", ""),
                "display_position_int": chunk.get("display_position_int", []),
                "available_int": 1,
                "image": image,
                "img_id": chunk.get("img_id", ""),
                VISION_SCOPE_FIELD: VISION_SCOPE_REGION,
                VISION_REGION_CHUNK_ID_FIELD: chunk["id"],
                VISION_SOURCE_CHUNK_IDS_FIELD: [chunk["id"]],
            }
        )
    if skipped:
        ids = [str(img_id) for img_id in skipped]
        more = len(ids) - REGION_SKIP_LOG_IDS
        logging.warning("Vision doc %s: %s; img_id=%s%s", task.get("doc_id"), region_skip_message(report),
                        ", ".join(ids[:REGION_SKIP_LOG_IDS]), f" (+{more} more)" if more > 0 else "")
    return units


def _iter_vision_insert_batches(points: list[dict], max_payload_bytes: int = 24 * 1024 * 1024, max_points: int = 4):
    batch = []
    current_size = 0
    for point in points:
        point_size = len(json.dumps(point, ensure_ascii=False))
        if batch and (len(batch) >= max_points or current_size + point_size > max_payload_bytes):
            yield batch
            batch = [point]
            current_size = point_size
            continue
        batch.append(point)
        current_size += point_size
    if batch:
        yield batch


def _vision_page_dpi(task: dict) -> int:
    return int(_effective_vision_parser_config(task).get("vision_page_dpi", 144) or 144)


def _vision_frame_parser(task: dict) -> str:
    """The PDF parser name ``naive``'s dispatch resolves for this document (invariant 208's frame gate)."""
    return naive._dispatch_pdf_parser(_effective_vision_parser_config(task))[1]


def _frame_pages(task: dict, page_image_map: dict[int, object], page_geometry: dict[int, dict]) -> set[int]:
    """The rendered pages whose parser positions are in the render's page frame (invariant 208).

    Every other page gets no structural crop and no ``vision_frame``; the reasons are logged per document so a
    page without positional crops is never silent.
    """
    if task.get("type") != FileType.PDF.value or not page_image_map:
        return set()
    parser = _vision_frame_parser(task)
    supported: set[int] = set()
    reasons: dict[str, list[int]] = defaultdict(list)
    for page_num in sorted(page_image_map):
        reason = page_frame_support(page_geometry.get(page_num), parser)
        if reason:
            reasons[reason].append(page_num)
        else:
            supported.add(page_num)
    for reason, pages in reasons.items():
        logging.info(
            "Vision frame: %d page(s) of doc %s without a frame (no positional crops): %s; e.g. pages %s",
            len(pages), task.get("doc_id", "?"), reason, pages[:10],
        )
    return supported


def _attach_page_frame(payload: dict, unit: dict, scale: float) -> None:
    """Record on a stored page point how parser positions map onto its image (invariant 208).

    The steps are those ``build_vision_points`` applied: render at ``scale``, autocrop, centred aspect padding.
    A record that does not compose to the stored size is not written, and that is logged.
    """
    render_size = unit.get("frame_render_size")
    if not render_size or not payload.get("img_id"):
        return
    frame = page_frame(
        image_id=payload["img_id"],
        scale=scale,
        render_size=render_size,
        rotate=0,
        crop=unit.get("frame_crop_box"),
        pad=unit.get("frame_pad") or (0, 0),
        stored_size=(payload.get("image_width", 0), payload.get("image_height", 0)),
    )
    if frame is None:
        logging.warning(
            "Vision frame: page point %s has no frame, its transform does not compose to the stored size %sx%s",
            payload.get("id"), payload.get("image_width"), payload.get("image_height"),
        )
        return
    payload[VISION_FRAME_FIELD] = frame


def _render_vision_units(binary: bytes, task: dict):
    """Render the document's vision pages: ``(units, page_geometry)``.

    ``units`` are ``(page_no, image, doc_type, page_text)``. ``page_geometry`` maps a PDF page to the record
    invariant 208's frame predicate reads; it is measured only for parsers with a verified frame (empty otherwise
    and for image files, which have no parser positions).
    """
    dpi = _vision_page_dpi(task)
    if task.get("type") == FileType.PDF.value:
        from io import BytesIO
        import sys
        from PIL import Image

        from rag.utils.pdf_render_isolated import render_pdf_pages_isolated

        # Serialize renders across tasks in THIS process (memory discipline:
        # one render child at a time). pdfium safety itself comes from the
        # process isolation below, not from this lock — Docling rasterizes in
        # this process without taking it, which is exactly why in-process
        # pdfium rendering was unsafe (see rag/utils/pdf_render_isolated.py).
        LOCK_KEY = "global_shared_lock_pdfplumber"
        if LOCK_KEY not in sys.modules:
            import threading
            sys.modules[LOCK_KEY] = threading.Lock()

        measure_frames = _vision_frame_parser(task) in FRAME_PARSERS
        try:
            with sys.modules[LOCK_KEY]:
                pages, attempted_pages, page_failures, page_geometry = render_pdf_pages_isolated(
                    binary,
                    from_page=int(task.get("from_page", 0) or 0),
                    to_page=task.get("to_page"),
                    dpi=dpi,
                    sideways_dpi=DEEPDOC_RASTER_DPI if measure_frames else None,
                    with_geometry=True,
                )
        except Exception as e:
            # Vision-enabled ingestion is fail-closed: a document-level
            # pdfplumber failure (corrupt/encrypted/incompatible PDF) must
            # surface as a task error rather than silently produce zero
            # vision points. Operator must address the document.
            raise RuntimeError(
                f"Vision rendering failed for doc {task.get('doc_id', '?')}: {e}. "
                "The vision indexing task is fail-closed; resolve the source "
                "PDF (or disable vision indexing for this dataset) and retry."
            ) from e
        # All-or-nothing: a vision-enabled document must NOT be partially indexed.
        # ANY page that fails to render fails the whole task (the outer handler then
        # runs cleanup_partial_document_index, removing the doc's text+vision+sparse
        # +images). Partial tolerance silently degrades retrieval and can orphan
        # vision points whose backing images were never stored.
        if page_failures:
            for page_no, error_text in page_failures:
                logging.warning("Vision rendering: page %d failed: %s", page_no, error_text)
            sample = ", ".join(str(p) for p, _ in page_failures[:10])
            raise RuntimeError(
                f"Vision rendering failed for {len(page_failures)}/{attempted_pages} page(s) "
                f"of doc {task.get('doc_id', '?')} (e.g. {sample}). The vision indexing task is "
                "fail-closed (all-or-nothing); inspect/repair the source PDF and retry."
            )
        rendered = []
        for page_no, png_bytes, page_text in pages:
            img = Image.open(BytesIO(png_bytes))
            img.load()
            rendered.append((page_no, img, "vision_page", page_text))
        return rendered, (page_geometry if measure_frames else {})

    if task.get("type") == FileType.VISUAL.value:
        from rag.utils.lazy_image import open_image_for_processing

        image, close_after = open_image_for_processing(binary, allow_bytes=True)
        if image is None:
            return [], {}
        try:
            return [(1, image.copy() if close_after else image, "vision_image", "")], {}
        finally:
            if close_after:
                try:
                    image.close()
                except Exception:
                    pass

    return [], {}


def _supports_vision_sidecar_indexing(task: dict) -> bool:
    """Return whether the current backend can produce vision sidecar units.

    EPUB/HTML/text-like documents are valid text-ingestion inputs, but they are
    reflowable and do not currently have a stable page-image renderer. Treating
    the dataset vision toggle as mandatory for those files would turn a valid
    text parse into a false vision failure.

    Adaptive-scope leg B (2026-07-05, opt-in): under ``vision_adaptive_scope``
    reflowable documents run a REGION-ONLY sidecar pass — their stored embedded
    images become page-less vision units so image content is visually
    retrievable (previously text-luck only). No page rendering is attempted;
    an imageless reflowable doc legitimately yields zero vision points (the
    sidecar accepts that under the same flag).
    """
    if task.get("type") in {FileType.PDF.value, FileType.VISUAL.value}:
        return True
    return vision_adaptive_scope(_effective_vision_parser_config(task))


def vision_sidecar_required(task: dict) -> bool:
    """Whether the task's document gets vision points: the effective vision toggle and a
    backend that can build them. The one decision of every vision gate (do_handle_task,
    the refactored task handler, the lab's index mode) and of the EPUB chunker's
    captionless image text (EPUB_VISION_INDEXES_KEY)."""
    return bool(is_vision_enabled(_effective_vision_parser_config(task))) and _supports_vision_sidecar_indexing(task)


# Derived per task, never stored: a captionless EPUB image takes no fallback text when
# its region vision unit will be built.
EPUB_VISION_INDEXES_KEY = "epub_vision_indexes"


def merge_vision_indexes_parser_config(task: dict, parser_config: dict) -> dict:
    """Attach the vision decision to the runtime parser config the chunker receives.

    `parser_config` is the copy merge_ocr_parser_config_from_kb returned; the task's own
    parser_config is never written."""
    parser_config[EPUB_VISION_INDEXES_KEY] = vision_sidecar_required(task)
    return parser_config


def _vision_sidecar_unsupported_message(task: dict) -> str:
    name = str(task.get("name") or "")
    suffix = os.path.splitext(name)[1].lstrip(".").lower() or str(task.get("type") or "unknown")
    return (
        f"Vision RAG sidecar indexing is enabled for the dataset but is not "
        f"available for .{suffix} files. The current vision indexer renders "
        "page/image units only for PDFs and image files; this document will be "
        "indexed text-only."
    )


def _autocrop_vision_units(vision_units: list[dict], parser_config: dict) -> None:
    """Apply visual-rag-toolkit empty-region cropping to page images in-place."""
    try:
        from visual_rag.preprocessing.crop_empty import CropEmptyConfig, crop_empty
    except ImportError:
        return
    threshold = vision_autocrop_threshold(parser_config)
    config = CropEmptyConfig(uniform_rowcol_std_threshold=threshold)
    for unit in vision_units:
        image = unit.get("image")
        if image is None:
            continue
        try:
            cropped, info = crop_empty(image, config=config)
            if info.get("applied"):
                orig_area = info["original_width"] * info["original_height"]
                crop_area = info["cropped_width"] * info["cropped_height"]
                if orig_area > 0 and crop_area / orig_area < 0.5:
                    logging.warning(
                        "Autocrop removed >50%% of page (unit %s): %dx%d -> %dx%d",
                        unit.get("id", "?"), info["original_width"], info["original_height"],
                        info["cropped_width"], info["cropped_height"],
                    )
                unit["image"] = cropped
                # Invariant 208: the page frame needs where the kept content sat in the image.
                unit["frame_crop_box"] = info["crop_box"]
        except Exception:
            logging.debug("Autocrop failed for unit %s, using original", unit.get("id", "?"), exc_info=True)


def _pad_image_to_aspect_limit(image):
    """Return ``image`` unless its aspect ratio breaches the encoder bound, in
    which case paste it centered onto a white canvas grown on the short side.
    Pixel content is preserved — only neutral context is added."""
    width, height = image.size
    if width <= 0 or height <= 0:
        return image
    if width <= height * _MAX_CROP_ASPECT_RATIO and height <= width * _MAX_CROP_ASPECT_RATIO:
        return image
    from PIL import Image as PILImage

    if width > height * _MAX_CROP_ASPECT_RATIO:
        new_w, new_h = width, -(-width // _MAX_CROP_ASPECT_RATIO)
    else:
        new_w, new_h = -(-height // _MAX_CROP_ASPECT_RATIO), height
    canvas = PILImage.new("RGB", (new_w, new_h), (255, 255, 255))
    canvas.paste(image.convert("RGB") if image.mode != "RGB" else image, ((new_w - width) // 2, (new_h - height) // 2))
    return canvas


def _textual_only_pages(chunks: list[dict]) -> set[int]:
    """Pages whose ONLY known content is textual blocks (adaptive vision scope).

    A page qualifies only when block evidence exists AND every block on it is
    a textual layout AND no parser-extracted image chunk touches it. Pages
    with visual-layout blocks, image chunks, or NO block coverage at all
    (scans, unlabeled parses) are excluded — the gate fails open toward
    vision. Built from the same R5 labels the visual-unit gate uses.
    """
    textual: set[int] = set()
    visual: set[int] = set()
    for chunk in chunks:
        # doc_type_kwd identifies chunks that ARE visual artifacts. img_id
        # alone does NOT: the docling path attaches a provenance crop image to
        # ordinary prose chunks too (measured 2026-07-05: 400/400 sampled
        # prose chunks carried img_id, marking 657/670 pages "visual" and
        # gating nothing).
        if str(chunk.get("doc_type_kwd") or "").strip().lower() in {"image", "figure", "table"}:
            for pos in _region_position_int(chunk):
                visual.add(int(pos[0]))
            for page in _chunk_pages(chunk) or []:
                visual.add(int(page))
        for block in _parse_chunk_source_blocks(chunk):
            block_pages = {int(pos[0]) for pos in block.get("positions") or [] if isinstance(pos, (list, tuple)) and pos}
            if _is_visual_block(block):
                visual |= block_pages
            else:
                textual |= block_pages
    return textual - visual


def _native_prose_context_pages(chunks: list[dict], source_pages: dict, region_pages: set[int]) -> set[int]:
    """Artifact pages whose measured prose is native: context, not evidence.

    Structural blocks allow separate prose/figure regions on mixed pages.
    Any unmeasured or OCR prose prevents the native-only claim.
    """
    from rag.utils.vision_provenance import region_provenance

    native, unresolved = set(), set()
    for chunk in chunks:
        if str(chunk.get("doc_type_kwd") or "").lower() in {"image", "picture", "figure", "table", "formula", "equation"}:
            continue
        blocks = _parse_chunk_source_blocks(chunk)
        regions = [(block.get("positions") or []) for block in blocks if not _is_visual_block(block)] if blocks else [_region_position_int(chunk)]
        # Preserve valid boxes for rendering, but rejected sibling coordinates
        # mean the block's entire source extent has not been measured.
        if any(block.get("positions_unresolved") and not _is_visual_block(block) for block in blocks):
            regions.append([])
        for positions in regions:
            by_page = defaultdict(list)
            for pos in positions:
                by_page[int(pos[0])].append(pos)
            if not by_page:
                unresolved.update(_chunk_pages(chunk) or region_pages)
            for page_num, page_positions in by_page.items():
                if region_provenance(source_pages, page_positions)["kind"] == "native":
                    native.add(page_num)
                else:
                    unresolved.add(page_num)
    return (native - unresolved) & region_pages


async def _encode_visual_batch_resilient(vision_model, images: list, *, task_id: str | None = None, _single_attempts: int = 5):
    """Vision-encode with the same resilience ladder as text embedding: bounded
    retry → recursive batch halving → extended single-image retry.

    2026-07-04 (batch book 2/17): SUSTAINED vision-pooling OOM — two page
    windows of one book run concurrently (MAX_CONCURRENT_TASKS=2), so a
    docling parse holds ~8GiB while the sibling window vision-encodes; even
    ~160MiB allocations fail for minutes at a time. Retries alone lost; halving
    reduces peak activation, and the single-image rung retries longer (2s..8s..
    32s..2m) to ride out the sibling window's parse phase. A single image still
    failing after that surfaces — fail-closed stays intact.
    """
    def _raise_if_canceled():
        # 2026-07-06 (external-review find): poll cancellation before every
        # retry sleep and split recursion so a canceled book stops burning GPU.
        if task_id and has_canceled(task_id):
            raise TaskCanceledException("Task has been canceled.")

    attempts = _single_attempts if len(images) == 1 else 3
    last_exc: Exception | None = None
    for attempt in range(attempts):
        _raise_if_canceled()
        try:
            late_vectors, _ = await thread_pool_exec(vision_model.encode_visual_pages, images)
            return late_vectors
        except TaskCanceledException:
            raise
        except Exception as exc:
            last_exc = exc
            if attempt < attempts - 1:
                delay = 2 * (4**attempt)  # 2s, 8s, 32s, 128s…
                logging.warning(
                    "Vision encoding batch of %d failed (attempt %d/%d), retrying in %ds: %s",
                    len(images),
                    attempt + 1,
                    attempts,
                    delay,
                    exc,
                )
                await asyncio.sleep(delay)
    _raise_if_canceled()
    if len(images) > 1:
        mid = len(images) // 2
        logging.warning(
            "Vision encoding batch of %d failed persistently; splitting into %d+%d: %s",
            len(images),
            mid,
            len(images) - mid,
            last_exc,
        )
        left = await _encode_visual_batch_resilient(vision_model, images[:mid], task_id=task_id, _single_attempts=_single_attempts)
        right = await _encode_visual_batch_resilient(vision_model, images[mid:], task_id=task_id, _single_attempts=_single_attempts)
        return list(left) + list(right)
    raise last_exc


def _pad_unit_images_to_aspect_limit(vision_units: list[dict]) -> None:
    for unit in vision_units:
        image = unit.get("image")
        if image is None or not hasattr(image, "size"):
            continue
        try:
            padded = _pad_image_to_aspect_limit(image)
        except Exception:
            logging.warning("Aspect-limit padding failed for unit %s; keeping original", unit.get("id", "?"), exc_info=True)
            continue
        if padded is not image:
            logging.info(
                "Padded vision unit %s image %sx%s → %sx%s to satisfy encoder aspect bound",
                unit.get("id", "?"), image.size[0], image.size[1], padded.size[0], padded.size[1],
            )
            unit["image"] = padded
            # Invariant 208: ``_pad_image_to_aspect_limit`` centres the content.
            unit["frame_pad"] = ((padded.size[0] - image.size[0]) // 2, (padded.size[1] - image.size[1]) // 2)


async def build_vision_points(task, binary: bytes, chunks: list[dict], vision_model, sparse_model, progress_callback=None,
                              report: dict | None = None):
    """The document's vision points. `report`, when given, is filled in place with the
    region-image skip count (_load_region_vision_units); a skip is reported through
    progress_callback as soon as the regions are loaded, before any later failure."""
    if not vision_model:
        return []
    vision_units, frame_scale = await _build_vision_units(task, binary, chunks, report, progress_callback)
    if not vision_units:
        return []
    return await _encode_vision_units(task, vision_units, vision_model, sparse_model, frame_scale, progress_callback)


async def _build_vision_units(task, binary: bytes, chunks: list[dict], report: dict | None = None,
                              progress_callback=None) -> tuple[list[dict], float]:
    """The writer's units for the task's pages: ``(units, frame_scale)``, no encoding.

    Invariant 208 backfill B2 replays this on stored chunks (design_RC28 §16.14); ingest calls it through
    ``build_vision_points``, which passes its `report` and `progress_callback` for the region-image skip.
    """
    rendered_units, page_geometry = await thread_pool_exec(_render_vision_units, binary, task)
    # Vision rendering may silently return an empty list when the source
    # parses as zero pages (e.g. pdfplumber opens the file but `pdf.pages` is
    # empty, or the file is not in a supported type branch). The parser stage
    # uses a different rendering path (docling / mineru / paddleocr etc.) and
    # can succeed on files that pdfplumber rejects. When that mismatch happens,
    # we would index region chunks alongside zero page_units — and retrieval
    # later requests derived page-context image_ids (xxh64("vision::doc::page"))
    # for those regions, hitting NoSuchKey in MinIO. Surface this as a task
    # error rather than committing broken vision data. Vision-enabled
    # ingestion is fail-closed.
    # Reflowable types (leg B) have no page renderer by design — the silent-
    # render-failure guard below only applies to renderable types (PDF/VISUAL).
    if not rendered_units and chunks and task.get("type") in {FileType.PDF.value, FileType.VISUAL.value}:
        referenced_pages: set[int] = set()
        for chunk in chunks:
            for page in _chunk_pages(chunk) or ():
                if page is None:
                    continue
                try:
                    referenced_pages.add(int(page))
                except (TypeError, ValueError):
                    continue
        if referenced_pages:
            sample = sorted(referenced_pages)
            raise RuntimeError(
                f"Vision rendering produced no page units for doc "
                f"{task.get('doc_id', '?')} but {len(chunks)} chunk(s) "
                f"reference {len(referenced_pages)} page(s) "
                f"(e.g. {sample[:5]}{'...' if len(sample) > 5 else ''}). "
                "This indicates a silent page-rendering failure: the parser "
                "stage saw content on these pages, but the vision renderer "
                "(pdfplumber, configured at rag/svr/task_executor.py::_render_vision_units) "
                "produced zero page images. Vision-enabled ingestion is "
                "fail-closed: indexing this document with regions only would "
                "produce NoSuchKey at retrieval for any page-context lookup. "
                "Inspect the source file (likely corrupt, encrypted, or a "
                "PDF variant pdfplumber cannot render) and retry."
            )
    page_image_map = {page_num: image for page_num, image, _doc_type, _page_text in rendered_units if image is not None}
    from rag.utils.vision_provenance import inspect_pdf_regions, page_provenance, region_provenance
    import hashlib

    source_digest = hashlib.sha256(binary).hexdigest()
    source_pages = {}
    if task.get("type") == FileType.PDF.value:
        try:
            source_pages = await thread_pool_exec(inspect_pdf_regions, binary, set(page_image_map))
        except Exception:
            # An unavailable measurement is NOT proof of native text. Preserve
            # the unknown classification, rather than silently losing scans.
            logging.exception("Unable to measure source-region provenance for doc %s", task.get("doc_id"))
        for chunk in chunks:
            chunk["source_region_provenance"] = region_provenance(source_pages, _region_position_int(chunk))
    native_pages = {page_num for page_num in source_pages if page_provenance(source_pages, page_num)["kind"] == "native"}
    frame_pages = _frame_pages(task, page_image_map, page_geometry)
    frame_scale = _vision_page_dpi(task) / 72
    structural_region_units, structural_region_chunk_ids = await _load_structural_region_vision_units(
        task, chunks, page_image_map, frame_pages=frame_pages, scale=frame_scale,
    )
    region_units = await _load_region_vision_units(task, chunks, structural_region_chunk_ids, report)
    skip_message = region_skip_message(report)
    if skip_message and progress_callback is not None:
        progress_callback(msg=skip_message)
    region_units = structural_region_units + region_units
    if not rendered_units and not region_units:
        return [], frame_scale
    region_pages = {int(p) for unit in region_units for p in (unit.get("page_num_int") or [])}
    context_only_pages = _native_prose_context_pages(chunks, source_pages, region_pages)

    page_chunks = {}
    default_page = 1 if task.get("type") == FileType.VISUAL.value else 0
    for chunk in chunks:
        pages = _chunk_pages(chunk) or ([default_page] if default_page else [])
        for page_num in pages:
            page_chunks.setdefault(page_num, []).append(chunk)
    # RC-410 (invariant 298): each page's list in chunk-start flow order, once; the page text and the source ids
    # below both derive from it. `chunks` itself is left in creation order for the other readers.
    page_chunks = {page_num: vision_page_order(page_list) for page_num, page_list in page_chunks.items()}

    # Adaptive vision scope (2026-07-04, opt-in): drop page units for pages
    # whose only known content is textual blocks — the text index owns them.
    # Pages backing any region unit always keep their page context, and
    # uncovered pages (scans) are never dropped (fail-open). Answer-time
    # tolerates absent page images (spec load degrades to a logged skip).
    # Source-proven native prose is excluded irrespective of the optional
    # layout optimisation. OCR paragraphs can have layout="text" too, so the
    # old layout-only gate cannot establish that a page is native.
    if native_pages or vision_adaptive_scope(_effective_vision_parser_config(task)):
        # A page-wide native measurement does not prove that every parser
        # prose item has valid source geometry. Apply the same page-scoped
        # unknown/OCR veto used for context-only pages before excluding it.
        proven_native_prose_pages = _native_prose_context_pages(chunks, source_pages, native_pages)
        skip_pages = proven_native_prose_pages - region_pages
        if skip_pages:
            kept = [ru for ru in rendered_units if ru[0] not in skip_pages]
            logging.info(
                "Adaptive vision scope: skipping %d textual page unit(s) of %d rendered (kept %d visual/unknown, %d region-backed)",
                len(rendered_units) - len(kept),
                len(rendered_units),
                len(kept),
                len(region_pages),
            )
            rendered_units = kept

    from deepdoc.parser.landscape import upright_landscape_for_encoder

    page_units = []
    for page_num, image, doc_type, fallback_page_text in rendered_units:
        page_related_chunks = []
        seen_chunk_ids = set()
        for chunk in page_chunks.get(page_num, []):
            chunk_id = chunk.get("id")
            if chunk_id and chunk_id in seen_chunk_ids:
                continue
            if chunk_id:
                seen_chunk_ids.add(chunk_id)
            page_related_chunks.append(chunk)
        page_text = vision_page_text(page_related_chunks) or fallback_page_text
        # Region crops (page_image_map) keep the unrotated raster so
        # position_int matches. The encoder still gets a portrait copy.
        encoder_image = (
            upright_landscape_for_encoder(image, logging.getLogger("vision_render"))
            if image is not None
            else image
        )
        page_unit = {
            "id": xxhash.xxh64(
                f"vision::{task['doc_id']}::{page_num}".encode("utf-8", "surrogatepass")
            ).hexdigest(),
            "page_num_int": [page_num],
            "position_int": [(page_num, 0, 0, 0, 0)],
            "content_with_weight": page_text,
            "content_ltks": rag_tokenizer.tokenize(page_text),
            "important_kwd": [],
            "doc_type_kwd": doc_type,
            "available_int": 1,
            "vision_context_only_b": page_num in context_only_pages,
            "image": encoder_image,
            VISION_SCOPE_FIELD: VISION_SCOPE_PAGE,
            VISION_SOURCE_CHUNK_IDS_FIELD: [chunk["id"] for chunk in page_related_chunks],
        }
        # Invariant 208: a frame page keeps its render size for the frame record. A frame page is portrait, so the
        # encoder copy is the render itself; were it rotated, the parser's page would not be this one.
        if page_num in frame_pages and encoder_image is image and image is not None:
            page_unit["frame_render_size"] = image.size
        page_units.append(page_unit)

    vision_units = page_units + region_units
    navigation_units = stamp_navigation_units(vision_units, chunks)
    if navigation_units:
        logging.info("Vision indexing: %d navigation (TOC/index) unit(s) of %d stamped for doc %s (invariant 160)",
                     navigation_units, len(vision_units), task.get("doc_id"))
    for unit in vision_units:
        unit["source_pdf_sha256"] = source_digest
        if unit[VISION_SCOPE_FIELD] == VISION_SCOPE_PAGE:
            unit["source_region_provenance"] = page_provenance(source_pages, unit["page_num_int"][0])
        else:
            unit["source_region_provenance"] = region_provenance(source_pages, unit["position_int"])
    return vision_units, frame_scale


async def _encode_vision_units(task, vision_units: list[dict], vision_model, sparse_model, frame_scale: float,
                               progress_callback=None) -> list[dict]:
    """Encode the writer's units into points. A unit that already has an ``img_id`` keeps it (no image stored);
    otherwise its image is stored under ``unit["object_name"]``, or the point id."""
    parser_config = _effective_vision_parser_config(task)
    total_units = len(vision_units)
    batch_size = _vision_batch_size(parser_config, total_units)
    total_batches = (total_units + batch_size - 1) // batch_size if total_units else 0

    # Resolve pooling strategy + autocrop config once before the batch loop.
    use_toolkit = vision_use_toolkit(parser_config) and is_toolkit_available()
    pool_strategy = vision_pool_strategy(parser_config) if use_toolkit else "row_mean"
    pool_max = vision_pool_max_rows(parser_config)
    do_autocrop = vision_autocrop(parser_config) and use_toolkit
    compute_global = vision_search_stages(parser_config) >= 3
    model_name = str(parser_config.get("vision_retrieval_id", "") or "")
    logging.info(
        "Vision indexing: toolkit=%s pool=%s max_rows=%d autocrop=%s stages=%d model=%s",
        use_toolkit, pool_strategy, pool_max, do_autocrop,
        vision_search_stages(parser_config), model_name,
    )

    # Apply autocrop to page images before encoding.
    if do_autocrop:
        _autocrop_vision_units(vision_units, parser_config)

    # Universal encoder-compatibility pass: EVERY image that will be encoded —
    # stored parser-extracted images, page renders, autocrop results, block
    # crops — must respect the encoder's aspect-ratio bound. The bbox-level
    # guard cannot cover stored images (their pixels were fixed at parse
    # time), and one rejected sliver fail-closes the whole document.
    _pad_unit_images_to_aspect_limit(vision_units)

    if progress_callback:
        if total_batches > 1:
            progress_callback(
                msg=f"Vision multivector encoding: {total_units} units in {total_batches} batches (size={batch_size})..."
            )
        else:
            progress_callback(msg=f"Vision multivector encoding: {total_units} units...")

    dense_size = 0
    late_size = 0
    points = []
    try:
        for batch_start in range(0, total_units, batch_size):
            batch_units = vision_units[batch_start: batch_start + batch_size]
            batch_index = batch_start // batch_size + 1
            batch_end = batch_start + len(batch_units)

            if progress_callback and total_batches > 1:
                progress_callback(
                    msg=f"Vision multivector encoding: batch {batch_index}/{total_batches} ({batch_end}/{total_units} units)..."
                )

            batch_images = [unit["image"] for unit in batch_units]
            late_vectors = await _encode_visual_batch_resilient(vision_model, batch_images, task_id=task.get("id"))
            sparse_vectors = []
            if sparse_model is not None:
                if progress_callback:
                    if total_batches > 1:
                        progress_callback(
                            msg=(
                                f"Vision sparse encoding ({type(sparse_model).__name__}): "
                                f"batch {batch_index}/{total_batches} ({batch_end}/{total_units} units)..."
                            )
                        )
                    else:
                        progress_callback(
                            msg=f"Vision sparse encoding ({type(sparse_model).__name__}): {total_units} units..."
                        )
                sparse_inputs = [
                    combine_sparse_text([task["name"], unit.get("content_with_weight", "")])
                    for unit in batch_units
                ]
                sparse_vectors, _ = await thread_pool_exec(sparse_model.encode, sparse_inputs)

            for idx, unit in enumerate(batch_units):
                late_vector = late_vectors[idx]
                # Token pooling (per-dataset): mean-pool consecutive doc-side tokens
                # to shrink the stored LATE multivector (the storage bulk). Query side
                # stays full — standard ColBERT-style token pooling. 'none' = no-op.
                late_vector = pool_multivector_tokens(late_vector, vision_token_pool(parser_config))
                dense_vector = vision_model.pool_multivector_toolkit(
                    late_vector, strategy=pool_strategy, max_rows=pool_max, model_name=model_name,
                )
                dense_size = max(dense_size, dense_vector.shape[-1] if hasattr(dense_vector, "shape") else 128)
                late_size = max(late_size, len(late_vector[0]) if len(late_vector) else 0)
                payload = {
                    "id": unit["id"],
                    "doc_id": task["doc_id"],
                    "docnm_kwd": task["name"],
                    "kb_id": str(task["kb_id"]),
                    "page_num_int": unit["page_num_int"],
                    "position_int": unit["position_int"],
                    "content_with_weight": unit["content_with_weight"],
                    "content_ltks": unit["content_ltks"],
                    "important_kwd": unit["important_kwd"],
                    "doc_type_kwd": unit["doc_type_kwd"],
                    "available_int": unit["available_int"],
                    "vision_context_only_b": unit.get("vision_context_only_b", False),
                    "source_pdf_sha256": unit["source_pdf_sha256"],
                    "source_region_provenance": unit["source_region_provenance"],
                    VISION_SCOPE_FIELD: unit[VISION_SCOPE_FIELD],
                    VISION_SOURCE_CHUNK_IDS_FIELD: unit[VISION_SOURCE_CHUNK_IDS_FIELD],
                    VISION_DENSE_VECTOR_FIELD: dense_vector.tolist() if hasattr(dense_vector, "tolist") else dense_vector,
                    VISION_LATE_VECTOR_FIELD: late_vector.tolist() if hasattr(late_vector, "tolist") else late_vector,
                }
                if compute_global:
                    global_vector = vision_model.pool_multivector(late_vector)
                    payload[VISION_GLOBAL_VECTOR_FIELD] = global_vector
                # Invariant 206: a page point keeps the size of the image it stores and encodes, read
                # here after autocrop and aspect padding replaced it; patch grounding needs it.
                # A region or structural crop is not a page grid and carries none.
                if unit[VISION_SCOPE_FIELD] == VISION_SCOPE_PAGE:
                    width, height = getattr(unit.get("image"), "size", (0, 0))
                    if width and height:
                        payload["image_width"], payload["image_height"] = int(width), int(height)
                # Only region units carrying their original canonical image
                # may forward its additive presentation metadata. Generated
                # page/structural-child crops must not inherit a parent's view.
                if unit[VISION_SCOPE_FIELD] == VISION_SCOPE_REGION and unit.get("img_id"):
                    for field in (
                        "artifact_label", "artifact_relation", "artifact_relation_ver",
                        "artifact_boundary_json", "display_img_id", "display_position_int",
                    ):
                        if field in unit:
                            payload[field] = unit[field]
                if unit.get(VISION_REGION_CHUNK_ID_FIELD):
                    payload[VISION_REGION_CHUNK_ID_FIELD] = unit[VISION_REGION_CHUNK_ID_FIELD]
                if unit.get(VISION_CROP_VERSION_FIELD):
                    payload[VISION_CROP_VERSION_FIELD] = unit[VISION_CROP_VERSION_FIELD]
                if unit.get(NAVIGATION_KIND_FIELD):  # invariant 160: every scope (page, region, child)
                    payload[NAVIGATION_KIND_FIELD] = unit[NAVIGATION_KIND_FIELD]
                if sparse_vectors:
                    attach_sparse_vector(payload, sparse_vectors[idx])
                if unit.get("image") is not None and not unit.get("img_id"):
                    payload["image"] = unit["image"]
                    # Backfill B2 (invariant 208) stores a re-cut crop under a new name, never over the live object.
                    await image2id(
                        payload,
                        partial(settings.STORAGE_IMPL.put, tenant_id=task["tenant_id"]),
                        unit.get("object_name") or payload["id"],
                        task["kb_id"],
                    )
                    unit["image"] = None
                    _attach_page_frame(payload, unit, frame_scale)
                elif unit[VISION_SCOPE_FIELD] == VISION_SCOPE_PAGE:
                    unit["image"] = None
                else:
                    payload["img_id"] = unit.get("img_id", "")
                    try:
                        unit["image"].close()
                    except Exception:
                        pass
                    unit["image"] = None
                points.append(payload)

            del late_vectors
            del sparse_vectors
            del batch_images
            if total_batches > 1 and batch_index < total_batches:
                _cleanup_vision_batch_memory()
    finally:
        for unit in vision_units:
            image = unit.get("image")
            if image is None:
                continue
            try:
                image.close()
            except Exception:
                pass

    if points and hasattr(settings.docStoreConn, "create_vision_idx"):
        global_size = len(points[0].get(VISION_GLOBAL_VECTOR_FIELD, [])) if compute_global and points else 0
        if not settings.docStoreConn.create_vision_idx(
            # RC-267 (N15, invariant 291): the task's stamped generation, never the dataset's current one.
            vision_index_name(task["tenant_id"], task["kb_id"], generation=task_vision_generation(task)),
            dense_size,
            late_size,
            global_size,
            quantization=vision_quantization(parser_config),
        ):
            raise RuntimeError(
                "Vision collection has a stale schema. Drop and recreate the collection, "
                "then re-index your vision-enabled documents."
            )
    return points


def _document_disabled(doc_id) -> bool:
    """The document's current enabled flag (status "0" = disabled)."""
    if not doc_id:
        return False
    found, doc = DocumentService.get_by_id(doc_id)
    return bool(found) and str(getattr(doc, "status", "1")) == "0"


async def run_vision_sidecar(
    task,
    original_binary: bytes,
    chunks: list[dict],
    progress_callback,
    *,
    task_tenant_id: str,
    task_dataset_id: str,
    task_doc_id: str,
    inserted_text_chunks: bool,
):
    # Fork seam: the vision sidecar indexing pass that runs after text-chunk
    # insertion in do_handle_task. Kept as one module-level hook with a single
    # call site so an upstream rewrite of do_handle_task only re-attaches the
    # call instead of conflicting with an interleaved block. Exceptions are
    # re-raised so do_handle_task's outer handler still owns task failure.
    # Returns the region-image skip report (new_region_skip_report) from every
    # return; the lab's index mode puts it in its result.
    report = new_region_skip_report()
    # Free parser/embedding intermediates before loading the vision model.
    # Docling in particular keeps large layout-analysis models that are
    # only reachable through Python's GC at this point.
    gc.collect()
    try:
        import torch
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:
        pass

    try:
        progress_callback(msg="Loading vision model...")
        vision_model, vision_sparse_model = await resolve_vision_runtime(task)
        if not vision_model:
            raise RuntimeError(
                "Vision RAG is enabled but no vision retrieval runtime could be resolved."
            )
        if not original_binary:
            raise RuntimeError(
                "Vision RAG is enabled but the source binary is unavailable for vision indexing."
            )
        vision_points = await build_vision_points(
            task,
            original_binary,
            chunks,
            vision_model,
            vision_sparse_model,
            progress_callback,
            report,
        )
        if not vision_points:
            native_prose_only = bool(chunks) and all(
                chunk.get("source_region_provenance", {}).get("kind") == "native"
                and str(chunk.get("doc_type_kwd") or "").strip().lower() not in {"image", "picture", "figure", "table", "formula", "equation"}
                and not any(_is_visual_block(block) for block in _parse_chunk_source_blocks(chunk))
                for chunk in chunks
            )
            if native_prose_only:
                # Positive source measurements, not a setting or a missing
                # result, establish this legitimate text-index-only outcome.
                progress_callback(msg="Source provenance: native prose is text-index only; no vision evidence required.")
                logging.info("Source provenance: doc %s produced no vision points (verified native prose)", task.get("doc_id"))
                return report
            if (task.get("type") not in {FileType.PDF.value, FileType.VISUAL.value}
                    and vision_adaptive_scope(_effective_vision_parser_config(task))
                    and not _region_chunk_candidates(chunks)):
                progress_callback(msg="Adaptive vision scope: reflowable document has no embedded visual regions.")
                return report
            raise RuntimeError(
                _with_region_skips(report, "Vision RAG is enabled but no vision points were generated.")
            )
        # Fork (F-V-1): a disabled document's vision points are stored unavailable, like
        # its text chunks (chunk_service._apply_document_availability). They were always
        # stamped 1, so a document disabled during its parse answered through vision.
        if _document_disabled(task.get("doc_id")):
            for point in vision_points:
                point["available_int"] = 0
        progress_callback(msg=f"Inserting {len(vision_points)} vision points...")
        # RC-267 (N16): insert into the collection of the task's stamp (insert never creates a collection).
        vision_collection = vision_index_name(task_tenant_id, task_dataset_id, generation=task_vision_generation(task))
        for batch in _iter_vision_insert_batches(vision_points):
            if has_canceled(task.get("id")):
                raise TaskCanceledException("Task has been canceled.")
            doc_store_result = await thread_pool_exec(
                settings.docStoreConn.insert,
                batch,
                vision_collection,
                task_dataset_id,
            )
            if doc_store_result:
                error_message = f"Insert vision point error: {doc_store_result}"
                progress_callback(-1, msg=_with_region_skips(report, error_message))
                raise Exception(error_message)
    except TaskCanceledException:
        # Cancellation between text-chunk insertion and vision-point
        # commit must NOT leave a partially indexed document. Without
        # this cleanup, text chunks (with parser-stored region
        # img_ids) survive in the doc store but no page_units were
        # ever stored — every region from this doc then fails its
        # derived page-context lookup at retrieval (NoSuchKey on
        # xxh64("vision::<doc>::<page>")). The previous code only
        # cleaned up generic exceptions; cancellation was silently
        # leaving the same broken state the generic-error branch
        # was meant to prevent. Treat cancellation identically.
        if inserted_text_chunks:
            await cleanup_partial_document_index(
                task_tenant_id,
                task_dataset_id,
                task_doc_id,
                vision_generation=task_vision_generation(task),
            )
        raise
    except Exception as e:
        progress_callback(-1, msg=f"Vision indexing failed: {_with_region_skips(report, str(e))}")
        if inserted_text_chunks:
            await cleanup_partial_document_index(
                task_tenant_id,
                task_dataset_id,
                task_doc_id,
                vision_generation=task_vision_generation(task),
            )
        raise
    return report


def _with_region_skips(report: dict, text: str) -> str:
    """A vision failure text, led by the region-image skip count when images were skipped."""
    message = region_skip_message(report)
    if not message or text.startswith(message):
        return text
    return f"{message}; {text}"


@timeout(60 * 80, 1)
async def build_chunks(task, progress_callback, on_chunking_start=None):
    if task["size"] > settings.DOC_MAXIMUM_SIZE:
        set_progress(task["id"], prog=-1, msg="File size exceeds( <= %dMb )" % (int(settings.DOC_MAXIMUM_SIZE / 1024 / 1024)))
        get_recording_context().record("file_size_exceeded", True)
        return [], None
    get_recording_context().record("file_size_exceeded", False)
    get_recording_context().record("parser_id", task["parser_id"])

    chunker = FACTORY[task["parser_id"].lower()]
    try:
        st = timer()
        bucket, name = File2DocumentService.get_storage_address(doc_id=task["doc_id"])
        binary = await get_storage_binary(bucket, name)
        if binary is None:
            raise FileNotFoundError(f"File not found: storage returned no content for {bucket}/{name}.")
        logging.info("From minio({}) {}/{}".format(timer() - st, task["location"], task["name"]))
    except TimeoutError:
        progress_callback(-1, "Internal server error: Fetch file from minio timeout. Could you try it again.")
        logging.exception("Minio {}/{} got timeout: Fetch file from minio timeout.".format(task["location"], task["name"]))
        raise
    except Exception as e:
        if re.search("(No such file|not found)", str(e)):
            progress_callback(-1, "Can not find file <%s> from minio. Could you try it again?" % task["name"])
        else:
            progress_callback(-1, "Get file from minio: %s" % str(e).replace("'", ""))
        logging.exception("Chunking {}/{} got exception".format(task["location"], task["name"]))
        raise

    # Table parser column roles / mode are stored on the dataset (KB) parser_config;
    # chunk tasks carry document-level parser_config only — merge KB keys so manual roles apply.
    parser_config_for_chunk = merge_table_parser_config_from_kb(task)
    parser_config_for_chunk = merge_ocr_parser_config_from_kb(
        task,
        parser_config=parser_config_for_chunk,
    )
    parser_config_for_chunk = merge_vision_indexes_parser_config(task, parser_config_for_chunk)
    if task.get("parser_id", "").lower() == "table" and task.get("kb_parser_config"):
        logging.debug(
            "[TASK_EXECUTOR_DEBUG] table parser: merged KB keys into parser_config for chunk; "
            f"mode={parser_config_for_chunk.get('table_column_mode')}, "
            f"roles_keys={list((parser_config_for_chunk.get('table_column_roles') or {}).keys())}"
        )

    # Record chunk configuration for comparison
    from common.float_utils import normalize_overlapped_percent

    chunk_config = {
        "parser_id": task["parser_id"],
        "chunk_token_num": parser_config_for_chunk.get("chunk_token_num", 128),
        "overlapped_percent": normalize_overlapped_percent(parser_config_for_chunk.get("overlapped_percent", 0)),
        "delimiter": parser_config_for_chunk.get("delimiter", DEFAULT_DELIMITER),
        "from_page": task["from_page"],
        "to_page": task["to_page"],
        "language": task["language"],
        "layout_recognizer": parser_config_for_chunk.get("layout_recognizer"),
    }
    get_recording_context().record("chunk_config", chunk_config)
    get_recording_context().record("parser_config_after_merge", parser_config_for_chunk)

    try:
        chunking_wait_started_at = timer()
        async with chunk_limiter:
            if on_chunking_start:
                on_chunking_start(timer() - chunking_wait_started_at)
            task_language = task.get("language") or "Chinese"
            cks = await thread_pool_exec(
                chunker.chunk,
                task["name"],
                binary=binary,
                from_page=task["from_page"],
                to_page=task["to_page"],
                lang=task_language,
                callback=progress_callback,
                kb_id=task["kb_id"],
                parser_config=parser_config_for_chunk,
                tenant_id=task["tenant_id"],
            )
        logging.info("Chunking({}) {}/{} done".format(timer() - st, task["location"], task["name"]))
    except TaskCanceledException:
        raise
    except Exception as e:
        # Log BEFORE progress_callback: when a sibling task already flipped
        # the doc to canceled, progress_callback raises TaskCanceledException
        # and the real traceback would be lost.
        logging.exception("Chunking {}/{} got exception".format(task["location"], task["name"]))
        progress_callback(-1, "Internal server error while chunking: %s" % str(e).replace("'", ""))
        raise

    # Record raw chunks for comparison
    get_recording_context().record("raw_chunks", cks)

    # Extract and persist PDF outline if the parser attached it.
    outline_data = cks[0].get("__outline__") if cks else None
    get_recording_context().record("outline_data", outline_data)

    if cks and cks[0].get("__outline__"):
        outline = cks[0].pop("__outline__")
        try:
            # Locked: every writer of this object read-modify-REPLACES it, so an
            # unlocked outline write can erase a concurrent page range's metadata
            # (and be erased by one).
            with DocMetadataService.document_metadata_lock(task["doc_id"]):
                ret = DocMetadataService.update_document_metadata(task["doc_id"], update_metadata_to({"outline": outline}, DocMetadataService.get_document_metadata(task["doc_id"]) or {}))
            get_recording_context().save_func_return_value("DocMetadataService.update_document_metadata", ret)
            if ret is False:
                logging.error("Failed to persist PDF outline for doc %s: the metadata write returned false", task["doc_id"])
            else:
                logging.info("Persisted PDF outline (%d entries) for doc %s", len(outline), task["doc_id"])
        except Exception as e:
            logging.warning("Failed to persist PDF outline for doc %s: %s", task["doc_id"], e)

    # RC-410 (invariant 298): one slot per chunk, written by creation index (twin of
    # ChunkService._prepare_docs_and_upload), so the list keeps the parser's emit order.
    docs = [None] * len(cks)
    doc = {"doc_id": task["doc_id"], "kb_id": str(task["kb_id"])}
    if task["pagerank"]:
        doc[PAGERANK_FLD] = int(task["pagerank"])
    st = timer()

    @timeout(60)
    async def upload_to_minio(document, chunk, index, ordinal):
        try:
            d = copy.deepcopy(document)
            d.update(chunk)
            d["id"] = parse_chunk_id(chunk, d["doc_id"], ordinal)
            d["create_time"] = str(datetime.now()).replace("T", " ")[:19]
            d["create_timestamp_flt"] = datetime.now().timestamp()

            display_image = d.pop("display_image", None)

            if d.get("img_id"):
                # Verify the existing img_id still has a backing object before
                # committing to the index. A stale img_id that survives into
                # retrieval produces NoSuchKey at grounder time and silently
                # zeros the EvidenceLedger artifact_labels for that record —
                # the grounder can't read a figure caption from a page image
                # it never receives, so the answer falls back to bare `[N]`.
                # Vision-enabled ingestion is fail-closed: stale references
                # must surface as a task error rather than be silently
                # converted to text-only chunks.
                exists = await thread_pool_exec(
                    img_id_exists,
                    d["img_id"],
                    partial(settings.STORAGE_IMPL.obj_exist, tenant_id=task["tenant_id"]),
                )
                if not exists:
                    raise RuntimeError(
                        f"Stale img_id={d['img_id']} detected for chunk "
                        f"{task['doc_id']}/{d['id']} (page="
                        f"{d.get('page_num_int') or d.get('page_num')}). "
                        "The image referenced by this chunk is missing from "
                        "storage. Vision-enabled ingestion is fail-closed: "
                        "re-ingest this document so the parser re-extracts "
                        "and re-stores its images. (Most common cause: "
                        "storage backend was wiped or migrated while the doc "
                        "store kept the prior img_id references.)"
                    )
            elif not d.get("image"):
                _ = d.pop("image", None)
                d["img_id"] = ""
            else:
                await image2id(d, partial(settings.STORAGE_IMPL.put, tenant_id=task["tenant_id"]), d["id"], task["kb_id"])

            if display_image is not None:
                display_holder = {"image": display_image}
                await image2id(
                    display_holder,
                    partial(settings.STORAGE_IMPL.put, tenant_id=task["tenant_id"]),
                    f"{d['id']}.display.v1",
                    task["kb_id"],
                )
                d["display_img_id"] = display_holder["img_id"]
            docs[index] = d
        except Exception:
            logging.exception("Saving image of chunk {}/{}/{} got exception".format(task["location"], task["name"], d["id"]))
            raise

    tasks = []
    # Ordinal (task start page + index) identifies a chunk that has no positions (invariant 156).
    for index, ck in enumerate(cks):
        tasks.append(asyncio.create_task(upload_to_minio(doc, ck, index, f"{task['from_page']}:{index}")))
    try:
        await asyncio.gather(*tasks, return_exceptions=False)
    except Exception as e:
        logging.error(f"MINIO PUT({task['name']}) got exception: {e}")
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        raise

    el = timer() - st
    logging.info("MINIO PUT({}) cost {:.3f} s".format(task["name"], el))

    # Record docs after MinIO upload
    get_recording_context().record("docs_after_prep", docs)

    rag_tokenizer.tokenizer.set_language(task["language"])

    if task["parser_config"].get("auto_keywords", 0):
        st = timer()
        progress_callback(msg="Start to generate keywords for every chunk ...")
        chat_mdl = _text_generation_llm_bundle(task["tenant_id"], task["llm_id"], task["language"])

        async def doc_keyword_extraction(chat_mdl, d, topn):
            cached = get_llm_cache(chat_mdl.llm_name, d["content_with_weight"], "keywords", {"topn": topn})
            if not cached:
                if has_canceled(task["id"]):
                    progress_callback(-1, msg="Task has been canceled.")
                    return
                async with chat_limiter:
                    cached = await keyword_extraction(chat_mdl, d["content_with_weight"], topn)
                set_llm_cache(chat_mdl.llm_name, d["content_with_weight"], cached, "keywords", {"topn": topn})
            if cached:
                d["important_kwd"] = [k for k in re.split(r"[,，;；、\r\n]+", cached) if k.strip()]
                d["important_tks"] = rag_tokenizer.tokenize(" ".join(d["important_kwd"]))
            return

        tasks = []
        for d in docs:
            tasks.append(asyncio.create_task(doc_keyword_extraction(chat_mdl, d, task["parser_config"]["auto_keywords"])))
        try:
            await asyncio.gather(*tasks, return_exceptions=False)
        except Exception as e:
            logging.error("Error in doc_keyword_extraction: {}".format(e))
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            raise
        progress_callback(msg="Keywords generation {} chunks completed in {:.2f}s".format(len(docs), timer() - st))

    # Record keywords extraction count
    keywords = [d for d in docs if d.get("important_kwd")]
    get_recording_context().record("keywords_extracted", keywords)

    if task["parser_config"].get("auto_questions", 0):
        st = timer()
        progress_callback(msg="Start to generate questions for every chunk ...")
        chat_mdl = _text_generation_llm_bundle(task["tenant_id"], task["llm_id"], task["language"])

        async def doc_question_proposal(chat_mdl, d, topn):
            cached = get_llm_cache(chat_mdl.llm_name, d["content_with_weight"], "question", {"topn": topn})
            if not cached:
                if has_canceled(task["id"]):
                    progress_callback(-1, msg="Task has been canceled.")
                    return
                async with chat_limiter:
                    cached = await question_proposal(chat_mdl, d["content_with_weight"], topn)
                set_llm_cache(chat_mdl.llm_name, d["content_with_weight"], cached, "question", {"topn": topn})
            if cached:
                d["question_kwd"] = cached.split("\n")
                d["question_tks"] = rag_tokenizer.tokenize("\n".join(d["question_kwd"]))

        tasks = []
        for d in docs:
            tasks.append(asyncio.create_task(doc_question_proposal(chat_mdl, d, task["parser_config"]["auto_questions"])))
        try:
            await asyncio.gather(*tasks, return_exceptions=False)
        except Exception as e:
            logging.error("Error in gen_metadata_task", exc_info=e)
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            raise
        progress_callback(msg="Question generation {} chunks completed in {:.2f}s".format(len(docs), timer() - st))

    # Record question generation
    questions = [d for d in docs if d.get("question_kwd")]
    get_recording_context().record("questions_generated", questions)

    if metadata_extraction_enabled(task["parser_config"], task.get("kb_parser_config")) and (task["parser_config"].get("metadata") or task["parser_config"].get("built_in_metadata")):
        st = timer()
        progress_callback(msg="Start to generate meta-data for every chunk ...")
        chat_mdl = _text_generation_llm_bundle(task["tenant_id"], task["llm_id"], task["language"])

        def _metadata_config():
            """The operator's schema for this task — identical for every chunk,
            and needed again at merge time to hold the model to it."""
            metadata_conf = task["parser_config"].get("metadata", [])
            built_in_metadata = list(task["parser_config"].get("built_in_metadata") or [])
            if isinstance(metadata_conf, dict):
                if not isinstance(metadata_conf.get("properties"), dict):
                    metadata_conf = {"type": "object", "properties": {}}
                if built_in_metadata:
                    metadata_conf = {
                        **metadata_conf,
                        "properties": {
                            **metadata_conf.get("properties", {}),
                            **turn2jsonschema(built_in_metadata).get("properties", {}),
                        },
                    }
            elif isinstance(metadata_conf, list):
                metadata_conf = metadata_conf + built_in_metadata
            else:
                metadata_conf = built_in_metadata
            return metadata_conf

        metadata_conf = _metadata_config()

        async def gen_metadata_task(chat_mdl, d):
            cached = get_llm_cache(chat_mdl.llm_name, d["content_with_weight"], "metadata", metadata_conf)
            if not cached:
                if has_canceled(task["id"]):
                    progress_callback(-1, msg="Task has been canceled.")
                    return
                async with chat_limiter:
                    cached = await gen_metadata(chat_mdl, turn2jsonschema(metadata_conf), d["content_with_weight"])
                set_llm_cache(chat_mdl.llm_name, d["content_with_weight"], cached, "metadata", metadata_conf)
            if cached:
                d["metadata_obj"] = cached

        tasks = []
        for d in docs:
            tasks.append(asyncio.create_task(gen_metadata_task(chat_mdl, d)))
        try:
            await asyncio.gather(*tasks, return_exceptions=False)
        except Exception as e:
            logging.error("Error in doc_question_proposal", exc_info=e)
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            raise
        metadata_json_schema = turn2jsonschema(metadata_conf)
        refused: set[str] = set()
        metadata = {}
        for doc in docs:
            # metadata_obj may be absent when gen_metadata skipped (empty
            # schema, cancellation) or when an empty cached value short-
            # circuited the LLM call. Treat missing/falsy as "no metadata
            # for this chunk" rather than crashing the parse with KeyError.
            obj = doc.pop("metadata_obj", None)
            if obj:
                # The schema handed to the model is the operator's contract:
                # declared keys and their enums. Nothing checked the ANSWER
                # against it, so a config declaring one key with enum ["TCM"]
                # accepted mojibake under that key and wrote it to the document.
                obj, rejected = enforce_metadata_schema(obj, metadata_json_schema)
                refused.update(rejected)
                metadata = update_metadata_to(metadata, obj)
        for gap in schema_enforcement_gaps(metadata_json_schema):
            logging.warning("metadata: %s (doc %s)", gap, task["doc_id"])
        if refused:
            # Once per run, not once per chunk: a 10k-chunk document would
            # otherwise emit 10k near-identical lines. Never truncated — this
            # list is the forensic record of what a model invented.
            logging.warning("metadata: schema refused %s value(s) for doc %s: %s", len(refused), task["doc_id"], sorted(refused))
        if metadata:
            # Locked read-merge-write: under keys the schema DECLARES, a stored
            # value survives only if it still satisfies the schema — that is what
            # lets a re-parse correct one written before the schema existed — and
            # the fresh answer then merges in, so the sibling tasks covering the
            # document's other page ranges union instead of overwriting each
            # other. Undeclared keys (the PDF outline, operator-set fields) carry
            # over untouched.
            ret = DocMetadataService.merge_extracted_metadata(task["doc_id"], metadata, metadata_json_schema)
            if ret is False:
                logging.error("metadata: the write for doc %s returned false; extracted values were NOT persisted", task["doc_id"])
            get_recording_context().save_func_return_value("DocMetadataService.update_document_metadata", ret)
        progress_callback(msg="Question generation {} chunks completed in {:.2f}s".format(len(docs), timer() - st))

    # Record metadata generation count
    metadata_list = [d for d in docs if d.get("metadata_obj")]
    get_recording_context().record("metadata_list_generated", metadata_list)

    if task["kb_parser_config"].get("tag_kb_ids", []):
        progress_callback(msg="Start to tag for every chunk ...")
        kb_ids = task["kb_parser_config"]["tag_kb_ids"]
        tenant_id = task["tenant_id"]
        topn_tags = task["kb_parser_config"].get("topn_tags", 3)
        S = 1000
        st = timer()
        examples = []
        all_tags = get_tags_from_cache(kb_ids)
        if not all_tags:
            all_tags = settings.retriever.all_tags_in_portion(tenant_id, kb_ids, S)
            set_tags_to_cache(kb_ids, all_tags)
        else:
            all_tags = json.loads(all_tags)
        chat_mdl = _text_generation_llm_bundle(task["tenant_id"], task["llm_id"], task["language"])

        docs_to_tag = []
        for d in docs:
            task_canceled = has_canceled(task["id"])
            if task_canceled:
                progress_callback(-1, msg="Task has been canceled.")
                return None
            if settings.retriever.tag_content(tenant_id, kb_ids, d, all_tags, topn_tags=topn_tags, S=S) and len(d[TAG_FLD]) > 0:
                examples.append({"content": d["content_with_weight"], TAG_FLD: d[TAG_FLD]})
            else:
                docs_to_tag.append(d)

        async def doc_content_tagging(chat_mdl, d, topn_tags):
            cached = get_llm_cache(chat_mdl.llm_name, d["content_with_weight"], all_tags, {"topn": topn_tags})
            if not cached:
                if has_canceled(task["id"]):
                    progress_callback(-1, msg="Task has been canceled.")
                    return
                picked_examples = random.choices(examples, k=2) if len(examples) > 2 else examples
                if not picked_examples:
                    picked_examples.append({"content": "This is an example", TAG_FLD: {"example": 1}})
                async with chat_limiter:
                    cached = await content_tagging(
                        chat_mdl,
                        d["content_with_weight"],
                        all_tags,
                        picked_examples,
                        topn_tags,
                    )
                if cached:
                    cached = json.dumps(cached)
            if cached:
                set_llm_cache(chat_mdl.llm_name, d["content_with_weight"], cached, all_tags, {"topn": topn_tags})
                d[TAG_FLD] = json.loads(cached)

        tasks = []
        for d in docs_to_tag:
            tasks.append(asyncio.create_task(doc_content_tagging(chat_mdl, d, topn_tags)))
        try:
            await asyncio.gather(*tasks, return_exceptions=False)
        except Exception as e:
            logging.error("Error tagging docs: {}".format(e))
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            raise
        progress_callback(msg="Tagging {} chunks completed in {:.2f}s".format(len(docs), timer() - st))

    # Record tags applied
    tags_applied = [d for d in docs if d.get(TAG_FLD)]
    get_recording_context().record("tags_applied", tags_applied)

    # Record final chunks for comparison
    get_recording_context().record("final_chunks", docs)
    final_chunk_ids = [c.get("id") for c in docs if isinstance(c, dict) and "id" in c]
    get_recording_context().record("final_chunk_ids_count", len(final_chunk_ids))

    return docs, binary


@timed_with_recording
def build_TOC(task, docs, progress_callback):
    progress_callback(msg="Start to generate table of content ...")
    chat_model_config = resolve_model_config(task["tenant_id"], LLMType.CHAT, task["llm_id"])
    chat_mdl = LLMBundle(task["tenant_id"], chat_model_config, lang=task["language"])
    docs = sorted(
        docs,
        key=lambda d: (
            d.get("page_num_int", 0)[0] if isinstance(d.get("page_num_int", 0), list) else d.get("page_num_int", 0),
            d.get("top_int", 0)[0] if isinstance(d.get("top_int", 0), list) else d.get("top_int", 0),
        ),
    )
    toc: list[dict] = asyncio.run(run_toc_from_text([d["content_with_weight"] for d in docs], chat_mdl, progress_callback))
    logging.info("------------ T O C -------------\n" + json.dumps(toc, ensure_ascii=False, indent="  "))
    for ii, item in enumerate(toc):
        try:
            chunk_val = item.pop("chunk_id", None)
            if chunk_val is None or str(chunk_val).strip() == "":
                logging.warning(f"Index {ii}: chunk_id is missing or empty. Skipping.")
                continue
            curr_idx = int(chunk_val)
            if curr_idx >= len(docs):
                logging.error(f"Index {ii}: chunk_id {curr_idx} exceeds docs length {len(docs)}.")
                continue
            item["ids"] = [docs[curr_idx]["id"]]
            if ii + 1 < len(toc):
                next_chunk_val = toc[ii + 1].get("chunk_id", "")
                if str(next_chunk_val).strip() != "":
                    next_idx = int(next_chunk_val)
                    for jj in range(curr_idx + 1, min(next_idx + 1, len(docs))):
                        item["ids"].append(docs[jj]["id"])
                else:
                    logging.warning(f"Index {ii + 1}: next chunk_id is empty, range fill skipped.")
        except (ValueError, TypeError) as e:
            logging.error(f"Index {ii}: Data conversion error - {e}")
        except Exception as e:
            logging.exception(f"Index {ii}: Unexpected error - {e}")

    if toc:
        # The TOC row copies the last chunk carrying text vectors (PB-3): one rule with the refactored executor.
        source = toc_source_row(docs)
        if source is None:
            logging.info("TOC of doc %s: no chunk carries text vectors; no TOC row written", docs[-1].get("doc_id"))
            return None
        d = copy.deepcopy(source)
        d["content_with_weight"] = json.dumps(toc, ensure_ascii=False)
        d["toc_kwd"] = "toc"
        d["available_int"] = 0
        d["page_num_int"] = [100000000]
        d["id"] = xxhash.xxh64((d["content_with_weight"] + str(d["doc_id"])).encode("utf-8", "surrogatepass")).hexdigest()
        return d
    return None


def init_kb(row, vector_size: int):
    idxnm = search.index_name(row["tenant_id"])
    parser_id = row.get("parser_id", None)
    return settings.docStoreConn.create_idx(idxnm, row.get("kb_id", ""), vector_size, parser_id)


@timed_with_recording
async def embedding(docs, mdl, parser_config=None, callback=None):
    if parser_config is None:
        parser_config = {}
    # A chunk without evidence text is not encoded and carries no text similarity vectors (PB-3).
    tts, cnts, embedded_docs = [], [], []
    for d in docs:
        text = chunk_embedding_text(d.get("question_kwd", []), d["content_with_weight"], d.get("artifact_label"))
        if not text:
            continue
        embedded_docs.append(d)
        tts.append(d.get("docnm_kwd", "Title"))
        cnts.append(text)
    title_texts = list(tts)
    content_texts = list(cnts)

    # The title is encoded once; its dimension is the vector size when no chunk has text.
    tk_count = 0
    title_size = 0
    title_vec = None
    if docs:
        vts, c = await thread_pool_exec(mdl.encode, [docs[0].get("docnm_kwd", "Title")])
        title_vec = vts[0]
        tts = np.tile(vts[0], (len(cnts), 1))
        title_size = len(vts[0])
        tk_count += c

    @timeout(60)
    def batch_encode(txts):
        nonlocal mdl
        return mdl.encode([truncate(c, mdl.max_length - 10) for c in txts])

    async def batch_encode_with_retry(txts):
        # Transient-error retry, mirroring _GROUNDING_BATCH_RETRY_ATTEMPTS'
        # rationale: under GPU co-residency the embedding server can 500 on a
        # momentary CUDA OOM (observed 2026-07-03: 418MiB free at the failing
        # instant killed a 90%-complete book via fail-closed). Bounded backoff
        # clears the moment; after the attempts the failure still surfaces.
        last_exc: Exception | None = None
        for attempt in range(3):
            try:
                return await thread_pool_exec(batch_encode, txts)
            except TaskCanceledException:
                raise
            except Exception as exc:
                last_exc = exc
                if attempt < 2:
                    delay = 2 * (4**attempt)  # 2s, 8s
                    logging.warning(
                        "Embedding batch failed (attempt %d/3), retrying in %ds: %s",
                        attempt + 1,
                        delay,
                        exc,
                    )
                    await asyncio.sleep(delay)
        raise last_exc

    cnts_batches = []
    for i in range(0, len(cnts), settings.EMBEDDING_BATCH_SIZE):
        async with embed_limiter:
            vts, c = await batch_encode_with_retry(cnts[i : i + settings.EMBEDDING_BATCH_SIZE])
        cnts_batches.append(vts)
        tk_count += c
        callback(prog=0.7 + 0.2 * (i + 1) / len(cnts), msg="")
    cnts = np.vstack(cnts_batches) if cnts_batches else np.array([])
    filename_embd_weight = parser_config.get("filename_embd_weight", 0.1)  # due to the db support none value
    if filename_embd_weight is None:
        filename_embd_weight = 0.1
    title_w = float(filename_embd_weight)
    if isinstance(tts, np.ndarray) and tts.ndim == 2 and cnts.ndim == 2 and tts.shape == cnts.shape:
        vects = title_w * tts + (1 - title_w) * cnts
    else:
        vects = cnts

    # Invariant 227: the parent texts, with the children's formula (same title blend); no sparse vector.
    mother_texts = mother_texts_to_embed(docs)
    if mother_texts:
        mother_batches = []
        for i in range(0, len(mother_texts), settings.EMBEDDING_BATCH_SIZE):
            async with embed_limiter:
                vts, c = await batch_encode_with_retry([mother_embedding_text(t) for t in mother_texts[i : i + settings.EMBEDDING_BATCH_SIZE]])
            mother_batches.append(vts)
            tk_count += c
        mother_cnts = np.vstack(mother_batches)
        mother_vects = title_w * np.tile(title_vec, (len(mother_texts), 1)) + (1 - title_w) * mother_cnts
        attach_mother_vectors(docs, mother_texts, mother_vects)

    sparse_vectors = []
    if embedded_docs and hasattr(mdl, "supports_sparse") and mdl.supports_sparse():
        sparse_inputs = [build_sparse_text(title, content) for title, content in zip(title_texts, content_texts)]
        sparse_vectors, _ = await thread_pool_exec(mdl.encode_sparse, sparse_inputs)

    assert len(vects) == len(embedded_docs)
    vector_size = title_size
    for i, d in enumerate(embedded_docs):
        v = vects[i].tolist()
        vector_size = len(v)
        d["q_%d_vec" % len(v)] = v
        # ColPali/ColQwen PR hook:
        # attach page/image vectors here before insert so the adapter can store
        # both textual and visual retrieval features for the same chunk/page.
        if sparse_vectors:
            attach_sparse_vector(d, sparse_vectors[i])
    return tk_count, vector_size


async def embed_dataflow_chunks(task_id, chunks, embedding_model):
    """The legacy dataflow embedding: encodes the chunks dataflow_chunks_to_embed selects from the
    full batch (they take vectors and carry none yet; a chunk that will be stored as a chunk row
    without evidence text takes none, PB-3), with the texts of the refactored executor
    (EmbeddingUtils.prepare_texts_for_dataflow_embedding). Returns ``(token_count, vector_size)``.
    Fork: no sparse vector here; ``run_dataflow`` attaches it once the stored fields exist
    (invariant 172)."""

    @timeout(60)
    def batch_encode(txts):
        return embedding_model.encode([truncate(c, embedding_model.max_length - 10) for c in txts])

    token_count = 0
    vects_batches = []
    embedded = dataflow_chunks_to_embed(chunks)
    texts = EmbeddingUtils.prepare_texts_for_dataflow_embedding(embedded)
    delta = 0.20 / (len(texts) // settings.EMBEDDING_BATCH_SIZE + 1)
    prog = 0.8
    for i in range(0, len(texts), settings.EMBEDDING_BATCH_SIZE):
        async with embed_limiter:
            vts, c = await thread_pool_exec(batch_encode, texts[i : i + settings.EMBEDDING_BATCH_SIZE])
        vects_batches.append(vts)
        token_count += c
        prog += delta
        if i % (len(texts) // settings.EMBEDDING_BATCH_SIZE / 100 + 1) == 1:
            set_progress(task_id, prog=prog, msg=f"{i + 1} / {len(texts) // settings.EMBEDDING_BATCH_SIZE}")
    vects = np.vstack(vects_batches) if vects_batches else np.array([])

    assert len(vects) == len(embedded)
    for i, ck in enumerate(embedded):
        v = vects[i].tolist()
        ck["q_%d_vec" % len(v)] = v
        # ColPali/ColQwen PR hook:
        # dataflow outputs will need to add visual vectors here once page
        # rendering or image-region embeddings are available.

    # Invariant 227: the parent texts, with the children's formula (plain encode).
    mother_texts = mother_texts_to_embed(chunks)
    if mother_texts:
        mother_batches = []
        for i in range(0, len(mother_texts), settings.EMBEDDING_BATCH_SIZE):
            async with embed_limiter:
                vts, c = await thread_pool_exec(batch_encode, mother_texts[i : i + settings.EMBEDDING_BATCH_SIZE])
            mother_batches.append(vts)
            token_count += c
        mother_vects = np.vstack(mother_batches)
        attach_mother_vectors(chunks, mother_texts, mother_vects)
        if len(vects) == 0:
            vects = mother_vects  # only parents were encoded: their dimension is the vector size
    return token_count, len(vects[0]) if len(vects) > 0 else 0


@timed_with_recording
async def run_dataflow(task: dict):
    from api.db.services.canvas_service import UserCanvasService
    from rag.flow.pipeline import Pipeline

    task_start_ts = timer()
    dataflow_id = task["dataflow_id"]
    doc_id = task["doc_id"]
    task_id = task["id"]
    task_dataset_id = task["kb_id"]

    if task["task_type"] == "dataflow":
        e, cvs = UserCanvasService.get_by_id(dataflow_id)
        assert e, "User pipeline not found."
        dsl = cvs.dsl
    else:
        e, pipeline_log = PipelineOperationLogService.get_by_id(dataflow_id)
        assert e, "Pipeline log not found."
        dsl = pipeline_log.dsl
        dataflow_id = pipeline_log.pipeline_id
    pipeline = Pipeline(
        dsl,
        tenant_id=task["tenant_id"],
        doc_id=doc_id,
        task_id=task_id,
        flow_id=dataflow_id,
        language=task.get("language"),
    )
    rag_tokenizer.tokenizer.set_language(task.get("language", "English"))
    chunks = await pipeline.run(file=task["file"]) if task.get("file") else await pipeline.run()
    if doc_id == CANVAS_DEBUG_DOC_ID:
        get_recording_context().record("dataflow_debug_result", "canvas_debug_mode")
        get_recording_context().record("dataflow_chunks", chunks)
        return

    if not chunks:
        get_recording_context().record("pipeline_output_count", 0)
        get_recording_context().record("pipeline_output_type", "empty")
        ret = PipelineOperationLogService.create(document_id=doc_id, pipeline_id=dataflow_id, task_type=PipelineTaskType.PARSE, dsl=str(pipeline))
        get_recording_context().save_func_return_value("PipelineOperationLogService.create", ret)
        return

    embedding_token_consumption = chunks.get("embedding_token_consumption", 0)
    # The output key may exist with an empty payload; check presence, not truthiness.
    if "chunks" in chunks:
        chunks = copy.deepcopy(chunks["chunks"])
        output_type = "chunks"
    elif "json" in chunks:
        chunks = copy.deepcopy(chunks["json"])
        output_type = "json"
    elif "markdown" in chunks:
        chunks = [{"text": chunks["markdown"]}] if chunks["markdown"] else []
        output_type = "markdown"
    elif "text" in chunks:
        chunks = [{"text": chunks["text"]}] if chunks["text"] else []
        output_type = "text"
    elif "html" in chunks:
        chunks = [{"text": chunks["html"]}] if chunks["html"] else []
        output_type = "html"
    else:
        chunks = []
        output_type = "empty"

    get_recording_context().record("pipeline_output_type", output_type)
    get_recording_context().record("pipeline_output_count", len(chunks))

    # An empty normalized payload means "nothing parsed", so stop before embedding/indexing.
    if not chunks:
        ret = PipelineOperationLogService.create(document_id=doc_id, pipeline_id=dataflow_id, task_type=PipelineTaskType.PARSE, dsl=str(pipeline))
        get_recording_context().save_func_return_value("PipelineOperationLogService.create", ret)
        return

    # The gate reads the stored view, inside the try: a chunk it cannot read is an embedding error.
    try:
        # Invariant 227: pre-embedded children still leave their parents to encode.
        if dataflow_chunks_to_embed(chunks) or mother_texts_to_embed(chunks):
            set_progress(task_id, prog=0.82, msg="\n-------------------------------------\nStart to embedding...")
            e, kb = KnowledgebaseService.get_by_id(task["kb_id"])
            embedding_id = kb.embd_id
            if kb.tenant_embd_id:
                try:
                    embd_model_config = get_model_config_by_id(task["tenant_id"], LLMType.EMBEDDING, kb.tenant_embd_id)
                except LookupError:
                    embd_model_config = resolve_model_config(task["tenant_id"], LLMType.EMBEDDING, embedding_id)
            else:
                embd_model_config = resolve_model_config(task["tenant_id"], LLMType.EMBEDDING, embedding_id)
            embedding_model = LLMBundle(task["tenant_id"], embd_model_config)
            tokens, vector_size = await embed_dataflow_chunks(task_id, chunks, embedding_model)
            embedding_token_consumption += tokens
            get_recording_context().record("embedding_token_consumption", embedding_token_consumption)
            get_recording_context().record("vector_size", vector_size)
            # The text sparse vector is attached below, once the stored fields exist (invariant 172).
    except TaskCanceledException:
        raise
    except Exception as e:
        set_progress(task_id, prog=-1, msg=f"[ERROR]: {e}")
        ret = PipelineOperationLogService.create(document_id=doc_id, pipeline_id=dataflow_id, task_type=PipelineTaskType.PARSE, dsl=str(pipeline))
        get_recording_context().save_func_return_value("PipelineOperationLogService.create", ret)
        return

    metadata = {}
    for index, ck in enumerate(chunks):
        ck["doc_id"] = doc_id
        ck["kb_id"] = [str(task["kb_id"])]
        ck["docnm_kwd"] = task["name"]
        ck["create_time"] = str(datetime.now()).replace("T", " ")[:19]
        ck["create_timestamp_flt"] = datetime.now().timestamp()
        content = dataflow_chunk_content(ck)
        if not ck.get("id"):
            ck["id"] = dataflow_chunk_id(ck, ck["doc_id"], index)
        if "questions" in ck:
            if "question_tks" not in ck:
                ck["question_kwd"] = dataflow_chunk_questions(ck)
                ck["question_tks"] = rag_tokenizer.tokenize(str(ck["questions"]))
            del ck["questions"]
        if "keywords" in ck:
            if "important_tks" not in ck:
                ck["important_kwd"] = [k for k in re.split(r"[,，;；、\r\n]+", ck["keywords"]) if k.strip()]
                ck["important_tks"] = rag_tokenizer.tokenize(str(ck["keywords"]))
            del ck["keywords"]
        if "summary" in ck:
            if "content_ltks" not in ck:
                ck["content_ltks"] = rag_tokenizer.tokenize(str(ck["summary"]))
                ck["content_sm_ltks"] = rag_tokenizer.fine_grained_tokenize(ck["content_ltks"])
            del ck["summary"]
        if "metadata" in ck:
            metadata = update_metadata_to(metadata, ck["metadata"])
            del ck["metadata"]
        ck["content_with_weight"] = content
        ck.pop("text", None)
        if "positions" in ck:
            add_positions(ck, ck["positions"])
            del ck["positions"]

    # Invariant 172: the canonical text sparse vector, from the stored fields just set (docnm_kwd,
    # question_kwd, content_with_weight), as the refactored dataflow and the sparse migration build it.
    await thread_pool_exec(EmbeddingUtils.attach_sparse_vectors, chunks)

    if metadata:
        with DocMetadataService.document_metadata_lock(doc_id):
            existing_meta = DocMetadataService.get_document_metadata(doc_id)
            existing_meta = existing_meta if isinstance(existing_meta, dict) else {}
            metadata = update_metadata_to(metadata, existing_meta)
            get_recording_context().record("run_dataflow_metadata", metadata)
            ret = DocMetadataService.update_document_metadata(doc_id, metadata)
        get_recording_context().save_func_return_value("DocMetadataService.update_document_metadata", ret)

    start_ts = timer()
    set_progress(task_id, prog=0.82, msg="[DOC Engine]:\nStart to index...")
    e = await insert_chunks(task_id, task["tenant_id"], task["kb_id"], chunks, partial(set_progress, task_id, 0, 100000000))
    if not e:
        ret = PipelineOperationLogService.create(document_id=doc_id, pipeline_id=dataflow_id, task_type=PipelineTaskType.PARSE, dsl=str(pipeline))
        get_recording_context().save_func_return_value("PipelineOperationLogService.create", ret)
        return

    time_cost = timer() - start_ts
    task_time_cost = timer() - task_start_ts
    try:
        ret = DocumentService.credit_task_chunks(task_id, doc_id, task_dataset_id, "chunking", len(chunks), embedding_token_consumption, task_time_cost)
    except Exception:
        logging.exception("increment_chunk_num failed for doc %s", doc_id)
        ret = None
    set_progress(task_id, prog=1.0, msg="Indexing done ({:.2f}s). Task done ({:.2f}s)".format(time_cost, task_time_cost))
    get_recording_context().save_func_return_value("DocumentService.increment_chunk_num", ret)
    logging.info("[Done], chunks({}), token({}), elapsed:{:.2f}".format(len(chunks), embedding_token_consumption, task_time_cost))
    get_recording_context().record("dataflow_chunks", chunks)
    ret = PipelineOperationLogService.create(document_id=doc_id, pipeline_id=dataflow_id, task_type=PipelineTaskType.PARSE, dsl=str(pipeline))
    get_recording_context().save_func_return_value("PipelineOperationLogService.create", ret)


RAPTOR_METHOD_SEARCH_LIMIT = 10000


async def get_raptor_chunk_field_map(doc_id: str, tenant_id: str, kb_id: str) -> dict:
    """Return stored RAPTOR marker fields for a document."""
    from common.doc_store.doc_store_base import OrderByExpr
    from rag.nlp import search as nlp_search

    async def search_fields(fields: list[str], condition: dict, order_by=None):
        """Search chunk fields in the current knowledge base."""
        res = await thread_pool_exec(settings.docStoreConn.search, fields, [], condition, [], order_by or OrderByExpr(), 0, RAPTOR_METHOD_SEARCH_LIMIT, nlp_search.index_name(tenant_id), [kb_id])
        return settings.docStoreConn.get_fields(res, fields)

    primary = await search_fields(["raptor_kwd", "extra"], {"doc_id": doc_id, "raptor_kwd": ["raptor"]})
    if collect_raptor_chunk_ids(primary):
        return primary

    try:
        return await search_fields(
            ["raptor_kwd", "extra"],
            {"doc_id": doc_id},
            OrderByExpr().desc("create_timestamp_flt"),
        )
    except Exception:
        logging.debug("RAPTOR fallback method lookup with extra field failed for doc %s", doc_id, exc_info=True)
        return primary


async def get_raptor_chunk_methods(doc_id: str, tenant_id: str, kb_id: str) -> set[str]:
    """Return the RAPTOR tree builders already stored for doc_id.

    Queries directly for raptor_kwd="raptor" rows so a non-RAPTOR leading
    chunk cannot produce a false-negative result. Legacy summary chunks that
    do not have method metadata are treated as the original RAPTOR builder.
    """
    try:
        field_map = await get_raptor_chunk_field_map(doc_id, tenant_id, kb_id)
        methods = collect_raptor_methods(field_map)
        if methods:
            logging.info(
                "Checkpoint hit: RAPTOR chunks for doc %s (tenant=%s kb=%s methods=%s) already exist",
                doc_id,
                tenant_id,
                kb_id,
                sorted(methods),
            )
        else:
            logging.info(
                "Checkpoint miss: no RAPTOR chunks for doc %s (tenant=%s kb=%s)",
                doc_id,
                tenant_id,
                kb_id,
            )
        return methods
    except Exception:
        logging.exception("Failed to check RAPTOR chunks for doc %s", doc_id)
        raise


async def has_raptor_chunks(doc_id: str, tenant_id: str, kb_id: str, tree_builder: str = RAPTOR_TREE_BUILDER) -> bool:
    """Return whether doc_id already has summaries for tree_builder."""
    methods = await get_raptor_chunk_methods(doc_id, tenant_id, kb_id)
    return tree_builder in methods


async def delete_raptor_chunks(doc_id: str, tenant_id: str, kb_id: str, keep_method: str | None = None):
    """Delete RAPTOR summaries for doc_id, optionally preserving one method."""
    if keep_method is None:
        logging.info(
            "delete_raptor_chunks: removing all RAPTOR summaries (doc=%s tenant=%s kb=%s)",
            doc_id,
            tenant_id,
            kb_id,
        )
        ret = await thread_pool_exec(
            settings.docStoreConn.delete,
            {"doc_id": doc_id, "raptor_kwd": ["raptor"]},
            nlp_search.index_name(tenant_id),
            kb_id,
        )
        get_recording_context().save_func_return_value("docStoreConn.delete", ret)
        return 0

    field_map = await get_raptor_chunk_field_map(doc_id, tenant_id, kb_id)
    chunk_ids = collect_raptor_chunk_ids(field_map, exclude_methods={keep_method})
    if not chunk_ids:
        logging.debug(
            "delete_raptor_chunks: no stale RAPTOR chunks to remove (doc=%s tenant=%s kb=%s keep=%s)",
            doc_id,
            tenant_id,
            kb_id,
            keep_method,
        )
        return 0

    logging.info(
        "delete_raptor_chunks: removing %d stale RAPTOR chunks (doc=%s tenant=%s kb=%s keep=%s)",
        len(chunk_ids),
        doc_id,
        tenant_id,
        kb_id,
        keep_method,
    )
    ret = await thread_pool_exec(
        settings.docStoreConn.delete,
        {"id": list(chunk_ids)},
        nlp_search.index_name(tenant_id),
        kb_id,
    )
    get_recording_context().save_func_return_value("docStoreConn.delete", ret)
    return len(chunk_ids)


def raptor_source_chunks(rows, vctr_nm: str, doc_id: str):
    """The legacy RAPTOR input ``(content, vector)`` from ``raptor_source_rows`` (the rule both
    executors share). Returns ``(chunks, missing_vector, without_text)``."""
    kept, missing_vector, without_text = raptor_source_rows(rows, vctr_nm, doc_id)
    return [(d["content_with_weight"], np.array(d[vctr_nm])) for d in kept], missing_vector, without_text


@timeout(3600)
async def run_raptor_for_kb(row, kb_parser_config, chat_mdl, embd_mdl, vector_size, callback=None, doc_ids=[]):
    """Generate RAPTOR summaries for selected documents in a knowledge base."""
    fake_doc_id = GRAPH_RAPTOR_FAKE_DOC_ID

    rag_tokenizer.tokenizer.set_language(row.get("language", "English"))

    raptor_config = kb_parser_config.get("raptor", {})
    raptor_ext_config = raptor_config.get("ext") or {}
    tree_builder = get_raptor_tree_builder(raptor_config)
    clustering_method = get_raptor_clustering_method(raptor_config)
    vctr_nm = "q_%d_vec" % vector_size

    res = []
    tk_count = 0
    cleanup_raptor_chunks = []
    max_errors = int(os.environ.get("RAPTOR_MAX_ERRORS", 3))
    doc_info_by_id = {}
    for doc_id in set(doc_ids):
        ok, source_doc = DocumentService.get_by_id(doc_id)
        if not ok or not source_doc:
            continue
        doc_info_by_id[doc_id] = {
            "name": getattr(source_doc, "name", ""),
            "type": getattr(source_doc, "type", ""),
            "parser_id": getattr(source_doc, "parser_id", ""),
            "parser_config": getattr(source_doc, "parser_config", {}) or {},
        }

    def schedule_raptor_cleanup(doc_id: str, keep_method: str | None = None):
        """Queue stale RAPTOR summaries for deletion after successful insert."""
        cleanup_plan = (doc_id, keep_method)
        if cleanup_plan not in cleanup_raptor_chunks:
            cleanup_raptor_chunks.append(cleanup_plan)

    def skip_raptor_doc(doc_id: str) -> bool:
        """Return whether RAPTOR should be skipped for this source document."""
        doc_info = doc_info_by_id.get(doc_id, {})
        file_type = doc_info.get("type") or row.get("type", "")
        parser_id = doc_info.get("parser_id") or row.get("parser_id", "")
        parser_config = doc_info.get("parser_config") or row.get("parser_config", {})
        if should_skip_raptor(file_type, parser_id, parser_config, raptor_config):
            skip_reason = get_skip_reason(file_type, parser_id, parser_config)
            doc_name = doc_info.get("name") or doc_id
            logging.info("Skipping Raptor for document %s: %s", doc_name, skip_reason)
            callback(msg=f"[RAPTOR] doc:{doc_id} skipped: {skip_reason}")
            return True
        return False

    async def generate(chunks, did):
        """Run RAPTOR and append generated summary chunks for one doc id."""
        nonlocal tk_count, res
        logging.info("RAPTOR: using tree_builder=%s clustering_method=%s for doc %s", tree_builder, clustering_method, did)
        from rag.advanced_rag.knowlege_compile.raptor import RecursiveAbstractiveProcessing4TreeOrganizedRetrieval as Raptor  # Lazy load, save around 8s

        raptor = Raptor(
            raptor_config.get("max_cluster", 64),
            chat_mdl,
            embd_mdl,
            raptor_config["prompt"],
            raptor_config["max_token"],
            raptor_config.get("clustering_threshold", raptor_config.get("threshold", 0.1)),
            max_errors=max_errors,
            tree_builder=tree_builder,
            clustering_method=clustering_method,
            psi_exact_max_leaves=raptor_ext_config.get("psi_exact_max_leaves", 4096),
            psi_bucket_size=raptor_ext_config.get("psi_bucket_size", 1024),
        )
        original_length = len(chunks)
        chunks, layers = await raptor(chunks, kb_parser_config["raptor"]["random_seed"], callback, row["id"])
        effective_doc_name = row["name"] if did == fake_doc_id else doc_info_by_id.get(did, {}).get("name") or row["name"]
        doc = {
            "doc_id": did,
            "kb_id": [str(row["kb_id"])],
            "docnm_kwd": effective_doc_name,
            "title_tks": rag_tokenizer.tokenize(effective_doc_name),
            "raptor_kwd": "raptor",
            "extra": {"raptor_method": tree_builder},
        }
        if row["pagerank"]:
            doc[PAGERANK_FLD] = int(row["pagerank"])

        # Build index→layer mapping from RAPTOR layer boundaries.
        # layers is [(start, end), ...] where layer 0 is the original chunks
        # and layer 1+ are summary layers. We skip layer 0 (original chunks).
        chunk_layer = {}
        for layer_idx, (layer_start, layer_end) in enumerate(layers):
            if layer_idx == 0:
                continue  # layer 0 = original input chunks, not summaries
            for ci in range(layer_start, layer_end):
                chunk_layer[ci] = layer_idx

        for idx, (content, vctr) in enumerate(chunks[original_length:], start=original_length):
            d = copy.deepcopy(doc)
            d["id"] = make_raptor_summary_chunk_id(content, did)
            d["create_time"] = str(datetime.now()).replace("T", " ")[:19]
            d["create_timestamp_flt"] = datetime.now().timestamp()
            d[vctr_nm] = vctr.tolist()
            d["content_with_weight"] = content
            d["content_ltks"] = rag_tokenizer.tokenize(content)
            d["content_sm_ltks"] = rag_tokenizer.fine_grained_tokenize(d["content_ltks"])
            d["raptor_layer_int"] = chunk_layer.get(idx, 1)
            res.append(d)
            tk_count += num_tokens_from_string(content)

    if get_raptor_scope(raptor_config) == "file":
        dataset_methods = await get_raptor_chunk_methods(fake_doc_id, row["tenant_id"], row["kb_id"])
        remove_dataset_summaries = bool(dataset_methods)
        has_file_level_target = False
        if dataset_methods:
            callback(msg="[RAPTOR] will remove dataset-level summaries after file-level summaries are available.")

        for x, doc_id in enumerate(doc_ids):
            if skip_raptor_doc(doc_id):
                callback(prog=(x + 1.0) / len(doc_ids))
                continue
            # CHECKPOINT: skip docs that already have RAPTOR chunks in the doc store
            existing_methods = await get_raptor_chunk_methods(doc_id, row["tenant_id"], row["kb_id"])
            if tree_builder in existing_methods:
                has_file_level_target = True
                if existing_methods != {tree_builder}:
                    schedule_raptor_cleanup(doc_id, tree_builder)
                    callback(msg=f"[RAPTOR] doc:{doc_id} will remove old RAPTOR summaries after insert.")
                callback(msg=f"[RAPTOR] doc:{doc_id} already has {tree_builder} RAPTOR chunks, skipping.")
                callback(prog=(x + 1.0) / len(doc_ids))
                continue
            if existing_methods:
                callback(msg=f"[RAPTOR] doc:{doc_id} will migrate RAPTOR summaries to {tree_builder} after insert.")

            chunks, skipped_chunks, without_text = raptor_source_chunks(
                settings.retriever.chunk_list(doc_id, row["tenant_id"], [str(row["kb_id"])], fields=RAPTOR_SOURCE_FIELDS + [vctr_nm], sort_by_position=True,
                                              exclude_fields=RAPTOR_LEAF_EXCLUDED_FIELDS, available_only=True, retrieve_all=True),
                vctr_nm, doc_id)

            if without_text > 0:
                callback(msg=f"[RAPTOR] {without_text} chunks without evidence text carry no vectors in doc {doc_id}; not summarized.")
            if skipped_chunks > 0:
                callback(msg=f"[WARN] Skipped {skipped_chunks} chunks without vector field '{vctr_nm}' for doc {doc_id}. Consider re-parsing the document with the current embedding model.")

            if not chunks:
                logging.warning(f"RAPTOR: No valid chunks with vectors found for doc {doc_id}")
                callback(msg=f"[WARN] No valid chunks with vectors found for doc {doc_id}, skipping")
                continue

            before_generate = len(res)
            await generate(chunks, doc_id)
            if len(res) > before_generate:
                has_file_level_target = True
                if existing_methods:
                    schedule_raptor_cleanup(doc_id, tree_builder)
            callback(prog=(x + 1.0) / len(doc_ids))

        if remove_dataset_summaries:
            if has_file_level_target:
                schedule_raptor_cleanup(fake_doc_id)
            else:
                callback(msg="[RAPTOR] kept dataset-level summaries because no file-level summaries were built.")
    else:
        migrated_file_docs = 0
        file_cleanup_doc_ids = []
        skipped_doc_ids = set()
        for doc_id in set(doc_ids):
            if skip_raptor_doc(doc_id):
                skipped_doc_ids.add(doc_id)
                continue
            existing_methods = await get_raptor_chunk_methods(doc_id, row["tenant_id"], row["kb_id"])
            if existing_methods:
                file_cleanup_doc_ids.append(doc_id)
                migrated_file_docs += 1
        if migrated_file_docs:
            callback(msg=f"[RAPTOR] will remove file-level summaries for {migrated_file_docs} docs after dataset-level build succeeds.")

        existing_methods = await get_raptor_chunk_methods(fake_doc_id, row["tenant_id"], row["kb_id"])
        if tree_builder in existing_methods:
            if existing_methods != {tree_builder}:
                schedule_raptor_cleanup(fake_doc_id, tree_builder)
                callback(msg="[RAPTOR] will remove old dataset-level RAPTOR summaries after insert.")
            for doc_id in file_cleanup_doc_ids:
                schedule_raptor_cleanup(doc_id)
            callback(msg=f"[RAPTOR] dataset-level {tree_builder} summaries already exist, skipping.")
            return res, tk_count, cleanup_raptor_chunks
        migrate_dataset_summaries = bool(existing_methods)
        if migrate_dataset_summaries:
            callback(msg=f"[RAPTOR] will migrate dataset-level RAPTOR summaries to {tree_builder} after insert.")

        chunks = []
        skipped_chunks = 0
        without_text = 0
        for doc_id in doc_ids:
            if doc_id in skipped_doc_ids:
                continue
            doc_chunks, doc_skipped, doc_without_text = raptor_source_chunks(
                settings.retriever.chunk_list(doc_id, row["tenant_id"], [str(row["kb_id"])], fields=RAPTOR_SOURCE_FIELDS + [vctr_nm], sort_by_position=True,
                                              exclude_fields=RAPTOR_LEAF_EXCLUDED_FIELDS, available_only=True, retrieve_all=True),
                vctr_nm, doc_id)
            chunks.extend(doc_chunks)
            skipped_chunks += doc_skipped
            without_text += doc_without_text

        if without_text > 0:
            callback(msg=f"[RAPTOR] {without_text} chunks without evidence text carry no vectors; not summarized.")
        if skipped_chunks > 0:
            callback(msg=f"[WARN] Skipped {skipped_chunks} chunks without vector field '{vctr_nm}'. Consider re-parsing documents with the current embedding model.")

        if not chunks:
            if skipped_doc_ids and len(skipped_doc_ids) == len(set(doc_ids)):
                callback(msg="[RAPTOR] all documents were skipped by RAPTOR auto-disable rules.")
                return res, tk_count, cleanup_raptor_chunks
            logging.error(f"RAPTOR: No valid chunks with vectors found in any document for kb {row['kb_id']}")
            callback(msg=f"[ERROR] No valid chunks with vectors found. Please ensure documents are parsed with the current embedding model (vector size: {vector_size}).")
            return res, tk_count, cleanup_raptor_chunks

        before_generate = len(res)
        await generate(chunks, fake_doc_id)
        if len(res) > before_generate:
            for doc_id in file_cleanup_doc_ids:
                schedule_raptor_cleanup(doc_id)
            if migrate_dataset_summaries:
                schedule_raptor_cleanup(fake_doc_id, tree_builder)

    return res, tk_count, cleanup_raptor_chunks


async def delete_image(kb_id, chunk_id):
    try:
        async with minio_limiter:
            settings.STORAGE_IMPL.delete(kb_id, chunk_id)
    except Exception:
        logging.exception(f"Deleting image of chunk {chunk_id} got exception")
        raise


@timed_with_recording
async def insert_chunks(task_id, task_tenant_id, task_dataset_id, chunks, progress_callback, append_task_chunk_ids=False):
    """
    Insert chunks into document store (Elasticsearch OR Infinity).

    Args:
        task_id: Task identifier
        task_tenant_id: Tenant ID
        task_dataset_id: Dataset/knowledge base ID
        chunks: List of chunk dictionaries to insert
        progress_callback: Callback function for progress updates
        append_task_chunk_ids: Add to the task's recorded chunk ids instead of
            replacing them (TOC written after the main chunks; invariant 170).
    """
    from rag.svr.task_executor_refactor.chunk_service import ChunkService, apply_source_chunks_document_availability

    apply_source_chunks_document_availability(chunks)
    recorded_ids = []
    if append_task_chunk_ids:
        ok, recorded_task = TaskService.get_by_id(task_id)
        recorded_ids = (recorded_task.chunk_ids or "").split() if ok and recorded_task else []

    # Invariant 227: the one parent builder (vector from the embed sites, marker, transient key popped).
    mothers = ChunkService._create_mother_chunks(chunks)

    for b in range(0, len(mothers), settings.DOC_BULK_SIZE):
        ret = await thread_pool_exec(
            settings.docStoreConn.insert,
            mothers[b : b + settings.DOC_BULK_SIZE],
            search.index_name(task_tenant_id),
            task_dataset_id,
        )
        get_recording_context().save_func_return_value("docStoreConn.insert", ret)
        task_canceled = has_canceled(task_id)
        if task_canceled:
            progress_callback(-1, msg="Task has been canceled.")
            return False
        # RC-11 (invariant 198): a parent chunk the store refuses fails the task like a
        # refused main chunk; it is never a silently dropped row.
        if ret:
            doc_engine = getattr(settings, "DOC_ENGINE", "") or "doc engine"
            error_message = f"Insert parent chunk error: {ret}, please check log file and {doc_engine} status!"
            progress_callback(-1, msg=error_message)
            raise Exception(error_message)

    for b in range(0, len(chunks), settings.DOC_BULK_SIZE):
        doc_store_result = await thread_pool_exec(
            settings.docStoreConn.insert,
            chunks[b : b + settings.DOC_BULK_SIZE],
            search.index_name(task_tenant_id),
            task_dataset_id,
        )
        get_recording_context().save_func_return_value("docStoreConn.insert", doc_store_result)
        task_canceled = has_canceled(task_id)
        if task_canceled:
            # Roll back partial RAPTOR summary inserts so the next run is not
            # mistaken for a completed checkpoint by get_raptor_chunk_methods.
            raptor_ids_to_rollback = [c["id"] for c in chunks[: b + settings.DOC_BULK_SIZE] if c.get("raptor_kwd") == "raptor"]
            if raptor_ids_to_rollback:
                try:
                    ret = await thread_pool_exec(
                        settings.docStoreConn.delete,
                        {"id": raptor_ids_to_rollback},
                        search.index_name(task_tenant_id),
                        task_dataset_id,
                    )
                    get_recording_context().save_func_return_value("docStoreConn.delete", ret)
                    logging.info(
                        "insert_chunks: rolled back %d partial RAPTOR chunks after cancellation (task=%s)",
                        len(raptor_ids_to_rollback),
                        task_id,
                    )
                except Exception:
                    logging.exception(
                        "insert_chunks: failed to roll back partial RAPTOR chunks after cancellation (task=%s)",
                        task_id,
                    )
            progress_callback(-1, msg="Task has been canceled.")
            return False
        if b % 128 == 0:
            progress_callback(prog=0.8 + 0.1 * (b + 1) / len(chunks), msg="")
        if doc_store_result:
            doc_engine = getattr(settings, "DOC_ENGINE", "") or "doc engine"
            error_message = f"Insert chunk error: {doc_store_result}, please check log file and {doc_engine} status!"
            progress_callback(-1, msg=error_message)
            raise Exception(error_message)
        chunk_ids = [chunk["id"] for chunk in chunks[: b + settings.DOC_BULK_SIZE]]
        chunk_ids_str = " ".join(dict.fromkeys([*recorded_ids, *chunk_ids]))
        try:
            TaskService.update_chunk_ids(task_id, chunk_ids_str)
            get_recording_context().save_func_return_value("TaskService.update_chunk_ids", None)
        except DoesNotExist:
            logging.warning(f"do_handle_task update_chunk_ids failed since task {task_id} is unknown.")
            doc_store_result = await thread_pool_exec(
                settings.docStoreConn.delete,
                {"id": chunk_ids},
                search.index_name(task_tenant_id),
                task_dataset_id,
            )
            get_recording_context().save_func_return_value("docStoreConn.delete", doc_store_result)
            tasks = []
            for chunk_id in chunk_ids:
                tasks.append(asyncio.create_task(delete_image(task_dataset_id, chunk_id)))
            try:
                await asyncio.gather(*tasks, return_exceptions=False)
            except Exception as e:
                logging.error(f"delete_image failed: {e}")
                for t in tasks:
                    t.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                raise
            progress_callback(-1, msg=f"Chunk updates failed since task {task_id} is unknown.")
            return False
    return True


async def _enable_on_locked_config_recorded(kb_id, section, flag, defaults):
    """RC-346: the legacy RAPTOR/GraphRAG task start. ``KnowledgebaseService.enable_parser_config_section`` off the
    event loop; returns ``(ok, config)`` with the row-locked config the run continues with. The written row count is
    recorded under ``KnowledgebaseService.update_by_id`` as before, except when the locked row already had the section
    enabled (no write, so no record, as when the unlocked read saw it enabled)."""
    rows, config = await thread_pool_exec(KnowledgebaseService.enable_parser_config_section, kb_id, section, flag, defaults)
    if config is None or rows:
        get_recording_context().save_func_return_value("KnowledgebaseService.update_by_id", rows)
    return config is not None, config


@timeout(60 * 60 * 3, 1)
async def do_handle_task(task):
    try:
        get_recording_context()
    except RuntimeError:
        set_recording_context(NullRecordingContext())

    task_type = task.get("task_type", "")

    if task_type == "memory":
        result = await handle_save_to_memory_task(task)
        get_recording_context().save_func_return_value("handle_save_to_memory_task", result)
        return

    if task_type == "dataflow" and task.get("doc_id", "") == CANVAS_DEBUG_DOC_ID:
        await run_dataflow(task)
        return

    task_id = task["id"]
    task_from_page = task["from_page"]
    task_to_page = task["to_page"]
    task_tenant_id = task["tenant_id"]
    task_embedding_id = task["embd_id"]
    task_language = task.get("language") or "Chinese"
    if not task.get("language"):
        logging.warning("Task %s has no language set, falling back to Chinese", task_id)
    rag_tokenizer.tokenizer.set_language(task_language)
    doc_task_llm_id = task["parser_config"].get("llm_id") or task["llm_id"]
    kb_task_llm_id = task["kb_parser_config"].get("llm_id") or task["llm_id"]
    task["llm_id"] = kb_task_llm_id
    task_dataset_id = task["kb_id"]
    task_doc_id = task["doc_id"]
    task_document_name = task["name"]
    task_parser_config = task["parser_config"]
    task_start_ts = timer()
    original_binary = None
    toc_thread = None
    raptor_cleanup_chunks = []

    # prepare the progress callback function
    progress_callback = partial(set_progress, task_id, task_from_page, task_to_page)

    task_canceled = has_canceled(task_id)
    if task_canceled:
        progress_callback(-1, msg="Task has been canceled.")
        return

    try:
        # bind embedding model
        if task_embedding_id:
            embd_model_config = resolve_model_config(task_tenant_id, LLMType.EMBEDDING, task_embedding_id)
        else:
            embd_model_config = get_tenant_default_model_by_type(task_tenant_id, LLMType.EMBEDDING)
        embedding_model = LLMBundle(task_tenant_id, embd_model_config, lang=task_language)
        vts, _ = embedding_model.encode(["ok"])
        vector_size = len(vts[0])
    except Exception as e:
        error_message = f"Fail to bind embedding model: {str(e)}"
        progress_callback(-1, msg=error_message)
        logging.exception(error_message)
        raise

    init_kb(task, vector_size)

    if task_type[: len("dataflow")] == "dataflow":
        await run_dataflow(task)
        return

    if task_type == "raptor":
        ok, kb = KnowledgebaseService.get_by_id(task_dataset_id)
        if not ok:
            progress_callback(prog=-1.0, msg="Cannot found valid dataset for RAPTOR task")
            return

        kb_parser_config = kb.parser_config
        if not kb_parser_config.get("raptor", {}).get("use_raptor", False):
            raptor_defaults = (
                {
                    "raptor": {
                        "use_raptor": True,
                        "prompt": "Summarize the paragraphs below without inventing facts or changing numbers.\nOutput exactly two parts in the same language as the source:\n1. First line: a concise title only.\n2. Following lines: a concise summary of the content.\nDo not output labels, Markdown headings, bullet points, or any other commentary.\n\nParagraphs:\n{cluster_content}",
                        "max_token": 256,
                        "clustering_threshold": 0.1,
                        "clustering_ratio": 0.5,
                        "max_cluster": 64,
                        "random_seed": 0,
                        "scope": "file",
                    },
                }
            )
            # RC-346: enabled on the row-locked current config; the run continues with that config.
            update_result, kb_parser_config = await _enable_on_locked_config_recorded(kb.id, "raptor", "use_raptor", raptor_defaults)
            if not update_result:
                progress_callback(prog=-1.0, msg="Internal error: Invalid RAPTOR configuration")
                return

        # bind LLM for raptor
        chat_model = _text_generation_llm_bundle(task_tenant_id, kb_task_llm_id, task_language)
        # run RAPTOR
        async with kg_limiter:
            chunks, token_count, raptor_cleanup_chunks = await run_raptor_for_kb(
                row=task,
                kb_parser_config=kb_parser_config,
                chat_mdl=chat_model,
                embd_mdl=embedding_model,
                vector_size=vector_size,
                callback=progress_callback,
                doc_ids=task.get("doc_ids", []),
            )
        get_recording_context().record("raptor_chunks", chunks)
        get_recording_context().record("raptor_token_count", token_count)
        if fake_doc_ids := task.get("doc_ids", []):
            task_doc_id = fake_doc_ids[0]  # use the first document ID to represent this task for logging purposes
    # Either using graphrag or Standard chunking methods
    elif task_type == "graphrag":
        ok, kb = KnowledgebaseService.get_by_id(task_dataset_id)
        if not ok:
            progress_callback(prog=-1.0, msg="Cannot found valid dataset for GraphRAG task")
            return

        kb_parser_config = kb.parser_config
        if not kb_parser_config.get("graphrag", {}).get("use_graphrag", False):
            graphrag_defaults = (
                {
                    "graphrag": {
                        "use_graphrag": True,
                        "entity_types": [
                            "organization",
                            "person",
                            "geo",
                            "event",
                            "category",
                        ],
                        "method": "light",
                        "batch_chunk_token_size": 4096,
                        "retry_attempts": 2,
                        "retry_backoff_seconds": 2.0,
                        "retry_backoff_max_seconds": 60.0,
                        "build_subgraph_timeout_per_chunk_seconds": 300,
                        "build_subgraph_min_timeout_seconds": 600,
                        "merge_timeout_seconds": 180,
                        "resolution_timeout_seconds": 1800,
                        "community_timeout_seconds": 1800,
                        "lock_acquire_timeout_seconds": 600,
                    }
                }
            )
            # RC-346: enabled on the row-locked current config; the run continues with that config.
            update_result, kb_parser_config = await _enable_on_locked_config_recorded(kb.id, "graphrag", "use_graphrag", graphrag_defaults)
            if not update_result:
                progress_callback(prog=-1.0, msg="Internal error: Invalid GraphRAG configuration")
                return

        graphrag_conf = kb_parser_config.get("graphrag", {})
        start_ts = timer()
        chat_model = _text_generation_llm_bundle(task_tenant_id, kb_task_llm_id, task_language)
        with_resolution = graphrag_conf.get("resolution", False)
        with_community = graphrag_conf.get("community", False)
        async with kg_limiter:
            # await run_graphrag(task, task_language, with_resolution, with_community, chat_model, embedding_model, progress_callback)
            from rag.graphrag.general.index import run_graphrag_for_kb  # Lazy load, save around 2s

            result = await run_graphrag_for_kb(
                row=task,
                doc_ids=task.get("doc_ids", []),
                language=task_language,
                kb_parser_config=kb_parser_config,
                chat_model=chat_model,
                embedding_model=embedding_model,
                callback=progress_callback,
                with_resolution=with_resolution,
                with_community=with_community,
            )
            logging.info(f"GraphRAG task result for task {task}:\n{result}")
        get_recording_context().record("graphrag_result", result)
        progress_callback(prog=1.0, msg="Knowledge Graph done ({:.2f}s)".format(timer() - start_ts))
        return
    elif task_type == "mindmap":
        progress_callback(1, "place holder")
        pass
        return
    elif task_type in {"wiki", "artifact"}:
        progress_callback(-1, "Wiki generation requires the refactored task executor (TE_RUN_MODE=0).")
        return
    elif task_type == "skill":
        progress_callback(-1, "Skill generation requires the refactored task executor (TE_RUN_MODE=0).")
        return
    elif task_type == ARTIFACT_ENRICHMENT_TASK_TYPE:
        progress_callback(-1, "Artifact enrichment requires the refactored task executor (TE_RUN_MODE=0).")
        return
    else:
        # Standard chunking methods
        task["llm_id"] = doc_task_llm_id

        def on_chunking_start(wait_time):
            nonlocal task_start_ts
            task_start_ts += wait_time

        start_ts = timer()
        chunks, original_binary = await build_chunks(task, progress_callback)
        get_recording_context().record("chunks", chunks)
        # Record chunk_ids_count for comparison
        chunk_ids = [c.get("id") for c in chunks if isinstance(c, dict) and "id" in c]
        get_recording_context().record("chunk_ids_count", len(chunk_ids))
        logging.info("Build document {}: {:.2f}s".format(task_document_name, timer() - start_ts))
        if not chunks:
            progress_callback(1.0, msg=f"No chunk built from {task_document_name}")
            return
        progress_callback(msg="Generate {} chunks".format(len(chunks)))
        start_ts = timer()
        try:
            token_count, vector_size = await embedding(chunks, embedding_model, task_parser_config, progress_callback)
        except TaskCanceledException:
            raise
        except Exception as e:
            error_message = "Generate embedding error:{}".format(str(e))
            progress_callback(-1, error_message)
            logging.exception(error_message)
            token_count = 0
            raise
        get_recording_context().record("token_count", token_count)
        get_recording_context().record("vector_size", vector_size)
        progress_message = "Embedding chunks ({:.2f}s)".format(timer() - start_ts)
        logging.info(progress_message)
        progress_callback(msg=progress_message)

        if task["parser_id"].lower() == "naive" and task["parser_config"].get("toc_extraction", False):
            # Fork (F-T-2): a snapshot taken here; the shared row dicts change while the TOC is built.
            toc_thread = asyncio.create_task(asyncio.to_thread(build_TOC, task, [dict(c) for c in chunks], progress_callback))

    chunk_count = len(set([chunk["id"] for chunk in chunks]))
    start_ts = timer()
    vision_enabled = is_vision_enabled(_effective_vision_parser_config(task))
    vision_required = vision_sidecar_required(task)
    if vision_enabled and not vision_required:
        msg = _vision_sidecar_unsupported_message(task)
        logging.info(msg)
        progress_callback(msg=msg)

    async def _maybe_insert_chunks(_chunks, append_task_chunk_ids=False):
        if has_canceled(task_id):
            progress_callback(-1, msg="Task has been canceled.")
            return False
        insert_result = await insert_chunks(task_id, task_tenant_id, task_dataset_id, _chunks, progress_callback, append_task_chunk_ids)
        return bool(insert_result)

    inserted_text_chunks = False
    try:
        if not await _maybe_insert_chunks(chunks):
            get_recording_context().record("insertion_result", "failed")
            return
        get_recording_context().record("insertion_result", "success")
        inserted_text_chunks = True
        if has_canceled(task_id):
            progress_callback(-1, msg="Task has been canceled.")
            return

        if raptor_cleanup_chunks:
            cleaned_chunks = 0
            for cleanup_doc_id, keep_method in raptor_cleanup_chunks:
                ret = await delete_raptor_chunks(
                    cleanup_doc_id,
                    task_tenant_id,
                    task_dataset_id,
                    keep_method=keep_method,
                )
                cleaned_chunks += ret
                get_recording_context().save_func_return_value("delete_raptor_chunks", ret)

            if cleaned_chunks:
                progress_callback(msg=f"Cleaned up {cleaned_chunks} stale RAPTOR chunks.")

        if vision_required:
            await run_vision_sidecar(
                task,
                original_binary,
                chunks,
                progress_callback,
                task_tenant_id=task_tenant_id,
                task_dataset_id=task_dataset_id,
                task_doc_id=task_doc_id,
                inserted_text_chunks=inserted_text_chunks,
            )

        logging.info(
            "Indexing doc({}), page({}-{}), chunks({}), elapsed: {:.2f}".format(
                task_document_name, task_from_page, task_to_page, len(chunks), timer() - start_ts
            )
        )

        ret = DocumentService.credit_task_chunks(task_id, task_doc_id, task_dataset_id, "chunking", chunk_count, token_count)
        get_recording_context().save_func_return_value("DocumentService.increment_chunk_num", ret)

        # Table parser: push metadata/both column values to document-level metadata for UI / chat filters
        if task.get("parser_id", "").lower() == "table":
            eff_pc = merge_table_parser_config_from_kb(task)
            logging.debug(f"[TABLE_META_DEBUG] table post-index: table_column_mode={eff_pc.get('table_column_mode')!r}")
            try:
                agg = aggregate_table_doc_metadata(chunks, task)
                logging.debug(f"[TABLE_META_DEBUG] aggregated metadata: {agg}")
                strip_keys = table_parser_strip_doc_metadata_keys(eff_pc)
                try:
                    # Locked across read AND write: this one also STRIPS keys, so
                    # an interleaved writer's values would be dropped outright.
                    with DocMetadataService.document_metadata_lock(task_doc_id):
                        existing = DocMetadataService.get_document_metadata(task_doc_id)
                        existing = existing if isinstance(existing, dict) else {}
                        preserved = {k: v for k, v in existing.items() if k not in strip_keys}
                        merged = update_metadata_to(dict(preserved), agg)
                        logging.debug(
                            f"[TABLE_META_DEBUG] calling update_document_metadata for doc_id={task_doc_id}, "
                            f"meta_fields keys={list(merged.keys())}, "
                            f"table_strip_key_count={len(strip_keys)}, agg_keys={list(agg.keys())}"
                        )
                        ret = DocMetadataService.update_document_metadata(task_doc_id, merged)
                    get_recording_context().save_func_return_value("DocMetadataService.update_document_metadata", ret)
                    if ret is False:
                        logging.error("[TABLE_META] update_document_metadata returned false for doc_id=%s", task_doc_id)
                    else:
                        logging.debug("[TABLE_META_DEBUG] update_document_metadata succeeded")
                except Exception as ue:
                    logging.error(
                        "update_document_metadata failed (table parser, doc_id=%s): %s",
                        task_doc_id,
                        ue,
                        exc_info=True,
                    )
            except Exception as e:
                logging.exception(
                    "Table parser document metadata aggregation failed (doc_id=%s): %s",
                    task_doc_id,
                    e,
                )

        progress_callback(msg="Indexing done ({:.2f}s).".format(timer() - start_ts))

        if toc_thread:
            d = await toc_thread
            if d:
                get_recording_context().record("toc_chunk", [d])
                if not await _maybe_insert_chunks([d], append_task_chunk_ids=True):
                    get_recording_context().record("toc_inserted", False)
                    return
                get_recording_context().record("toc_inserted", True)
                ret = DocumentService.credit_task_chunks(task_id, task_doc_id, task_dataset_id, "toc", 1, 0)
                get_recording_context().save_func_return_value("DocumentService.increment_chunk_num", ret)

        if has_canceled(task_id):
            progress_callback(-1, msg="Task has been canceled.")
            return

        task_time_cost = timer() - task_start_ts
        get_recording_context().record("task_status", "completed")
        progress_callback(prog=1.0, msg="Task done ({:.2f}s)".format(task_time_cost))
        logging.info("Chunk doc({}), page({}-{}), chunks({}), token({}), elapsed:{:.2f}".format(task_document_name, task_from_page, task_to_page, len(chunks), token_count, task_time_cost))

    finally:
        if toc_thread is not None and not toc_thread.done():
            toc_thread.cancel()
        # Comprehensive cleanup contract: if text chunks were committed but
        # the task got cancelled at ANY point (including the early-return
        # paths between insert and vision indexing, between vision and TOC,
        # or before the final completion check), remove ALL artifacts so
        # the document can be re-ingested cleanly.
        #
        # The inner exception handlers in the vision-indexing block already
        # call cleanup_partial_document_index on exception or cancellation
        # during vision indexing. This finally catches the earlier
        # has_canceled() early-returns (after chunk insertion and after
        # RAPTOR cleanup) that bypass those handlers.
        #
        # cleanup_partial_document_index handles all three (chunk images,
        # text chunks, vision sidecar) and is idempotent — safe to call
        # even if an inner handler already cleaned up.
        if inserted_text_chunks and has_canceled(task_id):
            try:
                await cleanup_partial_document_index(
                    task_tenant_id,
                    task_dataset_id,
                    task_doc_id,
                    vision_generation=task_vision_generation(task),
                )
            except Exception as e:
                logging.exception(
                    f"Cancellation cleanup failed for doc({task_doc_id}) "
                    f"task({task_id}): {e}"
                )


async def handle_task() -> bool:
    """Pull one task off the queue and process it.

    Returns True if a real task was processed (success or failure), False if the
    queue was empty and the call was an idle poll, so callers can tell work apart
    from idling and e.g. avoid advancing the recycle counter during quiet periods.
    """
    global DONE_TASKS, FAILED_TASKS
    redis_msg, task = await collect()
    if not task:
        await asyncio.sleep(5)
        return False

    logging.info(f"handle_task begin for task {json.dumps(_redact_task_user(task))}")

    task_type = task["task_type"]
    pipeline_task_type = TASK_TYPE_TO_PIPELINE_TASK_TYPE.get(task_type, PipelineTaskType.PARSE) or PipelineTaskType.PARSE
    task_id = task["id"]
    ctx_token = set_llm_request_context(user_id=normalize_llm_user_id(task.get("user_id")))
    # Invariant 307 (RC-442): the task's cancel flag is renewed while it is held. The hold spans the whole
    # try/except/finally, so it is released even when the finally raises or the task is cancelled.
    with CANCEL_FLAG_KEEPER.holding(task_id):
        try:
            CURRENT_TASKS[task["id"]] = _redact_task_user(copy.deepcopy(task))
            run_mode = os.environ.get("TE_RUN_MODE", "0")
            logging.info(f"TE_RUN_MODE is {run_mode}")

            # Check if dry-run comparison is enabled via environment variable
            if run_mode == "1":  # dry run mode - compare
                set_recording_context(RecordingContext())
                await do_handle_task(task)  # original execution
                # dry run mode
                logging.info(f"-----dry run task:{task_id}, {task.get('name', '')}, doc id:{task.get('doc_id', '')}")
                await TaskManager.dry_run_task(task, get_recording_context(), chat_limiter, minio_limiter, chunk_limiter, embed_limiter, kg_limiter, set_progress, has_canceled)
            elif run_mode == "0":  # use refactor-ed version
                # switch to refactor-ed version
                logging.info(f"-----run refactor-ed task executor:{task_id}, {task.get('name', '')}, doc id:{task.get('doc_id', '')}")
                set_recording_context(NullRecordingContext())
                await TaskManager.run_refactored_task(task, chat_limiter, minio_limiter, chunk_limiter, embed_limiter, kg_limiter, set_progress, has_canceled)
            else:  # original version
                logging.info(f"-----run original task executor:{task_id}, {task.get('name', '')}, doc id:{task.get('doc_id', '')}")
                set_recording_context(NullRecordingContext())
                await do_handle_task(task)

            DONE_TASKS += 1
            CURRENT_TASKS.pop(task_id, None)
            logging.info(f"handle_task done for task {json.dumps(_redact_task_user(task))}")
        except TaskCanceledException as e:
            DONE_TASKS += 1
            CURRENT_TASKS.pop(task_id, None)
            logging.info(f"handle_task canceled for task {task_id}: {getattr(e, 'msg', str(e))}")
            # RC-41: a cancel raised directly (embedding, vision insert, GraphRAG stages) skips set_progress, so the
            # row kept its last progress and the document could never settle or be re-parsed. Settle it only while
            # it is non-terminal; a cancel that went through set_progress is already -1 and this is a no-op. Wrapped
            # so a DB error cannot skip the ack below.
            try:
                rows = TaskService.settle_stalled_task(
                    task_id, datetime.now().strftime("%H:%M:%S") + " Task has been canceled. [Canceled]", append=True)
                if rows:
                    logging.info(f"handle_task canceled: settled task {task_id} to -1")
            except Exception:
                logging.exception(f"handle_task canceled: could not settle task {task_id}")
        except Exception as e:
            FAILED_TASKS += 1
            CURRENT_TASKS.pop(task_id, None)
            try:
                err_msg = str(e)
                while isinstance(e, exceptiongroup.ExceptionGroup):
                    e = e.exceptions[0]
                    err_msg += " -- " + str(e)
                set_progress(task_id, prog=-1, msg=f"[Exception]: {err_msg}")
            except Exception as e:
                logging.exception(f"[Exception]: {str(e)}")
                pass
            logging.exception(f"handle_task got exception for task {json.dumps(_redact_task_user(task))}")
        finally:
            reset_llm_request_context(ctx_token)
            if not task.get("dataflow_id", ""):
                referred_document_id = None
                if task_type in KB_LEVEL_FAN_OUT_TASK_TYPES:
                    # KB-level fan-out tasks store the participating doc list in
                    # task["doc_ids"]; the first entry is used as a referent so
                    # the pipeline operation log has something to anchor to.
                    referred_document_id = (task.get("doc_ids") or [None])[0]
                # A structure merge also names its KB: the log re-anchors when that document is gone (invariant 230).
                log_kb_id = task.get("kb_id") if task_type in STRUCTURE_MERGE_TASK_TYPES else None
                ret = PipelineOperationLogService.record_pipeline_operation(
                    document_id=task["doc_id"], pipeline_id="", task_type=pipeline_task_type, task_id=task_id, referred_document_id=referred_document_id, kb_id=log_kb_id
                )
                get_recording_context().save_func_return_value("PipelineOperationLogService.record_pipeline_operation", ret)

    redis_msg.ack()
    return True


async def get_server_ip() -> str:
    # get ip by udp
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except Exception as e:
        logging.error(str(e))
        return "Unknown"


def _heartbeat_queue_name():
    return settings.get_svr_queue_name(0, TASK_TYPE)


# Fail-fast orphan-task reaper (invariant 149). A worker that dies mid-task leaves its stream message
# unacked in its PEL and its task row frozen at 0<=p<1; the document then never settles (a doc is not
# "finished" while any task reads 0<=p<1) and reparse deadlocks ("...unsettled prior parse..."). The
# startup get_unacked_iterator only reclaims the CURRENT consumer's PEL, so a consumer whose NAME
# changed (container recreate / k8s rollout) or that never returns is orphaned. When the cleaner finds
# a dead consumer, settle its stuck task rows to -1 so _sync_progress FAILs + purges the doc. We do
# NOT requeue: requeuing the message was the upstream #8358 duplicate-task bug (it re-adds the same
# task id and the chunk path has no per-task idempotency). Failing (never re-adding) means even a
# consumer mis-judged dead cannot cause duplicate processing — worst case is a wrongly-failed doc the
# operator reparses, strictly safer than duplicate chunks.
ORPHAN_REAP_MIN_IDLE_MS = int(os.environ.get("ORPHAN_REAP_MIN_IDLE_MS", str(max(2 * WORKER_HEARTBEAT_TIMEOUT, 240) * 1000)))


def _as_str(value):
    return value.decode() if isinstance(value, (bytes, bytearray)) else value


def _consumer_is_dead(consumer_name, now_ts):
    """True iff the consumer has no heartbeat or its last heartbeat is older than the timeout. On any
    read error, return False (never reap when liveness is unknown) — and log it, so a persistent
    heartbeat-read failure that silently disables reaping is visible."""
    try:
        last = REDIS_CONN.REDIS.zrevrange(consumer_name, 0, 0, withscores=True)
    except Exception as e:
        logging.warning("orphan reaper: heartbeat read failed for %s; not reaping this cycle: %s", consumer_name, e)
        return False
    return (not last) or (now_ts - last[0][1] > WORKER_HEARTBEAT_TIMEOUT)


def reap_orphaned_tasks():
    """Settle to -1 tasks stranded in-flight by DEAD consumers so a worker that died mid-parse cannot
    deadlock its document's reparse.

    Decoupled from TASKEXE eviction and scoped to THIS executor's own queues
    (``get_svr_queue_names(TASK_TYPE)``): it decides a message's owner is dead from that consumer's
    heartbeat, so it never races another type's cleaner over the shared TASKEXE set and never touches
    queues it does not own. Per pending message it reaps only when ALL hold: the owner is not this
    consumer, the message is idle beyond ``ORPHAN_REAP_MIN_IDLE_MS``, and the owner's heartbeat is
    stale. It settles the task row ATOMICALLY (non-terminal-only, so a task that completed in the
    window is never clobbered) and only THEN acks — and it NEVER re-adds the message (no xadd);
    requeuing was the #8358 duplicate-task bug. Returns the number of tasks settled."""
    settled = 0
    now_ts = time.time()
    for queue in settings.get_svr_queue_names(TASK_TYPE):
        start = "-"
        while True:
            entries = REDIS_CONN.list_pending(queue, SVR_CONSUMER_GROUP_NAME, start=start, count=128)
            if not entries:
                break
            for entry in entries:
                try:
                    consumer = _as_str(entry.get("consumer"))
                    msg_id = entry.get("message_id")
                    if consumer == CONSUMER_NAME:
                        continue
                    if int(entry.get("time_since_delivered", 0) or 0) < ORPHAN_REAP_MIN_IDLE_MS:
                        continue
                    if not _consumer_is_dead(consumer, now_ts):
                        continue
                    read_ok, payload = REDIS_CONN.read_pending_payload(queue, msg_id)
                    if not read_ok:
                        # Transient read error: leave the message in the PEL to retry next cycle.
                        # Acking now would drop it while the task row is still un-settled, permanently
                        # stranding the frozen task — the exact deadlock this reaper exists to prevent.
                        continue
                    task_id = (payload or {}).get("id")
                    if not task_id:
                        # Genuinely empty/undecodable pending owned by a dead consumer: ack to clear.
                        REDIS_CONN.ack_message(queue, SVR_CONSUMER_GROUP_NAME, msg_id)
                        continue
                    rows = TaskService.settle_stalled_task(
                        task_id,
                        "Worker %s died mid-task; settled by the orphan reaper so the document can be reparsed." % consumer,
                    )
                    # Ack only AFTER the settle attempt (a no-op against an already-terminal row is
                    # fine; the message must not outlive an un-settled task, hence settle-then-ack).
                    REDIS_CONN.ack_message(queue, SVR_CONSUMER_GROUP_NAME, msg_id)
                    if rows:
                        settled += 1
                        logging.warning("orphan reaper: settled task %s (dead consumer %s, idle %sms) to FAIL",
                                        task_id, consumer, entry.get("time_since_delivered"))
                except Exception as e:
                    logging.warning("orphan reaper: failed to reap %s on %s: %s", entry, queue, e)
            if len(entries) < 128:
                break
            start = "(" + _as_str(entries[-1].get("message_id"))
    return settled


async def report_status():
    """
    Periodically reports the executor's heartbeat
    """
    global PENDING_TASKS, LAG_TASKS, DONE_TASKS, FAILED_TASKS

    ip_address = await get_server_ip()
    pid = os.getpid()

    # Register the executor in Redis
    REDIS_CONN.sadd("TASKEXE", CONSUMER_NAME)
    redis_lock = RedisDistributedLock("clean_task_executor", lock_value=CONSUMER_NAME, timeout=60)

    while True:
        now = datetime.now()
        now_ts = now.timestamp()

        group_info = REDIS_CONN.queue_info(_heartbeat_queue_name(), SVR_CONSUMER_GROUP_NAME) or {}
        PENDING_TASKS = int(group_info.get("pending", 0))
        LAG_TASKS = int(group_info.get("lag", 0))

        current = copy.deepcopy(CURRENT_TASKS)
        heartbeat = json.dumps(
            {
                "ip_address": ip_address,
                "pid": pid,
                "name": CONSUMER_NAME,
                "now": now.astimezone().isoformat(timespec="milliseconds"),
                "boot_at": BOOT_AT,
                "pending": PENDING_TASKS,
                "lag": LAG_TASKS,
                "done": DONE_TASKS,
                "failed": FAILED_TASKS,
                "current": current,
            }
        )

        # Report heartbeat to Redis
        try:
            REDIS_CONN.zadd(CONSUMER_NAME, heartbeat, now_ts)
        except Exception as e:
            logging.warning(f"Failed to report heartbeat: {e}")
        else:
            logging.debug(f"{CONSUMER_NAME} reported heartbeat: {heartbeat}")
            pass

        # Clean up own expired heartbeat
        try:
            REDIS_CONN.zremrangebyscore(CONSUMER_NAME, 0, now_ts - 60 * 30)
        except Exception as e:
            logging.warning(f"Failed to clean heartbeat: {e}")

        # Clean other executors
        lock_acquired = False
        try:
            lock_acquired = redis_lock.acquire()
        except Exception as e:
            logging.warning(f"Failed to acquire Redis lock: {e}")
        if lock_acquired:
            try:
                task_executors = REDIS_CONN.smembers("TASKEXE") or set()
                for worker_name in task_executors:
                    if worker_name == CONSUMER_NAME:
                        continue
                    try:
                        last_heartbeat = REDIS_CONN.REDIS.zrevrange(worker_name, 0, 0, withscores=True)
                    except Exception as e:
                        logging.warning(f"Failed to read zset for {worker_name}: {e}")
                        continue

                    if not last_heartbeat or now_ts - last_heartbeat[0][1] > WORKER_HEARTBEAT_TIMEOUT:
                        logging.info(f"{worker_name} expired, removed")
                        REDIS_CONN.srem("TASKEXE", worker_name)
                        REDIS_CONN.delete(worker_name)
                # Settle tasks stranded in-flight by dead workers so their documents don't deadlock
                # reparse. Decoupled from the eviction above (decides liveness per message's own
                # consumer heartbeat) and scoped to this executor's queues. Run in a worker thread so
                # the sweep's Redis/DB I/O does not block the event loop (which would also stall this
                # process's own heartbeat); the reap is sub-second in normal operation. (invariant 149)
                await asyncio.to_thread(reap_orphaned_tasks)
            except Exception as e:
                logging.warning(f"Failed to clean other executors: {e}")
            finally:
                redis_lock.release()
        await asyncio.sleep(30)


async def task_manager():
    global _completed_task_count
    processed = False
    try:
        processed = await handle_task()
    finally:
        if processed and MAX_TASKS_PER_WORKER > 0:
            _completed_task_count += 1
            if _completed_task_count >= MAX_TASKS_PER_WORKER:
                logging.warning(f"[recycle] reached MAX_TASKS_PER_WORKER={MAX_TASKS_PER_WORKER}; signalling a clean exit so the supervisor can restart the worker.")
                stop_event.set()
        task_limiter.release()


async def _wait_for_task_schema(poll_seconds: float = 5.0) -> None:
    """Hold this executor until the API server's migrate_db has added the task
    columns it writes (invariant 170: ``task.chunk_credit``). Only the API
    server migrates. An executor that started first would index a task's
    chunks and then fail to credit them, and the read paths would swallow the
    missing column."""
    while True:
        try:
            with TaskService.model._meta.database.connection_context():
                list(TaskService.model.select(TaskService.model.chunk_credit).limit(1))
            return
        except Exception as e:
            logging.warning("Waiting for the API server to migrate the task table: %s", e)
            await asyncio.sleep(poll_seconds)


async def main():
    # Stagger executor startup to prevent connection storm to Infinity
    # Extract worker number from CONSUMER_NAME (e.g., "task_executor_abc123_5" -> 5)
    try:
        worker_num = int(CONSUMER_NAME.rsplit("_", 1)[-1])
        # Add random delay: base delay + worker_num * 2.0s + random jitter
        # This spreads out connection attempts over several seconds
        startup_delay = worker_num * 2.0 + random.uniform(0, 0.5)
        if startup_delay > 0:
            logging.info(f"Staggering startup by {startup_delay:.2f}s to prevent connection storm")
            await asyncio.sleep(startup_delay)
    except (ValueError, IndexError):
        pass  # Non-standard consumer name, skip delay

    logging.info(r"""
    ____                      __  _
   /  _/___  ____ ____  _____/ /_(_)___  ____     ________  ______   _____  _____
   / // __ \/ __ `/ _ \/ ___/ __/ / __ \/ __ \   / ___/ _ \/ ___/ | / / _ \/ ___/
 _/ // / / / /_/ /  __(__  ) /_/ / /_/ / / / /  (__  )  __/ /   | |/ /  __/ /
/___/_/ /_/\__, /\___/____/\__/_/\____/_/ /_/  /____/\___/_/    |___/\___/_/
          /____/
    """)
    logging.info(f"RAGFlow ingestion version: {get_ragflow_version()}")
    show_configs()
    settings.init_settings()
    await _wait_for_task_schema()
    settings.check_and_install_torch()
    logging.info(f"default embedding config: {settings.EMBEDDING_CFG}")
    settings.print_rag_settings()
    if sys.platform != "win32":
        signal.signal(signal.SIGUSR1, start_tracemalloc_and_snapshot)
        signal.signal(signal.SIGUSR2, stop_tracemalloc)
    TRACE_MALLOC_ENABLED = int(os.environ.get("TRACE_MALLOC_ENABLED", "0"))
    if TRACE_MALLOC_ENABLED:
        start_tracemalloc_and_snapshot(None, None)

    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)

    report_task = asyncio.create_task(report_status())
    tasks = []
    # Invariant 307: the keeper has its own stop event, never stop_event, so it keeps renewing through the recycle
    # drain and the cancelled tasks; it is set only after their gather below.
    keeper_stop = threading.Event()
    keeper_thread = CANCEL_FLAG_KEEPER.start(keeper_stop)

    logging.info(f"RAGFlow ingestion is ready after {time.time() - start_ts}s initialization.")
    try:
        while not stop_event.is_set():
            await task_limiter.acquire()
            if stop_event.is_set():
                # Another task_manager signalled shutdown while we were blocked
                # on the semaphore; bail out cleanly instead of picking up one
                # more task, so the supervisor can restart the worker.
                logging.info("[recycle] stop_event observed after acquiring task_limiter; releasing the semaphore and exiting the main loop.")
                task_limiter.release()
                break
            t = asyncio.create_task(task_manager())
            tasks.append(t)
    finally:
        try:
            if MAX_TASKS_PER_WORKER > 0 and tasks:
                # Recycling is a planned exit, so let in-flight task_managers finish
                # instead of discarding their work -- but bound the wait so a single
                # hung task cannot keep the worker alive forever.
                _, pending = await asyncio.wait(tasks, timeout=RECYCLE_SHUTDOWN_TIMEOUT)
                if pending:
                    logging.warning(f"[recycle] {len(pending)} task(s) still running after {RECYCLE_SHUTDOWN_TIMEOUT}s grace; cancelling them.")
                tasks = list(pending)
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        finally:
            # After the gather, or when this shutdown is itself interrupted: the keeper never outlives main.
            keeper_stop.set()
        report_task.cancel()
        # The set wakes the thread at once. A renewal already in flight is bounded per socket operation, not per
        # tick; the thread is a daemon, so this bound only limits how long the exit waits for it.
        await asyncio.to_thread(keeper_thread.join, CANCEL_FLAG_KEEPER.interval * 3)
        await asyncio.gather(report_task, return_exceptions=True)
    logging.error("BUG!!! You should not reach here!!!")


def _parse_task_executor_args(argv=None):
    parser = argparse.ArgumentParser(description="Task Executor")
    parser.add_argument(
        "legacy_index",
        nargs="?",
        help="Legacy consumer suffix, e.g. '<host>_<worker>'. Prefer --index for new launchers.",
    )
    parser.add_argument("-i", "--index", type=str, default=None)
    parser.add_argument("-t", "--type", type=str, default="common", help="[common, graphrag, raptor, resume]")
    args = parser.parse_args(argv)

    explicit_index = args.index is not None
    args.index = args.index if explicit_index else (args.legacy_index or "0")
    args.consumer_name = (
        f"task_executor_{args.type}_{args.index}"
        if explicit_index
        else f"task_executor_{args.index}"
    )
    return args


if __name__ == "__main__":
    args = _parse_task_executor_args()

    # Update global variables
    TASK_TYPE = args.type
    TE_IDX = args.index
    CONSUMER_NAME = args.consumer_name

    faulthandler.enable()
    init_root_logger(CONSUMER_NAME)
    try:
        asyncio.run(main())
    except Exception as e:
        logging.exception(f"Unhandled exception: {e}")
        sys.exit(1)
