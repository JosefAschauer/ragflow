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
import html
import json
import logging
import math
import re
import time
import uuid

from copy import deepcopy
from rag.advanced_rag.agentic_rag import RAGTools

logger = logging.getLogger(__name__)
from datetime import datetime, timezone
from contextlib import aclosing
from functools import partial
from timeit import default_timer as timer
from langfuse import Langfuse, propagate_attributes
from peewee import fn
from api.db.services.answer_faithfulness import render_faithfulness_notice, revise_unfaithful_answer, verify_answer_faithfulness
from api.db.services.evidence_contract import citation_vocabulary, enforce_citation_vocabulary, validate_figure_bindings
from api.db.services.citation_attribution import CLAIM_ANCHOR_RE, align_citations_to_claims, attribute_answer_claims, preserve_artifact_labels, resolve_locator_citations
from api.db.services.evidence_allocator import EvidenceAllocationCandidate, allocate_evidence
from api.db.services.file_service import FileService
from common.constants import LLMType, ParserType, StatusEnum
from api.db.db_models import DB, Dialog
from api.db.services.common_service import CommonService
from api.db.services.doc_metadata_service import DocMetadataService
from api.db.services.knowledgebase_service import KnowledgebaseService
from api.db.services.langfuse_service import TenantLangfuseService
from api.db.services.llm_service import LLMBundle, resolve_llm_setting
from api.db.services.reference_payload import citation_text_for_chunk, sanitize_reference_for_persistence
from api.db.services.user_service import TenantService
from common.metadata_utils import apply_meta_data_filter
from common.misc_utils import cancel_and_wait
from common.llm_call_kind import call_kind, call_kind_stream, trace_enabled, trace_record
from api.utils.reference_metadata_utils import (
    enrich_chunks_with_document_metadata,
    resolve_reference_metadata_preferences,
)
from api.db.joint_services.tenant_model_service import (
    get_model_config_by_id,
    get_model_config_by_type_and_name,
    get_model_config_from_provider_instance,
    get_tenant_default_model_by_type,
    resolve_model_config,
    resolve_model_type,
)
# Imported for module-namespace access (tests patch dialog_service.TenantLLMService);
# runtime model resolution uses the provider-instance helpers above.
from api.db.services.tenant_llm_service import TenantLLMService  # noqa: F401
from api.db.services.vision_toggles import load_toggle_state
from common.time_utils import current_timestamp, datetime_format
from common.text_utils import normalize_arabic_digits
from common.text_repetition import trim_runaway
from rag.advanced_rag.knowlege_compile.mind_map_extractor import MindMapExtractor
from rag.advanced_rag import DeepResearcher
from rag.app.tag import label_question
from rag.nlp.search import index_name
from api.db.services.evidence_units import evidence_units as build_evidence_units, pack_condensed_blocks
from api.db.services.evidence_units import (
    close_over_units, first_units, pack_prior_units, prior_units, unit_index_map, window_units,
)
from api.db.services.section_evidence import (
    OutlineCatalog, assemble_section_groups, group_completeness, render_unresolved_note, render_unresolved_reply,
    resolve_section_references, unresolved_reference_items,
    delivery_completeness, delivery_unit_items, member_image_states, render_delivery_note, render_delivery_reply,
    render_repetition_notice, unit_labels,
    worst_case_delivery_note,
)
from rag.utils.sections import SECTION_GROUP_KEY, chunk_id
from rag.utils.vision_rag import VISION_SOURCE_CHUNK_IDS_FIELD, is_vision_enabled  # noqa: F401 - module attribute used by tests
from rag.utils.vision_rag import vision_grounding_budget_mode, vision_rerank_min_relative
from rag.utils.vision_rag import vision_grounding_topk as resolve_region_budget
from rag.utils.vision_rag import vision_grounding_max_completion_tokens, vision_grounding_request_timeout_seconds
from rag.prompts.generator import chunks_format, citation_prompt, cross_languages, kb_prompt, keyword_extraction, \
    classify_answer_shape, get_value, \
    PROMPT_JINJA_ENV, ASK_SUMMARY, VISION_SYMBOL_FORMATTING_PROMPT, \
    VISION_MULTIMODAL_GROUNDING_PROMPT, VISION_GROUNDED_ANSWER_PROMPT, GROUNDED_EVIDENCE_WITH_PRIOR_PROMPT, \
    derive_prompt_budget, observed_prompt_ratio, record_prompt_ratio_from_model, \
    reduce_history_to_fit, counted_prompt_tokens, prompt_payload_tokens, \
    longest_prefix_under_budget, partition_evidence_windows, merge_window_answers, \
    KNOWLEDGE_SEPARATOR, IMAGE_TOKEN_RESERVE
from common.token_utils import num_tokens_from_string
from rag.nlp import rag_tokenizer  # noqa: F401 - module attribute used by SQL-source tests
from rag.utils.web_search_conn import create_web_search_provider, has_web_search_provider
from rag.utils.tts_cache import synthesize_text
from common.string_utils import remove_redundant_spaces
from common import settings
from rag.utils import gaussdb_text_to_sql

def _resolve_reference_metadata(config, request_payload=None):
    return resolve_reference_metadata_preferences(request_payload or {}, config)

def _enrich_chunks_with_document_metadata(chunks, metadata_fields=None):
    enrich_chunks_with_document_metadata(chunks, metadata_fields)

def _chunk_kb_id_for_doc(row_dict, kb_ids, doc_id):
    if len(kb_ids or []) == 1:
        return kb_ids[0]
    return row_dict.get("kb_id") or row_dict.get("kb_id_kwd")
# Multi-turn follow-up helpers — chat-layer logic, applies to both text and vision.
from api.db.services.follow_up import (  # noqa: F401 — re-exported for callers
    _anchored_doc_ids,
    _compute_prior_weight,
    _PRIOR_WEIGHT_FLOOR,
    _prior_image_ids,
    build_follow_up_plan,
    build_kbinfos_from_prior_state,
    build_turn_state,
    carry_forward_prior_chunks,
    EvidenceLedger,
    build_locator_index,
    enforce_follow_up_prompt_candidates,
    follow_up_retrieval_questions,
    load_prior_turn_state,
    resolve_plan_prior_chunks,
)

# Vision RAG pipeline helpers — extracted to reduce file size and rebase conflicts.
from api.db.services.vision_pipeline import (  # noqa: F401 — re-exported for callers
    extend_with_continuation_chunks,
    relevance_sized_region_budget,
    admit_units,
    admit_units_single_call,
    enumerate_unit_specs,
    fallback_run_blocks,
    member_stored_text,
    render_unit_locator,
    split_indexed_blocks,
    unit_locator_cost,
    GROUNDING_TIMEOUT_ERROR_PREFIX,
    _assess_prompt_evidence,
    _async_multimodal_chat,
    _best_locator_excerpt,
    _build_prompt_image_specs,
    _chunk_page_num,
    _chunk_visual_scope,
    _clean_multimodal_grounded_text,
    _contains_domain_symbols,
    _dedupe_repetitive_answer,
    _dedupe_repetitive_sentences,
    _normalize_markdown_structure,
    _detect_symbol_domains,
    _derived_vision_page_image_id,
    _domain_answer_guidance,
    _domain_professional_style_suffix,
    _expand_query_with_symbols,
    expand_vision_hits,
    _extract_page_num,
    _factual_continuation_cluster,
    _fetch_source_chunk_fields,
    _fetch_page_frames,
    _fetch_source_chunk_payloads_for_specs,
    _fallback_answer_markers,
    _hydrate_group_members,
    _format_domain_symbols,
    _fuse_retrieval_chunks,
    _has_image_eligible_evidence,
    _image_eligible_chunk_indices,
    _index_grounded_evidence,
    _normalize_int,
    _parse_grounded_regions,
    _is_passage_extraction_query,
    _join_locator_sections_preserving_secondary,
    _llm_generation_config,
    _locator_sections_within_budget,
    _locator_text_for_grounder,
    _merge_grounded_parts,
    _INDEXED_EVIDENCE_HEADER_RE,
    _merge_chunk_lists,
    _merge_doc_aggs,
    _multimodal_answer_mode,
    _multimodal_evidence_summary,
    _multimodal_final_answer_enabled,
    _multimodal_grounding_failure_answer,
    _multimodal_generation_config,
    _bound_grounding_gen_conf,
    _multimodal_image_budget,
    _multimodal_image_limit,
    _multimodal_insufficient_visible_evidence,
    _multimodal_locator_text_budget,
    _mixed_locator_token_budgets,
    _grounding_image_limit_for,
    _parse_grounding_image_limit,
    _record_grounding_image_limit,
    _MULTIMODAL_MAX_PAGES_PER_CHUNK,
    _GROUNDING_BATCH_RETRY_ATTEMPTS,
    _GROUNDING_COLD_START_IMAGE_CAP,
    _GROUNDING_IMAGE_LIMIT_MAX_ATTEMPTS,
    _multimodal_locator_text_from_source_chunks,
    _multimodal_model_uses_chat_messages,
    _multimodal_prefers_source_chunk_crops,
    _multimodal_source_chunk_ids,
    _multimodal_supporting_text,
    _needs_symbol_sensitive_expansion,
    _page_image_doc_ids_for_chunks,
    _pages_per_chunk,
    _prior_anchor_pages,
    _prior_doc_ids,
    _prior_reference_chunks,
    _prompt_image_ids,
    _query_terms,
    _resolve_answer_model,
    _resolve_dialog_model_config,
    _resolve_grounder_model,
    _resolved_prompt_image_ids,
    _retrieval_prefers_visual_expansion,
    _sanitize_system_prompt,
    _section_page_cluster,
    _section_page_cluster_from_payloads,
    _select_prompt_evidence,
    catalog_candidate,
    _selected_prompt_image_ids,
    _should_collapse_children_to_parents,
    _should_run_vision_answer_expansion,
    _source_chunk_crop_bbox,
    _strip_fallback_answer_text,
    _text_only_chunk_indices,
    _text_only_locator_blocks,
    _trace_spec_keys,
    _structural_prompt_selection_mode,
    _topic_page_cluster,
    _top_visual_hits_for_expansion,
    _visual_hit_key,
    _visual_hits,
)
from api.db.services.grounding_fragments import (
    ERROR as FRAGMENT_ERROR,
    IMAGE_LIMIT as FRAGMENT_IMAGE_LIMIT,
    NO_IMAGES as FRAGMENT_NO_IMAGES,
    OK as FRAGMENT_OK,
    PARSE_EMPTY as FRAGMENT_PARSE_EMPTY,
    TIMEOUT as FRAGMENT_TIMEOUT,
    CallOutcome,
    RouteError,
    RouteMachine,
    aggregate,
    cut_fragments,
    fragment_text_items,
    pack_fragments,
    single_fits,
    single_fragment,
    units_within_budget,
)
from api.db.services.grounding_waves import load_fragment_images, run_frag

# Invariant 231 (B2b-2a, W0): the fragmented route's page clause. True = U-P: a prose member of a document with stored
# page images sends its pages (`_page_clause_member`); the evaluation harness patches it to False for U-T.
GROUNDING_PAGE_CLAUSE = True


async def _load_fragment(fragment, admitted_specs: list[dict]):
    """Invariant 231 (B2b-2a, W3): one fragment's images, loaded inside its wave slot (a module name, so a test
    replaces the storage read)."""
    return await load_fragment_images([(spec_id, admitted_specs[spec_id]) for spec_id, _ in fragment.specs])




async def _hydrate_chunk_vectors(retriever, chunks, tenant_ids, kb_ids):
    """
    Citation prep: on the ES backend the main retrieval call deliberately
    skips fetching the chunk embedding. insert_citations needs it, so we
    pull the vectors for just the candidate chunks right before computing
    answer-vs-chunk similarity. Chunks without an ES chunk_id (e.g. web
    search results) keep whatever placeholder they were given. Other
    backends still carry vectors in the chunk, so we skip the round-trip.
    """
    if settings.DOC_ENGINE_INFINITY or settings.DOC_ENGINE_OCEANBASE or settings.DOC_ENGINE_SERENEDB:
        return
    if not chunks:
        return
    dim = 0
    for ck in chunks:
        v = ck.get("vector")
        if isinstance(v, list) and v:
            dim = len(v)
            break
    if not dim:
        return
    # Skip chunks that already have a non-zero vector (e.g. parent chunks
    # produced by retrieval_by_children copy the child vector inline).
    chunk_ids = []
    for ck in chunks:
        cid = ck.get("chunk_id")
        if not cid:
            continue
        v = ck.get("vector") or []
        if any(x for x in v):
            continue
        chunk_ids.append(cid)
    if not chunk_ids:
        return
    try:
        vectors = await retriever.fetch_chunk_vectors(chunk_ids, tenant_ids, kb_ids, dim)
    except Exception as e:  # noqa: BLE001 - degrade gracefully on hydrate failure
        logger.warning("fetch_chunk_vectors failed; citations will use placeholders: %s", e)
        return
    if not vectors:
        return
    for ck in chunks:
        cid = ck.get("chunk_id")
        if cid and cid in vectors:
            ck["vector"] = vectors[cid]


def _normalize_internet_flag(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"true", "1", "yes", "on"}:
            return True
        if normalized in {"false", "0", "no", "off", ""}:
            return False
    return None


def _should_use_web_search(prompt_config, internet=None):
    if not has_web_search_provider(prompt_config):
        return False
    normalized = _normalize_internet_flag(internet)
    return normalized is True


class DialogService(CommonService):
    model = Dialog
    @classmethod
    def save(cls, **kwargs):
        """Save a new record to database.
        This method creates a new record in the database with the provided field values,
        forcing an insert operation rather than an update.
        Args:
            **kwargs: Record field values as keyword arguments.
        Returns:
            Model instance: The created record object.
        """
        sample_obj = cls.model(**kwargs).save(force_insert=True)
        return sample_obj
    @classmethod
    def update_many_by_id(cls, data_list):
        """Update multiple records by their IDs.
        This method updates multiple records in the database, identified by their IDs.
        It automatically updates the update_time and update_date fields for each record.
        Args:
            data_list (list): List of dictionaries containing record data to update.
                             Each dictionary must include an 'id' field.
        """
        with DB.atomic():
            for data in data_list:
                data["update_time"] = current_timestamp()
                data["update_date"] = datetime_format(datetime.now())
                cls.model.update(data).where(cls.model.id == data["id"]).execute()
    @classmethod
    @DB.connection_context()
    def get_list(cls, tenant_id, page_number, items_per_page, orderby, desc, id, name):
        chats = cls.model.select()
        if id:
            chats = chats.where(cls.model.id == id)
        if name:
            chats = chats.where(cls.model.name == name)
        chats = chats.where((cls.model.tenant_id == tenant_id) & (cls.model.status == StatusEnum.VALID.value))
        if desc:
            chats = chats.order_by(cls.model.getter_by(orderby).desc())
        else:
            chats = chats.order_by(cls.model.getter_by(orderby).asc())
        chats = chats.paginate(page_number, items_per_page)
        return list(chats.dicts())
    @classmethod
    @DB.connection_context()
    def get_by_tenant_ids(
        cls,
        joined_tenant_ids,
        user_id,
        page_number,
        items_per_page,
        orderby,
        desc,
        keywords,
        id=None,
        name=None,
    ):
        from api.db.db_models import User
        fields = [
            cls.model.id,
            cls.model.tenant_id,
            cls.model.name,
            cls.model.description,
            cls.model.language,
            cls.model.llm_id,
            cls.model.llm_setting,
            cls.model.prompt_type,
            cls.model.prompt_config,
            cls.model.similarity_threshold,
            cls.model.vector_similarity_weight,
            cls.model.top_n,
            cls.model.rerank_candidates_count,
            cls.model.top_k,
            cls.model.do_refer,
            cls.model.rerank_id,
            cls.model.kb_ids,
            cls.model.icon,
            cls.model.status,
            User.nickname,
            User.avatar.alias("tenant_avatar"),
            cls.model.update_time,
            cls.model.create_time,
        ]
        dialogs = (
            cls.model.select(*fields)
            .join(User, on=(cls.model.tenant_id == User.id))
            .where(
                (cls.model.tenant_id.in_(joined_tenant_ids) | (cls.model.tenant_id == user_id)) & (cls.model.status == StatusEnum.VALID.value),
            )
        )
        if id:
            dialogs = dialogs.where(cls.model.id == id)
        if name:
            dialogs = dialogs.where(cls.model.name == name)
        if keywords:
            dialogs = dialogs.where(fn.LOWER(cls.model.name).contains(keywords.lower()))
        if desc:
            dialogs = dialogs.order_by(cls.model.getter_by(orderby).desc())
        else:
            dialogs = dialogs.order_by(cls.model.getter_by(orderby).asc())
        count = dialogs.count()
        if page_number and items_per_page:
            dialogs = dialogs.paginate(page_number, items_per_page)
        return list(dialogs.dicts()), count
    @classmethod
    @DB.connection_context()
    def get_all_dialogs_by_tenant_id(cls, tenant_id):
        fields = [cls.model.id]
        dialogs = cls.model.select(*fields).where(cls.model.tenant_id == tenant_id)
        dialogs = dialogs.order_by(cls.model.create_time.asc())
        offset, limit = 0, 100
        res = []
        while True:
            d_batch = dialogs.offset(offset).limit(limit)
            _temp = list(d_batch.dicts())
            if not _temp:
                break
            res.extend(_temp)
            offset += limit
        return res
    @classmethod
    @DB.connection_context()
    def get_null_tenant_llm_id_row(cls):
        fields = [cls.model.id, cls.model.tenant_id, cls.model.llm_id]
        objs = cls.model.select(*fields).where(cls.model.tenant_llm_id.is_null())
        return list(objs)
    @classmethod
    @DB.connection_context()
    def get_null_tenant_rerank_id_row(cls):
        fields = [cls.model.id, cls.model.tenant_id, cls.model.rerank_id]
        objs = cls.model.select(*fields).where(cls.model.tenant_rerank_id.is_null())
        return list(objs)


_ANSWER_PENALTY_KEYS = ("presence_penalty", "frequency_penalty")


def strip_answer_penalties(gen_conf: dict | None) -> tuple[dict, dict]:
    """A copy of ``gen_conf`` without presence/frequency penalties, and the non-zero values removed.

    Answers that cite repeat their `[ID:N]` markers and grounding copies source text verbatim; both
    penalties tax exactly those repeated tokens (RC-26). The input is never mutated."""
    stripped = dict(gen_conf or {})
    removed = {}
    for key in _ANSWER_PENALTY_KEYS:
        value = stripped.pop(key, None)
        if value is not None and value != 0:
            removed[key] = value
    return stripped, removed


def _log_stripped_answer_penalties(removed: dict) -> None:
    logging.info(
        "Removed %s: presence/frequency penalties are not applied to answers that cite or to grounding: "
        "they suppress repeated citation markers and distort verbatim extraction",
        ", ".join(f"{key}={value}" for key, value in removed.items()),
    )


async def async_chat_solo(dialog, messages, stream=True, session_id=None):
    if dialog.llm_id:
        if dialog.tenant_llm_id:
            try:
                llm_types = resolve_model_type(dialog.tenant_id, dialog.llm_id)
                if "chat" in llm_types:
                    model_config = get_model_config_by_id(dialog.tenant_id, LLMType.CHAT, dialog.tenant_llm_id)
                else:
                    model_config = resolve_model_config(dialog.tenant_id, LLMType.VISION, dialog.llm_id)
            except LookupError:
                llm_types = resolve_model_type(dialog.tenant_id, dialog.llm_id)
                if "chat" in llm_types:
                    model_config = resolve_model_config(dialog.tenant_id, LLMType.CHAT, dialog.llm_id)
                else:
                    model_config = resolve_model_config(dialog.tenant_id, LLMType.VISION, dialog.llm_id)
        else:
            llm_types = resolve_model_type(dialog.tenant_id, dialog.llm_id)
            if "chat" in llm_types:
                model_config = resolve_model_config(dialog.tenant_id, LLMType.CHAT, dialog.llm_id)
            else:
                model_config = resolve_model_config(dialog.tenant_id, LLMType.VISION, dialog.llm_id)
    else:
        llm_types = ["chat"]
        model_config = get_tenant_default_model_by_type(dialog.tenant_id, LLMType.CHAT)

    chat_mdl = LLMBundle(dialog.tenant_id, model_config, langfuse_session_id=session_id)
    factory = model_config.get("llm_factory", "") if model_config else ""

    text_attachments_content, image_attachments, image_files = get_files_content(messages[-1], model_config["model_type"])

    prompt_config = dialog.prompt_config
    tts_mdl = None
    if prompt_config.get("tts"):
        default_tts_model = get_tenant_default_model_by_type(dialog.tenant_id, LLMType.TTS)
        tts_mdl = LLMBundle(dialog.tenant_id, default_tts_model, trace_context=chat_mdl.trace_context, langfuse_session_id=session_id)
    msg = [{"role": m["role"], "content": re.sub(r"##\d+\$\$", "", m["content"])} for m in messages if m["role"] != "system"]
    if text_attachments_content and msg:
        msg[-1]["content"] += text_attachments_content
    if model_config["model_type"] == "chat" and image_attachments:
        # Same gate as async_chat / rag_agent (upstream #18884): text-only chat
        # models reject image content blocks at the provider.
        if dialog_model_vision_capable(dialog):
            convert_last_user_msg_to_multimodal(msg, image_attachments, factory)
        else:
            logging.info("async_chat_solo: dropping image attachments for text-only chat model")
    gen_conf = _llm_generation_config(dialog.llm_setting)
    if stream:
        if "chat" in llm_types:
            stream_iter = chat_mdl.async_chat_streamly_delta(_sanitize_system_prompt(prompt_config.get("system", ""), prompt_config), msg, gen_conf,
                                                             stop_on_repetition=True)
        elif image_files and chat_mdl and _multimodal_model_uses_chat_messages(chat_mdl):
            chat_msg = deepcopy(msg)
            factory = ((getattr(chat_mdl, "model_config", {}) or {}).get("llm_factory", "") or "")
            convert_last_user_msg_to_multimodal(chat_msg, image_files, factory)
            stream_iter = chat_mdl.async_chat_streamly_delta(_sanitize_system_prompt(prompt_config.get("system", ""), prompt_config), chat_msg, gen_conf,
                                                             stop_on_repetition=True)
        else:
            stream_iter = chat_mdl.async_chat_streamly_delta(_sanitize_system_prompt(prompt_config.get("system", ""), prompt_config), msg, gen_conf,
                                                             images=image_files, stop_on_repetition=True)
        last_state = None
        async with aclosing(_stream_with_think_delta(stream_iter)) as think_stream:  # invariant 245
            async for kind, value, state in think_stream:
                last_state = state
                if kind == "marker":
                    flags = {"start_to_think": True} if value == "<think>" else {"end_to_think": True}
                    yield {"answer": "", "reference": {}, "audio_binary": None, "prompt": "", "created_at": time.time(), "final": False, **flags}
                    continue
                yield {"answer": value, "reference": {}, "audio_binary": await _tts_async(tts_mdl, value), "prompt": "", "created_at": time.time(), "final": False}
        # RC-144 U6: this stream has no final replacing event, so a stopped runaway is surfaced as a trailing delta.
        if last_state is not None and _trim_runaway_answer(last_state.full_text)[1] is not None:
            notice = f"\n\n{render_repetition_notice()}"
            yield {"answer": notice, "reference": {}, "audio_binary": None, "prompt": "", "created_at": time.time(), "final": False}
    else:
        if "chat" in llm_types:
            answer = await chat_mdl.async_chat(_sanitize_system_prompt(prompt_config.get("system", ""), prompt_config), msg, gen_conf,
                                               stop_on_repetition=True)
        elif image_files and chat_mdl and _multimodal_model_uses_chat_messages(chat_mdl):
            chat_msg = deepcopy(msg)
            factory = ((getattr(chat_mdl, "model_config", {}) or {}).get("llm_factory", "") or "")
            convert_last_user_msg_to_multimodal(chat_msg, image_files, factory)
            answer = await chat_mdl.async_chat(_sanitize_system_prompt(prompt_config.get("system", ""), prompt_config), chat_msg, gen_conf,
                                               stop_on_repetition=True)
        else:
            answer = await chat_mdl.async_chat(_sanitize_system_prompt(prompt_config.get("system", ""), prompt_config), msg, gen_conf,
                                               images=image_files, stop_on_repetition=True)
        answer, runaway = _trim_runaway_answer(answer)
        if runaway is not None:
            answer = f"{answer.rstrip()}\n\n{render_repetition_notice()}"
        user_content = msg[-1].get("content", "[content not available]")
        logging.debug("User: {}|Assistant: {}".format(user_content, answer))
        yield {"answer": answer, "reference": {}, "audio_binary": await _tts_async(tts_mdl, answer), "prompt": "", "created_at": time.time()}


def _resolve_model_config_binding(tenant_id, model_type, model_name=None, tenant_model_id=None):
    if tenant_model_id:
        return get_model_config_by_id(tenant_id, model_type, str(tenant_model_id))
    if model_name:
        return get_model_config_by_type_and_name(tenant_id, model_type, model_name)
    return None


def _resolve_shared_kb_model_config(kbs, tenant_id, *, model_type, tenant_id_attr: str, name_attr: str, label: str):
    tenant_model_ids = {str(model_id) for kb in kbs if (model_id := getattr(kb, tenant_id_attr, None))}
    if len(tenant_model_ids) > 1:
        raise Exception(f"**ERROR**: Knowledge bases use different {label} models.")
    if tenant_model_ids:
        return get_model_config_by_id(tenant_id, model_type, next(iter(tenant_model_ids)))

    model_names = {model_name for kb in kbs if (model_name := getattr(kb, name_attr, None))}
    if len(model_names) > 1:
        raise Exception(f"**ERROR**: Knowledge bases use different {label} models.")
    if model_names:
        return get_model_config_by_type_and_name(tenant_id, model_type, next(iter(model_names)))
    return None


def get_models(dialog, trace_context=None, langfuse_session_id=None):
    embd_mdl, chat_mdl, rerank_mdl, tts_mdl, vision_rerank_mdl = None, None, None, None, None
    kbs = KnowledgebaseService.get_by_ids(dialog.kb_ids)
    tenant_embedding_list = list({kb.tenant_embd_id for kb in kbs if getattr(kb, "tenant_embd_id", None)})
    embedding_list = list({kb.embd_id for kb in kbs if getattr(kb, "embd_id", None)})
    if len(tenant_embedding_list) > 1 or (not tenant_embedding_list and len(embedding_list) > 1):
        raise Exception("**ERROR**: Knowledge bases use different embedding models.")

    if tenant_embedding_list:
        embedding_ref = str(tenant_embedding_list[0])
        embd_owner_tenant_id = next(
            kb.tenant_id
            for kb in kbs
            if str(getattr(kb, "tenant_embd_id", "")) == embedding_ref
        )
        embd_model_config = get_model_config_by_id(
            embd_owner_tenant_id,
            LLMType.EMBEDDING,
            embedding_ref,
        )
        embd_mdl = LLMBundle(embd_owner_tenant_id, embd_model_config)
        if not embd_mdl:
            raise LookupError("Embedding model(%s) not found" % tenant_embedding_list[0])
    elif embedding_list:
        embd_owner_tenant_id = kbs[0].tenant_id
        embd_model_config = resolve_model_config(embd_owner_tenant_id, LLMType.EMBEDDING, kbs[0].embd_id)
        embd_mdl = LLMBundle(embd_owner_tenant_id, embd_model_config, trace_context=trace_context, langfuse_session_id=langfuse_session_id)
        if not embd_mdl:
            raise LookupError("Embedding model(%s) not found" % embedding_list[0])
    else:
        embd_model_config = _resolve_shared_kb_model_config(
            kbs,
            dialog.tenant_id,
            model_type=LLMType.EMBEDDING,
            tenant_id_attr="tenant_embd_id",
            name_attr="embd_id",
            label="embedding",
        )
        if embd_model_config:
            embd_mdl = LLMBundle(dialog.tenant_id, embd_model_config)
            if not embd_mdl:
                raise LookupError("Embedding model(%s) not found" % embd_model_config.get("llm_name", ""))

    chat_model_config = _resolve_dialog_model_config(dialog)

    chat_mdl = LLMBundle(dialog.tenant_id, chat_model_config, trace_context=trace_context, langfuse_session_id=langfuse_session_id)

    rerank_model_config = _resolve_model_config_binding(
        dialog.tenant_id,
        LLMType.RERANK,
        dialog.rerank_id,
        getattr(dialog, "tenant_rerank_id", None),
    )
    if rerank_model_config:
        rerank_mdl = LLMBundle(dialog.tenant_id, rerank_model_config, trace_context=trace_context, langfuse_session_id=langfuse_session_id)

    vision_rerank_id = (dialog.llm_setting or {}).get("vision_rerank_id")
    tenant_vision_rerank_id = (dialog.llm_setting or {}).get("tenant_vision_rerank_id")
    vision_rerank_model_config = _resolve_model_config_binding(
        dialog.tenant_id,
        LLMType.VISION_RERANK,
        vision_rerank_id,
        tenant_vision_rerank_id,
    )
    if vision_rerank_model_config:
        vision_rerank_mdl = LLMBundle(dialog.tenant_id, vision_rerank_model_config)

    if dialog.prompt_config.get("tts"):
        default_tts_model_config = get_tenant_default_model_by_type(dialog.tenant_id, LLMType.TTS)
        tts_mdl = LLMBundle(dialog.tenant_id, default_tts_model_config, trace_context=trace_context, langfuse_session_id=langfuse_session_id)
    return kbs, embd_mdl, rerank_mdl, chat_mdl, tts_mdl, vision_rerank_mdl


def get_files_content(last_message, model_type):
    text_attachments_content = ""
    image_attachments = []
    image_files = []
    if "files" in last_message:
        if model_type == "chat":
            text_attachments, image_attachments = split_file_attachments(last_message["files"])
        else:
            text_attachments, image_files = split_file_attachments(last_message["files"], raw=True)
        text_attachments_content = "\n\n".join(text_attachments)
    return text_attachments_content, image_attachments, image_files


def split_file_attachments(files: list[dict] | None, raw: bool = False) -> tuple[list[str], list[str] | list[dict]]:
    if not files:
        return [], []

    text_attachments = []
    if raw:
        file_contents, image_files = FileService.get_files(files, raw=True)
        for content in file_contents:
            if not isinstance(content, str):
                content = str(content)
            text_attachments.append(content)
        return text_attachments, image_files

    image_attachments = []
    for content in FileService.get_files(files, raw=False):
        if not isinstance(content, str):
            content = str(content)
        if content.strip().startswith("data:"):
            image_attachments.append(content.strip())
            continue
        text_attachments.append(content)
    return text_attachments, image_attachments


_DATA_URI_RE = re.compile(r"^data:(?P<mime>[^;]+);base64,(?P<b64>[A-Za-z0-9+/=\s]+)$")


def _parse_data_uri_or_b64(s: str, default_mime: str = "image/png") -> tuple[str, str]:
    s = (s or "").strip()
    match = _DATA_URI_RE.match(s)
    if match:
        mime = match.group("mime").strip()
        b64 = match.group("b64").strip()
        return mime, b64
    return default_mime, s


def _normalize_text_from_content(content) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        texts = []
        for blk in content:
            if isinstance(blk, dict):
                if blk.get("type") in {"text", "input_text"}:
                    txt = blk.get("text")
                    if txt:
                        texts.append(str(txt))
                elif "text" in blk and isinstance(blk.get("text"), (str, int, float)):
                    texts.append(str(blk["text"]))
        return "\n".join(texts).strip()
    return str(content)


def convert_last_user_msg_to_multimodal(msg: list[dict], image_data_uris: list[str], factory: str) -> None:
    if not msg or not image_data_uris:
        return

    factory_norm = (factory or "").strip().lower()

    for idx in range(len(msg) - 1, -1, -1):
        if msg[idx].get("role") != "user":
            continue

        original_content = msg[idx].get("content", "")
        text = _normalize_text_from_content(original_content)

        if factory_norm == "gemini":
            parts = []
            if text:
                parts.append({"text": text})
            for image in image_data_uris:
                mime, b64 = _parse_data_uri_or_b64(str(image), default_mime="image/png")
                parts.append({"inline_data": {"mime_type": mime, "data": b64}})
            msg[idx]["content"] = parts
            return

        if factory_norm == "anthropic":
            blocks = []
            if text:
                blocks.append({"type": "text", "text": text})
            for image in image_data_uris:
                mime, b64 = _parse_data_uri_or_b64(str(image), default_mime="image/png")
                blocks.append(
                    {
                        "type": "image",
                        "source": {"type": "base64", "media_type": mime, "data": b64},
                    }
                )
            msg[idx]["content"] = blocks
            return

        multimodal_content = []
        if isinstance(original_content, list):
            multimodal_content = deepcopy(original_content)
        else:
            text_content = "" if original_content is None else str(original_content)
            if text_content:
                multimodal_content.append({"type": "text", "text": text_content})

        for data_uri in image_data_uris:
            image_url = data_uri
            if not isinstance(image_url, str):
                image_url = str(image_url)
            if not image_url.startswith("data:"):
                image_url = f"data:image/png;base64,{image_url}"
            multimodal_content.append({"type": "image_url", "image_url": {"url": image_url}})

        msg[idx]["content"] = multimodal_content
        return


# Keys the chat-completions message schema defines. Stored messages also carry
# RAGFlow bookkeeping such as id, created_at and doc_ids, plus the conversationId
# the web client stamps on every turn, and strict providers reject those.
LLM_MESSAGE_FIELDS = frozenset({"role", "content", "name", "tool_calls", "tool_call_id", "function_call", "refusal", "audio"})

