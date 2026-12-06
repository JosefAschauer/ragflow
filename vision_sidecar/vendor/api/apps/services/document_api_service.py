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
import logging
from datetime import datetime

from api.db.db_models import DB, Document, Task
from api.db.services.document_counter_service import release_reparse_counters
from api.db.services.document_service import DocumentService, merge_parser_config
from api.db.services.file2document_service import File2DocumentService
from api.db.services.file_service import FileService
from api.db.services.knowledgebase_service import KnowledgebaseService
from api.db.services.task_service import TaskService, is_document_ingestion_task
from api.utils import validation_utils
from common import settings
from common.constants import TaskStatus
from common.time_utils import current_timestamp, datetime_format
from api.utils.api_utils import deep_merge, get_error_data_result, server_error_response, get_parser_config
from api.utils.validation_utils import UpdateDocumentReq
from rag.nlp import rag_tokenizer, search
from rag.utils.chunk_identity import MOTHER_KIND_FIELD


def flatten_document_parser_config_ext(parser_config):
    """Fork (F-SET-6): fold a literal `ext` envelope into the top level, as the dataset
    path does (_flatten_parser_config_ext). The executor reads top-level keys only, so a
    stored `ext` was dead, and could disagree with them. Top-level values win."""
    flat = dict(parser_config or {})
    ext = flat.pop("ext", None)
    if isinstance(ext, dict):
        flat = {**ext, **flat}
    return flat


def merge_document_parser_config(existing, submitted, validated_ext=None):
    """Merge a partial document parser update without dropping stored knobs."""

    incoming = dict(submitted or {})
    submitted_ext = incoming.pop("ext", None)
    # The submitted envelope's values are this request's choice: they override the
    # stored top level, unlike a stored legacy `ext`.
    incoming.update(validated_ext if validated_ext is not None else (submitted_ext if isinstance(submitted_ext, dict) else {}))
    return deep_merge(flatten_document_parser_config_ext(existing), incoming)


def update_document_name_only(document_id, req_doc_name):
    """
    Update document name only (without validation).
    :param document_id: id (string) of the document
    :param req_doc_name: new name (string) from request for the document
    :return: None if all are good; otherwise returns the error message in the JSON format
    """
    if not DocumentService.update_by_id(document_id, {"name": req_doc_name}):
        return get_error_data_result(message="Database error (Document rename)!")

    informs = File2DocumentService.get_by_document_id(document_id)
    if informs:
        e, file = FileService.get_by_id(informs[0].file_id)
        if e and file:
            FileService.update_by_id(file.id, {"name": req_doc_name})
    # Add logic to update index - refer to rename method in document_app.py
    tenant_id = DocumentService.get_tenant_id(document_id)
    title_tks = rag_tokenizer.tokenize(req_doc_name)
    es_body = {
        "docnm_kwd": req_doc_name,
        "title_tks": title_tks,
        "title_sm_tks": rag_tokenizer.fine_grained_tokenize(title_tks),
    }
    ok, doc = DocumentService.get_by_id(document_id)
    if not ok:
        return get_error_data_result(message=f"Not able to find document by id:{document_id}")
    if settings.docStoreConn.index_exist(search.index_name(tenant_id), doc.kb_id):
        settings.docStoreConn.update(
            {"doc_id": document_id},
            es_body,
            search.index_name(tenant_id),
            doc.kb_id,
        )
    return None


