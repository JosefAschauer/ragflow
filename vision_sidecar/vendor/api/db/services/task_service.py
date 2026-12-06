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
import logging
import os
import random
import xxhash
from datetime import datetime

from api.db.db_utils import bulk_insert_into_db
from deepdoc.parser import PdfParser
from peewee import JOIN
from api.db.db_models import DB, File2Document, File
from api.db import KB_LEVEL_FAN_OUT_TASK_TYPES, STRUCTURE_MERGE_TASK_TYPES, FileType
from api.db.db_models import Task, Document, Knowledgebase, Tenant
from api.db.joint_services.tenant_model_service import get_composite_model_name_by_id
from api.db.services.common_service import CommonService
from api.db.services.document_service import DocumentService
from api.db.services.knowledgebase_service import KnowledgebaseService
from common.misc_utils import get_uuid
from common.time_utils import current_timestamp, get_format_time
from common.constants import StatusEnum, TaskStatus, MAXIMUM_PAGE_NUMBER, MAXIMUM_TASK_PAGE_NUMBER
from common.llm_request_context import normalize_llm_user_id
from deepdoc.parser.excel_parser import RAGFlowExcelParser
from rag.utils.redis_conn import REDIS_CONN
from rag.utils.vision_rag import is_vision_enabled_for_doc
from common import settings
from rag.nlp import search

CANVAS_DEBUG_DOC_ID = "dataflow_x"
GRAPH_RAPTOR_FAKE_DOC_ID = "graph_raptor_x"
TASK_MAX_LOG_LENGTH = int(os.environ.get("TASK_MAX_LOG_LENGTH", 3000))  # TEXT MAX is 64 KiB bytes!
DOC_CHUNKING_COUNTER_TTL_SECONDS = 7 * 24 * 3600

_NON_INGESTION_TASK_TYPES = {
    "memory", "raptor", "graphrag", "visual_graph", "mindmap", "wiki",
    "artifact", "skill", "evaluation", "reembedding", "clone",
    "structure_graph", "structure_mindmap", "timeline", "session_graph",
    "session_essence", "structure",
    # Additive tier1 GROUP enrichment: NOT an ingestion task (never writes the
    # document's primary representation), so a failed/cancelled enrichment must
    # not abort the doc's chunking counter or purge parsed chunks.
    "artifact_enrichment",
}


def is_document_ingestion_task(task_type: str) -> bool:
    """Whether a task writes the primary representation of a real document."""
    task_type = (task_type or "").lower()
    return task_type.startswith("dataflow") or task_type not in _NON_INGESTION_TASK_TYPES


def _doc_chunking_pending_key(doc_id: str) -> str:
    return f"doc:chunking_pending:{doc_id}"


def _doc_chunking_aborted_key(doc_id: str) -> str:
    return f"doc:chunking_aborted:{doc_id}"


def _doc_chunking_done_key(task_id: str) -> str:
    return f"doc:chunking_done:{task_id}"


def seed_doc_chunking_counter(doc_id: str, pending_count: int) -> bool:
    if not doc_id or pending_count <= 0:
        return False
    try:
        REDIS_CONN.delete(_doc_chunking_aborted_key(doc_id))
        return REDIS_CONN.set(
            _doc_chunking_pending_key(doc_id),
            str(pending_count),
            exp=DOC_CHUNKING_COUNTER_TTL_SECONDS,
        )
    except Exception:
        logging.exception("Failed to seed chunking counter for doc %s", doc_id)
        return False


def clear_doc_chunking_counter(doc_id: str) -> None:
    if not doc_id:
        return
    try:
        REDIS_CONN.delete(_doc_chunking_pending_key(doc_id))
    except Exception:
        logging.exception("Failed to clear chunking counter for doc %s", doc_id)


def abort_doc_chunking_counter(doc_id: str) -> None:
    if not doc_id:
        return
    try:
        REDIS_CONN.delete(_doc_chunking_pending_key(doc_id))
        REDIS_CONN.set(
            _doc_chunking_aborted_key(doc_id),
            "1",
            exp=DOC_CHUNKING_COUNTER_TTL_SECONDS,
        )
    except Exception:
        logging.exception("Failed to abort chunking counter for doc %s", doc_id)


def is_doc_chunking_aborted(doc_id: str) -> bool:
    if not doc_id:
        return False
    try:
        return bool(REDIS_CONN.get(_doc_chunking_aborted_key(doc_id)))
    except Exception:
        logging.exception("Failed to read chunking abort marker for doc %s", doc_id)
        return False


def credit_doc_chunking_task(doc_id: str, task_id: str) -> int | None:
    """Credit one completed standard chunking task.

    Returns the post-decrement pending count when this task was credited for
    the first time. A task that was already credited returns a positive value
    (not last), except the task whose credit reached zero: while the pending
    counter still exists its finalizer has not completed (the finalizer clears
    the counter), so it returns 0 and the finalizer runs again (invariant 170).
    Redelivery is a startup replay of the consumer's own pending entries, so
    the earlier attempt's process is gone and cannot still be finalizing.
    """
    if not doc_id or not task_id:
        return None
    done_key = _doc_chunking_done_key(task_id)
    pending_key = _doc_chunking_pending_key(doc_id)
    try:
        first_credit = REDIS_CONN.set_if_absent(done_key, "1", exp=DOC_CHUNKING_COUNTER_TTL_SECONDS)
        if not first_credit:
            if REDIS_CONN.get(done_key) == "last" and REDIS_CONN.get(pending_key) is not None:
                return 0
            return 1
        if REDIS_CONN.get(pending_key) is None:
            return -1
        remaining = REDIS_CONN.decrby(pending_key, 1)
        if remaining == 0:
            REDIS_CONN.set(done_key, "last", exp=DOC_CHUNKING_COUNTER_TTL_SECONDS)
        return remaining
    except Exception:
        logging.exception("Failed to credit chunking task %s for doc %s", task_id, doc_id)
        return None


