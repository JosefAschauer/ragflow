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
import datetime
import json
import logging
import math
import os
import re
from copy import deepcopy
from typing import Tuple
from jinja2.sandbox import SandboxedEnvironment
import json_repair

from common.misc_utils import hash_str2int
from common.string_utils import strip_markup
from rag.nlp import rag_tokenizer
from rag.prompts.template import load_prompt
from rag.utils.sections import SECTION_GROUP_KEY
from rag.utils.vision_rag import CITED_CONTENT_FIELD
from api.db.services.reference_payload import chunk_has_vision_provenance, chunk_is_visual_artifact
from common.constants import TAG_FLD
from common.token_utils import get_encoder, num_tokens_from_string

STOP_TOKEN = "<|STOP|>"
COMPLETE_TASK = "complete_task"
INPUT_UTILIZATION = 0.5
KNOWLEDGE_SEPARATOR = "\n\n------\n\n"
# A grounded evidence block's header (`[Evidence N, Page P | …]`), repeated on a window remainder (invariant 231).
_EVIDENCE_HEADER_RE = re.compile(r"\[Evidence\s+\d+,[^\]]*\]")
_LEADING_RULE_RE = re.compile(r"^-{6}\s*")  # the separator's rule a split can leave at a remainder's start
# Same reserve vision_pipeline uses when it cannot count structured image parts.
IMAGE_TOKEN_RESERVE = 2000
_PROMPT_RATIO_BY_MODEL: dict[str, float] = {}


def derive_prompt_budget(
    window: int,
    other_tokens: int = 0,
    output_reserve: int = 0,
    observed_ratio: float = 1.0,
) -> int:
    """Remaining LOCAL tokens for one payload part after everything else is reserved.

    Provider tokens ≈ local * observed_ratio. Convert the window into local
    units first so evidence selected on cl100k counts cannot fill a remainder
    that the provider will reject.
    """
    window = int(window or 0)
    if window <= 0:
        return 0
    ratio = float(observed_ratio) if observed_ratio and observed_ratio > 0 else 1.0
    reserve = max(0, int(output_reserve or 0))
    other = max(0, int(other_tokens or 0))
    local_window = int((window - reserve) / ratio)
    return max(0, local_window - other)


def prompt_payload_tokens(
    prompt: str,
    history: list | None = None,
    image_count: int = 0,
    tool_tokens: int = 0,
) -> int:
    """Tokens of the payload that will actually be sent, including image parts and bound tools."""
    total = counted_prompt_tokens(prompt or "")
    for msg in history or []:
        if not isinstance(msg, dict):
            continue
        content = msg.get("content")
        if isinstance(content, str):
            total += counted_prompt_tokens(content)
            continue
        if not isinstance(content, list):
            continue
        for part in content:
            if not isinstance(part, dict):
                continue
            text = part.get("text")
            if isinstance(text, str) and text:
                total += counted_prompt_tokens(text)
            if (
                part.get("type") in {"image_url", "image", "input_image"}
                or "inline_data" in part
                or "image_url" in part
            ):
                total += IMAGE_TOKEN_RESERVE
    total += max(0, int(image_count or 0)) * IMAGE_TOKEN_RESERVE
    total += max(0, int(tool_tokens or 0))
    return total


def _split_evidence_units(text: str) -> list[str]:
    """Paragraphs, then sentences, then lines. Never mid-token, never mid-sentence."""
    text = (text or "").strip()
    if not text:
        return []
    paragraphs = [part.strip() for part in re.split(r"\n\s*\n+", text) if part.strip()]
    blocks = paragraphs or [text]
    units: list[str] = []
    for block in blocks:
        sentences = [part.strip() for part in re.split(r"(?<=[.!?])\s+", block) if part.strip()]
        if len(sentences) > 1:
            units.extend(sentences)
            continue
        lines = [part.strip() for part in block.splitlines() if part.strip()]
        units.extend(lines if len(lines) > 1 else [block])
    return units


def longest_prefix_under_budget(text: str, budget: int, cost) -> tuple[str | None, dict]:
    """Keep the ranked unit. If it cannot fit whole, keep its leading sentences.

    A retrieved chunk is never omitted while any leading sentence still fits.
    Later chunks only receive whatever budget remains after that prefix.
    """
    units = _split_evidence_units(text)
    total = len(units) or (1 if text.strip() else 0)
    if not text or budget <= 0:
        return None, {"kept": 0, "total": total, "reduced": False}
    if cost(text) <= budget:
        return text, {"kept": total, "total": total, "reduced": False, "remainder": ""}
    kept: list[str] = []
    for unit in units:
        candidate = " ".join(kept + [unit]) if kept else unit
        if cost(candidate) <= budget:
            kept.append(unit)
            continue
        break
    remainder = " ".join(units[len(kept):])
    if not kept:
        return None, {"kept": 0, "total": total, "reduced": True, "remainder": text}
    return " ".join(kept), {"kept": len(kept), "total": total, "reduced": True, "remainder": remainder}


def partition_evidence_windows(units: list[str], budget: int, cost, record_out: list | None = None) -> tuple[list[list[str]], list[str]]:
    """Pack ranked units into 1..N windows. Never skip a unit that can fit.

    `cost(unit_list)` is the token cost of rendering that list as one window.
    An oversized unit is split at sentence boundaries across adjacent windows.
    Units that still cannot fit any window are returned in `omitted` so the
    caller can surface overflow instead of silently dropping them.

    `record_out` (invariant 231, Commit I): when a list is passed it receives one record
    per window and per omitted unit, `{window, units, chars, tokens, omitted}`, where
    `units` are positions in `units` (a split unit's prefix and remainder keep their source
    position). Packing is identical with or without it.

    Invariant 231 (S-C C2d): a remainder that continues in a later window starts with the
    last `[Evidence N, …]` header of the text before it, so every window names the evidence
    it carries; the header is counted in that window's cost. A remainder that starts at the
    next block keeps that block's own header; when the carried header is what does not fit,
    the remainder continues bare (the split as before). A prefix that is headers only (no
    sentence of the evidence fits) is no progress: the unit is omitted. Text without headers
    packs as before.
    """
    windows: list[list[str]] = []
    window_sources: list[list[int]] = []
    omitted: list[str] = []
    omitted_sources: list[int] = []
    current: list[str] = []
    current_sources: list[int] = []
    # (position, text, the remainder without a carried header or None)
    queue = [(pos, unit, None) for pos, unit in enumerate(units) if (unit or "").strip()]
    while queue:
        pos, unit, bare = queue.pop(0)
        trial = current + [unit]
        if cost(trial) <= budget:
            current.append(unit)
            current_sources.append(pos)
            continue
        if current:
            windows.append(current)
            window_sources.append(current_sources)
            current = []
            current_sources = []
            queue.insert(0, (pos, unit, bare))
            continue
        prefix, info = longest_prefix_under_budget(unit, budget, lambda text: cost([text]))
        headers_only = bool(prefix) and bool(_EVIDENCE_HEADER_RE.search(prefix)) \
            and not re.search(r"\w", _EVIDENCE_HEADER_RE.sub("", prefix))
        if prefix and not headers_only:
            windows.append([prefix])
            window_sources.append([pos])
            remainder = (info.get("remainder") or "").strip()
            if remainder:
                headers = _EVIDENCE_HEADER_RE.findall(prefix)
                at_next_block = _LEADING_RULE_RE.sub("", remainder)
                if _EVIDENCE_HEADER_RE.match(at_next_block):
                    queue.insert(0, (pos, at_next_block, None))  # the next block brings its own header
                elif headers:
                    queue.insert(0, (pos, f"{headers[-1]}\n{remainder}", remainder))
                else:
                    queue.insert(0, (pos, remainder, None))
            continue
        if bare is not None:
            # the carried header is what does not fit: continue bare, as before the header was carried
            queue.insert(0, (pos, bare, None))
            continue
        logging.warning("irreducible evidence unit cannot fit any answer window tokens=%s", counted_prompt_tokens(unit))
        omitted.append(unit)
        omitted_sources.append(pos)
    if current:
        windows.append(current)
        window_sources.append(current_sources)
    if record_out is not None:
        for window_i, (window, sources) in enumerate(zip(windows, window_sources)):
            record_out.append({"window": window_i, "units": sources, "chars": sum(len(unit) for unit in window),
                               "tokens": cost(window), "omitted": False})
        for pos, unit in zip(omitted_sources, omitted):
            record_out.append({"window": None, "units": [pos], "chars": len(unit), "tokens": cost([unit]), "omitted": True})
    return windows, omitted


def merge_window_answers(parts: list[str], failed_out: list | None = None) -> str:
    """Concatenate window answers. Preserve citations. Do not synthesize. A failed window (error text) is
    left out and logged; when every window failed, the first error is the answer. `failed_out` (invariant
    231, S-C C2e): when a list is passed it receives the position of every failed window."""
    cleaned: list[str] = []
    errors: list[str] = []
    seen: set[str] = set()
    for window_i, part in enumerate(parts):
        text = (part or "").strip()
        if text.startswith("**ERROR**"):
            logging.warning("answer window failed; left out of the merged answer: %s", text)
            errors.append(text)
            if failed_out is not None:
                failed_out.append(window_i)
            continue
        if not text or text in seen:
            continue
        seen.add(text)
        cleaned.append(text)
    if not cleaned and errors:
        return errors[0]
    return "\n\n".join(cleaned)


def keep_text_units_under_budget(units: list[str], budget: int, separator: str = KNOWLEDGE_SEPARATOR) -> list[str]:
    """Keep whole units that still fit. Skip an oversized unit; do not stop."""
    kept: list[str] = []
    for unit in units:
        if not unit:
            continue
        candidate = separator.join(kept + [unit]) if kept else unit
        if counted_prompt_tokens(candidate) <= budget:
            kept.append(unit)
            continue
        logging.info(
            "dropped whole evidence unit tokens=%s remaining_units=%s",
            counted_prompt_tokens(unit),
            len(units) - len(kept) - 1,
        )
    return kept


def counted_prompt_tokens(text: str) -> int:
    """Token count for a budget path. Tokenizer failure is fail-closed.

    `num_tokens_from_string` returns 0 on any exception, which would make every
    subtracted term vanish and the remainder equal the whole window. A non-empty
    string that cannot be counted is treated as irreducible overflow so the
    turn surfaces instead of sending an unmetered prompt.
    """
    raw = text or ""
    if not raw:
        return 0
    enc = get_encoder()  # upstream #18986: built on first use; a missing BPE table fails loudly
    try:
        return len(enc.encode(raw))
    except Exception:
        logging.exception("tokenizer failed on budget path; treating as irreducible overflow")
        return 10**9


def remember_prompt_ratio(model_key: str, local_prompt_tokens: int, provider_prompt_tokens: int) -> None:
    if not model_key or local_prompt_tokens <= 0 or provider_prompt_tokens <= 0:
        return
    ratio = provider_prompt_tokens / local_prompt_tokens
    if ratio < 0.5 or ratio > 2.5:
        logging.warning("ignoring implausible tokenizer ratio %.3f for %s", ratio, model_key)
        return
    _PROMPT_RATIO_BY_MODEL[str(model_key)] = ratio


def observed_prompt_ratio(model_key: str | None) -> float:
    if not model_key:
        return 1.0
    return _PROMPT_RATIO_BY_MODEL.get(str(model_key), 1.0)


def record_prompt_ratio_from_model(mdl, local_prompt_tokens: int) -> None:
    """Learn provider/local prompt-token ratio from the last completed call."""
    usage = getattr(mdl, "last_usage", None) or {}
    provider = 0
    if isinstance(usage, dict):
        provider = int(usage.get("prompt_tokens") or 0)
    model_key = (
        ((getattr(mdl, "model_config", None) or {}).get("llm_name"))
        or getattr(mdl, "model_name", None)
        or getattr(mdl, "model", None)
        or ""
    )
    remember_prompt_ratio(str(model_key), int(local_prompt_tokens or 0), provider)