def update_chunk_method(req, doc, tenant_id, remove_keys=None, carry_config=True, deferred_defaults=None):
    """
    Update chunk method only (without validation).

    Updates the chunk method and parser configuration for a document,
    and resets the document's progress if the chunk method changes.
    Also clears existing chunks from the document store if the method changes.

    RC-120 (invariant 232): a reset here carries the config write (the PATCH's merged
    ``parser_config`` with its ``remove_keys``, or the method defaults) into its locked last step,
    so a failed reset leaves the old config and a retry plans it again. ``carry_config=False``:
    the PATCH resets again after this one, and that last reset carries the write.

    Args:
        req: The request dictionary containing chunk_method and parser_config.
        doc: The document model from the database.
        tenant_id: The tenant ID for the document store.
        remove_keys: The PATCH's config keys to delete (reset keys, a legacy ``ext``).
        carry_config: Whether this function's reset carries the config write.
        deferred_defaults: When given and nothing resets, the method-defaults write is appended here as
            ``(config, remove_keys)`` for the caller to make after its other writes, instead of made now.

    Returns:
        None if successful, or an error result dictionary if failed.
    """
    defaults_only = not req.get("parser_config")
    if defaults_only:
        # Fork (F-SET-1): add the new method's defaults only for keys the document does
        # not have. Writing the defaults over the stored config reset vision, layout,
        # chunk size, RAPTOR and GraphRAG to method defaults on any chunk_method PATCH.
        defaults = get_parser_config(req["chunk_method"], None) or {}
        req["parser_config"] = deep_merge(defaults, flatten_document_parser_config_ext(doc.parser_config))
        remove_keys = ["ext"] if "ext" in (doc.parser_config or {}) else None
    carry = {"parser_config": req["parser_config"], "remove_keys": remove_keys} if carry_config else {}
    resets = doc.parser_id.lower() != req["chunk_method"].lower() or bool(doc.pipeline_id)
    if doc.parser_id.lower() != req["chunk_method"].lower():
        # if chunk method changed, reset document for reparse
        result = reset_document_for_reparse(doc, tenant_id, parser_id=req["chunk_method"], pipeline_id="", **carry)
        if result:
            return result
    elif doc.pipeline_id:
        # An explicit chunk method selects the direct parser path. Clear the
        # previous pipeline even when the parser method itself is unchanged.
        result = reset_document_for_reparse(doc, tenant_id, pipeline_id="", **carry)
        if result:
            return result
    if defaults_only and not resets:
        if deferred_defaults is not None:
            deferred_defaults.append((req["parser_config"], remove_keys))
        else:
            DocumentService.update_parser_config(doc.id, req["parser_config"], remove_keys=remove_keys)
    return None


def reparse_block_reason(doc, rows):
    """The reparse precondition as a pure predicate over a document and its task rows: the refusal message when
    the prior parse is still active or being cleaned, else None. No database access, so the reset can apply it
    inside its transaction to rows it read there (C3, invariant 317)."""
    if str(doc.run) in (TaskStatus.RUNNING.value, TaskStatus.SCHEDULE.value) or (
        str(doc.run) in (TaskStatus.FAIL.value, TaskStatus.CANCEL.value) and rows
    ):
        return f"Document {doc.id}: the prior parse is still active or being cleaned; stop it and wait before reparsing."
    return None


def reparse_blocked(doc):
    """The reparse precondition: an error result when the prior parse is still active or
    being cleaned, else None. Callers check it before their first write (F-SET-10)."""
    if reason := reparse_block_reason(doc, list(TaskService.query(doc_id=doc.id))):
        return get_error_data_result(message=reason)
    return None