BAD_CITATION_PATTERNS = [
    re.compile(r"\(\s*ID\s*[: ]*\s*(\d+)\s*\)"),  # (ID: 12)
    re.compile(r"\[\s*ID\s*[: ]*\s*(\d+)\s*\]"),  # [ID: 12]
    re.compile(r"【\s*ID\s*[: ]*\s*(\d+)\s*】"),  # 【ID: 12】
    re.compile(r"\[\s*([0-9\u0660-\u0669\u06F0-\u06F9]+)\s*\]"),  # [12]
    re.compile(r"ref\s*(\d+)", flags=re.IGNORECASE),  # ref12、REF 12
]
CITATION_MARKER_PATTERN = re.compile(r"\[(?:ID:)?([0-9\u0660-\u0669\u06F0-\u06F9]+)\]")
INVALID_ID_MARKER_PATTERN = re.compile(r"\[\s*ID\s*:\s*([0-9\u0660-\u0669\u06F0-\u06F9]+)\s*\]")
COMBINED_CITATION_MARKER_PATTERN = re.compile(
    r"\[\s*ID\s*:\s*([0-9\u0660-\u0669\u06F0-\u06F9]+)"
    r"(?:\s*,\s*(?:ID\s*:\s*)?([0-9\u0660-\u0669\u06F0-\u06F9]+))+"
    r"\s*\]"
)


def answer_carries_own_citations(answer: str, normalized_answer: str) -> bool:
    """True when the answer already signals its own citations, so the legacy
    ``[ID:N]`` synthesis fallbacks must not run.

    Covers both citation contracts: direct ``[ID:N]`` markers (legacy mode) and
    ``{{CLAIM:cN}}`` claim anchors (structured attribution mode). The fallbacks
    only checked for ``[ID:N]``, so a valid anchor-only answer looked uncited and
    got synthetic ``[ID:N]`` appended — which flips ``attribute_answer_claims``
    out of anchor mode and strips every real anchor (citation collapse). Gating
    on actual anchor presence (not the dialog mode flag) keeps the fallbacks
    available for genuinely uncited answers.
    """
    return bool(
        CITATION_MARKER_PATTERN.search(normalized_answer or "")
        or CLAIM_ANCHOR_RE.search(answer or "")
    )


def collapse_repeated_citation_markers(answer: str) -> str:
    """Collapse runs of ONE repeated citation marker ("[ID:7] [ID:7] …") to a
    single marker. Repetition carries no information and reads broken.

    Must be applied by EVERY stage that writes markers, not just the initial
    repair: the claim-attribution pass rewrites the answer afterwards and can
    re-emit a marker per claim span, which is how "[ID:31]" x9 reached the user.
    """
    return re.sub(r"(\[ID:(\d+)\])(?:\s*\[ID:\2\])+", r"\1", answer or "")


def finalize_attributed_citations(answer: str, evidence_ledger: EvidenceLedger | None) -> str:
    """Normalize attribution markers before restoring artifact labels.

    Ordering is load-bearing: ``preserve_artifact_labels`` inserts labels such
    as ``Table 17.1`` before citation markers. If it sees a repeated marker run
    first, those labels separate the markers and make an adjacency-based collapse
    impossible (``Table 17.1 [ID:1] Table 17.1 [ID:1] ...``). Collapse the raw
    attribution output first so each artifact label is restored exactly once.
    """
    collapsed = collapse_repeated_citation_markers(answer)
    return preserve_artifact_labels(collapsed, evidence_ledger)


def repair_bad_citation_formats(answer: str, kbinfos: dict, idx: set):
    max_index = len(kbinfos["chunks"])
    normalized_answer = normalize_arabic_digits(answer) or ""

    def safe_add(i):
        if 0 <= i < max_index:
            idx.add(i)
            return True
        return False

    def split_combined_markers():
        nonlocal answer
        nonlocal normalized_answer

        def replace(match: re.Match) -> str:
            marker = match.group(0)
            numbers = re.findall(r"[0-9\u0660-\u0669\u06F0-\u06F9]+", marker)
            parsed = []
            for number in numbers:
                try:
                    parsed.append(int(normalize_arabic_digits(number) or number))
                except Exception:
                    return marker
            if not parsed:
                return marker
            valid = [value for value in parsed if 0 <= value < max_index]
            invalid = [value for value in parsed if value not in valid]
            if invalid:
                logging.warning("Dropping invalid combined citation indices %s from marker %r", invalid, marker)
            if not valid:
                return ""
            for value in valid:
                idx.add(value)
            return " ".join(f"[ID:{value}]" for value in valid)

        answer = COMBINED_CITATION_MARKER_PATTERN.sub(replace, answer)
        normalized_answer = normalize_arabic_digits(answer) or ""

    def collapse_repeated_markers():
        """A model echoing one marker many times ("[ID:10] [ID:10] …") must
        collapse to a single marker — repetition carries no information and
        reads broken. (Adjacent standalone repeats only; combined markers are
        split by split_combined_markers before this runs.)"""
        nonlocal answer
        nonlocal normalized_answer
        answer = collapse_repeated_citation_markers(answer)
        normalized_answer = normalize_arabic_digits(answer) or ""

    def drop_invalid_id_markers():
        nonlocal answer
        nonlocal normalized_answer

        def replace(match: re.Match) -> str:
            marker = match.group(0)
            try:
                value = int(normalize_arabic_digits(match.group(1)) or match.group(1))
            except Exception:
                return marker
            if 0 <= value < max_index:
                return marker
            logging.warning("Dropping invalid citation index %s from marker %r", value, marker)
            return ""

        answer = INVALID_ID_MARKER_PATTERN.sub(replace, answer)
        normalized_answer = normalize_arabic_digits(answer) or ""

    def find_and_replace(pattern, group_index=1, repl=lambda digits: f"ID:{digits}"):
        nonlocal answer
        nonlocal normalized_answer

        matches = list(pattern.finditer(normalized_answer))
        if not matches:
            return

        parts = []
        last_idx = 0
        for match in matches:
            parts.append(answer[last_idx : match.start()])
            try:
                i = int(match.group(group_index))
            except Exception:
                parts.append(answer[match.start() : match.end()])
                last_idx = match.end()
                continue

            if safe_add(i):
                digit_start, digit_end = match.span(group_index)
                digits_original = answer[digit_start:digit_end]
                parts.append(f"[{repl(digits_original)}]")
            else:
                parts.append(answer[match.start() : match.end()])
            last_idx = match.end()

        parts.append(answer[last_idx:])
        answer = "".join(parts)
        normalized_answer = normalize_arabic_digits(answer) or ""

    split_combined_markers()
    for pattern in BAD_CITATION_PATTERNS:
        find_and_replace(pattern)
    drop_invalid_id_markers()
    collapse_repeated_markers()

    return answer, idx


def _repair_grounded_citation_alignment(answer: str, evidence_ledger: EvidenceLedger | None) -> tuple[str, set[int]]:
    """F13 (2026-05-22) citation-alignment repair — module-attribute surface.

    Production call sites in ``async_chat`` import
    ``align_citations_to_claims`` directly from ``citation_attribution``.
    This wrapper exists because the F13 contract is pinned to the
    ``dialog_service.`` namespace by two consumers:

    1. ``test/unit_test/api/db/services/test_dialog_service_prompt_sanitization.py``
       — multiple regression tests reference
       ``dialog_service._repair_grounded_citation_alignment(...)`` by
       attribute path (e.g. ``test_repair_grounded_citation_alignment_*``).
    2. ``.claude/agents/rebase-invariant-verifier.md`` — the invariant
       verifier subagent greps for these test names and for the
       function name itself on ``dialog_service`` to prove the F13
       contract survived the rebase.

    Do NOT delete this thin wrapper without coordinating: tests in (1)
    and the verifier grep patterns in (2) must move to the new module
    in the same commit, and ``docs/develop/vision_rag_rebase_prompt.md``
    F13 entry must be updated to point at the new symbol location.
    CodeGraph 1.0.1 resolves these module-attribute callers after a
    clean index. If callers disappear again, rebuild the `.codegraph`
    database before assuming this wrapper is unused.
    """
    result = align_citations_to_claims(answer, evidence_ledger)
    return result.answer, result.cited_indices


def _preserve_grounded_reference_labels(answer: str, evidence_ledger: EvidenceLedger | None) -> str:
    """F13 (2026-05-22) artifact-label preservation — module-attribute surface.

    Mirrors ``_repair_grounded_citation_alignment`` above: this wrapper
    is the ``dialog_service.`` attribute that
    ``test_preserve_grounded_reference_labels_*`` tests and the
    rebase-invariant-verifier subagent reference by name. Production
    call sites use ``preserve_artifact_labels`` directly from
    ``citation_attribution``. See the docstring on
    ``_repair_grounded_citation_alignment`` for the full reasoning.
    """
    return preserve_artifact_labels(answer, evidence_ledger)


def _evidence_allocation_trace_for_chunks(chunks: list[dict] | None, token_budget: int | None) -> list[dict]:
    candidates = []
    for index, chunk in enumerate(chunks or []):
        if not isinstance(chunk, dict):
            continue
        page_num = _chunk_page_num(chunk)
        try:
            page_num = int(page_num) if page_num is not None else None
        except (TypeError, ValueError):
            page_num = None
        try:
            score = float(chunk.get("score", chunk.get("similarity", 0.0)) or 0.0)
        except (TypeError, ValueError):
            score = 0.0
        try:
            rerank_score = float(chunk.get("rerank_score", 0.0) or 0.0)
        except (TypeError, ValueError):
            rerank_score = 0.0
        try:
            text_relevance_score = float(chunk.get("text_relevance_score", 0.0) or 0.0)
        except (TypeError, ValueError):
            text_relevance_score = 0.0
        text = citation_text_for_chunk(chunk)
        candidates.append(
            EvidenceAllocationCandidate(
                index=index,
                doc_id=str(chunk.get("doc_id") or chunk.get("document_id") or ""),
                page_num=page_num,
                modality="image" if (chunk.get("image_id") or chunk.get("img_id")) else "text",
                score=score,
                tokens=num_tokens_from_string(text),
                cluster_key=f"{chunk.get('doc_id') or chunk.get('document_id') or ''}:{page_num}",
                uncertainty=abs(rerank_score - text_relevance_score),
            )
        )
    allocation = allocate_evidence(candidates, token_budget=token_budget)
    # Invariant 231 (S-C C2k, A2d): each record names its unit (the section group, else the chunk); keys only added.
    return [
        {**trace.__dict__, "unit_id": chunks[trace.index].get(SECTION_GROUP_KEY) or chunk_id(chunks[trace.index])}
        for trace in allocation.trace
    ]


def _compute_retrieval_gate(
    *,
    toggle_state,
    follow_up_plan,
    pinned_prior_chunks: list[dict] | None,
    prior_ledger: EvidenceLedger | None,
) -> tuple[str, str, list[dict], list[dict]]:
    """Decide whether this turn should reuse prior evidence, retrieve, or both."""
    ledger = prior_ledger if isinstance(prior_ledger, EvidenceLedger) else EvidenceLedger()
    ledger_resolved_refs = []
    ledger_unresolved_refs = []
    if follow_up_plan.artifact_refs:
        for ref in follow_up_plan.artifact_refs:
            ref_payload = {"kind": ref.kind, "label": ref.label}
            if ledger.resolve_artifact_refs((ref,)):
                ledger_resolved_refs.append(ref_payload)
            else:
                ledger_unresolved_refs.append(ref_payload)

    if follow_up_plan.mode == "reuse" and pinned_prior_chunks:
        return "pin_only", "reuse_prior_evidence", ledger_resolved_refs, ledger_unresolved_refs
    if follow_up_plan.mode == "label_resolve" and follow_up_plan.artifact_refs:
        retrieval_gate = "pin_only" if ledger_resolved_refs and not ledger_unresolved_refs else "pin_plus_fresh"
        gate_reason = "artifact_refs_resolved" if retrieval_gate == "pin_only" else "artifact_refs_partial_or_unresolved"
        return retrieval_gate, gate_reason, ledger_resolved_refs, ledger_unresolved_refs
    if follow_up_plan.mode == "local_expand":
        if pinned_prior_chunks:
            return "pin_plus_fresh", "local_expand_prior_evidence", ledger_resolved_refs, ledger_unresolved_refs
        if follow_up_plan.prior_entity_ref and ledger.records:
            return "pin_plus_fresh", "prior_entity_ref_candidates", ledger_resolved_refs, ledger_unresolved_refs
    return "fresh_only", "no_prior_anchor", ledger_resolved_refs, ledger_unresolved_refs


def _coerce_optional_positive_int(value) -> int | None:
    """Coerce a dialog-setting value to a positive int, or None when absent.

    Used for optional integer dialog settings like ``rerank_window`` (P17,
    2026-05-22) where ``None`` means "use the system default" and a
    positive integer is an explicit operator override that must reach the
    retrieval layer unchanged. Defensive against str/0/negative values
    from JSON config — those all collapse to None so the default kicks in.
    """
    if value is None:
        return None
    try:
        n = int(value)
    except (TypeError, ValueError):
        return None
    return n if n > 0 else None


def _coerce_optional_blend_alpha(value) -> float | None:
    """Coerce a dialog-setting value to a [0, 1] float, or None when absent.

    Used for ``rerank_blend_alpha`` (F12, 2026-05-22): the weight given to
    the cross-encoder score in the hybrid rerank blend (1 − α goes to the
    pre-rerank RRF/topical score). ``None`` means "use the system default",
    which is MODALITY-AWARE and applied in ``search.py`` via
    ``Dealer._default_blend_alpha``: 0.7 on the vision-fusion path, 1.0
    (pure cross-encoder) on the text-only path. Values outside [0, 1] are
    clamped. Non-numeric values collapse to None.
    """
    if value is None:
        return None
    try:
        a = float(value)
    except (TypeError, ValueError):
        return None
    return max(0.0, min(1.0, a))


def _normalized_query_variant(query: str) -> str:
    return re.sub(r"\s+", " ", (query or "").strip().lower())


def _material_query_variant(primary_query: str, fallback_query: str) -> bool:
    primary_norm = _normalized_query_variant(primary_query)
    fallback_norm = _normalized_query_variant(fallback_query)
    if not primary_norm or not fallback_norm or primary_norm == fallback_norm:
        return False
    primary_terms = _query_terms(primary_norm)
    fallback_terms = _query_terms(fallback_norm)
    return bool(primary_terms.symmetric_difference(fallback_terms))


def _should_retry_followup_retrieval(
    *,
    latest_query: str,
    retrieval_query: str,
    selection_mode: str,
    prior_weight: float,
    evidence_assessment,
    cross_languages_enabled: bool,
) -> bool:
    if cross_languages_enabled or selection_mode == "catalog":
        return False
    if prior_weight <= 0 or evidence_assessment.sufficient:
        return False
    return _material_query_variant(retrieval_query, latest_query)


_FOLLOWUP_RETRY_COVERAGE_DELTA = 0.10

# Invariant 158 evidence trace: how many of the best RETRIEVED chunks are followed through
# selection → prompt emission → final answer evidence. A diagnostic breadth only; it never
# limits what is selected or sent.
_EVIDENCE_TRACE_TOP_K = 5


def _answer_evidence_status(source: str, prompt_chunks, grounded_indices, kept_by_index: dict | None = None) -> dict[str, str]:
    """What each chunk contributed to the ANSWER, per path (invariant 158 trace):
    grounded → only the chunks whose `[Evidence i]` survived grounding; condensed fallback → only the
    `ID: i` blocks the budget packing kept (full or trimmed); text → the chunks in the answer prompt;
    extraction → the chunks sent to the grounder, whose output IS the answer; a direct
    grounding-failure reply → none."""
    chunks = list(prompt_chunks or [])

    def cid(ck):
        return str(get_value(ck, "chunk_id", "id"))

    if source == "direct_failure_answer":
        return {}
    if source == "grounded":
        return {cid(chunks[i]): "in_grounded_evidence" for i in sorted(grounded_indices or ()) if 0 <= int(i) < len(chunks)}
    if source == "extraction":
        return {cid(ck): "sent_to_grounder" for ck in chunks}
    if source == "condensed_fallback":
        return {cid(chunks[i]): status for i, status in sorted((kept_by_index or {}).items()) if 0 <= int(i) < len(chunks)}
    return {cid(ck): "in_answer_prompt" for ck in chunks}


def _log_evidence_trace(stage: str, top_ids: list[str], status_by_id: dict[str, str], detail: str = "") -> None:
    """One INFO line per stage so a top-ranked hit that never reaches the answer is visible in
    the log instead of silently lost (invariant 158)."""
    if not top_ids:
        return
    logging.info(
        "Evidence trace [%s]%s: %s",
        stage,
        f" {detail}" if detail else "",
        [(rank, cid, status_by_id.get(cid, "absent")) for rank, cid in enumerate(top_ids)],
    )


def _log_followup_decision_metrics(
    *,
    latest_query: str,
    retrieval_query: str,
    prior_weight: float,
    selection_mode: str,
    diagnostics,
    retry_decision: str = "not_applicable",
    retry_query: str | None = None,
) -> None:
    cluster_analysis = getattr(diagnostics, "cluster_analysis", None)
    evidence_assessment = getattr(diagnostics, "evidence_assessment", None)
    payload = {
        "event": "followup_selection",
        "latest_query": latest_query,
        "retrieval_query": retrieval_query,
        "retry_query": retry_query,
        "selection_mode": selection_mode,
        "prior_weight": round(float(prior_weight or 0.0), 4),
        "preferred_pages": list(getattr(diagnostics, "preferred_pages", ()) or ()),
        "retry_decision": retry_decision,
        "has_competitor": bool(getattr(cluster_analysis, "has_competitor", False)),
        "primary_support": round(float(getattr(cluster_analysis, "primary_support", 0.0) or 0.0), 4),
        "competitor_support": round(float(getattr(cluster_analysis, "competitor_support", 0.0) or 0.0), 4),
        "coverage": round(float(getattr(evidence_assessment, "coverage", 0.0) or 0.0), 4),
        "selected_support": round(float(getattr(evidence_assessment, "selected_support", 0.0) or 0.0), 4),
        "available_support": round(float(getattr(evidence_assessment, "available_support", 0.0) or 0.0), 4),
        "evidence_sufficient": bool(getattr(evidence_assessment, "sufficient", False)),
    }
    logging.info("Follow-up metrics: %s", json.dumps(payload, ensure_ascii=False, sort_keys=True))


def _empty_response_applies(knowledges: list, text_attachments_content: str, image_attachments: list, image_files: list) -> bool:
    """The configured empty-response fallback applies only when retrieval
    found nothing AND the message carries no attachment context (text or
    images) the model could still answer from — an attached image must
    reach the model instead of being swallowed by the canned response."""
    return not knowledges and not text_attachments_content and not image_attachments and not image_files


def reasoning_enabled(prompt_config, kwargs) -> bool:
    """The one reasoning predicate for a chat turn (invariant 261, RC-251).

    The body ``reasoning`` key wins when present, else the dialog's ``prompt_config.reasoning``. A falsy value, or
    one whose ``str().strip()`` is "0", is off; that holds for the body value too, so a present ``None`` is off.
    ``rag_agent`` and both ``async_chat`` reads use this, so a stream turn and a non-stream turn agree."""
    value = kwargs["reasoning"] if "reasoning" in kwargs else (prompt_config or {}).get("reasoning", 0)
    return bool(value) and str(value).strip() != "0"


