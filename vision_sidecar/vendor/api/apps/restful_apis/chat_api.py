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

import asyncio
import json
import logging
import math
import os
import re
import tempfile
import time
from copy import deepcopy
from types import SimpleNamespace

from quart import Response, g, request
from werkzeug.exceptions import BadRequest

from api.apps import AUTH_API, AUTH_BETA, current_user, login_required
from api.apps.restful_apis._generation_params import merge_generation_config, pop_generation_config
from api.db.joint_services.tenant_model_service import (
    get_api_key,
    get_composite_model_name_by_id,
    get_model_config_by_id,
    get_model_config_from_provider_instance,
    get_tenant_default_model_by_type,
    resolve_model_config,
    resolve_model_id,
)
from api.db.services.chunk_feedback_service import ChunkFeedbackService
from api.db.services.conversation_service import ConversationService, structure_answer
from api.db.services.eval_feedback_service import append_citation_feedback, build_citation_feedback_entry, build_direct_feedback_entry
from api.db.services.dialog_service import DialogService, _extract_visible_answer, async_chat, gen_mindmap, rag_agent
from api.db.services.knowledgebase_service import KnowledgebaseService, validate_dataset_embedding_models
from api.db.services.llm_service import LLMBundle, resolve_llm_setting
from api.db.services.search_service import SearchService
from api.db.services.user_service import TenantService, UserTenantService
from api.utils.api_utils import (
    check_duplicate_ids,
    get_data_error_result,
    get_json_result,
    get_request_json,
    server_error_response,
    validate_request,
)
from api.utils.chat_request_refusals import refused_client_chat_keys, refused_client_chat_keys_message
from api.utils.pagination_utils import validate_rest_api_ids, validate_rest_api_page, validate_rest_api_page_size, DEFAULT_PAGE, DEFAULT_PAGE_SIZE
from common.constants import LLMType, RetCode, StatusEnum
from common import settings
from common.liveness import liveness_reporter
from common.misc_utils import get_uuid, thread_pool_exec
from rag.prompts.generator import chunks_format
from rag.prompts.template import load_prompt