def reduce_history_to_fit(messages: list, budget: int) -> tuple[int, list]:
    """Drop oldest middle turns whole. Never drop the system or the last user turn.

    Returns (token_count, kept_messages). Does not slice inside a turn.
    """
    if not messages:
        return 0, []
    kept = [dict(m) for m in messages]

    def _content(msg) -> str:
        content = msg.get("content")
        if isinstance(content, str):
            return content
        return ""

    def _total(ms) -> int:
        return sum(counted_prompt_tokens(_content(m)) for m in ms)

    while _total(kept) > budget and len(kept) > 2:
        # Prefer dropping the oldest non-system, non-final turn.
        drop_at = None
        for idx, msg in enumerate(kept[:-1]):
            if idx == 0 and msg.get("role") == "system":
                continue
            drop_at = idx
            break
        if drop_at is None:
            break
        dropped = kept.pop(drop_at)
        logging.info(
            "dropped whole history turn role=%s tokens=%s remaining_turns=%s",
            dropped.get("role"),
            counted_prompt_tokens(_content(dropped)),
            len(kept),
        )
    return _total(kept), kept


def get_value(d, k1, k2):
    if d.get(k1) is not None:
        return d[k1]
    return d.get(k2)


def _normalize_scalar(value):
    while isinstance(value, (list, tuple)):
        if not value:
            return None
        value = value[0]
    return value


def _chunk_page_num(chunk: dict):
    page_num = _normalize_scalar(get_value(chunk, "page_num", "page_num_int"))
    if page_num is not None:
        return page_num
    positions = get_value(chunk, "positions", "position_int") or []
    if isinstance(positions, list) and positions:
        first = positions[0]
        if isinstance(first, (list, tuple)) and first:
            return first[0]
    return None


def _chunk_grounded_bbox(chunk: dict) -> str:
    """`bbox=x0,y0,x1,y1` for a grounded region, else "".

    The bbox tells the model WHICH part of the page the evidence came from. It
    used to be smuggled inside the chunk's content text; it now travels as a
    structured `kb_prompt` node next to Page/Scope/Evidence, so the information
    survives without the content carrying prompt scaffolding.
    """
    bbox = chunk.get("grounded_bbox") or []
    if not (isinstance(bbox, (list, tuple)) and len(bbox) == 4):
        return ""
    try:
        return "bbox={},{},{},{}".format(*(int(v) for v in bbox))
    except (TypeError, ValueError):
        return ""


def chunk_raw_text(chunk: dict) -> str:
    """The chunk's RETRIEVAL text — never the prompt representation.

    The key order is load-bearing: `_chunk_prompt_content` writes its output to
    `content`, so a formatter that READ `content` first would re-wrap its own
    output (that is how the "[Visual grounding] … [Visual grounding] …" doubling
    happened on every session reload and every carried-forward chunk). Reading
    `content_with_weight` first makes the prompt/wire formatters idempotent.
    """
    return get_value(chunk, "content_with_weight", "content") or ""


def _chunk_prompt_content(chunk: dict) -> str:
    """The chunk as the LLM sees it: VLM expansion (when present) + retrieval text.

    The old `[Visual grounding] page N, scope=…, source=…` block is gone: it is
    redundant with the `├── Page:` / `├── Scope:` / `├── Evidence:` nodes that
    `kb_prompt` already draws for every chunk (see below), and shipping it inside
    `content` is what leaked prompt scaffolding into the UI and the DB.
    """
    content = chunk_raw_text(chunk).strip()
    vision_expansion = (chunk.get("vision_expansion") or "").strip()
    if not vision_expansion:
        return content
    return PROMPT_JINJA_ENV.from_string(EVIDENCE_CHUNK_PROMPT_TEMPLATE).render(
        vision_expansion=vision_expansion,
        retrieved_text=content,
    ).strip()


def chunks_format(reference):
    """The WIRE/persisted representation of retrieved chunks (API + UI + DB).

    Ships the chunk's own retrieval text plus the grounding facts as STRUCTURED
    fields — never the prompt scaffolding (that belongs to `kb_prompt` alone).
    Idempotent by construction: `chunks_format(chunks_format(x)) ==
    chunks_format(x)`, which is what makes session reload (`chat_api.get_session`)
    and follow-up carry-forward safe.
    """
    if not reference or not isinstance(reference, dict):
        return []
    raw_chunks = reference.get("chunks", [])
    if not isinstance(raw_chunks, list):
        return []
    return [
        {
            "id": get_value(chunk, "chunk_id", "id"),
            # A page-scope hit's retrieval text is the whole page (`CITED_CONTENT_FIELD`); the
            # citation shows the text of the chunk its id names.
            "content": chunk.get(CITED_CONTENT_FIELD) or chunk_raw_text(chunk),
            "page_num": _chunk_page_num(chunk),
            "vision_scope": chunk.get("vision_scope"),
            "source_pdf_sha256": chunk.get("source_pdf_sha256"),
            "source_region_provenance": chunk.get("source_region_provenance"),
            "grounded_bbox": chunk.get("grounded_bbox"),
            "vision_hit": chunk.get("vision_hit"),
            "vision_expansion": chunk.get("vision_expansion"),
            "document_id": get_value(chunk, "doc_id", "document_id"),
            "document_name": get_value(chunk, "docnm_kwd", "document_name"),
            "dataset_id": get_value(chunk, "kb_id", "dataset_id"),
            "image_id": (
                get_value(chunk, "image_id", "img_id")
                if chunk_is_visual_artifact(chunk) or chunk_has_vision_provenance(chunk)
                else ""
            ),
            "display_image_id": get_value(chunk, "display_image_id", "display_img_id"),
            "display_positions": get_value(chunk, "display_positions", "display_position_int"),
            "artifact_label": chunk.get("artifact_label"),
            "artifact_relation": chunk.get("artifact_relation"),
            "artifact_relation_ver": chunk.get("artifact_relation_ver"),
            "artifact_boundary_json": chunk.get("artifact_boundary_json"),
            "positions": get_value(chunk, "positions", "position_int"),
            "url": chunk.get("url"),
            "similarity": chunk.get("similarity"),
            "vector_similarity": chunk.get("vector_similarity"),
            "term_similarity": chunk.get("term_similarity"),
            "row_id": chunk.get("row_id"),
            "doc_type": get_value(chunk, "doc_type_kwd", "doc_type"),
            # Vision-origin markers: let the UI tell a real visual artifact
            # (figure/table/page or vision-retrieved embedded image) from a
            # prose provenance page-crop, so the figure strip hides blanks
            # without dropping embedded images (which land in vision).
            "modality": chunk.get("modality"),
            "source_branch": chunk.get("source_branch"),
            "source_chunk_ids_kwd": chunk.get("source_chunk_ids_kwd"),
            "vision_region_chunk_id_kwd": chunk.get("vision_region_chunk_id_kwd"),
            "document_metadata": chunk.get("document_metadata"),
            # §8 citation card: region-backed per-member gold for a tier1 GROUP
            # ({region_id, image_id, positions, content, source_chunk_id}); None for
            # non-GROUP chunks and native-text/OCR-only GROUPs.
            "members": chunk.get("members"),
            # Invariant 157: a group member's display panel for the citation hover, and the
            # member's own box inside it (fractions of the panel). The member stays the cited
            # unit; None when the chunk is not a member of a group with a panel.
            "artifact_group_id": chunk.get("artifact_group_id"),
            "group_display_image_id": chunk.get("group_display_image_id"),
            "group_display_kind": chunk.get("group_display_kind"),
            "group_display_highlight": chunk.get("group_display_highlight"),
        }
        for chunk in raw_chunks
        if isinstance(chunk, dict)
    ]


def message_fit_in(msg, max_length=4000):
    if max_length <= 0:
        logging.debug("message_fit_in normalizing non-positive max_length=%s to 8192", max_length)
        max_length = 8192

    def count():
        nonlocal msg
        tks_cnts = []
        for m in msg:
            tks_cnts.append({"role": m["role"], "count": num_tokens_from_string(m["content"])})
        total = 0
        for m in tks_cnts:
            total += m["count"]
        return total

    def trim_content(content, limit):
        limit = max(0, limit)
        enc = get_encoder()
        return enc.decode(enc.encode(content)[:limit])

    c = count()
    if c < max_length:
        return c, msg

    msg_ = [m for m in msg if m["role"] == "system"]
    if len(msg) > 1:
        msg_.append(msg[-1])
    msg = msg_
    c = count()
    if c < max_length:
        return c, msg

    ll = num_tokens_from_string(msg_[0]["content"])
    ll2 = num_tokens_from_string(msg_[-1]["content"])
    total = ll + ll2
    if total <= 0:
        # Don't include the per-message role list in cleartext: CodeQL
        # flags this as clear-text-logging-sensitive-data because msg
        # carries user-controlled conversation content. The token
        # counts already capture what this debug line needs to convey.
        # codeql[py/clear-text-logging-sensitive-data] False positive:
        # only token counts and limits are logged; the message contents
        # were intentionally dropped from this debug call (see prior
        # commit) because they carried user content.
        logging.debug(
            "message_fit_in degenerate token counts total=%s max_length=%s ll=%s ll2=%s",
            total,
            max_length,
            ll,
            ll2,
        )
        return 0, msg

    if len(msg) == 1:
        msg[0]["content"] = trim_content(msg[0]["content"], max_length)
        return count(), msg

    if ll / total > 0.8:
        preserved_last = min(ll2, max_length)
        msg[-1]["content"] = trim_content(msg_[-1]["content"], preserved_last)
        remaining = max(0, max_length - preserved_last)
        msg[0]["content"] = trim_content(msg_[0]["content"], remaining)
        return count(), msg

    preserved_system = min(ll, max_length)
    msg[0]["content"] = trim_content(msg_[0]["content"], preserved_system)
    remaining = max(0, max_length - preserved_system)
    msg[-1]["content"] = trim_content(msg_[-1]["content"], remaining)
    return count(), msg