async def async_chat(dialog, messages, stream=True, **kwargs):
    logging.debug("Begin async_chat")
    assert messages[-1]["role"] == "user", "The last content of this conversation is not from user."
    session_id = kwargs.get("session_id")
    use_web_search = _should_use_web_search(dialog.prompt_config, kwargs.get("internet"))
    logging.debug("web_search kb=%s configured=%s internet=%r enabled=%s", bool(dialog.kb_ids), has_web_search_provider(dialog.prompt_config), kwargs.get("internet"), use_web_search)
    if not dialog.kb_ids and not use_web_search:
        async for ans in async_chat_solo(dialog, messages, stream, session_id=session_id):
            yield ans
        return

    chat_start_ts = timer()
    if dialog.llm_id:
        if dialog.tenant_llm_id:
            try:
                llm_types = resolve_model_type(dialog.tenant_id, dialog.llm_id)
                if "chat" in llm_types:
                    llm_model_config = get_model_config_by_id(dialog.tenant_id, LLMType.CHAT, dialog.tenant_llm_id)
                else:
                    llm_model_config = resolve_model_config(dialog.tenant_id, LLMType.VISION, dialog.llm_id)
            except LookupError:
                llm_types = resolve_model_type(dialog.tenant_id, dialog.llm_id)
                if "chat" in llm_types:
                    llm_model_config = resolve_model_config(dialog.tenant_id, LLMType.CHAT, dialog.llm_id)
                else:
                    llm_model_config = resolve_model_config(dialog.tenant_id, LLMType.VISION, dialog.llm_id)
        else:
            llm_types = resolve_model_type(dialog.tenant_id, dialog.llm_id)
            if "chat" in llm_types:
                llm_model_config = resolve_model_config(dialog.tenant_id, LLMType.CHAT, dialog.llm_id)
            else:
                llm_model_config = resolve_model_config(dialog.tenant_id, LLMType.VISION, dialog.llm_id)
    else:
        llm_types = ["chat"]
        llm_model_config = get_tenant_default_model_by_type(dialog.tenant_id, LLMType.CHAT)

    # The vision answer code below addresses the model as a single `llm_type` string
    # (chat vs image2text); derive it from the provider-instance `llm_types` list.
    llm_type = "chat" if "chat" in llm_types else "image2text"
    factory = llm_model_config.get("llm_factory", "") if llm_model_config else ""
    max_tokens = llm_model_config.get("max_tokens") or 8192

    check_llm_ts = timer()

    langfuse_tracer = None
    langfuse_generation = None
    trace_context = {}
    langfuse_keys = TenantLangfuseService.filter_by_tenant(tenant_id=dialog.tenant_id)
    if langfuse_keys:
        langfuse = Langfuse(public_key=langfuse_keys.public_key, secret_key=langfuse_keys.secret_key, host=langfuse_keys.host)
        try:
            if langfuse.auth_check():
                langfuse_tracer = langfuse
                trace_id = langfuse_tracer.create_trace_id()
                trace_context = {"trace_id": trace_id}
        except Exception:
            # Skip langfuse tracing if connection fails
            pass

    check_langfuse_tracer_ts = timer()
    kbs, embd_mdl, rerank_mdl, chat_mdl, tts_mdl, vision_rerank_mdl = get_models(dialog, trace_context=trace_context, langfuse_session_id=session_id)
    tenant_ids = list(dict.fromkeys(kb.tenant_id for kb in kbs))  # request order, not hash order (F-Q-10)
    toolcall_session, tools = kwargs.get("toolcall_session"), kwargs.get("tools")
    if toolcall_session and tools:
        chat_mdl.bind_tools(toolcall_session, tools)
    bind_models_ts = timer()

    retriever = settings.retriever
    raw_questions = [m["content"] for m in messages if m["role"] == "user"][-3:]
    questions = list(raw_questions)
    latest_query = raw_questions[-1] if raw_questions else ""
    prior_reference = kwargs.get("prior_reference")
    # Single-source-of-truth for chat-level Vision RAG toggles. Read once
    # so retrieval-side and answer-side gates can never disagree (P0-1
    # regression: Stage 1 VLM kept firing when patch grounding was off).
    toggle_state = load_toggle_state(dialog)
    prior_turn_state = load_prior_turn_state(prior_reference)
    prior_chunks = list(prior_turn_state.get("selected_chunks") or _prior_reference_chunks(prior_reference))
    passage_extraction_query = _is_passage_extraction_query(latest_query)
    prefer_vision_regions = False
    # Vision Multimodal Final Answer is independent of patch grounding.
    # Patch grounding controls retrieval-side localization (search.py); Stage 1
    # VLM extraction works from full-page images whether or not patch localization
    # ran. Disabling patch grounding must not silently kill the vision answer path.
    multimodal_final_answer_requested = _multimodal_final_answer_enabled(dialog)
    selection_mode = "ranked"
    retrieval_visual_expansion = False
    symbol_sensitive_expansion = False
    scoped_doc_ids = None
    if "doc_ids" in kwargs:
        scoped_doc_ids = [doc_id for doc_id in kwargs["doc_ids"].split(",") if doc_id]
    if "doc_ids" in messages[-1]:
        scoped_doc_ids = [doc_id for doc_id in messages[-1]["doc_ids"] if doc_id]
    if dialog.meta_data_filter:
        with call_kind("meta.filter"):
            scoped_doc_ids = await apply_meta_data_filter(
                dialog.meta_data_filter,
                None,
                questions[-1],
                chat_mdl,
                scoped_doc_ids,
                kb_ids=dialog.kb_ids,
                metas_loader=lambda: DocMetadataService.get_flatted_meta_by_kbs(dialog.kb_ids),
            )

    # Get chat attachments
    text_attachments_content, image_attachments, image_files = get_files_content(messages[-1], llm_model_config["model_type"])
    attachments_ = text_attachments_content

    prompt_config = dialog.prompt_config
    rerank_candidates_count = getattr(dialog, "rerank_candidates_count", 64)
    include_reference_metadata, metadata_fields = _resolve_reference_metadata(prompt_config, request_payload=kwargs)
    any_vision_kb = any(is_vision_enabled(getattr(kb, "parser_config", None)) for kb in kbs)
    dialog_expansion_setting = dialog.llm_setting.get("vision_answer_expansion")
    legacy_prompt_expansion = bool(prompt_config.get("vision_answer_expansion"))
    expansion_requested = dialog_expansion_setting is True or (
        dialog_expansion_setting is None and legacy_prompt_expansion
    )
    expansion_enabled = any_vision_kb and expansion_requested
    field_map = KnowledgebaseService.get_field_map(dialog.kb_ids)
    logging.debug(f"field_map retrieved: {field_map}")
    # try to use sql if field mapping is good to go
    if field_map:
        # Derive the doc-store tenant/namespace from the referenced dataset's own
        # owner, not from dialog.tenant_id: a team-shared dataset may be owned by a
        # different tenant than the one who created this chat.
        sql_kbs = [kb for kb in kbs if kb.parser_config and kb.parser_config.get("field_map")]
        sql_tenant_ids = {kb.tenant_id for kb in sql_kbs}
        if len(sql_tenant_ids) > 1:
            # use_sql queries a single tenant's doc-store index per call, and
            # re-running it once per tenant is too slow to do inline (each call
            # round-trips an LLM to generate SQL). Skip SQL retrieval rather than
            # silently querying only one tenant's index and dropping the rest.
            logging.warning(
                "Skipping SQL retrieval: field-map datasets span multiple tenants (%s); falling back to vector search.",
                sql_tenant_ids,
            )
        else:
            sql_tenant_id = sql_kbs[0].tenant_id if sql_kbs else dialog.tenant_id
            sql_kb_ids = [kb.id for kb in sql_kbs] if sql_kbs else dialog.kb_ids
            logging.debug("Use SQL to retrieval:{}".format(questions[-1]))
            with call_kind("sql"):
                ans = await use_sql(questions[-1], field_map, sql_tenant_id, chat_mdl, prompt_config.get("quote", True), sql_kb_ids, doc_ids=scoped_doc_ids)
            # For aggregate queries (COUNT, SUM, etc.), chunks may be empty but answer is still valid
            if ans and (ans.get("reference", {}).get("chunks") or ans.get("answer")):
                if include_reference_metadata and ans.get("reference", {}).get("chunks"):
                    if len(sql_kb_ids) != 1 and any(not c.get("kb_id") for c in ans["reference"]["chunks"]):
                        logging.warning(
                            "Skipping some _enrich_chunks_with_document_metadata results because sql_kb_ids has %d entries and use_sql returned chunks without kb_id.",
                            len(sql_kb_ids),
                        )
                    _enrich_chunks_with_document_metadata(ans["reference"]["chunks"], metadata_fields)
                yield ans
                return
            else:
                logging.debug("SQL failed or returned no results, falling back to vector search")

    param_keys = [p["key"] for p in prompt_config.get("parameters", [])]
    if dialog.kb_ids and "knowledge" not in param_keys and "{knowledge}" in prompt_config.get("system", ""):
        logging.warning("prompt_config['parameters'] is missing 'knowledge' entry despite kb_ids being set; auto-fixing.")
        prompt_config.setdefault("parameters", []).append({"key": "knowledge", "optional": False})
        param_keys.append("knowledge")
    logging.debug(f"scoped_doc_ids={scoped_doc_ids}, param_keys={param_keys}, embd_mdl={embd_mdl}")

    sys_date = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    kwargs["date"] = sys_date
    for p in prompt_config.get("parameters", []):
        if p["key"] == "knowledge":
            continue
        if p["key"] not in kwargs and not p["optional"]:
            raise KeyError("Miss parameter: " + p["key"])
        if p["key"] not in kwargs:
            prompt_config["system"] = prompt_config["system"].replace("{%s}" % p["key"], " ")

    # Fetch the conversation headline (set to the first user question at
    # session creation time) so the follow-up planner can anchor continuation
    # follow-ups to the persistent topic. Without this, ambiguous follow-ups
    # like "do you have more on acupuncture?" drift to a fresh broad topic
    # instead of staying within the carpal-tunnel thread.
    conversation_topic = ""
    if session_id:
        try:
            from api.db.services.conversation_service import ConversationService
            conv = ConversationService.query(id=session_id, dialog_id=dialog.id)
            if conv:
                conversation_topic = (conv[0].name or "").strip()
        except Exception:
            pass

    with call_kind("plan.follow_up"):
        follow_up_plan = await build_follow_up_plan(
            tenant_id=dialog.tenant_id,
            llm_id=dialog.llm_id,
            messages=messages,
            prior_reference=prior_reference,
            latest_question=latest_query,
            refine_multiturn=toggle_state.refine_multiturn_enabled,
            chat_mdl=chat_mdl,
            conversation_topic=conversation_topic,
            conversation_memory_context_size=toggle_state.conversation_memory_context_size,
        )
    # Carry capacity follows the operator's evidence budget (top_n), not the
    # module's fallback literal: a fixed carry cap here silently starves
    # pinning on dialogs tuned for wide evidence (contract: no hard caps).
    pinned_prior_chunks = resolve_plan_prior_chunks(
        follow_up_plan,
        prior_turn_state,
        max_chunks=max(1, int(dialog.top_n or 1)),
    )
    pinned_images = set(follow_up_plan.must_include_image_ids) or _prior_image_ids(pinned_prior_chunks)
    prior_ledger = EvidenceLedger.from_turn_state(prior_turn_state)
    retrieval_gate, gate_reason, ledger_resolved_refs, ledger_unresolved_refs = _compute_retrieval_gate(
        toggle_state=toggle_state,
        follow_up_plan=follow_up_plan,
        pinned_prior_chunks=pinned_prior_chunks,
        prior_ledger=prior_ledger,
    )
    retrieval_skipped_by_gate = retrieval_gate == "pin_only" and bool(pinned_prior_chunks)
    turn_trace = {
        "retrieval_gate": retrieval_gate,
        "gate_reason": gate_reason,
        "ledger_resolved_refs": ledger_resolved_refs,
        "ledger_unresolved_refs": ledger_unresolved_refs,
        "conversation_memory_enabled": toggle_state.conversation_memory_enabled,
        "conversation_memory_context_size": toggle_state.conversation_memory_context_size,
        "grounding_enabled": toggle_state.grounding_enabled,
        "refine_multiturn_enabled": toggle_state.refine_multiturn_enabled,
        "faithfulness_check_enabled": toggle_state.faithfulness_check_enabled,
        "topic_continuation": follow_up_plan.topic_continuation,
        "topic_anchor": follow_up_plan.topic_anchor,
        "referenced_prior_evidence": list(follow_up_plan.referenced_prior_evidence),
    }
    logging.info(
        "Follow-up plan: mode=%s skip_retrieval=%s gate=%s gate_reason=%s hard_docs=%d soft_docs=%d must_chunks=%d must_images=%d prior_chunks=%d pinned_images=%d fallback=%s reason=%s",
        follow_up_plan.mode,
        follow_up_plan.skip_retrieval,
        retrieval_gate,
        gate_reason,
        len(follow_up_plan.hard_doc_ids),
        len(follow_up_plan.soft_doc_ids),
        len(follow_up_plan.must_include_chunk_ids),
        len(follow_up_plan.must_include_image_ids),
        len(prior_chunks or []),
        len(pinned_images),
        follow_up_plan.fallback_intent,
        follow_up_plan.reason,
    )

    questions = follow_up_retrieval_questions(
        questions,
        follow_up_plan,
        latest_query=latest_query,
    )

    # Cross-language translation serves RETRIEVAL (and evidence grounding);
    # the final answer must still be written for the question as the user
    # asked it — keep the pre-translation (refined, original-language) text
    # for the answer prompt.
    pre_translation_question = " ".join(questions)
    if prompt_config.get("cross_languages"):
        with call_kind("query.translate"):
            questions = [await cross_languages(dialog.tenant_id, dialog.llm_id, questions[0], prompt_config["cross_languages"])]

    # Resolve symbol domains once: meta_fields "domain" first, vocabulary fallback later.
    symbol_domains = _detect_symbol_domains(dialog.kb_ids)

    if prompt_config.get("keyword", False):
        with call_kind("query.keywords"):
            questions[-1] = questions[-1] + "," + await keyword_extraction(chat_mdl, questions[-1])
    refine_question_ts = timer()

    thought = ""
    kbinfos = {"total": 0, "chunks": [], "doc_aggs": []}
    knowledges = []
    prior_weight = 0.0
    retrieval_query = _expand_query_with_symbols(" ".join(questions), domains=symbol_domains)
    retrieval_top_n = dialog.top_n
    retrieval_top_k = dialog.top_k
    retrieval_threshold = dialog.similarity_threshold
    retrieval_doc_ids = scoped_doc_ids
    if follow_up_plan.hard_doc_ids:
        scoped = [doc_id for doc_id in follow_up_plan.hard_doc_ids if not scoped_doc_ids or doc_id in scoped_doc_ids]
        retrieval_doc_ids = scoped or list(follow_up_plan.hard_doc_ids)

    logging.debug(
        "Retrieval gate: knowledge_in_params=%s embd_mdl=%s questions=%r prior_ref=%s passage_extraction=%s multiturn_refine=%s multimodal_final_answer=%s",
        "knowledge" in param_keys, bool(embd_mdl), questions,
        bool(prior_reference), passage_extraction_query, toggle_state.refine_multiturn_enabled, multimodal_final_answer_requested,
    )
    if "knowledge" in param_keys:
        logging.debug("Proceeding with retrieval")
        knowledges = []
        if (follow_up_plan.skip_retrieval or retrieval_skipped_by_gate) and pinned_prior_chunks:
            # Reuse is the strongest follow-up directive. If the planner says the
            # prior evidence is already sufficient, short-circuit before the
            # reasoning branch and answer from the pinned prior artifacts.
            kbinfos = build_kbinfos_from_prior_state(
                prior_turn_state,
                prior_reference,
                selected_chunks=pinned_prior_chunks,
            )
            selection_mode = "reuse"
            logging.info(
                "Follow-up plan reused prior evidence without fresh retrieval: mode=%s chunks=%d docs=%d",
                follow_up_plan.mode,
                len(kbinfos.get("chunks", [])),
                len(kbinfos.get("doc_aggs", [])),
            )
        elif reasoning_enabled(prompt_config, kwargs):
            reasoner = DeepResearcher(
                chat_mdl,
                prompt_config,
                partial(
                    retriever.retrieval,
                    embd_mdl=embd_mdl,
                    tenant_ids=tenant_ids,
                    kb_ids=dialog.kb_ids,
                    page=1,
                    page_size=dialog.top_n,
                    similarity_threshold=0.2,
                    vector_similarity_weight=0.3,
                    doc_ids=retrieval_doc_ids,
                ),
                internet_enabled=use_web_search,
            )
            queue = asyncio.Queue()

            async def callback(msg: str):
                nonlocal queue
                await queue.put(msg + "<br/>")

            await callback("<START_DEEP_RESEARCH>")
            # The task copies the context at creation, so the label covers every call it makes.
            with call_kind("deep_research"):
                task = asyncio.create_task(reasoner.research(kbinfos, questions[-1], questions[-1], callback=callback))
            # invariant 203: the progress events go to a stream only; a non-stream consumer keeps the first event
            while True:
                msg = await queue.get()
                if msg.find("<START_DEEP_RESEARCH>") == 0:
                    if stream:
                        yield {"answer": "<retrieving>", "reference": {}, "audio_binary": None, "final": False}
                elif msg.find("<END_DEEP_RESEARCH>") == 0:
                    if stream:
                        yield {"answer": "</retrieving>", "reference": {}, "audio_binary": None, "final": False}
                    break
                elif stream:
                    yield {"answer": msg, "reference": {}, "audio_binary": None, "final": False}

            await task

        else:
            if embd_mdl:
                # P19 (2026-05-22): capture rerank_window once at the top of
                # the retrieval block so every retrieval call site (primary,
                # symbol-expansion fallback, visual backfill) honors the
                # operator override. Previously only the primary call had
                # it, so operator overrides silently fell back to the
                # auto-derived default on the fallback paths.
                operator_rerank_window = _coerce_optional_positive_int(
                    dialog.llm_setting.get("rerank_window")
                )
                # F12 (2026-05-22): operator override for the hybrid rerank
                # blend α (weight given to the cross-encoder vs the topical
                # RRF signal). None → search.py applies the modality-aware
                # default (0.7 vision-fusion path / 1.0 text-only path).
                operator_rerank_blend_alpha = _coerce_optional_blend_alpha(
                    dialog.llm_setting.get("rerank_blend_alpha")
                )
                kbinfos = await retriever.retrieval(
                    retrieval_query,
                    embd_mdl,
                    tenant_ids,
                    dialog.kb_ids,
                    1,
                    retrieval_top_n,
                    retrieval_threshold,
                    dialog.vector_similarity_weight,
                    doc_ids=retrieval_doc_ids,
                    top=retrieval_top_k,
                    rerank_candidates_count=rerank_candidates_count,
                    aggs=True,
                    rerank_mdl=rerank_mdl,
                    rerank_window=operator_rerank_window,
                    rerank_blend_alpha=operator_rerank_blend_alpha,
                    rank_feature=label_question(retrieval_query, kbs), symbol_domains=symbol_domains,
                    vision_rrf_weights=dialog.llm_setting.get("vision_rrf_weights"),
                    vision_rrf_k=dialog.llm_setting.get("vision_rrf_k"),
                    vision_topk=dialog.llm_setting.get("vision_topk"),
                    vision_sparse_topk=dialog.llm_setting.get("vision_sparse_topk"),
                    vision_candidate_k=dialog.llm_setting.get("vision_candidate_k"),
                    vision_rerank_mdl=vision_rerank_mdl,
                    vision_rerank_min_relative=dialog.llm_setting.get("vision_rerank_min_relative"),
                    prefer_vision_regions=prefer_vision_regions,
                    vision_grounding_enabled=toggle_state.grounding_enabled,
                    vision_grounding_topk=dialog.llm_setting.get("vision_grounding_topk"),
                )
                if (
                    not kbinfos.get("chunks")
                    and toggle_state.refine_multiturn_enabled
                    and len(raw_questions) > 1
                ):
                    fallback_query = _expand_query_with_symbols(" ".join(raw_questions), domains=symbol_domains)
                    if fallback_query != retrieval_query:
                        kbinfos = await retriever.retrieval(
                            fallback_query,
                            embd_mdl,
                            tenant_ids,
                            dialog.kb_ids,
                            1,
                            retrieval_top_n,
                            retrieval_threshold,
                            dialog.vector_similarity_weight,
                            doc_ids=retrieval_doc_ids,
                            top=retrieval_top_k,
                            rerank_candidates_count=rerank_candidates_count,
                            aggs=True,
                            rerank_mdl=rerank_mdl,
                            rerank_window=operator_rerank_window,  # P19
                            rerank_blend_alpha=operator_rerank_blend_alpha,  # F12
                            rank_feature=label_question(fallback_query, kbs), symbol_domains=symbol_domains,
                            vision_rrf_weights=dialog.llm_setting.get("vision_rrf_weights"),
                            vision_rrf_k=dialog.llm_setting.get("vision_rrf_k"),
                            vision_topk=dialog.llm_setting.get("vision_topk"),
                            vision_sparse_topk=dialog.llm_setting.get("vision_sparse_topk"),
                            vision_candidate_k=dialog.llm_setting.get("vision_candidate_k"),
                            vision_rerank_mdl=vision_rerank_mdl,
                            vision_rerank_min_relative=dialog.llm_setting.get("vision_rerank_min_relative"),
                            prefer_vision_regions=prefer_vision_regions,
                            vision_grounding_enabled=toggle_state.grounding_enabled,
                            vision_grounding_topk=dialog.llm_setting.get("vision_grounding_topk"),
                        )
                initial_visual_hits = _visual_hits(kbinfos.get("chunks", []))
                if any_vision_kb and (multimodal_final_answer_requested or expansion_enabled) and not initial_visual_hits:
                    # Keep the visual backfill on the same retrieval scope as the
                    # current turn. Using raw multi-turn questions or prior docs
                    # here can silently reintroduce stale topic context even after
                    # the follow-up planner has decided the turn is fresh.
                    fallback_doc_ids = retrieval_doc_ids or None
                    fallback_query = retrieval_query
                    visual_kbinfos = await retriever.retrieval(
                        fallback_query,
                        embd_mdl,
                        tenant_ids,
                        dialog.kb_ids,
                        1,
                        retrieval_top_n,
                        retrieval_threshold,
                        dialog.vector_similarity_weight,
                        doc_ids=fallback_doc_ids or None,
                        top=retrieval_top_k,
                        rerank_candidates_count=rerank_candidates_count,
                        aggs=True,
                        rerank_mdl=rerank_mdl,
                        rerank_window=operator_rerank_window,  # P19
                        rerank_blend_alpha=operator_rerank_blend_alpha,  # F12
                        rank_feature=label_question(fallback_query, kbs), symbol_domains=symbol_domains,
                        vision_rrf_weights=dialog.llm_setting.get("vision_rrf_weights"),
                        vision_rrf_k=dialog.llm_setting.get("vision_rrf_k"),
                        vision_topk=dialog.llm_setting.get("vision_topk"),
                        vision_sparse_topk=dialog.llm_setting.get("vision_sparse_topk"),
                        vision_candidate_k=dialog.llm_setting.get("vision_candidate_k"),
                        vision_rerank_mdl=vision_rerank_mdl,
                        vision_rerank_min_relative=dialog.llm_setting.get("vision_rerank_min_relative"),
                        prefer_vision_regions=True,
                        vision_grounding_enabled=toggle_state.grounding_enabled,
                        vision_grounding_topk=dialog.llm_setting.get("vision_grounding_topk"),
                    )
                    if kbinfos.get("chunks"):
                        kbinfos["chunks"] = _merge_chunk_lists(visual_kbinfos.get("chunks", []), kbinfos["chunks"])
                    else:
                        kbinfos = visual_kbinfos
                elif initial_visual_hits:
                    logging.info(
                        "Skip extra visual retrieval fallback: initial retrieval already returned %d vision hits",
                        len(initial_visual_hits),
                    )
                if prompt_config.get("toc_enhance"):
                    cks = await retriever.retrieval_by_toc(" ".join(questions), kbinfos["chunks"], tenant_ids, chat_mdl, dialog.top_n)
                    if cks:
                        kbinfos["chunks"] = cks
                retrieval_visual_expansion = _retrieval_prefers_visual_expansion(kbinfos["chunks"])
                if _should_collapse_children_to_parents(kbinfos["chunks"], prefer_vision_regions=prefer_vision_regions):
                    kbinfos["chunks"] = retriever.retrieval_by_children(kbinfos["chunks"], tenant_ids)
                symbol_sensitive_expansion = _needs_symbol_sensitive_expansion(" ".join(questions), kbinfos["chunks"])
            if not retrieval_skipped_by_gate and not follow_up_plan.skip_retrieval and use_web_search:
                web_search = create_web_search_provider(prompt_config)
                web_res = web_search.retrieve_chunks(" ".join(questions))
                kbinfos["chunks"].extend(web_res["chunks"])
                kbinfos["doc_aggs"].extend(web_res["doc_aggs"])
            if not retrieval_skipped_by_gate and not follow_up_plan.skip_retrieval and prompt_config.get("use_kg"):
                # The visual-graph master gate lives inside KGSearch.retrieval
                # (invariant #51.18) so every KG entry point is covered, not
                # just this one.
                default_chat_model = get_tenant_default_model_by_type(dialog.tenant_id, LLMType.CHAT)
                ck = await settings.kg_retriever.retrieval(
                    " ".join(questions), tenant_ids, dialog.kb_ids, embd_mdl, LLMBundle(dialog.tenant_id, default_chat_model, trace_context=trace_context, langfuse_session_id=session_id)
                )
                if ck["content_with_weight"]:
                    kbinfos["chunks"].insert(0, ck)

    if include_reference_metadata:
        logging.debug(
            "reference_metadata enrichment enabled for async_chat: chunk_count=%d metadata_fields=%s",
            len(kbinfos.get("chunks", [])),
            metadata_fields,
        )
        _enrich_chunks_with_document_metadata(kbinfos.get("chunks", []), metadata_fields)

    if follow_up_plan.pin_prior or follow_up_plan.carry_prior_to_prompt:
        kbinfos["chunks"] = carry_forward_prior_chunks(
            kbinfos.get("chunks", []),
            follow_up_plan,
            prior_turn_state,
            max_chunks=max(1, int(dialog.top_n or 1)),
        )

        if follow_up_plan.pin_prior and kbinfos.get("chunks"):
            prior_weight = _compute_prior_weight(
                kbinfos.get("chunks", []),
                prior_chunks,
            )
            logging.info(
                "Follow-up plan locality: mode=%s prior_weight=%.2f prior_chunks=%d current_chunks=%d",
                follow_up_plan.mode,
                prior_weight,
                len(prior_chunks or []),
                len(kbinfos.get("chunks", [])),
            )
            # Follow-up RETRIEVAL must score every KB document by the same measures — we do
            # NOT re-rank fresh candidates by proximity to the prior turn's documents
            # (prior-cluster bias removed 2026-06-23). Preferring already-fetched docs
            # suppressed genuinely relevant evidence that lives in OTHER documents of the
            # same domain (a follow-up on "physical exercises" lost a passage in a different
            # book because the prior treatment doc was boosted above it). `prior_weight` is
            # still computed and used DOWNSTREAM for prompt/evidence-selection continuity —
            # it just no longer puts a thumb on the retrieval ranking.
    elif not follow_up_plan.pin_prior:
        prior_weight = 0.0
        logging.info(
            "Follow-up plan mode=%s → no prior locality bias applied",
            follow_up_plan.mode,
        )

    if kbinfos.get("chunks") and not symbol_sensitive_expansion:
        symbol_sensitive_expansion = _needs_symbol_sensitive_expansion(" ".join(questions), kbinfos["chunks"])
    if kbinfos.get("chunks") and not retrieval_visual_expansion:
        retrieval_visual_expansion = _retrieval_prefers_visual_expansion(kbinfos["chunks"])

    question_text = " ".join(questions)
    question_terms = _query_terms(question_text)

    kb_prompt_max_chunks = max(1, int(dialog.top_n or 1))
    section_pages = []
    if kbinfos.get("chunks"):
        section_pages = await _section_page_cluster(
            kbinfos.get("chunks", []),
            tenant_ids=tenant_ids,
            kb_ids=dialog.kb_ids,
            query_terms=question_terms,
            max_chunks=kb_prompt_max_chunks,
        )
    selection_prior_chunks = prior_chunks if prior_weight > 0 else None
    # Invariant 162: a numbered section named in the question ("5.1 Decoctions") commits to the ONE
    # section whose heading matches number + whole title exactly; resolved before evidence selection and
    # also when retrieval returned nothing. None or several → not routed, and the answer says so.
    section_catalog = OutlineCatalog(tenant_ids=tenant_ids, kb_ids=list(dialog.kb_ids or []))
    with call_kind("section.resolve"):
        section_resolutions = await resolve_section_references([latest_query, question_text], section_catalog, scoped_doc_ids)
    section_routed = any(res.routed for res in section_resolutions)
    # Invariant 158: candidate → classify → select once. A scattered result shape only makes the
    # turn a catalog CANDIDATE; the latest request's answer shape decides. Classified at most once
    # per turn (the follow-up retry below reuses it) and only for candidate turns.
    answer_shape_state = {"resolved": False, "shape": None}

    async def _answer_shape_for(candidate_chunks, candidate_section_pages, candidate_terms, candidate_prior_weight):
        if section_routed:
            # invariant 162: the question named ONE section — its shape is focused (None would keep the
            # structural catalog decision: measured live, routed §5.1 turns ran mode=catalog)
            answer_shape_state.update(resolved=True, shape="focused")  # the evidence trace shows it
            return "focused"
        if answer_shape_state["resolved"]:
            return answer_shape_state["shape"]
        if not catalog_candidate(
            candidate_chunks,
            symbol_sensitive_query=symbol_sensitive_expansion,
            max_chunks=kb_prompt_max_chunks,
            prior_chunks=selection_prior_chunks,
            section_pages=candidate_section_pages,
            query_terms=candidate_terms,
            prior_weight=candidate_prior_weight,
            follow_up_mode=follow_up_plan.mode,
        ):
            return None
        answer_shape_state["resolved"] = True
        prior_turns = [
            f"{m['role'].upper()}: {m.get('content', '')}"
            for m in [m for m in messages if m.get("role") in ("user", "assistant")][:-1]
        ]
        with call_kind("shape.classify"):
            shape, info = await classify_answer_shape(latest_query, prior_turns, chat_mdl)
        answer_shape_state["shape"] = shape
        logging.info(
            "Answer-shape classification (invariant 158): shape=%s outcome=%s attempts=%s cache_hit=%s turns=%s/%s elapsed_s=%s deadline_s=%s",
            shape or "unresolved", info["outcome"], info["attempts"], info["cache_hit"],
            info["turns_kept"], info["turns_total"], info["elapsed_s"], info["deadline_s"],
        )
        if shape is None:
            # Resolve to the measured safe side: catalog broke focused questions, ranked never broke a list.
            logging.warning("answer shape unresolved (%s); answering ranked, not catalog", info["outcome"])
            answer_shape_state["shape"] = "unresolved"
            return "unresolved"
        return shape

    retrieved_top_ids = [str(get_value(ck, "chunk_id", "id")) for ck in (kbinfos.get("chunks") or [])[:_EVIDENCE_TRACE_TOP_K]]
    answer_shape = await _answer_shape_for(kbinfos.get("chunks", []), section_pages, question_terms, prior_weight)
    prompt_candidates, selection_mode, prompt_diagnostics = _select_prompt_evidence(
        kbinfos.get("chunks", []),
        symbol_sensitive_query=symbol_sensitive_expansion,
        max_chunks=kb_prompt_max_chunks,
        prior_chunks=selection_prior_chunks,
        section_pages=section_pages,
        query_terms=question_terms,
        prior_weight=prior_weight,
        return_diagnostics=True,
        follow_up_mode=follow_up_plan.mode,
        answer_shape=answer_shape,
    )
    prompt_candidates = enforce_follow_up_prompt_candidates(
        prompt_candidates,
        follow_up_plan,
        prior_turn_state,
        max_chunks=kb_prompt_max_chunks,
    )
    evidence_assessment = prompt_diagnostics.evidence_assessment
    retry_decision = "not_needed"
    retry_query = None
    if (
        embd_mdl
        and not retrieval_skipped_by_gate
        and not follow_up_plan.skip_retrieval
        and not reasoning_enabled(prompt_config, kwargs)
        and toggle_state.refine_multiturn_enabled
        and _should_retry_followup_retrieval(
            latest_query=latest_query,
            retrieval_query=question_text,
            selection_mode=selection_mode,
            prior_weight=prior_weight,
            evidence_assessment=evidence_assessment,
            cross_languages_enabled=bool(prompt_config.get("cross_languages")),
        )
    ):
        fallback_query = _expand_query_with_symbols(latest_query, domains=symbol_domains)
        retry_query = fallback_query
        retry_decision = "attempted"
        logging.info(
            "Follow-up retrieval retry: literal query=%r rewritten_query=%r coverage=%.2f support=%.2f/%.2f",
            fallback_query,
            question_text,
            evidence_assessment.coverage,
            evidence_assessment.selected_support,
            evidence_assessment.available_support,
        )
        fallback_kbinfos = await retriever.retrieval(
            fallback_query,
            embd_mdl,
            tenant_ids,
            dialog.kb_ids,
            1,
            retrieval_top_n,
            retrieval_threshold,
            dialog.vector_similarity_weight,
            doc_ids=retrieval_doc_ids,
            top=retrieval_top_k,
            rerank_candidates_count=rerank_candidates_count,
            aggs=True,
            rerank_mdl=rerank_mdl,
            # P19 (2026-05-22): this is the follow-up retry retrieval path,
            # outside the initial-retrieval scope where operator_rerank_window
            # was defined. Recompute from dialog.llm_setting so the operator
            # override reaches the retry too.
            rerank_window=_coerce_optional_positive_int(dialog.llm_setting.get("rerank_window")),
            rerank_blend_alpha=_coerce_optional_blend_alpha(dialog.llm_setting.get("rerank_blend_alpha")),  # F12
            rank_feature=label_question(fallback_query, kbs), symbol_domains=symbol_domains,
            vision_rrf_weights=dialog.llm_setting.get("vision_rrf_weights"),
            vision_rrf_k=dialog.llm_setting.get("vision_rrf_k"),
            vision_topk=dialog.llm_setting.get("vision_topk"),
            vision_sparse_topk=dialog.llm_setting.get("vision_sparse_topk"),
            vision_candidate_k=dialog.llm_setting.get("vision_candidate_k"),
            vision_rerank_mdl=vision_rerank_mdl,
            vision_rerank_min_relative=dialog.llm_setting.get("vision_rerank_min_relative"),
            prefer_vision_regions=prefer_vision_regions,
            vision_grounding_enabled=toggle_state.grounding_enabled,
            vision_grounding_topk=dialog.llm_setting.get("vision_grounding_topk"),
        )
        fallback_chunks = fallback_kbinfos.get("chunks", [])
        if fallback_chunks:
            fallback_terms = _query_terms(fallback_query) or question_terms
            fallback_section_pages = await _section_page_cluster(
                fallback_chunks,
                tenant_ids=tenant_ids,
                kb_ids=dialog.kb_ids,
                query_terms=fallback_terms,
                max_chunks=kb_prompt_max_chunks,
            )
            fallback_shape = await _answer_shape_for(fallback_chunks, fallback_section_pages, fallback_terms, 0.0)
            fallback_prompt_candidates, fallback_selection_mode, fallback_diagnostics = _select_prompt_evidence(
                fallback_chunks,
                symbol_sensitive_query=symbol_sensitive_expansion,
                max_chunks=kb_prompt_max_chunks,
                prior_chunks=selection_prior_chunks,
                section_pages=fallback_section_pages,
                query_terms=fallback_terms,
                prior_weight=0.0,
                return_diagnostics=True,
                follow_up_mode=follow_up_plan.mode,
                answer_shape=fallback_shape,
            )
            fallback_prompt_candidates = enforce_follow_up_prompt_candidates(
                fallback_prompt_candidates,
                follow_up_plan,
                prior_turn_state,
                max_chunks=kb_prompt_max_chunks,
            )
            fallback_assessment = fallback_diagnostics.evidence_assessment
            if (
                fallback_assessment.sufficient and not evidence_assessment.sufficient
            ) or (
                fallback_assessment.coverage > evidence_assessment.coverage + _FOLLOWUP_RETRY_COVERAGE_DELTA
            ):
                prompt_candidates = fallback_prompt_candidates
                selection_mode = fallback_selection_mode
                evidence_assessment = fallback_assessment
                prompt_diagnostics = fallback_diagnostics
                kbinfos["chunks"] = _merge_chunk_lists(fallback_chunks, kbinfos.get("chunks", []))
                # The accepted package is the retry's: trace ITS best hits (invariant 158).
                retrieved_top_ids = [str(get_value(ck, "chunk_id", "id")) for ck in fallback_chunks[:_EVIDENCE_TRACE_TOP_K]]
                kbinfos["doc_aggs"] = _merge_doc_aggs(
                    fallback_kbinfos.get("doc_aggs", []),
                    kbinfos.get("doc_aggs", []),
                )
                retry_decision = "accepted"
                logging.info(
                    "Follow-up retrieval retry accepted: coverage=%.2f support=%.2f/%.2f selection_mode=%s",
                    evidence_assessment.coverage,
                    evidence_assessment.selected_support,
                    evidence_assessment.available_support,
                    selection_mode,
                )
            else:
                retry_decision = "rejected"
                logging.info(
                    "Follow-up retrieval retry rejected: coverage=%.2f support=%.2f/%.2f",
                    fallback_assessment.coverage,
                    fallback_assessment.selected_support,
                    fallback_assessment.available_support,
                )
        else:
            retry_decision = "no_results"
    _log_followup_decision_metrics(
        latest_query=latest_query,
        retrieval_query=question_text,
        prior_weight=prior_weight,
        selection_mode=selection_mode,
        diagnostics=prompt_diagnostics,
        retry_decision=retry_decision,
        retry_query=retry_query,
    )
    # Continuation pull-in (2026-07-06): torn evidence (a chunk ending
    # mid-structure — dangling "Step 4" headings etc.) gets its successor
    # chunk APPENDED to the package before any downstream use. Additive only,
    # order untouched; failures degrade to the unextended package.
    prompt_candidates = await extend_with_continuation_chunks(
        prompt_candidates,
        tenant_ids=tenant_ids,
        kb_ids=dialog.kb_ids,
    )
    # Invariant 162, final package: the routed section first (the operator named it), then every
    # selected chunk of an outlined document replaced at its own rank by its heading segment as a group
    # of ordinary member chunks (kb_prompt emits a group whole or not at all). A catalog turn lists
    # scattered examples by design — its selected chunks stay single.
    section_manifests: list[dict] = []
    section_outcomes: list[dict] = []
    if section_catalog.kb_ids:
        prompt_candidates, section_manifests, section_outcomes = await assemble_section_groups(
            prompt_candidates, section_resolutions, section_catalog,
            group_selected=selection_mode != "catalog",
        )
    _log_evidence_trace(
        "selected", retrieved_top_ids,
        {str(get_value(ck, "chunk_id", "id")): "selected" for ck in prompt_candidates},
        f"mode={selection_mode} shape={answer_shape_state['shape'] or 'not_candidate'}",
    )
    # RFC §8: hydrate region-backed members[] onto tier1 GROUP chunks for the citation
    # card. Card gold ONLY — inert to the LLM prompt (kb_prompt reads content) and the
    # grounder (reads display_image_id + content). Done here, before _prioritize/_focus
    # (which return the same dict objects), so members[] rides through to chunks_format.
    # A no-op unless GROUP chunks with region ids are present (off by default).
    await _hydrate_group_members(prompt_candidates, tenant_ids, dialog.kb_ids)
    multimodal_answer_mode = _multimodal_answer_mode(
        passage_extraction_query=passage_extraction_query,
        selection_mode=selection_mode,
    )
    multimodal_prefers_source_chunk_crops = _multimodal_prefers_source_chunk_crops(
        multimodal_answer_mode=multimodal_answer_mode,
        prompt_chunks=prompt_candidates,
        symbol_sensitive_expansion=symbol_sensitive_expansion,
    )
    # Invariant 163: ONE ranked package feeds both the text prompt and the grounder. Consumers take
    # from the front (kb_prompt: per-document allowance + budget; grounding: its top-k image budget), so
    # any reorder decides what survives. The lexical prioritize/focus pair that used to reorder here made
    # kb_prompt drop the rank-0 chunk (`removed:per_doc_allowance`, live) and made "grounding top-k" ground
    # the lexically-favoured candidates instead of the top-ranked ones.
    multimodal_prompt_candidates = prompt_candidates
    multimodal_preflight_mdl = None
    multimodal_preflight_image_ids = []
    if multimodal_final_answer_requested:
        multimodal_preflight_mdl = _resolve_grounder_model(dialog, chat_mdl)
        if multimodal_preflight_mdl:
            preflight_image_budget = _multimodal_image_budget(
                multimodal_answer_mode,
                prompt_chunk_count=len(multimodal_prompt_candidates),
                prefer_source_chunk_crops=multimodal_prefers_source_chunk_crops,
            )
            # Invariant 231 (P4): an existence check with no image bound; the budget is kept for the log line.
            multimodal_preflight_image_ids = await _prompt_image_ids(
                multimodal_prompt_candidates,
                tenant_ids=tenant_ids,
                kb_ids=dialog.kb_ids,
                prefer_source_chunk_crops=multimodal_prefers_source_chunk_crops,
                query_terms=question_terms,
            )
            logging.info(
                "Multimodal preflight image budget: mode=%s prompt_chunks=%d prefer_source_chunk_crops=%s mode_cap=%d budget_cap=%s final_limit=%d",
                multimodal_answer_mode,
                preflight_image_budget.prompt_chunk_count,
                multimodal_prefers_source_chunk_crops,
                preflight_image_budget.mode_cap,
                preflight_image_budget.budget_cap,
                preflight_image_budget.final_limit,
            )
    multimodal_final_answer_active = bool(multimodal_preflight_mdl and multimodal_preflight_image_ids)
    logging.info(
        "Multimodal preflight result: requested=%s grounder_model=%s prompt_images=%d prompt_image_ids=%s active=%s",
        multimodal_final_answer_requested,
        bool(multimodal_preflight_mdl),
        len(multimodal_preflight_image_ids),
        sorted({str(image_id) for image_id in multimodal_preflight_image_ids}),
        multimodal_final_answer_active,
    )
    logging.info(
        "Vision expansion gate: enabled=%s requested=%s active_multimodal=%s selection_mode=%s symbol_sensitive=%s retrieval_visual=%s any_vision_kb=%s llm_setting=%s prompt_config=%s",
        expansion_enabled,
        expansion_requested,
        multimodal_final_answer_active,
        selection_mode,
        symbol_sensitive_expansion,
        retrieval_visual_expansion,
        any_vision_kb,
        dialog_expansion_setting,
        legacy_prompt_expansion,
    )
    if _should_run_vision_answer_expansion(
        expansion_enabled=expansion_enabled,
        multimodal_final_answer_active=multimodal_final_answer_active,
        symbol_sensitive_expansion=symbol_sensitive_expansion,
        retrieval_visual_expansion=retrieval_visual_expansion,
    ):
        await expand_vision_hits(" ".join(questions), prompt_candidates, dialog.tenant_id, max_hits=2)
    prompt_kbinfos = dict(kbinfos)
    prompt_kbinfos["chunks"] = prompt_candidates
    gen_conf = _llm_generation_config(dialog.llm_setting)
    output_reserve = int(gen_conf.get("max_tokens") or gen_conf.get("max_completion_tokens") or 0)
    if output_reserve <= 0:
        mdl_cfg = getattr(chat_mdl, "model_config", None) or llm_model_config or {}
        output_reserve = int(mdl_cfg.get("max_completion_tokens") or 0)
    if output_reserve <= 0:
        logging.info("answer prompt budget: no generation max_tokens; reserving 0 output tokens")
    citation_reserve = 0
    if prompt_config.get("quote", True) and kwargs.get("quote", True) and not passage_extraction_query:
        citation_reserve = counted_prompt_tokens(citation_prompt())
    kwargs_empty = dict(kwargs)
    kwargs_empty["knowledge"] = ""
    try:
        system_without_knowledge = prompt_config["system"].format(**kwargs_empty)
    except Exception:
        system_without_knowledge = prompt_config.get("system") or ""
    style_for_budget = _domain_professional_style_suffix(question_text, symbol_domains)
    if any_vision_kb or symbol_sensitive_expansion:
        style_for_budget = f"\n\n{VISION_SYMBOL_FORMATTING_PROMPT}" + style_for_budget
    # Invariant 162: the unresolved-section note is only known after kb_prompt; reserve its worst case
    # (every reference unresolved or incomplete) before the evidence budget is derived.
    style_for_budget += render_unresolved_note(unresolved_reference_items(section_resolutions, None))
    system_without_knowledge = _sanitize_system_prompt(
        system_without_knowledge + style_for_budget + attachments_, prompt_config
    )
    history_for_budget = [
        re.sub(r"##\d+\$\$", "", m.get("content") or "")
        for m in messages
        if m.get("role") != "system"
    ]
    last_user_tokens = counted_prompt_tokens(history_for_budget[-1]) if history_for_budget else 0
    image_reserve = len(image_attachments) * IMAGE_TOKEN_RESERVE if (
        llm_model_config.get("model_type") == "chat" and image_attachments
    ) else 0
    tool_schema_tokens = 0
    if tools:
        try:
            tool_schema_tokens = counted_prompt_tokens(json.dumps(tools, ensure_ascii=False, default=str))
        except Exception:
            logging.exception("failed to count bound tool schemas; treating as irreducible overflow")
            tool_schema_tokens = 10**9
    # Evidence first: do not subtract middle history from the knowledge remainder.
    # Charge the knowledge wrapper the template will prepend when knowledges exist.
    irreducible = (
        counted_prompt_tokens(system_without_knowledge)
        + last_user_tokens
        + citation_reserve
        + image_reserve
        + tool_schema_tokens
        + counted_prompt_tokens(KNOWLEDGE_SEPARATOR)
    )
    model_key = (llm_model_config.get("llm_name") or llm_model_config.get("model_name") or "")
    knowledge_budget = derive_prompt_budget(
        max_tokens,
        irreducible,
        output_reserve=output_reserve,
        observed_ratio=observed_prompt_ratio(model_key),
    )
    prompt_emission: list[dict] = []
    knowledges, prompt_chunks = kb_prompt(
        prompt_kbinfos,
        knowledge_budget,
        max_chunks_per_doc=kb_prompt_max_chunks,
        return_chunks=True,
        separator=KNOWLEDGE_SEPARATOR,
        budget_is_exact=True,
        emission_out=prompt_emission,
        groups=section_manifests,
    )
    _log_evidence_trace(
        "prompt", retrieved_top_ids,
        {str(e["id"]): f"{e['status']} {e['kept_chars']}/{e['total_chars']}" for e in prompt_emission},
    )
    section_report = group_completeness(section_manifests, prompt_emission)
    if section_report:
        logging.info("Evidence trace [groups]: %s", section_report)
    if section_outcomes:
        # invariant 201: every examined selection chunk, grouped or not, with its status and span
        logging.info("Evidence trace [segments]: %s", section_outcomes)
    section_items = unresolved_reference_items(section_resolutions, section_report)
    section_note = render_unresolved_note(section_items)
    final_evidence_source = "text"
    answer_kept_status: dict[int, str] | None = None  # condensed fallback: chunk index → kept status
    evidence_ledger = EvidenceLedger.from_prompt_chunks(prompt_chunks)
    logging.debug(
        "kb_prompt: %d chunks -> %d knowledges (max_chunks_per_doc=%d)",
        len(kbinfos.get("chunks", [])), len(knowledges),
        kb_prompt_max_chunks,
    )
    logging.debug("{}->{}".format(" ".join(questions), "\n->".join(knowledges)))

    retrieval_ts = timer()
    # Attachments (text or images) are context the model can still answer
    # from, so the configured fallback must not eat the request before the
    # images reach the model.
    if (
        _empty_response_applies(knowledges, text_attachments_content, image_attachments, image_files)
        and prompt_config.get("empty_response")
        and not multimodal_final_answer_active
    ):
        # The configured empty reply uses no evidence; trace it so a lost top hit ends visibly (inv-158).
        _log_evidence_trace("answer", retrieved_top_ids, {}, "source=empty_response")
        empty_res = prompt_config["empty_response"]
        # invariant 162: an unresolved section reference is still stated on the no-evidence reply
        section_reply = render_unresolved_reply(section_items)
        if section_reply:
            empty_res = f"{section_reply}\n\n{empty_res}"
        logging.debug("async_chat empty_response path: empty_res=%r tts_mdl=%r", empty_res, tts_mdl)
        # HTML-escape for frontend display so DOMPurify does not strip
        # unknown tags (e.g. <abc> → &lt;abc&gt;), which would otherwise
        # leave the content blank and stall the UI on "Searching…".
        # The raw value is still used for TTS (which has its own tag-
        # stripping in clean_tts_text).
        escaped_answer = html.escape(empty_res)
        # invariant 203: a non-stream consumer keeps the first event, so only a stream gets the placeholder
        if stream:
            yield {"answer": escaped_answer, "reference": {}, "prompt": "", "audio_binary": None, "final": False}
        yield {"answer": escaped_answer, "reference": kbinfos, "prompt": "\n\n### Query:\n%s" % " ".join(questions), "audio_binary": await _tts_async(tts_mdl, empty_res), "final": True}
        return

    # Only overwrite kwargs["knowledge"] when retrieval produced something;
    # otherwise preserve any caller-supplied value (upstream).
    knowledge_text = KNOWLEDGE_SEPARATOR.join(knowledges)
    if knowledge_text:
        kwargs["knowledge"] = KNOWLEDGE_SEPARATOR + knowledge_text
    else:
        kwargs.setdefault("knowledge", "")
    style_suffix = ""
    if _contains_domain_symbols(kwargs["knowledge"]):
        style_suffix += f"\n\n{VISION_SYMBOL_FORMATTING_PROMPT}"
    style_suffix += _domain_professional_style_suffix(question_text, symbol_domains)
    style_suffix_without_note = style_suffix  # invariant 231 (S-C C2f'): R3 carries the delivery note instead
    style_suffix += section_note  # invariant 162 (reserved above; also carried by the condensed fallbacks)

    system_content = prompt_config["system"].format(**kwargs) + style_suffix + attachments_
    # If knowledge was retrieved but the template has no {knowledge}
    # placeholder, auto-append it so the LLM still sees the context (upstream).
    if knowledges and "{knowledge}" not in prompt_config.get("system", ""):
        system_content += kwargs["knowledge"]
    system_content = _sanitize_system_prompt(system_content, prompt_config)
    msg = [{"role": "system", "content": system_content}]
    prompt4citation = ""
    # RC-232a: the request's citation preference alone, independent of text knowledge and of the extraction route.
    # The grounded Stage-2 route keys on it (an image-only package has no `knowledges` but still cites when asked);
    # every quote-on turn keeps its pre-RC-232a behaviour.
    citations_requested = bool(prompt_config.get("quote", True) and kwargs.get("quote", True))
    citation_enabled = bool(knowledges and citations_requested and not passage_extraction_query)
    structured_citation_attribution = toggle_state.structured_citation_attribution  # RC-241 (inv-256): coerced once
    if citation_enabled:
        prompt4citation = citation_prompt()
    answer_penalties_disclosed = False

    def _without_answer_penalties(conf: dict) -> dict:
        """`conf` for a cited answer or grounding request; the first non-zero removal of the turn is logged."""
        nonlocal answer_penalties_disclosed
        stripped, removed = strip_answer_penalties(conf)
        if removed and not answer_penalties_disclosed:
            answer_penalties_disclosed = True
            _log_stripped_answer_penalties(removed)
        return stripped

    msg.extend([{"role": m["role"], "content": re.sub(r"##\d+\$\$", "", m["content"])} for m in messages if m["role"] != "system"])
    fit_budget = derive_prompt_budget(
        max_tokens,
        image_reserve + citation_reserve + tool_schema_tokens,
        output_reserve=output_reserve,
        observed_ratio=observed_prompt_ratio(model_key),
    )
    used_token_count, msg = reduce_history_to_fit(msg, fit_budget)
    if llm_model_config["model_type"] == "chat" and image_attachments:
        if dialog_model_vision_capable(dialog):
            convert_last_user_msg_to_multimodal(msg, image_attachments, factory)
        else:
            # Text-only chat models reject image content blocks at the
            # provider (e.g. Zhipu GLM error 1210: messages.content.type
            # only allows 'text'); answer from the text alone instead.
            logging.info("async_chat: dropping image attachments for text-only chat model")
    assert len(msg) >= 2, f"assembled prompt has bug: {msg}"
    prompt = msg[0]["content"]

    text_answer_mdl = chat_mdl
    text_answer_prompt = prompt + prompt4citation
    text_answer_history = msg[1:]
    text_answer_images = image_files if llm_type != "chat" else None
    text_answer_gen_conf = gen_conf
    final_answer_mdl = text_answer_mdl
    final_answer_prompt = text_answer_prompt
    final_answer_history = text_answer_history
    final_answer_images = text_answer_images
    final_gen_conf = text_answer_gen_conf
    # The text answer and the grounded Stage-2 prompt both ask for a citation channel only with citations on
    # (RC-232a: Stage-2 renders `citations_off`).
    final_answer_cites = citation_enabled
    # Grounding sees the Top-K package (`multimodal_prompt_candidates`), not
    # the token-fitted `kb_prompt` subset. Token packing is for the text
    # answer prompt only; otherwise a large ranked page never reaches Stage-1.
    if multimodal_final_answer_requested:
        multimodal_prompt_chunks = multimodal_prompt_candidates
    else:
        multimodal_prompt_chunks = prompt_chunks
        trace_record("route", route="R0")
    direct_final_answer = None
    multimodal_evidence_indices: set[int] = set()
    # Default so the closure-captured reference in decorate_answer is always
    # bound; only the grounded branch at ~1517 actually populates it.
    evidence_for_prompt: str = ""
    grounded_answer_windows: list[tuple[str, str]] = []
    # Invariant 231 (S-C C2e/C2f): the delivery record of the route that exited to STAGE2/R3/R2x/R2y (with its
    # not-admitted and not-sent units), the units each answer window carries, and the units a reply suffix names.
    turn_delivery = None
    turn_not_admitted: list[str] = []
    turn_partial: str | None = None  # the single call's partly admitted unit (unit:images_partial)
    turn_member_images: dict[int, str] = {}  # package member → first image coverage missed (review F4)
    turn_not_sent: tuple = ()
    window_unit_ids: list[list[str]] = []
    unanswered_units: list[str] = []
    reply_suffix_kind = ""
    repetition_stopped = False  # RC-144 U5/U6: a generated answer (or answer window) was trimmed of a runaway tail
    multimodal_images_count: int = 0
    multimodal_prompt_image_specs: list[dict] = []
    grounded_visual_evidence: str = ""
    # Maps grounder locators (Page/Text/Image) to Evidence indices for this turn.
    # Populated only when grounded indexed evidence is built below, so it is
    # always paired with this turn's freshly generated answer (never a stale one).
    locator_index_map: dict[tuple[str, int], tuple[int, ...]] = {}
    if multimodal_final_answer_requested:
        prefer_source_chunk_crops = multimodal_prefers_source_chunk_crops
        multimodal_mdl = multimodal_preflight_mdl or _resolve_grounder_model(dialog, chat_mdl)
        multimodal_gen_conf = _multimodal_generation_config(gen_conf)
        locator_text = ""
        # Always bound: the condensed-fallback path (grounding produced no usable
        # evidence) re-reads this to rebuild [ID:N]-citeable knowledge, and it is
        # only assigned inside the should_build_locator_text branch below.
        source_chunk_payloads: dict[str, dict] = {}
        grounding_mode = "qa" if multimodal_answer_mode == "ranked" else multimodal_answer_mode
        vlm_max_tokens = int(getattr(multimodal_mdl, "max_length", 0) or 0) if multimodal_mdl else 0
        multimodal_source_chunk_payloads: dict[str, dict] = {}
        should_build_locator_text = multimodal_answer_mode != "catalog" or prefer_source_chunk_crops
        if should_build_locator_text:
            source_chunk_ids = []
            for chunk in multimodal_prompt_chunks:
                source_chunk_ids.extend(_multimodal_source_chunk_ids(chunk))
            source_chunk_payloads = await _fetch_source_chunk_fields(
                tenant_ids,
                dialog.kb_ids,
                source_chunk_ids,
                ["content_with_weight", "page_num_int", "position_int", "img_id", "source_blocks_json"],
            )
            if prefer_source_chunk_crops:
                multimodal_source_chunk_payloads = source_chunk_payloads
        # Pre-fetch payloads once so the budget can size to actual pages-per-chunk
        # (multi-page evidence) and the spec builder reuses the same payloads.
        if prefer_source_chunk_crops and not multimodal_source_chunk_payloads:
            multimodal_source_chunk_payloads = await _fetch_source_chunk_payloads_for_specs(
                multimodal_prompt_chunks,
                tenant_ids=tenant_ids,
                kb_ids=dialog.kb_ids,
            )
        # Invariant 208: the page frames positional crops are mapped through, read once for every spec build below.
        multimodal_page_frames: dict[str, dict] = {}
        if prefer_source_chunk_crops:
            multimodal_page_frames = await _fetch_page_frames(
                multimodal_prompt_chunks,
                multimodal_source_chunk_payloads,
                tenant_ids=tenant_ids,
                kb_ids=dialog.kb_ids,
                query_terms=question_terms,
            )
        # `evidence_summary` numbers image-eligible chunks as [Image S]; the
        # same filter is applied in `_index_grounded_evidence`'s slot map so
        # the grounder's [Image S] output maps back to the right chunk.
        # Computed AFTER the source-payload fetch so source-routed chunks
        # (no direct image_id, but a source payload with one) are included.
        evidence_summary = _multimodal_evidence_summary(
            multimodal_prompt_chunks,
            source_chunk_payloads=multimodal_source_chunk_payloads,
        )
        multimodal_pages_per_chunk = _pages_per_chunk(
            multimodal_prompt_chunks,
            multimodal_source_chunk_payloads,
            query_terms=question_terms,
        )
        base_grounding_prompt = PROMPT_JINJA_ENV.from_string(VISION_MULTIMODAL_GROUNDING_PROMPT).render(
            mode=grounding_mode,
            question=question_text,
            evidence_summary=evidence_summary,
            locator_text="",
        )
        base_grounding_prompt_tokens = num_tokens_from_string(base_grounding_prompt) if vlm_max_tokens else 0
        text_only_indices = _text_only_chunk_indices(multimodal_prompt_chunks)
        # Invariant 231 (B2b-2a, W0): the turn's evidence units (singletons included) and the page clause, once per
        # grounded turn before ROUTE. The page-image documents are read as the single-call spec builder reads them.
        grounding_units = build_evidence_units(multimodal_prompt_chunks, section_manifests)
        # S-C C2g: the grounded answer's note is the delivery note (C2f), known only after grounding; every budget
        # measured before it (FRAG(R1)'s answer overhead, R3's condensed packing) reserves its worst case.
        reserved_delivery_note = worst_case_delivery_note(
            section_resolutions, grounding_units, multimodal_prompt_chunks, section_manifests,
        )
        page_clause = GROUNDING_PAGE_CLAUSE
        page_image_doc_ids = (
            await _page_image_doc_ids_for_chunks(multimodal_prompt_chunks) if prefer_source_chunk_crops else None
        )
        image_eligible_indices = _image_eligible_chunk_indices(
            multimodal_prompt_chunks, multimodal_source_chunk_payloads, page_clause=page_clause,
            page_image_doc_ids=page_image_doc_ids,
        )
        image_eligible_index_set = set(image_eligible_indices)
        # The text-only list the grounder sees: a prose member that gets a page spec under the clause is not text-only
        # in its locator, its parsed block or its fallback.
        page_clause_indices = {
            idx for idx in image_eligible_indices
            if not _has_image_eligible_evidence(multimodal_prompt_chunks[idx], multimodal_source_chunk_payloads)
        }
        text_only_turn = [idx for idx in text_only_indices if idx not in page_clause_indices]
        # G4: a text-only unit is one with no image-eligible member.
        text_only_unit_count = sum(
            1 for unit in grounding_units if not image_eligible_index_set.intersection(unit.indices)
        )
        # P7 (2026-05-21): give the locator-budget the image-eligible chunk
        # count, NOT the total. Otherwise the budget reserves image-token
        # protection for text-only chunks (which won't render any images),
        # starving the locator text and silently dropping `[Text K | text-only]`
        # blocks before the grounder sees them. Invariant 196: the count uses the
        # predicate the evidence summary and the spec builder
        # use, so a source-routed artifact (no image of its own, an image in its
        # source payload) is counted as the image it sends. Invariant 231 (P10): under
        # the page clause a prose member with a page spec reserves before admission.
        image_eligible_chunk_count = len(image_eligible_indices)
        locator_text_budget = _multimodal_locator_text_budget(
            multimodal_answer_mode,
            prompt_chunk_count=len(multimodal_prompt_chunks),
            pages_per_chunk=multimodal_pages_per_chunk,
            prefer_source_chunk_crops=prefer_source_chunk_crops,
            model_max_tokens=vlm_max_tokens,
            base_prompt_tokens=base_grounding_prompt_tokens,
            image_eligible_chunk_count=image_eligible_chunk_count,
        )
        main_locator_budget, text_only_budget, text_only_per_block_tokens = _mixed_locator_token_budgets(
            prompt_chunk_count=len(multimodal_prompt_chunks),
            text_only_count=len(text_only_indices),
            shared_token_budget=locator_text_budget.token_limit,
            include_main_locator=should_build_locator_text,
            prompt_unit_count=len(grounding_units),
            text_only_unit_count=text_only_unit_count,
        )
        text_only_index_set = set(text_only_indices)
        image_locator_chunks = [
            chunk
            for idx, chunk in enumerate(multimodal_prompt_chunks)
            if idx not in text_only_index_set
        ]
        if should_build_locator_text:
            locator_text = _multimodal_locator_text_from_source_chunks(
                multimodal_prompt_chunks,
                source_chunk_payloads,
                query_terms=question_terms,
                max_matches_per_chunk=2 if passage_extraction_query else 1,
                max_tokens=main_locator_budget,
            )
            if not locator_text:
                locator_text = _multimodal_supporting_text(
                    image_locator_chunks or multimodal_prompt_chunks,
                    query_terms=question_terms,
                    max_tokens=main_locator_budget,
                )
            locator_text = locator_text or "[no locator text available]"
        # Fix B (mixed-evidence grounding, 2026-05-19; review fix #1+#2,
        # 2026-05-20): append a text-only locator section when some
        # multimodal_prompt_chunks have no image. These chunks (epub/html/
        # markdown/text) cannot reach Stage 1's image grounding loop because
        # there is no page image; without this section they would only flow
        # into Stage 2 `knowledges` with no identifier discipline and no
        # EvidenceLedger record. The grounder prompt's text-only rules turn
        # each `[Text K | text-only]` block into a text-grounded evidence
        # record so the answer model cites them with the same `[ID:N]`
        # discipline as image-grounded records.
        #
        # Token-budget contract:
        # - `locator_text_budget.token_limit` is the SHARED budget across the
        #   main locator (image-attached) and this text-only section.
        # - Reserve a proportional share for text-only blocks BEFORE building
        #   the main locator. Appending after the image locator spends the
        #   whole budget can silently trim `[Text K]` blocks back out.
        # - If the combined locator is still tight, trim the main locator
        #   first so text-only evidence remains represented.
        text_only_kept_section = ""
        if text_only_indices:
            text_only_locator_section = _text_only_locator_blocks(
                multimodal_prompt_chunks,
                query_terms=question_terms,
                max_tokens_per_block=text_only_per_block_tokens,
                region_anchor=True,
            )
            if text_only_locator_section:
                if text_only_budget is not None:
                    text_only_locator_section = _join_locator_sections_preserving_secondary(
                        "",
                        text_only_locator_section,
                        max_tokens=text_only_budget,
                    )
                main_kept_section, text_only_kept_section = _locator_sections_within_budget(
                    locator_text if locator_text != "[no locator text available]" else "",
                    text_only_locator_section,
                    max_tokens=locator_text_budget.token_limit,
                )
                locator_text = "\n\n------\n\n".join(
                    section for section in (main_kept_section, text_only_kept_section) if section
                )
        grounder_locator_text = _locator_text_for_grounder(locator_text or "[no locator text provided]")
        grounding_prompt = PROMPT_JINJA_ENV.from_string(VISION_MULTIMODAL_GROUNDING_PROMPT).render(
            mode=grounding_mode,
            question=question_text,
            evidence_summary=evidence_summary,
            locator_text=grounder_locator_text,
        )
        grounding_prompt_tokens = num_tokens_from_string(grounding_prompt) if vlm_max_tokens else 0
        locator_text_tokens = num_tokens_from_string(grounder_locator_text) if vlm_max_tokens and grounder_locator_text else 0
        locator_trimmed_by_budget = (
            locator_text_budget.token_limit is not None
            and locator_text_tokens >= locator_text_budget.token_limit
            and locator_text_budget.token_limit > 0
        )
        multimodal_image_budget = _multimodal_image_budget(
            multimodal_answer_mode,
            prompt_chunk_count=len(multimodal_prompt_chunks),
            pages_per_chunk=multimodal_pages_per_chunk,
            prefer_source_chunk_crops=prefer_source_chunk_crops,
            model_max_tokens=vlm_max_tokens,
            text_prompt_tokens=grounding_prompt_tokens,
        )
        # Right-size the per-request image count up front, then discover-and-retry
        # if a provider still rejects it. Providers reached via OpenRouter cap
        # images per request (DeepInfra 30, Venice 10, ...); sending the full
        # budget (~108 on catalog turns) 400s and loses ALL evidence. The limit
        # is read from the parametric "X > N" error, cached as the MIN across
        # providers for this model, and reused to size later turns. See audit
        # 2026-06-17 (d). Slice 2 will batch to preserve evidence beyond the cap.
        model_image_key = (getattr(multimodal_mdl, "model_config", {}) or {}).get("llm_name", "") if multimodal_mdl else ""
        attempt_max_images = multimodal_image_budget.final_limit
        # Step 1 of the region-budget fix (2026-06-20): the Slice-2a "quality knee"
        # (min with vision_grounding_topk) is REMOVED here. It clamped Stage-1
        # grounding to the per-dialog retrieval knob (~11-12 images) even when
        # ~120 relevant page images were available and the provider accepts ~30,
        # starving the answer of evidence (formula pages + epub text dropped). The
        # "8-15 attention knee" did not hold empirically for this grounder
        # (qwen3-vl-235b grounded 28-60 images with GOOD answers). Stage-1 is now
        # bounded only by the provider's per-request cap (Slice 1, learned). The
        # vision_grounding_topk setting reverts to its retrieval-stage-only role
        # (_ground_page_candidates). Step 2 will count regions + batch to the
        # provider cap for breadth beyond one call. See audit 2026-06-20.
        request_image_limit = _grounding_image_limit_for(model_image_key)
        # Size the per-request grounding call by the provider IMAGE-COUNT cap (Venice 10,
        # DeepInfra 30 — routing-dependent, NOT derivable from max_tokens). Until the real
        # min is learned, use the smallest known provider cap so the first call never
        # floods (a 100+-image request 400s, wastes a round-trip, and forces a thin
        # single-call answer). request_image_limit (None until learned) still drives the
        # single-call shrink-retry discovery below; this only sizes the call.
        effective_image_cap = request_image_limit if request_image_limit is not None else _GROUNDING_COLD_START_IMAGE_CAP
        attempt_max_images = min(attempt_max_images, effective_image_cap)
        multimodal_images = []
        multimodal_prompt_image_specs = []
        multimodal_images_count = 0
        # Region-budget map-reduce grounding (2026-06-20 step 2). `vision_grounding_topk`
        # counts REGIONS (candidate units), not images: ground the top-K reranked
        # regions across sequential provider-cap-sized batches (Option B — each batch
        # uses LOCAL slots 1..k, indexed on its OWN specs → already-global [Evidence I],
        # merged). per_call_budget = the provider image-count cap (NOT a knee), sized to
        # the smallest known cap until learned so even cold-start batches instead of
        # flooding. Batching fires for ALL modes once the top-K regions need more than one
        # call; the number of batches is bounded by the answer model's TOKEN budget
        # (token-aware stop below), not a magic call count. Only focused queries (top-K
        # regions fit one call) take the single-call loop. See audit 2026-06-20 / invariant 20.
        pre_indexed_evidence: str | None = None
        per_call_budget = max(1, attempt_max_images)
        region_budget = resolve_region_budget(dialog.llm_setting)
        if vision_grounding_budget_mode(dialog.llm_setting) == "relevance":
            fixed_budget = region_budget
            region_budget = relevance_sized_region_budget(
                multimodal_prompt_chunks,
                ceiling=fixed_budget,
                min_relative=vision_rerank_min_relative(dialog.llm_setting),
                units=grounding_units,
            )
            logging.info(
                "Grounding region budget mode=relevance: %d of ceiling %d (min_relative=%.2f)",
                region_budget,
                fixed_budget,
                vision_rerank_min_relative(dialog.llm_setting),
            )
        # Slice 3 settings: cap candidates per grounding batch (0 = pack by provider image
        # cap) and run batches with bounded concurrency (1 = sequential).
        regions_per_batch = _normalize_int(dialog.llm_setting.get("vision_grounding_regions_per_batch")) or 0
        grounding_parallel = max(1, _normalize_int(dialog.llm_setting.get("vision_grounding_parallel_batches")) or 1)
        crop_multiplier = 2 if prefer_source_chunk_crops else 1
        est_region_images = min(
            multimodal_image_budget.final_limit,
            max(per_call_budget, region_budget * _MULTIMODAL_MAX_PAGES_PER_CHUNK * crop_multiplier),
        )
        # Batch whenever the top-K regions need more than one provider-capped call —
        # including cold start, now that per_call_budget is always sized to a safe cap.
        # Extraction mode is excluded: it asks the VLM for raw passage text (no
        # `[Region N | ...]` headers, see grounding prompt rules 9/43), which the batch
        # parser (_parse_grounded_regions) cannot read — a batched extraction would parse
        # empty and fall back to *retrieved* chunk text instead of the VLM's
        # *transcription*. The single-call path below grounds extraction natively via
        # _clean_multimodal_grounded_text.
        grounding_batched = (
            bool(multimodal_mdl)
            and est_region_images > per_call_budget
            and multimodal_answer_mode != "extraction"
        )
        logging.info(
            "Grounding route: batched=%s mode=%s region_budget=%d per_call=%d regions_per_batch=%d parallel=%d est_region_images=%d request_image_limit=%s final_limit=%d",
            grounding_batched,
            multimodal_answer_mode,
            region_budget,
            per_call_budget,
            regions_per_batch,
            grounding_parallel,
            est_region_images,
            request_image_limit,
            multimodal_image_budget.final_limit,
        )
        if trace_enabled():
            trace_record(
                "route",
                route=(
                    "R1" if grounding_batched
                    else "R0" if not multimodal_mdl
                    else "R2X" if multimodal_answer_mode == "extraction" else "R2"
                ),
                text_only_indices=list(text_only_indices),
                image_eligible_chunk_count=image_eligible_chunk_count,
            )
        # Invariant 231 (B2b-2a, W0): what the fragmented route plans with. Every member's stored text is planned
        # (RFC F1), in every mode; the unit locator's rendered token count is the cost, the shared locator budget the
        # bound (None = unbounded).
        unit_of = {idx: unit.id for unit in grounding_units for idx in unit.indices}
        manifest_of = {str(manifest.get("id")): manifest for manifest in section_manifests}
        unit_meta = {}
        for unit in grounding_units:
            manifest = manifest_of.get(unit.id) if unit.is_group else None
            unit_pages = dict.fromkeys(  # reading order, as the Stage-2 unit header
                page for idx in unit.indices if (page := _chunk_page_num(multimodal_prompt_chunks[idx])) is not None
            )
            unit_meta[unit.id] = {
                "title": (manifest or {}).get("title"),
                "number": (manifest or {}).get("number"),
                "pages": list(unit_pages),
            }
        member_page = {idx: _chunk_page_num(chunk) for idx, chunk in enumerate(multimodal_prompt_chunks)}
        member_text = {idx: member_stored_text(chunk) for idx, chunk in enumerate(multimodal_prompt_chunks)}
        text_only_turn_set = set(text_only_turn)
        locator_cost = unit_locator_cost(
            unit_of=unit_of, meta=unit_meta, member_page=member_page, text_only=text_only_turn_set,
        )
        locator_budget = math.inf if locator_text_budget.token_limit is None else locator_text_budget.token_limit
        evidence_token_budget = 0
        # Invariant 231 (B2b-2a, O-c): True iff grounding submitted an image, FRAG(R1) through AGG or the single call
        # with images loaded. FRAG(R1) releases each fragment's images after its call, so `multimodal_images` stays [].
        grounding_delivered = False
        grounding_history = [
            {
                "role": "user",
                "content": "Extract the relevant visible evidence from the provided images. Do not answer yet.",
            }
        ]
        text_only_grounding_history = [
            {
                "role": "user",
                "content": "Extract the relevant evidence from the text-only locator blocks. Do not answer yet.",
            }
        ]
        # Grounding is an extraction task — force temperature 0 for
        # determinism regardless of any dialog temperature (which is meant for
        # the creative final-answer step). multimodal_gen_conf only
        # setdefaults temperature, so a dialog that explicitly sets one would
        # otherwise make grounding non-deterministic. The final-answer config
        # is intentionally left respecting the dialog temperature.
        grounding_gen_conf = _without_answer_penalties(_bound_grounding_gen_conf(
            {**multimodal_gen_conf, "temperature": 0.0},
            max_completion_tokens=vision_grounding_max_completion_tokens(dialog.llm_setting),
        ))
        grounding_timeout_seconds = vision_grounding_request_timeout_seconds(dialog.llm_setting)

        def _unit_locator_of(fragment, plan) -> str:
            """A call's locator: the rendered unit locator of the text it carries, the stored text as stored: never
            `_locator_text_for_grounder`, whose rewrite would alter a member body (invariant 231, B2b-2a/B2b-2b)."""
            return render_unit_locator(
                fragment_text_items(fragment.text, plan),
                unit_of=unit_of,
                meta=unit_meta,
                member_page=member_page,
                text_only=text_only_turn_set,
            )

        def _grounding_prompt_of(specs, locator, *, text_only_call: bool = False) -> str:
            return PROMPT_JINJA_ENV.from_string(VISION_MULTIMODAL_GROUNDING_PROMPT).render(
                mode=grounding_mode,
                question=question_text,
                evidence_summary=_multimodal_evidence_summary(
                    multimodal_prompt_chunks,
                    source_chunk_payloads=multimodal_source_chunk_payloads,
                    image_specs=specs,
                ),
                locator_text=locator or "[no locator text provided]",
                text_only_call=text_only_call,
                unit_locator=True,
            )

        def _grounder_outcome(raw, carried, *, extraction_locator: str | None = None) -> CallOutcome:
            """Status of one grounder reply (C9), one mapping for W2 and the single call (X3): a timeout, an image-count
            error ("X > N", its cap disclosed), any other error; else the parse: the region blocks of the carried
            members (valid regions = the carried set, G21b reassignment inside it), or an extraction call's cleaned
            transcription against the locator it was sent."""
            errored = bool(raw and raw.lstrip().startswith("**ERROR**"))
            if errored and raw.lstrip().startswith(GROUNDING_TIMEOUT_ERROR_PREFIX):
                return CallOutcome(status=FRAGMENT_TIMEOUT)
            if errored:
                image_limit = _parse_grounding_image_limit(raw)
                if image_limit is not None:
                    return CallOutcome(status=FRAGMENT_IMAGE_LIMIT, image_limit=image_limit)
                return CallOutcome(status=FRAGMENT_ERROR)
            if extraction_locator is not None:
                text = _clean_multimodal_grounded_text(raw, locator_text=extraction_locator)
                return CallOutcome(status=FRAGMENT_OK, text=text) if text else CallOutcome(status=FRAGMENT_PARSE_EMPTY)
            indexed = _parse_grounded_regions(
                raw, set(carried), multimodal_prompt_chunks, targets=carried, text_only=text_only_turn,
            )
            blocks = {m: block for m, block in split_indexed_blocks(indexed).items() if m in carried and block}
            return CallOutcome(status=FRAGMENT_OK, blocks=blocks) if blocks else CallOutcome(status=FRAGMENT_PARSE_EMPTY)

        def _fragment_caller(route_label: str, plan, admitted: list[dict]):
            """W2 for FRAG(R1 | R2 | R2REDO): one fragment's grounder call, an image fragment (its loaded images) or a
            text fragment (none). It may cite its carried members only."""
            async def _ground_fragment(fragment, uris_b: list[str]) -> CallOutcome:
                text_only_call = not uris_b
                carried = fragment.carried_members()
                specs_b = [admitted[s] for s, _ in fragment.specs if s not in fragment.failed_specs] if uris_b else []
                grounding_prompt_b = _grounding_prompt_of(
                    specs_b, _unit_locator_of(fragment, plan), text_only_call=text_only_call,
                )
                # Slice 2: retry a transient grounder error (provider hiccup / 429) so the
                # batch's reranker-approved evidence isn't lost to it. An image-count error
                # ("X > N") can't recover by re-sending the same batch — record + stop. A
                # timeout is not retried: its wait already spans the client's own retries.
                raw_b = None
                for _b_attempt in range(_GROUNDING_BATCH_RETRY_ATTEMPTS):
                    with call_kind("grounder.text_only" if text_only_call else "grounder.image_batch", attempt=_b_attempt):
                        raw_b = await _async_multimodal_chat(
                            multimodal_mdl,
                            grounding_prompt_b,
                            text_only_grounding_history if text_only_call else grounding_history,
                            grounding_gen_conf,
                            uris_b,
                            llm_type=llm_type,
                            timeout_seconds=grounding_timeout_seconds,
                        )
                    if not (raw_b and raw_b.lstrip().startswith("**ERROR**")):
                        break
                    if raw_b.lstrip().startswith(GROUNDING_TIMEOUT_ERROR_PREFIX):
                        break
                    discovered = _parse_grounding_image_limit(raw_b)
                    if discovered is not None:
                        _record_grounding_image_limit(model_image_key, discovered)
                        break
                    if _b_attempt + 1 < _GROUNDING_BATCH_RETRY_ATTEMPTS:
                        logging.warning("Grounding fragment %s transient error; retry %d/%d", fragment.fid, _b_attempt + 1, _GROUNDING_BATCH_RETRY_ATTEMPTS)
                        await asyncio.sleep(1.0 * (_b_attempt + 1))
                # Status (C9): a timeout is not retried; an image-count error ("X > N") is recorded and re-cut at
                # the learned cap in wave 2; any other error after the retries takes the fallback.
                outcome = _grounder_outcome(raw_b, carried)
                if trace_enabled():
                    trace_record(
                        "grounder.call", route=route_label, call_i=fragment.fid,
                        kind="grounder.text_only" if text_only_call else "grounder.image_batch",
                        attempts=_b_attempt + 1, regions=sorted(carried), spec_keys=_trace_spec_keys(specs_b),
                        images=len(uris_b), status=outcome.status,
                    )
                return outcome
            return _ground_fragment

        def _aggregated_evidence(plan, record, outcomes) -> tuple[str, int]:
            """W5 (STAGE2 / R3 of FRAG and of the single call): every grounded block of the members each OK call
            carried, plus the stored-text fallback of every planned-but-ungrounded or never-planned run
            (`DeliveryRecord.fallback`, the one owner of fallback), in one merge that feeds Stage 2 and the persisted
            used_excerpts alike. Answer-window overflow is handled later by partition_evidence_windows."""
            parts: list[str] = []
            for fragment in plan.fragments:
                outcome = outcomes.get(fragment.fid)
                if fragment.status != FRAGMENT_OK or outcome is None:
                    continue
                carried = fragment.carried_members()
                part = "\n\n".join(outcome.blocks[m] for m in sorted(outcome.blocks) if m in carried)
                if part:
                    parts.append(part)
            fallback_blocks = fallback_run_blocks(
                [(m, run) for _unit_id, m, run in record.fallback()],
                multimodal_prompt_chunks,
                member_text=plan.member_text,
                spans=plan.spans,
                text_only=text_only_turn,
            )
            # Keyed, never re-parsed: a stored body may quote a header literal (RC-127).
            return _merge_grounded_parts(parts, fallback_blocks)

        def _frag_exit(plan, record, outcomes, admitted: list[dict]) -> tuple[list[dict], str, str | None]:
            """W4 for FRAG(R1 | R2 | R2REDO) exiting STAGE2 / R3: the submitted specs in admitted order, the merged
            evidence and the pre-indexed evidence (STAGE2 only; R3 takes the condensed path, G28). Each fragment's
            images were released after its call, so `multimodal_images` stays [] (O-c)."""
            submitted = sorted({s for unit in record.units.values() for s in unit.submitted_specs})
            specs = [admitted[s] for s in submitted]
            merged, duplicate_blocks = _aggregated_evidence(plan, record, outcomes)
            logging.info(
                "Grounding map-reduce: mode=%s region_budget=%d images=%d per_call=%d fragments=%d grounded_fragments=%d fallback_runs=%d duplicate_blocks=%d evidence_token_budget=%d exit=%s",
                multimodal_answer_mode,
                region_budget,
                len(specs),
                per_call_budget,
                len(plan.fragments),
                sum(1 for f in plan.fragments if f.status == FRAGMENT_OK),
                len(record.fallback()),
                duplicate_blocks,
                evidence_token_budget,
                record.exit,
            )
            return specs, merged, (merged if record.exit == "STAGE2" else None)

        def _log_delivery(record, not_admitted, not_sent=(), partial=None, specs=(), admitted=()) -> None:
            # Surface every unit's delivery structurally; never fabricate citations for ungrounded evidence.
            # Invariant 231 (S-C C2f): every route's record passes here; the one that exits to an answer (an R2REDO
            # turn: the redo's) is kept past grounding for the §8 note. R4 answers from the text path's note.
            nonlocal turn_delivery, turn_not_admitted, turn_not_sent, turn_partial, turn_member_images
            if record.exit in ("STAGE2", "R3", "R2x", "R2y"):
                turn_delivery, turn_not_admitted, turn_not_sent = record, list(not_admitted), tuple(not_sent)
                turn_partial = partial
                turn_member_images = member_image_states(record, specs, admitted)
            logging.info("Evidence trace [groups]: %s", {
                "route": record.route,
                "exit": record.exit,
                "gate_fired": record.gate_fired,
                "states": list(record.states),
                "fragments": [list(f) for f in record.fragments],
                "units_not_admitted": list(not_admitted),
                "not_sent": list(not_sent),
                "units": {
                    unit_id: {
                        "fallback_runs": {
                            m: [list(run) for run in sorted(md.fallback_runs + md.unplanned_runs)]
                            for m, md in unit.members.items() if md.fallback_runs or md.unplanned_runs
                        },
                        "images_not_admitted": [list(item) for item in unit.images_not_admitted],
                    }
                    for unit_id, unit in record.units.items()
                },
                "input_delivery_failures": [list(item) for item in record.input_delivery_failures],
            })

        grounding_redo = False
        if grounding_batched:
          # Invariant 231 (B2b-2a, W3): R1 = FRAG(R1), entered before its preparation, so an exception in the
          # preparation or the engine takes today's single-call redo (`RouteMachine.fail`).
          grounding_route = RouteMachine()
          grounding_route.enter("FRAG(R1)")
          grounding_record = None
          grounding_outcomes: dict = {}
          not_admitted_units: list[str] = []
          try:
            # Token-aware stop: derive the answer model's evidence budget so a large
            # region set can't re-trigger Stage-2 context overflow ("no answer"). No
            # magic ceiling — the answer model's real context is the bound.
            grounded_answer_mdl = _resolve_answer_model(chat_mdl)
            grounded_answer_ctx = int(
                (getattr(grounded_answer_mdl, "model_config", {}) or {}).get("max_tokens", 0)
                or getattr(grounded_answer_mdl, "max_length", 0)
                or max_tokens
            )
            grounding_output_reserve = int(multimodal_gen_conf.get("max_tokens", 0) or 0)
            # The merged evidence is inserted into the ANSWER template
            # (VISION_GROUNDED_ANSWER_PROMPT), not the grounding template — so the
            # token-aware stop must subtract the ANSWER prompt's own overhead. Subtracting
            # the grounding prompt's overhead (a different template) bounds the budget
            # against the wrong context and can still overfill Stage-2. Render the answer
            # template with empty evidence/domain to measure its evidence-independent base.
            # Invariant 231 (S-C C2g): the note is the delivery note, known only after grounding; its worst case.
            base_answer_prompt = PROMPT_JINJA_ENV.from_string(VISION_GROUNDED_ANSWER_PROMPT).render(
                mode=multimodal_answer_mode,
                question=pre_translation_question or question_text,
                grounded_evidence="",
                domain_context="",
                claim_anchor_mode=structured_citation_attribution,
                section_note=reserved_delivery_note.strip(),
                citations_off=not citations_requested,
            )
            base_answer_prompt_tokens = num_tokens_from_string(base_answer_prompt)
            evidence_token_budget = max(1, grounded_answer_ctx - grounding_output_reserve - base_answer_prompt_tokens)
            # W1: the complete enumeration on metadata (no image is loaded before admission, P8), then admission by
            # unit, then the fragments (every unit's member text planned, F1) and the packs of `regions_per_batch`.
            all_specs = enumerate_unit_specs(
                multimodal_prompt_chunks,
                units=grounding_units,
                page_clause=page_clause,
                payloads=multimodal_source_chunk_payloads,
                page_image_doc_ids=page_image_doc_ids,
                page_frames=multimodal_page_frames,
                query_terms=question_terms,
                prefer_source_chunk_crops=prefer_source_chunk_crops,
            )
            admitted_specs, _admitted_units, not_admitted_units = admit_units(
                all_specs, grounding_units, region_budget=region_budget,
            )
            grounding_plan = cut_fragments(
                grounding_units,
                admitted_specs,
                per_call_budget,
                locator_budget,
                member_text=member_text,
                locator_cost=locator_cost,
                origin="R1",
            )
            pack_fragments(grounding_plan, regions_per_batch=regions_per_batch, per_call_budget=per_call_budget)
            if trace_enabled():
                trace_record("grounder.enumerated", route="R1", spec_keys=_trace_spec_keys(all_specs))
                trace_record("grounder.selected", route="R1", spec_keys=_trace_spec_keys(admitted_specs))
                trace_record("grounder.partition", route="R1", fragments=[
                    {"fid": f.fid, "units": list(f.unit_ids),
                     "spec_keys": _trace_spec_keys([admitted_specs[s] for s, _ in f.specs])}
                    for f in grounding_plan.fragments
                ])

            # Slice 3: the wave runner holds `vision_grounding_parallel_batches` slots; text fragments wait for an
            # image fragment's first loaded image (no text call beside zero image calls).
            grounding_record, grounding_outcomes = await run_frag(
                grounding_route,
                "R1",
                grounding_plan,
                call=_fragment_caller("R1", grounding_plan, admitted_specs),
                load=lambda fragment: _load_fragment(fragment, admitted_specs),
                parallel=grounding_parallel,
                entered=True,
            )
          except RouteError:
            raise  # a route wiring bug, never a redo
          except Exception:
            logging.exception("Batched grounding failed; falling back to single-call grounding")
            grounding_route.fail("batched_exception")
            trace_record("route", route="R2REDO", reason="batched_exception")
            grounding_record = None
          # W4/W5: STAGE2 (and R3, its evidence empty) take the aggregated evidence; R2REDO takes today's single call.
          if grounding_record is not None and grounding_record.exit in ("STAGE2", "R3"):
            multimodal_prompt_image_specs, grounded_visual_evidence, pre_indexed_evidence = _frag_exit(
                grounding_plan, grounding_record, grounding_outcomes, admitted_specs,
            )
            multimodal_images_count = len(multimodal_prompt_image_specs)
            grounding_delivered = True
          if grounding_record is not None:
            _log_delivery(grounding_record, not_admitted_units, specs=all_specs, admitted=admitted_specs)
          if grounding_record is None or grounding_record.exit == "R2REDO":
            if grounding_record is not None:
                # The gate fired (no image call produced a block or carried stored text) or no image loaded: never
                # leave the turn empty; the proven single-call path redoes everything (it re-discovers the cap on
                # 400). Text-fragment results are discarded with it.
                redo_reason = "no_images" if "NO_IMAGES" in grounding_record.states else "no_image_batch_evidence"
                logging.warning("Batched grounding produced no evidence; falling back to single-call grounding")
                trace_record("route", route="R2REDO", reason=redo_reason)
            grounding_batched = False
            grounding_redo = True
            pre_indexed_evidence = None
            grounded_visual_evidence = ""
            grounding_delivered = False
            multimodal_prompt_image_specs = []
            multimodal_images_count = 0
        # Invariant 231 (B2b-2b, plan §4.4e): the single-call routes R2 / R2REDO / R2X. R0 (no grounder model) never
        # enumerates, loads or calls (X1, O-i). Each attempt admits images by unit at the attempt cap (G10b) and plans
        # ONE fragment carrying every unit's text (X0); a limit error re-admits at the learned cap (unit boundaries
        # move), at most `_GROUNDING_IMAGE_LIMIT_MAX_ATTEMPTS` attempts. Text over the locator budget enters
        # FRAG(R2 | R2REDO) (R8); R2X sends the units that fit and records the rest `unit:not_sent` (X6).
        single_call_routes = not grounding_batched and bool(multimodal_mdl)
        for _grounding_attempt in range(_GROUNDING_IMAGE_LIMIT_MAX_ATTEMPTS if single_call_routes else 0):
            if _grounding_attempt == 0:
                single_origin = "R2REDO" if grounding_redo else ("R2X" if multimodal_answer_mode == "extraction" else "R2")
                single_route = grounding_route if grounding_redo else RouteMachine()
                if not grounding_redo:
                    single_route.enter(single_origin)
                # O-j: R2REDO enumerates again (metadata, deterministic; R1 may have failed inside its enumeration).
                single_specs = enumerate_unit_specs(
                    multimodal_prompt_chunks,
                    units=grounding_units,
                    page_clause=page_clause,
                    payloads=multimodal_source_chunk_payloads,
                    page_image_doc_ids=page_image_doc_ids,
                    page_frames=multimodal_page_frames,
                    query_terms=question_terms,
                    prefer_source_chunk_crops=prefer_source_chunk_crops,
                )
            single_admitted, single_partial_unit, single_not_admitted = admit_units_single_call(
                single_specs, grounding_units, max_images=attempt_max_images,
            )
            single_plan = single_fragment(
                grounding_units, single_admitted, member_text=member_text, locator_budget=locator_budget,
                locator_cost=locator_cost, origin=single_origin,
            )
            if single_origin == "R2X":
                # X6 (D1(b), O-h): whole units in rank order; at the first that does not fit it and every later unit
                # are not sent (R2X never enters FRAG).
                single_plan = single_fragment(
                    grounding_units, single_admitted, member_text=member_text, locator_budget=locator_budget,
                    locator_cost=locator_cost, origin=single_origin, units_sent=units_within_budget(single_plan),
                )
            elif not single_fits(single_plan):
                # X5 (R8): the text is never trimmed (G9): FRAG(R2 | R2REDO), gate off; its fragments release their
                # images after their calls (W4), so `multimodal_images` stays [].
                frag_plan = cut_fragments(
                    grounding_units, single_admitted, per_call_budget, locator_budget,
                    member_text=member_text, locator_cost=locator_cost, origin=single_origin,
                )
                pack_fragments(frag_plan, regions_per_batch=regions_per_batch, per_call_budget=per_call_budget)
                frag_record, frag_outcomes = await run_frag(
                    single_route,
                    single_origin,
                    frag_plan,
                    call=_fragment_caller(single_origin, frag_plan, single_admitted),
                    load=lambda fragment: _load_fragment(fragment, single_admitted),
                    parallel=grounding_parallel,
                )
                if frag_record.exit in ("STAGE2", "R3"):
                    multimodal_prompt_image_specs, grounded_visual_evidence, pre_indexed_evidence = _frag_exit(
                        frag_plan, frag_record, frag_outcomes, single_admitted,
                    )
                    multimodal_images_count = len(multimodal_prompt_image_specs)
                    grounding_delivered = True
                _log_delivery(frag_record, single_not_admitted, partial=single_partial_unit,
                              specs=single_specs, admitted=single_admitted)
                break
            single_call = single_plan.fragments[0]
            # X2 (O-l): the one loader, §2.5 order; the URIs are strings and outlive the call (R2x Stage 2 reads them).
            loaded = await _load_fragment(single_call, single_admitted)
            single_call.failed_specs = tuple(loaded.failed)
            if not loaded.uris:
                # Zero loaded (or none admitted): NO_IMAGES → R4, no call, no fallback.
                single_call.status = FRAGMENT_NO_IMAGES
                multimodal_images_count = 0  # a re-admission after a limit error may load nothing
                single_route.enter("NO_IMAGES")
                single_record = aggregate(single_plan.fragments, {}, plan=single_plan, gate_armed=False,
                                          route=single_origin)
                single_route.enter(single_record.exit)
                single_record.states = tuple(single_route.states)
                _log_delivery(single_record, single_not_admitted, single_plan.not_sent, partial=single_partial_unit,
                          specs=single_specs, admitted=single_admitted)
                trace_record("route", route="NO_IMAGES", attempt=_grounding_attempt)
                break
            multimodal_images = list(loaded.uris)
            loaded_specs = [single_admitted[s] for s in loaded.specs]
            # X3: the locator is the rendered unit locator of every unit's stored text (G10b; R2X: the units that fit).
            single_call_locator = _unit_locator_of(single_call, single_plan)
            grounding_prompt = _grounding_prompt_of(loaded_specs, single_call_locator)
            grounding_prompt_tokens = num_tokens_from_string(grounding_prompt) if vlm_max_tokens else 0
            logging.info(
                "Multimodal final answer gate: enabled=%s mode=%s prompt_images=%d attempt_max_images=%d prompt_chunks=%d prefer_source_chunk_crops=%s mode_cap=%d budget_cap=%s final_limit=%d trimmed_by_budget=%s vlm_max_tokens=%d base_grounding_prompt_tokens=%d grounding_prompt_tokens=%d locator_tokens=%d locator_token_budget=%s locator_trimmed_by_budget=%s protected_image_slots=%d model=%s@%s transport=%s",
                _multimodal_final_answer_enabled(dialog),
                multimodal_answer_mode,
                len(multimodal_images),
                attempt_max_images,
                multimodal_image_budget.prompt_chunk_count,
                prefer_source_chunk_crops,
                multimodal_image_budget.mode_cap,
                multimodal_image_budget.budget_cap,
                multimodal_image_budget.final_limit,
                multimodal_image_budget.trimmed_by_budget,
                vlm_max_tokens,
                base_grounding_prompt_tokens,
                grounding_prompt_tokens,
                locator_text_tokens,
                locator_text_budget.token_limit,
                locator_trimmed_by_budget,
                locator_text_budget.protected_image_slots,
                (getattr(multimodal_mdl, "model_config", {}) or {}).get("llm_name", ""),
                (getattr(multimodal_mdl, "model_config", {}) or {}).get("llm_factory", ""),
                "chat-messages" if multimodal_mdl and _multimodal_model_uses_chat_messages(multimodal_mdl, llm_type=llm_type) else "images-kwarg",
            )
            multimodal_images_count = len(multimodal_images)
            # A timeout is no image-limit error: it takes the stored-text fallback below (C9/C11).
            single_call_kind = "grounder.extraction" if single_origin == "R2X" else "grounder.single"
            with call_kind(single_call_kind, attempt=_grounding_attempt):
                raw_grounded = await _async_multimodal_chat(
                    multimodal_mdl,
                    grounding_prompt,
                    grounding_history,
                    grounding_gen_conf,
                    multimodal_images,
                    llm_type=llm_type,
                    timeout_seconds=grounding_timeout_seconds,
                )
            # O-g: valid regions = the carried members (every admitted unit's members and every text member, G20/G21).
            single_outcome = _grounder_outcome(
                raw_grounded,
                single_call.carried_members(),
                extraction_locator=single_call_locator if single_origin == "R2X" else None,
            )
            if single_outcome.status == FRAGMENT_IMAGE_LIMIT:
                discovered_limit = single_outcome.image_limit
                if discovered_limit < multimodal_images_count:
                    _record_grounding_image_limit(model_image_key, discovered_limit)
                if discovered_limit < multimodal_images_count and _grounding_attempt + 1 < _GROUNDING_IMAGE_LIMIT_MAX_ATTEMPTS:
                    if trace_enabled():  # every attempt is a call record (Commit I), the rejected ones too
                        trace_record(
                            "grounder.call", route=single_origin, call_i=single_call.fid,
                            kind=single_call_kind, attempts=_grounding_attempt + 1,
                            regions=sorted(single_call.carried_members()), spec_keys=_trace_spec_keys(loaded_specs),
                            images=len(multimodal_images), status=single_outcome.status,
                        )
                    logging.warning(
                        "Grounder rejected %d images (provider per-request cap %d); re-admitting by unit and retrying",
                        multimodal_images_count,
                        discovered_limit,
                    )
                    attempt_max_images = discovered_limit
                    multimodal_images = []
                    continue
                # The single call has no wave 2: a limit error it cannot retry is an error (X3).
                single_outcome = CallOutcome(status=FRAGMENT_ERROR)
            single_call.status = single_outcome.status
            single_outcomes = {single_call.fid: single_outcome}
            if trace_enabled():
                trace_record(
                    "grounder.call", route=single_origin, call_i=single_call.fid,
                    kind=single_call_kind, attempts=_grounding_attempt + 1,
                    regions=sorted(single_call.carried_members()), spec_keys=_trace_spec_keys(loaded_specs),
                    images=len(multimodal_images), status=single_outcome.status,
                )
            # X4: AGG with the gate off (R2X decides R2x / R2y from the transcription, no AGG state).
            if single_origin != "R2X":
                single_route.enter("AGG")
            single_record = aggregate(single_plan.fragments, single_outcomes, plan=single_plan, gate_armed=False,
                                      route=single_origin)
            single_route.enter(single_record.exit)
            single_record.states = tuple(single_route.states)
            submitted = sorted({s for unit in single_record.units.values() for s in unit.submitted_specs})
            multimodal_prompt_image_specs = [single_admitted[s] for s in submitted]
            grounding_delivered = True
            if single_origin == "R2X":
                grounded_visual_evidence = single_outcome.text if single_record.exit == "R2x" else ""
            elif single_record.exit == "STAGE2":
                grounded_visual_evidence, _duplicate_blocks = _aggregated_evidence(
                    single_plan, single_record, single_outcomes,
                )
                pre_indexed_evidence = grounded_visual_evidence
            else:  # R3: no grounded block and no stored text → the condensed path (G28)
                grounded_visual_evidence = ""
                pre_indexed_evidence = None
            _log_delivery(single_record, single_not_admitted, single_plan.not_sent, partial=single_partial_unit,
                          specs=single_specs, admitted=single_admitted)
            break
        if multimodal_mdl and grounding_delivered:
            if not grounded_visual_evidence:
                condensed_fallback_prompt = None
                condensed_kept_status: dict[int, str] = {}  # chunk index → what the fallback prompt kept (inv-158 trace)
                if multimodal_answer_mode != "extraction" and locator_text:
                    # Re-index the SAME grounder-distilled excerpts as
                    # `ID: <chunk index>` blocks so the answer model cites [ID:N]
                    # against multimodal_prompt_chunks. Feeding the raw locator_text
                    # ([Page M | locator]/[Text K | text-only] headers) instead made
                    # the model echo those bare locators, which leak to the user as
                    # unresolved [Page N]/[Text K] placeholders. The chunk index is
                    # unique where page numbers repeat across chunks.
                    citeable_sections = [
                        _multimodal_locator_text_from_source_chunks(
                            multimodal_prompt_chunks,
                            source_chunk_payloads,
                            query_terms=question_terms,
                            max_tokens=None,
                            cite_by_chunk_index=True,
                        ),
                        _text_only_locator_blocks(
                            multimodal_prompt_chunks,
                            query_terms=question_terms,
                            max_tokens_per_block=None,
                            cite_by_chunk_index=True,
                        ),
                    ]
                    citeable_knowledge = "\n\n------\n\n".join(s for s in citeable_sections if s)
                    if citeable_knowledge:
                        condensed_limit = derive_prompt_budget(
                            max_tokens,
                            0,
                            output_reserve=output_reserve,
                            observed_ratio=observed_prompt_ratio(model_key),
                        )
                        # S-C C2f'/C2g: R3's prompt carries the delivery note, rendered after packing; packing
                        # measures the worst case so the rendered note always fits.
                        reserved_style_suffix = style_suffix_without_note + reserved_delivery_note

                        def _fallback_cost(kept: list[str], body: str) -> int:
                            fallback_kwargs = dict(kwargs)
                            fallback_kwargs["knowledge"] = KNOWLEDGE_SEPARATOR + KNOWLEDGE_SEPARATOR.join(kept + [body])
                            try:
                                condensed_system_prompt = prompt_config["system"].format(**fallback_kwargs) + reserved_style_suffix + attachments_
                            except Exception:
                                condensed_system_prompt = (prompt_config.get("system") or "") + reserved_style_suffix + attachments_
                            candidate_prompt = _sanitize_system_prompt(condensed_system_prompt, prompt_config) + prompt4citation
                            return prompt_payload_tokens(
                                candidate_prompt,
                                text_answer_history,
                                len(image_attachments or []),
                                tool_schema_tokens,
                            )

                        # invariant 231 (G28): packed by unit — a section group whole or packing stops (D1(b));
                        # singletons keep today's whole-else-leading-sentences rule
                        kept_fallback, condensed_kept_status = pack_condensed_blocks(
                            [block for block in citeable_knowledge.split(KNOWLEDGE_SEPARATOR) if block.strip()],
                            build_evidence_units(multimodal_prompt_chunks, section_manifests),
                            limit=condensed_limit,
                            cost=_fallback_cost,
                            trim=lambda kept, body: longest_prefix_under_budget(
                                body, condensed_limit, lambda b: _fallback_cost(kept, b)),
                        )
                        if kept_fallback:
                            fallback_kwargs = dict(kwargs)
                            fallback_kwargs["knowledge"] = KNOWLEDGE_SEPARATOR + KNOWLEDGE_SEPARATOR.join(kept_fallback)
                            condensed_note = section_note
                            if turn_delivery is not None:
                                condensed_items = delivery_unit_items(
                                    turn_delivery, grounding_units, multimodal_prompt_chunks, section_manifests,
                                    not_admitted=turn_not_admitted, not_sent=turn_not_sent, partial=turn_partial,
                                    member_images=turn_member_images,
                                    kept_status=condensed_kept_status,
                                )
                                condensed_note = render_delivery_note(
                                    unresolved_reference_items(section_resolutions, delivery_completeness(
                                        section_manifests, grounding_units, condensed_items)),
                                    condensed_items,
                                )
                            condensed_system_prompt = prompt_config["system"].format(**fallback_kwargs) + style_suffix_without_note + condensed_note + attachments_
                            condensed_fallback_prompt = _sanitize_system_prompt(condensed_system_prompt, prompt_config) + prompt4citation
                direct_final_answer = _multimodal_grounding_failure_answer(multimodal_answer_mode)
                if direct_final_answer is None:
                    multimodal_final_answer_active = False
                    if condensed_fallback_prompt:
                        prompt_chunks = multimodal_prompt_chunks
                        final_answer_prompt = condensed_fallback_prompt
                        final_evidence_source = "condensed_fallback"
                        answer_kept_status = condensed_kept_status
                    else:
                        final_answer_prompt = text_answer_prompt
                        final_evidence_source = "text"
                    final_answer_history = text_answer_history
                    final_answer_images = text_answer_images
                    final_answer_mdl = text_answer_mdl
                    final_gen_conf = text_answer_gen_conf
                    logging.info(
                        "Multimodal grounding produced no usable evidence: mode=%s images=%d prefer_source_chunk_crops=%s; falling back to %s answer",
                        multimodal_answer_mode,
                        multimodal_images_count,
                        prefer_source_chunk_crops,
                        "condensed retrieved-text" if condensed_fallback_prompt else "text-only",
                    )
                else:
                    final_evidence_source = "direct_failure_answer"  # a fixed reply; no evidence reaches an answer model
                    logging.info(
                        "Multimodal grounding produced no usable evidence: mode=%s images=%d prefer_source_chunk_crops=%s",
                        multimodal_answer_mode,
                        multimodal_images_count,
                        prefer_source_chunk_crops,
                    )
            elif passage_extraction_query:
                prompt_chunks = multimodal_prompt_chunks
                final_answer_prompt = grounding_prompt
                final_evidence_source = "extraction"
                final_answer_history = grounding_history
                # Stage 2 answer model = chat_mdl. Only feed raw page images to it
                # when it is actually image-capable (a CV model). A text chat model
                # (resolved model_type "chat") would forward images= to the OpenAI
                # SDK and crash; it synthesizes from the grounder's OCR'd text.
                final_answer_images = multimodal_images if llm_model_config.get("model_type") != LLMType.CHAT.value else None
                final_answer_mdl = _resolve_answer_model(chat_mdl)
                final_gen_conf = multimodal_gen_conf
                direct_final_answer = grounded_visual_evidence
                # O-q (S-C): the extraction call is the answer; the units R2X did not send are named in its suffix.
                unanswered_units, reply_suffix_kind = list(turn_not_sent), "not_sent"
                logging.info(
                    "Using grounded multimodal extraction: mode=%s images=%d chars=%d prefer_source_chunk_crops=%s",
                    multimodal_answer_mode,
                    len(multimodal_images),
                    len(grounded_visual_evidence),
                    prefer_source_chunk_crops,
                )
            else:
                prompt_chunks = multimodal_prompt_chunks
                final_answer_prompt = grounding_prompt
                final_answer_history = grounding_history
                # See note above: gate raw images on the answer model being image-capable.
                final_answer_images = multimodal_images if llm_model_config.get("model_type") != LLMType.CHAT.value else None
                final_answer_mdl = _resolve_answer_model(chat_mdl)
                final_gen_conf = multimodal_gen_conf
                # RC-232a (D-2): Stage-2 cites only with citations on; a non-citing answer keeps the penalties (RC-26).
                final_answer_cites = citations_requested
                multimodal_final_answer_active = True
                if pre_indexed_evidence is not None:
                    # Slice 2b batched path: evidence was already indexed per-batch
                    # on each batch's own specs (global [Evidence I]). Use it as-is;
                    # re-indexing the merged text with the full specs would be wrong.
                    indexed_evidence = pre_indexed_evidence
                else:
                    indexed_evidence = _index_grounded_evidence(
                        grounded_visual_evidence,
                        prompt_chunks,
                        source_chunk_payloads=multimodal_source_chunk_payloads,
                        image_specs=multimodal_prompt_image_specs,
                    )
                # F9 (2026-05-22): log the REWRITTEN evidence (what the answer
                # model actually receives), not just the grounder's raw output.
                # Pre-rewrite the grounder emits `[Image S | Page <publisher
                # page header>]` from the visible page header in the image;
                # post-rewrite uses spec.page_num (system PDF page). The
                # answer model only ever sees the post-rewrite text, so
                # debugging citation drift requires THIS preview, not the
                # earlier "Grounded multimodal evidence preview".
                logging.info(
                    "Indexed evidence preview (post-F9 rewrite, first ~400 chars): %s",
                    indexed_evidence[:400].replace("\n", " ")
                    if indexed_evidence
                    else "(empty)",
                )
                evidence_ledger = EvidenceLedger.from_indexed_evidence(indexed_evidence, prompt_chunks)
                locator_index_map = build_locator_index(indexed_evidence)
                multimodal_evidence_indices = {
                    int(m.group(1))
                    for m in re.finditer(r"\[Evidence\s+(\d+)", indexed_evidence)
                    if int(m.group(1)) < len(prompt_chunks)
                }
                # Invariant 231 (S-C C2b, G24b; amends invariant 158): demotion counts distinct UNITS, so one section
                # group with several evidence blocks counts once.
                unit_of_index = unit_index_map(grounding_units)
                grounded_unit_count = len({unit_of_index.get(i, f"index:{i}") for i in multimodal_evidence_indices})
                if multimodal_answer_mode == "catalog" and grounded_unit_count < 2:
                    logging.info(
                        "Demoting catalog → ranked: grounded evidence has %d distinct unit(s)",
                        grounded_unit_count,
                    )
                    multimodal_answer_mode = "ranked"
                prior_excerpts = ""
                prior_excerpt_units: list[tuple[str, list[str]]] = []
                if follow_up_plan.carry_prior_to_prompt:
                    prior_excerpts = (prior_turn_state.get("used_excerpts") or "").strip()
                    # S-C C2c (G25): the prior excerpt as units, joined through the prior ledger, never by position.
                    prior_excerpt_units = prior_units(
                        prior_excerpts, EvidenceLedger.from_turn_state(prior_turn_state),
                        prior_turn_state.get("selected_chunks") or [],
                    )
                # S-C C2f (T6/T7): the note reports the grounder's delivery (the record that exited to Stage 2),
                # not the text prompt this turn did not send.
                grounded_section_note = section_note
                if turn_delivery is not None:
                    delivery_items = delivery_unit_items(
                        turn_delivery, grounding_units, prompt_chunks, section_manifests,
                        not_admitted=turn_not_admitted, not_sent=turn_not_sent, partial=turn_partial,
                        member_images=turn_member_images,
                    )
                    grounded_section_note = render_delivery_note(
                        unresolved_reference_items(section_resolutions, delivery_completeness(
                            section_manifests, grounding_units, delivery_items)),
                        delivery_items,
                    )
                answer_guidance = _domain_answer_guidance(question_text, symbol_domains)
                final_answer_history = [
                    {
                        "role": "user",
                        "content": "Answer the user request using only the grounded visual evidence.",
                    }
                ]
                final_answer_images = None
                final_answer_mdl = _resolve_answer_model(chat_mdl)

                def _compose_grounded_evidence(include_prior: bool, current: str, prior_text: str | None = None) -> str:
                    prior_text = prior_excerpts if prior_text is None else prior_text
                    if include_prior and prior_text:
                        return PROMPT_JINJA_ENV.from_string(GROUNDED_EVIDENCE_WITH_PRIOR_PROMPT).render(
                            prior_text=prior_text, current=current, citations_off=not citations_requested,
                        )
                    return current

                def _render_grounded(evidence_text: str) -> str:
                    return PROMPT_JINJA_ENV.from_string(VISION_GROUNDED_ANSWER_PROMPT).render(
                        mode=multimodal_answer_mode,
                        question=pre_translation_question or question_text,
                        grounded_evidence=evidence_text,
                        domain_context=answer_guidance["domain_context"],
                        claim_anchor_mode=structured_citation_attribution,
                        section_note=grounded_section_note.strip(),
                        citations_off=not citations_requested,
                    )

                grounded_window = int(getattr(final_answer_mdl, "max_length", 0) or max_tokens)
                grounded_limit = derive_prompt_budget(
                    grounded_window,
                    0,
                    output_reserve=output_reserve,
                    observed_ratio=observed_prompt_ratio(model_key),
                )
                # S-C C2d (G26): a unit's blocks are ONE partition unit (joined with the knowledge separator, so the
                # text is W5's when nothing splits); a unit too large for a window continues in the next.
                evidence_units, evidence_unit_ids = window_units(
                    [block for block in (indexed_evidence or "").split(KNOWLEDGE_SEPARATOR) if block.strip()],
                    unit_of_index,
                )

                def _window_cost(unit_list: list[str], *, with_prior: bool, prior_text: str | None = None) -> int:
                    candidate = _compose_grounded_evidence(
                        with_prior, KNOWLEDGE_SEPARATOR.join(unit_list), prior_text
                    )
                    return prompt_payload_tokens(
                        _render_grounded(candidate),
                        final_answer_history,
                        tool_tokens=tool_schema_tokens,
                    )

                # Invariant 231: the per-window record is always kept (S-C C2e reads which units each window
                # carries); packing is identical with or without it (Commit I). The trace copy needs a turn trace.
                window_records: list[dict] = []
                packed_windows, omitted_units = partition_evidence_windows(
                    evidence_units,
                    grounded_limit,
                    lambda unit_list: _window_cost(unit_list, with_prior=False),
                    record_out=window_records,
                )
                for window_record in window_records:
                    window_record["unit_ids"] = [evidence_unit_ids[pos] for pos in window_record["units"]]
                if trace_enabled():
                    trace_record("answer.partition", budget=grounded_limit, windows=window_records)
                window_unit_ids = [
                    list(dict.fromkeys(r["unit_ids"])) for r in window_records if not r["omitted"]
                ]
                if omitted_units:
                    logging.warning(
                        "irreducible grounded units=%s cannot fit any answer window: %s",
                        len(omitted_units),
                        [uid for r in window_records if r["omitted"] for uid in r["unit_ids"]],
                    )
                    overflow = (
                        "This turn cannot fit retrieved evidence in the model's context "
                        "window without cutting a Top-K unit. Choose a model with a "
                        "larger window."
                    )
                    if stream:  # invariant 203
                        yield {"answer": overflow, "reference": {}, "prompt": "", "audio_binary": None, "final": False}
                    yield {"answer": overflow, "reference": kbinfos, "prompt": "", "audio_binary": None, "final": True}
                    return
                if not packed_windows:
                    packed_windows = [[]]
                # S-C C2c (G25): the prior excerpt's units go whole, in stored order, into window 0 while the actual
                # window-0 prompt fits; at the first that does not, it and every later unit are `prior:not_sent`.
                all_prior_excerpts = prior_excerpts
                kept_prior, prior_not_sent = pack_prior_units(
                    prior_excerpt_units,
                    lambda blocks: _window_cost(
                        packed_windows[0], with_prior=True, prior_text=KNOWLEDGE_SEPARATOR.join(blocks),
                    ) <= grounded_limit,
                )
                prior_excerpts = KNOWLEDGE_SEPARATOR.join(kept_prior)
                include_prior = bool(prior_excerpts)
                if prior_not_sent:
                    logging.info(
                        "dropped prior-turn excerpts tokens=%s to fit the grounded answer prompt (prior:not_sent %s)",
                        counted_prompt_tokens(all_prior_excerpts) - counted_prompt_tokens(prior_excerpts),
                        prior_not_sent,
                    )
                grounded_answer_windows = []
                union_units: list[str] = []
                for window_i, window_units_text in enumerate(packed_windows):
                    use_prior = include_prior and window_i == 0
                    evidence_text = _compose_grounded_evidence(use_prior, KNOWLEDGE_SEPARATOR.join(window_units_text))
                    grounded_answer_windows.append((_render_grounded(evidence_text), evidence_text))
                    union_units.extend(window_units_text)
                evidence_for_prompt = _compose_grounded_evidence(
                    include_prior, KNOWLEDGE_SEPARATOR.join(union_units)
                )
                final_answer_prompt = grounded_answer_windows[0][0] if grounded_answer_windows else _render_grounded("")
                final_evidence_source = "grounded"
                if len(grounded_answer_windows) > 1:
                    logging.info(
                        "Stage-2 answer split into %d windows so leftover grounded evidence is not dropped",
                        len(grounded_answer_windows),
                    )
                if prompt_payload_tokens(
                    final_answer_prompt, final_answer_history, tool_tokens=tool_schema_tokens
                ) > grounded_limit:
                    logging.warning(
                        "irreducible grounded prompt exceeds remainder used=%s budget=%s",
                        prompt_payload_tokens(
                            final_answer_prompt, final_answer_history, tool_tokens=tool_schema_tokens
                        ),
                        grounded_limit,
                    )
                logging.info(
                    "Using grounded multimodal final answer: mode=%s images=%d chars=%d prefer_source_chunk_crops=%s pages=%s",
                    multimodal_answer_mode,
                    multimodal_images_count,
                    len(grounded_visual_evidence),
                    prefer_source_chunk_crops,
                    [_chunk_page_num(chunk) for chunk in prompt_chunks[:multimodal_images_count]],
                )
                logging.info(
                    "Grounded multimodal evidence preview: %s",
                    re.sub(r"\s+", " ", grounded_visual_evidence[:400]).strip(),
                )
        elif multimodal_final_answer_requested:
            logging.info("Multimodal final answer requested but no retrievable prompt images were available; falling back to text-only answer")
    _log_evidence_trace(
        "answer", retrieved_top_ids,
        _answer_evidence_status(final_evidence_source, prompt_chunks, multimodal_evidence_indices, answer_kept_status),
        f"source={final_evidence_source}",
    )
    prompt = final_answer_prompt
    assembled_tokens = prompt_payload_tokens(
        final_answer_prompt or "",
        final_answer_history,
        len(final_answer_images or []),
        tool_schema_tokens,
    )
    if assembled_tokens:
        used_token_count = assembled_tokens
    active_model_max_tokens = getattr(final_answer_mdl, "model_config", {}).get("max_tokens", max_tokens)
    send_limit = derive_prompt_budget(
        active_model_max_tokens,
        0,
        output_reserve=output_reserve,
        observed_ratio=observed_prompt_ratio(model_key),
    )
    if used_token_count > send_limit:
        overflow = (
            "This turn cannot fit in the model's context window without cutting "
            "the question, the answer contract, or retrieved evidence. "
            "Shorten the question or choose a model with a larger window."
        )
        logging.warning(
            "irreducible prompt exceeds remainder used=%s budget=%s; surfacing instead of sending",
            used_token_count,
            send_limit,
        )
        if stream:  # invariant 203
            yield {"answer": overflow, "reference": {}, "prompt": "", "audio_binary": None, "final": False}
        yield {"answer": overflow, "reference": kbinfos, "prompt": "", "audio_binary": None, "final": True}
        return
    if "max_tokens" in final_gen_conf:
        final_gen_conf["max_tokens"] = max(1, min(final_gen_conf["max_tokens"], active_model_max_tokens - used_token_count))

    async def decorate_answer(answer, *, streaming_final: bool = False):
        nonlocal embd_mdl, prompt_config, knowledges, kwargs, kbinfos, prompt, retrieval_ts, questions, langfuse_tracer, prompt_chunks, citation_enabled, multimodal_final_answer_active, multimodal_evidence_indices, multimodal_images_count, multimodal_prompt_image_specs
        record_prompt_ratio_from_model(final_answer_mdl, used_token_count)
        # RC-209: the exact text appended after the body (notices, suffixes, hint), in order. A streaming final
        # carries it as `answer_tail`, so the OpenAI-compatible stream can send it after deltas it cannot retract.
        answer_tail = ""

        refs = []
        selected_chunks = []
        selected_doc_aggs = []
        ans = answer.split("</think>")
        think = ""
        if len(ans) == 2:
            think = ans[0] + "</think>"
            answer = ans[1]

        cited_indices: set[int] = set()
        # cited_indices is in prompt-chunk space; the turn_state stores the
        # compacted selected_chunks list, so a remapped copy travels with it.
        cited_indices_in_selected: list[int] = []
        prompt_to_selected_index: dict[int, int] = {}
        citation_attribution_trace = {}
        citation_vocabulary_trace = None
        figure_binding_trace = None
        # Invariant 231 (S-C C2a): the units of the package the answer cites (after every `prompt_chunks`
        # reassignment), once: A1d packs a section group's records whole by them (evidence index -> unit id), A1a caps
        # by them, A2a/A2b close the persisted selection over them.
        decoration_units = build_evidence_units(prompt_chunks or [], section_manifests)
        unit_of_record = unit_index_map(decoration_units)
        if citation_enabled:
            # Rewrite grounder locators ([Page M]/[Text K]/[Image S]) the VLM
            # cited by into canonical [ID:N] FIRST, so they flow through the
            # normal citation machinery (self-cited detection, attribution,
            # figure-label preservation) instead of leaking as plain text.
            answer = resolve_locator_citations(answer, locator_index_map)
            idx = set([])
            prompt_refs = {
                "chunks": prompt_chunks,
                "doc_aggs": deepcopy(kbinfos.get("doc_aggs", [])),
            }
            normalized_answer = normalize_arabic_digits(answer) or ""
            # Both legacy [ID:N] synthesis fallbacks must skip an answer that
            # already carries its own citation signal — direct [ID:N] markers OR
            # {{CLAIM:cN}} claim anchors. See answer_carries_own_citations.
            answer_self_cited = answer_carries_own_citations(answer, normalized_answer)
            if structured_citation_attribution and not answer_self_cited:
                # Leave the answer uncited here on purpose. Structured citation
                # attribution below will derive claim spans from the answer and
                # validate them against the evidence ledger. Running legacy
                # marker synthesis first would mask the model's missing citation
                # signal by appending generic [ID:N] markers.
                pass
            elif multimodal_final_answer_active and prompt_chunks and not answer_self_cited:
                # Fallback: the answer prompt asks the model to emit [ID:N] markers
                # inline, but if it didn't we attach a small set of cite-anchors
                # so the references panel still resolves. Two guards keep this
                # from spraying citations across refusal answers:
                #  - if the answer is a short refusal/no-info reply, don't cite
                #    anything (there is nothing to attribute);
                #  - otherwise cap the dump at the first few evidence indices
                #    (the most-relevant ones, since grounding orders them).
                _REFUSAL_PATTERN = re.compile(
                    r"(?i)\b(do not have|don't have|not covered|no information|cannot find|"
                    r"could not find|isn't covered|is not covered)\b|^\s*no[\s,.!]*$",
                )
                # P17 (2026-05-22): explicit dialog setting with default 3.
                # Was previously a hidden constant. Surfaced + logged so
                # operators can see when the cap actually trims a citation
                # set, and dialog config can override per-deployment.
                try:
                    _MARKER_FALLBACK_CAP = max(1, int(
                        dialog.llm_setting.get("citation_fallback_max", 3)
                    ))
                except (TypeError, ValueError):
                    _MARKER_FALLBACK_CAP = 3
                short_refusal = len(answer.strip()) < 30 or bool(_REFUSAL_PATTERN.search(answer))
                if not short_refusal:
                    # Invariant 231 (S-C C2h, A1a): the cap counts units; each kept unit brings every member
                    # marker among the candidates.
                    if multimodal_evidence_indices:
                        candidates = sorted(multimodal_evidence_indices)
                    elif multimodal_images_count > 0:
                        candidates = list(range(min(len(prompt_chunks), multimodal_images_count)))
                    else:
                        candidates = list(range(len(prompt_chunks)))
                    idx, candidate_count = first_units(candidates, unit_of_record, _MARKER_FALLBACK_CAP)
                    if candidate_count > _MARKER_FALLBACK_CAP:
                        logging.info(
                            "Citation fallback cap applied: capped %d candidate units → %d markers (citation_fallback_max=%d)",
                            candidate_count,
                            len(idx),
                            _MARKER_FALLBACK_CAP,
                        )
                    if idx:
                        markers = " ".join(f"[ID:{i}]" for i in sorted(idx))
                        answer = answer.rstrip() + " " + markers
            elif embd_mdl and not answer_self_cited:
                # Main retrieval no longer ships chunk vectors back from ES.
                # Pull them on demand for the chunks we are about to cite.
                await _hydrate_chunk_vectors(retriever, kbinfos.get("chunks", []), tenant_ids, dialog.kb_ids)
                answer, idx = retriever.insert_citations(
                    answer,
                    [citation_text_for_chunk(ck) for ck in prompt_chunks],
                    [ck.get("vector", []) for ck in prompt_chunks],
                    embd_mdl,
                    tkweight=1 - dialog.vector_similarity_weight,
                    vtweight=dialog.vector_similarity_weight,
                )
            else:
                for match in CITATION_MARKER_PATTERN.finditer(normalized_answer):
                    i = int(match.group(1))
                    if i < len(prompt_chunks):
                        idx.add(i)

            answer, idx = repair_bad_citation_formats(answer, prompt_refs, idx)
            with call_kind("attribution.initial"):
                attribution = await attribute_answer_claims(
                    answer=answer,
                    evidence_ledger=evidence_ledger,
                    chat_mdl=final_answer_mdl,
                    max_tokens=max_tokens,
                    require_attribution=structured_citation_attribution,
                    unit_of_record=unit_of_record,
                )
            answer = finalize_attributed_citations(attribution.answer, evidence_ledger)
            idx = attribution.cited_indices
            citation_attribution_trace = {
                "fallback_used": attribution.fallback_used,
                "verdicts": [verdict.__dict__ for verdict in attribution.verdicts],
            }
            idx = {
                int(i)
                for i in idx
                if str(i).strip().isdigit() and int(i) < len(prompt_chunks)
            }
            # R2 evidence contract (2026-07-02): a grounded multimodal answer may
            # cite ONLY indices that exist as grounded evidence records — the
            # grounder's ledger IS the citation vocabulary. Removals are never
            # silent: they surface in refs["citation_vocabulary"] and the log.
            # Figure-binding validation reports (does not rewrite) label↔citation
            # mismatches; the R1 harness measures whether a correction pass is
            # ever warranted.
            if multimodal_final_answer_active and evidence_ledger is not None and getattr(evidence_ledger, "records", ()):
                grounded_vocabulary = citation_vocabulary(evidence_ledger.records)
                answer, idx, oov_dropped_indices = enforce_citation_vocabulary(answer, idx, grounded_vocabulary)
                citation_vocabulary_trace = {
                    "vocabulary": sorted(grounded_vocabulary),
                    "dropped": oov_dropped_indices,
                }
                if oov_dropped_indices:
                    logging.warning(
                        "Citation vocabulary: dropped out-of-vocabulary indices %s (vocabulary size %d)",
                        oov_dropped_indices,
                        len(grounded_vocabulary),
                    )
                figure_binding_trace = validate_figure_bindings(answer, evidence_ledger.records)
                for binding in figure_binding_trace:
                    if not binding["bound"]:
                        logging.warning(
                            "Figure binding mismatch: label %r cited with indices %s whose records carry %s",
                            binding["label"],
                            binding["cited_indices"],
                            binding["expected"],
                        )
            cited_indices = set(idx)

            # Grounded-vs-cited coverage telemetry: how much of the evidence
            # the grounder offered actually made it into the answer, split by
            # modality (image-backed vs text-only records). A drifting ratio —
            # especially image coverage collapsing while text holds — is the
            # early signal that the answer model is single-citing again
            # (see rule G2 in vision_grounded_answer.md).
            if multimodal_final_answer_active and evidence_ledger is not None and getattr(evidence_ledger, "records", ()):
                _records_by_index = {int(r.index): r for r in evidence_ledger.records}
                _grounded = set(_records_by_index)
                _cited_in_vocab = {int(i) for i in cited_indices if int(i) in _grounded}
                _img_grounded = {i for i, r in _records_by_index.items() if r.image_id}
                _txt_grounded = _grounded - _img_grounded
                logging.info(
                    "Citation coverage: cited %d/%d grounded blocks (%.2f) | image %d/%d | text %d/%d",
                    len(_cited_in_vocab),
                    len(_grounded),
                    (len(_cited_in_vocab) / len(_grounded)) if _grounded else 0.0,
                    len(_cited_in_vocab & _img_grounded),
                    len(_img_grounded),
                    len(_cited_in_vocab & _txt_grounded),
                    len(_txt_grounded),
                )

            selected_doc_ids = {prompt_chunks[int(i)].get("doc_id") for i in idx if int(i) < len(prompt_chunks)} - {None} if idx else {
                ck.get("doc_id") for ck in prompt_chunks if ck.get("doc_id")
            }
            recall_docs = [d for d in kbinfos["doc_aggs"] if d["doc_id"] in selected_doc_ids]
            if not recall_docs:
                recall_docs = kbinfos["doc_aggs"]
            # "Selected" means the evidence this answer drew on. For grounded
            # multimodal turns that is the cited chunks PLUS the grounded
            # evidence blocks Stage 2 composed from (they include the
            # image-bearing chunks); otherwise a reuse follow-up pins only the
            # cited text chunks and the prior turn's images never rehydrate.
            grounded_indices = {int(i) for i in multimodal_evidence_indices if int(i) < len(prompt_chunks)}
            # Invariant 231 (S-C C2i, A2a): unit closure — a retained member pulls its whole unit; remap after.
            selected_indices = close_over_units(
                {int(i) for i in idx if int(i) < len(prompt_chunks)} | grounded_indices, decoration_units, len(prompt_chunks),
            )
            selected_chunks = [deepcopy(prompt_chunks[int(i)]) for i in selected_indices] if selected_indices else deepcopy(prompt_chunks)
            # turn_state's chunk list is `selected_chunks`, so the cited
            # indices stored alongside it must address THAT list, not the
            # original prompt order. Without the remap a follow-up reads the
            # wrong chunks (or none) out of the compacted list.
            prompt_to_selected_index = (
                {orig: pos for pos, orig in enumerate(selected_indices)}
                if selected_indices
                else {i: i for i in range(len(prompt_chunks))}
            )
            cited_indices_in_selected = sorted(
                prompt_to_selected_index[int(i)]
                for i in idx
                if int(i) in prompt_to_selected_index
            )
            selected_doc_aggs = deepcopy(recall_docs)

            refs = deepcopy(kbinfos)
            refs["chunks"] = deepcopy(prompt_chunks)
            refs["doc_aggs"] = recall_docs
        elif prompt_chunks:
            selected_doc_ids = {ck.get("doc_id") for ck in prompt_chunks if ck.get("doc_id")}
            recall_docs = [d for d in kbinfos["doc_aggs"] if d["doc_id"] in selected_doc_ids]
            selected_chunks = deepcopy(prompt_chunks)
            selected_doc_aggs = deepcopy(recall_docs or kbinfos.get("doc_aggs", []))
            prompt_to_selected_index = {i: i for i in range(len(prompt_chunks))}
            refs = deepcopy(kbinfos)
            refs["chunks"] = deepcopy(prompt_chunks)
            refs["doc_aggs"] = recall_docs or deepcopy(kbinfos.get("doc_aggs", []))

        # Visual-graph grounding harvest (slice 4, opt-in per KB): only the
        # CITED evidence of a grounded turn qualifies — uncited retrieval
        # noise must never mint grounding-tier edges (codex review
        # 2026-07-18). Runs in the worker pool: redis/DB writes do not
        # belong on the answer path's event loop. Never raises.
        try:
            cited_for_harvest = [selected_chunks[i] for i in cited_indices_in_selected if 0 <= i < len(selected_chunks)]
            if cited_for_harvest:
                from common.misc_utils import thread_pool_exec
                from rag.visual_graph_harvest import maybe_push_harvest

                await thread_pool_exec(
                    lambda: maybe_push_harvest(kb_ids=list(dialog.kb_ids or []), question=latest_query, cited_chunks=cited_for_harvest)
                )
        except Exception:
            logging.warning("visual_graph harvest hook failed (non-fatal)", exc_info=True)

        if isinstance(refs, dict):
            refs["intent"] = {
                "mode": follow_up_plan.mode,
                "selection_mode": selection_mode,
                "passage_extraction_query": bool(passage_extraction_query),
                "symbol_sensitive_query": bool(symbol_sensitive_expansion),
                "skip_retrieval": bool(follow_up_plan.skip_retrieval),
                "need_multimodal": bool(follow_up_plan.need_multimodal),
                "reason": follow_up_plan.reason,
                "retrieval_gate": retrieval_gate,
                "gate_reason": gate_reason,
                "ledger_resolved_refs": ledger_resolved_refs,
                "ledger_unresolved_refs": ledger_unresolved_refs,
            }
            refs["multimodal_prompt_image_specs"] = deepcopy(multimodal_prompt_image_specs)
            if citation_attribution_trace:
                refs["citation_attribution"] = deepcopy(citation_attribution_trace)
            if citation_vocabulary_trace is not None:
                refs["citation_vocabulary"] = deepcopy(citation_vocabulary_trace)
            if figure_binding_trace is not None:
                refs["figure_binding"] = deepcopy(figure_binding_trace)
            refs["evidence_allocation_trace"] = _evidence_allocation_trace_for_chunks(
                prompt_chunks,
                token_budget=max_tokens,
            )
            refs["turn_state"] = build_turn_state(
                plan=follow_up_plan,
                user_query=latest_query,
                retrieval_query=question_text,
                selection_mode=selection_mode,
                selected_chunks=selected_chunks or prompt_chunks,
                selected_doc_aggs=selected_doc_aggs or deepcopy(kbinfos.get("doc_aggs", [])),
                prompt_image_ids=_selected_prompt_image_ids(
                    selected_chunks or prompt_chunks,
                    max_units=max(1, multimodal_images_count or 3),
                ),
                prompt_image_specs=multimodal_prompt_image_specs,
                used_excerpts=grounded_visual_evidence,
                evidence_ledger=evidence_ledger,
                cited_indices=cited_indices_in_selected,
                trace=turn_trace,
                conversation_context=follow_up_plan.conversation_context,
            )
            refs = sanitize_reference_for_persistence(refs)

        if (isinstance(refs, dict) and refs.get("chunks")) or knowledges:
            answer = _strip_fallback_answer_text(answer, prompt_config)

        def _current_annotation_evidence() -> str:
            """Dataset text allowed to donate aliases to the displayed answer."""
            # With citations enabled, attribution indices are authoritative:
            # uncited retrieved chunks must not donate map vocabulary. Without
            # citations, fall back to the selected prompt evidence. The user
            # question is deliberately excluded — it identifies the concept for
            # retrieval but is not dataset support for an alias parenthetical.
            if citation_enabled:
                annotation_indices = sorted(
                    {
                        int(i)
                        for i in cited_indices
                        if str(i).strip().isdigit() and 0 <= int(i) < len(prompt_chunks)
                    }
                )
                annotation_chunks = [prompt_chunks[i] for i in annotation_indices]
            else:
                annotation_chunks = selected_chunks or prompt_chunks
            return "\n".join(
                filter(None, (citation_text_for_chunk(chunk) for chunk in annotation_chunks))
            )

        # The faithfulness checker must judge the answer AS THE MODEL WROTE IT.
        # Alias annotation is display sugar we inject afterwards; feeding the
        # annotated text to the checker made it flag our own parentheticals as
        # "unsupported terms" — a self-inflicted notice on a sound answer.
        answer_before_annotation = answer
        answer = _format_domain_symbols(
            answer,
            meta_domains=symbol_domains,
            evidence_text=_current_annotation_evidence(),
        )
        answer = _dedupe_repetitive_answer(answer)
        answer = _dedupe_repetitive_sentences(answer)
        # P10 (2026-05-22): the VLM frequently ignores the prompt's blank-line
        # rules around `###` headings and bullet lists, producing technically
        # valid Markdown that renders as one wall of inline words. Normalize
        # the structure deterministically so the frontend Markdown renderer
        # sees the structure the prompt described.
        answer = _normalize_markdown_structure(answer)

        if toggle_state.faithfulness_check_enabled:
            faithfulness_evidence = evidence_for_prompt or "\n\n".join(str(k) for k in knowledges)
            with call_kind("faithfulness.verify"):
                faithfulness_verdict = await verify_answer_faithfulness(
                    answer_mdl=final_answer_mdl,
                    question=question_text,
                    evidence=faithfulness_evidence,
                    answer=answer_before_annotation,
                    llm_setting={"answer_faithfulness_check": True},
                )
            # P14 (2026-05-22): the P6 repair-then-silently-swap behavior was
            # removed. It violated the no-hiding contract:
            #
            # 1. When the repair passed verification, the original answer was
            #    silently replaced. The user saw a "clean" answer but had no
            #    way to know that hallucinated content had been there.
            # 2. The repair prompt explicitly permits omitting entire sections
            #    if the model thinks they depend on flagged claims; production
            #    on 2026-05-22 dropped an entire herbal-formulas section this
            #    way (`herbs were missing suddenly?!`).
            # 3. `refs`/`turn_state`/`evidence_ledger`/`cited_indices` were
            #    computed from the ORIGINAL answer before swap, so persisted
            #    state diverged from the displayed answer text.
            #
            # The pre-P6 soft-notice path is correct: the user sees the
            # original (grounded) answer + a notice telling them which spans
            # were flagged. They can judge which claims to trust. No silent
            # mutation, no state divergence, no extra LLM call.
            #
            # `repair_unfaithful_answer` and its prompt are kept in the
            # codebase for callers who want explicit hard-retry semantics
            # (e.g. a future "auto-fix" UI control), but the default chat
            # pipeline does NOT call it.
            if isinstance(refs, dict):
                refs["faithfulness_verdict"] = faithfulness_verdict.to_trace()
            elif not faithfulness_verdict.skipped:
                refs = {"faithfulness_verdict": faithfulness_verdict.to_trace()}
            if not faithfulness_verdict.passed:
                answer_revision_enabled = toggle_state.answer_revision_enabled  # RC-230 (U1): coerced once
                revision_trace = {
                    "enabled": answer_revision_enabled,
                    "revised": False,
                    "reason": "disabled",
                    "original_answer": answer_before_annotation,
                    "faithfulness_verdict": faithfulness_verdict.to_trace(),
                }
                if answer_revision_enabled:
                    with call_kind("faithfulness.revise"):
                        revision = await revise_unfaithful_answer(
                            answer=answer_before_annotation,
                            evidence=faithfulness_evidence,
                            verdict=faithfulness_verdict,
                            chat_mdl=final_answer_mdl,
                            max_tokens=max_tokens,
                            citations_off=not citations_requested,
                        )
                    revision_trace.update(
                        {
                            "revised": revision.revised,
                            "reason": revision.reason,
                            "revised_answer": revision.revised_answer if revision.revised else "",
                        }
                    )
                    # RC-232a (U4): re-citing the revision writes [ID:N] (derived mode under structured attribution),
                    # so it runs only with citations on; otherwise the revised text is used as written.
                    if revision.revised and citations_requested:
                        with call_kind("attribution.revision"):
                            attribution = await attribute_answer_claims(
                                answer=revision.revised_answer,
                                evidence_ledger=evidence_ledger,
                                chat_mdl=final_answer_mdl,
                                max_tokens=max_tokens,
                                require_attribution=structured_citation_attribution,
                                unit_of_record=unit_of_record,
                            )
                        answer = preserve_artifact_labels(attribution.answer, evidence_ledger)
                        cited_indices = set(attribution.cited_indices)
                        citation_attribution_trace = {
                            "fallback_used": attribution.fallback_used,
                            "verdicts": [verdict.__dict__ for verdict in attribution.verdicts],
                        }
                        # R2: the revised answer is re-cited from scratch, so the
                        # closed-vocabulary contract must be re-applied to it too.
                        if multimodal_final_answer_active and evidence_ledger is not None and getattr(evidence_ledger, "records", ()):
                            grounded_vocabulary = citation_vocabulary(evidence_ledger.records)
                            cited_as_ints = {
                                int(i) for i in cited_indices if str(i).strip().isdigit()
                            }
                            answer, cited_indices, oov_dropped_indices = enforce_citation_vocabulary(
                                answer, cited_as_ints, grounded_vocabulary
                            )
                            citation_vocabulary_trace = {
                                "vocabulary": sorted(grounded_vocabulary),
                                "dropped": oov_dropped_indices,
                            }
                            figure_binding_trace = validate_figure_bindings(answer, evidence_ledger.records)
                            revision_trace["citation_vocabulary"] = deepcopy(citation_vocabulary_trace)
                        revision_trace["citation_attribution"] = deepcopy(citation_attribution_trace)
                        revised_indices = sorted(
                            {
                                int(i)
                                for i in cited_indices
                                if str(i).strip().isdigit() and int(i) < len(prompt_chunks)
                            }
                        )
                        # S-C C2i (A2b): the same closure; still no grounded union on the revision writer.
                        selected_indices = (
                            close_over_units(revised_indices, decoration_units, len(prompt_chunks))
                            or list(range(len(prompt_chunks)))
                        )
                        selected_chunks = [deepcopy(prompt_chunks[int(i)]) for i in selected_indices]
                        prompt_to_selected_index = {orig: pos for pos, orig in enumerate(selected_indices)}
                        cited_indices_in_selected = sorted(
                            prompt_to_selected_index[int(i)]
                            for i in cited_indices
                            if int(i) in prompt_to_selected_index
                        )
                        selected_doc_ids = (
                            {prompt_chunks[int(i)].get("doc_id") for i in revised_indices if int(i) < len(prompt_chunks)}
                            - {None}
                            if revised_indices
                            else {ck.get("doc_id") for ck in prompt_chunks if ck.get("doc_id")}
                        )
                        selected_doc_aggs = [
                            d for d in kbinfos["doc_aggs"] if d["doc_id"] in selected_doc_ids
                        ] or deepcopy(kbinfos.get("doc_aggs", []))
                        # Revision replaces the displayed answer and re-runs
                        # attribution, so its aliases must be selected from the
                        # revised final citations rather than the original set.
                        answer = _format_domain_symbols(
                            answer,
                            meta_domains=symbol_domains,
                            evidence_text=_current_annotation_evidence(),
                        )
                        answer = _dedupe_repetitive_answer(answer)
                        answer = _dedupe_repetitive_sentences(answer)
                        answer = _normalize_markdown_structure(answer)
                    elif revision.revised:
                        answer = _format_domain_symbols(
                            revision.revised_answer,
                            meta_domains=symbol_domains,
                            evidence_text=_current_annotation_evidence(),
                        )
                        answer = _dedupe_repetitive_answer(answer)
                        answer = _dedupe_repetitive_sentences(answer)
                        answer = _normalize_markdown_structure(answer)
                if isinstance(refs, dict):
                    if citation_attribution_trace:
                        refs["citation_attribution"] = deepcopy(citation_attribution_trace)
                    if citation_vocabulary_trace is not None:
                        refs["citation_vocabulary"] = deepcopy(citation_vocabulary_trace)
                    if figure_binding_trace is not None:
                        refs["figure_binding"] = deepcopy(figure_binding_trace)
                    if revision_trace.get("revised") and isinstance(refs.get("turn_state"), dict):
                        refs["doc_aggs"] = deepcopy(selected_doc_aggs)
                        refs["turn_state"] = build_turn_state(
                            plan=follow_up_plan,
                            user_query=latest_query,
                            retrieval_query=question_text,
                            selection_mode=selection_mode,
                            selected_chunks=selected_chunks,
                            selected_doc_aggs=selected_doc_aggs,
                            prompt_image_ids=_selected_prompt_image_ids(
                                selected_chunks,
                                max_units=max(1, multimodal_images_count or 3),
                            ),
                            prompt_image_specs=multimodal_prompt_image_specs,
                            used_excerpts=grounded_visual_evidence,
                            evidence_ledger=evidence_ledger,
                            cited_indices=cited_indices_in_selected,
                            trace=turn_trace,
                            conversation_context=follow_up_plan.conversation_context,
                        )
                    refs["answer_revision"] = revision_trace
                    refs = sanitize_reference_for_persistence(refs)
                if not revision_trace.get("revised"):
                    notice = render_faithfulness_notice(
                        faithfulness_verdict,
                        answer_position="above" if streaming_final else "below",
                    )
                    if notice:
                        if streaming_final:
                            answer = f"{answer.rstrip()}\n\n{notice}"
                            answer_tail += f"\n\n{notice}"
                        else:
                            answer = f"{notice}\n\n{answer.lstrip()}"

        # Invariant 231 (S-C, O-o / O-q): units a failed answer window or the extraction call did not cover are named
        # in a fixed suffix, after every pass that reads the model's text (attribution, faithfulness, dedupe).
        if unanswered_units:
            label_of = unit_labels(decoration_units, prompt_chunks or [], section_manifests)
            suffix = render_delivery_reply(reply_suffix_kind, [label_of.get(uid, uid) for uid in unanswered_units])
            if suffix:
                answer = f"{answer.rstrip()}\n\n{suffix}"
                answer_tail += f"\n\n{suffix}"
        # RC-144 U6: its own suffix, independent of the unit suffix above (both can apply in one turn).
        if repetition_stopped:
            answer = f"{answer.rstrip()}\n\n{render_repetition_notice()}"
            answer_tail += f"\n\n{render_repetition_notice()}"

        if answer.lower().find("invalid key") >= 0 or answer.lower().find("invalid api") >= 0:
            hint = " Please set LLM API-Key in 'User Setting -> Model providers -> API-Key'"
            answer += hint
            answer_tail += hint
        finish_chat_ts = timer()

        total_time_cost = (finish_chat_ts - chat_start_ts) * 1000
        check_llm_time_cost = (check_llm_ts - chat_start_ts) * 1000
        check_langfuse_tracer_cost = (check_langfuse_tracer_ts - check_llm_ts) * 1000
        bind_embedding_time_cost = (bind_models_ts - check_langfuse_tracer_ts) * 1000
        refine_question_time_cost = (refine_question_ts - bind_models_ts) * 1000
        retrieval_time_cost = (retrieval_ts - refine_question_ts) * 1000
        generate_result_time_cost = (finish_chat_ts - retrieval_ts) * 1000

        tk_num = num_tokens_from_string(think + answer)
        prompt += "\n\n### Query:\n%s" % " ".join(questions)
        prompt = (
            f"{prompt}\n\n"
            "## Time elapsed:\n"
            f"  - Total: {total_time_cost:.1f}ms\n"
            f"  - Check LLM: {check_llm_time_cost:.1f}ms\n"
            f"  - Check Langfuse tracer: {check_langfuse_tracer_cost:.1f}ms\n"
            f"  - Bind models: {bind_embedding_time_cost:.1f}ms\n"
            f"  - Query refinement(LLM): {refine_question_time_cost:.1f}ms\n"
            f"  - Retrieval: {retrieval_time_cost:.1f}ms\n"
            f"  - Generate answer: {generate_result_time_cost:.1f}ms\n\n"
            "## Token usage:\n"
            f"  - Generated tokens(approximately): {tk_num}\n"
            f"  - Token speed: {int(tk_num / (generate_result_time_cost / 1000.0))}/s"
        )

        # Add a condition check to call the end method only if langfuse_generation exists
        if langfuse_generation is not None:
            langfuse_output = "\n" + re.sub(r"^.*?(### Query:.*)", r"\1", prompt, flags=re.DOTALL)
            langfuse_output = {"time_elapsed:": re.sub(r"\n", "  \n", langfuse_output), "created_at": time.time()}
            langfuse_generation.update(
                output=langfuse_output,
                usage_details={
                    "input": used_token_count,
                    "output": tk_num,
                    "total": used_token_count + tk_num,
                },
            )
            langfuse_generation.end()

        res = {"answer": think + answer, "reference": refs, "prompt": re.sub(r"\n", "  \n", prompt), "created_at": time.time()}
        if streaming_final and answer_tail:
            res["answer_tail"] = answer_tail  # RC-209; other modes send the decorated text as a delta
        return res

    async def _finished_answer_events(res: dict, spoken: str):
        """A finished answer in the streaming shape (invariant 194): one delta carrying the decorated text and
        the audio, then the final event carrying the reference. A lone final event reaches an OpenAI-compatible
        stream client as no content (it only reads deltas, plus a final's `answer_tail`, RC-209); the web client
        replaces its streamed text with the final's. A non-stream turn keeps its one event."""
        # RC-230 (U3): a revised turn speaks the reviser's text, not the unrevised model answer. `reference` is
        # a list on many turns, so every key is read through isinstance.
        reference = res.get("reference")
        revision = reference.get("answer_revision") if isinstance(reference, dict) else None
        if isinstance(revision, dict) and revision.get("revised") and isinstance(revision.get("revised_answer"), str):
            spoken = revision["revised_answer"]
        if stream:
            visible = res["answer"]
            # Reasoning travels between think markers, as on the streaming path (review r1 #4), so an
            # OpenAI-compatible client receives it as reasoning_content, not as answer content.
            if "</think>" in visible:
                think, visible = visible.split("</think>", 1)
                think = think.replace("<think>", "", 1)
                yield {"answer": "", "reference": {}, "audio_binary": None, "final": False, "start_to_think": True}
                if think:
                    yield {"answer": think, "reference": {}, "audio_binary": None, "final": False}
                yield {"answer": "", "reference": {}, "audio_binary": None, "final": False, "end_to_think": True}
            yield {"answer": visible, "reference": {}, "audio_binary": await _tts_async(tts_mdl, spoken), "final": False}
            res["audio_binary"] = None
            res["final"] = True
        else:
            res["audio_binary"] = await _tts_async(tts_mdl, spoken)
        yield res

    if direct_final_answer is not None:
        logging.debug("Assistant (grounded-direct): %s", direct_final_answer)
        res = await decorate_answer(direct_final_answer)
        res["final"] = True
        async for event in _finished_answer_events(res, direct_final_answer):
            yield event
        return

    if final_answer_cites:
        final_gen_conf = _without_answer_penalties(final_gen_conf)

    if langfuse_tracer:
        try:
            observation_kwargs = {
                "as_type": "generation",
                "trace_context": trace_context,
                "name": "chat",
                "model": llm_model_config["llm_name"],
                "input": {"prompt": prompt, "prompt4citation": prompt4citation, "messages": msg},
            }
            if session_id:
                with propagate_attributes(session_id=session_id):
                    langfuse_generation = langfuse_tracer.start_observation(**observation_kwargs)
            else:
                langfuse_generation = langfuse_tracer.start_observation(**observation_kwargs)
        except Exception as e:  # noqa: BLE001 - tracing must not break chat flow
            logger.warning("Langfuse start_observation failed; continuing without tracing: %s", e)
            langfuse_tracer = None
            langfuse_generation = None

    # Multimodal grounded answers keep the existing non-streaming verifier
    # path so a failed check can be prepended before the answer. Text-only
    # streaming still streams normally and appends any notice at finalization.
    # Claim-anchor answers are rewritten after generation (anchors -> [ID:N]);
    # streaming raw deltas would show internal {{CLAIM:cN}} placeholders that
    # the terminal chunk then replaces. Same rationale as the verifier path:
    # when post-processing produces a different document, send only the final.
    # RC-232a (U6): with citations off the prompt asks for no anchors, so attribution does not suppress the stream.
    # RC-230 (U2): a faithfulness revision replaces the answer after generation, and the OpenAI-compatible stream
    # has no way to retract deltas already sent, so a turn that can be revised sends only the finished answer.
    # The verdict is not known yet, so a turn that passes is suppressed too. Outside the multimodal conjunct.
    suppress_stream_for_verifier = multimodal_final_answer_active and (
        toggle_state.faithfulness_check_enabled
        or (structured_citation_attribution and citations_requested)
        or len(grounded_answer_windows) > 1
    ) or (toggle_state.faithfulness_check_enabled and toggle_state.answer_revision_enabled)
    trace_record("route.final", evidence_source=final_evidence_source, windows=len(grounded_answer_windows))
    if stream and not suppress_stream_for_verifier:
        if final_answer_images is None:
            stream_iter = final_answer_mdl.async_chat_streamly_delta(final_answer_prompt, final_answer_history, final_gen_conf,
                                                                     stop_on_repetition=True)
        elif final_answer_mdl and _multimodal_model_uses_chat_messages(final_answer_mdl):
            chat_history = deepcopy(final_answer_history)
            factory = ((getattr(final_answer_mdl, "model_config", {}) or {}).get("llm_factory", "") or "")
            convert_last_user_msg_to_multimodal(chat_history, final_answer_images, factory)
            stream_iter = final_answer_mdl.async_chat_streamly_delta(final_answer_prompt, chat_history, final_gen_conf,
                                                                     stop_on_repetition=True)
        else:
            stream_iter = final_answer_mdl.async_chat_streamly_delta(final_answer_prompt, final_answer_history, final_gen_conf,
                                                                     images=final_answer_images, stop_on_repetition=True)
        # Invariant 231 (Commit I): the label is set per stream step only, never across this generator's yields.
        stream_iter = call_kind_stream("answer.final.stream", stream_iter)
        last_state = None
        async with aclosing(_stream_with_think_delta(stream_iter)) as think_stream:  # invariant 245
            async for kind, value, state in think_stream:
                last_state = state
                if kind == "marker":
                    flags = {"start_to_think": True} if value == "<think>" else {"end_to_think": True}
                    yield {"answer": "", "reference": {}, "audio_binary": None, "final": False, **flags}
                    continue
                yield {"answer": value, "reference": {}, "audio_binary": await _tts_async(tts_mdl, value), "final": False}
        full_answer = last_state.full_text if last_state else ""
        full_answer, runaway = _trim_runaway_answer(full_answer)
        repetition_stopped = repetition_stopped or runaway is not None
        if full_answer:
            final = await decorate_answer(thought + full_answer, streaming_final=True)
            final["final"] = True
            final["audio_binary"] = None
            yield final
    else:
        # Every branch below assigns `answer`. A leftover upstream `chat_mdl.async_chat(...)` call
        # used to run first and be overwritten here — two LLM calls per non-stream answer.
        if len(grounded_answer_windows) > 1 and final_answer_images is None:
            window_answers = []
            for window_i, (window_prompt, _window_evidence) in enumerate(grounded_answer_windows):
                with call_kind("answer.window", window=window_i):
                    window_answer = await final_answer_mdl.async_chat(window_prompt, final_answer_history, final_gen_conf,
                                                                      stop_on_repetition=True)
                window_answer, runaway = _trim_runaway_answer(window_answer)
                repetition_stopped = repetition_stopped or runaway is not None
                window_answers.append(window_answer)
            failed_windows: list[int] = []
            answer = merge_window_answers(window_answers, failed_out=failed_windows)
            # S-C C2e (G27, O-o): a failed window's units are not answered: logged, traced, named in the suffix.
            if failed_windows:
                unanswered_units = list(dict.fromkeys(
                    uid for w in failed_windows if w < len(window_unit_ids) for uid in window_unit_ids[w]))
                reply_suffix_kind = "window_failed"
                logging.warning("unit:window_failed: answer windows %s failed; units not answered: %s",
                                failed_windows, unanswered_units)
                for w in failed_windows:
                    trace_record("answer.window_failed", window=w,
                                 units=window_unit_ids[w] if w < len(window_unit_ids) else [])
        elif final_answer_images is None:
            with call_kind("answer.final"):
                answer = await final_answer_mdl.async_chat(final_answer_prompt, final_answer_history, final_gen_conf,
                                                           stop_on_repetition=True)
        elif final_answer_mdl and _multimodal_model_uses_chat_messages(final_answer_mdl):
            chat_history = deepcopy(final_answer_history)
            factory = ((getattr(final_answer_mdl, "model_config", {}) or {}).get("llm_factory", "") or "")
            convert_last_user_msg_to_multimodal(chat_history, final_answer_images, factory)
            with call_kind("answer.final"):
                answer = await final_answer_mdl.async_chat(final_answer_prompt, chat_history, final_gen_conf,
                                                           stop_on_repetition=True)
        else:
            with call_kind("answer.final"):
                answer = await final_answer_mdl.async_chat(final_answer_prompt, final_answer_history, final_gen_conf,
                                                           images=final_answer_images, stop_on_repetition=True)
        if len(grounded_answer_windows) <= 1 or final_answer_images is not None:
            answer, runaway = _trim_runaway_answer(answer)
            repetition_stopped = repetition_stopped or runaway is not None
        user_content = final_answer_history[-1].get("content", "[content not available]") if final_answer_history else "[content not available]"
        logging.debug("User: {}|Assistant: {}".format(user_content, answer))
        res = await decorate_answer(answer)
        async for event in _finished_answer_events(res, answer):
            yield event

    return