def trim_header_by_lines(text: str, max_length) -> str:
    # Trim header text to maximum length while preserving line breaks
    # Args:
    #     text: Input text to trim
    #     max_length: Maximum allowed length
    # Returns:
    #     Trimmed text
    len_text = len(text)
    if len_text <= max_length:
        return text
    for i in range(len_text):
        if text[i] == "\n" and len_text - i <= max_length:
            return text[i + 1 :]
    return text


class TaskService(CommonService):
    """Service class for managing document processing tasks.

    This class extends CommonService to provide specialized functionality for document
    processing task management, including task creation, progress tracking, and chunk
    management. It handles various document types (PDF, Excel, etc.) and manages their
    processing lifecycle.

    The class implements a robust task queue system with retry mechanisms and progress
    tracking, supporting both synchronous and asynchronous task execution.

    Attributes:
        model: The Task model class for database operations.
    """

    model = Task

    @classmethod
    def _progress_update_condition(cls, prog, *, respect_stopped=False):
        """Build the atomic progress guard used by ``update_progress``."""
        if prog >= 1 and not respect_stopped:
            return True
        if prog == -1:
            return cls.model.progress != -1
        return (cls.model.progress != -1) & (prog > cls.model.progress)

    @classmethod
    @DB.connection_context()
    def get_task(cls, task_id, doc_ids=[], kb_id=None, tenant_id=None):
        """Retrieve detailed task information by task ID — and RECEIVE it.

        This method fetches comprehensive task details including associated document,
        dataset, and tenant information. It also handles task retry logic and
        progress updates: every call writes progress, appends "Task has been received."
        and increments retry_count (abandoning the task at 3). Read-only callers use
        ``task_view``.

        Args:
            task_id (str): The unique identifier of the task to retrieve.

        Returns:
            dict: Task details dictionary containing all task information and related metadata.
                 Returns None if task is not found or has exceeded retry limit.

        ``kb_id`` / ``tenant_id`` come from a structure task's Redis message (invariant 230): when its anchor
        document is gone, the view hydrates from that KB instead.
        """
        docs = cls._task_view_rows(task_id, doc_ids)
        if not docs and kb_id and tenant_id:
            docs = cls._structure_task_kb_rows(task_id, kb_id, tenant_id)
        if not docs:
            return None
        return cls._receive_task(docs, doc_ids)

    @classmethod
    def _structure_task_kb_rows(cls, task_id, kb_id, tenant_id):
        """The task view of a structure merge task hydrated from its KB, not from an anchor document (invariant 230).

        Used only for structure task types, and only when the anchor document no longer resolves (it was deleted
        while the task was queued). The KB must belong to the message's tenant; otherwise nothing is returned and
        the task settles at -1 as before. The document fields read by the handler come from the KB."""
        fields = [
            cls.model.id,
            cls.model.doc_id,
            cls.model.from_page,
            cls.model.to_page,
            cls.model.task_type,
            cls.model.retry_count,
            Knowledgebase.id.alias("kb_id"),
            Knowledgebase.parser_id,
            Knowledgebase.parser_config,
            Knowledgebase.tenant_id,
            Knowledgebase.language,
            Knowledgebase.embd_id,
            Knowledgebase.tenant_embd_id,
            Knowledgebase.pagerank,
            Knowledgebase.parser_config.alias("kb_parser_config"),
            # RC-267 (invariant 291): the task's stamp and the dataset's current generation.
            cls.model.vision_generation,
            Knowledgebase.vision_generation.alias("kb_vision_generation"),
            Tenant.img2txt_id,
            Tenant.asr_id,
            Tenant.llm_id,
            Tenant.tenant_llm_id,
            cls.model.update_time,
        ]
        rows = list(
            cls.model.select(*fields)
            .join(Knowledgebase, on=(Knowledgebase.id == kb_id))
            .join(Tenant, on=(Knowledgebase.tenant_id == Tenant.id))
            .where(
                (cls.model.id == task_id)
                & (cls.model.task_type.in_(sorted(STRUCTURE_MERGE_TASK_TYPES)))
                & (Knowledgebase.tenant_id == tenant_id)
            )
            .dicts()
        )
        if not rows:
            logging.warning("structure task %s: KB %s of tenant %s does not resolve; not hydrated", task_id, kb_id, tenant_id)
        for row in rows:
            row.update({"doc_progress": 0, "doc_run": None, "name": "", "type": "", "location": "", "size": 0})
        return rows

    @classmethod
    @DB.connection_context()
    def receive_generation_state(cls, task_id):
        """RC-267 (N-C): ``(progress, task stamp, dataset generation)`` for the executor's receive check, by one
        strict, side-effect-free select (a database error propagates; ``get_by_id`` would swallow it and the receipt
        write of ``get_task`` must not run first). ``None`` when the task, its document or its dataset is gone."""
        row = (
            cls.model.select(cls.model.progress, cls.model.vision_generation, Knowledgebase.vision_generation.alias("kb_vision_generation"))
            .join(Document, on=(cls.model.doc_id == Document.id))
            .join(Knowledgebase, on=(Document.kb_id == Knowledgebase.id))
            .where(cls.model.id == task_id)
            .dicts()
            .first()
        )
        if row is None:
            return None
        return float(row["progress"] or 0), int(row["vision_generation"]), int(row["kb_vision_generation"])

    @classmethod
    @DB.connection_context()
    def task_view(cls, task_id, doc_ids=[]):
        """READ-ONLY: the same task dict ``get_task`` returns (task + document + dataset + tenant
        fields), with no receipt side effects — no progress/retry/message writes."""
        docs = cls._task_view_rows(task_id, doc_ids)
        return docs[0] if docs else None

    @classmethod
    def _task_view_rows(cls, task_id, doc_ids=[]):
        # `cls.model.doc_id` is a peewee Field, so comparing it to a sentinel
        # yields an Expression that is ALWAYS truthy — the guard reduced to
        # `if doc_ids`. KB-level tasks depend on this substitution to reach a
        # real document (and through it their tenant), so state the intent:
        # whenever the caller supplies participating documents, join on one.
        doc_id = doc_ids[0] if doc_ids else cls.model.doc_id

        fields = [
            cls.model.id,
            cls.model.doc_id,
            cls.model.from_page,
            cls.model.to_page,
            cls.model.task_type,
            cls.model.retry_count,
            Document.kb_id,
            Document.parser_id,
            Document.parser_config,
            Document.progress.alias("doc_progress"),
            Document.run.alias("doc_run"),
            Document.name,
            Document.type,
            Document.location,
            Document.size,
            Knowledgebase.tenant_id,
            Knowledgebase.language,
            Knowledgebase.embd_id,
            Knowledgebase.tenant_embd_id,
            Knowledgebase.pagerank,
            Knowledgebase.parser_config.alias("kb_parser_config"),
            # RC-267 (invariant 291): the task's stamp (the executor names its vision collection from it) and the
            # dataset's current generation.
            cls.model.vision_generation,
            Knowledgebase.vision_generation.alias("kb_vision_generation"),
            Tenant.img2txt_id,
            Tenant.asr_id,
            Tenant.llm_id,
            Tenant.tenant_llm_id,
            cls.model.update_time,
        ]
        docs = (
            cls.model.select(*fields)
            .join(Document, on=(doc_id == Document.id))
            .join(Knowledgebase, on=(Document.kb_id == Knowledgebase.id))
            .join(Tenant, on=(Knowledgebase.tenant_id == Tenant.id))
            .where(cls.model.id == task_id)
        )
        return list(docs.dicts())

    @classmethod
    def _receive_task(cls, docs, doc_ids=[]):
        # All-or-nothing hard-fail (skip receipt of a task whose document has
        # already failed, so a mid-document failure aborts the rest instead of
        # bouncing back to positive progress on retry) is a VISION-branch
        # behavior only. Regular text docs — and docs with the per-doc vision
        # opt-out — keep upstream behavior: the failed task is retried and other
        # pages proceed. Cancellation is still enforced for them by the task
        # handler's has_canceled check.
        # ...and a PER-DOCUMENT behavior only. A KB-level task (visual_graph and
        # the other fan-out types) joins on `doc_ids[0]`, an arbitrary anchor
        # picked only to reach a tenant — the build itself does not depend on
        # that document. Applying the rule there meant disabling ONE document
        # silently refused the whole KB's build, reported as "document gone?".
        # Observed live 2026-08-01 on the History KB: 7 of 25 documents were
        # disabled (run=CANCEL) and one of them sat at index 0, so the build
        # could never start. TCM only worked because its anchor happened to be
        # healthy.
        # `bool(doc_ids)` is load-bearing, not belt-and-braces: RAPTOR is in
        # KB_LEVEL_FAN_OUT_TASK_TYPES but ALSO runs doc-scoped against a real
        # document (`queue_per_doc_raptor_task`). Keying off task_type alone
        # would exempt those from their own document's failure handling. Only
        # the fake-document branch of the executor passes `doc_ids`, so its
        # presence is what actually distinguishes a KB-level receipt from a
        # per-document one (codex review 2026-08-01).
        kb_level = bool(doc_ids) and docs[0].get("task_type") in KB_LEVEL_FAN_OUT_TASK_TYPES
        if (
            not kb_level
            and is_document_ingestion_task(docs[0].get("task_type"))
            and (
                docs[0].get("doc_progress", 0) < 0
                or docs[0].get("doc_run") in (TaskStatus.FAIL.value, TaskStatus.CANCEL.value)
            )
        ):
            msg = f"\n{datetime.now().strftime('%H:%M:%S')} Task is skipped because the document has already failed or been canceled."
            cls.model.update(
                progress_msg=cls.model.progress_msg + msg,
                progress=-1,
                retry_count=docs[0]["retry_count"],
            ).where(cls.model.id == docs[0]["id"]).execute()
            return None

        doc = docs[0]

        msg = f"\n{datetime.now().strftime('%H:%M:%S')} Task has been received."
        prog = random.random() / 10.0
        if doc["retry_count"] >= 3:
            msg = "\nERROR: Task is abandoned after 3 times attempts."
            prog = -1

        received = cls.model.update(
            progress_msg=cls.model.progress_msg + msg,
            progress=prog,
            retry_count=doc["retry_count"] + 1,
        ).where(cls.model.id == doc["id"]).execute()
        # C3 (invariant 317): a reset may delete the row between the hydration above and this receipt. MySQL counts
        # changed rows, so 0 alone does not mean gone: re-read. A row gone before this receipt is not received, and
        # never writes FAIL onto the reset document through the abandon branch below; the caller takes its "unknown
        # task" path. A reset committing after a receipt UPDATE that landed is not covered (pre-existing, G3 class).
        if not received and not cls.model.select(cls.model.id).where(cls.model.id == doc["id"]).exists():
            logging.info("Task %s was deleted before its receipt (document %s reset); not received", doc["id"], doc.get("doc_id"))
            return None

        if docs[0]["retry_count"] >= 3:
            # Abandon the TASK either way, but never write the failure onto the
            # document for a KB-level task: `doc_ids[0]` is an arbitrary anchor
            # chosen to reach a tenant, and the build's failure says nothing
            # about it. Doing so flipped a deliberately-disabled document from
            # CANCEL to FAIL and hung a chunking-abort marker on it, three
            # receipts in (codex review 2026-08-01).
            #
            # Also skip the doc-level FAIL for a per-document NON-ingestion task
            # (artifact_enrichment, per-doc raptor, …): its failure says nothing
            # about the parsed document, and FAIL-stamping a DONE doc + aborting
            # its chunking counter over a failed additive task is the same class
            # of bug as the kb_level case (artifact-enrichment slice 3a). The
            # task row is still abandoned (progress=-1 above); we just don't
            # propagate it to the Document.
            if not kb_level and is_document_ingestion_task(docs[0].get("task_type")):
                abort_doc_chunking_counter(docs[0]["doc_id"])
                DocumentService.update_by_id(docs[0]["doc_id"], {"progress": -1, "run": TaskStatus.FAIL.value, "update_time": current_timestamp(), "update_date": get_format_time()})
            return None

        return doc

    @classmethod
    @DB.connection_context()
    def get_tasks(cls, doc_id: str):
        """Retrieve all tasks associated with a document.

        This method fetches all processing tasks for a given document, ordered by page
        number and creation time. It includes task progress and chunk information.

        Args:
            doc_id (str): The unique identifier of the document.

        Returns:
            list[dict]: List of task dictionaries containing task details.
                       Returns None if no tasks are found.
        """
        fields = [
            cls.model.id,
            cls.model.from_page,
            cls.model.progress,
            cls.model.digest,
            cls.model.chunk_ids,
            cls.model.chunk_credit,
        ]
        tasks = cls.model.select(*fields).order_by(cls.model.from_page.asc(), cls.model.create_time.desc()).where(cls.model.doc_id == doc_id)
        tasks = list(tasks.dicts())
        if not tasks:
            return None
        return tasks

    @classmethod
    @DB.connection_context()
    def get_tasks_progress_by_doc_ids(cls, doc_ids: list[str]):
        """Retrieve all tasks associated with specific documents.

        This method fetches all processing tasks for given document ids, ordered by
        creation time. It includes task progress and chunk information.

        Args:
            doc_ids (str): The unique identifier of the document.

        Returns:
            list[dict]: List of task dictionaries containing task details.
                       Returns None if no tasks are found.
        """
        fields = [cls.model.id, cls.model.doc_id, cls.model.from_page, cls.model.progress, cls.model.progress_msg, cls.model.digest, cls.model.chunk_ids, cls.model.create_time]
        tasks = cls.model.select(*fields).order_by(cls.model.create_time.desc()).where(cls.model.doc_id.in_(doc_ids))
        tasks = list(tasks.dicts())
        if not tasks:
            return None
        return tasks

    @classmethod
    @DB.connection_context()
    def update_chunk_ids(cls, id: str, chunk_ids: str):
        """Update the chunk IDs associated with a task.

        This method updates the chunk_ids field of a task, which stores the IDs of
        processed document chunks in a space-separated string format.

        Args:
            id (str): The unique identifier of the task.
            chunk_ids (str): Space-separated string of chunk identifiers.
        """
        cls.model.update(chunk_ids=chunk_ids).where(cls.model.id == id).execute()

    @classmethod
    @DB.connection_context()
    def get_ongoing_doc_name(cls):
        """Get names of documents that are currently being processed.

        This method retrieves information about documents that are in the processing state,
        including their locations and associated IDs. It uses database locking to ensure
        thread safety when accessing the task information.

        Returns:
            list[tuple]: A list of tuples, each containing (parent_id/kb_id, location)
                        for documents currently being processed. Returns empty list if
                        no documents are being processed.
        """
        with DB.lock("get_task", -1):
            docs = (
                cls.model.select(*[Document.id, Document.kb_id, Document.location, File.parent_id])
                .join(Document, on=(cls.model.doc_id == Document.id))
                .join(
                    File2Document,
                    on=(File2Document.document_id == Document.id),
                    join_type=JOIN.LEFT_OUTER,
                )
                .join(
                    File,
                    on=(File2Document.file_id == File.id),
                    join_type=JOIN.LEFT_OUTER,
                )
                .where(
                    Document.status == StatusEnum.VALID.value,
                    Document.run == TaskStatus.RUNNING.value,
                    ~(Document.type == FileType.VIRTUAL.value),
                    cls.model.progress < 1,
                    cls.model.create_time >= current_timestamp() - 1000 * 600,
                )
            )
            docs = list(docs.dicts())
            if not docs:
                return []

            return list(
                set(
                    [
                        (
                            d["parent_id"] if d["parent_id"] else d["kb_id"],
                            d["location"],
                        )
                        for d in docs
                    ]
                )
            )

    @classmethod
    @DB.connection_context()
    def do_cancel(cls, id):
        """Check if a task should be cancelled based on its document status.

        This method determines whether a task should be cancelled by checking the
        associated document's run status and progress. A task should be cancelled
        if its document is marked for cancellation or has negative progress.

        Args:
            id (str): The unique identifier of the task to check.

        Returns:
            bool: True if the task should be cancelled, False otherwise.
        """
        task = cls.model.get_by_id(id)
        _, doc = DocumentService.get_by_id(task.doc_id)
        return doc.run == TaskStatus.CANCEL.value or doc.progress < 0

    @classmethod
    @DB.connection_context()
    def update_progress(cls, id, info):
        """Update the progress information for a task.

        This method updates both the progress message and completion percentage of a task.
        It handles platform-specific behavior (macOS vs others) and uses database locking
        when necessary to ensure thread safety.

        Update Rules:
            - progress_msg: Always appends the new message to the existing one, and trims the result to max 3000 lines.
            - progress: Updates when (a) new progress >= 1 (allows recovery from -1), or
                        (b) current progress != -1 AND (new progress is -1 OR greater than existing).
              Executor callbacks set ``respect_stopped`` so their completion
              writes cannot recover a task paused after receipt; explicit
              non-executor recovery callers retain the historical default.

        Args:
            id (str): The unique identifier of the task to update.
            info (dict): Dictionary containing progress information with keys:
                        - progress_msg (str, optional): Progress message to append
                        - progress (float, optional): Progress percentage (0.0 to 1.0)
        """
        try:
            task = cls.model.get_by_id(id)
        except cls.model.DoesNotExist:
            logging.info("Skip progress update for deleted task %s", id)
            return
        if not task:
            logging.warning("Update_progress error: task not found")
            return

        respect_stopped = bool(info.get("respect_stopped", False))

        if os.environ.get("MACOS"):
            if info["progress_msg"]:
                progress_msg = trim_header_by_lines((task.progress_msg or "") + "\n" + info["progress_msg"], TASK_MAX_LOG_LENGTH)
                cls.model.update(progress_msg=progress_msg).where(cls.model.id == id).execute()
            if "progress" in info:
                prog = info["progress"]
                condition = cls._progress_update_condition(prog, respect_stopped=respect_stopped)
                cls.model.update(progress=prog).where((cls.model.id == id) & condition).execute()
        else:
            with DB.lock("update_progress", -1):
                if info["progress_msg"]:
                    progress_msg = trim_header_by_lines((task.progress_msg or "") + "\n" + info["progress_msg"], TASK_MAX_LOG_LENGTH)
                    cls.model.update(progress_msg=progress_msg).where(cls.model.id == id).execute()
                if "progress" in info:
                    prog = info["progress"]
                    condition = cls._progress_update_condition(prog, respect_stopped=respect_stopped)
                    cls.model.update(progress=prog).where((cls.model.id == id) & condition).execute()

        begin_at = task.begin_at
        if begin_at is not None:
            process_duration = (datetime.now() - begin_at).total_seconds()
            cls.model.update(process_duration=process_duration).where(cls.model.id == id).execute()
        # A failing task propagates FAIL to the DOCUMENT only for an ingestion
        # (parse) task. A failed additive task (artifact_enrichment / per-doc
        # raptor) must not FAIL-stamp a successfully-parsed document — the task
        # row above still records progress=-1. This mirrors the set_progress
        # cascade gate and closes the hole where an enrichment-only cancel
        # (which leaves run=DONE, so the old run!=CANCEL suppressor no longer
        # fires) would flip a DONE doc to FAIL (artifact-enrichment slice 3a).
        if info.get("progress") == -1 and is_document_ingestion_task(task.task_type):
            doc_info = {"progress": -1, "run": TaskStatus.FAIL.value, "update_time": current_timestamp(), "update_date": get_format_time()}
            if info.get("progress_msg"):
                doc_info["progress_msg"] = trim_header_by_lines((task.progress_msg or "") + "\n" + info["progress_msg"], TASK_MAX_LOG_LENGTH)
            DocumentService.model.update(doc_info).where(
                (DocumentService.model.id == task.doc_id) & ((DocumentService.model.run.is_null(True)) | (DocumentService.model.run != TaskStatus.CANCEL.value))
            ).execute()

    @classmethod
    @DB.connection_context()
    def settle_stalled_task(cls, task_id, msg: str, append: bool = False) -> int:
        """Atomically FAIL a task ONLY if it is still non-terminal (0 <= progress < 1).

        Used by the orphan reaper and the executor loop's cancel branch (task_executor, RC-41). The
        conditional WHERE is load-bearing: a plain update_progress(-1) guards only `progress != -1`, so
        it would clobber a task that completed to 1.0 in the read→write window and thereby FAIL (and
        purge) a finished document. Gating on `0 <= progress < 1` at write time makes the settle a no-op
        against an already-terminal row (1.0 or -1). *append* keeps the task's log, which the document's
        log is built from, and adds *msg* to it. Returns the number of rows updated (0 if the task was
        already terminal).
        """
        if append:
            row = cls.model.get_or_none(cls.model.id == task_id)
            if row is not None and (row.progress_msg or "").strip():
                msg = trim_header_by_lines(row.progress_msg + "\n" + msg, TASK_MAX_LOG_LENGTH)
        return (
            cls.model.update(progress=-1, progress_msg=msg)
            .where((cls.model.id == task_id) & (cls.model.progress >= 0) & (cls.model.progress < 1))
            .execute()
        )

    @classmethod
    @DB.connection_context()
    def delete_by_doc_ids(cls, doc_ids):
        """Delete task associated with a document."""
        return cls.model.delete().where(cls.model.doc_id.in_(doc_ids)).execute()