def _normalize_prompt_chunk_text(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip().lower()


def _chunk_evidence_key(chunk: dict):
    doc_id = _normalize_scalar(get_value(chunk, "doc_id", "document_id")) or ""
    image_id = _normalize_scalar(get_value(chunk, "image_id", "img_id")) or ""
    page_num = _chunk_page_num(chunk)
    chunk_id = _normalize_scalar(get_value(chunk, "chunk_id", "id")) or ""
    vision_scope = chunk.get("vision_scope") or ""
    source_branch = chunk.get("source_branch") or ""
    if chunk.get("vision_hit") or chunk.get("vision_expansion") or source_branch.startswith("vision"):
        evidence_scope = vision_scope or ("region" if image_id else "page")
        evidence_id = image_id or chunk_id or f"{doc_id}:{page_num}:{evidence_scope}"
        return ("vision", doc_id, page_num, evidence_scope, evidence_id)
    return ("text", doc_id, page_num, chunk_id or image_id or "")


def _effective_evidence_budget(chunks: list[dict], max_chunks_per_doc: int = 2) -> int:
    for chunk in chunks:
        source_branch = chunk.get("source_branch") or ""
        if chunk.get("vision_hit") or chunk.get("vision_expansion") or source_branch.startswith("vision"):
            return max(max_chunks_per_doc, 4)
    return max_chunks_per_doc


def _dedupe_prompt_chunks(chunks: list[dict], max_chunks_per_doc: int = 2, removed_out: list | None = None,
                          group_ids: set | frozenset = frozenset()) -> list[dict]:
    """Drop duplicate and over-allowance chunks before the prompt budget sees them.

    Every reason a chunk is dropped here is counted and logged: this stage silently
    discarded retrieved evidence, so a missing citation could not be traced back to
    it. The per-document allowance is the caller's (`top_n` on the chat path); the
    remaining fixed allowances are recorded as known gaps in
    `docs/develop/rfc_answer_prompt_budget.md` and are removed under its eval gate.

    Invariant 162: a member of a section group in `group_ids` is part of ONE unit — the group takes one
    per-document allowance slot (all members pass or none), and its members are never text-deduped
    against each other or earlier chunks (a section's repeated line is still the section's text).
    """
    deduped = []
    seen_text = set()
    seen_evidence = set()
    doc_counts = {}
    admitted_groups: set = set()
    refused_groups: set = set()
    drops = {"empty": 0, "per_doc_allowance": 0, "duplicate_text": 0, "duplicate_evidence": 0}
    max_chunks_per_doc = _effective_evidence_budget(chunks, max_chunks_per_doc=max_chunks_per_doc)

    def _drop(chunk, reason):
        drops[reason] += 1
        if removed_out is not None:
            removed_out.append((chunk, reason))

    for chunk in chunks:
        # Dedupe on MARKUP-FREE full text. A 512-char prefix key collapsed
        # same-prefix/different-tail tables into one (RFC cap-removal item 3).
        normalized = _normalize_prompt_chunk_text(strip_markup(chunk_raw_text(chunk)))
        if not normalized:
            _drop(chunk, "empty")
            continue
        doc_id = get_value(chunk, "doc_id", "document_id") or ""
        doc_counts.setdefault(doc_id, 0)
        group_id = chunk.get(SECTION_GROUP_KEY) if group_ids else None
        if group_id in group_ids:
            if group_id not in admitted_groups:
                if group_id in refused_groups or doc_counts[doc_id] >= max_chunks_per_doc:
                    refused_groups.add(group_id)
                    _drop(chunk, "per_doc_allowance")
                    continue
                admitted_groups.add(group_id)
                doc_counts[doc_id] += 1
            seen_text.add(normalized)
            seen_evidence.add(_chunk_evidence_key(chunk))
            deduped.append(chunk)
            continue
        if doc_counts[doc_id] >= max_chunks_per_doc:
            _drop(chunk, "per_doc_allowance")
            continue
        if normalized in seen_text:
            _drop(chunk, "duplicate_text")
            continue
        evidence_key = _chunk_evidence_key(chunk)
        if evidence_key in seen_evidence:
            _drop(chunk, "duplicate_evidence")
            continue
        seen_text.add(normalized)
        seen_evidence.add(evidence_key)
        doc_counts[doc_id] += 1
        deduped.append(chunk)
    if any(drops.values()):
        logging.info(
            "prompt dedupe kept %d of %d chunks (per_doc_allowance=%d): %s",
            len(deduped),
            len(chunks),
            max_chunks_per_doc,
            {reason: count for reason, count in drops.items() if count},
        )
    return deduped


def kb_prompt(
    kbinfos,
    max_tokens,
    hash_id=False,
    max_chunks_per_doc=2,
    return_chunks=False,
    separator="",
    budget_is_exact=False,
    emission_out: list | None = None,
    groups: list[dict] | None = None,
):
    """Render retrieved chunks as prompt evidence, bounded by a token budget.

    ``emission_out`` (optional, appended to): one ``{"id", "status", "kept_chars", "total_chars"}``
    per input chunk, status ``full`` / ``trimmed`` / ``dropped:<budget reason>`` /
    ``removed:<navigation|empty|per_doc_allowance|duplicate_text|duplicate_evidence>`` — what was ACTUALLY
    sent, since the returned chunk copies do not show trimming (invariant 158).

    ``groups`` (optional, invariants 162/231): section-group manifests ``{"id", "members", ...}`` whose
    members carry ``SECTION_GROUP_KEY``. A group is ONE evidence unit (``evidence_units``): one per-document
    allowance slot, no text dedupe or sentence trimming inside it, rendered as one block (a unit header from
    ``section_unit_block.md``, then each member's block with its own emitted-order ``ID``), costed together.
    Either every member is emitted (group record ``group:complete``) or emission STOPS there (D1(b)): the group
    record is ``unit:not_sent``, its members and every later unit's chunks are ``dropped:unit_not_sent``
    (later group records ``unit:not_sent``), each naming the unit that stopped it in ``stopped_by``; no
    anchor-alone fallback, no lower-ranked unit takes its place. Singletons keep sentence-trim-and-continue.
    Without ``groups`` the behaviour is exactly the ordinary one, whatever keys the chunks carry.

    The budget is enforced on the block that is ACTUALLY emitted — wrapper nodes,
    document metadata and the caller's `separator` included. Metering the raw chunk
    text while emitting the wrapped block undercounts every unit, so the budget was
    overrun by the accumulated wrapper cost; the historical `* 0.97` was silently
    absorbing that. See `docs/develop/rfc_answer_prompt_budget.md`.

    Reduction is whole-unit at sentence grain: a ranked chunk is kept in full when
    it fits, otherwise its leading sentences are kept. The chunk is omitted only
    when even the first sentence plus wrapper cannot fit. `budget_is_exact`
    distinguishes the two kinds of caller: a caller that has already reserved
    everything else its request will carry passes its exact remaining budget, while
    a caller still passing the model's whole context window keeps the historical
    headroom (it has no other reserve, and several such callers never fit their
    messages at all — the RFC records them as known gaps).
    """
    from api.db.services.document_service import DocumentService
    from api.db.services.doc_metadata_service import DocMetadataService
    from api.db.services.evidence_units import NOT_SENT, evidence_units
    from common.metadata_utils import document_attributes

    from rag.utils.vision_rag import is_navigation_chunk

    # Invariant 160, last line: prompt text is built here on EVERY chat/ask path, after follow-up
    # enforcement and continuation pull-in. A navigation (TOC/index) chunk that still arrives points at
    # content but is not content — never evidence. Logged: it means an upstream guard was bypassed.
    removed: list = [(ck, "navigation") for ck in kbinfos["chunks"] if is_navigation_chunk(ck)]
    if removed:
        logging.warning("kb_prompt: %d navigation chunk(s) reached prompt assembly; removed (invariant 160)", len(removed))
    group_manifest = {str(g["id"]): g for g in (groups or [])}
    group_ids = frozenset(group_manifest)
    prompt_chunks = _dedupe_prompt_chunks([ck for ck in kbinfos["chunks"] if not is_navigation_chunk(ck)],
                                          max_chunks_per_doc=max_chunks_per_doc, removed_out=removed,
                                          group_ids=group_ids)
    if emission_out is not None:
        for ck, reason in removed:
            emission_out.append({"id": get_value(ck, "chunk_id", "id"), "status": f"removed:{reason}", "kept_chars": 0,
                                 "total_chars": len(_chunk_prompt_content(ck) or "")})
    budget = max_tokens if budget_is_exact else max_tokens * 0.97
    separator_tokens = counted_prompt_tokens(separator) if separator else 0

    docs = DocumentService.get_by_ids([get_value(ck, "doc_id", "document_id") for ck in prompt_chunks])

    docs_with_meta = {}
    for d in docs:
        # attributes only: structural keys (the PDF outline) are not document metadata for the model
        docs_with_meta[d.id] = document_attributes(DocMetadataService.get_document_metadata(d.id))
    docs = docs_with_meta
    def draw_node(k, line):
        if line is not None and not isinstance(line, str):
            line = str(line)
        if not line:
            return ""
        return f"\n├── {k}: " + re.sub(r"\n+", " ", line, flags=re.DOTALL)

    knowledges = []
    selected_evidence = []
    selected_chunks = []
    used_token_count = 0
    dropped = []

    def _record(ck, status, kept_chars, total_chars, **extra):
        if emission_out is not None:
            emission_out.append({"id": get_value(ck, "chunk_id", "id"), "status": status, "kept_chars": kept_chars,
                                 "total_chars": total_chars, **extra})

    def _header(ck, i) -> str:
        # The ID is the emitted position, so citation markers stay contiguous
        # regardless of which candidates were dropped.
        cnt = "\nID: {}".format(i if not hash_id else hash_str2int(get_value(ck, "id", "chunk_id"), 500))
        cnt += draw_node("Title", get_value(ck, "docnm_kwd", "document_name"))
        cnt += draw_node("URL", ck['url']) if "url" in ck else ""
        cnt += draw_node("Page", _chunk_page_num(ck))
        cnt += draw_node("Scope", ck.get("vision_scope"))
        cnt += draw_node("Region", _chunk_grounded_bbox(ck))
        cnt += draw_node("Evidence", ck.get("source_branch"))
        cnt += draw_node("Artifact", ck.get("artifact_label"))
        # Render document metadata: the chunk's own `document_metadata` (the same
        # snapshot the UI citation popover shows — issue #14651) takes precedence so
        # the LLM and the user see consistent fields; the per-doc DocMetadataService
        # lookup fills any extra keys (e.g. table-parser metadata written post-index).
        doc_meta = document_attributes(ck.get("document_metadata"))
        for mk, mv in (docs.get(get_value(ck, "doc_id", "document_id")) or {}).items():
            doc_meta.setdefault(mk, mv)
        for k, v in doc_meta.items():
            cnt += draw_node(k, v)
        return cnt + "\n└── Content:\n"

    def _commit(ck, block: str, cost: int) -> None:
        nonlocal used_token_count
        used_token_count += cost
        knowledges.append(block)
        selected_chunks.append(ck)
        selected_evidence.append({
            "doc_id": _normalize_scalar(get_value(ck, "doc_id", "document_id")),
            "page": _chunk_page_num(ck),
            "scope": ck.get("vision_scope"),
            "evidence": ck.get("source_branch"),
            "image_id": _normalize_scalar(get_value(ck, "image_id", "img_id")),
        })

    def _emit_single(ck) -> None:
        content = _chunk_prompt_content(ck)
        if not content:
            # An evidence block with no content is a citation target the model can
            # only guess at; it consumes an ID and contributes nothing.
            dropped.append((ck, "empty"))
            _record(ck, "dropped:empty", 0, 0)
            return
        header = _header(ck, len(knowledges))
        remaining = budget - used_token_count - (separator_tokens if knowledges else 0)

        def _block_cost(body: str) -> int:
            return counted_prompt_tokens(header + body)

        kept_content, reduction = longest_prefix_under_budget(content, remaining, _block_cost)
        if kept_content is None:
            reason = "budget"
            if ck.get("_pinned"):
                reason = "budget+pinned"
            elif ck.get("_carried"):
                reason = "budget+carried"
            dropped.append((ck, reason))
            _record(ck, f"dropped:{reason}", 0, len(content))
            return
        if reduction.get("reduced"):
            logging.info(
                "kb_prompt kept %d/%d leading sentences of ranked evidence doc=%s page=%s",
                reduction.get("kept"),
                reduction.get("total"),
                _normalize_scalar(get_value(ck, "doc_id", "document_id")),
                _chunk_page_num(ck),
            )
        _record(ck, "trimmed" if reduction.get("reduced") else "full", len(kept_content), len(content))
        cost = _block_cost(kept_content) + (separator_tokens if knowledges else 0)
        _commit(ck, header + kept_content, cost)

    def _unit_header(group_id: str, members: list[dict]) -> str:
        manifest = group_manifest.get(group_id) or {}
        pages = dict.fromkeys(p for ck in members if (p := _chunk_page_num(ck)) is not None)  # reading order
        return "\n" + PROMPT_JINJA_ENV.from_string(SECTION_UNIT_BLOCK_TEMPLATE).render(
            title=manifest.get("title"), number=manifest.get("number"),
            pages=", ".join(str(p) for p in pages), count=len(members)).strip()

    def _not_sent(unit, stopped_by: str) -> None:
        members = [prompt_chunks[i] for i in unit.indices]
        for ck in members:
            content = _chunk_prompt_content(ck) or ""
            dropped.append((ck, "unit_not_sent"))
            _record(ck, "dropped:unit_not_sent", 0, len(content), stopped_by=stopped_by,
                    **({"group": unit.id} if unit.is_group else {}))
        if unit.is_group and emission_out is not None:
            emission_out.append({"id": unit.id, "status": NOT_SENT, "kept_chars": 0,
                                 "total_chars": sum(len(_chunk_prompt_content(ck) or "") for ck in members),
                                 "members": [], "stopped_by": stopped_by})

    def _emit_group(unit) -> bool:
        # Invariant 231 (T4/T5): one block per unit, whole or stop. Every member block is rendered with the ID it
        # WILL get and costed with its separator (the unit header rides on the first block) before anything is
        # committed; no trimming inside a section. False → the unit does not fit: emission stops here (D1(b)).
        group_id = unit.id
        members = []
        for ck in (prompt_chunks[i] for i in unit.indices):
            if not _chunk_prompt_content(ck):
                dropped.append((ck, "empty"))
                _record(ck, "dropped:empty", 0, 0, group=group_id)
                continue
            members.append(ck)
        if not members:
            if emission_out is not None:
                emission_out.append({"id": group_id, "status": "group:empty", "kept_chars": 0, "total_chars": 0,
                                     "members": []})
            return True
        unit_header = _unit_header(group_id, members)
        blocks = []
        for ck in members:
            content = _chunk_prompt_content(ck)
            block = (unit_header if not blocks else "") + _header(ck, len(knowledges) + len(blocks)) + content
            cost = counted_prompt_tokens(block) + (separator_tokens if (knowledges or blocks) else 0)
            blocks.append((ck, block, cost, len(content)))
        total_cost = sum(cost for *_, cost, _n in blocks)
        chars = sum(n for *_, n in blocks)
        if total_cost <= budget - used_token_count:
            for ck, block, cost, n in blocks:
                _record(ck, "full", n, n, group=group_id)
                _commit(ck, block, cost)
            if emission_out is not None:
                emission_out.append({"id": group_id, "status": "group:complete", "kept_chars": chars, "total_chars": chars,
                                     "members": [get_value(ck, "chunk_id", "id") for ck, *_ in blocks]})
            return True
        logging.info("kb_prompt: section unit %s (%d members, %d tokens) exceeds the remaining %d-token budget; "
                     "emission stops, it and every later unit not sent (invariant 231, D1(b))", group_id,
                     len(blocks), total_cost, int(budget - used_token_count))
        return False

    if not group_manifest:
        for ck in prompt_chunks:
            _emit_single(ck)
    else:
        stopped_by = None
        for unit in evidence_units(prompt_chunks, list(group_manifest.values())):
            if stopped_by is not None:
                _not_sent(unit, stopped_by)
            elif not unit.is_group:
                _emit_single(prompt_chunks[unit.indices[0]])
            elif not _emit_group(unit):
                stopped_by = unit.id
                _not_sent(unit, stopped_by)

    prompt_selection = [dict(chunk) for chunk in selected_chunks]
    if dropped:
        logging.warning(
            "kb_prompt dropped %d of %d candidate evidences (%d over budget, %d empty); "
            "kept %d tokens of a %d budget: %s",
            len(dropped),
            len(prompt_chunks),
            sum(1 for _, reason in dropped if str(reason).startswith("budget")),
            sum(1 for _, reason in dropped if reason == "empty"),
            used_token_count,
            int(budget),
            [
                {
                    "doc_id": _normalize_scalar(get_value(ck, "doc_id", "document_id")),
                    "page": _chunk_page_num(ck),
                    "reason": reason,
                }
                for ck, reason in dropped
            ],
        )
    logging.info("kb_prompt selected %d evidences: %s", len(selected_evidence), selected_evidence)
    if return_chunks:
        return knowledges, prompt_selection
    return knowledges


def memory_prompt(message_list, max_tokens):
    used_token_count = 0
    content_list = []
    for message in message_list:
        current_content_tokens = num_tokens_from_string(message["content"])
        if used_token_count + current_content_tokens > max_tokens * 0.97:
            logging.warning(f"Not all the retrieval into prompt: {len(content_list)}/{len(message_list)}")
            break
        content_list.append(message["content"])
        used_token_count += current_content_tokens
    return content_list


CITATION_PROMPT_TEMPLATE = load_prompt("citation_prompt")
EVIDENCE_CHUNK_PROMPT_TEMPLATE = load_prompt("evidence_chunk")
SECTION_UNIT_BLOCK_TEMPLATE = load_prompt("section_unit_block")  # invariant 231 T5: one header per section unit
GROUNDER_UNIT_LOCATOR_TEMPLATE = load_prompt("grounder_unit_locator")  # invariant 231 B2b-1: one unit's grounder locator
CITATION_PLUS_TEMPLATE = load_prompt("citation_plus")
CONTENT_TAGGING_PROMPT_TEMPLATE = load_prompt("content_tagging_prompt")
CROSS_LANGUAGES_SYS_PROMPT_TEMPLATE = load_prompt("cross_languages_sys_prompt")
CROSS_LANGUAGES_USER_PROMPT_TEMPLATE = load_prompt("cross_languages_user_prompt")
FULL_QUESTION_PROMPT_TEMPLATE = load_prompt("full_question_prompt")
KEYWORD_PROMPT_TEMPLATE = load_prompt("keyword_prompt")
QUESTION_PROMPT_TEMPLATE = load_prompt("question_prompt")
RETRIEVAL_QUERY_REWRITE_PROMPT_TEMPLATE = load_prompt("retrieval_query_rewrite")
FOLLOW_UP_INTENT_CLASSIFIER_PROMPT_TEMPLATE = load_prompt("follow_up_intent_classifier")
FOLLOW_UP_TURN_PLANNER_PROMPT_TEMPLATE = load_prompt("follow_up_turn_planner")
VISION_ANSWER_EXPANSION_PROMPT = load_prompt("vision_answer_expansion")
VISION_LLM_DESCRIBE_PROMPT = load_prompt("vision_llm_describe_prompt")
VISION_LLM_FIGURE_DESCRIBE_PROMPT = load_prompt("vision_llm_figure_describe_prompt")
VISION_LLM_FIGURE_DESCRIBE_PROMPT_WITH_CONTEXT = load_prompt("vision_llm_figure_describe_prompt_with_context")
VISION_MULTIMODAL_ANSWER_PROMPT = load_prompt("vision_multimodal_answer")
VISION_MULTIMODAL_EXTRACTION_PROMPT = load_prompt("vision_multimodal_extraction")
VISION_MULTIMODAL_GROUNDING_PROMPT = load_prompt("vision_multimodal_grounding")
VISION_GROUNDED_ANSWER_PROMPT = load_prompt("vision_grounded_answer")
GROUNDED_EVIDENCE_WITH_PRIOR_PROMPT = load_prompt("grounded_evidence_with_prior")
VISION_ANSWER_CONTRACT_SUFFIX_PROMPT = load_prompt("answer_contract_suffix")
CITATION_ATTRIBUTION_PROMPT = load_prompt("citation_attribution")
ANSWER_FAITHFULNESS_CHECK_PROMPT = load_prompt("answer_faithfulness_check")
FAITHFULNESS_NOTICE_PROMPT = load_prompt("faithfulness_notice")
FAITHFULNESS_REPAIR_PROMPT = load_prompt("faithfulness_repair")
ANSWER_REVISION_PROMPT = load_prompt("answer_revision")
VISION_SYMBOL_FORMATTING_PROMPT = load_prompt("vision_symbol_formatting")
STRUCTURED_OUTPUT_PROMPT = load_prompt("structured_output_prompt")

ANALYZE_TASK_SYSTEM = load_prompt("analyze_task_system")
ANALYZE_TASK_USER = load_prompt("analyze_task_user")
NEXT_STEP = load_prompt("next_step")
REFLECT = load_prompt("reflect")
SUMMARY4MEMORY = load_prompt("summary4memory")
RANK_MEMORY = load_prompt("rank_memory")
META_FILTER = load_prompt("meta_filter")
ASK_SUMMARY = load_prompt("ask_summary")
BROAD_TOPIC_ANSWER_STYLE_PROMPT = load_prompt("broad_topic_answer_style")
FIGURE_EXAMPLE_ANSWER_STYLE_PROMPT = load_prompt("figure_example_answer_style")
CATALOG_ANSWER_STYLE_PROMPT = load_prompt("catalog_answer_style")

PROMPT_JINJA_ENV = SandboxedEnvironment(autoescape=False, trim_blocks=True, lstrip_blocks=True)


def citation_prompt(user_defined_prompts: dict = {}) -> str:
    template = PROMPT_JINJA_ENV.from_string(user_defined_prompts.get("citation_guidelines", CITATION_PROMPT_TEMPLATE))
    return template.render() + "\n\nIMPORTANT: The example IDs above (45, 46, 78, etc.) are illustrative only. Use the actual chunk IDs from the provided knowledge blocks."


def citation_plus(sources: str) -> str:
    template = PROMPT_JINJA_ENV.from_string(CITATION_PLUS_TEMPLATE)
    return template.render(example=citation_prompt(), sources=sources)


async def keyword_extraction(chat_mdl, content, topn=3):
    template = PROMPT_JINJA_ENV.from_string(KEYWORD_PROMPT_TEMPLATE)
    rendered_prompt = template.render(content=content, topn=topn)

    msg = [{"role": "system", "content": rendered_prompt}, {"role": "user", "content": "Output: "}]
    _, msg = message_fit_in(msg, chat_mdl.max_length)
    kwd = await chat_mdl.async_chat(rendered_prompt, msg[1:], {"temperature": 0.2})
    if isinstance(kwd, tuple):
        kwd = kwd[0]
    kwd = re.sub(r"^.*</think>", "", kwd, flags=re.DOTALL)
    if kwd.find("**ERROR**") >= 0:
        return ""
    return kwd


async def question_proposal(chat_mdl, content, topn=3):
    template = PROMPT_JINJA_ENV.from_string(QUESTION_PROMPT_TEMPLATE)
    rendered_prompt = template.render(content=content, topn=topn)

    msg = [{"role": "system", "content": rendered_prompt}, {"role": "user", "content": "Output: "}]
    _, msg = message_fit_in(msg, chat_mdl.max_length)
    kwd = await chat_mdl.async_chat(rendered_prompt, msg[1:], {"temperature": 0.2})
    if isinstance(kwd, tuple):
        kwd = kwd[0]
    kwd = re.sub(r"^.*</think>", "", kwd, flags=re.DOTALL)
    if kwd.find("**ERROR**") >= 0:
        return ""
    return kwd


async def full_question(tenant_id=None, llm_id=None, messages=[], language=None, chat_mdl=None):
    from common.constants import LLMType
    from api.db.services.llm_service import LLMBundle
    from api.db.joint_services.tenant_model_service import resolve_model_config, resolve_model_type

    if not chat_mdl:
        model_types = resolve_model_type(tenant_id, llm_id)
        if "vision" in model_types:
            chat_model_config = resolve_model_config(tenant_id, LLMType.VISION, llm_id)
        else:
            chat_model_config = resolve_model_config(tenant_id, LLMType.CHAT, llm_id)
        chat_mdl = LLMBundle(tenant_id, chat_model_config)
    conv = []
    for m in messages:
        if m["role"] not in ["user", "assistant"]:
            continue
        conv.append("{}: {}".format(m["role"].upper(), m["content"]))
    conversation = "\n".join(conv)
    today = datetime.date.today().isoformat()
    yesterday = (datetime.date.today() - datetime.timedelta(days=1)).isoformat()
    tomorrow = (datetime.date.today() + datetime.timedelta(days=1)).isoformat()

    template = PROMPT_JINJA_ENV.from_string(FULL_QUESTION_PROMPT_TEMPLATE)
    rendered_prompt = template.render(
        today=today,
        yesterday=yesterday,
        tomorrow=tomorrow,
        conversation=conversation,
        language=language,
    )

    ans = await chat_mdl.async_chat(rendered_prompt, [{"role": "user", "content": "Output: "}])
    ans = re.sub(r"^.*</think>", "", ans, flags=re.DOTALL)
    return ans if ans.find("**ERROR**") < 0 else messages[-1]["content"]


_FOLLOW_UP_INTENT_LABELS = ("continuation", "extraction", "label_reference", "topic_shift")


async def classify_follow_up_intent(tenant_id=None, llm_id=None, messages=None, chat_mdl=None):
    """Classify the latest user turn into one of four follow-up intents.

    Returns a label from `_FOLLOW_UP_INTENT_LABELS`. Falls back to `topic_shift`
    when the conversation has fewer than two user turns or the LLM call fails,
    which is the safe default — fresh retrieval, no prior pin.
    """
    from common.constants import LLMType
    from api.db.services.llm_service import LLMBundle
    from api.db.services.tenant_llm_service import TenantLLMService
    from api.db.joint_services.tenant_model_service import get_model_config_by_type_and_name

    messages = messages or []
    user_turns = [m for m in messages if m.get("role") == "user"]
    if len(user_turns) < 2:
        return "topic_shift"

    if not chat_mdl:
        if TenantLLMService.llm_id2llm_type(llm_id) == "image2text":
            chat_model_config = get_model_config_by_type_and_name(tenant_id, LLMType.IMAGE2TEXT, llm_id)
        else:
            chat_model_config = get_model_config_by_type_and_name(tenant_id, LLMType.CHAT, llm_id)
        chat_mdl = LLMBundle(tenant_id, chat_model_config)

    conv = []
    for m in messages:
        if m.get("role") not in ("user", "assistant"):
            continue
        conv.append("{}: {}".format(m["role"].upper(), m.get("content", "")))
    conversation = "\n".join(conv)
    latest_question = next((m.get("content", "") for m in reversed(messages) if m.get("role") == "user"), "")

    template = PROMPT_JINJA_ENV.from_string(FOLLOW_UP_INTENT_CLASSIFIER_PROMPT_TEMPLATE)
    rendered_prompt = template.render(conversation=conversation, latest_question=latest_question)

    try:
        ans = await chat_mdl.async_chat(rendered_prompt, [{"role": "user", "content": "Output: "}])
    except Exception:
        return "topic_shift"
    ans = re.sub(r"^.*</think>", "", ans or "", flags=re.DOTALL).strip().lower()
    for label in _FOLLOW_UP_INTENT_LABELS:
        if label in ans:
            return label
    return "topic_shift"


# JSON Schema for follow-up planner output. The `mode` enum mirrors
# `FOLLOW_UP_PLAN_MODES` in `api/db/services/follow_up.py:49` — keep these in sync.
# An invalid `mode` value is the canonical planner-output bug (the carpal-tunnel
# follow-up regression on 2026-05-20) that this schema-validated path fixes:
# the LLM is forced to pick from the enum or its output is rejected and retried
# with the validation error fed back.
FOLLOW_UP_PLAN_SCHEMA = {
    "type": "object",
    "required": ["mode", "rewrite_query"],
    "properties": {
        "mode": {
            "type": "string",
            "enum": ["fresh", "reuse", "local_expand", "label_resolve", "compare"],
        },
        "rewrite_query": {"type": "string"},
        "skip_retrieval": {"type": "boolean"},
        "artifact_refs": {"type": "array"},
        "prior_entity_ref": {"type": ["object", "null"]},
        "topic_continuation": {
            "type": "string",
            "enum": ["high", "medium", "low", "none", ""],
        },
        "topic_anchor": {"type": "string"},
        "referenced_prior_evidence": {"type": "array"},
        "need_multimodal": {"type": "boolean"},
        "reason": {"type": "string"},
    },
}


async def plan_follow_up_turn(
    tenant_id=None,
    llm_id=None,
    messages=None,
    prior_turn_state=None,
    chat_mdl=None,
    conversation_topic="",
    conversation_context=None,
):
    """Return a structured follow-up plan for the latest user turn.

    Returns None on planner failure so callers can apply a safe deterministic
    fallback policy without relying on an empty-dict sentinel.

    Uses `gen_json_validated` with `FOLLOW_UP_PLAN_SCHEMA` so the LLM's
    `mode` field is constrained to the enum that the downstream gate logic
    in `dialog_service.py` recognizes (fresh/reuse/local_expand/label_resolve/compare).
    A previous version used `gen_json` with no schema, which allowed the LLM
    to emit `mode="fresh"` while its `reason` field articulated topic
    continuation — the carpal-tunnel follow-up regression of 2026-05-20.
    """
    from common.constants import LLMType
    from api.db.services.llm_service import LLMBundle
    from api.db.services.tenant_llm_service import TenantLLMService
    from api.db.joint_services.tenant_model_service import get_model_config_by_type_and_name

    messages = messages or []
    user_turns = [m for m in messages if m.get("role") == "user"]
    if len(user_turns) < 2:
        latest_question = next((m.get("content", "") for m in reversed(messages) if m.get("role") == "user"), "")
        return {
            "mode": "fresh",
            "rewrite_query": latest_question,
            "skip_retrieval": False,
            "artifact_refs": [],
            "need_multimodal": False,
            "reason": "single_turn",
        }

    if not chat_mdl:
        if TenantLLMService.llm_id2llm_type(llm_id) == "image2text":
            chat_model_config = get_model_config_by_type_and_name(tenant_id, LLMType.IMAGE2TEXT, llm_id)
        else:
            chat_model_config = get_model_config_by_type_and_name(tenant_id, LLMType.CHAT, llm_id)
        chat_mdl = LLMBundle(tenant_id, chat_model_config)

    conv = []
    for m in messages:
        if m.get("role") not in ("user", "assistant"):
            continue
        conv.append("{}: {}".format(m["role"].upper(), m.get("content", "")))
    conversation = "\n".join(conv)
    latest_question = next((m.get("content", "") for m in reversed(messages) if m.get("role") == "user"), "")
    prior_turn_state = prior_turn_state or {}
    conversation_context = conversation_context or {}

    template = PROMPT_JINJA_ENV.from_string(FOLLOW_UP_TURN_PLANNER_PROMPT_TEMPLATE)
    rendered_prompt = template.render(
        conversation=conversation,
        latest_question=latest_question,
        prior_turn_state=json.dumps(prior_turn_state, ensure_ascii=False, indent=2),
        conversation_topic=conversation_topic or "",
        conversation_context=json.dumps(conversation_context, ensure_ascii=False, indent=2),
    )

    try:
        plan = await gen_json_validated(
            rendered_prompt,
            "Return only JSON.",
            chat_mdl,
            schema=FOLLOW_UP_PLAN_SCHEMA,
            gen_conf={"temperature": 0.1},
            max_retry=2,
        )
    except Exception:
        logging.exception("Follow-up turn planner failed")
        return None

    if not isinstance(plan, dict):
        return None
    return plan


async def retrieval_query_rewrite(tenant_id=None, llm_id=None, messages=[], language=None, chat_mdl=None):
    from common.constants import LLMType
    from api.db.services.llm_service import LLMBundle
    from api.db.services.tenant_llm_service import TenantLLMService
    from api.db.joint_services.tenant_model_service import get_model_config_by_type_and_name

    if not messages:
        return ""

    if not chat_mdl:
        if TenantLLMService.llm_id2llm_type(llm_id) == "image2text":
            chat_model_config = get_model_config_by_type_and_name(tenant_id, LLMType.IMAGE2TEXT, llm_id)
        else:
            chat_model_config = get_model_config_by_type_and_name(tenant_id, LLMType.CHAT, llm_id)
        chat_mdl = LLMBundle(tenant_id, chat_model_config)

    # Anchor the standalone rewrite on the user's own turns. Assistant answers
    # are treated as unreliable context: a confabulated entity in a prior
    # assistant turn must not leak into the next-turn retrieval query.
    conv = []
    for m in messages:
        if m["role"] != "user":
            continue
        conv.append("USER: {}".format(m["content"]))
    conversation = "\n".join(conv)
    latest_question = next((m["content"] for m in reversed(messages) if m["role"] == "user"), "")
    today = datetime.date.today().isoformat()
    yesterday = (datetime.date.today() - datetime.timedelta(days=1)).isoformat()
    tomorrow = (datetime.date.today() + datetime.timedelta(days=1)).isoformat()

    template = PROMPT_JINJA_ENV.from_string(RETRIEVAL_QUERY_REWRITE_PROMPT_TEMPLATE)
    rendered_prompt = template.render(
        today=today,
        yesterday=yesterday,
        tomorrow=tomorrow,
        conversation=conversation,
        latest_question=latest_question,
        language=language,
    )

    ans = await chat_mdl.async_chat(rendered_prompt, [{"role": "user", "content": "Output: "}])
    ans = re.sub(r"^.*</think>", "", ans, flags=re.DOTALL).strip()
    return ans if ans and ans.find("**ERROR**") < 0 else latest_question


async def cross_languages(tenant_id, llm_id, query, languages=[]):
    from common.constants import LLMType
    from api.db.services.llm_service import LLMBundle
    from api.db.joint_services.tenant_model_service import (
        get_tenant_default_model_by_type,
        resolve_model_config,
        resolve_model_type,
    )

    if llm_id and "vision" in resolve_model_type(tenant_id, llm_id):
        chat_model_config = resolve_model_config(tenant_id, LLMType.VISION, llm_id)
    else:
        if not llm_id:
            chat_model_config = get_tenant_default_model_by_type(tenant_id, LLMType.CHAT)
        else:
            chat_model_config = resolve_model_config(tenant_id, LLMType.CHAT, llm_id)
    chat_mdl = LLMBundle(tenant_id, chat_model_config)
    rendered_sys_prompt = PROMPT_JINJA_ENV.from_string(CROSS_LANGUAGES_SYS_PROMPT_TEMPLATE).render()
    rendered_user_prompt = PROMPT_JINJA_ENV.from_string(CROSS_LANGUAGES_USER_PROMPT_TEMPLATE).render(query=query, languages=languages)

    ans = await chat_mdl.async_chat(rendered_sys_prompt, [{"role": "user", "content": rendered_user_prompt}], {"temperature": 0.2})
    if ans.find("**ERROR**") >= 0:
        logging.info("[cross_languages] LLM returned error, falling back to original query")
        return query
    ans = re.sub(r"^.*\*\*ERROR\*\*", "", ans, flags=re.DOTALL)
    result = "\n".join([a for a in re.sub(r"(^Output:|\n+)", "", ans, flags=re.DOTALL).split("===") if a.strip()])
    return result


async def content_tagging(chat_mdl, content, all_tags, examples, topn=3):
    template = PROMPT_JINJA_ENV.from_string(CONTENT_TAGGING_PROMPT_TEMPLATE)

    for ex in examples:
        ex["tags_json"] = json.dumps(ex[TAG_FLD], indent=2, ensure_ascii=False)

    rendered_prompt = template.render(
        topn=topn,
        all_tags=all_tags,
        examples=examples,
        content=content,
    )

    msg = [{"role": "system", "content": rendered_prompt}, {"role": "user", "content": "Output: "}]
    _, msg = message_fit_in(msg, chat_mdl.max_length)
    kwd = await chat_mdl.async_chat(rendered_prompt, msg[1:], {"temperature": 0.5})
    if isinstance(kwd, tuple):
        kwd = kwd[0]
    kwd = re.sub(r"^.*</think>", "", kwd, flags=re.DOTALL)
    if kwd.find("**ERROR**") >= 0:
        raise Exception(kwd)

    obj = json_repair.loads(kwd)
    if isinstance(obj, list):
        # A model that wraps the object in an array, or emits several objects in a row,
        # parses to a list. The tags are still there, so merge the objects it holds.
        merged = {}
        found_object = False
        for item in obj:
            if isinstance(item, dict):
                found_object = True
                merged.update(item)
        if not found_object:
            logging.warning(f"content_tagging: reply parsed to a list of {len(obj)} values holding no object ({len(kwd)} chars).")
            return {}
        obj = merged
    if not isinstance(obj, dict):
        # A reply holding no JSON object parses to "", which used to reach .items() below.
        # The reply can echo the chunk back, so log its shape rather than its content.
        logging.warning(f"content_tagging: expected a JSON object of tags, got {type(obj).__name__} ({len(kwd)} chars).")
        return {}
    res = {}
    for k, v in obj.items():
        try:
            if int(v) > 0:
                res[str(k)] = int(v)
        except Exception:
            pass
    return res


def vision_llm_describe_prompt(page=None) -> str:
    template = PROMPT_JINJA_ENV.from_string(VISION_LLM_DESCRIBE_PROMPT)

    return template.render(page=page)


def vision_llm_figure_describe_prompt(language: str = "English") -> str:
    template = PROMPT_JINJA_ENV.from_string(VISION_LLM_FIGURE_DESCRIBE_PROMPT)
    return template.render(language=language)


def vision_llm_figure_describe_prompt_with_context(context_above: str, context_below: str, language: str = "English") -> str:
    template = PROMPT_JINJA_ENV.from_string(VISION_LLM_FIGURE_DESCRIBE_PROMPT_WITH_CONTEXT)
    return template.render(
        context_above=context_above,
        context_below=context_below,
        language=language,
    )


def tool_schema(tools_description: list[dict], complete_task=False):
    if not tools_description:
        return ""
    desc = {}
    if complete_task:
        desc[COMPLETE_TASK] = {
            "type": "function",
            "function": {
                "name": COMPLETE_TASK,
                "description": "When you have the final answer and are ready to complete the task, call this function with your answer",
                "parameters": {"type": "object", "properties": {"answer": {"type": "string", "description": "The final answer to the user's question"}}, "required": ["answer"]},
            },
        }
    for idx, tool in enumerate(tools_description):
        name = tool["function"]["name"]
        desc[name] = tool

    return "\n\n".join([f"## {i + 1}. {fnm}\n{json.dumps(des, ensure_ascii=False, indent=4)}" for i, (fnm, des) in enumerate(desc.items())])


def form_history(history, limit=-6):
    context = ""
    for h in history[limit:]:
        if h["role"] == "system":
            continue
        role = "USER"
        if h["role"].upper() != role:
            role = "AGENT"
        context += f"\n{role}: {h['content'][:2048] + ('...' if len(h['content']) > 2048 else '')}"
    return context


async def analyze_task_async(chat_mdl, prompt, task_name, tools_description: list[dict], user_defined_prompts: dict = {}):
    tools_desc = tool_schema(tools_description)
    context = ""

    if user_defined_prompts.get("task_analysis"):
        template = PROMPT_JINJA_ENV.from_string(user_defined_prompts["task_analysis"])
    else:
        template = PROMPT_JINJA_ENV.from_string(ANALYZE_TASK_SYSTEM + "\n\n" + ANALYZE_TASK_USER)
    context = template.render(task=task_name, context=context, agent_prompt=prompt, tools_desc=tools_desc)
    kwd = await chat_mdl.async_chat(context, [{"role": "user", "content": "Please analyze it."}])
    if isinstance(kwd, tuple):
        kwd = kwd[0]
    kwd = re.sub(r"^.*</think>", "", kwd, flags=re.DOTALL)
    if kwd.find("**ERROR**") >= 0:
        return ""
    return kwd


async def next_step_async(chat_mdl, history: list, tools_description: list[dict], task_desc, user_defined_prompts: dict = {}):
    if not tools_description:
        return "", 0
    desc = tool_schema(tools_description)
    template = PROMPT_JINJA_ENV.from_string(user_defined_prompts.get("plan_generation", NEXT_STEP))
    user_prompt = "\nWhat's the next tool to call? If ready OR IMPOSSIBLE TO BE READY, then call `complete_task`."
    hist = deepcopy(history)
    if hist[-1]["role"] == "user":
        hist[-1]["content"] += user_prompt
    else:
        hist.append({"role": "user", "content": user_prompt})
    json_str = await chat_mdl.async_chat(
        template.render(task_analysis=task_desc, desc=desc, today=datetime.datetime.now().strftime("%Y-%m-%d")),
        hist[1:],
        stop=["<|stop|>"],
    )
    tk_cnt = num_tokens_from_string(json_str)
    json_str = re.sub(r"^.*</think>", "", json_str, flags=re.DOTALL)
    return json_str, tk_cnt


async def reflect_async(chat_mdl, history: list[dict], tool_call_res: list[Tuple], user_defined_prompts: dict = {}):
    tool_calls = [{"name": p[0], "result": p[1]} for p in tool_call_res]
    goal = history[1]["content"]
    template = PROMPT_JINJA_ENV.from_string(user_defined_prompts.get("reflection", REFLECT))
    user_prompt = template.render(goal=goal, tool_calls=tool_calls)
    hist = deepcopy(history)
    if hist[-1]["role"] == "user":
        hist[-1]["content"] += user_prompt
    else:
        hist.append({"role": "user", "content": user_prompt})
    _, msg = message_fit_in(hist, chat_mdl.max_length)
    ans = await chat_mdl.async_chat(msg[0]["content"], msg[1:])
    ans = re.sub(r"^.*</think>", "", ans, flags=re.DOTALL)
    return """
**Observation**
{}

**Reflection**
{}
    """.format(json.dumps(tool_calls, ensure_ascii=False, indent=2), ans)


def form_message(system_prompt, user_prompt):
    return [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}]