async def use_sql(question, field_map, tenant_id, chat_mdl, quota=True, kb_ids=None, doc_ids=None):
    """Answer a natural-language question by generating and executing SQL against the document index.

    Detects the active document engine (Infinity, OceanBase, or Elasticsearch), asks the
    chat model to produce the appropriate SQL, injects a validated kb_id filter, executes
    the query, and returns formatted results with optional source citations.

    Args:
        question: Natural-language question from the user.
        field_map: Mapping of field names to types describing the indexed document schema.
        tenant_id: Tenant identifier used to derive the target index/table name.
        chat_mdl: LLM bundle used to generate SQL from the question.
        quota: Whether to enforce token-quota checks (default True).
        kb_ids: Optional list of knowledge-base UUIDs to restrict the query scope.
        doc_ids: Optional list of document UUIDs to restrict the query scope.

    Returns:
        A dict with keys ``answer`` (formatted response string), ``reference``
        (dict of supporting document chunks and doc_aggs), and ``prompt``
        (the system prompt used), or ``None`` if SQL generation or execution fails.
    """
    logging.debug(f"use_sql: Question: {question}")

    # Determine which document engine we're using
    if settings.DOC_ENGINE_INFINITY:
        doc_engine = "infinity"
    elif settings.DOC_ENGINE_OCEANBASE:
        doc_engine = "oceanbase"
    elif settings.DOC_ENGINE_GAUSSDB:
        # Upstream v0.27.1 branch, dropped by the fork-authoritative merge (bab0de076): without
        # it every `doc_engine == "gaussdb"` path below is dead and GaussDB is queried as ES.
        doc_engine = "gaussdb"
    elif settings.DOC_ENGINE.strip().lower() == "qdrant":
        logging.info("use_sql: Qdrant backend does not support SQL retrieval.")
        return None
    else:
        doc_engine = "es"

    def _assert_valid_uuid(value: str, label: str = "id") -> None:
        if label == "doc_id" and str(value) == "-999":
            return
        try:
            uuid.UUID(str(value))
        except (ValueError, AttributeError, TypeError):
            logger.warning("SQL injection guard rejected invalid %s value (length=%d)", label, len(str(value)))
            raise ValueError(f"Invalid {label} format: {value!r}")

    if isinstance(doc_ids, str):
        doc_ids = [doc_id for doc_id in doc_ids.split(",") if doc_id]
    else:
        doc_ids = [doc_id for doc_id in doc_ids or [] if doc_id]

    # Construct the full table name
    # For Elasticsearch: ragflow_{tenant_id} (kb_id is in WHERE clause)
    # For Infinity: ragflow_{tenant_id}_{kb_id} (each KB has its own table)
    base_table = index_name(tenant_id)
    if doc_engine == "infinity" and kb_ids and len(kb_ids) == 1:
        # Infinity: append kb_id to table name — validate before interpolating
        _assert_valid_uuid(kb_ids[0], "kb_id")
        table_name = f"{base_table}_{kb_ids[0]}"
        logging.debug(f"use_sql: Using Infinity table name: {table_name}")
    else:
        # Elasticsearch/OpenSearch: use base index name
        table_name = base_table
        logging.debug(f"use_sql: Using ES/OS table name: {table_name}")

    expected_doc_name_column = "docnm" if doc_engine == "infinity" else "docnm_kwd"
    if doc_engine == "gaussdb":
        if not kb_ids:
            raise ValueError("GaussDB Text-to-SQL requires kb_ids")
        for kid in kb_ids:
            _assert_valid_uuid(kid, "kb_id")
        gaussdb_validator = gaussdb_text_to_sql.build_validator(table_name, kb_ids, field_map)

    def has_source_columns(columns):
        """Return True if the result set contains the columns needed to build source citations."""
        normalized_names = {str(col.get("name", "")).lower() for col in columns}
        return "doc_id" in normalized_names and bool({"docnm_kwd", "docnm"} & normalized_names)

    def is_aggregate_sql(sql_text):
        """Return True if *sql_text* contains an aggregate function (COUNT, SUM, AVG, MAX, MIN, DISTINCT)."""
        if doc_engine == "gaussdb":
            return gaussdb_text_to_sql.is_aggregate_sql(sql_text)
        return bool(re.search(r"(count|sum|avg|max|min|distinct)\s*\(", (sql_text or "").lower()))

    def normalize_sql(sql):
        """Strip LLM artefacts from *sql* and return a clean, executable SQL string.

        Removes ``<think>`` reasoning blocks, Chinese reasoning markers, markdown
        code fences, and trailing semicolons that some engines reject.
        """
        logging.debug(f"use_sql: Raw SQL from LLM: {repr(sql[:500])}")
        # Remove think blocks if present (format: </think>...)
        sql = re.sub(r"</think>\n.*?\n\s*", "", sql, flags=re.DOTALL)
        sql = re.sub(r"思考\n.*?\n", "", sql, flags=re.DOTALL)
        # Remove markdown code blocks (```sql ... ```)
        sql = re.sub(r"```(?:sql)?\s*", "", sql, flags=re.IGNORECASE)
        sql = re.sub(r"```\s*$", "", sql, flags=re.IGNORECASE)
        # Remove trailing semicolon that ES SQL parser doesn't like
        return sql.rstrip().rstrip(";").strip()

    def add_kb_filter(sql):
        """Inject validated scope filters into *sql*.

        Infinity encodes single-KB scope in the table name and the GaussDB
        validator injects its KB boundary, so only document scope is injected
        for those engines. All ids are validated before interpolation.
        """
        scope_filters = []
        sql_lower = sql.lower()
        if doc_engine not in ("infinity", "gaussdb") and kb_ids and "kb_id =" not in sql_lower and "kb_id=" not in sql_lower:
            for kid in kb_ids:
                _assert_valid_uuid(kid, "kb_id")
            if len(kb_ids) == 1:
                scope_filters.append(f"kb_id = '{kb_ids[0]}'")
            else:
                scope_filters.append("(" + " OR ".join([f"kb_id = '{kid}'" for kid in kb_ids]) + ")")
        if doc_ids:
            for doc_id in doc_ids:
                _assert_valid_uuid(doc_id, "doc_id")
            if len(doc_ids) == 1:
                scope_filters.append(f"doc_id = '{doc_ids[0]}'")
            else:
                scope_filters.append("(" + " OR ".join([f"doc_id = '{doc_id}'" for doc_id in doc_ids]) + ")")
        if not scope_filters:
            return sql

        scope_filter = " and ".join(scope_filters)
        trailing_clause = re.search(r"\b(group\s+by|having|order\s+by|limit|offset)\b", sql, flags=re.IGNORECASE)
        insert_pos = trailing_clause.start() if trailing_clause else len(sql)

        if not re.search(r"\bwhere\b", sql, flags=re.IGNORECASE):
            sql = sql[:insert_pos].rstrip() + f" WHERE {scope_filter}" + (" " + sql[insert_pos:] if trailing_clause else "")
        else:
            sql = sql[:insert_pos].rstrip() + f" and {scope_filter}" + (" " + sql[insert_pos:] if trailing_clause else "")
        return sql

    def is_row_count_question(q: str) -> bool:
        """Return True if *q* is asking for a total row count of a dataset or table."""
        q = (q or "").lower()
        if not re.search(r"\bhow many rows\b|\bnumber of rows\b|\brow count\b", q):
            return False
        return bool(re.search(r"\bdataset\b|\btable\b|\bspreadsheet\b|\bexcel\b", q))

    # Generate engine-specific SQL prompts
    if doc_engine == "infinity":
        # Build Infinity prompts with JSON extraction context
        json_field_names = list(field_map.keys())
        row_count_override = f"SELECT COUNT(*) AS rows FROM {table_name}" if is_row_count_question(question) else None
        sys_prompt = """You are a Database Administrator. Write SQL for a table with JSON 'chunk_data' column.

JSON Extraction: json_extract_string(chunk_data, '$.FieldName')
Numeric Cast: CAST(json_extract_string(chunk_data, '$.FieldName') AS INTEGER/FLOAT)
NULL Check: json_extract_isnull(chunk_data, '$.FieldName') == false

RULES:
1. Use EXACT field names (case-sensitive) from the list below
2. For SELECT: include doc_id, docnm, and json_extract_string() for requested fields
3. For COUNT: use COUNT(*) or COUNT(DISTINCT json_extract_string(...))
4. Add AS alias for extracted field names
5. DO NOT select 'content' field
6. Only add NULL check (json_extract_isnull() == false) in WHERE clause when:
   - Question asks to "show me" or "display" specific columns
   - Question mentions "not null" or "excluding null"
   - Add NULL check for count specific column
   - DO NOT add NULL check for COUNT(*) queries (COUNT(*) counts all rows including nulls)
7. json_extract_string() returns plain (unquoted) strings, so WHERE comparisons use plain single-quoted values: 'value' (e.g. WHERE json_extract_string(chunk_data, '$.name') = 'Alice')
8. For partial text search, use LIKE with wildcards: '%value%' (e.g. WHERE json_extract_string(chunk_data, '$.name') LIKE '%Alice%')
9. Output ONLY the SQL, no explanations"""
        user_prompt = """Table: {}
Fields (EXACT case): {}
{}
Question: {}
Write SQL using json_extract_string() with exact field names. Include doc_id, docnm for data queries. Only SQL.""".format(
            table_name, ", ".join(json_field_names), "\n".join([f"  - {field}" for field in json_field_names]), question
        )
    elif doc_engine == "oceanbase":
        # Build OceanBase prompts with JSON extraction context
        json_field_names = list(field_map.keys())
        row_count_override = f"SELECT COUNT(*) AS rows FROM {table_name}" if is_row_count_question(question) else None
        sys_prompt = """You are a Database Administrator. Write SQL for a table with JSON 'chunk_data' column.

JSON Extraction: json_extract_string(chunk_data, '$.FieldName')
Numeric Cast: CAST(json_extract_string(chunk_data, '$.FieldName') AS INTEGER/FLOAT)
NULL Check: json_extract_isnull(chunk_data, '$.FieldName') == false

RULES:
1. Use EXACT field names (case-sensitive) from the list below
2. For SELECT: include doc_id, docnm_kwd, and json_extract_string() for requested fields
3. For COUNT: use COUNT(*) or COUNT(DISTINCT json_extract_string(...))
4. Add AS alias for extracted field names
5. DO NOT select 'content' field
6. Only add NULL check (json_extract_isnull() == false) in WHERE clause when:
   - Question asks to "show me" or "display" specific columns
   - Question mentions "not null" or "excluding null"
   - Add NULL check for count specific column
   - DO NOT add NULL check for COUNT(*) queries (COUNT(*) counts all rows including nulls)
7. Output ONLY the SQL, no explanations"""
        user_prompt = """Table: {}
Fields (EXACT case): {}
{}
Question: {}
Write SQL using json_extract_string() with exact field names. Include doc_id, docnm_kwd for data queries. Only SQL.""".format(
            table_name, ", ".join(json_field_names), "\n".join([f"  - {field}" for field in json_field_names]), question
        )
    elif doc_engine == "gaussdb":
        row_count_override = f"SELECT COUNT(*) AS rows FROM {table_name}" if is_row_count_question(question) else None
        sys_prompt = gaussdb_text_to_sql.build_sql_prompt(table_name, field_map, question)
        user_prompt = gaussdb_text_to_sql.build_user_prompt(table_name, field_map, question)
    else:
        # Build ES/OS prompts with direct field access
        row_count_override = None
        sys_prompt = """You are a Database Administrator. Write SQL queries.

RULES:
1. Use EXACT field names from the schema below (e.g., product_tks, not product)
2. Quote field names starting with digit: "123_field"
3. Add IS NOT NULL in WHERE clause when:
   - Question asks to "show me" or "display" specific columns
4. Include doc_id/docnm in non-aggregate statement
5. Output ONLY the SQL, no explanations"""
        user_prompt = """Table: {}
Available fields:
{}
Question: {}
Write SQL using exact field names above. Include doc_id, docnm_kwd for data queries. Only SQL.""".format(table_name, "\n".join([f"  - {k} ({v})" for k, v in field_map.items()]), question)

    tried_times = 0

    async def get_table(custom_user_prompt=None):
        nonlocal sys_prompt, user_prompt, question, tried_times, row_count_override
        if row_count_override and custom_user_prompt is None:
            sql = row_count_override
        else:
            prompt = custom_user_prompt if custom_user_prompt is not None else user_prompt
            with call_kind("sql"):
                sql = await chat_mdl.async_chat(sys_prompt, [{"role": "user", "content": prompt}], {"temperature": 0.06})
        sql = normalize_sql(sql)
        sql = add_kb_filter(sql)
        if doc_engine == "gaussdb":
            sql = gaussdb_validator.validate_and_patch(sql).sql

        logging.debug(f"{question} get SQL(refined): {sql}")
        tried_times += 1
        logging.debug(f"use_sql: Executing SQL retrieval (attempt {tried_times})")
        tbl = settings.retriever.sql_retrieval(sql, format="json")
        if tbl is None:
            logging.debug("use_sql: SQL retrieval failed (returned None)")
            if doc_engine == "gaussdb":
                raise RuntimeError("SQL execution returned no result")
            return None, sql
        row_count = len(tbl.get("rows", []))
        if row_count == 0:
            logging.debug("use_sql: SQL execution succeeded but returned 0 rows")
        else:
            logging.debug(f"use_sql: SQL retrieval completed, got {row_count} rows")
        return tbl, sql

    async def repair_table_for_missing_source_columns(previous_sql):
        if doc_engine == "gaussdb":
            return await get_table(
                custom_user_prompt=gaussdb_text_to_sql.build_repair_prompt(
                    table_name,
                    field_map,
                    question,
                    previous_sql,
                )
            )
        if doc_engine in ("infinity", "oceanbase"):
            json_field_names = list(field_map.keys())
            repair_prompt = """Table name: {};
JSON fields available in 'chunk_data' column (use exact names):
{}

Question: {}
Previous SQL:
{}

The previous SQL result is missing required source columns for citations.
Rewrite SQL to keep the same query intent and include doc_id and {} in the SELECT list.
For extracted JSON fields, use json_extract_string(chunk_data, '$.field_name').
Return ONLY SQL.""".format(table_name, "\n".join([f"  - {field}" for field in json_field_names]), question, previous_sql, expected_doc_name_column)
        else:
            repair_prompt = """Table name: {}
Available fields:
{}

Question: {}
Previous SQL:
{}

The previous SQL result is missing required source columns for citations.
Rewrite SQL to keep the same query intent and include doc_id and docnm_kwd in the SELECT list.
Return ONLY SQL.""".format(table_name, "\n".join([f"  - {k} ({v})" for k, v in field_map.items()]), question, previous_sql)
        return await get_table(custom_user_prompt=repair_prompt)

    try:
        tbl, sql = await get_table()
        logging.debug(f"use_sql: Initial SQL execution SUCCESS. SQL: {sql}")
        logging.debug(f"use_sql: Retrieved {len(tbl.get('rows', []))} rows, columns: {[c['name'] for c in tbl.get('columns', [])]}")
    except Exception as e:
        logging.warning(f"use_sql: Initial SQL execution FAILED with error: {e}")
        # Build retry prompt with error information
        if doc_engine == "gaussdb":
            user_prompt = gaussdb_text_to_sql.build_retry_prompt(table_name, field_map, question, e)
        elif doc_engine in ("infinity", "oceanbase"):
            # Build Infinity error retry prompt
            json_field_names = list(field_map.keys())
            user_prompt = """
Table name: {};
JSON fields available in 'chunk_data' column (use these exact names in json_extract_string):
{}

Question: {}
Please write the SQL using json_extract_string(chunk_data, '$.field_name') with the field names from the list above. Only SQL, no explanations.


The SQL error you provided last time is as follows:
{}

Please correct the error and write SQL again using json_extract_string(chunk_data, '$.field_name') syntax with the correct field names. Only SQL, no explanations.
""".format(table_name, "\n".join([f"  - {field}" for field in json_field_names]), question, e)
        else:
            # Build ES/OS error retry prompt
            user_prompt = """
        Table name: {};
        Table of database fields are as follows (use the field names directly in SQL):
        {}

        Question are as follows:
        {}
        Please write the SQL using the exact field names above, only SQL, without any other explanations or text.


        The SQL error you provided last time is as follows:
        {}

        Please correct the error and write SQL again using the exact field names above, only SQL, without any other explanations or text.
        """.format(table_name, "\n".join([f"{k} ({v})" for k, v in field_map.items()]), question, e)
        try:
            tbl, sql = await get_table()
            logging.debug(f"use_sql: Retry SQL execution SUCCESS. SQL: {sql}")
            logging.debug(f"use_sql: Retrieved {len(tbl.get('rows', []))} rows on retry")
        except Exception:
            logging.error("use_sql: Retry SQL execution also FAILED, returning None")
            return

    if len(tbl["rows"]) == 0:
        logging.warning(f"use_sql: No rows returned from SQL query, returning None. SQL: {sql}")
        return None

    if not is_aggregate_sql(sql) and not has_source_columns(tbl.get("columns", [])):
        logging.warning(f"use_sql: Non-aggregate SQL missing required source columns; retrying once. SQL: {sql}")
        try:
            repaired_tbl, repaired_sql = await repair_table_for_missing_source_columns(sql)
            if repaired_tbl and len(repaired_tbl.get("rows", [])) > 0 and has_source_columns(repaired_tbl.get("columns", [])):
                tbl, sql = repaired_tbl, repaired_sql
                logging.info(f"use_sql: Source-column SQL repair succeeded. SQL: {sql}")
            else:
                logging.warning(f"use_sql: Source-column SQL repair did not provide required columns. Repaired SQL: {repaired_sql}")
        except Exception as e:
            logging.warning(f"use_sql: Source-column SQL repair failed, returning best-effort answer. Error: {e}")

    logging.debug(f"use_sql: Proceeding with {len(tbl['rows'])} rows to build answer")

    docid_idx = set([ii for ii, c in enumerate(tbl["columns"]) if c["name"].lower() == "doc_id"])
    doc_name_idx = set([ii for ii, c in enumerate(tbl["columns"]) if c["name"].lower() in ["docnm_kwd", "docnm"]])
    kb_id_idx = set([ii for ii, c in enumerate(tbl["columns"]) if c["name"].lower() in ["kb_id", "kb_id_kwd"]])

    logging.debug(f"use_sql: All columns: {[(i, c['name']) for i, c in enumerate(tbl['columns'])]}")
    logging.debug(f"use_sql: docid_idx={docid_idx}, doc_name_idx={doc_name_idx}, kb_id_idx={kb_id_idx}")

    column_idx = [ii for ii in range(len(tbl["columns"])) if ii not in (docid_idx | doc_name_idx | kb_id_idx)]

    logging.debug(f"use_sql: column_idx={column_idx}")
    logging.debug(f"use_sql: field_map={field_map}")

    # Helper function to map column names to display names
    def map_column_name(col_name):
        if col_name.lower() == "count(star)":
            return "COUNT(*)"

        # First, try to extract AS alias from any expression (aggregate functions, json_extract_string, etc.)
        # Pattern: anything AS alias_name
        as_match = re.search(r"\s+AS\s+([^\s,)]+)", col_name, re.IGNORECASE)
        if as_match:
            alias = as_match.group(1).strip("\"'")

            # Use the alias for display name lookup
            if alias in field_map:
                display = field_map[alias]
                return re.sub(r"(/.*|（[^（）]+）)", "", display)
            # If alias not in field_map, try to match case-insensitively
            for field_key, display_value in field_map.items():
                if field_key.lower() == alias.lower():
                    return re.sub(r"(/.*|（[^（）]+）)", "", display_value)
            # Return alias as-is if no mapping found
            return alias

        # Try direct mapping first (for simple column names)
        if col_name in field_map:
            display = field_map[col_name]
            # Clean up any suffix patterns
            return re.sub(r"(/.*|（[^（）]+）)", "", display)

        # Try case-insensitive match for simple column names
        col_lower = col_name.lower()
        for field_key, display_value in field_map.items():
            if field_key.lower() == col_lower:
                return re.sub(r"(/.*|（[^（）]+）)", "", display_value)

        # For aggregate expressions or complex expressions without AS alias,
        # try to replace field names with display names
        result = col_name
        for field_name, display_name in field_map.items():
            # Replace field_name with display_name in the expression
            result = result.replace(field_name, display_name)

        # Clean up any suffix patterns
        result = re.sub(r"(/.*|（[^（）]+）)", "", result)
        return result

    # compose Markdown table
    columns = "|" + "|".join([map_column_name(tbl["columns"][i]["name"]) for i in column_idx]) + ("|Source|" if docid_idx and doc_name_idx else "|")

    line = "|" + "|".join(["------" for _ in range(len(column_idx))]) + ("|------|" if docid_idx and doc_name_idx else "")

    # Build rows ensuring column names match values - create a dict for each row
    # keyed by column name to handle any SQL column order
    rows = []
    for row_idx, r in enumerate(tbl["rows"]):
        row_dict = {tbl["columns"][i]["name"]: r[i] for i in range(len(tbl["columns"])) if i < len(r)}
        if row_idx == 0:
            logging.debug(f"use_sql: First row data: {row_dict}")
        row_values = []
        for col_idx in column_idx:
            col_name = tbl["columns"][col_idx]["name"]
            value = row_dict.get(col_name, " ")
            row_values.append(remove_redundant_spaces(str(value)).replace("None", " "))
        # Add Source column with citation marker if Source column exists
        if docid_idx and doc_name_idx:
            row_values.append(f" ##{row_idx}$$")
        row_str = "|" + "|".join(row_values) + "|"
        if re.sub(r"[ |]+", "", row_str):
            rows.append(row_str)
    if quota:
        rows = "\n".join(rows)
    else:
        rows = "\n".join(rows)
    rows = re.sub(r"T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]+Z)?\|", "|", rows)

    if not docid_idx or not doc_name_idx:
        logging.warning(f"use_sql: SQL missing required doc_id or docnm_kwd field. docid_idx={docid_idx}, doc_name_idx={doc_name_idx}. SQL: {sql}")
        # For aggregate queries (COUNT, SUM, AVG, MAX, MIN, DISTINCT), fetch doc_id, docnm_kwd separately
        # to provide source chunks, but keep the original table format answer
        if is_aggregate_sql(sql):
            # Keep original table format as answer
            answer = "\n".join([columns, line, rows])

            if doc_engine == "gaussdb":
                try:
                    chunks_sql = gaussdb_text_to_sql.build_aggregate_source_sql(
                        sql,
                        expected_doc_name_column,
                        include_kb_id=not (kb_ids and len(kb_ids) == 1),
                    )
                    chunks_sql = gaussdb_validator.validate_and_patch(chunks_sql).sql
                    logging.debug(f"use_sql: Fetching chunks with SQL: {chunks_sql}")
                    chunks_tbl = settings.retriever.sql_retrieval(chunks_sql, format="json")
                    reference = gaussdb_text_to_sql.build_source_reference(chunks_tbl, kb_ids)
                    if reference:
                        return {"answer": answer, "reference": reference, "prompt": sys_prompt}
                except Exception as e:
                    logging.warning(f"use_sql: Failed to fetch chunks: {e}")
                return {"answer": answer, "reference": {"chunks": [], "doc_aggs": []}, "prompt": sys_prompt}

            # Now fetch doc_id, docnm_kwd to provide source chunks
            # Extract WHERE clause from the original SQL
            where_match = re.search(r"\bwhere\b(.+?)(?:\bgroup by\b|\border by\b|\blimit\b|$)", sql, re.IGNORECASE)
            if where_match:
                where_clause = where_match.group(1).strip()
                # Build a query to get source fields with the same WHERE clause.
                # Single-KB queries can derive kb_id from the dialog, while multi-KB
                # ES/OS queries need the row value for metadata enrichment.
                chunks_kb_column = ", kb_id" if not (kb_ids and len(kb_ids) == 1) else ""
                chunks_sql = f"select doc_id, {expected_doc_name_column}{chunks_kb_column} from {table_name} where {where_clause}"
                # Add LIMIT to avoid fetching too many chunks
                if "limit" not in chunks_sql.lower():
                    chunks_sql += " limit 20"
                logging.debug(f"use_sql: Fetching chunks with SQL: {chunks_sql}")
                try:
                    chunks_tbl = settings.retriever.sql_retrieval(chunks_sql, format="json")
                    if chunks_tbl.get("rows") and len(chunks_tbl["rows"]) > 0:
                        # Build chunks reference - use case-insensitive matching
                        chunks_did_idx = next((i for i, c in enumerate(chunks_tbl["columns"]) if c["name"].lower() == "doc_id"), None)
                        chunks_dn_idx = next((i for i, c in enumerate(chunks_tbl["columns"]) if c["name"].lower() in ["docnm_kwd", "docnm"]), None)
                        chunks_kb_idx = next((i for i, c in enumerate(chunks_tbl["columns"]) if c["name"].lower() in ["kb_id", "kb_id_kwd"]), None)
                        if chunks_did_idx is not None and chunks_dn_idx is not None:
                            chunks = []
                            for r in chunks_tbl["rows"]:
                                chunk = {"doc_id": r[chunks_did_idx], "docnm_kwd": r[chunks_dn_idx]}
                                row_dict = {chunks_tbl["columns"][i]["name"]: r[i] for i in range(len(chunks_tbl["columns"])) if i < len(r)}
                                kb_id = _chunk_kb_id_for_doc(row_dict, kb_ids, chunk["doc_id"])
                                if kb_id:
                                    chunk["kb_id"] = kb_id
                                elif chunks_kb_idx is not None:
                                    chunk["kb_id"] = r[chunks_kb_idx]
                                chunks.append(chunk)
                            # Build doc_aggs
                            doc_aggs = {}
                            for r in chunks_tbl["rows"]:
                                doc_id = r[chunks_did_idx]
                                doc_name = r[chunks_dn_idx]
                                if doc_id not in doc_aggs:
                                    doc_aggs[doc_id] = {"doc_name": doc_name, "count": 0}
                                doc_aggs[doc_id]["count"] += 1
                            doc_aggs_list = [{"doc_id": did, "doc_name": d["doc_name"], "count": d["count"]} for did, d in doc_aggs.items()]
                            logging.debug(f"use_sql: Returning aggregate answer with {len(chunks)} chunks from {len(doc_aggs)} documents")
                            return {"answer": answer, "reference": {"chunks": chunks, "doc_aggs": doc_aggs_list}, "prompt": sys_prompt}
                except Exception as e:
                    logging.warning(f"use_sql: Failed to fetch chunks: {e}")
            # Fallback: return answer without chunks
            return {"answer": answer, "reference": {"chunks": [], "doc_aggs": []}, "prompt": sys_prompt}
        # Fallback to table format for other cases
        return {"answer": "\n".join([columns, line, rows]), "reference": {"chunks": [], "doc_aggs": []}, "prompt": sys_prompt}

    docid_idx = list(docid_idx)[0]
    doc_name_idx = list(doc_name_idx)[0]
    doc_aggs = {}
    for r in tbl["rows"]:
        if r[docid_idx] not in doc_aggs:
            doc_aggs[r[docid_idx]] = {"doc_name": r[doc_name_idx], "count": 0}
        doc_aggs[r[docid_idx]]["count"] += 1

    result = {
        "answer": "\n".join([columns, line, rows]),
        "reference": {
            "chunks": [
                {
                    key: value
                    for key, value in {
                        "doc_id": r[docid_idx],
                        "docnm_kwd": r[doc_name_idx],
                        "kb_id": _chunk_kb_id_for_doc(
                            {tbl["columns"][i]["name"]: r[i] for i in range(len(tbl["columns"])) if i < len(r)},
                            kb_ids,
                            r[docid_idx],
                        ),
                    }.items()
                    if value
                }
                for r in tbl["rows"]
            ],
            "doc_aggs": [{"doc_id": did, "doc_name": d["doc_name"], "count": d["count"]} for did, d in doc_aggs.items()],
        },
        "prompt": sys_prompt,
    }
    if doc_engine == "gaussdb":
        gaussdb_text_to_sql.complete_reference_kb_ids(
            result,
            table_name,
            kb_ids,
            gaussdb_validator,
            settings.retriever.sql_retrieval,
        )
    logging.debug(f"use_sql: Returning answer with {len(result['reference']['chunks'])} chunks from {len(doc_aggs)} documents")
    return result