def queue_tasks(doc: dict, bucket: str, name: str, priority: int, user_id: str | None = None):
    """Create and queue document processing tasks (see ``_queue_tasks``).

    Fork (F-L-8): every caller stamps the document RUNNING before this runs. A failure
    that leaves it with no unfinished task row (storage read, page count, chunking
    config, the rerun cleanup) would keep it RUNNING forever, because the settle loop
    only revisits documents with task rows. Such a document fails here with the reason;
    its chunks are not purged (no settle runs for a FAIL document without rows).
    """
    state = {"rows_inserted": False}
    try:
        return _queue_tasks(doc, bucket, name, priority, user_id, state=state)
    except Exception as exc:
        # After the rows exist, _queue_tasks' own handler settles the unqueued ones.
        if not state["rows_inserted"]:
            DocumentService.update_by_id(doc["id"], {
                "run": TaskStatus.FAIL.value,
                "progress": -1,
                "progress_msg": f"{datetime.now().strftime('%H:%M:%S')} Could not start parsing: {exc}",
            })
        raise


def pdf_task_page_ranges(doc: dict, pages: int) -> list[tuple[int, int]]:
    """The ``(from_page, to_page)`` of each parse task of a PDF with ``pages`` pages (0-based from, exclusive to).

    Fork: one definition for task creation and for invariant 208 backfill B2, which replays the vision writer in the
    same windows (a structural block is cut only on pages its task rendered; design_RC28 §16.14).
    """
    page_size = doc["parser_config"].get("task_page_size") or 12
    if doc["parser_id"] == "paper":
        page_size = doc["parser_config"].get("task_page_size") or 22

    # Splitting MinerU parsing into page-based tasks would repeatedly upload the entire PDF to the MinerU API server, increasing network bandwidth usage without improving parsing speed. The MinerU API server would also store duplicate copies of these files, wasting disk space.
    is_mineru = False
    layout_recognizer = doc["parser_config"].get("layout_recognize", "")
    if isinstance(layout_recognizer, str) and len(layout_recognizer) == 32:
        try:
            layout_recognizer = get_composite_model_name_by_id(layout_recognizer)
            if layout_recognizer.lower().endswith("@mineru"):
                is_mineru = True
        except LookupError:
            pass
    if is_mineru:
        logging.info("Document %s selected MinerU unsplit-task mode with page size %s", doc["id"], MAXIMUM_TASK_PAGE_NUMBER)
    if doc["parser_id"] in ["one", "knowledge_graph", "resume"] or doc["parser_config"].get("toc_extraction", False) or is_mineru:
        page_size = MAXIMUM_TASK_PAGE_NUMBER
    page_ranges = doc["parser_config"].get("pages") or [(1, MAXIMUM_PAGE_NUMBER)]
    if doc["parser_id"] == "resume":
        # The resume parser ignores from_page and to_page, so every task parses the whole
        # file. Collapse the configured ranges into one range to keep a resume document at a single task.
        page_ranges = [(1, MAXIMUM_PAGE_NUMBER)]
    ranges = []
    for s, e in page_ranges:
        s -= 1
        s = max(0, s)
        e = min(e - 1, pages)
        for p in range(s, e, page_size):
            ranges.append((p, min(p + page_size, e)))
    return ranges