def structured_output_prompt(schema=None) -> str:
    template = PROMPT_JINJA_ENV.from_string(STRUCTURED_OUTPUT_PROMPT)
    return template.render(schema=schema)


async def tool_call_summary(chat_mdl, name: str, params: dict, result: str, user_defined_prompts: dict = {}) -> str:
    template = PROMPT_JINJA_ENV.from_string(SUMMARY4MEMORY)
    system_prompt = template.render(name=name, params=json.dumps(params, ensure_ascii=False, indent=2), result=result)
    user_prompt = "→ Summary: "
    _, msg = message_fit_in(form_message(system_prompt, user_prompt), chat_mdl.max_length)
    ans = await chat_mdl.async_chat(msg[0]["content"], msg[1:])
    if ans.startswith("**ERROR**"):
        # Fork (Go-lab register, 2026-10-20): the model's error text is not a memory (a summary may quote
        # a tool's own error, so only a reply that IS an error is dropped).
        logging.warning("tool_call_summary failed for %s: %s", name, ans)
        return ""
    return re.sub(r"^.*</think>", "", ans, flags=re.DOTALL)


async def rank_memories_async(chat_mdl, goal: str, sub_goal: str, tool_call_summaries: list[str], user_defined_prompts: dict = {}):
    template = PROMPT_JINJA_ENV.from_string(RANK_MEMORY)
    system_prompt = template.render(goal=goal, sub_goal=sub_goal, results=[{"i": i, "content": s} for i, s in enumerate(tool_call_summaries)])
    user_prompt = " → rank: "
    _, msg = message_fit_in(form_message(system_prompt, user_prompt), chat_mdl.max_length)
    ans = await chat_mdl.async_chat(msg[0]["content"], msg[1:], stop="<|stop|>")
    return re.sub(r"^.*</think>", "", ans, flags=re.DOTALL)