def clean_tts_text(text: str) -> str:
    if not text:
        return ""

    logging.debug("clean_tts_text BEFORE: %r", text)

    text = text.encode("utf-8", "ignore").decode("utf-8", "ignore")

    text = re.sub(r"[\x00-\x08\x0B-\x0C\x0E-\x1F\x7F]", "", text)

    emoji_pattern = re.compile(
        "[\U0001f600-\U0001f64f\U0001f300-\U0001f5ff\U0001f680-\U0001f6ff\U0001f1e0-\U0001f1ff\U00002700-\U000027bf\U0001f900-\U0001f9ff\U0001fa70-\U0001faff\U0001fad0-\U0001faff]+", flags=re.UNICODE
    )
    text = emoji_pattern.sub("", text)

    # Strip XML/SSML/HTML-like tags so the TTS engine does not hang on
    # unclosed or unknown markup (e.g. <abc> in empty_response).
    text = re.sub(r"<[^>]*>", "", text)

    # Fork (RC-242, invariant 257): line breaks stay, because they end a spoken piece (a Markdown line often has no
    # closing punctuation); other whitespace collapses. No length cap: `synthesize_text` speaks sentence by sentence.
    text = re.sub(r"[^\S\n]+", " ", text)
    text = re.sub(r" *\n\s*", "\n", text).strip()

    logging.debug("clean_tts_text AFTER: %r", text)
    return text