def _sanitize_json_floats(obj):
    """Replace NaN/Infinity floats with None so the result is RFC 8259 JSON.

    `json.dumps` emits the literal tokens `NaN`/`Infinity` by default
    (allow_nan=True). Those tokens are valid Python JSON output but invalid
    per the JSON spec, and downstream proxies / Go consumers reject the
    response with `failed to encode response: json: unsupported value: NaN`
    (fixes #15245). Retrieval scores (similarity, vector_similarity,
    term_similarity) can become NaN when an aggregation runs over an empty
    set or when a similarity denominator is zero, so the chat completions
    stream is the realistic trigger.

    `isinstance(obj, float)` alone catches Python float and numpy.float64
    (a float subclass) but misses numpy.float32 / numpy.float16 and any
    other duck-typed numeric. Probe via math.isnan/isinf in a try/except
    so any object math can evaluate gets sanitized — without changing
    upstream callers like chunks_format or rag/nlp/search.py.
    """
    try:
        if math.isnan(obj) or math.isinf(obj):
            return None
    except TypeError:
        pass
    if isinstance(obj, dict):
        return {k: _sanitize_json_floats(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_sanitize_json_floats(v) for v in obj]
    if isinstance(obj, tuple):
        return tuple(_sanitize_json_floats(v) for v in obj)
    return obj


# Detached chat-completion generation. The generator runs in its own asyncio task so it
# finishes and PERSISTS the answer even if the client disconnects mid-stream (e.g. the user
# navigates to another chat/module). We keep a strong reference here so the task isn't
# garbage-collected — and therefore cancelled — once the request handler returns; each task
# discards itself on completion. The sentinel marks end-of-stream on the SSE relay queue.
_PENDING_COMPLETION_TASKS: set = set()
_STREAM_DONE = object()
# Emit an SSE comment when the generator stays silent this long, so proxies
# and clients do not cut the idle connection (vision grounding can run for
# minutes without producing a byte).
_SSE_KEEPALIVE_INTERVAL_SECONDS = float(os.environ.get("SSE_KEEPALIVE_INTERVAL_SECONDS", "15"))
def _default_sse_idle_timeout(llm_setting: dict | None = None) -> float:
    """The longest a LIVE producer may legitimately stay silent.

    The producer here is the in-process answer generator, not an upstream relay:
    the keepalive frames are emitted by THIS relay, so they are no evidence that
    the producer is alive and they do not reset this bound.

    Invariant 199: the producer reports liveness after every unit of silent work
    (an LLM bundle call, each failed provider attempt and its back-off, a
    retrieval; `common/liveness.py`), and the relay counts a report as activity.
    So the bound covers ONE unit. A stream read inside a non-stream call (the
    guarded answer attempt, the qwq branch) reports per decoded chunk, and tool
    rounds report per reply and per tool batch (RC-243, invariant 258), so
    there the unit is the gap between reports. The units with a ceiling are a provider
    attempt (the chat clients' `LLM_TIMEOUT_SECONDS`; their SDK retries are off)
    and a grounding request (the dialog's wall-clock grounder timeout, which also
    covers a CV client's own retries). Verifier calls are bundle calls whose
    attempts report, so their timeouts only shorten a unit. A dialog whose
    grounder timeout is 0 (unbounded) has no bound. `SSE_IDLE_TIMEOUT_SECONDS`
    still overrides (0 disables).
    """
    from rag.utils.vision_rag import vision_grounding_request_timeout_seconds

    grounding_timeout = vision_grounding_request_timeout_seconds(llm_setting)
    if grounding_timeout is None:
        return 0.0
    try:
        chat_timeout = float(os.environ.get("LLM_TIMEOUT_SECONDS", "600") or 600)
    except ValueError:
        chat_timeout = 600.0
    return max(chat_timeout, grounding_timeout) + _SSE_KEEPALIVE_INTERVAL_SECONDS


def _sse_idle_timeout_for(llm_setting: dict | None) -> float:
    """The silence bound for one turn of a dialog with *llm_setting*; the operator override wins."""
    if os.environ.get("SSE_IDLE_TIMEOUT_SECONDS"):
        return float(os.environ["SSE_IDLE_TIMEOUT_SECONDS"])
    return _default_sse_idle_timeout(llm_setting)


# How long a producer may stay SILENT before the relay gives up. This is not a
# cap on how long an answer may take — long grounded answers keep emitting — it
# only reaps a producer that has stopped emitting entirely. 0 disables it. The
# chat route passes each dialog's own bound; this is the default for the rest.
_SSE_IDLE_TIMEOUT_SECONDS = _sse_idle_timeout_for(None)

# Invariant 199: a producer's liveness report, put on the relay queue; never sent to the client.
_PRODUCER_ALIVE = object()
# A report is queued at most this often: a stream reports per chunk.
_LIVENESS_REPORT_MIN_INTERVAL_SECONDS = 1.0


def _queue_liveness_reporter(queue: "asyncio.Queue"):
    """A liveness reporter for a producer feeding *queue*, callable from the loop or a worker thread."""
    loop = asyncio.get_running_loop()
    last_report = [float("-inf")]

    def report():
        now = time.monotonic()
        if now - last_report[0] < _LIVENESS_REPORT_MIN_INTERVAL_SECONDS:
            return
        last_report[0] = now
        try:
            loop.call_soon_threadsafe(queue.put_nowait, _PRODUCER_ALIVE)
        except RuntimeError:
            # The loop is closed: the relay is gone and nobody waits for the report.
            pass

    return report


async def _relay_sse_with_keepalive(queue: "asyncio.Queue", done_sentinel: object,
                                    interval: float = None, producer: "asyncio.Task | None" = None,
                                    idle_timeout: float | None = None):
    """Relay queued SSE payloads; yield ':keepalive' comment frames (ignored
    by SSE clients per spec) whenever the producer is silent for *interval*
    seconds. Ends when *done_sentinel* is received.

    *producer*, when given, is the detached generation task feeding *queue*:
    past the idle bound it is wedged by definition of the operator's own
    timeouts, so the relay cancels it rather than only closing the stream —
    closing alone would leak the task (and its _PENDING_COMPLETION_TASKS
    entry) forever. Cancellation still runs the producer's finally, so the
    partial answer is persisted."""
    if interval is None:
        interval = _SSE_KEEPALIVE_INTERVAL_SECONDS
    if idle_timeout is None:
        idle_timeout = _SSE_IDLE_TIMEOUT_SECONDS
    loop = asyncio.get_running_loop()
    # Two clocks (invariant 199): the keepalive runs from the last frame SENT, so a
    # producer that reports liveness without sending still gets keepalive frames;
    # the silence bound runs from the producer's last activity, a liveness report
    # included.
    last_frame = last_activity = loop.time()
    while True:
        try:
            item = await asyncio.wait_for(queue.get(), timeout=max(0.0, interval - (loop.time() - last_frame)))
        except asyncio.TimeoutError:
            silent_for = loop.time() - last_activity
            if 0 < idle_timeout <= silent_for:
                # Streams are exempt from Quart's whole-response timeout, since
                # a stream has no meaningful total duration — but that removed
                # the only thing that ever reaped a producer which stops
                # producing without finishing (a hung upstream, a blocked
                # persist). Bound the SILENCE instead of the duration: a
                # working generation keeps arriving, a dead one does not —
                # and a dead one is cancelled, not merely disconnected.
                logging.warning("SSE producer silent for %.0fs; closing the stream", silent_for)
                if producer is not None and not producer.done():
                    producer.cancel()
                yield ": stream closed after producer went silent\n\n"
                break
            yield ": keepalive\n\n"
            last_frame = loop.time()
            continue
        last_activity = loop.time()
        if item is _PRODUCER_ALIVE:
            continue
        if item is done_sentinel:
            break
        yield item
        last_frame = loop.time()
# Throttle for incremental persistence during streaming: the answer-so-far is saved at most
# this often so a user who returns to the chat mid-generation sees progress, without a DB
# write per token. The final/complete state is always saved when generation ends.
_COMPLETION_PERSIST_INTERVAL_SECONDS = 2.0


_DEFAULT_PROMPT_CONFIG = {
    "system": (
        "You are an intelligent assistant. Please summarize the content of the dataset to answer the question. "
        "Please list the data in the dataset and answer in detail. When all dataset content is irrelevant to the "
        'question, your answer must include the sentence "The answer you are looking for is not found in the dataset!" '
        "Answers need to consider chat history.\n"
        "      Here is the knowledge base:\n"
        "      {knowledge}\n"
        "      The above is the knowledge base."
    ),
    "prologue": "Hi! I'm your assistant. What can I do for you?",
    "parameters": [{"key": "knowledge", "optional": False}, {"key": "date", "optional": True}],
    "empty_response": "Sorry! No relevant content was found in the knowledge base!",
    "quote": True,
    "keyword": False,
    "tts": False,
    "refine_multiturn": True,
    "use_kg": False,
    "reasoning": False,
    "cross_languages": [],
    "toc_enhance": False,
}
_DEFAULT_LLM_SETTING = {
    "vision_candidate_k": 128,
    "vision_rrf_k": 60,
    "vision_rrf_weights": "0.25,0.10,0.65",
    "vision_topk": 20,
    "vision_sparse_topk": 24,
    "vision_answer_expansion": False,
    "vision_multimodal_answer": False,
    "vision_rerank_id": "",
    "vision_rerank_min_relative": 0.85,
    # No rerank_blend_alpha (invariant 214, RC-38): absent means the modality-aware default
    # (0.7 vision, 1.0 text-only, dialog_service._coerce_optional_blend_alpha); a filled 0.7
    # made every API-created or web-saved chat blend 30% on the text-only path too.
    # Default OFF for the vision pipeline: the VLM grounder establishes the correct
    # figure<->content association by reading the page image, and legacy inline [ID:N]
    # preserves that association end-to-end. Structured claim-anchor mode re-derives
    # the claim->evidence link from TEXT via a separate entailment pass, which loses
    # the grounder's visual knowledge and mis-attaches figures on dense pages (Fig.N
    # injected for the wrong block). Operator-tunable per dialog. See audit 2026-06-20.
    "structured_citation_attribution": False,
    "vision_grounding_enabled": True,
    "vision_grounding_id": "",
    "vision_grounding_topk": 12,
    "vision_grounding_regions_per_batch": 0,
    "vision_grounding_parallel_batches": 1,
    "vision_grounding_max_completion_tokens": 2048,
    "vision_grounding_request_timeout_seconds": 600,
    # Invariant 231 slice S-E (RFC §10): pages per stitched section panel; no production reader until U-S ships.
    "vision_section_panel_max_pages": 3,
    "answer_faithfulness_check": True,
    "conversation_memory_context_size": 8000,
}
_DEFAULT_CHAT_FIELDS = {
    "description": "A helpful Assistant",
    "top_n": 6,
    "top_k": 1024,
    "rerank_id": "",
    "similarity_threshold": 0.2,
    "vector_similarity_weight": 0.3,
    "icon": "",
}
_DEFAULT_DIRECT_CHAT_PROMPT_CONFIG = {
    "system": "",
    "prologue": "",
    "parameters": [],
    "empty_response": "",
    "quote": False,
    "tts": False,
    "refine_multiturn": True,
}
_DEFAULT_RERANK_MODELS = {"BAAI/bge-reranker-v2-m3", "maidalun1020/bce-reranker-base_v1"}
_READONLY_FIELDS = {"id", "tenant_id", "created_by", "create_time", "create_date", "update_time", "update_date"}
_PERSISTED_FIELDS = set(DialogService.model._meta.fields)


def _build_chat_response(chat):
    data = chat.to_dict() if hasattr(chat, "to_dict") else dict(chat)
    _apply_chat_defaults(data)
    kb_ids, kb_names = _resolve_kb_names(data.get("kb_ids", []))
    data["dataset_ids"] = kb_ids
    data.pop("kb_ids", None)
    data["kb_names"] = kb_names
    return data


def _resolve_kb_names(kb_ids):
    ids, names = [], []
    for kb_id in kb_ids or []:
        ok, kb = KnowledgebaseService.get_by_id(kb_id)
        if not ok or kb.status != StatusEnum.VALID.value:
            continue
        ids.append(kb_id)
        names.append(kb.name)
    return ids, names


def _has_knowledge_placeholder(prompt_config):
    return "{knowledge}" in (prompt_config or {}).get("system", "")


def _validate_name(name, *, required=True):
    if name is None:
        if required:
            return None, "`name` is required"
        return None, None
    if not isinstance(name, str):
        return None, "chat name must be a string"
    name = name.strip()
    if not name:
        return None, "`name` is required" if required else "`name` cannot be empty"
    if len(name.encode("utf-8")) > 255:
        return None, f"chat name length is {len(name.encode('utf-8'))} which is larger than 255"
    return name, None


def _validate_retrieval_window(req, current_chat=None):
    """Chat retrieval fetches `rerank_candidates_count` candidates and returns the first `top_n`;
    retrieval rejects a window smaller than the page (`page * page_size > rerank_candidates_count`).
    Reject that combination when the chat is SAVED so a chat never fails at answer time."""
    current_chat = current_chat or {}
    default_candidates = DialogService.model.rerank_candidates_count.default
    top_n = req.get("top_n", current_chat.get("top_n", _DEFAULT_CHAT_FIELDS["top_n"]))
    candidates = req.get("rerank_candidates_count", current_chat.get("rerank_candidates_count", default_candidates))
    try:
        top_n, candidates = int(top_n), int(candidates)
    except (TypeError, ValueError):
        return "`top_n` and `rerank_candidates_count` must be integers."
    if candidates < top_n:
        return f"`rerank_candidates_count` ({candidates}) must be at least `top_n` ({top_n})."
    # The operator rerank window reranks within the candidate pool; a larger window would
    # silently have no effect.
    llm_setting = req.get("llm_setting", current_chat.get("llm_setting")) or {}
    rerank_window = llm_setting.get("rerank_window") if isinstance(llm_setting, dict) else None
    if rerank_window not in (None, "", 0):
        try:
            rerank_window = int(rerank_window)
        except (TypeError, ValueError):
            return "`llm_setting.rerank_window` must be an integer."
        if rerank_window > candidates:
            return f"`llm_setting.rerank_window` ({rerank_window}) must not exceed `rerank_candidates_count` ({candidates})."
    return None


def _validate_prompt_parameters(prompt_config):
    parameters = prompt_config.get("parameters")
    if not isinstance(parameters, list):
        return None

    keys = []
    for parameter in parameters:
        if not isinstance(parameter, dict):
            continue
        key = parameter.get("key")
        if key is None:
            continue
        if key in keys:
            return f"`parameters` contains duplicate key: {key}"
        keys.append(key)
    return None


def _build_session_response(conv: dict) -> dict:
    conv = dict(conv)
    conv["chat_id"] = conv.pop("dialog_id", conv.get("chat_id"))
    conv["messages"] = conv.pop("message", conv.get("messages", []))
    return conv


async def _ensure_owned_chat(chat_id):
    return await thread_pool_exec(DialogService.query, tenant_id=current_user.id, id=chat_id, status=StatusEnum.VALID.value)


def _build_default_completion_dialog():
    return SimpleNamespace(
        tenant_id=current_user.id,
        llm_id="",
        tenant_llm_id=None,
        llm_setting={},
        prompt_config=deepcopy(_DEFAULT_DIRECT_CHAT_PROMPT_CONFIG),
        kb_ids=[],
        top_n=6,
        rerank_candidates_count=64,
        top_k=1024,
        rerank_id="",
        similarity_threshold=0.1,
        vector_similarity_weight=0.3,
        meta_data_filter=None,
    )


def _effective_session_user_id(req):
    """Resolve the end-user a session belongs to.

    FORK GAP-FILLER (rebase-resistant — remove only once upstream supports this
    natively). Upstream's ``create_session`` hardcodes ``user_id =
    current_user.id``, so a single API key cannot host isolated per-end-user
    history — which blocks using RAGFlow as a pure chat backend behind an
    external portal (e.g. the rf-chat / Nextcloud portal). The storage already
    supports it: ``Conversation.user_id`` exists and ``list_sessions`` already
    filters by ``?user_id=``; only creation ignored a caller-supplied id.

    When (and only when) the caller authenticates via an API token / beta token
    — i.e. a trusted server-side integration holding the tenant key — honor an
    explicit ``user_id`` from the request body. A normal JWT/browser session can
    NOT set another identity (it always uses ``current_user.id``), so an
    end-user can never forge someone else's history. The API key stays
    server-side in the portal; browsers never see it.

    Pinned by ``test_effective_session_user_id`` + rebase-invariant #38.
    """
    explicit = (req or {}).get("user_id")
    if explicit and getattr(g, "auth_type", None) in (AUTH_API, AUTH_BETA):
        return str(explicit)[:255]
    return current_user.id


async def _create_session_for_completion(chat_id, dialog, user_id, save_session=True):
    conv = {
        "id": get_uuid(),
        "dialog_id": chat_id,
        "name": "New session",
        "message": [{"role": "assistant", "content": dialog.prompt_config.get("prologue", "")}],
        "user_id": user_id,
        "reference": [],
    }
    if not save_session:
        conv["id"] = None
        return SimpleNamespace(**conv)
    await thread_pool_exec(ConversationService.save, **conv)
    ok, conv_obj = await thread_pool_exec(ConversationService.get_by_id, conv["id"])
    if not ok:
        raise LookupError("Fail to create a session!")
    return conv_obj


def _get_bool_request_flag(req, *names, default=False):
    for name in names:
        if name not in req:
            continue
        value = req.pop(name)
        if isinstance(value, str):
            return value.strip().lower() in {"1", "true", "yes", "on"}
        return bool(value)
    return default


def _normalize_completion_messages(req):
    messages = req.get("messages")
    if messages is None:
        question = req.get("question")
        if question is None:
            return None, get_data_error_result(
                code=RetCode.ARGUMENT_ERROR,
                message="required argument are missing: messages",
            )
        messages = [{"role": "user", "content": question}]
        if req.get("files"):
            messages[-1]["files"] = req["files"]

    if not isinstance(messages, list) or not messages:
        return None, get_data_error_result(
            code=RetCode.ARGUMENT_ERROR,
            message="`messages` must be a non-empty list.",
        )

    for message in messages:
        if not isinstance(message, dict):
            return None, get_data_error_result(
                code=RetCode.ARGUMENT_ERROR,
                message="Every item in `messages` must be an object.",
            )
        if "role" not in message or "content" not in message:
            return None, get_data_error_result(
                code=RetCode.ARGUMENT_ERROR,
                message="Every item in `messages` must include `role` and `content`.",
            )

    msg = []
    for m in messages:
        if m["role"] == "system":
            continue
        if m["role"] == "assistant" and not msg:
            continue
        msg.append(m)

    if not msg:
        return None, get_data_error_result(
            code=RetCode.ARGUMENT_ERROR,
            message="`messages` must contain a user message.",
        )
    if msg[-1]["role"] != "user":
        return None, get_data_error_result(
            code=RetCode.ARGUMENT_ERROR,
            message="The last message must be from user.",
        )
    if not msg[-1].get("id"):
        msg[-1]["id"] = get_uuid()

    # till now, message and msg are sharing the same copy
    return (messages, msg), None


def _llm_model_type(llm_setting):
    model_type = (llm_setting or {}).get("model_type")
    if isinstance(model_type, list):
        return "vision" if "vision" in model_type else "chat"
    return model_type if isinstance(model_type, str) and model_type in {"chat", "vision"} else "chat"


async def _normalize_model_pair(req, tenant_id, name_field, id_field, model_type):
    """Validate and synchronize a model name with its tenant-model ID.

    A submitted name is the user's current selection and therefore wins over
    an ID echoed from stale form state. ID-only requests remain supported for
    both legacy integer IDs and provider-instance UUIDs.
    """
    if name_field not in req and id_field not in req:
        return None

    name_present = name_field in req
    model_name = req.get(name_field)
    model_id = req.get(id_field)

    if model_name is not None and not isinstance(model_name, str):
        return f"`{name_field}` must be a string"
    if model_id is not None and (isinstance(model_id, bool) or not isinstance(model_id, (str, int))):
        return f"`{id_field}` must be a tenant model id"

    if name_present:
        if not model_name:
            req[name_field] = ""
            req[id_field] = None
            return None

        resolved_name_id = None
        if model_type == "rerank" and model_name.split("@")[0] in _DEFAULT_RERANK_MODELS:
            resolved_name_id = None
        else:
            try:
                # A name field may already contain a tenant model ID. Resolve it
                # strictly first, then fall back to the composite model name.
                try:
                    await thread_pool_exec(get_model_config_by_id, tenant_id, model_type, model_name)
                    resolved_name_id = model_name
                except LookupError:
                    resolved_name_id = await thread_pool_exec(resolve_model_id, tenant_id, model_type, model_name)
            except LookupError as e:
                logging.error("Fail to resolve %s %s: %s", name_field, model_name, e)
                return f"`{name_field}` {model_name} doesn't exist"
        req[id_field] = resolved_name_id
        return None

    if model_id:
        try:
            await thread_pool_exec(get_model_config_by_id, tenant_id, model_type, model_id)
            req[name_field] = await thread_pool_exec(get_composite_model_name_by_id, model_id)
        except LookupError as e:
            logging.error("Fail to resolve %s %s: %s", id_field, model_id, e)
            return f"`{id_field}` must be a valid tenant model id"
    else:
        req[id_field] = None
        req[name_field] = ""

    return None


_VISION_MODEL_PAIRS = (
    ("vision_rerank_id", "tenant_vision_rerank_id", LLMType.VISION_RERANK),
    ("vision_grounding_id", "tenant_vision_grounding_id", LLMType.IMAGE2TEXT),
)


async def _normalize_vision_model_pairs(req, tenant_id, submitted=None):
    """Normalize provider-instance model bindings stored inside llm_setting. With
    ``submitted`` (a PUT's own llm_setting), only the pairs it carries are normalized: a pair
    kept from the stored row is not re-resolved, so a stale stored model never blocks a save."""
    llm_setting = req.get("llm_setting")
    if llm_setting is None:
        return None
    if not isinstance(llm_setting, dict):
        return "`llm_setting` should be an object."
    for name_field, id_field, model_type in _VISION_MODEL_PAIRS:
        if submitted is not None and name_field not in submitted and id_field not in submitted:
            continue
        err = await _normalize_model_pair(llm_setting, tenant_id, name_field, id_field, model_type)
        if err:
            return err
    return None


def _merge_put_llm_setting(stored, submitted):
    """The map a PUT stores (invariant 214, RC-37): the submitted ``llm_setting`` over the
    stored one, so a key the web form does not declare survives a save.

    - A model pair the PUT carries replaces the stored pair whole (the submitted keys alone
      define it, as a full replace did), so a cleared name is not re-derived from a stored id.
    - A submitted ``<key>`` drops a stored ``<key>_enabled`` the PUT does not carry, so an
      API-written switch cannot silently override a value the user just set.
    - A submitted null removes the key (the form sends null for a switched-off variable);
      pair keys keep their null for the pair normalizer.
    """
    merged = deepcopy(stored or {})
    pair_keys = set()
    for name_field, id_field, _ in _VISION_MODEL_PAIRS:
        pair_keys.update((name_field, id_field))
        if name_field in submitted or id_field in submitted:
            merged.pop(name_field, None)
            merged.pop(id_field, None)
    for key, value in submitted.items():
        if f"{key}_enabled" not in submitted:
            merged.pop(f"{key}_enabled", None)
        if value is None and key not in pair_keys:
            merged.pop(key, None)
        else:
            merged[key] = value
    return merged


async def _validate_llm_id(llm_id, tenant_id, llm_setting=None):
    if not llm_id:
        return None

    conf_model_type = (llm_setting or {}).get("model_type")
    if isinstance(conf_model_type, str):
        model_type = conf_model_type if conf_model_type in {"chat", "image2text", "vision"} else "chat"
    elif isinstance(conf_model_type, list):
        model_type = "vision" if "vision" in conf_model_type or "image2text" in conf_model_type else "chat"
    else:
        model_type = "chat"
    # Provider-instance model ids are 3-part (``model@instance@provider``) and
    # resolve only via the provider-instance tables; the legacy tenant_llm
    # resolver below cannot parse them and would reject every such id. A
    # successful provider-instance lookup is authoritative — accept it. VLMs are
    # chat-capable, so try BOTH chat and image2text (a VLM selected as the chat
    # model resolves only under image2text), mirroring the chat<->image2text
    # acceptance the resolvers already implement.
    pi_types = [model_type]
    for alt in (LLMType.IMAGE2TEXT.value, LLMType.CHAT.value):
        if alt not in pi_types:
            pi_types.append(alt)
    for pi_type in pi_types:
        try:
            await thread_pool_exec(
                get_model_config_from_provider_instance,
                tenant_id=tenant_id,
                model_name=llm_id,
                model_type=pi_type,
            )
            return None
        except Exception as e:
            logging.debug(f"Provider-instance lookup for {llm_id} as {pi_type} failed: {e}")

    # Legacy 2-part ids (``name@factory``): fall back to the legacy resolver.
    # model_type is already normalized to a "chat"/"image2text" string above,
    # so the type-and-name resolver always applies here.
    try:
        resolve_model_config(tenant_id, model_type, llm_id)
    except Exception:
        return f"`llm_id` {llm_id} doesn't exist"

    return None


# def _validate_prompt_config(prompt_config):
#     for parameter in prompt_config.get("parameters", []):
#         if parameter.get("optional"):
#             continue
#         if prompt_config.get("system", "").find("{%s}" % parameter["key"]) < 0:
#             return f"Parameter '{parameter['key']}' is not used"
#     return None


async def _validate_dataset_ids(dataset_ids, tenant_id):
    if dataset_ids is None:
        return []
    if not isinstance(dataset_ids, list):
        return "`dataset_ids` should be a list."

    normalized_ids = [dataset_id for dataset_id in dataset_ids if dataset_id]
    kbs = []
    for dataset_id in normalized_ids:
        if not await thread_pool_exec(KnowledgebaseService.accessible, kb_id=dataset_id, user_id=tenant_id):
            return f"You don't own the dataset {dataset_id}"
        matches = await thread_pool_exec(KnowledgebaseService.query, id=dataset_id)
        if not matches:
            return f"You don't own the dataset {dataset_id}"
        kb = matches[0]
        if kb.chunk_num == 0:
            return f"The dataset {dataset_id} doesn't own parsed file"
        kbs.append(kb)

    err = validate_dataset_embedding_models(kbs)
    if err:
        return err

    return normalized_ids


def _apply_prompt_defaults(req):
    prompt_config = req.setdefault("prompt_config", {})
    kb_ids = req.get("kb_ids") or []
    for key, value in _DEFAULT_PROMPT_CONFIG.items():
        temp = prompt_config.get(key)
        if (key == "system" and not temp) or key not in prompt_config:
            if key == "system" and not kb_ids:
                # No dataset bound: do not seed the dataset-oriented default system prompt.
                # Its hard-coded "The answer you are looking for is not found in the dataset!"
                # sentence would otherwise be sent verbatim to the model on the no-dataset path.
                prompt_config[key] = ""
            else:
                prompt_config[key] = deepcopy(value)

    if kb_ids and not prompt_config.get("parameters") and "{knowledge}" in prompt_config.get("system", ""):
        prompt_config["parameters"] = [{"key": "knowledge", "optional": False}]
    if not any(p.get("key") == "date" for p in prompt_config.get("parameters", [])):
        prompt_config.setdefault("parameters", []).append({"key": "date", "optional": True})


def _apply_llm_setting_defaults(req):
    llm_setting = req.setdefault("llm_setting", {})
    if not isinstance(llm_setting, dict):
        return
    for key, value in _DEFAULT_LLM_SETTING.items():
        if key not in llm_setting or llm_setting.get(key) is None:
            llm_setting[key] = deepcopy(value)


def _apply_chat_defaults(req):
    for key, value in _DEFAULT_CHAT_FIELDS.items():
        if key not in req or req.get(key) is None:
            req[key] = deepcopy(value)
    _apply_prompt_defaults(req)
    _apply_llm_setting_defaults(req)


@manager.route("/chats", methods=["POST"])  # noqa: F821
@login_required
async def create():
    try:
        req = await get_request_json()
        ok, tenant = TenantService.get_by_id(current_user.id)
        if not ok:
            return get_data_error_result(message="Tenant not found!")

        # Validate tenant_id should not be provided
        if req.get("tenant_id"):
            return get_data_error_result(message="`tenant_id` must not be provided")

        # Validate name
        name, err = _validate_name(req.get("name"), required=True)
        if err:
            return get_data_error_result(message=err)
        req["name"] = name

        if "dataset_ids" in req:
            kb_ids = await _validate_dataset_ids(req.get("dataset_ids"), current_user.id)
            if isinstance(kb_ids, str):
                return get_data_error_result(message=kb_ids)
            req["kb_ids"] = kb_ids
            req.pop("dataset_ids", None)

        if req.get("llm_id") is None and req.get("tenant_llm_id") is None:
            req["llm_id"] = tenant.tenant_llm_id
        if "rerank_id" not in req and "tenant_rerank_id" not in req:
            req["rerank_id"] = ""

        err = await _normalize_model_pair(req, current_user.id, "llm_id", "tenant_llm_id", _llm_model_type(req.get("llm_setting")))
        if err:
            return get_data_error_result(message=err)
        err = await _normalize_model_pair(req, current_user.id, "rerank_id", "tenant_rerank_id", "rerank")
        if err:
            return get_data_error_result(message=err)
        err = await _normalize_vision_model_pairs(req, current_user.id)
        if err:
            return get_data_error_result(message=err)

        if "prompt_config" in req:
            if not isinstance(req["prompt_config"], dict):
                return get_data_error_result(message="`prompt_config` should be an object.")
            err = _validate_prompt_parameters(req["prompt_config"])
            if err:
                return get_data_error_result(message=err)
            # err = _validate_prompt_config(req["prompt_config"])
            # if err:
            #     return get_data_error_result(message=err)

        req.setdefault("kb_ids", [])
        req.setdefault("llm_id", tenant.tenant_llm_id)
        if req["llm_id"] is None:
            req["llm_id"] = tenant.llm_id
        _apply_chat_defaults(req)
        err = _validate_retrieval_window(req)
        if err:
            return get_data_error_result(message=err)
        # err = _validate_prompt_config(req["prompt_config"])
        # if err:
        #     return get_data_error_result(message=err)

        req = {field: value for field, value in req.items() if field in _PERSISTED_FIELDS}
        for field in _READONLY_FIELDS:
            req.pop(field, None)

        if DialogService.query(
            name=req["name"],
            tenant_id=current_user.id,
            status=StatusEnum.VALID.value,
        ):
            return get_data_error_result(message="duplicated chat name in creating chat")

        req["id"] = get_uuid()
        req["tenant_id"] = current_user.id
        if not DialogService.save(**req):
            return get_data_error_result(message="Failed to create chat.")

        ok, chat = DialogService.get_by_id(req["id"])
        if not ok:
            return get_data_error_result(message="Failed to retrieve created chat.")
        return get_json_result(data=_build_chat_response(chat))
    except Exception as ex:
        return server_error_response(ex)


@manager.route("/chats", methods=["GET"])  # noqa: F821
@login_required
async def list_chats():
    chat_id = request.args.get("id")
    name = request.args.get("name")
    keywords = request.args.get("keywords", "")
    orderby = request.args.get("orderby", "create_time")
    desc = request.args.get("desc", "true").lower() != "false"
    owner_ids = request.args.getlist("owner_ids")
    exact_filters = {"id": chat_id, "name": name}
    if chat_id or name:
        keywords = ""

    if orderby not in ("create_time", "update_time", "name"):
        return get_json_result(code=RetCode.ARGUMENT_ERROR, message=f"invalid orderby field: {orderby}")

    try:
        validate_rest_api_ids(owner_ids, "owner_ids")
    except ValueError as ex:
        return get_json_result(code=RetCode.ARGUMENT_ERROR, message=str(ex))

    try:
        # Invalid or negative pagination values fall back to defaults
        # instead of leaking internal conversion/SQL errors.
        page_number = validate_rest_api_page(request.args.get("page", DEFAULT_PAGE))
        items_per_page = validate_rest_api_page_size(request.args.get("page_size", DEFAULT_PAGE_SIZE))

        if owner_ids:
            chats, total = await thread_pool_exec(
                DialogService.get_by_tenant_ids,
                owner_ids,
                current_user.id,
                0,
                0,
                orderby,
                desc,
                keywords,
                **exact_filters,
            )
            chats = [chat for chat in chats if chat["tenant_id"] in owner_ids]
            total = len(chats)
            if page_number and items_per_page:
                start = (page_number - 1) * items_per_page
                chats = chats[start : start + items_per_page]
        else:
            chats, total = await thread_pool_exec(
                DialogService.get_by_tenant_ids,
                [],
                current_user.id,
                page_number,
                items_per_page,
                orderby,
                desc,
                keywords,
                **exact_filters,
            )

        return get_json_result(data={"chats": [_build_chat_response(chat) for chat in chats], "total": total})
    except Exception as ex:
        return server_error_response(ex)


@manager.route("/chats/<chat_id>", methods=["GET"])  # noqa: F821
@login_required
async def get_chat(chat_id):
    try:
        tenants = await thread_pool_exec(UserTenantService.query, user_id=current_user.id)
        for tenant in tenants:
            if await thread_pool_exec(
                DialogService.query,
                tenant_id=tenant.tenant_id,
                id=chat_id,
                status=StatusEnum.VALID.value,
            ):
                break
        else:
            return get_json_result(
                data=False,
                message="no authorization",
                code=RetCode.AUTHENTICATION_ERROR,
            )

        ok, chat = await thread_pool_exec(DialogService.get_by_id, chat_id)
        if not ok:
            return get_data_error_result(message="Chat not found!")
        return get_json_result(data=_build_chat_response(chat))
    except Exception as ex:
        return server_error_response(ex)


@manager.route("/chats/<chat_id>", methods=["PUT"])  # noqa: F821
@login_required
async def update_chat(chat_id):
    if not await _ensure_owned_chat(chat_id):
        return get_json_result(data=False, message="no authorization", code=RetCode.AUTHENTICATION_ERROR)

    try:
        req = await get_request_json()
        ok, tenant = TenantService.get_by_id(current_user.id)
        if not ok:
            return get_data_error_result(message="Tenant not found!")

        ok, current_chat = DialogService.get_by_id(chat_id)
        if not ok:
            return get_data_error_result(message="Chat not found!")
        current_chat = current_chat.to_dict()

        if req.get("tenant_id"):
            return get_data_error_result(message="`tenant_id` must not be provided")

        if "name" in req:
            name, err = _validate_name(req.get("name"), required=True)
            if err:
                return get_data_error_result(message=err)
            req["name"] = name

        if "dataset_ids" in req:
            kb_ids = await _validate_dataset_ids(req.get("dataset_ids"), current_user.id)
            if isinstance(kb_ids, str):
                return get_data_error_result(message=kb_ids)
            req["kb_ids"] = kb_ids
            req.pop("dataset_ids", None)

        submitted_llm_setting = None
        if "llm_setting" in req:
            if not isinstance(req["llm_setting"], dict):
                return get_data_error_result(message="`llm_setting` should be an object.")
            submitted_llm_setting = req["llm_setting"]
            req["llm_setting"] = _merge_put_llm_setting(current_chat.get("llm_setting"), submitted_llm_setting)

        effective_llm_setting = req.get("llm_setting", current_chat.get("llm_setting", {}))
        err = await _normalize_model_pair(req, current_user.id, "llm_id", "tenant_llm_id", _llm_model_type(effective_llm_setting))
        if err:
            return get_data_error_result(message=err)
        err = await _normalize_model_pair(req, current_user.id, "rerank_id", "tenant_rerank_id", "rerank")
        if err:
            return get_data_error_result(message=err)
        err = await _normalize_vision_model_pairs(req, current_user.id, submitted=submitted_llm_setting)
        if err:
            return get_data_error_result(message=err)

        if "prompt_config" in req:
            if not isinstance(req["prompt_config"], dict):
                return get_data_error_result(message="`prompt_config` should be an object.")
            err = _validate_prompt_parameters(req["prompt_config"])
            if err:
                return get_data_error_result(message=err)
            # err = _validate_prompt_config(req["prompt_config"])
            # if err:
            #     return get_data_error_result(message=err)

        err = _validate_retrieval_window(req, current_chat)
        if err:
            return get_data_error_result(message=err)

        # prompt_config = req.get("prompt_config", {})
        # if not prompt_config:
        #     prompt_config = current_chat.get("prompt_config", {})
        # kb_ids = req.get("kb_ids", current_chat.get("kb_ids", []))
        # if not kb_ids and not prompt_config.get("tavily_api_key") and _has_knowledge_placeholder(prompt_config):
        #     return get_data_error_result(message="Please remove `{knowledge}` in system prompt since no dataset / Tavily used here.")
        req = {field: value for field, value in req.items() if field in _PERSISTED_FIELDS}
        for field in _READONLY_FIELDS:
            req.pop(field, None)

        if (
            "name" in req
            and req["name"].lower() != current_chat["name"].lower()
            and DialogService.query(
                name=req["name"],
                tenant_id=current_user.id,
                status=StatusEnum.VALID.value,
            )
        ):
            return get_data_error_result(message="duplicated chat name")

        if not DialogService.update_by_id(chat_id, req):
            return get_data_error_result(message="Chat not found!")

        ok, chat = DialogService.get_by_id(chat_id)
        if not ok:
            return get_data_error_result(message="Failed to retrieve updated chat.")
        return get_json_result(data=_build_chat_response(chat))
    except Exception as ex:
        return server_error_response(ex)


@manager.route("/chats/<chat_id>", methods=["PATCH"])  # noqa: F821
@login_required
async def patch_chat(chat_id):
    if not await _ensure_owned_chat(chat_id):
        return get_json_result(data=False, message="no authorization", code=RetCode.AUTHENTICATION_ERROR)

    try:
        req = await get_request_json()
        ok, tenant = TenantService.get_by_id(current_user.id)
        if not ok:
            return get_data_error_result(message="Tenant not found!")

        ok, current_chat = DialogService.get_by_id(chat_id)
        if not ok:
            return get_data_error_result(message="Chat not found!")
        current_chat = current_chat.to_dict()

        if "name" in req:
            name, err = _validate_name(req.get("name"), required=False)
            if err:
                return get_data_error_result(message=err)
            if name is not None:
                req["name"] = name

        if "dataset_ids" in req:
            kb_ids = await _validate_dataset_ids(req.get("dataset_ids"), current_user.id)
            if isinstance(kb_ids, str):
                return get_data_error_result(message=kb_ids)
            req["kb_ids"] = kb_ids
            req.pop("dataset_ids", None)

        if "llm_setting" in req:
            if not isinstance(req["llm_setting"], dict):
                return get_data_error_result(message="`llm_setting` should be an object.")
            llm_setting = deepcopy(current_chat.get("llm_setting") or {})
            llm_setting.update(req["llm_setting"])
            req["llm_setting"] = llm_setting

        effective_llm_setting = req.get("llm_setting", current_chat.get("llm_setting", {}))
        err = await _normalize_model_pair(req, current_user.id, "llm_id", "tenant_llm_id", _llm_model_type(effective_llm_setting))
        if err:
            return get_data_error_result(message=err)
        err = await _normalize_model_pair(req, current_user.id, "rerank_id", "tenant_rerank_id", "rerank")
        if err:
            return get_data_error_result(message=err)
        err = await _normalize_vision_model_pairs(req, current_user.id)
        if err:
            return get_data_error_result(message=err)

        if "prompt_config" in req:
            if not isinstance(req["prompt_config"], dict):
                return get_data_error_result(message="`prompt_config` should be an object.")
            err = _validate_prompt_parameters(req["prompt_config"])
            if err:
                return get_data_error_result(message=err)
            prompt_config = deepcopy(current_chat.get("prompt_config", {}))
            prompt_config.update(req["prompt_config"])
            req["prompt_config"] = prompt_config
            # err = _validate_prompt_config(prompt_config)
            # if err:
            #     return get_data_error_result(message=err)

        err = _validate_retrieval_window(req, current_chat)
        if err:
            return get_data_error_result(message=err)

        # if "prompt_config" in req or "kb_ids" in req:
        #     prompt_config = req.get("prompt_config", current_chat.get("prompt_config", {}))
        #     kb_ids = req.get("kb_ids", current_chat.get("kb_ids", []))
        #     if not kb_ids and not prompt_config.get("tavily_api_key") and _has_knowledge_placeholder(prompt_config):
        #         return get_data_error_result(message="Please remove `{knowledge}` in system prompt since no dataset / Tavily used here.")

        req = {field: value for field, value in req.items() if field in _PERSISTED_FIELDS}
        for field in _READONLY_FIELDS:
            req.pop(field, None)

        if (
            "name" in req
            and req["name"].lower() != current_chat["name"].lower()
            and DialogService.query(
                name=req["name"],
                tenant_id=current_user.id,
                status=StatusEnum.VALID.value,
            )
        ):
            return get_data_error_result(message="duplicated chat name")

        if not DialogService.update_by_id(chat_id, req):
            return get_data_error_result(message="Failed to update chat.")

        ok, chat = DialogService.get_by_id(chat_id)
        if not ok:
            return get_data_error_result(message="Failed to retrieve updated chat.")
        return get_json_result(data=_build_chat_response(chat))
    except Exception as ex:
        return server_error_response(ex)


@manager.route("/chats/<chat_id>", methods=["DELETE"])  # noqa: F821
@login_required
async def delete_chat(chat_id):
    if not await _ensure_owned_chat(chat_id):
        return get_json_result(data=False, message="no authorization", code=RetCode.AUTHENTICATION_ERROR)

    try:
        if not DialogService.update_by_id(chat_id, {"status": StatusEnum.INVALID.value}):
            return get_data_error_result(message=f"Failed to delete chat {chat_id}")
        return get_json_result(data=True)
    except Exception as ex:
        return server_error_response(ex)


@manager.route("/chats", methods=["DELETE"])  # noqa: F821
@login_required
async def bulk_delete_chats():
    req = await get_request_json()
    if not req:
        return get_json_result(data={})

    ids = req.get("ids")
    if not ids:
        if req.get("delete_all") is True:
            ids = [chat.id for chat in DialogService.query(tenant_id=current_user.id, status=StatusEnum.VALID.value)]
            if not ids:
                return get_json_result(data={})
        else:
            # keep backward compatibility, DELETE with chat_id in request body
            chat_id = req.get("chat_id")
            if chat_id:
                try:
                    if not DialogService.update_by_id(chat_id, {"status": StatusEnum.INVALID.value}):
                        return get_data_error_result(message=f"Failed to delete chat {chat_id}")
                    return get_json_result(data=True)
                except Exception as ex:
                    return server_error_response(ex)
            return get_json_result(data={})

    errors = []
    success_count = 0
    unique_ids, duplicate_messages = check_duplicate_ids(ids, "chat")

    for chat_id in unique_ids:
        if not await _ensure_owned_chat(chat_id):
            errors.append(f"Chat({chat_id}) not found.")
            continue
        success_count += DialogService.update_by_id(chat_id, {"status": StatusEnum.INVALID.value})

    all_errors = errors + duplicate_messages
    if all_errors:
        if success_count > 0:
            return get_json_result(
                data={"success_count": success_count, "errors": all_errors},
                message=f"Partially deleted {success_count} chats with {len(all_errors)} errors",
            )
        return get_data_error_result(message="; ".join(all_errors))

    return get_json_result(data={"success_count": success_count})


@manager.route("/chats/<chat_id>/sessions", methods=["POST"])  # noqa: F821
@login_required
async def create_session(chat_id):
    """Create a new conversation session for the given chat, owned by the authenticated user."""
    if not await _ensure_owned_chat(chat_id):
        return get_json_result(data=False, message="no authorization", code=RetCode.AUTHENTICATION_ERROR)
    try:
        req = await get_request_json()
        ok, dia = DialogService.get_by_id(chat_id)
        if not ok:
            return get_data_error_result(message="Chat not found!")
        name = req.get("name", "New session")
        if not isinstance(name, str) or not name.strip():
            return get_data_error_result(message="`name` can not be empty")
        name = name.strip()[:255]
        conv = {
            "id": get_uuid(),
            "dialog_id": chat_id,
            "name": name,
            "message": [{"role": "assistant", "content": dia.prompt_config.get("prologue", "")}],
            "user_id": _effective_session_user_id(req),
            "reference": [],
        }
        ConversationService.save(**conv)
        ok, conv_obj = ConversationService.get_by_id(conv["id"])
        if not ok:
            return get_data_error_result(message="Fail to create a session!")
        return get_json_result(data=_build_session_response(conv_obj.to_dict()))
    except Exception as ex:
        return server_error_response(ex)


@manager.route("/chats/<chat_id>/sessions", methods=["GET"])  # noqa: F821
@login_required
async def list_sessions(chat_id):
    try:
        if not await _ensure_owned_chat(chat_id):
            return get_json_result(
                data=False,
                message="no authorization",
                code=RetCode.AUTHENTICATION_ERROR,
            )
        # Invalid or negative pagination values fall back to defaults
        # instead of leaking internal conversion/SQL errors.
        page_number = validate_rest_api_page(request.args.get("page", DEFAULT_PAGE))
        items_per_page = validate_rest_api_page_size(request.args.get("page_size", DEFAULT_PAGE_SIZE))
        orderby = request.args.get("orderby", "create_time")
        if orderby not in ("create_time", "update_time", "name"):
            return get_json_result(code=RetCode.ARGUMENT_ERROR, message=f"invalid orderby field: {orderby}")
        desc = request.args.get("desc", "true").lower() != "false"
        session_id = request.args.get("id")
        name = request.args.get("name")
        user_id = request.args.get("user_id")
        convs = ConversationService.get_list(chat_id, page_number, items_per_page, orderby, desc, session_id, name, user_id)
        if items_per_page == 0:
            convs = []
        return get_json_result(data=[_build_session_response(c) for c in convs])
    except Exception as ex:
        return server_error_response(ex)


@manager.route("/chats/<chat_id>/sessions/<session_id>", methods=["GET"])  # noqa: F821
@login_required
async def get_session(chat_id, session_id):
    if not await _ensure_owned_chat(chat_id):
        return get_json_result(data=False, message="no authorization", code=RetCode.AUTHENTICATION_ERROR)
    try:
        ok, conv = await thread_pool_exec(ConversationService.get_by_id, session_id)
        if not ok:
            return get_data_error_result(message="Session not found!")
        if conv.dialog_id != chat_id:
            return get_data_error_result(message="Session does not belong to this chat!")
        dialog = await _ensure_owned_chat(chat_id)
        avatar = dialog[0].icon if dialog else ""
        for ref in conv.reference:
            if isinstance(ref, list):
                continue
            ref["chunks"] = chunks_format(ref)
        result = _build_session_response(conv.to_dict())
        result["avatar"] = avatar
        return get_json_result(data=result)
    except Exception as ex:
        return server_error_response(ex)


@manager.route("/chats/<chat_id>/sessions/<session_id>", methods=["PATCH"])  # noqa: F821
@login_required
async def update_session(chat_id, session_id):
    if not await _ensure_owned_chat(chat_id):
        return get_json_result(data=False, message="no authorization", code=RetCode.AUTHENTICATION_ERROR)
    try:
        req = await get_request_json()
        if not ConversationService.query(id=session_id, dialog_id=chat_id):
            return get_data_error_result(message="Session not found!")
        if "message" in req or "messages" in req:
            return get_data_error_result(message="`messages` cannot be changed")
        if "reference" in req:
            return get_data_error_result(message="`reference` cannot be changed")
        name = req.get("name")
        if name is not None:
            if not isinstance(name, str) or not name.strip():
                return get_data_error_result(message="`name` can not be empty")
            req["name"] = name.strip()[:255]
        update_fields = {k: v for k, v in req.items() if k not in {"id", "dialog_id", "chat_id", "user_id"}}
        if not ConversationService.update_by_id(session_id, update_fields):
            return get_data_error_result(message="Session not found!")
        ok, conv = ConversationService.get_by_id(session_id)
        if not ok:
            return get_data_error_result(message="Fail to update a session!")
        return get_json_result(data=_build_session_response(conv.to_dict()))
    except Exception as ex:
        return server_error_response(ex)


@manager.route("/chats/<chat_id>/sessions", methods=["DELETE"])  # noqa: F821
@login_required
async def delete_sessions(chat_id):
    if not await _ensure_owned_chat(chat_id):
        return get_json_result(data=False, message="no authorization", code=RetCode.AUTHENTICATION_ERROR)
    try:
        try:
            req = await get_request_json()
        except BadRequest:
            return get_json_result(code=RetCode.ARGUMENT_ERROR, message="Malformed JSON syntax: Missing commas/brackets or invalid encoding")
        if not req:
            return get_json_result(data={})

        session_ids = req.get("ids")
        if not session_ids:
            if req.get("delete_all") is True:
                session_ids = [conv.id for conv in ConversationService.query(dialog_id=chat_id)]
                if not session_ids:
                    return get_json_result(data={})
            else:
                return get_json_result(data={})
        unique_ids, duplicate_messages = check_duplicate_ids(session_ids, "session")
        errors = []
        success_count = 0
        for sid in unique_ids:
            # Fork (F-Q-17): query() drops None filters, so a null id matched every
            # session of the chat and then deleted nothing while reporting success.
            if not isinstance(sid, str) or not sid.strip():
                errors.append(f"Invalid session id {sid!r}")
                continue
            if not ConversationService.query(id=sid, dialog_id=chat_id):
                errors.append(f"The chat doesn't own the session {sid}")
                continue
            ok, conv = ConversationService.get_by_id(sid)
            if ok:
                for msg in conv.message or []:
                    for file in msg.get("files") or []:
                        file_id = file.get("id")
                        if not file_id:
                            continue
                        try:
                            settings.STORAGE_IMPL.rm(f"{current_user.id}-downloads", file_id)
                        except Exception:
                            logging.warning("Failed to delete chat upload blob %s/%s", current_user.id, file_id)
            ConversationService.delete_by_id(sid)
            success_count += 1
        all_errors = errors + duplicate_messages
        if all_errors:
            if success_count > 0:
                return get_json_result(
                    data={"success_count": success_count, "errors": all_errors},
                    message=f"Partially deleted {success_count} sessions with {len(all_errors)} errors",
                )
            return get_data_error_result(message="; ".join(all_errors))
        return get_json_result(data=True)
    except Exception as ex:
        return server_error_response(ex)


@manager.route("/chats/<chat_id>/sessions/<session_id>/messages/<msg_id>", methods=["DELETE"])  # noqa: F821
@login_required
async def delete_session_message(chat_id, session_id, msg_id):
    if not await _ensure_owned_chat(chat_id):
        return get_json_result(data=False, message="no authorization", code=RetCode.AUTHENTICATION_ERROR)
    try:
        ok, conv = ConversationService.get_by_id(session_id)
        if not ok or conv.dialog_id != chat_id:
            return get_data_error_result(message="Session not found!")
        conv = conv.to_dict()
        for i, msg in enumerate(conv["message"]):
            if msg_id != msg.get("id", ""):
                continue
            assert conv["message"][i + 1]["id"] == msg_id
            conv["message"].pop(i)
            conv["message"].pop(i)
            ref_index = (i - 1) // 2
            conv["reference"].pop(ref_index)
            break
        ConversationService.update_by_id(conv["id"], conv)
        return get_json_result(data=_build_session_response(conv))
    except Exception as ex:
        return server_error_response(ex)


@manager.route("/chats/<chat_id>/sessions/<session_id>/messages/<msg_id>/feedback", methods=["PUT"])  # noqa: F821
@login_required
async def update_message_feedback(chat_id, session_id, msg_id):
    owned = await _ensure_owned_chat(chat_id)
    if not owned:
        return get_json_result(data=False, message="no authorization", code=RetCode.AUTHENTICATION_ERROR)
    try:
        req = await get_request_json()
        ok, conv = ConversationService.get_by_id(session_id)
        if not ok or conv.dialog_id != chat_id:
            return get_data_error_result(message="Session not found!")
        thumb_raw = req.get("thumbup")
        if not isinstance(thumb_raw, bool):
            return get_data_error_result(message="thumbup must be a boolean")
        feedback = req.get("feedback", "")
        conv_dict = conv.to_dict()
        message_index = None
        apply_chunk_feedback = False
        prior_thumb = None
        for i, msg in enumerate(conv_dict["message"]):
            if msg_id == msg.get("id", "") and msg.get("role", "") == "assistant":
                prior_thumb = msg.get("thumbup")
                if thumb_raw is True:
                    msg["thumbup"] = True
                    msg.pop("feedback", None)
                    apply_chunk_feedback = prior_thumb is not True
                else:
                    msg["thumbup"] = False
                    if feedback:
                        msg["feedback"] = feedback
                    apply_chunk_feedback = prior_thumb is not False
                message_index = i
                break

        if message_index is not None and apply_chunk_feedback:
            try:
                ref_index = (message_index - 1) // 2
                if 0 <= ref_index < len(conv_dict.get("reference", [])):
                    reference = conv_dict["reference"][ref_index]
                    if reference:
                        if isinstance(prior_thumb, bool) and prior_thumb != thumb_raw:
                            await thread_pool_exec(
                                ChunkFeedbackService.apply_feedback,
                                tenant_id=current_user.id,
                                reference=reference,
                                is_positive=not prior_thumb,
                            )
                        feedback_result = await thread_pool_exec(
                            ChunkFeedbackService.apply_feedback,
                            tenant_id=current_user.id,
                            reference=reference,
                            is_positive=thumb_raw is True,
                        )
                        logging.debug(
                            "Chunk feedback applied: %s succeeded, %s failed",
                            feedback_result["success_count"],
                            feedback_result["fail_count"],
                        )
            except Exception as e:
                logging.warning("Failed to apply chunk feedback: %s", e)

        await thread_pool_exec(ConversationService.update_by_id, conv_dict["id"], conv_dict)
        return get_json_result(data=_build_session_response(conv_dict))
    except Exception as ex:
        return server_error_response(ex)


@manager.route("/chats/<chat_id>/sessions/<session_id>/messages/<msg_id>/citation_feedback", methods=["POST"])  # noqa: F821
@login_required
async def citation_feedback(chat_id, session_id, msg_id):
    """R3 correction capture: persist a user's citation verdict as an R1
    eval-seed entry (query, answer excerpt, clicked citation, verdict). Does
    NOT mutate the conversation or chunk weights — capture only."""
    owned = await _ensure_owned_chat(chat_id)
    if not owned:
        return get_json_result(data=False, message="No authorization.", code=RetCode.AUTHENTICATION_ERROR)
    try:
        req = await get_request_json()
        ok, conv = ConversationService.get_by_id(session_id)
        if not ok or conv.dialog_id != chat_id:
            return get_data_error_result(message="Session not found!")
        citation_index = req.get("citation_index")
        if citation_index is not None:
            try:
                citation_index = int(citation_index)
            except (TypeError, ValueError):
                return get_data_error_result(message="citation_index must be an integer")
        try:
            entry = build_citation_feedback_entry(
                conv.to_dict(),
                message_id=msg_id,
                verdict=str(req.get("verdict") or ""),
                citation_index=citation_index,
                note=str(req.get("note") or ""),
                figure_label=str(req.get("figure_label") or ""),
                figure_subject=str(req.get("figure_subject") or ""),
            )
        except ValueError as bad_input:
            return get_data_error_result(message=str(bad_input))
        path = await thread_pool_exec(append_citation_feedback, entry)
        logging.info("Citation feedback captured: verdict=%s citation=%s → %s", entry["provenance"]["verdict"], citation_index, path)
        return get_json_result(data={"entry_id": entry["id"]})
    except Exception as ex:
        return server_error_response(ex)


@manager.route("/eval/citation_feedback", methods=["POST"])  # noqa: F821
@login_required
async def direct_citation_feedback():
    """Self-contained citation-verdict capture: the caller supplies the citation
    fields directly (no RAGFlow message id needed), so clients that hold the
    reference chunk — e.g. rf-chat — can feed the same gold set. Capture only."""
    try:
        req = await get_request_json()
        dataset_id = str(req.get("dataset_id") or "")
        if not dataset_id:
            return get_data_error_result(message="`dataset_id` is required.")
        if not await thread_pool_exec(KnowledgebaseService.accessible, kb_id=dataset_id, user_id=current_user.id):
            return get_data_error_result(message=f"You don't own the dataset {dataset_id}")
        entry = build_direct_feedback_entry(
            question=str(req.get("question") or ""),
            dataset_id=dataset_id,
            verdict=str(req.get("verdict") or ""),
            doc_id=str(req.get("doc_id") or ""),
            doc_name=str(req.get("doc_name") or ""),
            page=req.get("page"),
            image_id=str(req.get("image_id") or ""),
            citation_index=req.get("citation_index"),
            answer_excerpt=str(req.get("answer_excerpt") or ""),
            note=str(req.get("note") or ""),
            figure_label=str(req.get("figure_label") or ""),
            figure_subject=str(req.get("figure_subject") or ""),
        )
    except ValueError as bad_input:
        return get_data_error_result(message=str(bad_input))
    try:
        path = await thread_pool_exec(append_citation_feedback, entry)
        logging.info("Direct citation feedback: verdict=%s dataset=%s → %s", entry["provenance"]["verdict"], req.get("dataset_id"), path)
        return get_json_result(data={"entry_id": entry["id"]})
    except Exception as ex:
        return server_error_response(ex)


@manager.route("/chat/audio/speech", methods=["POST"])  # noqa: F821
@login_required
async def tts():
    req = await get_request_json()
    text = req["text"]

    try:
        default_tts_model_config = get_tenant_default_model_by_type(current_user.id, LLMType.TTS)
    except Exception as e:
        return get_data_error_result(message=str(e))

    tts_mdl = LLMBundle(current_user.id, default_tts_model_config)

    def stream_audio():
        try:
            for txt in re.split(r"[，。/《》？；：！\n\r:;]+", text):
                for chunk in tts_mdl.tts(txt):
                    yield chunk
        except Exception as e:
            yield ("data:" + json.dumps({"code": 500, "message": str(e), "data": {"answer": "**ERROR**: " + str(e)}}, ensure_ascii=False)).encode("utf-8")

    resp = Response(stream_audio(), mimetype="audio/mpeg")
    resp.headers.add_header("Cache-Control", "no-cache")
    resp.headers.add_header("Connection", "keep-alive")
    resp.headers.add_header("X-Accel-Buffering", "no")
    return resp


@manager.route("/chat/audio/transcription", methods=["POST"])  # noqa: F821
@login_required
async def transcription():
    req = await request.form
    stream_mode = req.get("stream", "false").lower() == "true"
    files = await request.files
    if "file" not in files:
        return get_data_error_result(message="Missing 'file' in multipart form-data")

    uploaded = files["file"]

    ALLOWED_EXTS = {
        ".wav",
        ".mp3",
        ".m4a",
        ".aac",
        ".flac",
        ".ogg",
        ".webm",
        ".opus",
        ".wma",
    }

    filename = uploaded.filename or ""
    suffix = os.path.splitext(filename)[-1].lower()
    if suffix not in ALLOWED_EXTS:
        return get_data_error_result(message=f"Unsupported audio format: {suffix}. Allowed: {', '.join(sorted(ALLOWED_EXTS))}")

    fd, temp_audio_path = tempfile.mkstemp(suffix=suffix)
    os.close(fd)
    await uploaded.save(temp_audio_path)

    try:
        default_asr_model_config = get_tenant_default_model_by_type(current_user.id, LLMType.ASR)
    except Exception as e:
        return get_data_error_result(message=str(e))

    asr_mdl = LLMBundle(current_user.id, default_asr_model_config)
    if not stream_mode:
        text = asr_mdl.transcription(temp_audio_path)
        try:
            os.remove(temp_audio_path)
        except Exception as e:
            logging.error(f"Failed to remove temp audio file: {str(e)}")
        if "**ERROR**" in text:
            return get_data_error_result(message=text)
        return get_json_result(data={"text": text})

    async def event_stream():
        try:
            for evt in asr_mdl.stream_transcription(temp_audio_path):
                yield f"data: {json.dumps(evt, ensure_ascii=False)}\n\n"
        except Exception as e:
            err = {"event": "error", "text": str(e)}
            yield f"data: {json.dumps(err, ensure_ascii=False)}\n\n"
        finally:
            try:
                os.remove(temp_audio_path)
            except Exception as e:
                logging.error(f"Failed to remove temp audio file: {str(e)}")

    return Response(event_stream(), content_type="text/event-stream")


@manager.route("/chat/mindmap", methods=["POST"])  # noqa: F821
@login_required
@validate_request("question", "kb_ids")
async def mindmap():
    req = await get_request_json()
    search_id = req.get("search_id", "")
    search_app = SearchService.get_detail(search_id) if search_id else {}
    search_config = search_app.get("search_config", {}) if search_app else {}
    kb_ids = search_config.get("kb_ids", [])
    kb_ids.extend(req["kb_ids"])
    kb_ids = list(set(kb_ids))

    mind_map = await gen_mindmap(req["question"], kb_ids, search_app.get("tenant_id", current_user.id), search_config)
    if "error" in mind_map:
        return server_error_response(Exception(mind_map["error"]))
    return get_json_result(data=mind_map)


@manager.route("/chat/recommendation", methods=["POST"])  # noqa: F821
@login_required
@validate_request("question")
async def recommendation():
    req = await get_request_json()

    search_id = req.get("search_id", "")
    search_config = {}
    if search_id:
        if search_app := SearchService.get_detail(search_id):
            search_config = search_app.get("search_config", {})

    question = req["question"]

    chat_id = search_config.get("chat_id", "")
    if chat_id:
        chat_model_config = resolve_model_config(current_user.id, LLMType.CHAT, chat_id)
    else:
        chat_model_config = get_tenant_default_model_by_type(current_user.id, LLMType.CHAT)
    chat_mdl = LLMBundle(current_user.id, chat_model_config)

    gen_conf = resolve_llm_setting(search_config.get("llm_setting"))
    if "parameter" in gen_conf:
        del gen_conf["parameter"]
    prompt = load_prompt("related_question")
    ans = await chat_mdl.async_chat(
        prompt,
        [
            {
                "role": "user",
                "content": f"\nKeywords: {question}\nRelated search terms:\n    ",
            }
        ],
        gen_conf,
    )
    return get_json_result(data=[re.sub(r"^[0-9]\. ", "", a) for a in ans.split("\n") if re.match(r"^[0-9]\. ", a)])


@manager.route("/chat/completions", methods=["POST"])  # noqa: F821
@login_required
async def session_completion(chat_id_in_arg=""):
    """Handle chat completion requests, streaming or non-streaming, scoped to the authenticated user."""
    req = await get_request_json()
    # RC-258 (invariant 260): async_chat binds tools from **req; refuse client tools before any side effect.
    refused_keys = refused_client_chat_keys(req)
    if refused_keys:
        return get_data_error_result(message=refused_client_chat_keys_message(refused_keys))
    normalized, error = _normalize_completion_messages(req)
    if error:
        return error
    request_messages, request_msg = normalized
    pass_all_history_messages = _get_bool_request_flag(req, "pass_all_history_messages", "pass_all_history", default=False)
    store_history_messages = _get_bool_request_flag(req, "store_history_messages", "store_history", default=True)
    if not store_history_messages and not pass_all_history_messages:
        return get_data_error_result(message="`pass_all_history_messages` must be true when `store_history_messages` is false.")
    msg = request_msg
    message_id = request_msg[-1].get("id")
    chat_id = req.pop("chat_id", "") or ""
    chat_id = chat_id or chat_id_in_arg
    session_id = req.pop("session_id", "") or req.pop("conversation_id", "") or ""
    chat_model_id = req.pop("llm_id", "")

    chat_model_config = pop_generation_config(req)

    try:
        conv = None
        if session_id and not chat_id:
            return get_data_error_result(message="`chat_id` is required when `session_id` is provided.")

        if chat_id:
            if not await _ensure_owned_chat(chat_id):
                return get_json_result(
                    data=False,
                    message="no authorization",
                    code=RetCode.AUTHENTICATION_ERROR,
                )
            e, dia = await thread_pool_exec(DialogService.get_by_id, chat_id)
            if not e:
                return get_data_error_result(message="Chat not found!")
            if session_id:
                e, conv = await thread_pool_exec(ConversationService.get_by_id, session_id)
                if not e:
                    return get_data_error_result(message="Session not found!")
                if conv.dialog_id != chat_id:
                    return get_data_error_result(message="Session does not belong to this chat!")
            else:
                conv = await _create_session_for_completion(chat_id, dia, _effective_session_user_id(req))
                session_id = conv.id

            if pass_all_history_messages:
                conv.message = deepcopy(request_messages)
                msg = request_msg
            else:
                if not conv.message:
                    conv.message = []
                conv.message.append(deepcopy(request_msg[-1]))
                msg = []
                for m in conv.message:
                    if m["role"] == "system":
                        continue
                    if m["role"] == "assistant" and not msg:
                        continue
                    msg.append(m)
        else:
            dia = _build_default_completion_dialog()

        req.pop("messages", None)
        req.pop("question", None)

        if conv is not None:
            if not conv.reference:
                conv.reference = []
            conv.reference = [r for r in conv.reference if r]
            prev_reference = conv.reference[-1] if conv.reference else None
            conv.reference.append({"chunks": [], "doc_aggs": []})
            if "prior_reference" not in req and prev_reference:
                req["prior_reference"] = prev_reference

        if chat_model_id:
            if not await thread_pool_exec(get_api_key, tenant_id=dia.tenant_id, model_name=chat_model_id):
                return get_data_error_result(message=f"Cannot use specified model {chat_model_id}.")
            dia.llm_id = chat_model_id
            dia.tenant_llm_id = None
            dia.llm_setting = chat_model_config
        else:
            if not dia.llm_id:
                logging.info("empty chat_model_id in req, use default chat model.")
                _, tenant_info = TenantService.get_by_id(dia.tenant_id)
                if not tenant_info or not tenant_info.llm_id:
                    raise LookupError("No default chat model for tenant.")
                dia.llm_id = tenant_info.llm_id
            merge_generation_config(dia, chat_model_config)

        legacy = _get_bool_request_flag(
            req,
            "legacy",
            default=False,
        )
        stream_mode = req.pop("stream", True)

        def _format_answer(ans):
            """Wrap a raw answer dict with session and chat identifiers."""
            formatted = structure_answer(conv, ans, message_id, session_id)
            if chat_id:
                formatted["chat_id"] = chat_id
            return formatted

        async def _iter_sse_payloads():
            """Yield SSE 'data:' strings for each chat chunk (legacy + standard formatting)."""
            if legacy:
                # v0.23.0-style streaming: emit accumulated answer text and
                # reconstruct raw <think>...</think> markers from the newer
                # start_to_think/end_to_think events.
                legacy_answer = ""
                final_answer = None
                async for ans in async_chat(dia, msg, True, session_id=session_id, **req):
                    ans = _format_answer(ans)
                    if ans.get("final"):
                        final_answer = ans
                        continue
                    if ans.get("start_to_think"):
                        legacy_answer += "<think>"
                        legacy_chunk = {**ans, "answer": legacy_answer}
                        legacy_chunk.pop("start_to_think", None)
                        legacy_chunk.pop("end_to_think", None)
                        payload = _sanitize_json_floats({"code": 0, "message": "", "data": legacy_chunk})
                        yield "data:" + json.dumps(payload, ensure_ascii=False) + "\n\n"
                        continue
                    if ans.get("end_to_think"):
                        legacy_answer += "</think>"
                        legacy_chunk = {**ans, "answer": legacy_answer}
                        legacy_chunk.pop("start_to_think", None)
                        legacy_chunk.pop("end_to_think", None)
                        payload = _sanitize_json_floats({"code": 0, "message": "", "data": legacy_chunk})
                        yield "data:" + json.dumps(payload, ensure_ascii=False) + "\n\n"
                        continue
                    delta = ans.get("answer") or ""
                    if not delta:
                        continue
                    legacy_answer += delta
                    legacy_chunk = {**ans, "answer": legacy_answer}
                    legacy_chunk.pop("start_to_think", None)
                    legacy_chunk.pop("end_to_think", None)
                    payload = _sanitize_json_floats({"code": 0, "message": "", "data": legacy_chunk})
                    yield "data:" + json.dumps(payload, ensure_ascii=False) + "\n\n"
                if final_answer is not None:
                    # Vision/citation contract (carried across rebase): strip
                    # internal answer markers from the user-visible final.
                    visible = _extract_visible_answer(final_answer.get("answer") or legacy_answer)
                    final_chunk = {**final_answer, "answer": visible}
                    final_chunk.pop("start_to_think", None)
                    final_chunk.pop("end_to_think", None)
                    payload = _sanitize_json_floats({"code": 0, "message": "", "data": final_chunk})
                    yield "data:" + json.dumps(payload, ensure_ascii=False) + "\n\n"
            else:
                async for ans in async_chat(dia, msg, True, session_id=session_id, **req):
                    if ans.get("final"):
                        ans["answer"] = _extract_visible_answer(ans.get("answer", ""))
                    ans = _format_answer(ans)
                    payload = _sanitize_json_floats({"code": 0, "message": "", "data": ans})
                    yield "data:" + json.dumps(payload, ensure_ascii=False) + "\n\n"

        async def _generate_and_persist(out_queue):
            """Drive generation to completion and PERSIST, independent of the client.

            Runs as a detached task. Even if the SSE relay below is cancelled because the
            user navigated away, this keeps generating and saves the answer in the finally,
            so it is present when they return. Output is relayed to the client via out_queue.
            """
            async def _persist():
                if conv is not None:
                    try:
                        await thread_pool_exec(ConversationService.update_by_id, conv.id, conv.to_dict())
                    except Exception:
                        logging.exception("Failed to persist conversation %s", session_id)

            last_persist = 0.0
            # Invariant 199: silent work below (grounding, non-stream answers, retrieval) reports liveness to the relay.
            with liveness_reporter(_queue_liveness_reporter(out_queue)):
                try:
                    async for payload in _iter_sse_payloads():
                        await out_queue.put(payload)
                        # Incremental, throttled save so the answer-so-far is visible if the user
                        # returns to the chat WHILE it is still generating — not only on completion.
                        now = asyncio.get_running_loop().time()
                        if now - last_persist >= _COMPLETION_PERSIST_INTERVAL_SECONDS:
                            await _persist()
                            last_persist = now
                except Exception as ex:
                    logging.exception(ex)
                    await out_queue.put(
                        "data:" + json.dumps({"code": 500, "message": str(ex), "data": {"answer": "**ERROR**: " + str(ex), "reference": []}}, ensure_ascii=False) + "\n\n"
                    )
                finally:
                    await _persist()  # always save the final/complete state
                    await out_queue.put("data:" + json.dumps({"code": 0, "message": "", "data": True}, ensure_ascii=False) + "\n\n")
                    await out_queue.put(_STREAM_DONE)

        if stream_mode:
            # Decouple generation/persistence from the client connection: the generator runs
            # in a detached task (kept alive via _PENDING_COMPLETION_TASKS) and the response
            # only relays its output. A client disconnect cancels the relay, NOT the save.
            sse_queue: asyncio.Queue = asyncio.Queue()
            gen_task = asyncio.create_task(_generate_and_persist(sse_queue))
            _PENDING_COMPLETION_TASKS.add(gen_task)
            gen_task.add_done_callback(_PENDING_COMPLETION_TASKS.discard)

            resp = Response(
                _relay_sse_with_keepalive(sse_queue, _STREAM_DONE, producer=gen_task,
                                          idle_timeout=_sse_idle_timeout_for(dia.llm_setting)),
                mimetype="text/event-stream",
            )
            resp.headers.add_header("Cache-control", "no-cache")
            resp.headers.add_header("Connection", "keep-alive")
            resp.headers.add_header("X-Accel-Buffering", "no")
            resp.headers.add_header("Content-Type", "text/event-stream; charset=utf-8")
            return resp

        answer = None
        async for ans in rag_agent(dia, msg, False, session_id=session_id, **req):
            answer = _format_answer(ans)
            if conv is not None and store_history_messages:
                await thread_pool_exec(ConversationService.update_by_id, conv.id, conv.to_dict())
            break
        return get_json_result(data=_sanitize_json_floats(answer))
    except Exception as ex:
        return server_error_response(ex)