async def gen_meta_filter(chat_mdl, meta_data: dict, query: str, constraints: dict = None) -> dict:
    """Generate metadata filter conditions from a user query using an LLM.

    Args:
        chat_mdl: LLM bundle for generating filters
        meta_data: Dict of {key: set of values} - e.g. {"character": {"Caocao", "Liubei"}, "year": {2026}}
        query: User question (e.g. "Caocao in 2026")
        constraints: Optional dict of {key: operator} to constrain which op to use for a key

    Returns:
        Dict with "logic" ("and"/"or") and "conditions" list.
        Example return value:
            {
                "logic": "and",
                "conditions": [
                    {"key": "year", "value": "2026", "op": "="},
                    {"key": "character", "value": "Caocao", "op": "="}
                ]
            }

    The LLM is prompted with the available metadata keys and values, and is asked to
    generate filter conditions that match the user's query semantics.
    """
    meta_data_structure = {}
    for key, values in meta_data.items():
        meta_data_structure[key] = list(values.keys()) if isinstance(values, dict) else values

    sys_prompt = PROMPT_JINJA_ENV.from_string(META_FILTER).render(
        current_date=datetime.datetime.today().strftime("%Y-%m-%d"), metadata_keys=json.dumps(meta_data_structure), user_question=query, constraints=json.dumps(constraints) if constraints else None
    )
    user_prompt = "Generate filters:"
    ans = await chat_mdl.async_chat(sys_prompt, [{"role": "user", "content": user_prompt}])
    ans = re.sub(r"(^.*</think>|```json\n|```\n*$)", "", ans, flags=re.DOTALL)
    try:
        ans = json_repair.loads(ans)
        assert isinstance(ans, dict), ans
        assert "conditions" in ans and isinstance(ans["conditions"], list), ans
        return ans
    except Exception:
        logging.exception(f"Loading json failure: {ans}")

    return {"conditions": []}