def tts(tts_mdl, text):
    if not tts_mdl or not text:
        return None
    text = clean_tts_text(text)
    if not text:
        return None
    return synthesize_text(tts_mdl, text)


async def _tts_async(tts_mdl, text):
    """Fork (RC-242, invariant 257): synthesis blocks for one provider call per sentence, so it runs off the event
    loop. With no model or no text, `tts` returns at once, so it is called inline (no thread hop). `to_thread`, not
    `thread_pool_exec`: a cancelled `thread_pool_exec` await still holds its task until the worker ends (RC-244,
    invariant 259), while a cancelled `to_thread` await releases it."""
    if not tts_mdl or not text:
        return tts(tts_mdl, text)
    return await asyncio.to_thread(tts, tts_mdl, text)


class _ThinkStreamState:
    def __init__(self) -> None:
        self.full_text = ""
        self.last_model_full = ""
        self.in_think = False
        self.answer_buffer = ""


def _trim_runaway_answer(text):
    """RC-144 U5: cut a generated answer back to its kept part when its visible part (after the last ``</think>``)
    ends in a runaway repetition. Returns ``(text, (kept, period) | None)``. Error replies pass through whole."""
    if not isinstance(text, str) or text.startswith("**ERROR**"):
        return text, None
    head, sep, visible = text.rpartition("</think>")
    trimmed, hit = trim_runaway(visible)
    if hit is None:
        return text, None
    trace_record("answer.repetition_stopped", kept=hit[0], period=hit[1], raw=len(visible))
    logging.warning("answer.repetition_stopped: kept %d of %d chars (period %d)", hit[0], len(visible), hit[1])
    return head + sep + trimmed, hit


