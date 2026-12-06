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

"""
Task Handler Module.

Provides [`TaskHandler`](rag/svr/task_executor_refactor/task_handler.py:56) as the main entry point
for handling document processing tasks with refactored, testable methods.
"""

import asyncio
import logging
import json
import time
import uuid

# Wiki / artifact compilation pipeline lives in
# ``rag.svr.task_executor_refactor.dataset_wiki_generator`` — see the
# ``task_type == "artifact"`` branch of ``TaskHandler.run`` for the
# dispatch call.
# Document-structure compilation helpers (CHAIN_KINDS,
# compile_structure_from_text, merge_compiled_structures,
# validate_and_correct_chain) moved to ``chunk_post_processor``.
import xxhash

from timeit import default_timer as timer
from typing import AsyncIterator, Callable, Dict, List, Optional

from api.db.services.document_service import DocumentService
from api.db.services.knowledgebase_service import KnowledgebaseService
from api.db.services.compilation_template_group_service import CompilationTemplateGroupService
from api.db.joint_services.memory_message_service import handle_save_to_memory_task
from api.db.joint_services.tenant_model_service import (
    get_tenant_default_model_by_type,
    resolve_model_config,
    get_model_config_by_id,
)
from api.db.services.llm_service import LLMBundle
from api.db.services.task_service import GRAPH_RAPTOR_FAKE_DOC_ID, abort_doc_chunking_counter, is_document_ingestion_task
from common.constants import ARTIFACT_ENRICHMENT_PROGRESS_INTERVAL_S, ARTIFACT_ENRICHMENT_TASK_TYPE, LLMType, TaskStatus
from common.exceptions import TaskCanceledException
from common.connection_utils import timeout
from common.misc_utils import thread_pool_exec
from rag.nlp import rag_tokenizer, search
from rag.svr.task_executor_refactor.constants import CANVAS_DEBUG_DOC_ID
from rag.svr.task_executor_refactor.artifact_enrichment import load_ordered_chunks_for_enrichment, discover_artifact_groups, build_and_index_ordinary_groups, build_and_index_vision_groups, gc_stale_group_points, gc_stale_member_stamps, probe_group_gc_indexes, discover_abstain_candidates, adjudicate_abstain_candidates, build_groups_from_merges, merge_vlm_groups, reembed_heading_prefixes_for_doc, has_required_ordinals, ResidualVlmLaneError
from rag.utils.element_grouping import grouping_effective_parser_config
from rag.utils.redis_conn import RedisDistributedLock
from rag.utils.vision_rag import is_vision_enabled_for_doc, is_artifact_enrichment_enabled_for_doc, is_artifact_heading_prefix_enabled_for_doc, artifact_enrichment_vlm_model_for_doc, expected_artifact_enrichment_version, artifact_enrichment_lock_key, task_vision_generation
from rag.svr.task_executor_refactor.chunk_service import ChunkService
from rag.svr.task_executor_refactor.dataflow_service import BillingHook, DataflowService
from rag.svr.task_executor_refactor.embedding_service import EmbeddingService
from rag.svr.task_executor_refactor.embedding_utils import EmbeddingUtils, toc_source_row
from rag.svr.task_executor_refactor.post_processor import PostProcessor
from rag.svr.task_executor_refactor.raptor_service import RaptorService
from rag.svr.task_executor_refactor.raptor_utils import delete_raptor_chunks
from rag.svr.task_executor_refactor.recording_context import RecordingContext
from rag.svr.task_executor_refactor.task_context import TaskContext
from common import settings
from rag.utils.vision_rag import is_vision_enabled

from rag.graphrag.general.index import run_graphrag_for_kb
from api.db.services.file2document_service import File2DocumentService
from rag.prompts.generator import run_toc_from_text


_EMBEDDING_FACTORIES_REQUIRING_API_KEY = frozenset(
    {
        "Azure-OpenAI",
        "OpenAI",
        "OpenAI-API-Compatible",
    }
)


def _embedding_config_has_missing_credentials(model_config: dict) -> bool:
    """Return whether a credentialed embedding factory has no usable credential."""
    factory = model_config.get("llm_factory")
    has_credential = bool(model_config.get("api_key") or model_config.get("api_key_payload"))
    return factory in _EMBEDDING_FACTORIES_REQUIRING_API_KEY and not has_credential


def _parser_config_compilation_template_ids(parser_config, tenant_id: str) -> list[str]:
    """Resolve a doc's parser_config to compile-template ids by
    looking up configured groups. Returns ``[]`` if the doc has no
    group set or no group can be resolved.
    """
    from rag.svr.task_executor_refactor.chunk_post_processor import (
        _parser_config_compilation_template_group_ids,
    )

    template_ids: list[str] = []
    seen: set[str] = set()
    for group_id in _parser_config_compilation_template_group_ids(parser_config):
        for template_id in CompilationTemplateGroupService.resolve_template_ids(group_id, tenant_id):
            if template_id in seen:
                continue
            seen.add(template_id)
            template_ids.append(template_id)
    return template_ids


# Document-structure compilation tunables
# (DOC_STRUCTURE_COMPILE_BATCH_CHUNKS, DOC_STRUCTURE_MERGE_MAX_DOCS,
# STRUCTURE_CHAIN_CORRECTION_TIMEOUT_S) moved to
# ``chunk_post_processor``.

# Wiki / artifact tunables (``WIKI_MAP_BATCH_CHUNKS``,
# ``WIKI_GRAPH_MAX_CHUNK_IDS_PER_NODE``, commit-title / comments
# templates) moved to ``dataset_wiki_generator``.

# The corpus → skill compilation pipeline lives in
# ``rag.svr.task_executor_refactor.dataset_skill_generator``. Its entry
# point is :func:`run_corpus2skill`; this handler invokes it from the
# ``task_type == "skill"`` branch of ``run`` below.


async def _enable_on_locked_config(kb_id: str, section: str, flag: str, defaults: dict):
    """RC-346: ``KnowledgebaseService.enable_parser_config_section`` off the event loop (a row-lock wait must not
    stall the executor's loop). Returns ``(config, ok)``: the row-locked resulting config the run continues with,
    and False only when the dataset row is gone (``config`` is then None)."""
    _rows, config = await thread_pool_exec(KnowledgebaseService.enable_parser_config_section, kb_id, section, flag, defaults)
    return config, config is not None


class _EnrichmentLeaseLost(Exception):
    """This enrichment run no longer owns its document's single-flight lock (invariant 156d)."""


class _EnrichmentVisionGenerationChanged(Exception):
    """RC-267 (N18/N19, invariant 291): the dataset's vision generation is no longer the one this enrichment task was
    stamped with; the run stops before its next text-index change and before the GC."""


def _enrichment_lease_holder(lock_key: str) -> str:
    """What is known about the lease a failed acquire met (invariant 215, RC-44): its value names
    the holding task (``<task id>:<uuid>``; scripts hold a bare uuid) and its TTL says when it
    lapses. A run that died (e.g. a restart) leaves the lease until then; nothing here takes it over."""
    from rag.utils.redis_conn import REDIS_CONN

    try:
        # The raw client: RedisDB.get swallows errors into None, which would read as "just ended".
        holder = REDIS_CONN.REDIS.get(lock_key)
        ttl_ms = REDIS_CONN.REDIS.pttl(lock_key) if holder is not None else -2
    except Exception:
        logging.warning("artifact_enrichment: reading the lease holder of %s failed", lock_key, exc_info=True)
        return "the document lease is held (holder unknown)"
    if holder is None:
        return "the document lease was held by a run that has just ended"
    if isinstance(holder, bytes):
        holder = holder.decode("utf-8", "replace")
    expires = f"expires in {ttl_ms // 1000} s" if ttl_ms and ttl_ms > 0 else "no expiry set"
    return f"the document lease is held by {holder} ({expires}): a live run, or one that died (e.g. a restart)"