def _reset_run_and_delete_rows(doc):
    """C3 (invariant 317), the reset's first write: one transaction that locks the document's task rows (FOR UPDATE
    on the non-unique ``doc_id`` index, so the gap is locked too and no row of the document can be inserted until
    commit), then the document row; re-applies the reparse precondition to the fresh row and rows; refuses while an
    ingestion row is in flight (its worker would write into the stores this reset wipes and never notice its row was
    gone); then writes ``run=UNSTART`` and deletes the rows read. Task rows before the document: the order
    ``credit_task_chunks`` takes them, so a credit in flight makes this wait, never a cycle.

    Returns None, or an error result with nothing written. A database error rolls everything back and propagates."""
    with DB.atomic():
        rows = list(Task.select(Task.id, Task.task_type, Task.progress).where(Task.doc_id == doc.id).for_update())
        fresh = Document.select(Document.id, Document.run).where(Document.id == doc.id).for_update().first()
        if fresh is None:
            return get_error_data_result(message="document not found")
        if reason := reparse_block_reason(fresh, rows):
            return get_error_data_result(message=reason)
        if any(is_document_ingestion_task(t.task_type) and 0 <= (t.progress or 0) < 1 for t in rows):
            return get_error_data_result(
                message=f"Document {doc.id}: a parse of this document is still in flight; stop it and wait before reparsing."
            )
        if not DocumentService.update_by_id_in_transaction(
            doc.id, {"progress": 0, "progress_msg": "", "run": TaskStatus.UNSTART.value}
        ):
            return get_error_data_result(message="document not found")
        DocumentService.delete_task_rows_in_transaction([t.id for t in rows])
    return None


def _write_reset_fields(doc, *, parser_id=None, pipeline_id=None, parser_config=None, remove_keys=None):
    """The reset's last step (RC-120, invariant 232): one transaction locks the row, checks ``run == UNSTART`` and
    writes every planner-read field in one UPDATE. Runs even with nothing to write (the check alone).

    Lock-and-check, not ``WHERE run = UNSTART`` with a row count: on MySQL ``execute()`` returns changed rows, so
    re-writing an unchanged value would look like a started parse."""
    fields = {k: v for k, v in (("parser_id", parser_id), ("pipeline_id", pipeline_id)) if v is not None}
    with DB.atomic():
        fresh = Document.select().where(Document.id == doc.id).for_update().first()
        if fresh is None:
            return get_error_data_result(message="document not found")
        if str(fresh.run) != TaskStatus.UNSTART.value:
            return get_error_data_result(message=f"Document {doc.id}: a parse started during the reset; stop it and retry.")
        if parser_config or remove_keys:
            fields["parser_config"] = merge_parser_config(dict(fresh.parser_config or {}), parser_config, remove_keys)
        if fields:
            fields["update_time"] = current_timestamp()
            fields["update_date"] = datetime_format(datetime.now())
            Document.update(**fields).where(Document.id == doc.id).execute()
    return None