def _extract_visible_answer(text: str) -> str:
    text = text or ""
    if "</think>" not in text:
        return re.sub(r"</?think>", "", text)

    thought, answer = text.rsplit("</think>", 1)
    thought = re.sub(r"</?think>", "", thought).strip()
    answer = re.sub(r"</?think>", "", answer)
    if not thought:
        return answer
    # Blank line after </think>: the frontend converts the think block to a
    # <details> element, and without a separating blank line react-markdown
    # glues the element to whatever follows — pipe tables silently collapse.
    return f"<think>{thought}</think>\n\n{answer.lstrip()}"


async def _stream_with_think_delta(stream_iter, min_tokens: int = 16):
    """The events of ``_think_delta_events``; ``stream_iter`` (a fresh model stream every caller hands over) is closed
    when this stops, so a consumer's close reaches the provider at once and under the stream's call-kind label
    (``_KindScopedStream.aclose``; invariant 245)."""
    try:
        async with aclosing(_think_delta_events(stream_iter, min_tokens)) as events:
            async for event in events:
                yield event
    finally:
        close = getattr(stream_iter, "aclose", None)
        if close is not None:
            await close()


async def _think_delta_events(stream_iter, min_tokens: int):
    state = _ThinkStreamState()

    def _emit_text(section: str, text: str):
        if not text:
            return None
        if section == "think":
            return text
        state.answer_buffer += text
        if num_tokens_from_string(state.answer_buffer) >= min_tokens:
            out = state.answer_buffer
            state.answer_buffer = ""
            return out
        return None

    def _flush_answer_buffer():
        if not state.answer_buffer:
            return None
        out = state.answer_buffer
        state.answer_buffer = ""
        return out

    async for chunk in stream_iter:
        if not chunk:
            continue
        if chunk.startswith(state.last_model_full):
            new_part = chunk[len(state.last_model_full) :]
            state.last_model_full = chunk
        else:
            new_part = chunk
            state.last_model_full += chunk
        if not new_part:
            continue
        state.full_text += new_part
        pending = new_part

        while pending:
            open_idx = pending.find("<think>")
            close_idx = pending.find("</think>")

            if open_idx == -1 and close_idx == -1:
                piece = re.sub(r"</?think>", "", pending or "")
                if piece:
                    section = "think" if state.in_think else "answer"
                    out = _emit_text(section, piece)
                    if out is not None:
                        yield ("text", out, state)
                break

            if open_idx != -1 and (close_idx == -1 or open_idx < close_idx):
                before = pending[:open_idx]
                if before:
                    piece = re.sub(r"</?think>", "", before or "")
                    section = "think" if state.in_think else "answer"
                    out = _emit_text(section, piece)
                    if out is not None:
                        yield ("text", out, state)
                pending = pending[open_idx + len("<think>") :]
                if not state.in_think:
                    answer_piece = _flush_answer_buffer()
                    if answer_piece is not None:
                        yield ("text", answer_piece, state)
                    state.in_think = True
                    yield ("marker", "<think>", state)
                continue

            before = pending[:close_idx]
            after = pending[close_idx + len("</think>") :]
            if before:
                piece = re.sub(r"</?think>", "", before or "")
                section = "think" if state.in_think else "answer"
                out = _emit_text(section, piece)
                if out is not None:
                    yield ("text", out, state)
            after_visible = re.sub(r"</?think>", "", after or "")
            if state.in_think:
                state.in_think = False
                yield ("marker", "</think>", state)
            pending = after_visible
            continue

    if state.answer_buffer:
        yield ("text", state.answer_buffer, state)
        state.answer_buffer = ""