async def gen_json(system_prompt: str, user_prompt: str, chat_mdl, gen_conf={}, max_retry=2):
    from rag.graphrag.utils import get_llm_cache, set_llm_cache

    cached = get_llm_cache(chat_mdl.llm_name, system_prompt, user_prompt, gen_conf)
    if cached:
        return json_repair.loads(cached)
    _, msg = message_fit_in(form_message(system_prompt, user_prompt), chat_mdl.max_length)
    err = ""
    ans = ""
    for _ in range(max_retry):
        if ans and err:
            msg[-1]["content"] += f"\nGenerated JSON is as following:\n{ans}\nBut exception while loading:\n{err}\nPlease reconsider and correct it."
        ans = await chat_mdl.async_chat(msg[0]["content"], msg[1:], gen_conf=gen_conf)
        if ans.lstrip().startswith("**ERROR**"):
            # Fork (F-T-3): the model call failed (the error comes back as text); json_repair
            # turns it into '' without raising, which was cached and returned as an answer.
            logging.warning("gen_json: model call failed: %s", ans[:300])
            err = ans
            ans = ""
            continue
        ans = re.sub(r"(^.*</think>|```json\n|```\n*$)", "", ans, flags=re.DOTALL)
        try:
            res = json_repair.loads(ans)
            if res not in ("", None):
                set_llm_cache(chat_mdl.llm_name, system_prompt, ans, user_prompt, gen_conf)
            return res
        except Exception as e:
            logging.exception(f"Loading json failure: {ans}")
            err += str(e)


def _validate_against_schema(value, schema: dict) -> str | None:
    """Lightweight JSON-Schema validator covering the subset we need.

    Returns an error message string when the value violates the schema,
    or None when valid. We deliberately avoid the full ``jsonschema``
    library (extra dependency) and implement only the constraints used
    by our planner schemas: required fields, enum values, type checks.

    The error message is fed back to the LLM in the next retry attempt
    so the model can self-correct (cleaner than a hard failure).
    """
    if not isinstance(value, dict):
        return f"Expected JSON object, got {type(value).__name__}"

    required = schema.get("required") or []
    for field in required:
        if field not in value:
            return f"Missing required field: {field!r}"

    properties = schema.get("properties") or {}
    for field, sub_schema in properties.items():
        if field not in value:
            continue
        raw = value[field]
        enum_vals = sub_schema.get("enum")
        if enum_vals is not None and raw not in enum_vals:
            return f"Field {field!r} must be one of {enum_vals}; got {raw!r}"
        type_decl = sub_schema.get("type")
        if type_decl is not None and not _matches_json_type(raw, type_decl):
            return f"Field {field!r} must be of type {type_decl!r}; got {type(raw).__name__}"
    return None


def _matches_json_type(value, type_decl) -> bool:
    """Match a JSON-Schema ``type`` value (string or list of strings) against a Python value."""
    types = type_decl if isinstance(type_decl, list) else [type_decl]
    for t in types:
        if t == "string" and isinstance(value, str):
            return True
        if t == "boolean" and isinstance(value, bool):
            return True
        if t == "number" and isinstance(value, (int, float)) and not isinstance(value, bool):
            return True
        if t == "integer" and isinstance(value, int) and not isinstance(value, bool):
            return True
        if t == "array" and isinstance(value, list):
            return True
        if t == "object" and isinstance(value, dict):
            return True
        if t == "null" and value is None:
            return True
    return False