class TaskHandler:
    """Main task handler for document processing.

    This class orchestrates the entire document processing pipeline:
    1. Task type detection (memory, dataflow, raptor, graphrag, standard)
    2. Model binding (embedding, chat)
    3. Chunk building or RAPTOR/GraphRAG execution
    4. Embedding
    5. Indexing
    6. Post-processing (TOC, table metadata)

    All intermediate results are recorded via RecordingContext for comparison.
    """

    def __init__(
        self,
        ctx: TaskContext,
        billing_hook: Optional[BillingHook] = None,
    ):
        """Initialize TaskHandler.

        Args:
            ctx: TaskContext containing task configuration and execution resources.
            billing_hook: Optional billing hook for pipeline success/error callbacks.
        """
        self._task_context = ctx
        self._billing_hook = billing_hook

    @staticmethod
    def _canonical_task_type(task_type: str) -> str:
        """Map persisted pre-0.27 task names to the current executor route."""
        task_type = (task_type or "").lower()
        return "wiki" if task_type == "artifact" else task_type

    @staticmethod
    def _is_standard_chunking_task(task_type: str) -> bool:
        from rag.svr.task_executor_refactor.dataset_structure_merger import (
            STRUCTURE_MERGE_TASK_TYPES,
        )

        task_type = TaskHandler._canonical_task_type(task_type)
        return task_type not in {
            "memory",
            "raptor",
            "graphrag",
            "visual_graph",
            "mindmap",
            "wiki",
            "skill",
            "evaluation",
            "reembedding",
            "clone",
            ARTIFACT_ENRICHMENT_TASK_TYPE,
        } | STRUCTURE_MERGE_TASK_TYPES and not task_type.startswith("dataflow")

    @staticmethod
    def _is_document_ingestion_task(task_type: str) -> bool:
        return is_document_ingestion_task(TaskHandler._canonical_task_type(task_type))

    async def handle_task(self) -> None:
        try:
            await self.handle()
        except Exception:
            if self._is_document_ingestion_task(self._task_context.task_type):
                abort_doc_chunking_counter(self._task_context.doc_id)
            raise
        finally:
            task_id = self._task_context.id
            task_doc_id = self._task_context.doc_id
            if (
                self._task_context.has_canceled_func(task_id)
                and self._is_document_ingestion_task(self._task_context.task_type)
                and task_doc_id != CANVAS_DEBUG_DOC_ID
            ):
                # Never perform a doc-wide purge from one page worker: siblings
                # may still be writing. The retained terminal task rows are the
                # drain barrier; DocumentService._sync_progress owns the one
                # final purge after every writer has settled.
                abort_doc_chunking_counter(task_doc_id)

    @timeout(60 * 60 * 3, 1)
    async def handle(self) -> None:
        """Handle a document processing task."""
        ctx = self._task_context
        task_type = self._canonical_task_type(ctx.task_type)
        task_id = ctx.id
        # Fork (F-Q-15): this task's stemming language for every tokenisation it does
        # (titles, chunks, text-lexical vectors), isolated from concurrent tasks.
        rag_tokenizer.tokenizer.set_language(ctx.language)

        # Handle memory tasks
        if task_type == "memory":
            # ignore when it's dry run - no change on handle_save_to_memory_task when refactor
            if isinstance(ctx.write_interceptor, RecordingContext):
                logging.info(f"dry run, ignore handle_save_to_memory_task {task_id}")
            else:
                # actual run - not dry run
                await handle_save_to_memory_task(ctx.raw_task)
            return

        # Check if task is canceled
        if ctx.has_canceled_func(task_id):
            ctx.progress_cb(-1, msg="Task has been canceled.")
            return

        # Artifact-enrichment (additive tier1 GROUP build,
        # docs/develop/vision_rag_enrichment_rfc_DRAFT.md) is routed BEFORE the
        # embedding-model bind: it resolves its own (vision) models in later
        # slices and must not be failed by a transient embed-bind error on an
        # already-DONE document. Slice 1 is a dispatch-target stub only —
        # discovery/writer/collapse/grounder/card land in later slices, and
        # queueing (with the §9 gate) lands in slice 2.
        if task_type == ARTIFACT_ENRICHMENT_TASK_TYPE:
            await self._run_artifact_enrichment()
            return

        # Language defaults to "Chinese" via TaskContext._DEFAULTS 鈥?safe to bind model directly.
        # Bind embedding model (matching original do_handle_task order: bind + init_kb before routing)
        result = await self._bind_embedding_model()
        if result is None:
            return
        embedding_model, vector_size = result

        with embedding_model:
            self._init_kb(vector_size)

            # Handle dataflow tasks (after init_kb, matching original behavior)
            if task_type == "dataflow" and ctx.doc_id == CANVAS_DEBUG_DOC_ID:
                await self._run_dataflow()
                return

            if task_type.startswith("dataflow"):
                await self._run_dataflow()
                return

            # Route to appropriate handler
            from rag.svr.task_executor_refactor.dataset_structure_merger import (
                is_structure_merge_task,
            )

            if task_type == "raptor":
                await self._run_raptor(embedding_model, vector_size)
            elif task_type == "graphrag":
                await self._run_graphrag(embedding_model)
            elif task_type == "visual_graph":
                await self._run_visual_graph(embedding_model)
            elif task_type == "mindmap":
                ctx.progress_cb(1, "place holder")
            elif task_type == "wiki":
                from rag.svr.task_executor_refactor.dataset_wiki_generator import (
                    run_wiki_incremental,
                )

                # Parse the Wiki mode from the template config.
                wiki_mode = None
                try:
                    from api.db.services.compilation_template_service import (
                        CompilationTemplateService,
                    )
                    from rag.svr.task_executor_refactor.dataset_wiki_generator import (
                        _parser_config_compilation_template_ids,
                    )

                    pc = self._task_context.parser_config or {}
                    for tid in _parser_config_compilation_template_ids(pc, self._task_context.tenant_id):
                        tpl = CompilationTemplateService.get_saved(tid, self._task_context.tenant_id)
                        cfg = (tpl.get("config") or {}) if tpl else {}
                        if isinstance(cfg, dict) and cfg.get("mode") in ("entity", "topic"):
                            wiki_mode = cfg["mode"]
                            break
                except Exception:
                    pass

                await run_wiki_incremental(
                    self._task_context,
                    embedding_model,
                    self._load_chunks_for_doc,
                    mode=wiki_mode,
                )
            elif task_type == "skill":
                from rag.svr.task_executor_refactor.dataset_skill_generator import (
                    run_corpus2skill,
                )

                await run_corpus2skill(
                    self._task_context,
                    embedding_model,
                    self._load_chunks_for_doc,
                )
            elif is_structure_merge_task(task_type):
                from rag.svr.task_executor_refactor.dataset_structure_merger import (
                    run_structure_merge,
                )

                await run_structure_merge(self._task_context)
            elif task_type == "evaluation":
                await self._run_evaluation()
            elif task_type == "reembedding":
                await self._run_reembedding()
            elif task_type == "clone":
                await self._run_clone()
            else:
                await self._run_standard_chunking(embedding_model, vector_size)

    def _init_kb(self, vector_size: int) -> None:
        """Initialize knowledge base index."""
        ctx = self._task_context
        idxnm = search.index_name(ctx.tenant_id)
        parser_id = ctx.parser_id
        # Create index if not exists
        settings.docStoreConn.create_idx(idxnm, ctx.kb_id, vector_size, parser_id)

    async def _run_dataflow(self) -> None:
        """Run dataflow pipeline."""
        dataflow_service = DataflowService(
            ctx=self._task_context,
            billing_hook=self._billing_hook,
        )
        await dataflow_service.run_dataflow()

    async def _run_evaluation(self) -> None:
        """Run evaluation task."""
        ctx = self._task_context
        ctx.progress_cb(1, "Evaluation task placeholder")

    async def _run_reembedding(self) -> None:
        """Run reembedding task."""
        ctx = self._task_context
        ctx.progress_cb(1, "Reembedding task placeholder")

    async def _run_clone(self) -> None:
        """Run clone task."""
        ctx = self._task_context
        ctx.progress_cb(1, "Clone task placeholder")

    async def _bind_embedding_model(self) -> Optional[tuple]:
        """Bind embedding model to task.

        Returns:
            Tuple of (embedding_model, vector_size) on success, or None on failure.
        """
        ctx = self._task_context
        task_tenant_id = ctx.tenant_id
        task_embedding_id = ctx.embd_id
        task_language = ctx.language

        try:
            if ctx.tenant_embd_id:
                try:
                    embd_model_config = get_model_config_by_id(task_tenant_id, LLMType.EMBEDDING, ctx.tenant_embd_id)
                except LookupError:
                    # The cached tenant-model binding may disappear after a task is queued; record the recovery context.
                    logging.info(
                        "Recovering stale embedding model binding for task %s in tenant %s with model %s",
                        ctx.id,
                        task_tenant_id,
                        task_embedding_id or "tenant-default",
                    )
                    if task_embedding_id:
                        embd_model_config = resolve_model_config(task_tenant_id, LLMType.EMBEDDING, task_embedding_id)
                    else:
                        embd_model_config = get_tenant_default_model_by_type(task_tenant_id, LLMType.EMBEDDING)
                else:
                    if _embedding_config_has_missing_credentials(embd_model_config):
                        logging.info(
                            "Refreshing embedding model credentials for tenant %s with model %s",
                            task_tenant_id,
                            task_embedding_id or "tenant-default",
                        )
                        if task_embedding_id:
                            embd_model_config = resolve_model_config(task_tenant_id, LLMType.EMBEDDING, task_embedding_id)
                        else:
                            # Queued tasks without a model name must follow the current tenant default.
                            embd_model_config = get_tenant_default_model_by_type(task_tenant_id, LLMType.EMBEDDING)
            elif task_embedding_id:
                embd_model_config = resolve_model_config(task_tenant_id, LLMType.EMBEDDING, task_embedding_id)
            else:
                embd_model_config = get_tenant_default_model_by_type(task_tenant_id, LLMType.EMBEDDING)
            if _embedding_config_has_missing_credentials(embd_model_config):
                raise LookupError("Embedding model credentials are missing after resolving the current configuration")
            embedding_model = LLMBundle(task_tenant_id, embd_model_config, lang=task_language)
            vts, _ = embedding_model.encode(["ok"])
            return embedding_model, len(vts[0])
        except Exception as e:
            error_message = f"Fail to bind embedding model: {str(e)}"
            ctx.progress_cb(-1, msg=error_message)
            logging.exception(error_message)
            raise

    async def _run_raptor(
        self,
        embedding_model: LLMBundle,
        vector_size: int,
        mark_done: bool = True,
    ) -> None:
        """Run RAPTOR summary generation."""
        ctx = self._task_context
        task_tenant_id = ctx.tenant_id
        task_dataset_id = ctx.kb_id
        kb_task_llm_id = ctx.kb_parser_config.get("llm_id") or ctx.llm_id

        ok, kb = KnowledgebaseService.get_by_id(task_dataset_id)
        if not ok:
            ctx.progress_cb(prog=-1.0, msg="Cannot found valid dataset for RAPTOR task")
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
            if ctx.write_interceptor:
                kb_parser_config.update(raptor_defaults)
                update_result = ctx.write_interceptor.intercept("KnowledgebaseService.update_by_id")
            else:
                # RC-346: enabled on the row-locked current config; the run continues with that config.
                kb_parser_config, update_result = await _enable_on_locked_config(kb.id, "raptor", "use_raptor", raptor_defaults)

            if not update_result:
                ctx.progress_cb(prog=-1.0, msg="Internal error: Invalid RAPTOR configuration")
                return

        # Bind LLM for raptor
        chat_model_config = resolve_model_config(task_tenant_id, LLMType.CHAT, kb_task_llm_id)
        with LLMBundle(task_tenant_id, chat_model_config, lang=ctx.language) as chat_model:
            # Run RAPTOR
            raptor_service = RaptorService(ctx=ctx)

            async with ctx.kg_limiter:
                chunks, token_count, raptor_cleanup_chunks = await raptor_service.run_raptor_for_kb(
                    kb_parser_config=kb_parser_config,
                    chat_mdl=chat_model,
                    embd_mdl=embedding_model,
                    vector_size=vector_size,
                    doc_ids=ctx.doc_ids or [ctx.doc_id],
                )

            ctx.recording_context.record("raptor_chunks", chunks)
            ctx.recording_context.record("raptor_token_count", token_count)

            # Insert RAPTOR chunks
            if chunks:
                task_doc_id = (ctx.doc_ids or [ctx.doc_id] or [GRAPH_RAPTOR_FAKE_DOC_ID])[0]
                chunk_service = ChunkService(ctx=ctx)
                # Inline RAPTOR (mark_done=False) writes under the last chunking
                # task's id: add to its recorded ids, never replace its chunks'.
                insert_result = await chunk_service.insert_chunks(ctx.id, task_tenant_id, task_dataset_id, chunks, append_task_chunk_ids=not mark_done)
                if insert_result:
                    ctx.recording_context.record("insertion_result", "success")
                else:
                    ctx.recording_context.record("insertion_result", "failed")

                # Cleanup stale RAPTOR chunks
                cleaned_chunks = 0
                for cleanup_doc_id, keep_method in raptor_cleanup_chunks:
                    ret = await self._delete_raptor_chunks(cleanup_doc_id, task_tenant_id, task_dataset_id, keep_method)
                    cleaned_chunks += ret

                if cleaned_chunks:
                    ctx.progress_cb(msg=f"Cleaned up {cleaned_chunks} stale RAPTOR chunks.")

                # Build the per-doc RAPTOR tree graph from the just-
                # inserted summaries. Each chunk in ``chunks`` carries
                # the doc_id it was written under (real doc id for
                # scope="file"; GRAPH_RAPTOR_FAKE_DOC_ID for the
                # dataset-scope path). We materialize one graph row per
                # distinct doc_id so the dataset structure-graph
                # endpoint can surface a RAPTOR tab per document.
                # Failure here is best-effort — the summaries are
                # already persisted; the tab just won't render.
                raptor_doc_ids = {str(c.get("doc_id")) for c in chunks if c.get("doc_id")}
                for raptor_doc_id in raptor_doc_ids:
                    try:
                        await raptor_service._persist_raptor_graph_to_es(raptor_doc_id)
                    except Exception:
                        logging.exception(
                            "raptor_graph: build failed for kb=%s doc=%s",
                            task_dataset_id,
                            raptor_doc_id,
                        )

                # Update document stats
                if ctx.write_interceptor:
                    ctx.write_interceptor.intercept("DocumentService.increment_chunk_num")
                else:
                    DocumentService.credit_task_chunks(ctx.id, task_doc_id, task_dataset_id, "raptor", len(chunks), token_count)

            if mark_done:
                ctx.recording_context.record("task_status", "completed")
                ctx.progress_cb(prog=1.0, msg="RAPTOR done")

    async def _run_graphrag(self, embedding_model: LLMBundle) -> None:
        """Run GraphRAG."""
        ctx = self._task_context
        task_tenant_id = ctx.tenant_id
        task_dataset_id = ctx.kb_id
        kb_task_llm_id = ctx.kb_parser_config.get("llm_id") or ctx.llm_id
        task_language = ctx.language

        ok, kb = KnowledgebaseService.get_by_id(task_dataset_id)
        if not ok:
            ctx.progress_cb(prog=-1.0, msg="Cannot found valid dataset for GraphRAG task")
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
            if ctx.write_interceptor:
                kb_parser_config.update(graphrag_defaults)
                update_result = ctx.write_interceptor.intercept("KnowledgebaseService.update_by_id")
            else:
                # RC-346: enabled on the row-locked current config; the run continues with that config.
                kb_parser_config, update_result = await _enable_on_locked_config(kb.id, "graphrag", "use_graphrag", graphrag_defaults)
            if not update_result:
                ctx.progress_cb(prog=-1.0, msg="Internal error: Invalid GraphRAG configuration")
                return

        graphrag_conf = kb_parser_config.get("graphrag", {})
        start_ts = timer()
        chat_model_config = resolve_model_config(task_tenant_id, LLMType.CHAT, kb_task_llm_id)
        with LLMBundle(task_tenant_id, chat_model_config, lang=task_language) as chat_model:
            with_resolution = graphrag_conf.get("resolution", False)
            with_community = graphrag_conf.get("community", False)

            async with ctx.kg_limiter:
                result = await run_graphrag_for_kb(
                    row=ctx.raw_task,
                    doc_ids=ctx.doc_ids,
                    language=task_language,
                    kb_parser_config=kb_parser_config,
                    chat_model=chat_model,
                    embedding_model=embedding_model,
                    callback=ctx.progress_cb,
                    with_resolution=with_resolution,
                    with_community=with_community,
                )
                logging.info(f"GraphRAG task result for task {ctx.raw_task}:\n{result}")

            ctx.recording_context.record("graphrag_result", result)
            ctx.progress_cb(prog=1.0, msg="Knowledge Graph done ({:.2f}s)".format(timer() - start_ts))

    async def _run_visual_graph(self, embedding_model: LLMBundle) -> None:
        """Build the visual graph (pass 1: figure nodes + pixel-native edges).

        Retroactive by contract: consumes only persisted vision points, so it
        runs on KBs ingested while the feature was off. Fail-closed: a KB
        without a vision store errors the task with an actionable message —
        never a silent no-op success.
        """
        from rag.visual_graph import run_visual_graph_for_kb

        ctx = self._task_context
        ok, kb = KnowledgebaseService.get_by_id(ctx.kb_id)
        if not ok:
            ctx.progress_cb(prog=-1.0, msg="Cannot find a valid dataset for the visual_graph task")
            return
        parser_config = kb.parser_config or {}
        vision_model = None
        try:
            align_k = max(0, int(parser_config.get("visual_graph_align_k", 0) or 0))
        except (TypeError, ValueError):
            align_k = 0
        try:
            tv_budget = max(0, int(parser_config.get("visual_graph_text_vision_budget", 0) or 0))
        except (TypeError, ValueError):
            tv_budget = 0
        if align_k > 0 or tv_budget > 0:
            # Alignment encodes entity text — and slice 6b encodes budgeted
            # chunk text — into the shared text+vision space, so either rail
            # needs the KB's vision retrieval model, resolved the same way
            # ingestion resolves it (name first, legacy id fallback). 6b with
            # alignment off is a valid config (codex finding 2026-07-19).
            from api.db.joint_services.tenant_model_service import (
                get_model_config_by_id,
                get_vision_model_config_by_name,
            )

            model_name = parser_config.get("vision_retrieval_id")
            tenant_model_id = parser_config.get("tenant_vision_retrieval_id")
            if model_name:
                vision_config = get_vision_model_config_by_name(ctx.tenant_id, LLMType.VISION_RETRIEVAL, model_name)
            elif tenant_model_id:
                vision_config = get_model_config_by_id(
                    ctx.tenant_id,
                    LLMType.VISION_RETRIEVAL,
                    str(tenant_model_id),
                )
            else:
                ctx.progress_cb(prog=-1.0, msg="visual_graph alignment/text-vision edges are enabled but the dataset has no vision retrieval model configured")
                return
            vision_model = LLMBundle(ctx.tenant_id, vision_config, lang=ctx.language)
        start_ts = timer()
        result = await run_visual_graph_for_kb(
            tenant_id=ctx.tenant_id,
            kb_id=ctx.kb_id,
            embedding_model=embedding_model,
            parser_config=parser_config,
            vision_model=vision_model,
            callback=ctx.progress_cb,
        )
        logging.info("visual_graph task result for task %s:\n%s", ctx.raw_task, result)
        ctx.recording_context.record("visual_graph_result", result)
        ctx.progress_cb(prog=1.0, msg="Visual graph done ({:.2f}s)".format(timer() - start_ts))

    async def _run_artifact_enrichment(self) -> None:
        """Tier1 artifact-GROUP enrichment task
        (docs/develop/vision_rag_enrichment_rfc_DRAFT.md).

        The full pipeline runs here now, under the §5e single-flight lock + parse-generation
        fence: §3b discovery → §3c residual-VLM lane (P2) → §5 GROUP writer (ordinary + vision) →
        §5e remint-GC + ex-member-stamp GC → P3 heading-prefix re-embed → stamp the Document's
        ``artifact_enrichment_version``. The version is the SSoT ``expected_artifact_enrichment_version``
        (analysis version + optional ``.vlm<hash>`` + ``.hp<v>``) that the §4 settle poll also
        consults, so a model change / lane toggle re-enriches and nothing else does. The §9 gate is
        off by default. **Any slice that changes what enrichment PRODUCES MUST bump the relevant
        version component (``ARTIFACT_ENRICHMENT_ANALYSIS_VERSION`` / ``…_VLM_VERSION`` /
        ``…_HEADING_PREFIX_VERSION``) so affected docs re-enrich.**

        Order is load-bearing (RFC §4 H2/H3): re-check the document is still DONE
        and not cancelled, then stamp the version, and ONLY then report progress
        1.0. Completing at 1.0 without a successful stamp would re-open the
        re-queue loop; stamping a version that a concurrent reparse just cleared
        (begin2parse) would make the freshly parsed content skip enrichment.
        """
        ctx = self._task_context
        if ctx.has_canceled_func(ctx.id):
            ctx.progress_cb(prog=-1, msg="Artifact enrichment: canceled.")
            return
        ok, doc = DocumentService.get_by_id(ctx.doc_id)
        if not ok or doc is None or str(doc.run) != TaskStatus.DONE.value:
            # Reparse (run flipped to RUNNING) or the doc is gone: do NOT stamp a
            # version — the new parse must re-enrich. Abandon this stale task.
            ctx.progress_cb(prog=-1, msg="Artifact enrichment: document no longer DONE (reparsed/removed); skipping stale stamp.")
            return
        # RFC §5e single-flight: serialize this doc's enrichment so a concurrent reparse
        # run can never remint+GC with a stale membership set — the remint GC below would
        # otherwise delete the other run's fresh GROUP points. Non-blocking acquire: if
        # another worker holds it, abandon (that owner does the work + stamps the version;
        # the settle poll converges). A generous lease covers vision encoding of a big doc.
        # blocking_timeout=0 → a truly non-blocking acquire (never stall the async worker
        # waiting on the lock). A generous lease covers vision encoding of a big doc; the
        # parse-generation check below makes a lease EXPIRY safe without a renewer — a
        # same-parse concurrent run has an identical keep set (idempotent GC), and a
        # different-parse (reparse) run is caught by the token re-check before GC/stamp.
        # The lease value names the task but stays unique per execution (invariant 215, RC-44): a
        # duplicate delivery of one task id must never share a live run's token.
        lock = RedisDistributedLock(artifact_enrichment_lock_key(ctx.kb_id, ctx.doc_id), lock_value=f"{ctx.id}:{uuid.uuid4().hex}", timeout=1800, blocking_timeout=0)
        if not lock.acquire():
            ctx.progress_cb(prog=-1, msg=f"Artifact enrichment: {_enrichment_lease_holder(lock.lock_key)}; skipping. The settle sweep retries; a retry proceeds once the lease expires.")
            return
        try:
            # Re-check under the lock: a reparse may have flipped run→RUNNING (and cleared
            # the version) since the pre-lock check. Never GC or stamp a reparsing doc — its
            # own enrichment run handles the freshly parsed content (RFC §4 H2/H3). Capture
            # the parse generation (process_begin_at) to re-verify before the destructive GC.
            ok, doc = DocumentService.get_by_id(ctx.doc_id)
            if not ok or doc is None or str(doc.run) != TaskStatus.DONE.value:
                ctx.progress_cb(prog=-1, msg="Artifact enrichment: document no longer DONE under lock (reparsed/removed); skipping stale stamp.")
                return
            parse_generation = getattr(doc, "process_begin_at", None)
            # RC-267 (N18/N19, invariant 291): the vision collection is the task's stamped generation (its model and
            # config come from the task snapshot). Before every text-index change that pairs with a vision write and
            # before the GC, a strict read must still find the dataset at that generation; else the run stops.
            vision_stamp = task_vision_generation(ctx.raw_task)

            def vision_generation_check():
                current = KnowledgebaseService.get_vision_generation(ctx.kb_id)
                if current != vision_stamp:
                    raise _EnrichmentVisionGenerationChanged(f"vision generation {vision_stamp} -> {current}")

            # RC-43 (invariant 215): stage progress below 1.0, and an in-stage heartbeat from
            # cancel_check at most once per ARTIFACT_ENRICHMENT_PROGRESS_INTERVAL_S. A report resets
            # the unit count and the clock; stage None (the GC/stamp boundary checks) reports nothing.
            stage = {"name": None, "prog": 0.0, "units": 0, "at": time.monotonic()}

            def report_stage(name, prog, msg):
                ctx.progress_cb(prog=prog, msg=f"Artifact enrichment: {msg}")
                stage.update(name=name, prog=prog, units=0, at=time.monotonic())

            def cancel_check():
                # Checked once per unit of work in every long stage (VLM call, GROUP write,
                # heading re-embed): a cancel used to be seen only at the final progress report,
                # so a running enrichment could not be stopped. progress_cb marks the row -1
                # "[Canceled]" and raises TaskCanceledException (invariant 153f).
                if ctx.has_canceled_func(ctx.id):
                    ctx.progress_cb(prog=-1, msg="Artifact enrichment: canceled.")
                # The same heartbeat keeps the single-flight lease: a run longer than the lease
                # used to let a second run start, and the one that finished later GC'd the other's
                # groups. A lost lease stops this run before it writes anything else (inv-156d).
                if not lock.renew():
                    raise _EnrichmentLeaseLost()
                if stage["name"] is None:
                    return
                stage["units"] += 1
                if time.monotonic() - stage["at"] >= ARTIFACT_ENRICHMENT_PROGRESS_INTERVAL_S:
                    ctx.progress_cb(prog=stage["prog"], msg=f"Artifact enrichment: {stage['name']}: {stage['units']} started")
                    stage["at"] = time.monotonic()
            # §3b discovery: load the tier0 chunks in reading order. A transient store error
            # PROPAGATES (task retries, no stamp); an empty list means the doc is legitimately
            # ungrouped.
            # Same effective config the chunking step used (dataset grouping forces a PDF
            # atomic; invariant 147f) — never the raw per-document copy.
            ordered_chunks = await load_ordered_chunks_for_enrichment(
                ctx.tenant_id, ctx.kb_id, ctx.doc_id,
                grouping_effective_parser_config(ctx.parser_config, ctx.kb_parser_config, ctx.name),
            )
            # §3b predicate: pure discovery → group list + per-chunk state.
            groups, _states = discover_artifact_groups(ordered_chunks, ctx.doc_id)
            report_stage(None, 0.10, f"{len(groups)} groups found in {len(ordered_chunks)} chunks.")

            # §3c residual-VLM lane (P2, RFC §3c): when a dedicated adjudicator model is picked
            # (`artifact_enrichment_vlm_model`) AND enrichment is enabled for the doc, ask it about
            # the pairs P1 abstained on and fold its MERGE decisions in as additional groups (same
            # identity/writer path). The enable gate mirrors `expected_artifact_enrichment_version`
            # (which stamps the VLM version only when model AND enabled) so the lane and the stamped
            # version never disagree about whether the VLM ran. The deterministic groups are always
            # written (the spine is the contract); a genuine cancel still propagates.
            #
            # A lane FAILURE (unresolvable model, failed calls — the chat layer returns failures as
            # "**ERROR**" replies — or any unexpected exception) is surfaced, not absorbed: the
            # groups that exist are still written, but the version is NOT stamped and the task ends
            # at -1 with the reason, so the settle re-sweep retries it and it self-heals once the
            # model is back (invariant 153). Previously an outage was counted as "abstain" and
            # stamped, and the doc never retried.
            vlm_model = artifact_enrichment_vlm_model_for_doc(ctx.parser_config, ctx.kb_parser_config)
            vlm_group_count = 0
            vlm_lane_failure = None
            if vlm_model and ordered_chunks and is_artifact_enrichment_enabled_for_doc(ctx.parser_config, ctx.kb_parser_config):
                merges = set()
                try:
                    grouped_ids = {mid for g in groups for mid in g["member_ids"]}
                    candidates = discover_abstain_candidates(ordered_chunks, ctx.doc_id, grouped_ids)
                    report_stage("VLM adjudication", 0.20, f"VLM adjudication of {len(candidates)} candidates.")
                    merges = await adjudicate_abstain_candidates(
                        candidates=candidates, tenant_id=ctx.tenant_id, kb_id=ctx.kb_id,
                        model_id=vlm_model, language=ctx.language, doc_id=ctx.doc_id, cancel_check=cancel_check,
                        parse_generation=parse_generation,
                    )
                except (TaskCanceledException, _EnrichmentLeaseLost):
                    raise  # a cancel is not a lane failure (nor is a lost lease)
                except ResidualVlmLaneError as lane_err:
                    merges = lane_err.merges  # keep what the model did answer
                    vlm_lane_failure = str(lane_err)
                except Exception as exc:
                    logging.exception("artifact_enrichment: §3c residual-VLM lane failed for doc %s", ctx.doc_id)
                    vlm_lane_failure = f"grouping VLM lane error: {exc}"
                vlm_groups = build_groups_from_merges(merges, ordered_chunks, ctx.doc_id) if merges else []
                if vlm_groups:
                    groups = merge_vlm_groups(groups, vlm_groups, ordered_chunks)
                    vlm_group_count = len(vlm_groups)

            # GROUP writer. Vision-OFF (§5c-2): ordinary OCR GROUP points. Vision-ON
            # (§5d): vision-authoritative GROUPs (F1 late pool), falling back to an
            # ordinary GROUP per group when a member has no retrievable late. RAW doc +
            # KB configs (never the merged effective-vision dict).
            ordinary_written = 0
            vision_written = 0
            vision_off = not is_vision_enabled_for_doc(ctx.parser_config, ctx.kb_parser_config)
            vision_generation_check()  # RC-267: before the first GROUP write (text or vision)
            if groups:
                report_stage("GROUP writing", 0.60, f"writing {len(groups)} groups.")
                chunk_by_id = {str(c.get("id")): c for c in ordered_chunks}
                if vision_off:
                    bound = await self._bind_embedding_model()
                    embedding_model, _vector_size = bound
                    with embedding_model:
                        ordinary_written = await build_and_index_ordinary_groups(
                            tenant_id=ctx.tenant_id, kb_id=ctx.kb_id, doc_id=ctx.doc_id,
                            docnm=ctx.name, language=ctx.language, parser_config=ctx.parser_config,
                            groups=groups, chunk_by_id=chunk_by_id, embedding_model=embedding_model,
                            cancel_check=cancel_check,
                        )
                else:
                    from rag.svr.task_executor import resolve_vision_runtime  # deferred: avoid import cycle
                    vision_model, _sparse = await resolve_vision_runtime(ctx.raw_task)
                    if vision_model is None:
                        raise RuntimeError(f"artifact_enrichment: vision runtime unavailable for vision-ON doc {ctx.doc_id}")
                    with vision_model:
                        vision_written, fallback_groups = await build_and_index_vision_groups(
                            task=ctx.raw_task, groups=groups, chunk_by_id=chunk_by_id, vision_model=vision_model,
                            cancel_check=cancel_check, generation_check=vision_generation_check,
                        )
                    if fallback_groups:
                        # OCR-only fallback GROUPs (a member had no retrievable late) go
                        # to the text index via the ordinary writer.
                        bound = await self._bind_embedding_model()
                        embedding_model, _vector_size = bound
                        with embedding_model:
                            ordinary_written = await build_and_index_ordinary_groups(
                                tenant_id=ctx.tenant_id, kb_id=ctx.kb_id, doc_id=ctx.doc_id,
                                docnm=ctx.name, language=ctx.language, parser_config=ctx.parser_config,
                                groups=fallback_groups, chunk_by_id=chunk_by_id, embedding_model=embedding_model,
                                cancel_check=cancel_check,
                            )

            # Parse-generation re-check before the DESTRUCTIVE GC + stamp: if a reparse
            # started during this run (run flipped, or process_begin_at advanced), the chunks
            # we grouped are stale — abort WITHOUT GC or stamp so we neither delete the new
            # parse's fresh GROUPs nor stamp the version over a reparse-clear. The version
            # stays stale → the settle poll re-queues → the new parse's own run enriches it.
            ok2, doc2 = DocumentService.get_by_id(ctx.doc_id)
            if not ok2 or doc2 is None or str(doc2.run) != TaskStatus.DONE.value \
                    or getattr(doc2, "process_begin_at", None) != parse_generation:
                ctx.progress_cb(prog=-1, msg="Artifact enrichment: doc reparsed during the run; abandoning before GC/stamp (settle re-queues).")
                return
            stage["name"] = None  # boundary checks below are not units of a stage
            cancel_check()  # a cancel or a lost lease during the last write must stop BEFORE the GC
            vision_generation_check()  # RC-267 (N19): the GC deletes from the text and the stamped vision index
            # RFC §5e Remint GC: artifact_group_id is a hash of ordered members, so a
            # membership change mints a new GROUP and orphans the old one. Drop every stale
            # GROUP point for this doc (id not in the current run's minted set), across the
            # text + vision indexes. UNCONDITIONAL — a doc that lost all its groups must drop
            # every old GROUP. Under the lock + parse-generation guard, so the keep set is
            # consistent with the writes and no concurrent reparse run can interleave.
            keep_gids = {g["artifact_group_id"] for g in groups}
            # Invariant 318 (C3-F5 R2-4): every strict existence probe of both GC steps runs here, before the
            # first GROUP delete; a probe failing after it would lose removed_gids and strand the member stamps.
            gc_present = probe_group_gc_indexes(tenant_id=ctx.tenant_id, kb_id=ctx.kb_id, vision_generation=vision_stamp)
            removed_gids = await gc_stale_group_points(
                tenant_id=ctx.tenant_id, kb_id=ctx.kb_id, doc_id=ctx.doc_id, keep_gids=keep_gids,
                vision_generation=vision_stamp, present=gc_present,
            )
            # §5e-2: clear the stale artifact_group_id/ord stamps left on chunks whose GROUP was
            # just GC'd (RFC §5 "rewrite child artifact_group_id") — keyed on the CONFIRMED-removed
            # set, so a live GROUP's members are never touched.
            stamps_cleared = await gc_stale_member_stamps(
                tenant_id=ctx.tenant_id, kb_id=ctx.kb_id, doc_id=ctx.doc_id, removed_gids=removed_gids,
                present=gc_present,
            )

            # P3 heading-prefix re-embed (RFC §10 P3b): when enabled for the doc, prefix the nearest
            # Docling section heading onto each eligible tier0 child's EMBED/lexical/dense — never
            # content_with_weight — and roll back children whose heading changed or whose flag was
            # turned off. Independent of grouping; runs under this same lock + past the reparse
            # re-check, before the version stamp so the stamped version reflects the re-embed.
            # Run when the flag is ON *or* any child still carries a prefix marker — the latter is
            # how a flag toggle-OFF reaches the rollback branch (enabled=False → empty work list →
            # every markered child is restored from its untouched content_with_weight, once).
            hp_applied = hp_rolled = hp_skipped = 0
            hp_enabled = is_artifact_heading_prefix_enabled_for_doc(ctx.parser_config, ctx.kb_parser_config)
            hp_has_markers = any(str(c.get("heading_prefix_kwd") or "") for c in ordered_chunks)
            if ordered_chunks and (hp_enabled or hp_has_markers):
                report_stage("heading re-embed", 0.90, "heading-prefix re-embed.")
                bound = await self._bind_embedding_model()
                hp_embedding_model, _hp_vector_size = bound
                with hp_embedding_model:
                    hp_applied, hp_rolled, hp_skipped = await reembed_heading_prefixes_for_doc(
                        tenant_id=ctx.tenant_id, kb_id=ctx.kb_id, doc_id=ctx.doc_id, docnm=ctx.name,
                        language=ctx.language, parser_config=ctx.parser_config,
                        ordered_chunks=ordered_chunks, embedding_model=hp_embedding_model, enabled=hp_enabled,
                        cancel_check=cancel_check,
                    )

            # Re-check the parse generation IMMEDIATELY before the stamp. The §5e GC and the P3
            # re-embed above can take seconds (P3 calls the embedding model), widening the window in
            # which a concurrent reparse could `begin2parse`-clear the version and advance
            # process_begin_at. An UNCONDITIONAL stamp here would land AFTER that clear
            # (last-writer-wins) and make the freshly parsed content skip enrichment — the H3 leak the
            # pre-GC re-check is meant to close (review A / finding 2). If a reparse intervened, abandon
            # WITHOUT stamping: the new parse's own run enriches, and its settle re-queues it.
            ok3, doc3 = DocumentService.get_by_id(ctx.doc_id)
            if not ok3 or doc3 is None or str(doc3.run) != TaskStatus.DONE.value \
                    or getattr(doc3, "process_begin_at", None) != parse_generation:
                ctx.progress_cb(prog=-1, msg="Artifact enrichment: doc reparsed during GC/re-embed; abandoning before stamp (the new parse enriches).")
                return
            stage["name"] = None
            cancel_check()  # ... and before the stamp
            # Stamp the VERSION SSoT (expected_artifact_enrichment_version): the plain analysis
            # version when the residual VLM lane is off, or the VLM-scoped version (analysis + VLM
            # version + a hash of the model id) when a model is selected — the SAME value the §4
            # settle skip-queue expects, so a model change / lane toggle re-enriches and nothing
            # else does.
            if vlm_lane_failure:
                # Groups are written; the VLM lane is not done. No stamp → the doc stays due and
                # the settle re-sweep retries it (invariant 153).
                ctx.progress_cb(prog=-1, msg=(
                    f"Artifact enrichment: {len(groups)} groups written ({vlm_group_count} VLM-formed), but {vlm_lane_failure}. "
                    "Version not stamped; the document will be re-enriched automatically once the grouping model responds."
                ))
                return
            stamp_version = expected_artifact_enrichment_version(ctx.parser_config, ctx.kb_parser_config)
            updated = DocumentService.update_by_id(ctx.doc_id, {"artifact_enrichment_version": stamp_version})
            if not updated and (getattr(doc3, "artifact_enrichment_version", None) or "") != stamp_version:
                # Fail closed: never complete without a persisted version, or the next companion-task
                # settle re-queues (RFC §4 H2 case 3). But update_by_id returns rows-CHANGED, and MySQL
                # (without CLIENT_FOUND_ROWS) reports 0 when the value is ALREADY identical — a
                # duplicate/lock-expiry double-run re-stamping the same version, which is NOT a failure
                # (the version is correctly persisted). Only raise when it is genuinely absent/wrong
                # (review A / finding 4).
                raise RuntimeError(f"artifact_enrichment: failed to stamp analysis version on doc {ctx.doc_id}")
            ctx.progress_cb(1.0, f"Artifact enrichment: {len(ordered_chunks)} chunks ({sum(1 for c in ordered_chunks if not has_required_ordinals(c))} unplaced — no reading-order ordinals), {len(groups)} groups ({vlm_group_count} VLM-formed), {vision_written} vision + {ordinary_written} ordinary GROUP points; {len(removed_gids)} stale GROUP points GC'd ({stamps_cleared} ex-member stamps cleared); heading-prefix {hp_applied} applied/{hp_rolled} rolled back/{hp_skipped} skipped; version {stamp_version}.")
        except _EnrichmentLeaseLost:
            # Another run owns the document now; stop without GC or stamp — that run finishes it.
            ctx.progress_cb(prog=-1, msg="Artifact enrichment: lost the document lock to another run; stopped before GC/stamp.")
        except _EnrichmentVisionGenerationChanged as changed:
            # RC-267: the version stays unstamped, so the settle re-sweep queues a task with the new stamp.
            ctx.progress_cb(prog=-1, msg=f"Artifact enrichment: the dataset's vision settings changed during the run ({changed}); stopped before the next text-index change and the GC.")
        finally:
            lock.release()

    async def _run_standard_chunking(
        self,
        embedding_model: LLMBundle,
        vector_size: int,
    ) -> None:
        ctx = self._task_context
        try:
            await self._run_standard_chunking_impl(embedding_model, vector_size)
        except Exception:
            abort_doc_chunking_counter(ctx.doc_id)
            raise

    async def _run_standard_chunking_impl(
        self,
        embedding_model: LLMBundle,
        vector_size: int,
    ) -> None:
        """Run standard chunking pipeline."""
        ctx = self._task_context
        task_id = ctx.id
        task_tenant_id = ctx.tenant_id
        task_dataset_id = ctx.kb_id
        task_doc_id = ctx.doc_id
        task_start_ts = timer()

        def on_chunking_start(wait_time):
            nonlocal task_start_ts
            task_start_ts += wait_time

        doc_task_llm_id = ctx.parser_config.get("llm_id") or ctx.llm_id
        ctx.raw_task["llm_id"] = doc_task_llm_id

        # Build chunks
        start_ts = timer()
        chunk_service = ChunkService(ctx=ctx)

        # Get storage binary
        bucket, name = File2DocumentService.get_storage_address(doc_id=ctx.doc_id)
        binary = await self._get_storage_binary(bucket, name)
        if binary is None:
            raise FileNotFoundError(f"Can not find file <{ctx.name}> from minio. Could you try it again.")

        chunks = await chunk_service.build_chunks(binary, on_chunking_start)
        ctx.recording_context.record("chunks", chunks)
        chunk_ids = [c.get("id") for c in chunks if isinstance(c, dict) and "id" in c]
        ctx.recording_context.record("chunk_ids_count", len(chunk_ids))

        logging.info("Build document {}: {:.2f}s".format(ctx.name, timer() - start_ts))

        if not chunks:
            ctx.progress_cb(msg=f"No chunk built from {ctx.name}")
            if not await self._run_document_post_chunking_if_last(
                embedding_model,
                vector_size,
                task_start_ts,
                0,
                0,
            ):
                return
            task_time_cost = timer() - task_start_ts
            ctx.recording_context.record("task_status", "completed")
            ctx.progress_cb(prog=1.0, msg="Task done ({:.2f}s)".format(task_time_cost))
            return

        ctx.progress_cb(msg="Generate {} chunks".format(len(chunks)))

        # Embed chunks
        start_ts = timer()
        embedding_service = EmbeddingService(ctx=ctx)
        try:
            token_count, vector_size = await embedding_service.embed_chunks(chunks, embedding_model, ctx.parser_config)
        except TaskCanceledException:
            raise
        except Exception as e:
            error_message = "Generate embedding error:{}".format(str(e))
            ctx.progress_cb(-1, error_message)
            logging.exception(error_message)
            raise

        ctx.recording_context.record("token_count", token_count)
        ctx.recording_context.record("vector_size", vector_size)
        progress_message = "Embedding chunks ({:.2f}s)".format(timer() - start_ts)
        logging.info(progress_message)
        ctx.progress_cb(msg=progress_message)

        toc_thread = None
        if ctx.parser_id.lower() == "naive" and ctx.parser_config.get("toc_extraction", False):
            # Fork (F-T-2): the thread gets a snapshot of the rows taken here. insert_chunks and
            # the vision step change the shared dicts in place while the TOC is built, so the
            # TOC row's copy depended on timing (and could race deepcopy's iteration).
            toc_thread = asyncio.create_task(asyncio.to_thread(self._build_toc, ctx, [dict(c) for c in chunks], ctx.progress_cb))

        # Insert chunks
        chunk_count = len(set([chunk["id"] for chunk in chunks]))
        start_ts = timer()

        chunk_service = ChunkService(ctx=ctx)

        if ctx.has_canceled_func(task_id):
            abort_doc_chunking_counter(task_doc_id)
            ctx.progress_cb(-1, msg="Task has been canceled.")
            return

        insert_result = await chunk_service.insert_chunks(task_id, task_tenant_id, task_dataset_id, chunks)

        if not insert_result:
            ctx.recording_context.record("insertion_result", "failed")
            abort_doc_chunking_counter(task_doc_id)
            return
        ctx.recording_context.record("insertion_result", "success")

        # Vision sidecar: build and insert vision points after text chunks.
        # Mirrors the do_handle_task insertion point (after _maybe_insert_chunks,
        # before post-processing). Text-only docs (EPUB et al.) skip naturally
        # via _supports_vision_sidecar_indexing.
        from rag.svr.task_executor import (
            _effective_vision_parser_config,
            run_vision_sidecar,
            vision_sidecar_required,
        )
        vision_enabled = is_vision_enabled(_effective_vision_parser_config(ctx.raw_task))
        vision_required = vision_sidecar_required(ctx.raw_task)
        if vision_enabled and not vision_required:
            logging.info(
                "Vision sidecar not supported for %s; indexing text-only.",
                ctx.raw_task.get("name", ""),
            )
        if vision_required:
            try:
                await run_vision_sidecar(
                    ctx.raw_task,
                    binary,
                    chunks,
                    ctx.progress_cb,
                    task_tenant_id=task_tenant_id,
                    task_dataset_id=task_dataset_id,
                    task_doc_id=task_doc_id,
                    inserted_text_chunks=True,
                )
            except Exception as e:
                ctx.progress_cb(-1, msg=f"Vision indexing failed: {e}")
                raise

        # Post-processing
        post_processor = PostProcessor(ctx=ctx)
        await post_processor.process_table_parser_metadata(task_doc_id, chunks)

        ctx.progress_cb(msg="Indexing done ({:.2f}s).".format(timer() - start_ts))

        toc_chunk = await self._process_toc_thread(toc_thread)
        if toc_chunk:
            ctx.recording_context.record("toc_chunk", [toc_chunk])
            await post_processor.insert_toc_chunk(toc_chunk, chunk_service)

        if ctx.has_canceled_func(task_id):
            abort_doc_chunking_counter(task_doc_id)
            ctx.progress_cb(-1, msg="Task has been canceled.")
            return

        # Update document stats once per task, even when redelivered (invariant 170).
        if ctx.write_interceptor:
            ctx.write_interceptor.intercept("DocumentService.increment_chunk_num")
        else:
            DocumentService.credit_task_chunks(task_id, task_doc_id, task_dataset_id, "chunking", chunk_count, token_count)

        if not await self._run_document_post_chunking_if_last(
            embedding_model,
            vector_size,
            task_start_ts,
            len(chunks),
            token_count,
        ):
            return

        task_time_cost = timer() - task_start_ts
        ctx.recording_context.record("task_status", "completed")
        ctx.progress_cb(prog=1.0, msg="Task done ({:.2f}s)".format(task_time_cost))

        logging.info("Chunk doc({}), page({}-{}), chunks({}), token({}), elapsed:{:.2f}".format(ctx.name, ctx.from_page, ctx.to_page, len(chunks), token_count, task_time_cost))

    async def _run_document_post_chunking_if_last(
        self,
        embedding_model: LLMBundle,
        vector_size: int,
        task_start_ts: float,
        chunks_len: int,
        token_count: int,
    ) -> bool:
        """Thin delegator. The pipeline lives in
        ``rag.svr.task_executor_refactor.chunk_post_processor``.
        """
        from rag.svr.task_executor_refactor.chunk_post_processor import (
            run_document_post_chunking_if_last,
        )

        return await run_document_post_chunking_if_last(
            self,
            embedding_model,
            vector_size,
            task_start_ts,
            chunks_len,
            token_count,
        )

    async def _process_toc_thread(self, toc_thread):
        try:
            if toc_thread:
                return await toc_thread
            else:
                return None
        finally:
            if toc_thread is not None and not toc_thread.done():
                toc_thread.cancel()

    @classmethod
    async def _get_storage_binary(cls, bucket: str, name: str) -> bytes:
        from common import settings

        """Get binary from storage."""
        return await thread_pool_exec(settings.STORAGE_IMPL.get, bucket, name)

    @staticmethod
    async def _load_chunks_for_doc(
        tenant_id: str,
        kb_id: str,
        doc_id: str,
        batch_size: int = 500,
        raise_errors: bool = False,
    ) -> AsyncIterator[List[Dict]]:
        """Stream a document's chunks from the doc store one batch at a time.

        ``raise_errors``: by default a failed store query is logged and the
        stream ends, as if the document had no chunks (wiki and structure
        callers). With ``True`` the error is re-raised after logging, so a
        store outage is not mistaken for an empty document (skill generator,
        RC-443 / invariant 308). The existence probe follows the same switch
        (invariant 318): with ``True`` it is strict, so a failed probe raises;
        by default it is ``index_exist``, whose failure reads as "no index"
        and ends the stream quietly (RC-458).

        Async generator that yields successive batches of up to ``batch_size``
        chunks. Order is pushed to the doc store via
        ``OrderByExpr().asc("page_num_int").asc("top_int")`` so callers do
        not need to re-sort. Rows with a ``compile_kwd`` marker (artifact
        pages, structure entities, etc.) are filtered out defensively.

        Memory is bounded by ``batch_size``: at most one page is materialised
        at a time, so long documents do not balloon the worker's heap.
        """
        from common.doc_store.doc_store_base import OrderByExpr

        index_nm = search.index_name(tenant_id)
        if raise_errors:
            if not settings.docStoreConn.index_exist_strict(index_nm, kb_id):
                return
        elif not settings.docStoreConn.index_exist(index_nm, kb_id):
            return

        select_fields = [
            "id",
            "doc_id",
            "content_with_weight",
            "page_num_int",
            "top_int",
            "compile_kwd",
            # tier1 GROUP points carry artifact_group_kind — a doc-scoped reader
            # must not surface them as extra children (§5b).
            "artifact_group_kind",
        ]
        order_by = OrderByExpr()
        order_by.asc("chunk_order_int")
        order_by.asc("page_num_int")
        order_by.asc("top_int")

        offset = 0
        while True:
            try:
                res = await thread_pool_exec(
                    settings.docStoreConn.search,
                    select_fields,
                    [],
                    {
                        "doc_id": [doc_id],
                        "available_int": 1,
                        # Compilation writes its output back to the same
                        # document index. Exclude those rows in the query so
                        # they cannot change offset pagination while this
                        # task is still streaming source chunks.
                        "must_not": {"exists": ["compile_kwd", "artifact_group_kind"]},
                    },
                    [],
                    order_by,
                    offset,
                    batch_size,
                    index_nm,
                    [kb_id],
                )
                field_map = settings.docStoreConn.get_fields(res, select_fields)
            except Exception:
                logging.exception("load_chunks_for_doc: failed to load chunks for doc=%s", doc_id)
                if raise_errors:
                    raise
                return
            if not field_map:
                if offset > 0:
                    # RC-461 (invariant 313): an empty later page ends the stream (the clean row count is a
                    # multiple of batch_size, or rows went away mid-stream). Recovery below is for a document
                    # with no clean row at all.
                    return
                # Recover rows damaged by the old doc-page-source upsert, which
                # updated every row sharing ``doc_id`` and stamped source chunks
                # with ``compile_kwd=wiki_doc_page_source``. Genuine tracking
                # rows have no chunk body; MAP rows are unavailable. Source
                # rows remain available and retain their content, so they can
                # be identified without guessing from ids.
                try:
                    recovery_fields = [*select_fields, "available_int"]
                    recovered_batch: List[Dict] = []
                    recovery_offset = 0
                    recovery_page_size = 1000
                    while True:
                        recovery_res = await thread_pool_exec(
                            settings.docStoreConn.search,
                            recovery_fields,
                            [],
                            {"doc_id": [doc_id], "available_int": 1},
                            [],
                            order_by,
                            recovery_offset,
                            recovery_page_size,
                            index_nm,
                            [kb_id],
                        )
                        recovery_rows = settings.docStoreConn.get_fields(recovery_res, recovery_fields) or {}
                        for row_id, recovery_row in recovery_rows.items():
                            marker = recovery_row.get("compile_kwd")
                            if isinstance(marker, (list, tuple)):
                                marker = marker[0] if marker else ""
                            content = recovery_row.get("content_with_weight") or ""
                            if marker != "wiki_doc_page_source" or not content:
                                continue
                            await thread_pool_exec(
                                settings.docStoreConn.update,
                                {"id": row_id},
                                {"remove": "compile_kwd"},
                                index_nm,
                                kb_id,
                            )
                            recovered_batch.append(
                                {
                                    "id": row_id,
                                    "doc_id": recovery_row.get("doc_id") or doc_id,
                                    "content_with_weight": content,
                                    "page_num_int": recovery_row.get("page_num_int", 0),
                                    "top_int": recovery_row.get("top_int", 0),
                                }
                            )
                        if len(recovery_rows) < recovery_page_size:
                            break
                        recovery_offset += recovery_page_size
                    if recovered_batch:
                        logging.warning(
                            "load_chunks_for_doc: recovered %d source chunk(s) mislabeled as wiki_doc_page_source doc=%s",
                            len(recovered_batch),
                            doc_id,
                        )
                        yield recovered_batch
                except Exception:
                    logging.exception("load_chunks_for_doc: recovery query failed for doc=%s", doc_id)
                    if raise_errors:
                        raise
                return

            batch: List[Dict] = []
            for row_id, row in field_map.items():
                if row.get("compile_kwd") or row.get("artifact_group_kind"):
                    continue
                batch.append(
                    {
                        "id": row_id,
                        "doc_id": row.get("doc_id") or doc_id,
                        "content_with_weight": row.get("content_with_weight") or "",
                        "page_num_int": row.get("page_num_int", 0),
                        "top_int": row.get("top_int", 0),
                    }
                )
            if batch:
                yield batch
            if len(field_map) < batch_size:
                return
            offset += batch_size

    @classmethod
    def _build_toc(cls, ctx: TaskContext, docs: List[Dict], progress_cb: Callable) -> Optional[Dict]:
        """Build table of contents."""
        progress_cb(msg="Start to generate table of content ...")
        chat_model_config = resolve_model_config(ctx.tenant_id, LLMType.CHAT, ctx.llm_id)
        with LLMBundle(ctx.tenant_id, chat_model_config, lang=ctx.language) as chat_mdl:
            docs = sorted(
                docs,
                key=lambda d: (
                    d.get("page_num_int", 0)[0] if isinstance(d.get("page_num_int", 0), list) else d.get("page_num_int", 0),
                    d.get("top_int", 0)[0] if isinstance(d.get("top_int", 0), list) else d.get("top_int", 0),
                ),
            )

            # NOTE: asyncio.run() creates a new event loop in the worker thread
            # (this method is called via asyncio.to_thread), which is the
            # intended pattern for bridging sync -> async in a thread context.
            toc: list[dict] = asyncio.run(run_toc_from_text([d["content_with_weight"] for d in docs], chat_mdl, progress_cb))
            logging.info("------------ T O C -------------\n" + json.dumps(toc, ensure_ascii=False, indent="  "))

            for ii, item in enumerate(toc):
                try:
                    chunk_val = item.pop("chunk_id", None)
                    if chunk_val is None or str(chunk_val).strip() == "":
                        logging.warning(f"Index {ii}: chunk_id is missing or empty. Skipping.")
                        continue
                    curr_idx = int(chunk_val or -1)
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
                import copy

                # The TOC row copies the last chunk carrying text vectors: a chunk without evidence
                # text carries none (PB-3), and the TOC row has text and needs a dense vector.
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
                # Invariant 171: the deep copy inherited its source's sparse vector, built for other
                # text; recompute it for the TOC content. (The copied dense vector is pre-existing
                # and left alone.) Sync context, pure CPU hashing.
                EmbeddingUtils.attach_sparse_vectors([d])
                return d
            return None

    async def _delete_raptor_chunks(self, doc_id: str, tenant_id: str, kb_id: str, keep_method: Optional[str]) -> int:
        """Delete RAPTOR chunks."""
        if self._task_context.write_interceptor:
            return self._task_context.write_interceptor.intercept("delete_raptor_chunks")
        else:
            return await delete_raptor_chunks(doc_id, tenant_id, kb_id, keep_method)