def reset_document_for_reparse(doc, tenant_id, parser_id=None, pipeline_id=None, parser_config=None, remove_keys=None):
    """
    Reset document for reparsing.

    Resets the document's progress, clears its chunks, vision points and metadata, writes the new
    parser_id / pipeline_id / parser_config, and removes chunk images.

    RC-120 (invariant 232): every field a retry's planner reads (``parser_id``, ``pipeline_id``,
    ``parser_config``) is written LAST, after every fallible cleanup, in one transaction that locks the
    row and checks it is still UNSTART. A failure anywhere before it leaves the old values, so a retry
    plans the same reset again; a parse that started during the reset is refused, not overwritten.
    ``run=UNSTART`` is still written first, so a failed reset stays visible as unparsed; C3 (invariant 317): in the
    same transaction as the task-row delete, refused while an ingestion row is in flight.

    Args:
        doc: The document model from the database.
        tenant_id: The tenant ID for the document store.
        parser_id: Optional new parser_id (chunk method). If None, keeps existing.
        pipeline_id: Optional new pipeline_id. If None, keeps existing.
        parser_config: Optional config merged over the locked row's (``merge_parser_config``).
        remove_keys: Optional top-level config keys deleted after that merge (F-SET-6/12).

    Returns:
        None if successful, or an error result dictionary if failed.
    """

    if error := reparse_blocked(doc):
        return error

    # C3 (invariants 317, 219): step B split around the first write. The lease holder is flagged first (Redis, best
    # effort, outside the transaction); the task rows are deleted in the same transaction as the UNSTART write, before
    # any store wipe, so no settle tick can finish the reset document DONE over the emptied stores.
    DocumentService.flag_lease_holder_for_reparse(doc)
    try:
        error = _reset_run_and_delete_rows(doc)
    except Exception:
        logging.exception("C3: the reset of document %s rolled back before any store delete", doc.id)
        return get_error_data_result(message=f"Document {doc.id}: the reset could not start; nothing was changed, retry.")
    if error:
        return error

    # Release the document's chunk/token/duration counters from the knowledgebase
    # aggregate under a row lock before clearing the chunks. release_reparse_counters
    # guards the zero case internally, so the doc-store cleanup below still runs for
    # pipeline compilation rows that exist even when token_num is zero.
    try:
        release_reparse_counters(doc.id)
    except LookupError:
        return get_error_data_result(message="Document not found!")
    index_name = search.index_name(tenant_id)
    if settings.docStoreConn.index_exist(index_name, doc.kb_id):
        settings.docStoreConn.delete({"doc_id": doc.id}, index_name, doc.kb_id)

    # Vision points are independent of text counters. Image-only documents can
    # have zero tokens while still owning sidecar vectors that must not survive
    # a parser or pipeline change. RC-267: the dataset's current generation (plus legacy); one read for both deletes.
    vision_generation = KnowledgebaseService.get_vision_generation(doc.kb_id)
    DocumentService.delete_vision_points_by_doc_id(
        doc.id,
        tenant_id,
        doc.kb_id,
        raise_on_error=True,
        generation=vision_generation,
    )

    from api.db.services.doc_metadata_service import DocMetadataService
    if DocMetadataService.delete_document_metadata(doc.id, doc.kb_id, tenant_id) is False:
        return get_error_data_result(message="Failed to clean document metadata before reparsing.")

    if error := _write_reset_fields(doc, parser_id=parser_id, pipeline_id=pipeline_id,
                                    parser_config=parser_config, remove_keys=remove_keys):
        return error

    # Delete chunk images
    try:
        DocumentService.delete_chunk_images(doc, tenant_id, generation=vision_generation)
    except Exception as e:
        logging.error(f"error when delete chunk images:{e}")
    return None


def update_document_status_only(status: int, doc, kb):
    """
    Update document status only (without validation).

    Updates the enabled/disabled status of a document and updates
    the corresponding index in the document store.

    Args:
        status: The new status value (0 for disabled, 1 for enabled).
        doc: The document model from the database.
        kb: The knowledge base model.

    Returns:
        None if successful, or an error result dictionary if failed.
    """
    try:
        if doc.status is None or (int(doc.status) != status):
            if not DocumentService.update_by_id(doc.id, {"status": str(status)}):
                return get_error_data_result(message="Database error (Document update)!")
        # Fork (F-V-2): the stores are (re)applied even when the stored status already
        # matches, so a retry after a failed store step reconciles instead of returning
        # success over stale points; a store failure is an error, not ignored.
        if error := apply_document_availability_to_stores(doc.id, kb.tenant_id, doc.kb_id, status):
            return get_error_data_result(message=error)
        return None
    except Exception as e:
        return server_error_response(e)


# Fork (F-T-1): rows a document toggle must never touch. The TOC row is stored at
# available_int 0 (it is read by doc_id + toc_kwd, never retrieved as evidence), and
# compiled products keep their own availability. Parent rows (invariant 227) carry a dense vector and stay at 0.
DOCUMENT_TOGGLE_EXCLUDED_FIELDS = ["compile_kwd", "toc_kwd", MOTHER_KIND_FIELD]


def apply_document_availability_to_stores(doc_id, tenant_id, kb_id, status):
    """Set a document's text and vision availability; an error message when a store fails."""
    text_updated = settings.docStoreConn.update(
        {"doc_id": doc_id, "must_not": {"exists": DOCUMENT_TOGGLE_EXCLUDED_FIELDS}},
        {"available_int": status},
        search.index_name(tenant_id),
        kb_id,
    )
    if text_updated is False:
        return "Text index updating failure (document availability); retry to reconcile."
    if not DocumentService.update_vision_doc_availability(doc_id, tenant_id, kb_id, status, generation=KnowledgebaseService.get_vision_generation(kb_id)):
        return "Vision index updating failure (document availability); retry to reconcile."
    return None