async def gen_json_validated(
    system_prompt: str,
    user_prompt: str,
    chat_mdl,
    schema: dict,
    gen_conf: dict | None = None,
    max_retry: int = 2,
    stats: dict | None = None,
    use_cache: bool = True,
):
    """JSON generation with schema validation and retry-on-error.

    ``stats`` (optional, mutated): ``cache_hit`` (bool) and ``attempts`` (model calls made),
    so a caller can report what a call actually cost. ``use_cache=False`` skips the LLM cache:
    its Redis read/write is synchronous and would block the event loop outside a caller's
    ``asyncio.wait_for`` deadline (the answer-shape classifier, invariant 158).

    ## Why this exists (vs ``gen_json``)

    ``gen_json`` parses whatever the LLM emits with ``json_repair`` and
    returns it. There is no semantic validation — if the model emits
    ``mode="fresh"`` while its accompanying ``reason`` field articulates
    topic continuation (the carpal-tunnel follow-up bug), the parser
    accepts both as syntactically valid JSON. The structured plan then
    fails downstream when the gate logic checks against the small set of
    valid ``mode`` values.

    ``gen_json_validated`` adds two layers:

    1. **JSON-object response_format hint** — sets
       ``gen_conf["response_format"] = {"type": "json_object"}`` (widely
       supported across OpenAI-compatible providers including OpenAI,
       Anthropic via compat, Gemini, DeepSeek, Together, Fireworks, etc.).
       Tells the model: "your output MUST be valid JSON". Soft constraint
       compared to strict JSON-schema mode but portable across providers.

    2. **Python-side schema validation** — after parsing, checks the
       result against the supplied JSON Schema for required fields, enum
       values, and basic types. On validation failure, retries with the
       specific error fed back to the LLM so it can self-correct (cleaner
       than ``gen_json``'s string-stuffed error message).

    Strict JSON-schema mode (``{"type": "json_schema", "json_schema": {
    "strict": true, "schema": ...}}``) is OpenAI-specific and not yet
    portable across the providers RAGFlow supports — Python-side
    validation gives us the same guarantee without provider lock-in.

    Returns the validated dict on success, ``None`` on retry exhaustion
    (same contract as ``gen_json``). Caller is expected to fall back to
    a deterministic policy when None is returned.
    """
    from rag.graphrag.utils import get_llm_cache, set_llm_cache

    gen_conf = dict(gen_conf or {})
    # JSON-object hint — widely supported. Don't override if caller already set
    # something more specific (e.g. strict json_schema for OpenAI-only paths).
    gen_conf.setdefault("response_format", {"type": "json_object"})

    if stats is not None:
        stats.update(cache_hit=False, attempts=0)
    cached = get_llm_cache(chat_mdl.llm_name, system_prompt, user_prompt, gen_conf) if use_cache else None
    if cached:
        try:
            parsed = json_repair.loads(cached)
        except Exception:
            parsed = None
        if parsed is not None and _validate_against_schema(parsed, schema) is None:
            if stats is not None:
                stats["cache_hit"] = True
            return parsed
        # Cached value no longer satisfies the schema (e.g. enum widened/narrowed).
        # Fall through and regenerate.

    _, msg = message_fit_in(form_message(system_prompt, user_prompt), chat_mdl.max_length)
    err = ""
    ans = ""
    for _ in range(max_retry):
        if ans and err:
            msg[-1]["content"] += (
                f"\nPrevious attempt was invalid:\n{ans}\nValidation error:\n{err}\n"
                "Please reconsider and emit valid JSON that satisfies the schema."
            )
        if stats is not None:
            stats["attempts"] += 1
        ans = await chat_mdl.async_chat(msg[0]["content"], msg[1:], gen_conf=gen_conf)
        ans = re.sub(r"(^.*</think>|```json\n|```\n*$)", "", ans, flags=re.DOTALL)
        try:
            parsed = json_repair.loads(ans)
        except Exception as exc:
            err = f"JSON parse error: {exc}"
            logging.warning("gen_json_validated parse failure (attempt %d): %s", _ + 1, exc)
            continue
        validation_error = _validate_against_schema(parsed, schema)
        if validation_error is None:
            if use_cache:
                set_llm_cache(chat_mdl.llm_name, system_prompt, ans, user_prompt, gen_conf)
            return parsed
        err = validation_error
        logging.warning(
            "gen_json_validated schema violation (attempt %d): %s",
            _ + 1, validation_error,
        )
    return None


ANSWER_SHAPE_CLASSIFIER_PROMPT_TEMPLATE = load_prompt("answer_shape_classifier")
ANSWER_SHAPE_SCHEMA = {
    "type": "object",
    "required": ["shape"],
    "properties": {"shape": {"type": "string", "enum": ["enumerate", "focused"]}},
}
_ANSWER_SHAPE_TIMEOUT_ENV = "ANSWER_SHAPE_CLASSIFIER_TIMEOUT_S"


def answer_shape_timeout_s() -> float:
    """Per-deployment deadline for one answer-shape classification (invariant 158).

    Default 20 s: the classification runs only for catalog-candidate turns and its fallback
    (today's structural decision) is always safe, so the deadline is a latency policy the
    operator owns, not a quality threshold."""
    val = os.environ.get(_ANSWER_SHAPE_TIMEOUT_ENV)
    if val:
        try:
            parsed = float(val)
        except ValueError:
            parsed = None
        if parsed is not None and math.isfinite(parsed) and parsed > 0:
            return parsed
        logging.warning("Ignoring %s=%r: needs a finite positive number of seconds", _ANSWER_SHAPE_TIMEOUT_ENV, val)
    return 20.0


_ELIDED_MARKER = " […] "


def _answer_shape_prompt(question: str, prior_turns: list[str], budget_tokens: int) -> tuple[str, int]:
    """Render the classifier prompt with as many of the MOST RECENT prior turns as fit the input
    budget. The latest question is never the part that gets cut: `message_fit_in` keeps a prefix, so
    an over-long conversation placed before the question would silently drop the question itself.
    Returns ``(prompt, turns_kept)``."""
    template = PROMPT_JINJA_ENV.from_string(ANSWER_SHAPE_CLASSIFIER_PROMPT_TEMPLATE)
    turns = list(prior_turns or [])
    while True:
        prompt = template.render(conversation="\n".join(turns), question=question or "")
        if not turns or num_tokens_from_string(prompt) <= budget_tokens:
            break
        turns.pop(0)  # drop the oldest turn first
    overflow = num_tokens_from_string(prompt) - budget_tokens
    if overflow > 0:
        # The request ALONE exceeds the budget. message_fit_in would keep only its prefix; keep its
        # beginning AND its end instead (what is asked sits at either edge), eliding the middle.
        enc = get_encoder()
        tokens = enc.encode(question or "")
        keep = max(0, len(tokens) - overflow - num_tokens_from_string(_ELIDED_MARKER))
        head, tail = keep - keep // 2, keep // 2
        condensed = enc.decode(tokens[:head]) + _ELIDED_MARKER + (enc.decode(tokens[-tail:]) if tail else "")
        prompt = template.render(conversation="", question=condensed)
    return prompt, len(turns)


async def classify_answer_shape(question: str, prior_turns: list[str], chat_mdl, timeout_s: float | None = None) -> tuple[str | None, dict]:
    """Invariant 158: is the latest request asking for MANY INDEPENDENT subjects (``enumerate``)
    or about ONE subject (``focused``)? Gates the catalog evidence mode, which the retrieval
    shape alone cannot decide. ``prior_turns`` are "ROLE: text" lines, oldest first; they are
    fitted to the model's input budget oldest-first so the latest question always survives.
    Returns ``(shape | None, info)``; ``None`` = unresolved (timeout, invalid output, provider
    error), and ``info`` carries outcome, attempts, cache_hit, turns kept and elapsed seconds."""
    import time

    deadline = timeout_s if timeout_s is not None else answer_shape_timeout_s()
    stats: dict = {}
    started = time.monotonic()
    outcome = "ok"
    shape = None
    turns_kept = 0
    try:
        budget = int(getattr(chat_mdl, "max_length", 0) or 8192) * INPUT_UTILIZATION
        user_prompt, turns_kept = _answer_shape_prompt(question, prior_turns, budget)
        result = await asyncio.wait_for(
            gen_json_validated("You classify requests. Output JSON only.", user_prompt, chat_mdl,
                               ANSWER_SHAPE_SCHEMA, gen_conf={"temperature": 0.0}, stats=stats, use_cache=False),
            timeout=deadline,
        )
        if result is None:
            outcome = "invalid_output"
        else:
            shape = result["shape"]
    except asyncio.TimeoutError:
        outcome = "timeout"
    except Exception as exc:
        outcome = f"error:{type(exc).__name__}"
        logging.warning("answer-shape classification failed: %s", exc, exc_info=True)
    info = {"outcome": outcome, "attempts": stats.get("attempts", 0), "cache_hit": stats.get("cache_hit", False),
            "turns_kept": turns_kept, "turns_total": len(prior_turns or []),
            "elapsed_s": round(time.monotonic() - started, 3), "deadline_s": deadline}
    return shape, info


TOC_DETECTION = load_prompt("toc_detection")


async def detect_table_of_contents(page_1024: list[str], chat_mdl):
    toc_secs = []
    for i, sec in enumerate(page_1024[:22]):
        ans = await gen_json(PROMPT_JINJA_ENV.from_string(TOC_DETECTION).render(page_txt=sec), "Only JSON please.", chat_mdl)
        if toc_secs and not ans["exists"]:
            break
        toc_secs.append(sec)
    return toc_secs


TOC_EXTRACTION = load_prompt("toc_extraction")
TOC_EXTRACTION_CONTINUE = load_prompt("toc_extraction_continue")


async def extract_table_of_contents(toc_pages, chat_mdl):
    if not toc_pages:
        return []

    return await gen_json(PROMPT_JINJA_ENV.from_string(TOC_EXTRACTION).render(toc_page="\n".join(toc_pages)), "Only JSON please.", chat_mdl)


async def toc_index_extractor(toc: list[dict], content: str, chat_mdl):
    tob_extractor_prompt = """
    You are given a table of contents in a json format and several pages of a document, your job is to add the physical_index to the table of contents in the json format.

    The provided pages contains tags like <physical_index_X> and <physical_index_X> to indicate the physical location of the page X.

    The structure variable is the numeric system which represents the index of the hierarchy section in the table of contents. For example, the first section has structure index 1, the first subsection has structure index 1.1, the second subsection has structure index 1.2, etc.

    The response should be in the following JSON format:
    [
        {
            "structure": <structure index, "x.x.x" or None> (string),
            "title": <title of the section>,
            "physical_index": "<physical_index_X>" (keep the format)
        },
        ...
    ]

    Only add the physical_index to the sections that are in the provided pages.
    If the title of the section are not in the provided pages, do not add the physical_index to it.
    Directly return the final JSON structure. Do not output anything else."""

    prompt = tob_extractor_prompt + "\nTable of contents:\n" + json.dumps(toc, ensure_ascii=False, indent=2) + "\nDocument pages:\n" + content
    return await gen_json(prompt, "Only JSON please.", chat_mdl)


TOC_INDEX = load_prompt("toc_index")


async def table_of_contents_index(toc_arr: list[dict], sections: list[str], chat_mdl):
    if not toc_arr or not sections:
        return []

    toc_map = {}
    for i, it in enumerate(toc_arr):
        k1 = (it["structure"] + it["title"]).replace(" ", "")
        k2 = it["title"].strip()
        if k1 not in toc_map:
            toc_map[k1] = []
        if k2 not in toc_map:
            toc_map[k2] = []
        toc_map[k1].append(i)
        toc_map[k2].append(i)

    for it in toc_arr:
        it["indices"] = []
    for i, sec in enumerate(sections):
        sec = sec.strip()
        if sec.replace(" ", "") in toc_map:
            for j in toc_map[sec.replace(" ", "")]:
                toc_arr[j]["indices"].append(i)

    all_pathes = []

    def dfs(start, path):
        nonlocal all_pathes
        if start >= len(toc_arr):
            if path:
                all_pathes.append(path)
            return
        if not toc_arr[start]["indices"]:
            dfs(start + 1, path)
            return
        added = False
        for j in toc_arr[start]["indices"]:
            if path and j < path[-1][0]:
                continue
            _path = deepcopy(path)
            _path.append((j, start))
            added = True
            dfs(start + 1, _path)
        if not added and path:
            all_pathes.append(path)

    dfs(0, [])
    path = max(all_pathes, key=lambda x: len(x))
    for it in toc_arr:
        it["indices"] = []
    for j, i in path:
        toc_arr[i]["indices"] = [j]
    print(json.dumps(toc_arr, ensure_ascii=False, indent=2))

    i = 0
    while i < len(toc_arr):
        it = toc_arr[i]
        if it["indices"]:
            i += 1
            continue

        if i > 0 and toc_arr[i - 1]["indices"]:
            st_i = toc_arr[i - 1]["indices"][-1]
        else:
            st_i = 0
        e = i + 1
        while e < len(toc_arr) and not toc_arr[e]["indices"]:
            e += 1
        if e >= len(toc_arr):
            e = len(sections)
        else:
            e = toc_arr[e]["indices"][0]

        for j in range(st_i, min(e + 1, len(sections))):
            ans = await gen_json(PROMPT_JINJA_ENV.from_string(TOC_INDEX).render(structure=it["structure"], title=it["title"], text=sections[j]), "Only JSON please.", chat_mdl)
            if ans["exist"] == "yes":
                it["indices"].append(j)
                break

        i += 1

    return toc_arr