async def async_ask(question, kb_ids, tenant_id, chat_llm_name=None, search_config=None, search_id=None):
    search_config = search_config or {}
    doc_ids = search_config.get("doc_ids")
    if doc_ids:
        doc_ids = [doc_id for doc_id in doc_ids if doc_id]
    else:
        doc_ids = None
    rerank_mdl = None
    kb_ids = search_config.get("kb_ids", kb_ids)
    chat_llm_name = search_config.get("chat_id", chat_llm_name)
    rerank_id = search_config.get("rerank_id", "")
    tenant_rerank_id = search_config.get("tenant_rerank_id")
    meta_data_filter = search_config.get("meta_data_filter")
    include_reference_metadata, metadata_fields = _resolve_reference_metadata(search_config)

    kbs = KnowledgebaseService.get_by_ids(kb_ids)
    if not kbs:
        if not kb_ids:
            error = "**ERROR**: No KB selected"
        else:
            error = "**ERROR**: The selected KB is not valid"
        yield {"answer": error, "reference": {}, "final": True}
        return

    is_knowledge_graph = all([kb.parser_id == ParserType.KG for kb in kbs])
    retriever = settings.retriever if not is_knowledge_graph else settings.kg_retriever
    embd_owner_tenant_id = kbs[0].tenant_id
    tenant_embedding_list = list({kb.tenant_embd_id for kb in kbs if getattr(kb, "tenant_embd_id", None)})
    embedding_list = list({kb.embd_id for kb in kbs if getattr(kb, "embd_id", None)})
    if len(tenant_embedding_list) > 1 or (not tenant_embedding_list and len(embedding_list) > 1):
        raise Exception("**ERROR**: Knowledge bases use different embedding models.")
    embd_model_config = _resolve_shared_kb_model_config(
        kbs,
        embd_owner_tenant_id,
        model_type=LLMType.EMBEDDING,
        tenant_id_attr="tenant_embd_id",
        name_attr="embd_id",
        label="embedding",
    )
    if not embd_model_config:
        raise LookupError("Embedding model not found for async_ask")
    embd_mdl = LLMBundle(embd_owner_tenant_id, embd_model_config)

    if chat_llm_name:
        chat_model_config = get_model_config_by_type_and_name(tenant_id, LLMType.CHAT, chat_llm_name)
    else:
        chat_model_config = get_tenant_default_model_by_type(tenant_id, LLMType.CHAT)
    chat_mdl = LLMBundle(tenant_id, chat_model_config)
    rerank_model_config = _resolve_model_config_binding(
        tenant_id,
        LLMType.RERANK,
        rerank_id,
        tenant_rerank_id,
    )
    if rerank_model_config:
        rerank_mdl = LLMBundle(tenant_id, rerank_model_config)
    max_tokens = chat_mdl.max_length
    tenant_ids = list(dict.fromkeys(kb.tenant_id for kb in kbs))  # request order, not hash order (F-Q-10)

    if meta_data_filter:
        doc_ids = await apply_meta_data_filter(
            meta_data_filter,
            None,
            question,
            chat_mdl,
            doc_ids,
            kb_ids=kb_ids,
            metas_loader=lambda: DocMetadataService.get_flatted_meta_by_kbs(kb_ids),
        )

    vector_similarity_weight = search_config.get("vector_similarity_weight", 0.3)
    try:
        full_text_weight = 1 - vector_similarity_weight
    except TypeError:
        full_text_weight = None
    logger.debug(
        "Search async_ask retrieval weight: search_id=%s tenant_id=%s kb_count=%s vector_similarity_weight=%s full_text_weight=%s",
        search_id,
        tenant_id,
        len(kb_ids),
        vector_similarity_weight,
        full_text_weight,
    )

    kbinfos = await retriever.retrieval(
        question=question,
        embd_mdl=embd_mdl,
        tenant_ids=tenant_ids,
        kb_ids=kb_ids,
        page=1,
        page_size=12,
        similarity_threshold=search_config.get("similarity_threshold", 0.1),
        vector_similarity_weight=vector_similarity_weight,
        knn_top_k=search_config.get("top_k", 1024),
        doc_ids=doc_ids,
        aggs=True,
        rerank_mdl=rerank_mdl,
        rank_feature=label_question(question, kbs),
        trace_id=search_id,
        rerank_candidates_count=search_config.get("rerank_candidates_count", 100),
    )
    if include_reference_metadata:
        logging.debug(
            "reference_metadata enrichment enabled for async_ask: chunk_count=%d metadata_fields=%s",
            len(kbinfos.get("chunks", [])),
            metadata_fields,
        )
        _enrich_chunks_with_document_metadata(kbinfos.get("chunks", []), metadata_fields)

    ask_wrap = counted_prompt_tokens(PROMPT_JINJA_ENV.from_string(ASK_SUMMARY).render(knowledge=""))
    ask_other = counted_prompt_tokens(question or "") + ask_wrap
    ask_budget = derive_prompt_budget(
        max_tokens,
        ask_other,
        output_reserve=0,
        observed_ratio=observed_prompt_ratio(getattr(chat_mdl, "model_name", "")),
    )
    knowledges, prompt_chunks = kb_prompt(
        kbinfos,
        ask_budget,
        return_chunks=True,
        separator="\n",
        budget_is_exact=True,
    )
    sys_prompt = PROMPT_JINJA_ENV.from_string(ASK_SUMMARY).render(knowledge="\n".join(knowledges))

    msg = [{"role": "user", "content": question}]

    async def decorate_answer(answer):
        nonlocal knowledges, kbinfos, sys_prompt, prompt_chunks
        # Main retrieval no longer ships chunk vectors back from ES. Pull
        # them on demand for the chunks we are about to cite.
        await _hydrate_chunk_vectors(retriever, kbinfos.get("chunks", []), tenant_ids, kb_ids)
        answer, idx = retriever.insert_citations(answer, [citation_text_for_chunk(ck) for ck in prompt_chunks], [ck.get("vector", []) for ck in prompt_chunks],
                                                 embd_mdl, tkweight=0.7, vtweight=0.3)
        idx = set([prompt_chunks[int(i)]["doc_id"] for i in idx])
        recall_docs = [d for d in kbinfos["doc_aggs"] if d["doc_id"] in idx]
        if not recall_docs:
            recall_docs = kbinfos["doc_aggs"]
        refs = deepcopy(kbinfos)
        refs["chunks"] = deepcopy(prompt_chunks)
        refs["doc_aggs"] = recall_docs
        refs = sanitize_reference_for_persistence(refs)

        answer = _normalize_markdown_structure(answer)

        if answer.lower().find("invalid key") >= 0 or answer.lower().find("invalid api") >= 0:
            answer += " Please set LLM API-Key in 'User Setting -> Model Providers -> API-Key'"
        refs["chunks"] = chunks_format(refs)
        return {"answer": answer, "reference": refs}

    gen_conf = resolve_llm_setting(search_config.get("llm_setting"))
    if "parameter" in gen_conf:
        del gen_conf["parameter"]
    stream_iter = chat_mdl.async_chat_streamly_delta(sys_prompt, msg, gen_conf, stop_on_repetition=True)
    last_state = None
    async with aclosing(_stream_with_think_delta(stream_iter)) as think_stream:  # invariant 245
        async for kind, value, state in think_stream:
            last_state = state
            if kind == "marker":
                flags = {"start_to_think": True} if value == "<think>" else {"end_to_think": True}
                yield {"answer": "", "reference": {}, "final": False, **flags}
                continue
            yield {"answer": value, "reference": {}, "final": False}
    full_answer = last_state.full_text if last_state else ""
    full_answer, runaway = _trim_runaway_answer(full_answer)
    final = await decorate_answer(_extract_visible_answer(full_answer))
    if runaway is not None:  # RC-144 U6
        final["answer"] = f"{final['answer'].rstrip()}\n\n{render_repetition_notice()}"
    final["final"] = True
    yield final


async def gen_mindmap(question, kb_ids, tenant_id, search_config={}):
    meta_data_filter = search_config.get("meta_data_filter", {})
    doc_ids = search_config.get("doc_ids")
    if doc_ids:
        doc_ids = [doc_id for doc_id in doc_ids if doc_id]
    else:
        doc_ids = None
    rerank_id = search_config.get("rerank_id", "")
    rerank_mdl = None
    kbs = KnowledgebaseService.get_by_ids(kb_ids)
    if not kbs:
        return {"error": "No KB selected"}
    tenant_ids = list(dict.fromkeys(kb.tenant_id for kb in kbs))  # request order, not hash order (F-Q-10)
    embd_owner_tenant_id = kbs[0].tenant_id
    embd_model_config = _resolve_shared_kb_model_config(
        kbs,
        embd_owner_tenant_id,
        model_type=LLMType.EMBEDDING,
        tenant_id_attr="tenant_embd_id",
        name_attr="embd_id",
        label="embedding",
    )
    embd_mdl = LLMBundle(embd_owner_tenant_id, embd_model_config)
    chat_id = search_config.get("chat_id", "")
    if chat_id:
        chat_model_config = resolve_model_config(tenant_id, LLMType.CHAT, chat_id)
    else:
        chat_model_config = get_tenant_default_model_by_type(tenant_id, LLMType.CHAT)
    chat_mdl = LLMBundle(tenant_id, chat_model_config)
    if rerank_id:
        rerank_model_config = get_model_config_from_provider_instance(tenant_id, LLMType.RERANK, rerank_id)
    rerank_model_config = _resolve_model_config_binding(
        tenant_id,
        LLMType.RERANK,
        rerank_id,
        search_config.get("tenant_rerank_id"),
    )
    if rerank_model_config:
        rerank_mdl = LLMBundle(tenant_id, rerank_model_config)

    if meta_data_filter:
        doc_ids = await apply_meta_data_filter(
            meta_data_filter,
            None,
            question,
            chat_mdl,
            doc_ids,
            kb_ids=kb_ids,
            metas_loader=lambda: DocMetadataService.get_flatted_meta_by_kbs(kb_ids),
        )

    ranks = await settings.retriever.retrieval(
        question=question,
        embd_mdl=embd_mdl,
        tenant_ids=tenant_ids,
        kb_ids=kb_ids,
        page=1,
        page_size=12,
        similarity_threshold=search_config.get("similarity_threshold", 0.2),
        vector_similarity_weight=search_config.get("vector_similarity_weight", 0.3),
        knn_top_k=search_config.get("top_k", 1024),
        doc_ids=doc_ids,
        aggs=False,
        rerank_mdl=rerank_mdl,
        rank_feature=label_question(question, kbs),
        rerank_candidates_count=search_config.get("rerank_candidates_count", 100),
    )
    mindmap = MindMapExtractor(chat_mdl)
    mind_map = await mindmap([c["content_with_weight"] for c in ranks["chunks"]])
    return mind_map.output


def _render_reasoning_system_prompt(dialog, prompt_config: dict, kwargs: dict) -> str:
    """Render the dialog-level system prompt for the reasoning agent path.

    Mirrors the substitutions ``async_chat`` performs for the non-reasoning path
    so that configured system prompts are honored when reasoning is enabled.
    The ``{knowledge}`` placeholder is defaulted to an empty string because the
    agentic graph supplies retrieved evidence through its own evidence block.
    """
    system = prompt_config.get("system", "")
    if not system:
        return ""

    sys_date = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    kwargs["date"] = sys_date

    param_keys = [p["key"] for p in prompt_config.get("parameters", [])]
    if dialog.kb_ids and "knowledge" not in param_keys and "{knowledge}" in system:
        param_keys.append("knowledge")
        kwargs.setdefault("knowledge", "")

    for p in prompt_config.get("parameters", []):
        if p["key"] == "knowledge":
            continue
        if p["key"] not in kwargs and not p["optional"]:
            raise KeyError("Miss parameter: " + p["key"])
        if p["key"] not in kwargs:
            system = system.replace("{%s}" % p["key"], " ")

    fmt_kwargs = dict(kwargs)
    fmt_kwargs.setdefault("knowledge", "")
    return system.format(**fmt_kwargs)


def message_has_image_attachments(message: dict) -> bool:
    """True when the message carries at least one image attachment.

    Covers both shapes the web client sends: file dicts with a ``mime_type``
    produced by the upload flow, and legacy pre-resolved ``data:`` URI
    strings. The detection mirrors the fetch path — ``FileService.get_files``
    classifies images by a substring ``image`` match on ``mime_type`` and
    ``split_file_attachments`` treats every ``data:`` URI as an image — so
    the routing decision never disagrees with what the pipeline fetches.
    """
    files = message.get("files") or []
    if isinstance(files, dict):
        files = [files]
    if not isinstance(files, list):
        return False
    for f in files:
        if isinstance(f, dict):
            if "image" in str(f.get("mime_type") or ""):
                return True
        elif isinstance(f, str) and f.strip().startswith("data:"):
            return True
    return False


def _resolve_dialog_chat_model_types(dialog) -> list[str]:
    """Enrolled model types of the chat model the dialog will actually use.

    Mirrors the chat-model resolution in ``get_models``/``async_chat``: a
    tenant-level override that can serve as a chat model wins over the
    dialog's ``llm_id``, and an empty ``llm_id`` falls back to the tenant's
    default chat model. Unresolvable references yield an empty list.
    """
    tenant_id = getattr(dialog, "tenant_id", "")
    llm_id = getattr(dialog, "llm_id", "") or ""
    tenant_llm_id = getattr(dialog, "tenant_llm_id", "") or ""
    if llm_id:
        try:
            llm_types = resolve_model_type(tenant_id, llm_id)
        except LookupError:
            llm_types = []
        if tenant_llm_id:
            try:
                override_types = resolve_model_type(tenant_id, tenant_llm_id)
            except LookupError:
                override_types = []
            # The override replaces the chat model only when it is enrolled
            # as one (the same check get_model_config_by_id applies).
            if "chat" in override_types:
                return override_types
        return llm_types
    exist, tenant = TenantService.get_by_id(tenant_id)
    if not exist:
        return []
    default_ref = (getattr(tenant, "tenant_llm_id", "") or "") or getattr(tenant, "llm_id", "")
    if not default_ref:
        return []
    try:
        return resolve_model_type(tenant_id, default_ref)
    except LookupError:
        return []


def dialog_model_vision_capable(dialog) -> bool:
    """True when the chat model the dialog will use is enrolled as
    vision-capable (``ModelTypeBinary.VISION`` bit). Unresolvable models are
    conservatively treated as text-only."""
    return "vision" in _resolve_dialog_chat_model_types(dialog)


async def rag_agent(dialog, messages, stream=True, **kwargs):
    prompt_config = dialog.prompt_config or {}
    assert messages[-1]["role"] == "user", "The last content of this conversation is not from user."
    if not reasoning_enabled(prompt_config, kwargs):
        async for ans in async_chat(dialog, messages, stream, **kwargs):
            yield ans
        return
    # The agentic loop below composes the final answer from retrieval results
    # only: the terminal `rag` tool streams the inner graph's cited answer, so
    # an image attached to the question can never influence it. When the chat
    # model is vision-capable and the user attached images, answer through
    # async_chat instead — it embeds the images into the model messages and
    # still retrieves from the KBs and adds citations.
    if message_has_image_attachments(messages[-1]) and dialog_model_vision_capable(dialog):
        logging.info("rag_agent: vision-capable model with image attachments; routing to async_chat so the model sees the images")
        async for ans in async_chat(dialog, messages, stream, **kwargs):
            yield ans
        return
    # Fork get_models also returns the vision reranker; the agentic loop does not use it.
    kbs, embd_mdl, rerank_mdl, chat_mdl, tts_mdl, _vision_rerank_mdl = get_models(dialog)

    # Agentic RAG depends on the outer model being able to call the bound
    # ``rag`` tool. Models without tool-calling support would otherwise receive
    # only the router prompt and could answer from their own knowledge without
    # ever running retrieval. Reuse the regular RAG path for those models so
    # the configured knowledge base and citation flow remain authoritative.
    if not getattr(chat_mdl, "is_tools", False):
        logging.info("LLM does not support tool calls; falling back to regular RAG chat")
        fallback_kwargs = dict(kwargs)
        if isinstance(fallback_kwargs.get("doc_ids"), list):
            fallback_kwargs["doc_ids"] = ",".join(str(doc_id) for doc_id in fallback_kwargs["doc_ids"] if doc_id)
        async for ans in async_chat(dialog, messages, stream, **fallback_kwargs):
            yield ans
        return

    model_type = chat_mdl.model_config["model_type"]
    factory = chat_mdl.model_config.get("llm_factory", "") if chat_mdl.model_config else ""
    text_attachments_content, image_attachments, image_files = get_files_content(messages[-1], model_type)
    agent_messages = [{k: deepcopy(v) for k, v in m.items() if k in LLM_MESSAGE_FIELDS} for m in messages]
    if text_attachments_content and agent_messages:
        agent_messages[-1]["content"] += text_attachments_content
    if model_type == "chat" and image_attachments:
        if dialog_model_vision_capable(dialog):
            convert_last_user_msg_to_multimodal(agent_messages, image_attachments, factory)
        else:
            # Text-only chat models reject image content blocks at the
            # provider (e.g. Zhipu GLM error 1210: messages.content.type
            # only allows 'text'); answer from the text alone instead.
            logging.info("rag_agent: dropping image attachments for text-only chat model")
    use_web_search = _should_use_web_search(prompt_config, kwargs.get("internet"))
    logging.debug("web_search kb=%s configured=%s internet=%r enabled=%s", bool(dialog.kb_ids), has_web_search_provider(prompt_config), kwargs.get("internet"), use_web_search)
    tenant_ids = list(dict.fromkeys(kb.tenant_id for kb in kbs))  # request order, not hash order (F-Q-10)
    # "reasoning" arrives as "1".."4" mapping to the ordered THINKING_MODES
    # (low, medium, high, ultra); fall back to "medium" on anything else.
    from rag.advanced_rag.harness.config import THINKING_MODES

    _mode_labels = list(THINKING_MODES.keys())
    try:
        _n = int(str(kwargs.get("reasoning")).strip())
        thinking_mode = _mode_labels[_n - 1] if 1 <= _n <= len(_mode_labels) else "medium"
    except (TypeError, ValueError):
        thinking_mode = "medium"

    gen_conf = dialog.llm_setting or {}
    doc_scope = None
    if "doc_ids" in kwargs:
        if isinstance(kwargs["doc_ids"], str):
            doc_scope = [doc_id for doc_id in kwargs["doc_ids"].split(",") if doc_id]
        elif isinstance(kwargs["doc_ids"], list):
            doc_scope = [doc_id for doc_id in kwargs["doc_ids"] if doc_id]
    if "doc_ids" in messages[-1]:
        doc_scope = [doc_id for doc_id in messages[-1]["doc_ids"] if doc_id]
    if dialog.meta_data_filter:
        doc_scope = await apply_meta_data_filter(
            dialog.meta_data_filter,
            None,
            messages[-1].get("content", ""),
            chat_mdl,
            doc_scope,
            kb_ids=dialog.kb_ids,
            metas_loader=lambda: DocMetadataService.get_flatted_meta_by_kbs(dialog.kb_ids),
        )

    rag_tools = RAGTools(
        tenant_ids,
        chat_mdl,
        embed_mdl=embd_mdl,
        kb_ids=dialog.kb_ids,
        web_search=create_web_search_provider(prompt_config) if use_web_search else None,
        meta_data_filter=dialog.meta_data_filter,
        doc_scope=doc_scope,
        empty_response=prompt_config.get("empty_response", ""),
        do_refer=False,
        thinking_mode=thinking_mode,
        text_attachments_content=text_attachments_content,
        system_prompt=_render_reasoning_system_prompt(dialog, prompt_config, kwargs),
        similarity_threshold=dialog.similarity_threshold,
        vector_similarity_weight=dialog.vector_similarity_weight,
        top_n=dialog.top_n,
        rerank_candidates_count=dialog.rerank_candidates_count,
        top_k=dialog.top_k,
    )

    async def decorate_answer(answer):
        nonlocal rag_tools, messages

        refs = []
        ans = answer.split("</think>")
        think = ""
        if len(ans) == 2:
            think = ans[0] + "</think>"
            answer = ans[1]

        idx = set([])
        normalized_answer = normalize_arabic_digits(answer) or ""
        for match in CITATION_MARKER_PATTERN.finditer(normalized_answer):
            i = int(match.group(1))
            if i < len(rag_tools.kbinfos["chunks"]):
                idx.add(i)

        answer, idx = repair_bad_citation_formats(answer, rag_tools.kbinfos, idx)

        doc_ids = set()
        for citation in idx:
            try:
                chunk_index = int(citation)
            except (TypeError, ValueError):
                if citation:
                    doc_ids.add(str(citation))
                continue
            if 0 <= chunk_index < len(rag_tools.kbinfos["chunks"]):
                doc_id = rag_tools.kbinfos["chunks"][chunk_index].get("doc_id")
                if doc_id:
                    doc_ids.add(doc_id)

        recall_docs = [d for d in rag_tools.kbinfos["doc_aggs"] if d["doc_id"] in doc_ids]
        if not recall_docs:
            recall_docs = rag_tools.kbinfos["doc_aggs"]
        rag_tools.kbinfos["doc_aggs"] = recall_docs

        refs = deepcopy(rag_tools.kbinfos) if doc_ids else []
        for c in refs.get("chunks", []) if isinstance(refs, dict) else []:
            if c.get("vector"):
                del c["vector"]

        if answer.lower().find("invalid key") >= 0 or answer.lower().find("invalid api") >= 0:
            answer += " Please set LLM API-Key in 'User Setting -> Model providers -> API-Key'"

        return {"answer": think + answer, "reference": refs, "prompt": "", "created_at": time.time()}

    # The agentic-search graph composes the final cited answer itself, so we
    # stream its tokens straight to the client instead of relaying a tool
    # result through a second outer-LLM pass.

    chat_mdl.bind_tools(None, rag_tools.tools)
    # `rag` composes the full cited answer itself, so treat it as terminal: once
    # the model calls it, stream its result and stop — otherwise the model would
    # have to relay the (citation-bearing) answer through another round, which
    # small models mangle or drop, so the client receives nothing.
    if getattr(chat_mdl, "mdl", None) is not None:
        chat_mdl.mdl.terminal_tools = {"rag"}
    if stream:
        # Surface the outer model's reasoning, agent progress logs, and the
        # final-answer model's reasoning as one continuous think block. The
        # final answer itself is emitted from the inner graph's own deltas.
        from rag.advanced_rag.think_log import context_with_think_log_sink, install_think_log_handler

        install_think_log_handler()
        event_queue: asyncio.Queue = asyncio.Queue()
        loop = asyncio.get_running_loop()

        def _log_sink(msg):
            try:
                loop.call_soon_threadsafe(event_queue.put_nowait, ("log", msg))
            except RuntimeError:
                pass

        def _answer_sink(delta, is_think=False):
            if delta:
                event_queue.put_nowait(("inner_think" if is_think else "answer", delta))

        def _tool_started_sink():
            event_queue.put_nowait(("tool_started",))

        rag_tools.answer_sink = _answer_sink
        rag_tools.tool_started_sink = _tool_started_sink

        # Round-3 review r1 P1: the streamed outer request may answer with citations itself, so it sends no
        # penalties either, like the non-stream branch below (RC-26).
        stream_gen_conf, stream_removed_penalties = strip_answer_penalties(gen_conf)
        if stream_removed_penalties:
            _log_stripped_answer_penalties(stream_removed_penalties)

        async def _drive_stream():
            try:
                if model_type == "chat":
                    stream_iter = chat_mdl.async_chat_streamly_delta(rag_tools.sys_prompt(), agent_messages, stream_gen_conf)
                else:
                    stream_iter = chat_mdl.async_chat_streamly_delta(rag_tools.sys_prompt(), agent_messages, stream_gen_conf, images=image_files)
                async for kind, value, state in _stream_with_think_delta(stream_iter):
                    event_queue.put_nowait(("stream", kind, value, state.in_think if state is not None else False))
            except Exception:
                logging.exception("rag_agent: agentic stream failed")
            finally:
                loop.call_soon_threadsafe(event_queue.put_nowait, ("stream_done",))

        # RC-265: the sink is active only in the drive task's own context. This generator's
        # consumer context is never changed, so a close from another task leaves nothing installed.
        drive = asyncio.create_task(_drive_stream(), context=context_with_think_log_sink(_log_sink))
        answer_deltas = []
        answer_started = False
        think_closed = False
        outer_tool_started = False
        pending_outer_text = []
        post_tool_outer_text = []

        async def _close_think_and_flush_answer():
            nonlocal answer_started, think_closed
            if not think_closed:
                yield {"answer": "", "reference": {}, "audio_binary": None, "final": False, "end_to_think": True}
                think_closed = True
            if not answer_started:
                answer_started = True
                for delta in answer_deltas:
                    yield {"answer": delta, "reference": {}, "audio_binary": await _tts_async(tts_mdl, delta), "final": False}

        try:
            # The outer model emits this as a synthetic <think> token while it
            # invokes the terminal tool.  Make it part of the single progress
            # block instead of forwarding its marker separately.
            yield {"answer": "", "reference": {}, "audio_binary": None, "final": False, "start_to_think": True}
            while True:
                item = await event_queue.get()
                if item[0] == "log":
                    if think_closed:
                        continue
                    yield {"answer": item[1] + "\n", "reference": {}, "audio_binary": None, "final": False}
                    continue
                if item[0] == "tool_started":
                    outer_tool_started = True
                    for value in pending_outer_text:
                        yield {"answer": value, "reference": {}, "audio_binary": None, "final": False}
                    pending_outer_text.clear()
                    continue
                if item[0] == "answer":
                    if not answer_started:
                        async for output in _close_think_and_flush_answer():
                            yield output
                    answer_deltas.append(item[1])
                    yield {"answer": item[1], "reference": {}, "audio_binary": await _tts_async(tts_mdl, item[1]), "final": False}
                    continue
                if item[0] == "inner_think":
                    if think_closed:
                        continue
                    value = re.sub(r"</?think>", "", item[1])
                    if value:
                        yield {"answer": value, "reference": {}, "audio_binary": None, "final": False}
                    continue
                if item[0] == "stream_done":
                    # Invariant 194 (review r1 #3): when no `rag` call streamed an answer (an empty result gets
                    # another model round), the outer text after the tool round is the model's own answer.
                    unanswered_outer_text = post_tool_outer_text if outer_tool_started and not answer_deltas else []
                    if (not outer_tool_started and pending_outer_text) or unanswered_outer_text:
                        async for output in _close_think_and_flush_answer():
                            yield output
                        for value in pending_outer_text if not outer_tool_started else unanswered_outer_text:
                            answer_deltas.append(value)
                            yield {"answer": value, "reference": {}, "audio_binary": await _tts_async(tts_mdl, value), "final": False}
                        pending_outer_text.clear()
                    break
                _, kind, value, in_think = item
                if kind != "text" or not value:
                    # The outer model's think markers are folded into the one
                    # block opened above; they must not create extra markers.
                    continue

                # Forward outer-model thinking text, including any tail that
                # arrives after the research-complete log.  The state tells us
                # whether this is still inside the model's think section.
                # Once that section is closed and the terminal tool has
                # started, subsequent text is the aggregate tool result: it is
                # kept aside and used only when no `rag` call answered.
                if in_think:
                    value = re.sub(r"</?think>", "", value)
                    if value:
                        yield {"answer": value, "reference": {}, "audio_binary": None, "final": False}
                elif outer_tool_started:
                    value = re.sub(r"</?think>", "", value)
                    if value:
                        post_tool_outer_text.append(value)
                elif not outer_tool_started:
                    # Some providers omit explicit reasoning metadata and
                    # emit plain text before the tool call. Keep it pending
                    # until we know whether a tool call or a direct answer
                    # follows, so a direct answer is not left in <think>.
                    value = re.sub(r"</?think>", "", value)
                    if value:
                        pending_outer_text.append(value)
            if not think_closed:
                async for output in _close_think_and_flush_answer():
                    yield output
        finally:
            # RC-244 (invariant 259): a drive inside thread_pool_exec settles only
            # when its worker ends; a cancel aimed at the consumer during that wait
            # propagates instead of being swallowed with the drive's own cancel.
            try:
                await cancel_and_wait(drive)
            except Exception:
                logging.exception("rag_agent: drive task error")

        answer_text = "".join(answer_deltas)
        final = await decorate_answer(answer_text)
        final["final"] = True
        final["answer"] = ""
        final["audio_binary"] = None
        yield final
    else:
        # The outer model may answer with citations itself (no tool call), so this request sends no penalties
        # either (RC-26).
        outer_gen_conf, removed_penalties = strip_answer_penalties(gen_conf)
        if removed_penalties:
            _log_stripped_answer_penalties(removed_penalties)
        # Invariant 194: the terminal short-circuit returns the answer of the `rag` call that ended the loop
        # (RAGTools.rag returns the composed answer unchanged); a failed or empty call gets another model round.
        if model_type == "chat":
            answer = await chat_mdl.async_chat(rag_tools.sys_prompt(), agent_messages, outer_gen_conf)
        else:
            answer = await chat_mdl.async_chat(rag_tools.sys_prompt(), agent_messages, outer_gen_conf, images=image_files)
        user_content = agent_messages[-1].get("content", "[content not available]")
        logging.debug("User: {}|Assistant: {}".format(user_content, answer))
        res = await decorate_answer(answer)
        res["audio_binary"] = await _tts_async(tts_mdl, answer)
        yield res
    return