def _queue_tasks(doc: dict, bucket: str, name: str, priority: int, user_id: str | None = None, state: dict | None = None):
    """Create and queue document processing tasks.

    This function creates processing tasks for a document based on its type and configuration.
    It handles different document types (PDF, Excel, etc.) differently and manages task
    chunking and configuration. It also implements task reuse optimization by checking
    for previously completed tasks.

    Args:
        doc (dict): Document dictionary containing metadata and configuration.
        bucket (str): Storage bucket name where the document is stored.
        name (str): File name of the document.
        priority (int, optional): Priority level for task queueing (default is 0).
        user_id (str, optional): End-user identifier forwarded on embedding HTTP
            calls as the OpenAI ``user`` field. Stored on the Redis message only
            (Task rows have no ``user_id`` column).

    Note:
        - For PDF documents, tasks are created per page range based on configuration
        - For Excel documents, tasks are created per row range
        - Task digests are calculated for optimization and reuse
        - Previous task chunks may be reused if available
    """

    def new_task():
        return {
            "id": get_uuid(),
            "doc_id": doc["id"],
            "progress": 0.0,
            "from_page": 0,
            "to_page": MAXIMUM_TASK_PAGE_NUMBER,
            "begin_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }

    parse_task_array = []

    if doc["type"] == FileType.PDF.value:
        file_bin = settings.STORAGE_IMPL.get(bucket, name)
        pages = PdfParser.total_page_number(doc["name"], file_bin)
        for from_page, to_page in pdf_task_page_ranges(doc, pages or 0):
            task = new_task()
            task["from_page"] = from_page
            task["to_page"] = to_page
            parse_task_array.append(task)

    elif doc["parser_id"] == "table":
        file_bin = settings.STORAGE_IMPL.get(bucket, name)
        rn = RAGFlowExcelParser.row_number(doc["name"], file_bin)
        for i in range(0, rn, 3000):
            task = new_task()
            task["from_page"] = i
            task["to_page"] = min(i + 3000, rn)
            parse_task_array.append(task)
    else:
        parse_task_array.append(new_task())

    # Determine suffix based on parser_id (consistent with SAAS version line 444)
    suffix = "common" if doc["parser_id"] != "resume" else "resume"

    chunking_config = DocumentService.get_chunking_config(doc["id"])
    for task in parse_task_array:
        hasher = xxhash.xxh64()
        for field in sorted(chunking_config.keys()):
            if field == "parser_config":
                for k in ["raptor", "graphrag"]:
                    if k in chunking_config[field]:
                        del chunking_config[field][k]
            hasher.update(str(chunking_config[field]).encode("utf-8"))
        for field in ["doc_id", "from_page", "to_page"]:
            hasher.update(str(task.get(field, "")).encode("utf-8"))
        task_digest = hasher.hexdigest()
        task["digest"] = task_digest
        task["progress"] = 0.0
        task["priority"] = priority

    # RC-267 (T1, invariant 291): one strict read of the dataset gives the tasks' vision_generation stamp and the
    # reuse gate's settings. A failed read or a gone row refuses the queue (no guessed stamp; the reuse gate no
    # longer fails open, C-7).
    kb_state = KnowledgebaseService.get_vision_state(doc["kb_id"])
    if kb_state is None:
        raise LookupError(f"dataset {doc['kb_id']} not found")
    kb_parser_config, vision_generation = kb_state

    prev_tasks = TaskService.get_tasks(doc["id"])
    if prev_tasks:
        # Vision-enabled docs NEVER reuse prior task rows (all-or-nothing:
        # partial resume is meaningless for them). reuse_prev_task_chunks
        # trusts any prev row with progress==1.0 + matching digest WITHOUT
        # checking the index, so after any doc-wide wipe (mid-run failure
        # cleanup, settle-FAIL purge, cancel) a resume would mark the doc DONE
        # while the index holds only the re-executed window — observed live
        # 2026-07-02: DONE, chunk_num=685, but 19 text points covering pages
        # 265-276 of a ~540-page book. Non-vision docs keep upstream reuse.
        vision_doc = is_vision_enabled_for_doc(doc.get("parser_config"), kb_parser_config)
        if not vision_doc:
            for task in parse_task_array:
                reuse_prev_task_chunks(task, prev_tasks, chunking_config)
        TaskService.filter_delete([Task.doc_id == doc["id"]])
        pre_chunk_ids = []
        for pre_task in prev_tasks:
            if pre_task["chunk_ids"]:
                pre_chunk_ids.extend(pre_task["chunk_ids"].split())
        if pre_chunk_ids:
            tenant_index = search.index_name(chunking_config["tenant_id"])
            pre_chunk_ids.extend(_orphaned_mother_ids(doc["id"], chunking_config["tenant_id"], chunking_config["kb_id"], pre_chunk_ids))
            settings.docStoreConn.delete({"id": pre_chunk_ids}, tenant_index, chunking_config["kb_id"])
    # The document now holds exactly the reused tasks' chunks; move the knowledge
    # base totals with it (invariant 170).
    reused = [task_credit_totals(task) for task in parse_task_array if task["progress"] >= 1.0]
    DocumentService.reset_chunk_counts(doc["id"], sum(c for c, _ in reused), sum(t for _, t in reused))

    if not parse_task_array:
        # Nothing to parse (no readable pages, an empty page range, no rows).
        # Without task rows the settle loop never revisits the document, so it
        # would stay RUNNING forever; fail it now with the reason (invariant 170).
        DocumentService.update_by_id(
            doc["id"],
            {
                "run": TaskStatus.FAIL.value,
                "progress": -1,
                "progress_msg": f"{datetime.now().strftime('%H:%M:%S')} Nothing to parse: the document has no readable pages or rows in the configured range.",
            },
        )
        return

    # Every dict carries the stamp: bulk_insert_into_db builds its column list from the first dict's keys.
    for task in parse_task_array:
        task["vision_generation"] = vision_generation
    bulk_insert_into_db(Task, parse_task_array, True)
    if state is not None:
        state["rows_inserted"] = True

    unfinished_task_array = [task for task in parse_task_array if task["progress"] < 1.0]
    chunking_n = sum(1 for task in unfinished_task_array if not task.get("task_type"))
    queued_ids = set()
    try:
        # Fork (F-L-8): inside the handler, so a failure here settles the inserted,
        # never-queued rows failed instead of leaving them unfinished forever.
        DocumentService.begin2parse(doc["id"])
        if chunking_n > 0:
            assert seed_doc_chunking_counter(doc["id"], chunking_n), "Can't access Redis. Please check the Redis' status."
        llm_user_id = normalize_llm_user_id(user_id) or normalize_llm_user_id(doc.get("llm_user_id"))
        for unfinished_task in unfinished_task_array:
            message = dict(unfinished_task)
            if llm_user_id:
                # Redis-only: Task rows have no user_id column. The worker copies
                # this onto the in-memory task and installs it as LLM request context
                # so embedding HTTP calls can forward OpenAI ``user``.
                message["user_id"] = llm_user_id
            assert REDIS_CONN.queue_product(settings.get_svr_queue_name(priority, suffix), message=message), "Can't access Redis. Please check the Redis' status."
            queued_ids.add(unfinished_task["id"])
    except Exception as e:
        abort_doc_chunking_counter(doc["id"])
        # No worker will ever pick up the rows that never reached the queue.
        # Settle them failed so the document FAILs (and purges) once any queued
        # siblings finish, instead of staying RUNNING forever (invariant 170).
        unqueued_ids = [task["id"] for task in unfinished_task_array if task["id"] not in queued_ids]
        if unqueued_ids:
            TaskService.model.update(progress=-1, progress_msg=f"Task could not be queued: {e}").where(TaskService.model.id.in_(unqueued_ids)).execute()
        raise


def reuse_prev_task_chunks(task: dict, prev_tasks: list[dict], chunking_config: dict):
    """Attempt to reuse chunks from previous tasks for optimization.

    This function checks if chunks from previously completed tasks can be reused for
    the current task, which can significantly improve processing efficiency. It matches
    tasks based on page ranges and configuration digests.

    Args:
        task (dict): Current task dictionary to potentially reuse chunks for.
        prev_tasks (list[dict]): List of previous task dictionaries to check for reuse.
        chunking_config (dict): Configuration dictionary for chunk processing.

    Returns:
        int: Number of chunks successfully reused. Returns 0 if no chunks could be reused.

    Note:
        Chunks can only be reused if:
        - A previous task exists with matching page range and configuration digest
        - The previous task was completed successfully (progress = 1.0)
        - The previous task has valid chunk IDs
    """
    idx = 0
    while idx < len(prev_tasks):
        prev_task = prev_tasks[idx]
        if prev_task.get("from_page", 0) == task.get("from_page", 0) and prev_task.get("digest", 0) == task.get("digest", ""):
            break
        idx += 1

    if idx >= len(prev_tasks):
        return 0
    prev_task = prev_tasks[idx]
    if prev_task["progress"] < 1.0 or not prev_task["chunk_ids"]:
        return 0
    task["chunk_ids"] = prev_task["chunk_ids"]
    task["progress"] = 1.0
    if "from_page" in task and "to_page" in task and int(task["to_page"]) - int(task["from_page"]) >= 10**6:
        task["progress_msg"] = f"Page({int(task['from_page']) + 1}~{int(task['to_page'])}): "
    else:
        task["progress_msg"] = ""
    task["progress_msg"] = " ".join([datetime.now().strftime("%H:%M:%S"), task["progress_msg"], "Reused previous task's chunks."])
    # The reused chunks stay counted: carry what the previous task credited.
    task["chunk_credit"] = dict(prev_task.get("chunk_credit") or {})
    prev_task["chunk_ids"] = ""

    return task_credit_totals(task)[0]


def task_credit_totals(task: dict) -> tuple[int, int]:
    """Chunks and tokens a task row has credited to its document. Rows written
    before invariant 170 carry no credit; their chunk count is the number of
    recorded chunk ids and their tokens are unknown."""
    credit = task.get("chunk_credit") or {}
    if credit:
        return sum(int(c) for c, _ in credit.values()), sum(int(t) for _, t in credit.values())
    return len((task.get("chunk_ids") or "").split()), 0


def _orphaned_mother_ids(doc_id: str, tenant_id: str, kb_id: str, deleted_ids: list[str]) -> list[str]:
    """Mother chunks that only the deleted chunks point at.

    Mother chunks are written beside a task's chunks but are not in its recorded
    ids, so deleting those ids alone leaves the mothers behind. A mother still
    referenced by a surviving (reused) chunk is kept; a re-run task re-writes
    the mothers it needs (invariant 170)."""
    deleted = set(deleted_ids)
    deleted_moms, kept_moms = set(), set()
    # doc_id is always present, so every row comes back and paging cannot stop
    # early on a page where few rows carry a mom_id.
    for chunk in settings.retriever.chunk_list(doc_id, tenant_id, [kb_id], fields=["doc_id", "mom_id"], retrieve_all=True):
        mom_id = chunk.get("mom_id")
        if mom_id:
            (deleted_moms if chunk.get("id") in deleted else kept_moms).add(mom_id)
    return sorted(deleted_moms - kept_moms - deleted)


def cancel_all_task_of(doc_id):
    abort_doc_chunking_counter(doc_id)
    for t in TaskService.query(doc_id=doc_id):
        try:
            REDIS_CONN.set(f"{t.id}-cancel", "x")
        except Exception as e:
            logging.exception(e)


def cancel_non_ingestion_tasks_of(doc_id):
    """Cancel only this doc's NON-ingestion tasks (artifact_enrichment, per-doc
    raptor, …) via the Redis cancel flag.

    Unlike ``cancel_all_task_of`` this does NOT abort the doc chunking counter
    and does NOT touch the settled ingestion (parse) task rows. Used when a user
    stops/cancels a DONE document whose only in-flight work is additive
    (artifact-enrichment slice 3a): the parse and its chunks must survive.
    """
    for t in TaskService.query(doc_id=doc_id):
        if is_document_ingestion_task(t.task_type):
            continue
        try:
            REDIS_CONN.set(f"{t.id}-cancel", "x")
        except Exception as e:
            logging.exception(e)


# The lifetime every Python cancel writer gives the flag: `RedisDB.set`'s default `exp` (pinned equal). The executor's
# CancelFlagKeeper re-arms a held task's flag to this TTL so it outlives any phase without a cancel check (invariant 307).
CANCEL_FLAG_TTL_SECONDS = 3600


def cancel_flag_key(task_id) -> str:
    """The Redis key a cancel writer sets and `has_canceled` reads."""
    return f"{task_id}-cancel"


def has_canceled(task_id):
    try:
        if REDIS_CONN.get(cancel_flag_key(task_id)):
            logging.info(f"Task: {task_id} has been canceled")
            return True
    except Exception as e:
        logging.exception(e)
    return False


def queue_dataflow(
    tenant_id: str,
    flow_id: str,
    task_id: str,
    doc_id: str = CANVAS_DEBUG_DOC_ID,
    file: dict = None,
    priority: int = 0,
    rerun: bool = False,
    user_id: str | None = None,
) -> tuple[bool, str]:

    task = dict(
        id=task_id,
        doc_id=doc_id,
        from_page=0,
        to_page=MAXIMUM_TASK_PAGE_NUMBER,
        task_type="dataflow" if not rerun else "dataflow_rerun",
        priority=priority,
        begin_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    )
    kb_id = None
    if doc_id not in [CANVAS_DEBUG_DOC_ID, GRAPH_RAPTOR_FAKE_DOC_ID]:
        # RC-267 (T2, invariant 291): stamp the dataset's vision_generation, read strictly BEFORE any change: a
        # failed read or a gone row refuses the queue. Canvas debug has no dataset and keeps the default 0.
        kb_id = DocumentService.get_knowledgebase_id(doc_id)
        vision_generation = KnowledgebaseService.get_vision_generation(kb_id) if kb_id else None
        if vision_generation is None:
            raise LookupError(f"dataset of document {doc_id} not found")
        task["vision_generation"] = vision_generation
        TaskService.model.delete().where(TaskService.model.doc_id == doc_id).execute()
        DocumentService.begin2parse(doc_id)
    bulk_insert_into_db(model=Task, data_source=[task], replace_on_conflict=True)

    task["kb_id"] = kb_id if kb_id is not None else DocumentService.get_knowledgebase_id(doc_id)
    task["tenant_id"] = tenant_id
    task["dataflow_id"] = flow_id
    task["file"] = file
    llm_user_id = normalize_llm_user_id(user_id)
    if llm_user_id:
        task["user_id"] = llm_user_id

    if not REDIS_CONN.queue_product(settings.get_svr_queue_name(priority, "common"), message=task):
        return False, "Can't access Redis. Please check the Redis' status."

    return True, ""