def validate_document_update_fields(update_doc_req: UpdateDocumentReq, doc, req):
    """
    Validate document update fields in a single method.

    Performs comprehensive validation of all document update fields,
    including immutable fields, document name, and chunk method.

    Args:
        update_doc_req: The validated update document request.
        doc: The document model from the database.
        req: The original request dictionary.

    Returns:
        A tuple of (error_message, error_code) if validation fails,
        or (None, None) if validation passes.
    """
    # Validate immutable fields
    error_msg, error_code = validation_utils.validate_immutable_fields(update_doc_req, doc)
    if error_msg:
        return error_msg, error_code

    # Validate document name if present
    if "name" in req and req["name"] != doc.name:
        docs_from_name = DocumentService.query(name=req["name"], kb_id=doc.kb_id)
        error_msg, error_code = validation_utils.validate_document_name(req["name"], doc, docs_from_name)
        if error_msg:
            return error_msg, error_code

    # Validate chunk method if present
    if "chunk_method" in req:
        error_msg, error_code = validation_utils.validate_chunk_method(doc, req["chunk_method"])
        if error_msg:
            return error_msg, error_code

    return None, None


def map_doc_keys(doc):
    """
    Rename document keys to match API response format.

    Converts internal document model field names to the external API
    response field names (e.g., 'chunk_num' -> 'chunk_count').

    Args:
        doc: The document model from the database.

    Returns:
        A dictionary with renamed keys for API response.
    """
    renamed_doc = _process_key_mappings(doc)
    if "run" in renamed_doc.keys():
        renamed_doc = _process_run_mapping(renamed_doc, renamed_doc["run"])
    return renamed_doc


def map_doc_keys_with_run_status(doc, run_status):
    """
    Map document keys to match API response format.

    Converts internal document model field names to the external API
    response field names (e.g., 'chunk_num' -> 'chunk_count').

    Args:
        doc: The document model from the database OR a dictionary.
        run_status: Optional explicit run status value. If not provided:
            - If doc has 'run' field, it will be mapped using run_mapping
            - Otherwise, 'run' will be set to 'UNSTART' (for new uploads)

    Returns:
        A dictionary with renamed keys for API response.
    """
    renamed_doc = _process_key_mappings(doc)
    renamed_doc = _process_run_mapping(renamed_doc, run_status)
    return renamed_doc


def _process_key_mappings(doc):
    """
    Map document keys to match API response format.

    Converts internal document model field names to the external API
    response field names (e.g., 'chunk_num' -> 'chunk_count').

    Args:
        doc: The document model from the database OR a dictionary.

    Returns:
        A dictionary with renamed keys for API response.
    """
    key_mapping = {
        "chunk_num": "chunk_count",
        "kb_id": "dataset_id",
        "token_num": "token_count",
        "parser_id": "chunk_method",
    }

    # Handle both dict and model input
    items = doc.to_dict().items() if hasattr(doc, "to_dict") else doc.items()

    renamed_doc = {}
    for key, value in items:
        new_key = key_mapping.get(key, key)
        renamed_doc[new_key] = value
    return renamed_doc


def _process_run_mapping(doc, run_status):
    """
    Map document keys to match API response format.

    Args:
        doc: The document model from the database OR a dictionary.
        run_status: Optional explicit run status value.
        If provided, 'run' field of doc will be set to run_status.
        If not provided, 'run' will be set to 'UNSTART' (for new uploads)

    Returns:
        A dictionary with renamed keys for API response.
    """
    run_mapping = {status.value: status.name for status in TaskStatus}

    # Handle run field
    if run_status is None or str(run_status) not in run_mapping:
        run_status = TaskStatus.UNSTART.value

    doc["run"] = run_mapping[str(run_status)]
    return doc