async def check_if_toc_transformation_is_complete(content, toc, chat_mdl):
    prompt = """
    You are given a raw table of contents and a  table of contents.
    Your job is to check if the  table of contents is complete.

    Reply format:
    {{
        "thinking": <why do you think the cleaned table of contents is complete or not>
        "completed": "yes" or "no"
    }}
    Directly return the final JSON structure. Do not output anything else."""

    prompt = prompt + "\n Raw Table of contents:\n" + content + "\n Cleaned Table of contents:\n" + toc
    response = await gen_json(prompt, "Only JSON please.", chat_mdl)
    return response["completed"]


async def toc_transformer(toc_pages, chat_mdl):
    init_prompt = """
    You are given a table of contents, You job is to transform the whole table of content into a JSON format included table_of_contents.

    The `structure` is the numeric system which represents the index of the hierarchy section in the table of contents. For example, the first section has structure index 1, the first subsection has structure index 1.1, the second subsection has structure index 1.2, etc.
    The `title` is a short phrase or a several-words term.

    The response should be in the following JSON format:
    [
        {
            "structure": <structure index, "x.x.x" or None> (string),
            "title": <title of the section>
        },
        ...
    ],
    You should transform the full table of contents in one go.
    Directly return the final JSON structure, do not output anything else. """

    toc_content = "\n".join(toc_pages)
    prompt = init_prompt + "\n Given table of contents\n:" + toc_content

    def clean_toc(arr):
        for a in arr:
            a["title"] = re.sub(r"[.·….]{2,}", "", a["title"])

    last_complete = await gen_json(prompt, "Only JSON please.", chat_mdl)
    if_complete = await check_if_toc_transformation_is_complete(toc_content, json.dumps(last_complete, ensure_ascii=False, indent=2), chat_mdl)
    clean_toc(last_complete)
    if if_complete == "yes":
        return last_complete

    while not (if_complete == "yes"):
        prompt = f"""
        Your task is to continue the table of contents json structure, directly output the remaining part of the json structure.
        The response should be in the following JSON format:

        The raw table of contents json structure is:
        {toc_content}

        The incomplete transformed table of contents json structure is:
        {json.dumps(last_complete[-24:], ensure_ascii=False, indent=2)}

        Please continue the json structure, directly output the remaining part of the json structure."""
        new_complete = await gen_json(prompt, "Only JSON please.", chat_mdl)
        if not new_complete or str(last_complete).find(str(new_complete)) >= 0:
            break
        clean_toc(new_complete)
        last_complete.extend(new_complete)
        if_complete = await check_if_toc_transformation_is_complete(toc_content, json.dumps(last_complete, ensure_ascii=False, indent=2), chat_mdl)

    return last_complete


TOC_LEVELS = load_prompt("assign_toc_levels")


async def assign_toc_levels(toc_secs, chat_mdl, gen_conf={"temperature": 0.2}):
    if not toc_secs:
        return []
    return await gen_json(PROMPT_JINJA_ENV.from_string(TOC_LEVELS).render(), str(toc_secs), chat_mdl, gen_conf)


TOC_FROM_TEXT_SYSTEM = load_prompt("toc_from_text_system")
TOC_FROM_TEXT_USER = load_prompt("toc_from_text_user")


# Generate TOC from text chunks with text llms
async def gen_toc_from_text(txt_info: dict, chat_mdl, callback=None):
    if callback:
        callback(msg="")
    try:
        ans = await gen_json(
            PROMPT_JINJA_ENV.from_string(TOC_FROM_TEXT_SYSTEM).render(),
            PROMPT_JINJA_ENV.from_string(TOC_FROM_TEXT_USER).render(text="\n".join([json.dumps(d, ensure_ascii=False) for d in txt_info["chunks"]])),
            chat_mdl,
            gen_conf={"temperature": 0.0, "top_p": 0.9},
        )
        txt_info["toc"] = ans if ans and not isinstance(ans, str) else []
    except Exception as e:
        logging.exception(e)


def split_chunks(chunks, max_length: int):
    """
    Pack chunks into batches according to max_length, returning [{"id": idx, "text": chunk_text}, ...].
    Do not split a single chunk, even if it exceeds max_length.
    """

    result = []
    batch, batch_tokens = [], 0

    for idx, chunk in enumerate(chunks):
        t = num_tokens_from_string(chunk)
        if batch_tokens + t > max_length:
            result.append(batch)
            batch, batch_tokens = [], 0
        batch.append({idx: chunk})
        batch_tokens += t
    if batch:
        result.append(batch)
    return result


async def run_toc_from_text(chunks, chat_mdl, callback=None):
    input_budget = int(chat_mdl.max_length * INPUT_UTILIZATION) - num_tokens_from_string(TOC_FROM_TEXT_USER + TOC_FROM_TEXT_SYSTEM)

    input_budget = 1024 if input_budget > 1024 else input_budget
    chunk_sections = split_chunks(chunks, input_budget)
    titles = []

    chunks_res = []
    tasks = []
    for i, chunk in enumerate(chunk_sections):
        if not chunk:
            continue
        chunks_res.append({"chunks": chunk})
        tasks.append(asyncio.create_task(gen_toc_from_text(chunks_res[-1], chat_mdl, callback)))
    try:
        await asyncio.gather(*tasks, return_exceptions=False)
    except Exception as e:
        logging.error(f"Error generating TOC: {e}")
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        raise

    for chunk in chunks_res:
        titles.extend(chunk.get("toc", []))

    # Filter out entries with title == -1
    prune = len(titles) > 512
    max_len = 12 if prune else 22
    filtered = []
    for x in titles:
        if not isinstance(x, dict) or not x.get("title") or x["title"] == "-1":
            continue
        if len(rag_tokenizer.tokenize(x["title"]).split(" ")) > max_len:
            continue
        if re.match(r"[0-9,.()/ -]+$", x["title"]):
            continue
        filtered.append(x)

    logging.info(f"\n\nFiltered TOC sections:\n{filtered}")
    if not filtered:
        return []

    # Generate initial level (level/title)
    raw_structure = [x.get("title", "") for x in filtered]

    # Assign hierarchy levels using LLM
    toc_with_levels = await assign_toc_levels(raw_structure, chat_mdl, {"temperature": 0.0, "top_p": 0.9})
    if not toc_with_levels:
        return []

    # Normalize TOC items to ensure consistent dict format
    normalized_levels = []
    for item in toc_with_levels:
        if isinstance(item, dict):
            # Already in correct format
            normalized_levels.append(item)
        elif isinstance(item, (list, tuple)) and len(item) >= 2:
            # Convert ["level", "title"] or similar to dict
            normalized_levels.append({"level": str(item[0]), "title": str(item[1])})
        else:
            logging.warning(f"Unexpected TOC item format (type={type(item).__name__}), skipping: {item}")

    toc_with_levels = normalized_levels
    if not toc_with_levels:
        logging.warning("No valid TOC items after normalization.")
        return []

    # Merge structure and content (by index)
    prune = len(toc_with_levels) > 512
    max_lvl = "0"
    sorted_list = sorted([t.get("level", "0") for t in toc_with_levels if isinstance(t, dict)])
    if sorted_list:
        max_lvl = sorted_list[-1]
    merged = []
    for _, (toc_item, src_item) in enumerate(zip(toc_with_levels, filtered)):
        if prune and toc_item.get("level", "0") >= max_lvl:
            continue
        merged.append(
            {
                "level": toc_item.get("level", "0"),
                "title": toc_item.get("title", ""),
                "chunk_id": src_item.get("chunk_id", ""),
            }
        )

    return merged


TOC_RELEVANCE_SYSTEM = load_prompt("toc_relevance_system")
TOC_RELEVANCE_USER = load_prompt("toc_relevance_user")


async def relevant_chunks_with_toc(query: str, toc: list[dict], chat_mdl, topn: int = 6):
    import numpy as np

    try:
        ans = await gen_json(
            PROMPT_JINJA_ENV.from_string(TOC_RELEVANCE_SYSTEM).render(),
            PROMPT_JINJA_ENV.from_string(TOC_RELEVANCE_USER).render(
                query=query, toc_json="[\n%s\n]\n" % "\n".join([json.dumps({"level": d["level"], "title": d["title"]}, ensure_ascii=False) for d in toc])
            ),
            chat_mdl,
            gen_conf={"temperature": 0.0, "top_p": 0.9},
        )
        id2score = {}
        for ti, sc in zip(toc, ans):
            if not isinstance(sc, dict) or sc.get("score", -1) < 1:
                continue
            for id in ti.get("ids", []):
                if id not in id2score:
                    id2score[id] = []
                id2score[id].append(sc["score"] / 5.0)
        for id in id2score.keys():
            id2score[id] = np.mean(id2score[id])
        return [(id, sc) for id, sc in list(id2score.items()) if sc >= 0.3][:topn]
    except Exception as e:
        logging.exception(e)
    return []


META_DATA = load_prompt("meta_data")


async def gen_metadata(chat_mdl, schema: dict, content: str):
    # turn2jsonschema returns {} when the parser_config metadata list is malformed
    # (e.g. a built_in_metadata entry missing its `key`). Skipping cleanly is
    # better than crashing the whole parse with KeyError: 'properties'.
    properties = (schema or {}).get("properties") if isinstance(schema, dict) else None
    if not properties:
        logging.warning(
            "gen_metadata: metadata schema has no usable `properties` (got %r); "
            "skipping metadata generation for this chunk. Check parser_config.metadata "
            "and parser_config.built_in_metadata for entries missing a `key`.",
            schema,
        )
        return ""
    template = PROMPT_JINJA_ENV.from_string(META_DATA)
    # Clean a COPY. `turn2jsonschema` hands back the operator's own dict when
    # parser_config already holds a JSON schema, and this loop edits in place, so
    # editing the original strips the operator's declared enum for every later
    # caller. (The strict-match instruction that used to be appended to each
    # description now lives in meta_data.md, where prompt text belongs.)
    schema = deepcopy(schema)
    properties = schema["properties"]
    for k, desc in properties.items():
        if "enum" in desc and not desc.get("enum"):
            del desc["enum"]
    system_prompt = template.render(content=content, schema=schema)
    user_prompt = "Output: "
    _, msg = message_fit_in(form_message(system_prompt, user_prompt), chat_mdl.max_length)
    ans = await chat_mdl.async_chat(msg[0]["content"], msg[1:])
    return re.sub(r"^.*</think>", "", ans, flags=re.DOTALL)


SUFFICIENCY_CHECK = load_prompt("sufficiency_check")


async def sufficiency_check(chat_mdl, question: str, ret_content: str):
    try:
        return await gen_json(PROMPT_JINJA_ENV.from_string(SUFFICIENCY_CHECK).render(question=question, retrieved_docs=ret_content), "Output:\n", chat_mdl)
    except Exception as e:
        logging.exception(e)
    return {}


SUFFICIENCY_SELECT = load_prompt("sufficiency_select")


async def sufficiency_select(chat_mdl, question: str, ret_content: str):
    """Sufficiency judgement that also returns the IDs of the useful chunks.

    ``ret_content`` must label each chunk with an ``ID: n`` marker (as
    :func:`kb_prompt` does). Returns a dict with ``is_sufficient``,
    ``reasoning``, ``missing_information`` and ``useful_chunk_ids``.
    """
    try:
        return await gen_json(PROMPT_JINJA_ENV.from_string(SUFFICIENCY_SELECT).render(question=question, retrieved_docs=ret_content), "Output:\n", chat_mdl)
    except Exception as e:
        logging.exception(e)
    return {}


MULTI_QUERIES_GEN = load_prompt("multi_queries_gen")


async def multi_queries_gen(chat_mdl, question: str, query: str, missing_infos: list[str], ret_content: str):
    try:
        return await gen_json(
            PROMPT_JINJA_ENV.from_string(MULTI_QUERIES_GEN).render(original_question=question, original_query=query, missing_info="\n - ".join(missing_infos), retrieved_docs=ret_content),
            "Output:\n",
            chat_mdl,
        )
    except Exception as e:
        logging.exception(e)
    return {}
