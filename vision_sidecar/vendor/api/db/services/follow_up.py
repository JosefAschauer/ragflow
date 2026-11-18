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
"""Multi-turn chat follow-up helpers.

Generic helpers for carrying prior-turn evidence through multi-turn retrieval.
Applies to both text-only and vision-enabled chats. Extracted from
`vision_pipeline.py` because the logic is chat-layer, not vision-layer.
"""
from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
from dataclasses import dataclass, field
import json
import logging
import re
from typing import Any

from api.db.services.evidence_units import SCORE_KEYS, membership_map, prior_units
from api.db.services.reference_payload import chunk_is_visual_artifact, sanitize_chunk_for_persistence
from common.token_utils import num_tokens_from_string
from api.db.services.vision_pipeline import (
    _PRIOR_CLUSTER_NEAR_RADIUS,
    _branch_rank_score,
    _chunk_doc_id,
    _chunk_page_num,
    _query_terms,
    _salient_query_terms,
)
from rag.prompts.generator import (
    KNOWLEDGE_SEPARATOR,
    PROMPT_JINJA_ENV,
    _split_evidence_units,
    classify_follow_up_intent,
    plan_follow_up_turn,
    retrieval_query_rewrite,
)
from rag.prompts.template import load_prompt
from rag.utils.sections import SECTION_GROUP_KEY
from rag.utils.sparse_vector import get_sparse_embedding_model
from rag.utils.vision_rag import is_navigation_chunk


FOLLOW_UP_INTENT_LABELS = ("continuation", "extraction", "label_reference", "topic_shift")
FOLLOW_UP_PLAN_MODES = ("fresh", "reuse", "local_expand", "label_resolve", "compare")

# Follow-up queries with fewer than this many distinct content tokens carry
# too little information to retrieve standalone — they are pronoun-only
# continuations like "any others?", "more?", "what about that?". The metric is
# the number of unique sparse-vector indices, which equals the count of
# distinct hashed tokens emitted by rag_tokenizer (language-agnostic). For
# reference: "any others as well?" → 4 tokens (gated), "what acupuncture
# points for nausea?" → 8 tokens (passes), "Pericardium 6?" → 2 tokens
# (gated, but pinning prior context is harmless when the focused query
# matches prior topic).
_FOLLOWUP_SPARSE_CONTINUATION_MIN_TOKENS = 5

# Minimum substantive (>=4-char) content tokens the latest question must carry
# before the rewrite-preservation guard activates. Below this floor the
# question is too vague (e.g. "anything else?") for content-token preservation
# to be a meaningful signal — let the rewriter expand freely.
_REWRITE_GUARD_MIN_LATEST_TOKENS = 3
_REWRITE_GUARD_TOKEN_MIN_LEN = 4


@dataclass(frozen=True)
class FollowUpPolicy:
    """Compatibility fallback policy for the legacy 4-label classifier."""

    rewrite: bool
    pin_prior: bool
    scope_to_prior_docs: bool
    allow_skip_retrieval: bool


@dataclass(frozen=True)
class ArtifactRef:
    kind: str
    label: str


@dataclass(frozen=True)
class PriorEntityRef:
    kind: str
    description: str


_ARTIFACT_LABEL_RE = re.compile(
    r"\b(?:fig(?:ure)?\.?|table|tab\.?|section|sec\.?|appendix|app\.?|equation|eqn?\.?)\s*"
    r"[A-Za-z]?\d+(?:[.\-]\d+)*(?:[A-Za-z])?\b",
    flags=re.IGNORECASE,
)
_EVIDENCE_HEADER_RE = re.compile(
    # Three accepted shapes:
    #
    #   Image-grounded legacy (pre-P3):
    #       [Evidence I, Page M | Identifier: STATE]
    #
    #   Image-grounded slot-indexed (P3, 2026-05-21):
    #       [Evidence I, Image S, Page M | Identifier: STATE]
    #       [Evidence I, Image S | Identifier: STATE]            (page omitted)
    #
    #   Text-grounded (Fix B, 2026-05-19):
    #       [Evidence I, Text K | Identifier: STATE]
    #
    # P13 (2026-05-22): when `_index_grounded_evidence` started emitting the
    # `Image S` slot-indexed form, this regex still matched only `Page|Text`
    # — image-grounded records were dropped or their text was swallowed by
    # the next record. Extending the regex closes the loop so every
    # rewritten header round-trips through `EvidenceLedger.from_indexed_evidence`.
    #
    # `kind` captures the LOGICAL kind (`Image`/`Page`/`Text`); `slot` is
    # only set for `Image`; `locator` is the page number for `Image`/`Page`
    # forms and the K position for `Text`. See `from_indexed_evidence` for
    # how each kind populates the EvidenceRecord.
    r"\[Evidence\s+(\d+),\s*"
    r"(?:"
    r"(?P<kind_image>Image)\s+(?P<slot>\d+)"
    r"(?:\s*,\s*Page\s+(?P<image_page>\d+))?"
    r"|(?P<kind_other>Page|Text)\s+(?P<locator>\d+)"
    r")"
    r"(?P<meta>[^\]]*)\]",
    flags=re.IGNORECASE,
)
_IDENTIFIER_RE = re.compile(r"Identifier\s*:\s*(EXPLICIT\s*:\s*.+?|MISSING|NOT_APPLICABLE)\s*$", flags=re.IGNORECASE)


def _normalize_artifact_label(label: str) -> str:
    return re.sub(r"\s+", " ", (label or "").strip()).lower()


def extract_artifact_labels(text: str) -> tuple[str, ...]:
    labels = []
    seen = set()
    for match in _ARTIFACT_LABEL_RE.finditer(text or ""):
        label = re.sub(r"\s+", " ", match.group(0).strip())
        key = _normalize_artifact_label(label)
        if not key or key in seen:
            continue
        seen.add(key)
        labels.append(label)
    return tuple(labels)


def _artifact_kind_from_label(label: str) -> str:
    normalized = _normalize_artifact_label(label)
    if normalized.startswith(("fig", "figure")):
        return "figure"
    if normalized.startswith(("tab", "table")):
        return "table"
    if normalized.startswith(("sec", "section")):
        return "section"
    if normalized.startswith(("app", "appendix")):
        return "appendix"
    if normalized.startswith(("eq", "eqn", "equation")):
        return "equation"
    return "label"


def artifact_refs_from_text(text: str) -> tuple[ArtifactRef, ...]:
    refs = []
    seen = set()
    for label in extract_artifact_labels(text):
        kind = _artifact_kind_from_label(label)
        sig = (kind, _normalize_artifact_label(label))
        if sig in seen:
            continue
        seen.add(sig)
        refs.append(ArtifactRef(kind=kind, label=label))
    return tuple(refs)


def build_locator_index(indexed_evidence: str | None) -> dict[tuple[str, int], tuple[int, ...]]:
    """Map grounder evidence *locators* to the Evidence indices that carry them.

    Indexed-evidence headers carry both the Evidence index ``I`` (the canonical
    citation key, rendered to the user as ``[ID:I]``) and a locator the answer
    model tends to cite by instead — ``Page M``, ``Text K``, or ``Image S``.
    Returns ``{("page", M): (I, ...), ("text", K): (I, ...), ("image", S): (I, ...)}``
    so a later pass can rewrite answer-side ``[Page M]`` / ``[Text K]`` /
    ``[Image S]`` into ``[ID:I]``.

    Values are the FULL tuple of evidence indices for a locator (first-seen
    order), not a single winner: ``Text``/``Image`` are positional and unique,
    but a page number can repeat (multiple chunks on one page, or the same page
    number across different documents). The resolver uses the tuple length to
    refuse rewriting an ambiguous locator rather than guessing a document.

    Built from the same ``_EVIDENCE_HEADER_RE`` and string the grounder emits, so
    the map cannot drift from what the model actually saw.
    """
    index_map: dict[tuple[str, int], tuple[int, ...]] = {}
    for match in _EVIDENCE_HEADER_RE.finditer(indexed_evidence or ""):
        try:
            evidence_index = int(match.group(1))
        except (TypeError, ValueError):
            continue
        keys: list[tuple[str, int]] = []
        if match.group("kind_image"):
            slot = match.group("slot")
            if slot is not None:
                keys.append(("image", int(slot)))
            image_page = match.group("image_page")
            if image_page is not None:
                keys.append(("page", int(image_page)))
        else:
            kind = (match.group("kind_other") or "").strip().lower()
            locator = match.group("locator")
            if kind and locator is not None:
                keys.append((kind, int(locator)))
        for key in keys:
            existing = index_map.get(key, ())
            if evidence_index not in existing:
                index_map[key] = existing + (evidence_index,)
    return index_map


def _parse_identifier_meta(meta: str) -> tuple[str, str | None]:
    match = _IDENTIFIER_RE.search((meta or "").strip())
    if not match:
        return "NOT_APPLICABLE", None
    raw = match.group(1).strip()
    if raw.upper().startswith("EXPLICIT"):
        identifier = raw.split(":", 1)[1].strip() if ":" in raw else ""
        return "EXPLICIT", identifier or None
    if raw.upper() == "MISSING":
        return "MISSING", None
    return "NOT_APPLICABLE", None


@dataclass(frozen=True)
class EvidenceRecord:
    index: int
    doc_id: str = ""
    chunk_id: str = ""
    image_id: str | None = None
    page_num: int | None = None
    identifier_state: str = "NOT_APPLICABLE"
    identifier: str | None = None
    text: str = ""
    artifact_labels: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "doc_id": self.doc_id,
            "chunk_id": self.chunk_id,
            "image_id": self.image_id,
            "page_num": self.page_num,
            "identifier_state": self.identifier_state,
            "identifier": self.identifier,
            "text": self.text,
            "artifact_labels": list(self.artifact_labels),
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "EvidenceRecord | None":
        if not isinstance(payload, dict):
            return None
        try:
            index = int(payload.get("index", 0))
        except (TypeError, ValueError):
            index = 0
        page_num = payload.get("page_num")
        try:
            page_num = int(page_num) if page_num is not None else None
        except (TypeError, ValueError):
            page_num = None
        state = _normalize_text(payload.get("identifier_state") or "NOT_APPLICABLE").upper()
        if state not in {"EXPLICIT", "MISSING", "NOT_APPLICABLE"}:
            state = "NOT_APPLICABLE"
        return cls(
            index=index,
            doc_id=_normalize_text(payload.get("doc_id")),
            chunk_id=_normalize_text(payload.get("chunk_id")),
            image_id=_normalize_text(payload.get("image_id")) or None,
            page_num=page_num,
            identifier_state=state,
            identifier=_normalize_text(payload.get("identifier")) or None,
            text=_normalize_text(payload.get("text")),
            artifact_labels=tuple(_dedupe_strings(payload.get("artifact_labels"))),
        )

    def to_chunk(self) -> dict[str, Any]:
        chunk = {
            "chunk_id": self.chunk_id or f"evidence:{self.index}",
            "id": self.chunk_id or f"evidence:{self.index}",
            "doc_id": self.doc_id,
            "content_with_weight": self.text,
            "content": self.text,
            "evidence_index": self.index,
            "artifact_labels": list(self.artifact_labels),
            "identifier_state": self.identifier_state,
        }
        if self.page_num is not None:
            chunk["page_num"] = self.page_num
            chunk["page_num_int"] = self.page_num
        if self.image_id:
            chunk["image_id"] = self.image_id
            chunk["img_id"] = self.image_id
            chunk["expansion_image_id"] = self.image_id
        if self.identifier:
            chunk["identifier"] = self.identifier
        return sanitize_chunk_for_persistence(chunk)


@dataclass(frozen=True)
class EvidenceLedger:
    records: tuple[EvidenceRecord, ...] = ()

    def to_dicts(self) -> list[dict[str, Any]]:
        return [record.to_dict() for record in self.records]

    @classmethod
    def from_dicts(cls, payloads: Any) -> "EvidenceLedger":
        records = []
        if isinstance(payloads, list):
            for payload in payloads:
                record = EvidenceRecord.from_dict(payload)
                if record:
                    records.append(record)
        return cls(tuple(records))

    @classmethod
    def from_turn_state(cls, state: dict[str, Any] | None) -> "EvidenceLedger":
        if not isinstance(state, dict):
            return cls()
        return cls.from_dicts(state.get("evidence_ledger"))

    @classmethod
    def from_prompt_chunks(cls, chunks: list[dict] | None) -> "EvidenceLedger":
        records = []
        for index, chunk in enumerate(chunks or []):
            if not isinstance(chunk, dict):
                continue
            text = _normalize_text(chunk.get("vision_expansion") or chunk.get("content_with_weight") or chunk.get("content"))
            labels = extract_artifact_labels(text)
            page = _chunk_page_num(chunk)
            identifier_state = _normalize_text(chunk.get("identifier_state") or "NOT_APPLICABLE").upper()
            if identifier_state not in {"EXPLICIT", "MISSING", "NOT_APPLICABLE"}:
                identifier_state = "NOT_APPLICABLE"
            records.append(
                EvidenceRecord(
                    index=index,
                    doc_id=_normalize_text(_chunk_doc_id(chunk)),
                    chunk_id=_chunk_id(chunk) or "",
                    image_id=(
                        _normalize_text(_chunk_image_id(chunk) or "") or None
                        if chunk_is_visual_artifact(chunk)
                        else None
                    ),
                    page_num=int(page) if page is not None else None,
                    identifier_state=identifier_state,
                    identifier=_normalize_text(chunk.get("identifier")) or None,
                    text=text,
                    artifact_labels=labels,
                )
            )
        return cls(tuple(records))

    @classmethod
    def from_indexed_evidence(cls, indexed_evidence: str, prompt_chunks: list[dict] | None) -> "EvidenceLedger":
        chunks = prompt_chunks or []
        matches = list(_EVIDENCE_HEADER_RE.finditer(indexed_evidence or ""))
        records = []
        for pos, match in enumerate(matches):
            start = match.end()
            end = matches[pos + 1].start() if pos + 1 < len(matches) else len(indexed_evidence)
            body = (indexed_evidence or "")[start:end]
            # The merge (`_merge_grounded_parts`) joins evidence units with KNOWLEDGE_SEPARATOR: it ends the slice
            # before the next header and is no part of this record's text.
            if body.endswith(KNOWLEDGE_SEPARATOR):
                body = body[:-len(KNOWLEDGE_SEPARATOR)]
            text = _normalize_text(body)
            index = int(match.group(1))
            # P13 (2026-05-22): three accepted header shapes — Image slot
            # (with optional page), Page, Text. Normalize all of them to
            # a `kind` in {"page", "text"} for the downstream contract
            # the rest of this file expects. Image is logically a page-
            # grounded record (the slot is just an indexing detail).
            kind_image = match.group("kind_image")
            if kind_image:
                kind = "page"  # Image slot-indexed records ARE image-grounded.
                # Prefer the explicit page from the marker when present;
                # otherwise the chunk_page fallback below populates it.
                try:
                    locator_num = int(match.group("image_page")) if match.group("image_page") else 0
                except (TypeError, ValueError):
                    locator_num = 0
            else:
                kind = (match.group("kind_other") or "Page").strip().lower()
                try:
                    locator_num = int(match.group("locator"))
                except (TypeError, ValueError):
                    locator_num = 0
            identifier_state, identifier = _parse_identifier_meta(match.group("meta") or "")
            chunk = chunks[index] if index < len(chunks) and isinstance(chunks[index], dict) else {}
            labels = extract_artifact_labels(match.group(0) + " " + text)
            # For image-grounded records (legacy Page form OR new Image
            # slot form), locator_num is the page number — either recovered
            # directly from the grounder output (Page) or from the optional
            # `, Page M` suffix in the Image form. For text-grounded
            # records, locator_num is the 1-based text-only-chunk position
            # (Fix B); the source chunk's own page_num (if any) is the
            # meaningful one. In both image cases: prefer the chunk's
            # intrinsic page_num when available, fall back to the locator
            # number from the marker.
            chunk_page = _chunk_page_num(chunk)
            if chunk_page is not None:
                try:
                    page_num = int(chunk_page)
                except (TypeError, ValueError):
                    page_num = locator_num if kind == "page" else None
            else:
                page_num = locator_num if kind == "page" else None
            records.append(
                EvidenceRecord(
                    index=index,
                    doc_id=_normalize_text(_chunk_doc_id(chunk)),
                    chunk_id=_chunk_id(chunk) or "",
                    image_id=(
                        _normalize_text(_chunk_image_id(chunk) or "") or None
                        if chunk_is_visual_artifact(chunk)
                        else None
                    ),
                    page_num=page_num,
                    identifier_state=identifier_state,
                    identifier=identifier,
                    text=text,
                    artifact_labels=labels,
                )
            )
        return cls(tuple(records))

    def resolve_artifact_refs(self, refs: tuple[ArtifactRef, ...] | list[ArtifactRef]) -> list[EvidenceRecord]:
        if not refs or not self.records:
            return []
        by_label: dict[str, list[EvidenceRecord]] = defaultdict(list)
        for record in self.records:
            for label in record.artifact_labels:
                by_label[_normalize_artifact_label(label)].append(record)
        matched = []
        seen = set()
        for ref in refs:
            matched_this_ref = False
            for variant in _artifact_ref_variants(ref):
                for record in by_label.get(_normalize_artifact_label(variant), []):
                    sig = (record.index, record.chunk_id, record.image_id)
                    if sig in seen:
                        continue
                    seen.add(sig)
                    matched.append(record)
                    matched_this_ref = True
            if matched_this_ref:
                continue
            # RAGFlow renders evidence references as Fig. N chips in the UI.
            # A follow-up like "explain Fig. 6" usually refers to the prior
            # answer's evidence index, not a document-native figure caption.
            conversation_index = _artifact_ref_conversation_index(ref)
            if conversation_index is None:
                continue
            for record in self.records:
                if record.index != conversation_index:
                    continue
                sig = (record.index, record.chunk_id, record.image_id)
                if sig in seen:
                    continue
                seen.add(sig)
                matched.append(record)
        return matched

    def resolve_prior_entity_ref(self, ref: PriorEntityRef | None) -> list[EvidenceRecord]:
        if not ref or not self.records:
            return []
        description = _normalize_text(ref.description).lower()
        if not description:
            return []
        direct = []
        for record in self.records:
            candidates = [record.identifier or "", record.text or "", " ".join(record.artifact_labels)]
            if any(description in _normalize_text(candidate).lower() for candidate in candidates if candidate):
                direct.append(record)
        return direct or list(self.records)


    def to_chunks(self, records: list[EvidenceRecord] | tuple[EvidenceRecord, ...] | None = None) -> list[dict]:
        return [record.to_chunk() for record in (records if records is not None else self.records)]


@dataclass(frozen=True)
class FollowUpPlan:
    mode: str
    rewrite_query: str
    skip_retrieval: bool
    pin_prior: bool
    carry_prior_to_prompt: bool
    hard_doc_ids: tuple[str, ...]
    soft_doc_ids: tuple[str, ...]
    must_include_chunk_ids: tuple[str, ...]
    must_include_image_ids: tuple[str, ...]
    artifact_refs: tuple[ArtifactRef, ...]
    need_multimodal: bool
    reason: str
    fallback_intent: str = "topic_shift"
    prior_entity_ref: PriorEntityRef | None = None
    conversation_context: dict[str, Any] = field(default_factory=dict)
    topic_continuation: str = ""
    topic_anchor: str = ""
    referenced_prior_evidence: tuple[str, ...] = ()


_POLICY_TABLE: dict[str, FollowUpPolicy] = {
    "continuation": FollowUpPolicy(rewrite=True, pin_prior=True, scope_to_prior_docs=False, allow_skip_retrieval=False),
    "extraction": FollowUpPolicy(rewrite=False, pin_prior=True, scope_to_prior_docs=False, allow_skip_retrieval=True),
    "label_reference": FollowUpPolicy(rewrite=True, pin_prior=True, scope_to_prior_docs=True, allow_skip_retrieval=False),
    "topic_shift": FollowUpPolicy(rewrite=True, pin_prior=False, scope_to_prior_docs=False, allow_skip_retrieval=False),
}


def follow_up_policy(intent: str) -> FollowUpPolicy:
    return _POLICY_TABLE.get(intent, _POLICY_TABLE["topic_shift"])


_PRIOR_WEIGHT_FLOOR = 0.15
_PRIOR_CLUSTER_LOCAL_RADIUS = 6
_PRIOR_CLUSTER_BONUS = 0.18
_PRIOR_IMAGE_PIN_BONUS = 0.35
_MAX_CARRIED_PRIOR_CHUNKS = 4
_FOLLOWUP_TOPIC_SHIFT_MIN_TERMS = 2
_FOLLOWUP_TOPIC_SHIFT_MAX_OVERLAP = 0.35
_CONVERSATION_CONTEXT_DEFAULT_TOKENS = 8000
_CONVERSATION_CONTEXT_MIN_TOKENS = 1000
_CONVERSATION_CONTEXT_TOPIC_PLACEHOLDERS = {
    "",
    "new chat",
    "new conversation",
    "new session",
    "untitled",
}


def _normalize_scalar(value):
    while isinstance(value, (list, tuple, set)):
        if not value:
            return None
        value = next(iter(value))
    return value


def _normalize_text(value: Any) -> str:
    if value is None:
        return ""
    return re.sub(r"\s+", " ", str(value)).strip()


def _normalized_query_text(value: Any) -> str:
    return _normalize_text(value).lower()


def _dedupe_strings(values: list[Any] | tuple[Any, ...] | set[Any] | None) -> list[str]:
    deduped = []
    seen = set()
    for raw in values or []:
        value = _normalize_scalar(raw)
        if value is None:
            continue
        text = str(value).strip()
        if not text or text in seen:
            continue
        seen.add(text)
        deduped.append(text)
    return deduped


def _chunk_id(chunk: dict) -> str | None:
    value = _normalize_scalar(chunk.get("chunk_id"))
    if value is None:
        value = _normalize_scalar(chunk.get("id"))
    value = _normalize_text(value)
    return value or None


def _chunk_page_key(chunk: dict) -> str | None:
    doc_id = _normalize_text(_chunk_doc_id(chunk))
    page_num = _chunk_page_num(chunk)
    if not doc_id or page_num is None:
        return None
    return f"{doc_id}::{int(page_num)}"


def _normalized_chunk_field(chunk: dict, *keys: str) -> str:
    parts = [chunk.get(key) for key in keys if chunk.get(key)]
    return re.sub(r"\s+", " ", " ".join(str(part) for part in parts if part)).strip().lower()


def _artifact_variant_pattern(variant: str) -> re.Pattern[str]:
    escaped = re.escape(variant).replace(r"\ ", r"\s+")
    return re.compile(rf"(?<![a-z0-9]){escaped}(?![a-z0-9])", flags=re.IGNORECASE)


def _chunk_matches_artifact_ref(chunk: dict, ref: ArtifactRef, *, fallback_to_metadata: bool = False) -> bool:
    fields = ("content_with_weight", "content", "vision_expansion")
    if fallback_to_metadata:
        fields = ("docnm_kwd", "document_name")
    haystack = _normalized_chunk_field(chunk, *fields)
    if not haystack:
        return False
    return any(_artifact_variant_pattern(variant).search(haystack) for variant in _artifact_ref_variants(ref))


def _chunk_identity(chunk: dict):
    chunk_id = _chunk_id(chunk)
    if chunk_id:
        return ("chunk", chunk_id)
    page_key = _chunk_page_key(chunk)
    if page_key:
        return ("page", page_key, _normalize_text(_chunk_image_id(chunk) or ""))
    doc_id = _normalize_text(_chunk_doc_id(chunk))
    image_id = _normalize_text(_chunk_image_id(chunk) or "")
    return ("fallback", doc_id, image_id, _normalize_text(chunk.get("content") or chunk.get("content_with_weight") or "")[:128])


def _artifact_ref_variants(ref: ArtifactRef) -> set[str]:
    normalized = _normalize_text(ref.label).lower()
    if not normalized:
        return set()
    variants = {normalized}

    def add_prefixed_variants(prefix: str, aliases: tuple[str, ...]):
        if not normalized.startswith(prefix):
            return
        suffix = normalized[len(prefix):].strip()
        if not suffix:
            return
        variants.update(f"{alias} {suffix}" for alias in aliases)

    if ref.kind == "figure":
        add_prefixed_variants("figure ", ("fig.", "fig"))
    if ref.kind == "section":
        add_prefixed_variants("section ", ("sec.", "sec"))
    if ref.kind == "table":
        add_prefixed_variants("table ", ("tab.", "tab", "tbl.", "tbl"))
    if ref.kind == "appendix":
        add_prefixed_variants("appendix ", ("app.", "app"))
    if ref.kind == "equation":
        add_prefixed_variants("equation ", ("eq.", "eq", "eqn.", "eqn"))
    return {variant for variant in variants if variant}


def _artifact_ref_conversation_index(ref: ArtifactRef) -> int | None:
    if ref.kind not in {"figure", "label"}:
        return None
    label = _normalize_text(ref.label).lower()
    match = re.fullmatch(r"(?:fig(?:ure)?\.?\s*)?(\d+)", label)
    if not match:
        return None
    try:
        return int(match.group(1))
    except ValueError:
        return None


def _artifact_ref_to_dict(ref: ArtifactRef, chunk: dict | None = None) -> dict[str, Any]:
    payload = {"kind": ref.kind, "label": ref.label}
    if not chunk:
        return payload
    doc_id = _normalize_text(_chunk_doc_id(chunk))
    chunk_id = _chunk_id(chunk)
    image_id = _normalize_text(_chunk_image_id(chunk) or "")
    page_num = _chunk_page_num(chunk)
    if doc_id:
        payload["doc_id"] = doc_id
    if chunk_id:
        payload["chunk_id"] = chunk_id
    if image_id:
        payload["image_id"] = image_id
    if page_num is not None:
        payload["page_num"] = int(page_num)
    return payload


def _normalize_artifact_refs(raw_refs: Any) -> tuple[ArtifactRef, ...]:
    refs = []
    seen = set()
    if not isinstance(raw_refs, list):
        return tuple()
    for raw_ref in raw_refs:
        if not isinstance(raw_ref, dict):
            continue
        kind = _normalize_text(raw_ref.get("kind") or "label").lower() or "label"
        label = _normalize_text(raw_ref.get("label"))
        if not label:
            continue
        sig = (kind, label.lower())
        if sig in seen:
            continue
        seen.add(sig)
        refs.append(ArtifactRef(kind=kind, label=label))
    return tuple(refs)


def _normalize_prior_entity_ref(raw_ref: Any) -> PriorEntityRef | None:
    if not isinstance(raw_ref, dict):
        return None
    description = _normalize_text(raw_ref.get("description"))
    if not description:
        return None
    kind = _normalize_text(raw_ref.get("kind") or "entity").lower() or "entity"
    return PriorEntityRef(kind=kind, description=description)


def _planner_prior_turn_summary(prior_turn_state: dict | None) -> dict[str, Any]:
    prior_turn_state = prior_turn_state or {}
    _, units_summary, excerpts = evidence_units_projection(prior_turn_state)  # S-D D7, O-x: unbudgeted (RC-111)
    summary = {
        "mode": _normalize_text(prior_turn_state.get("mode") or "fresh"),
        "selection_mode": _normalize_text(prior_turn_state.get("selection_mode") or "ranked"),
        "selected_doc_ids": _dedupe_strings(prior_turn_state.get("selected_doc_ids")),
        "selected_image_ids": _dedupe_strings(prior_turn_state.get("selected_image_ids")),
        "selected_labels": deepcopy(prior_turn_state.get("selected_labels") or []),
        "evidence_summary": _normalize_text(units_summary),
        "used_excerpts": _normalize_text(excerpts),
    }
    evidence_ledger = deepcopy(prior_turn_state.get("evidence_ledger") or [])
    if evidence_ledger:
        summary["evidence_ledger"] = evidence_ledger
    return summary


def _cited_positions(selected_chunks: list[dict], cited_indices) -> set[int]:
    """Citation indices index into the prompt chunk order, which is the order of ``selected_chunks`` as passed to
    ``build_turn_state``."""
    return {int(i) for i in (cited_indices or []) if str(i).strip().isdigit() and 0 <= int(i) < len(selected_chunks)}


_PRIOR_SECTION_UNIT_HEADER = load_prompt("prior_section_unit_header")
_EVIDENCE_BLOCK_HEADER = re.compile(r"\[Evidence\s+\d+")
# the knowledge separator as `load_prior_turn_state`'s whitespace normalisation leaves it between persisted blocks
_PRIOR_UNIT_JOIN = f" {_normalize_text(KNOWLEDGE_SEPARATOR)} "


def _chunk_summary_text(chunk: dict) -> str:
    return _normalize_text(chunk.get("vision_expansion") or chunk.get("content_with_weight") or chunk.get("content"))


def _chunk_units(chunks: list[dict]) -> list[list[tuple[int, dict]]]:
    """Invariant 231 (S-D): the persisted chunks as units, by `SECTION_GROUP_KEY` value (the membership map), in
    order of each unit's first chunk; an unkeyed chunk is its own unit. Members are `(position, chunk)`."""
    units: list[list[tuple[int, dict]]] = []
    by_key: dict[str, list[tuple[int, dict]]] = {}
    for pos, chunk in enumerate(chunks or []):
        if not isinstance(chunk, dict):
            continue
        key = chunk.get(SECTION_GROUP_KEY)
        if not key:
            units.append([(pos, chunk)])
        elif key in by_key:
            by_key[key].append((pos, chunk))
        else:
            by_key[key] = [(pos, chunk)]
            units.append(by_key[key])
    return units


def _is_group(members: list[tuple[int, dict]]) -> bool:
    return bool(members) and bool(members[0][1].get(SECTION_GROUP_KEY))


def _prior_unit_header(members: list[dict]) -> str:
    """The persisted state keeps no section manifest, so a prior group is named by its document, pages and member
    count (the section title is not persisted)."""
    pages = dict.fromkeys(p for chunk in members if (p := _chunk_page_num(chunk)) is not None)  # reading order
    first = members[0] if members else {}
    return _normalize_text(PROMPT_JINJA_ENV.from_string(_PRIOR_SECTION_UNIT_HEADER).render(
        document=_normalize_text(first.get("docnm_kwd") or first.get("document_name")),
        pages=", ".join(str(p) for p in pages), count=len(members)))


def _summarize_units(chunks: list[dict], max_chars: int = 600) -> str:
    """Invariant 231 (S-D, D5 `summary`): `_summarize_chunks`' 600-character budget shared over the first 3 UNITS.
    A group is named by its header and cut at a sentence boundary; a singleton keeps today's rule. With no group
    among the first 3 units it is `_summarize_chunks(chunks)` byte for byte."""
    units = _chunk_units(chunks)
    if not any(_is_group(members) for members in units[:3]):
        return _summarize_chunks(chunks, max_chars)
    texts = []
    remaining = max_chars
    for members in units[:3]:
        if not _is_group(members):
            text = _chunk_summary_text(members[0][1])
            if not text:
                continue
            if len(text) > remaining:
                text = text[: max(remaining - 3, 0)].rstrip() + "..."
        else:
            parts = [t for _, chunk in members if (t := _chunk_summary_text(chunk))]
            if not parts:
                continue
            header = _prior_unit_header([chunk for _, chunk in members])
            text = f"{header} {' '.join(parts)}"
            if len(text) > remaining:
                text = header if len(header) <= remaining else header[: max(remaining - 3, 0)].rstrip() + "..."
                for sentence in _split_evidence_units("\n\n".join(parts)):
                    candidate = f"{text} {sentence}"
                    if len(candidate) > remaining:
                        break
                    text = candidate
        texts.append(text)
        remaining -= len(text)
        if remaining <= 0:
            break
    return "\n\n".join(texts)


def _view_unit(gid: str, kind: str, members: list[dict], text: str) -> dict[str, Any]:
    pages = dict.fromkeys(p for chunk in members if (p := _chunk_page_num(chunk)) is not None)
    first = members[0] if members else {}
    return {"gid": gid, "kind": kind,
            "title": _normalize_text(first.get("docnm_kwd") or first.get("document_name")),
            "pages": list(pages), "member_ids": [_chunk_id(chunk) or "" for chunk in members], "text": text}


def _render_units(view: list[dict[str, Any]]) -> str:
    return _PRIOR_UNIT_JOIN.join(unit["text"] for unit in view if unit["text"])


def _units_projection(*, chunks: list[dict], cited_indices, used_excerpts: str, ledger) -> tuple[list | None, str]:
    """D5's view and `excerpts` rendering. A grounded excerpt (`[Evidence N]` headers) joins its blocks to their
    units through the ledger's chunk id (`prior_units`); uncompacted, `excerpts` IS the persisted string. A text
    turn's view is formed from the WHOLE selection first, then the units with any cited member are kept whole (sol
    F1); with nothing cited there is no view and the persisted string stands (O-v, sol F2)."""
    excerpts = _normalize_text(used_excerpts)
    if _EVIDENCE_BLOCK_HEADER.search(excerpts):
        by_id = {cid: chunk for chunk in chunks if isinstance(chunk, dict) and (cid := _chunk_id(chunk))}
        view = []
        for label, blocks in prior_units(excerpts, ledger, chunks):
            ids = [] if label.startswith("unmapped:") else label.split(",")
            members = [by_id[i] for i in ids if i in by_id]
            kind = "unmapped" if not ids else ("group" if any(m.get(SECTION_GROUP_KEY) for m in members) else "singleton")
            view.append(_view_unit(label, kind, members, _normalize_text(_PRIOR_UNIT_JOIN.join(blocks))))
        return view, excerpts
    cited = _cited_positions(chunks, cited_indices)
    if not cited:
        return None, excerpts
    view = []
    for members in _chunk_units(chunks):
        if not cited.intersection(pos for pos, _ in members):
            continue
        member_chunks = [chunk for _, chunk in members]
        gid = str(member_chunks[0].get(SECTION_GROUP_KEY) or _chunk_id(member_chunks[0]) or f"index:{members[0][0]}")
        text = " ".join(t for chunk in member_chunks if (t := _chunk_summary_text(chunk)))
        view.append(_view_unit(gid, "group" if _is_group(members) else "singleton", member_chunks, text))
    return view, _render_units(view)


def _prior_summary(prior_turn_state: dict[str, Any]) -> str:
    """D5 `summary`: what a summary reader read (`evidence_summary`, else a summary of the selection), with the
    summary taken over units."""
    return _normalize_text(prior_turn_state.get("evidence_summary")) or _summarize_units(
        list(prior_turn_state.get("selected_chunks") or []))


def evidence_units_projection(prior_turn_state: dict[str, Any] | None) -> tuple[list | None, str, str]:
    """Invariant 231 (S-D, D5, O-u): the prior turn's evidence as units — `(view, summary, excerpts)`. Pure. The
    view (`{gid, kind: group | singleton | unmapped, title, pages, member_ids, text}`) is only A5c's compaction
    input; it is never stored in a context, a plan, a turn state or the planner summary (R4)."""
    state = prior_turn_state or {}
    chunks = [chunk for chunk in state.get("selected_chunks") or [] if isinstance(chunk, dict)]
    view, excerpts = _units_projection(chunks=chunks, cited_indices=state.get("cited_indices"),
                                       used_excerpts=state.get("used_excerpts") or "",
                                       ledger=EvidenceLedger.from_turn_state(state))
    return view, _prior_summary(state), excerpts


def _summarize_chunks(chunks: list[dict], max_chars: int = 600) -> str:
    texts = []
    remaining = max_chars
    for chunk in chunks[:3]:
        text = _normalize_text(chunk.get("vision_expansion") or chunk.get("content_with_weight") or chunk.get("content"))
        if not text:
            continue
        if len(text) > remaining:
            text = text[: max(remaining - 3, 0)].rstrip() + "..."
        texts.append(text)
        remaining -= len(text)
        if remaining <= 0:
            break
    return "\n\n".join(texts)


def _build_legacy_turn_state(prior_reference: dict | None) -> dict[str, Any]:
    if not isinstance(prior_reference, dict):
        return {
            "mode": "fresh",
            "selection_mode": "ranked",
            "selected_chunks": [],
            "selected_doc_aggs": [],
            "selected_chunk_ids": [],
            "selected_doc_ids": [],
            "selected_image_ids": [],
            "selected_region_ids": [],
            "selected_page_keys": [],
            "selected_labels": [],
            "prior_entity_ref": None,
            "grounding": [],
            "evidence_ledger": [],
            "cited_indices": [],
            "trace": {},
            "retrieval_scope": {"hard_doc_ids": [], "soft_doc_ids": []},
            "evidence_summary": "",
            "used_excerpts": "",
            "conversation_context": {},
        }

    raw_chunks = [
        sanitize_chunk_for_persistence(chunk)
        for chunk in prior_reference.get("chunks") or []
        if isinstance(chunk, dict)
    ]
    return {
        "mode": "fresh",
        "selection_mode": _normalize_text((prior_reference.get("intent") or {}).get("selection_mode") or "ranked"),
        "selected_chunks": raw_chunks,
        "selected_doc_aggs": deepcopy(prior_reference.get("doc_aggs") or []),
        "selected_chunk_ids": _dedupe_strings([_chunk_id(chunk) for chunk in raw_chunks]),
        "selected_doc_ids": _dedupe_strings([_chunk_doc_id(chunk) for chunk in raw_chunks]),
        "selected_image_ids": _dedupe_strings(
            [image_id for chunk in raw_chunks for image_id in _chunk_image_ids(chunk)]
        ),
        "selected_region_ids": _dedupe_strings(
            [_chunk_id(chunk) for chunk in raw_chunks if _normalize_text(chunk.get("vision_scope")) == "region"]
        ),
        "selected_page_keys": _dedupe_strings([_chunk_page_key(chunk) for chunk in raw_chunks]),
        "selected_labels": [],
        "prior_entity_ref": None,
        "grounding": [
            {
                "image_id": _normalize_text(_chunk_image_id(chunk) or ""),
                "bbox": list(chunk.get("grounded_bbox") or []),
            }
            for chunk in raw_chunks
            if isinstance(chunk.get("grounded_bbox"), (list, tuple)) and len(chunk.get("grounded_bbox")) == 4
        ],
        "evidence_ledger": [],
        "cited_indices": [],
        "trace": {},
        "retrieval_scope": {"hard_doc_ids": [], "soft_doc_ids": []},
        "evidence_summary": _summarize_units(raw_chunks),
        "used_excerpts": "",
        "conversation_context": {},
    }


def load_prior_turn_state(prior_reference: dict | None) -> dict[str, Any]:
    legacy = _build_legacy_turn_state(prior_reference)
    if not isinstance(prior_reference, dict):
        return legacy

    state = prior_reference.get("turn_state")
    if not isinstance(state, dict):
        return legacy

    selected_chunks = [
        sanitize_chunk_for_persistence(chunk)
        for chunk in state.get("selected_chunks") or []
        if isinstance(chunk, dict)
    ] or legacy["selected_chunks"]
    selected_doc_aggs = deepcopy(state.get("selected_doc_aggs") or []) or legacy["selected_doc_aggs"]

    normalized = {
        "mode": _normalize_text(state.get("mode") or legacy["mode"]) or "fresh",
        "selection_mode": _normalize_text(state.get("selection_mode") or legacy["selection_mode"]) or "ranked",
        "selected_chunks": selected_chunks,
        "selected_doc_aggs": selected_doc_aggs,
        "selected_chunk_ids": _dedupe_strings(state.get("selected_chunk_ids") or [_chunk_id(chunk) for chunk in selected_chunks]),
        "selected_doc_ids": _dedupe_strings(state.get("selected_doc_ids") or [_chunk_doc_id(chunk) for chunk in selected_chunks]),
        "selected_image_ids": _dedupe_strings(
            state.get("selected_image_ids")
            or [image_id for chunk in selected_chunks for image_id in _chunk_image_ids(chunk)]
        ),
        "selected_region_ids": _dedupe_strings(
            state.get("selected_region_ids")
            or [_chunk_id(chunk) for chunk in selected_chunks if _normalize_text(chunk.get("vision_scope")) == "region"]
        ),
        "selected_page_keys": _dedupe_strings(state.get("selected_page_keys") or [_chunk_page_key(chunk) for chunk in selected_chunks]),
        "selected_labels": deepcopy(state.get("selected_labels") or legacy["selected_labels"]),
        "prior_entity_ref": deepcopy(state.get("prior_entity_ref") or legacy.get("prior_entity_ref")),
        "grounding": deepcopy(state.get("grounding") or legacy["grounding"]),
        "evidence_ledger": deepcopy(state.get("evidence_ledger") or legacy.get("evidence_ledger") or []),
        "cited_indices": [
            int(value)
            for value in (state.get("cited_indices") or legacy.get("cited_indices") or [])
            if str(value).strip().isdigit()
        ],
        "trace": deepcopy(state.get("trace") or legacy.get("trace") or {}),
        "retrieval_scope": {
            "hard_doc_ids": _dedupe_strings(((state.get("retrieval_scope") or {}).get("hard_doc_ids"))),
            "soft_doc_ids": _dedupe_strings(((state.get("retrieval_scope") or {}).get("soft_doc_ids"))),
        },
        "evidence_summary": _normalize_text(state.get("evidence_summary") or legacy["evidence_summary"]),
        "used_excerpts": _normalize_text(state.get("used_excerpts") or legacy.get("used_excerpts") or ""),
        "conversation_context": deepcopy(state.get("conversation_context") or legacy.get("conversation_context") or {}),
    }
    return normalized


def _chunk_image_id(chunk: dict) -> str | None:
    for key in ("image_id", "img_id", "expansion_image_id"):
        raw = chunk.get(key)
        if raw:
            value = str(_normalize_scalar(raw)).strip()
            if value:
                return value
    return None


def _chunk_image_ids(chunk: dict) -> list[str]:
    values = []
    for key in ("image_id", "img_id", "expansion_image_id"):
        raw = _normalize_scalar(chunk.get(key))
        if raw is None:
            continue
        text = str(raw).strip()
        if text:
            values.append(text)
    return _dedupe_strings(values)


def _prior_image_ids(prior_chunks: list[dict] | None) -> set[str]:
    image_ids: set[str] = set()
    for chunk in prior_chunks or []:
        for image_id in _chunk_image_ids(chunk):
            image_ids.add(image_id)
    return image_ids


def _prior_anchor_pages_by_doc(prior_chunks: list[dict] | None) -> dict[str, list[int]]:
    anchors = defaultdict(set)
    for chunk in prior_chunks or []:
        doc_id = _chunk_doc_id(chunk)
        page_num = _chunk_page_num(chunk)
        if not doc_id or page_num is None:
            continue
        anchors[str(doc_id)].add(int(page_num))
    return {doc_id: sorted(pages) for doc_id, pages in anchors.items() if pages}


def _page_distance_to_prior(chunk: dict, prior_pages_by_doc: dict[str, list[int]]) -> int | None:
    doc_id = _chunk_doc_id(chunk)
    page_num = _chunk_page_num(chunk)
    if not doc_id or page_num is None:
        return None
    anchors = prior_pages_by_doc.get(str(doc_id)) or []
    if not anchors:
        return None
    return min(abs(int(page_num) - int(anchor_page)) for anchor_page in anchors)


def _prior_cluster_locality(distance: int | None) -> float:
    if distance is None:
        return 0.0
    if distance <= 1:
        return 1.0
    if distance <= _PRIOR_CLUSTER_NEAR_RADIUS:
        return 0.8
    if distance <= 4:
        return 0.45
    if distance <= _PRIOR_CLUSTER_LOCAL_RADIUS:
        return 0.2
    return 0.0


def _compute_prior_weight(
    current_chunks: list[dict],
    prior_chunks: list[dict] | None,
    *,
    analysis_window: int = 8,
) -> float:
    if not prior_chunks or not current_chunks:
        return 0.0

    prior_pages_by_doc = _prior_anchor_pages_by_doc(prior_chunks)
    if not prior_pages_by_doc:
        return _PRIOR_WEIGHT_FLOOR

    window = current_chunks[:analysis_window]
    page_distances: list[int] = []
    unique_page_keys = set()
    for chunk in window:
        page_key = (_chunk_doc_id(chunk), _chunk_page_num(chunk))
        if page_key in unique_page_keys:
            continue
        unique_page_keys.add(page_key)
        distance = _page_distance_to_prior(chunk, prior_pages_by_doc)
        if distance is not None:
            page_distances.append(distance)
    if not page_distances:
        return _PRIOR_WEIGHT_FLOOR

    avg_distance = sum(page_distances) / len(page_distances)
    exact_ratio = sum(1 for distance in page_distances if distance == 0) / len(page_distances)
    near_ratio = sum(1 for distance in page_distances if distance <= _PRIOR_CLUSTER_NEAR_RADIUS) / len(page_distances)
    local_ratio = sum(1 for distance in page_distances if distance <= _PRIOR_CLUSTER_LOCAL_RADIUS) / len(page_distances)
    proximity_weight = 1.0 / (1.0 + avg_distance / 2.0)

    weight = (
        _PRIOR_WEIGHT_FLOOR
        + 0.35 * exact_ratio
        + 0.30 * near_ratio
        + 0.20 * local_ratio
        + 0.15 * proximity_weight
    )
    return min(weight, 1.0)


def _apply_prior_cluster_bias(
    chunks: list[dict],
    prior_chunks: list[dict] | None,
    *,
    prior_weight: float,
) -> list[dict]:
    if not chunks or not prior_chunks or prior_weight <= 0:
        return list(chunks)

    prior_pages_by_doc = _prior_anchor_pages_by_doc(prior_chunks)
    prior_images = _prior_image_ids(prior_chunks)
    if not prior_pages_by_doc and not prior_images:
        return list(chunks)

    rescored = []
    for rank, chunk in enumerate(chunks):
        distance = _page_distance_to_prior(chunk, prior_pages_by_doc)
        locality = _prior_cluster_locality(distance)
        bonus = prior_weight * _PRIOR_CLUSTER_BONUS * locality
        image_match = 0
        if prior_images:
            chunk_img = _chunk_image_id(chunk)
            if chunk_img and chunk_img in prior_images:
                bonus += prior_weight * _PRIOR_IMAGE_PIN_BONUS
                image_match = 1
        rescored.append(
            (
                image_match,
                _branch_rank_score(rank) + bonus,
                locality,
                -rank,
                chunk,
            )
        )
    rescored.sort(key=lambda item: (item[0], item[1], item[2], item[3]), reverse=True)
    return [chunk for _, _, _, _, chunk in rescored]


def _anchored_doc_ids(prior_chunks: list[dict] | None, current_doc_ids: list[str] | None = None) -> list[str]:
    prior_doc_ids = list(_prior_anchor_pages_by_doc(prior_chunks).keys())
    if not prior_doc_ids:
        return []
    if not current_doc_ids:
        return prior_doc_ids
    current_set = set(current_doc_ids)
    intersected = [doc_id for doc_id in prior_doc_ids if doc_id in current_set]
    return intersected


def _resolve_artifact_ref_chunks(artifact_refs: tuple[ArtifactRef, ...], chunks: list[dict]) -> list[dict]:
    if not artifact_refs or not chunks:
        return []

    def collect_matches(*, fallback_to_metadata: bool = False) -> list[dict]:
        matched = []
        seen = set()
        for chunk in chunks:
            for ref in artifact_refs:
                if not _chunk_matches_artifact_ref(chunk, ref, fallback_to_metadata=fallback_to_metadata):
                    continue
                sig = _chunk_identity(chunk)
                if sig in seen:
                    break
                seen.add(sig)
                matched.append(chunk)
                break
        return matched

    matched = collect_matches()
    if matched:
        return matched
    return collect_matches(fallback_to_metadata=True)


def _merge_chunk_lists_local(primary: list[dict], secondary: list[dict]) -> list[dict]:
    """First occurrence per `_chunk_identity` wins (position by the caller's order). Invariant 231 (S-D, D2): on a
    duplicate where exactly ONE copy carries N1's `score_provenance: "prior"` mark, the kept copy takes the unmarked
    (fresh) copy's scores, is marked `fresh` and carries the prior copy's `_carried`/`_pinned` tag. Both copies
    marked (the reuse turn, O-w) or neither: the first occurrence, untouched."""
    merged = []
    position: dict[Any, int] = {}
    for chunk in (primary or []) + (secondary or []):
        if not isinstance(chunk, dict):
            continue
        sig = _chunk_identity(chunk)
        if sig not in position:
            position[sig] = len(merged)
            merged.append(deepcopy(chunk))
            continue
        kept = merged[position[sig]]
        kept_prior = kept.get("score_provenance") == "prior"
        if kept_prior == (chunk.get("score_provenance") == "prior"):
            continue
        fresh, prior = (chunk, kept) if kept_prior else (kept, chunk)
        for key in SCORE_KEYS:
            if key in fresh:
                kept[key] = deepcopy(fresh[key])
            else:
                kept.pop(key, None)
        for tag in ("_carried", "_pinned"):
            if prior.get(tag):
                kept[tag] = True
        kept["score_provenance"] = "fresh"
    return merged


def _unit_key(chunk: dict, member_of: dict[str, str]):
    """S-D: a chunk's unit — its prior section group (membership map) or the chunk itself."""
    cid = _chunk_id(chunk)
    return ("unit", member_of[cid]) if cid and cid in member_of else _chunk_identity(chunk)


def _unit_count(chunks: list[dict], member_of: dict[str, str]) -> int:
    return len({_unit_key(chunk, member_of) for chunk in chunks if isinstance(chunk, dict)})


def _admit_by_units(chunks: list[dict], member_of: dict[str, str], limit: int, *, prefix: int = 0) -> list[dict]:
    """S-D (D1/D3): walking `chunks`, the count rises at a unit's first chunk; a chunk is kept iff its unit was met
    within `limit` units; a chunk whose position lies within `prefix` (today's chunk slice) admits its unit too, so
    the result is a superset of today's slice for every input. Nothing is cut inside an admitted unit and nothing
    moves."""
    admitted: set = set()
    kept = []
    for pos, chunk in enumerate(chunks):
        key = _unit_key(chunk, member_of)
        if key not in admitted and (len(admitted) < limit or pos < prefix):
            admitted.add(key)
        if key in admitted:
            kept.append(chunk)
    return kept


def _mode_from_intent(intent: str) -> str:
    return {
        "continuation": "local_expand",
        "extraction": "reuse",
        "label_reference": "label_resolve",
        "topic_shift": "fresh",
    }.get(intent, "fresh")


def _user_queries(messages: list[dict[str, Any]] | None) -> list[str]:
    return [
        _normalize_text(message.get("content"))
        for message in messages or []
        if message.get("role") == "user" and _normalize_text(message.get("content"))
    ]


def _assistant_messages(messages: list[dict[str, Any]] | None) -> list[str]:
    return [
        _normalize_text(message.get("content"))
        for message in messages or []
        if message.get("role") == "assistant" and _normalize_text(message.get("content"))
    ]


def _meaningful_conversation_topic(conversation_topic: str = "") -> str:
    topic = _normalize_text(conversation_topic)
    if topic.lower() in _CONVERSATION_CONTEXT_TOPIC_PLACEHOLDERS:
        return ""
    return topic


def _trim_text_to_context_budget(text: str, max_tokens: int) -> str:
    text = _normalize_text(text)
    if not text or max_tokens <= 0 or num_tokens_from_string(text) <= max_tokens:
        return text
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        candidate = text[:mid].rstrip()
        if num_tokens_from_string(candidate) <= max_tokens:
            lo = mid
        else:
            hi = mid - 1
    trimmed = text[:lo].rstrip()
    return f"{trimmed}..." if trimmed and len(trimmed) < len(text) else trimmed


def _conversation_context_token_count(context: dict[str, Any]) -> int:
    try:
        return num_tokens_from_string(json.dumps(context, ensure_ascii=False, sort_keys=True))
    except Exception:
        return num_tokens_from_string(str(context))


def _pack_prior_units(units_view: list[dict[str, Any]], budget: int) -> str:
    """Invariant 231 (S-D, D6, A5c): the prior evidence re-rendered from whole units packed in order into `budget`
    tokens (exact fit allowed). The first GROUP unit that does not fit stops packing (D1(b)): it and every later unit
    are `unit:not_sent`; a singleton or unmapped block that does not fit is trimmed to the remainder."""
    kept: list[str] = []
    for pos, unit in enumerate(units_view):
        text = _normalize_text(unit.get("text"))
        if not text:
            continue
        if num_tokens_from_string(_PRIOR_UNIT_JOIN.join(kept + [text])) <= budget:
            kept.append(text)
            continue
        if unit.get("kind") == "group":
            logging.info("prior context: section unit %s does not fit %d tokens; packing stops, %d unit(s) "
                         "unit:not_sent (invariant 231, D1(b))", unit.get("gid"), budget, len(units_view) - pos)
            break
        allowance = budget - (num_tokens_from_string(_PRIOR_UNIT_JOIN.join(kept + [""])) if kept else 0)
        while allowance > 0:  # the trim's "..." can tokenize across the cut; shrink until the whole string fits
            trimmed = _trim_text_to_context_budget(text, allowance)
            if not trimmed:
                break  # nothing fits a smaller allowance either
            if num_tokens_from_string(_PRIOR_UNIT_JOIN.join(kept + [trimmed])) <= budget:
                kept.append(trimmed)
                break
            allowance -= 1
    return _PRIOR_UNIT_JOIN.join(kept)


def _compact_conversation_context(context: dict[str, Any], max_tokens: int, *,
                                  units_view: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    try:
        max_tokens = int(max_tokens or _CONVERSATION_CONTEXT_DEFAULT_TOKENS)
    except (TypeError, ValueError):
        max_tokens = _CONVERSATION_CONTEXT_DEFAULT_TOKENS
    max_tokens = max(80, max_tokens)
    compacted = deepcopy(context)
    recent = list(compacted.get("recent_messages") or [])
    moved_lines: list[str] = []

    def move_oldest_message() -> bool:
        if not recent:
            return False
        message = recent.pop(0)
        role = _normalize_text(message.get("role") if isinstance(message, dict) else "")
        content = _normalize_text(message.get("content") if isinstance(message, dict) else message)
        if content:
            moved_lines.append(f"{role}: {content[:220]}")
        compacted["recent_messages"] = recent
        return True

    while len(recent) > 6 and _conversation_context_token_count(compacted) > max_tokens:
        if not move_oldest_message():
            break

    if moved_lines:
        prior_summary = _normalize_text(compacted.get("running_summary"))
        summary = "\n".join([part for part in [prior_summary, *moved_lines] if part])
        compacted["running_summary"] = _trim_text_to_context_budget(summary, max_tokens // 3)

    while len(recent) > 2 and _conversation_context_token_count(compacted) > max_tokens:
        if not move_oldest_message():
            break
        summary = "\n".join(
            part
            for part in [
                _normalize_text(compacted.get("running_summary")),
                moved_lines[-1] if moved_lines else "",
            ]
            if part
        )
        compacted["running_summary"] = _trim_text_to_context_budget(summary, max_tokens // 3)

    if _conversation_context_token_count(compacted) > max_tokens:
        if units_view and any(unit["kind"] == "group" for unit in units_view):
            compacted["evidence_summary"] = _pack_prior_units(units_view, max(80, max_tokens // 4))
        else:
            compacted["evidence_summary"] = _trim_text_to_context_budget(
                _normalize_text(compacted.get("evidence_summary")),
                max(80, max_tokens // 4),
            )
        compacted["running_summary"] = _trim_text_to_context_budget(
            _normalize_text(compacted.get("running_summary")),
            max(120, max_tokens // 3),
        )

    if _conversation_context_token_count(compacted) > max_tokens and recent:
        compacted["recent_messages"] = recent[-2:]

    return compacted


def build_conversation_context(
    *,
    messages: list[dict[str, Any]] | None,
    prior_turn_state: dict[str, Any] | None,
    conversation_topic: str = "",
    max_tokens: int = _CONVERSATION_CONTEXT_DEFAULT_TOKENS,
) -> dict[str, Any]:
    """Build a compact per-chat context window for follow-up planning.

    This is deterministic by design: no extra LLM call in the chat hot path.
    Older messages roll into `running_summary` when the configured budget is
    tight; the latest turns and prior evidence summary remain explicit.
    """
    prior_turn_state = prior_turn_state or {}
    prior_context = prior_turn_state.get("conversation_context") if isinstance(prior_turn_state, dict) else {}
    prior_context = prior_context if isinstance(prior_context, dict) else {}

    user_queries = _user_queries(messages)
    first_user_query = user_queries[0] if user_queries else ""
    topic = _meaningful_conversation_topic(conversation_topic)
    root_user_query = _normalize_text(prior_context.get("root_user_query")) or first_user_query or topic
    active_topic = topic or _normalize_text(prior_context.get("active_topic")) or root_user_query

    recent_messages = []
    for message in messages or []:
        role = message.get("role")
        if role not in {"user", "assistant"}:
            continue
        content = _normalize_text(message.get("content"))
        if not content:
            continue
        recent_messages.append({"role": role, "content": content})

    # Invariant 231 (S-D, D6/R4): the context holds only the projection's STRING; the view is compaction input.
    units_view, units_summary, excerpts = evidence_units_projection(prior_turn_state)
    evidence_summary = _normalize_text(excerpts or units_summary)
    if not excerpts:
        units_view = None
    anchor_text = " ".join(
        part
        for part in [
            active_topic,
            root_user_query,
            evidence_summary,
            _normalize_text(prior_context.get("running_summary")),
        ]
        if part
    )

    context = {
        "root_user_query": root_user_query,
        "active_topic": active_topic,
        "running_summary": _normalize_text(prior_context.get("running_summary")),
        "evidence_summary": evidence_summary,
        "recent_messages": recent_messages,
        "active_terms": sorted(_salient_query_terms(_query_terms(anchor_text)))[:32],
    }
    return _compact_conversation_context(context, max_tokens, units_view=units_view)


def _conversation_context_anchor(context: dict[str, Any] | None) -> str:
    if not isinstance(context, dict):
        return ""
    return _normalize_text(context.get("active_topic") or context.get("root_user_query"))


def _conversation_context_text(context: dict[str, Any] | None, prior_turn_state: dict[str, Any]) -> str:
    context = context if isinstance(context, dict) else {}
    _, _, excerpts = evidence_units_projection(prior_turn_state)  # S-D D7: the projection, not the raw excerpt
    return _normalize_text(
        " ".join(
            [
                _conversation_context_anchor(context),
                _normalize_text(context.get("running_summary")),
                _normalize_text(context.get("evidence_summary")),
                excerpts,
                _normalize_text(prior_turn_state.get("evidence_summary")),
                _summarize_units(list(prior_turn_state.get("selected_chunks") or [])),
            ]
        )
    )


def _context_anchored_continuation(
    *,
    latest_question: str,
    candidate_texts: list[str] | tuple[str, ...] | None = None,
    prior_turn_state: dict[str, Any],
    conversation_context: dict[str, Any] | None,
) -> bool:
    anchor = _conversation_context_anchor(conversation_context)
    if not anchor:
        return False
    prior_terms = {
        term
        for term in _salient_query_terms(_query_terms(_conversation_context_text(conversation_context, prior_turn_state)))
        if len(term) >= 4
    }
    for text in candidate_texts or (latest_question,):
        candidate_terms = {term for term in _salient_query_terms(_query_terms(text)) if len(term) >= 4}
        if not candidate_terms:
            continue
        overlap = candidate_terms & prior_terms
        if _query_has_trailing_backreference(latest_question):
            return bool(overlap)
        if not overlap:
            continue
        # Only override `fresh` when the latest substantive content is already
        # represented in the stored context. New content terms keep `fresh`, so
        # "acupuncture for nausea" after a carpal-tunnel turn does not get
        # rewritten back to carpal tunnel merely because acupuncture overlapped.
        if candidate_terms <= prior_terms:
            return True
    return False


def _contextualized_followup_query(latest_question: str, conversation_context: dict[str, Any] | None) -> str:
    anchor = _conversation_context_anchor(conversation_context)
    latest = _normalize_text(latest_question)
    if not anchor:
        return latest
    if _normalized_query_text(anchor) in _normalized_query_text(latest):
        return latest
    return f"{latest} {anchor}".strip()


def _term_overlap_ratio(left: set[str], right: set[str]) -> float:
    if not left or not right:
        return 0.0
    return len(left.intersection(right)) / max(1, min(len(left), len(right)))


def _fresh_override_query_variants(plan: FollowUpPlan, latest_question: str) -> list[set[str]]:
    variants = []
    seen = set()
    for candidate in (latest_question, plan.rewrite_query):
        normalized = _normalized_query_text(candidate)
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        terms = _query_terms(candidate)
        if len(terms) >= _FOLLOWUP_TOPIC_SHIFT_MIN_TERMS:
            variants.append(terms)
    return variants


def _rewrite_restores_missing_context(plan: FollowUpPlan, latest_question: str) -> bool:
    rewrite_query = _normalize_text(plan.rewrite_query)
    if not rewrite_query or _normalized_query_text(rewrite_query) == _normalized_query_text(latest_question):
        return False
    latest_salient = _salient_query_terms(_query_terms(latest_question))
    rewrite_salient = _salient_query_terms(_query_terms(rewrite_query))
    return bool(rewrite_salient - latest_salient)


def _fresh_plan_override_reason(
    *,
    plan: FollowUpPlan,
    messages: list[dict[str, Any]] | None,
    latest_question: str,
    prior_turn_state: dict[str, Any],
    conversation_topic: str = "",
    conversation_context: dict[str, Any] | None = None,
    candidate_texts: list[str] | tuple[str, ...] | None = None,
) -> str | None:
    latest_norm = _normalized_query_text(latest_question)
    if not latest_norm:
        return None

    previous_queries = _user_queries(messages)[:-1]
    if latest_norm in {_normalized_query_text(query) for query in previous_queries}:
        return "repeat_query"

    if plan.artifact_refs:
        return None
    # Headline-anchored continuation guard (2026-06-19): the conversation
    # headline (Conversation.name, set to the first user question) is the
    # persistent topic anchor. If the planner returned `fresh` but the latest
    # question has high lexical overlap with the headline, the question is
    # asking for more detail within the same topic, not switching topics.
    # Override to local_expand so retrieval stays anchored to the topic.
    # This is language-agnostic (token overlap, no wordlists) and is the
    # safety net for the planner-prompt default flip. If overlap is low,
    # the user really did switch topics → let fresh stand.
    if (
        _meaningful_conversation_topic(conversation_topic)
        and plan.mode == "fresh"
        and not plan.pin_prior
        and not plan.skip_retrieval
    ):
        headline_terms = _query_terms(_meaningful_conversation_topic(conversation_topic))
        query_terms_set = _query_terms(latest_question)
        if headline_terms and query_terms_set:
            overlap = _term_overlap_ratio(query_terms_set, headline_terms)
            if overlap > _FOLLOWUP_TOPIC_SHIFT_MAX_OVERLAP:
                return "headline_anchored_continuation"
    if (
        plan.mode == "fresh"
        and not plan.pin_prior
        and not plan.skip_retrieval
        and _context_anchored_continuation(
            latest_question=latest_question,
            candidate_texts=candidate_texts or (latest_question, plan.rewrite_query),
            prior_turn_state=prior_turn_state,
            conversation_context=conversation_context,
        )
    ):
        return "context_anchored_continuation"
    if plan.mode == "fresh" and not plan.pin_prior and not plan.skip_retrieval:
        return None
    if plan.mode in {"reuse", "local_expand", "label_resolve", "compare"} and _rewrite_restores_missing_context(plan, latest_question):
        return None
    # Anaphoric continuation: a follow-up that ends in a deictic back-reference
    # ("...regarding this?", "...more about that") depends on the prior turn by
    # construction. The lexical overlap test below would misread it as a topic
    # shift whenever the new aspect is generic or mistyped (a one-char typo like
    # "accupuncture" shares no token with the prior evidence). Keep the anchor.
    if (
        plan.mode in {"reuse", "local_expand", "label_resolve", "compare"}
        and (prior_turn_state.get("selected_chunks") or prior_turn_state.get("evidence_ledger") or prior_turn_state.get("selected_doc_ids"))
        and _query_has_trailing_backreference(latest_question)
    ):
        return None
    if (
        plan.mode in {"reuse", "local_expand", "label_resolve", "compare"}
        and (prior_turn_state.get("selected_chunks") or prior_turn_state.get("evidence_ledger") or prior_turn_state.get("selected_doc_ids"))
        and not _short_query_introduces_new_topic(
            messages=messages,
            latest_question=latest_question,
            prior_turn_state=prior_turn_state,
        )
        and len(_salient_query_terms(_query_terms(latest_question))) <= 2
    ):
        return None

    query_variants = _fresh_override_query_variants(plan, latest_question)
    if not query_variants:
        return None

    previous_query = previous_queries[-1] if previous_queries else ""
    previous_terms = _query_terms(previous_query)
    if len(previous_terms) < _FOLLOWUP_TOPIC_SHIFT_MIN_TERMS:
        return None
    assistant_messages = _assistant_messages(messages)
    previous_assistant = assistant_messages[-1] if assistant_messages else ""
    assistant_terms = _query_terms(previous_assistant)

    evidence_summary = _prior_summary(prior_turn_state)  # S-D D7: summary over units
    evidence_terms = _query_terms(evidence_summary)

    query_overlap = max(_term_overlap_ratio(terms, previous_terms) for terms in query_variants)
    evidence_overlap = max(_term_overlap_ratio(terms, evidence_terms) for terms in query_variants)
    assistant_overlap = max(_term_overlap_ratio(terms, assistant_terms) for terms in query_variants) if assistant_terms else 0.0
    if (
        query_overlap <= _FOLLOWUP_TOPIC_SHIFT_MAX_OVERLAP
        and assistant_overlap <= _FOLLOWUP_TOPIC_SHIFT_MAX_OVERLAP
        and evidence_overlap <= _FOLLOWUP_TOPIC_SHIFT_MAX_OVERLAP
    ):
        return "topic_shift_low_overlap"
    return None


# Phrases that explicitly introduce a new entity into a short follow-up. They
# distinguish "what about gout?" / "and osteoporosis?" (topic shifts) from
# "any others as well?" / "more please" (existential continuations) — both
# look short to the sparse-token gate, but only the former should reopen
# retrieval instead of inheriting the prior turn's evidence.
_TOPIC_INTRODUCER_PATTERNS = (
    re.compile(r"\bwhat\s+about\b", re.IGNORECASE),
    re.compile(r"\bhow\s+about\b", re.IGNORECASE),
    re.compile(r"\bwhat\s+if\b", re.IGNORECASE),
    re.compile(r"^and\s+\w", re.IGNORECASE),
    re.compile(r"\bregarding\b", re.IGNORECASE),
    re.compile(r"\bconcerning\b", re.IGNORECASE),
)

# A trailing deictic back-reference ("...regarding this?", "...more about that")
# is anaphoric: the demonstrative has no co-referent inside the query, so it can
# only resolve against the prior turn. Such a follow-up is a continuation by
# construction. This matches a closed grammatical class (demonstratives), not a
# domain wordlist — it carries no topical assumptions. It exists to suppress the
# lexical topic-shift override, which would otherwise read a generic or mistyped
# new aspect ("more on accupuncture regarding this") as a fresh topic and drop
# the very prior anchor the back-reference depends on.
#
# Bare object pronouns ("it"/"them") are deliberately excluded: they are the
# weakest anaphoric signal and most often bind to an entity introduced in the
# SAME turn ("switching to gout, what treatments help it?"), where the user did
# pivot and the override should still fire. Demonstratives carry a stronger
# discourse-deictic load and still cover the existential-continuation case.
_TRAILING_BACKREFERENCE_RE = re.compile(
    r"\b(?:this|that|these|those|the\s+same|the\s+former|the\s+latter)\b"
    r"\s*[?.!,;:]*\s*$",
    re.IGNORECASE,
)


def _query_has_trailing_backreference(text: str) -> bool:
    return bool(_TRAILING_BACKREFERENCE_RE.search((text or "").strip()))


def _short_query_introduces_new_topic(
    *,
    messages: list[dict[str, Any]] | None,
    latest_question: str,
    prior_turn_state: dict[str, Any],
) -> bool:
    text = (latest_question or "").strip()
    if not any(pattern.search(text) for pattern in _TOPIC_INTRODUCER_PATTERNS):
        return False

    salient_latest = _salient_query_terms(_query_terms(latest_question))
    if not salient_latest:
        return False

    previous_queries = _user_queries(messages)[:-1]
    prior_terms: set[str] = set()
    for query in previous_queries:
        prior_terms |= _query_terms(query)
    prior_terms |= _query_terms(_prior_summary(prior_turn_state))  # S-D D7: summary over units
    return bool(salient_latest - prior_terms)


def _apply_fresh_turn_override(
    plan: FollowUpPlan,
    *,
    messages: list[dict[str, Any]] | None,
    latest_question: str,
    prior_turn_state: dict[str, Any],
    conversation_topic: str = "",
    conversation_context: dict[str, Any] | None = None,
    candidate_texts: list[str] | tuple[str, ...] | None = None,
) -> FollowUpPlan:
    override_reason = _fresh_plan_override_reason(
        plan=plan,
        messages=messages,
        latest_question=latest_question,
        prior_turn_state=prior_turn_state,
        conversation_topic=conversation_topic,
        conversation_context=conversation_context or plan.conversation_context,
        candidate_texts=candidate_texts,
    )
    if not override_reason:
        return plan
    if override_reason in {"headline_anchored_continuation", "context_anchored_continuation"}:
        # Override fresh → local_expand, anchoring the rewrite query to the
        # conversation topic/context so retrieval stays within the topic.
        # local_expand always sets skip_retrieval=False (fresh retrieval runs),
        # so this never starves the KB of new evidence.
        anchored_query = (
            f"{latest_question} {_meaningful_conversation_topic(conversation_topic)}".strip()
            if override_reason == "headline_anchored_continuation"
            else _contextualized_followup_query(latest_question, conversation_context or plan.conversation_context)
        )
        return _enrich_plan(
            mode="local_expand",
            rewrite_query=anchored_query,
            skip_retrieval=False,
            artifact_refs=tuple(),
            need_multimodal=False,
            reason=f"{plan.reason}|override:{override_reason}" if plan.reason else f"override:{override_reason}",
            prior_turn_state=prior_turn_state,
            fallback_intent="continuation",
            conversation_context=conversation_context or plan.conversation_context,
        )
    return _enrich_plan(
        mode="fresh",
        rewrite_query=latest_question,
        skip_retrieval=False,
        artifact_refs=tuple(),
        need_multimodal=False,
        reason=f"{plan.reason}|override:{override_reason}" if plan.reason else f"override:{override_reason}",
        prior_turn_state=prior_turn_state,
        fallback_intent="topic_shift",
        conversation_context=conversation_context or plan.conversation_context,
    )


def _enrich_plan(
    *,
    mode: str,
    rewrite_query: str,
    skip_retrieval: bool,
    artifact_refs: tuple[ArtifactRef, ...],
    need_multimodal: bool,
    reason: str,
    prior_turn_state: dict[str, Any],
    fallback_intent: str,
    prior_entity_ref: PriorEntityRef | None = None,
    conversation_context: dict[str, Any] | None = None,
    topic_continuation: str = "",
    topic_anchor: str = "",
    referenced_prior_evidence: tuple[str, ...] | list[str] | None = None,
) -> FollowUpPlan:
    mode = mode if mode in FOLLOW_UP_PLAN_MODES else "fresh"
    rewrite_query = _normalize_text(rewrite_query) or _normalize_text(prior_turn_state.get("user_query"))
    selected_chunks = list(prior_turn_state.get("selected_chunks") or [])
    selected_doc_ids = _dedupe_strings(prior_turn_state.get("selected_doc_ids"))
    selected_chunk_ids = _dedupe_strings(prior_turn_state.get("selected_chunk_ids"))
    selected_image_ids = _dedupe_strings(prior_turn_state.get("selected_image_ids"))
    resolved_chunks = _resolve_artifact_ref_chunks(artifact_refs, selected_chunks)

    if mode == "reuse" and not selected_chunks:
        mode = "local_expand" if selected_doc_ids else "fresh"
        skip_retrieval = False
    if mode == "label_resolve" and not selected_chunks and not selected_doc_ids:
        mode = "fresh"

    pin_prior = mode in {"reuse", "local_expand", "label_resolve"}
    carry_prior_to_prompt = mode in {"local_expand", "compare"}
    hard_doc_ids: list[str] = []
    soft_doc_ids: list[str] = []
    must_include_chunk_ids: list[str] = []
    must_include_image_ids: list[str] = []

    if mode == "reuse":
        must_include_chunk_ids = selected_chunk_ids
        must_include_image_ids = selected_image_ids
    if mode == "local_expand":
        # Soft-pin prior evidence at the chunk/image level (not the document
        # level) so a follow-up like "any others?" stays anchored to the
        # specific snippets that produced the prior answer, while leaving the
        # rest of the corpus open for new chunks. Never set hard_doc_ids from
        # selected_doc_ids — that pulls whole documents back through the chat.
        must_include_chunk_ids = selected_chunk_ids
        must_include_image_ids = selected_image_ids
    if mode == "label_resolve":
        # Pin only the resolved chunks (and their images). When nothing
        # resolved, fall back to the prior chunk/image IDs — never to whole
        # documents.
        hard_doc_ids = _dedupe_strings([_chunk_doc_id(chunk) for chunk in resolved_chunks])
        must_include_chunk_ids = (
            _dedupe_strings([_chunk_id(chunk) for chunk in resolved_chunks]) or selected_chunk_ids
        )
        must_include_image_ids = (
            _dedupe_strings([image_id for chunk in resolved_chunks for image_id in _chunk_image_ids(chunk)])
            or selected_image_ids
        )
    if mode != "reuse":
        skip_retrieval = False

    need_multimodal = bool(need_multimodal or must_include_image_ids or (mode == "reuse" and selected_image_ids))

    return FollowUpPlan(
        mode=mode,
        rewrite_query=rewrite_query,
        skip_retrieval=bool(skip_retrieval),
        pin_prior=pin_prior,
        carry_prior_to_prompt=carry_prior_to_prompt,
        hard_doc_ids=tuple(_dedupe_strings(hard_doc_ids)),
        soft_doc_ids=tuple(_dedupe_strings(soft_doc_ids)),
        must_include_chunk_ids=tuple(_dedupe_strings(must_include_chunk_ids)),
        must_include_image_ids=tuple(_dedupe_strings(must_include_image_ids)),
        artifact_refs=artifact_refs,
        need_multimodal=need_multimodal,
        reason=_normalize_text(reason) or mode,
        fallback_intent=fallback_intent,
        prior_entity_ref=prior_entity_ref,
        conversation_context=deepcopy(conversation_context or {}),
        topic_continuation=_normalize_text(topic_continuation),
        topic_anchor=_normalize_text(topic_anchor),
        referenced_prior_evidence=tuple(_dedupe_strings(referenced_prior_evidence or ())),
    )


def _validated_planner_result(
    raw_plan: dict[str, Any] | None,
    *,
    latest_question: str,
    prior_turn_state: dict[str, Any],
    refine_multiturn: bool,
    conversation_context: dict[str, Any] | None = None,
) -> FollowUpPlan | None:
    if not isinstance(raw_plan, dict):
        return None
    mode = _normalize_text(raw_plan.get("mode")).lower()
    if mode not in FOLLOW_UP_PLAN_MODES:
        return None
    rewrite_query = _normalize_text(raw_plan.get("rewrite_query")) or latest_question
    return _enrich_plan(
        mode=mode,
        rewrite_query=rewrite_query,
        skip_retrieval=bool(raw_plan.get("skip_retrieval")),
        artifact_refs=_normalize_artifact_refs(raw_plan.get("artifact_refs")),
        need_multimodal=bool(raw_plan.get("need_multimodal")),
        reason=_normalize_text(raw_plan.get("reason")) or "planner",
        prior_turn_state=prior_turn_state,
        fallback_intent="planner",
        prior_entity_ref=_normalize_prior_entity_ref(raw_plan.get("prior_entity_ref")),
        conversation_context=conversation_context,
        topic_continuation=_normalize_text(raw_plan.get("topic_continuation")),
        topic_anchor=_normalize_text(raw_plan.get("topic_anchor")),
        referenced_prior_evidence=raw_plan.get("referenced_prior_evidence") or (),
    )


def follow_up_retrieval_questions(
    raw_questions: list[str],
    plan: FollowUpPlan,
    *,
    latest_query: str = "",
) -> list[str]:
    """Return the query list that should drive KB retrieval for this turn.

    Multi-turn retrieval uses the structured planner/tool-call query as the
    authoritative standalone search query. The raw latest user wording is still
    retained in turn state and answer prompts, but it must not be the main
    vector query for follow-ups.
    """
    if not raw_questions:
        return []
    latest = _normalize_text(latest_query) or _normalize_text(raw_questions[-1])
    if len(raw_questions) <= 1:
        return [latest]
    return [_normalize_text(plan.rewrite_query) or latest]


def _rewrite_dropped_latest_tokens(latest: str, rewrite: str) -> set[str]:
    """Return salient content tokens present in ``latest`` but missing from ``rewrite``.

    Safety net for the standalone rewriter: when the model strips substantive
    constraints from the user's actual question, retrieval routes to the
    wrong evidence. Empty result means the rewrite is acceptable; non-empty
    means the caller should fall back to the latest question.

    Salience filtering (via ``_salient_query_terms``) drops interrogatives,
    determiners, and generic extraction verbs so common phrasing words don't
    trigger spurious fallbacks. The minimum-token floor protects vague
    follow-ups like "anything else?" from being pinned to their own wording
    when the rewriter legitimately needs to expand them.
    """
    latest_salient = {
        t for t in _salient_query_terms(_query_terms(latest))
        if len(t) >= _REWRITE_GUARD_TOKEN_MIN_LEN
    }
    if len(latest_salient) < _REWRITE_GUARD_MIN_LATEST_TOKENS:
        return set()
    rewrite_terms = _query_terms(rewrite)
    return latest_salient - rewrite_terms


def _rewrite_anchor_gain(latest: str, rewrite: str, messages: list[dict]) -> set[str]:
    """Salient terms the rewrite pulled in from PRIOR user turns (the topical
    anchor) that the latest turn itself did not contain.

    R7 (2026-07-03): the dropped-token guard alone vetoed a correct anchored
    rewrite over a discourse particle (baseline-mt-r7 tcm-mt-001: rewrite
    "What physical exercises can be used to treat carpal tunnel syndrome?"
    reverted because "well" from "as well?" was dropped). Anchor gain is the
    counter-signal: both sides are salient-token counts, so the caller can
    apply one continuous net-information rule — accept when strictly more
    anchor is gained than latest content is lost — without classifying any
    individual word.
    """
    prior_user_terms: set[str] = set()
    for msg in messages[:-1] if messages else []:
        if msg.get("role") == "user":
            prior_user_terms |= _salient_query_terms(_query_terms(str(msg.get("content") or "")))
    if not prior_user_terms:
        return set()
    rewrite_terms = _query_terms(rewrite)
    latest_terms = _query_terms(latest)
    return {
        t for t in (rewrite_terms & prior_user_terms) - latest_terms
        if len(t) >= _REWRITE_GUARD_TOKEN_MIN_LEN
    }


async def _compute_standalone_rewrite(
    *,
    tenant_id,
    llm_id,
    messages: list[dict],
    chat_mdl,
    latest_question: str,
    refine_multiturn: bool,
) -> str:
    """Always rewrite multi-turn follow-ups to standalone form before retrieval.

    Resolves pronouns and preserves narrow constraints from prior turns
    (per ``rag/prompts/retrieval_query_rewrite.md``). On failure or when
    ``refine_multiturn`` is disabled, returns ``latest_question`` unchanged.
    Falls back to the latest question when the rewrite drops content tokens
    that were present in it — a known model failure where the rewriter
    over-compresses (e.g. "so X can be used to treat Y?" → "X").
    """
    if not refine_multiturn:
        return latest_question
    try:
        rewritten = await retrieval_query_rewrite(
            tenant_id=tenant_id,
            llm_id=llm_id,
            messages=messages,
            chat_mdl=chat_mdl,
        )
    except Exception:
        logging.exception("Standalone follow-up rewrite failed; using latest question")
        return latest_question
    rewritten = _normalize_text(rewritten)
    if not rewritten:
        return latest_question
    dropped = _rewrite_dropped_latest_tokens(latest_question, rewritten)
    if dropped:
        anchor_gain = _rewrite_anchor_gain(latest_question, rewritten, messages)
        if len(anchor_gain) > len(dropped):
            logging.info(
                "Standalone rewrite dropped tokens %s but gained prior-turn anchor %s; keeping rewrite=%r",
                sorted(dropped),
                sorted(anchor_gain),
                rewritten,
            )
        else:
            logging.info(
                "Standalone rewrite dropped latest-turn tokens %s (anchor gain %s); reverting to latest question. rewrite=%r",
                sorted(dropped),
                sorted(anchor_gain),
                rewritten,
            )
            return latest_question
    if rewritten != latest_question:
        logging.info("Standalone rewrite: %r -> %r", latest_question, rewritten)
    return rewritten


def _query_distinct_token_count(text: str) -> int | None:
    """Return the count of distinct content tokens in ``text``.

    Uses the BM25-style sparse vector's index set, which equals the number of
    unique hashed tokens emitted by rag_tokenizer. Language-agnostic: works
    for both Latin-script and CJK queries through the same tokenizer.
    Returns None when the sparse model is unavailable (non-Qdrant engine).
    """
    model = get_sparse_embedding_model()
    if model is None:
        return None
    vector, _ = model.encode_queries(text)
    return len(vector.indices)


async def build_follow_up_plan(
    *,
    tenant_id=None,
    llm_id=None,
    messages=None,
    prior_reference=None,
    latest_question: str = "",
    refine_multiturn: bool = True,
    chat_mdl=None,
    conversation_topic: str = "",
    conversation_memory_context_size: int = _CONVERSATION_CONTEXT_DEFAULT_TOKENS,
) -> FollowUpPlan:
    messages = messages or []
    latest_question = _normalize_text(latest_question) or next(
        (m.get("content", "") for m in reversed(messages) if m.get("role") == "user"),
        "",
    )
    prior_turn_state = load_prior_turn_state(prior_reference)
    conversation_context = build_conversation_context(
        messages=messages,
        prior_turn_state=prior_turn_state,
        conversation_topic=conversation_topic,
        max_tokens=conversation_memory_context_size,
    )
    if len([m for m in messages if m.get("role") == "user"]) < 2:
        return _enrich_plan(
            mode="fresh",
            rewrite_query=latest_question,
            skip_retrieval=False,
            artifact_refs=tuple(),
            need_multimodal=False,
            reason="single_turn",
            prior_turn_state=prior_turn_state,
            fallback_intent="topic_shift",
            conversation_context=conversation_context,
        )

    direct_artifact_refs = artifact_refs_from_text(latest_question)
    prior_ledger = EvidenceLedger.from_turn_state(prior_turn_state)
    if direct_artifact_refs and prior_ledger.resolve_artifact_refs(direct_artifact_refs):
        return _enrich_plan(
            mode="label_resolve",
            rewrite_query=latest_question,
            skip_retrieval=False,
            artifact_refs=direct_artifact_refs,
            need_multimodal=True,
            reason="deterministic_prior_artifact_ref",
            prior_turn_state=prior_turn_state,
            fallback_intent="label_reference",
            conversation_context=conversation_context,
        )

    planner_available = refine_multiturn and (chat_mdl is not None or (tenant_id is not None and llm_id is not None))
    if planner_available:
        try:
            planned = await plan_follow_up_turn(
                tenant_id=tenant_id,
                llm_id=llm_id,
                messages=messages,
                prior_turn_state=_planner_prior_turn_summary(prior_turn_state),
                conversation_context=conversation_context,
                chat_mdl=chat_mdl,
                conversation_topic=conversation_topic,
            )
            validated = _validated_planner_result(
                planned,
                latest_question=latest_question,
                prior_turn_state=prior_turn_state,
                refine_multiturn=refine_multiturn,
                conversation_context=conversation_context,
            )
            if validated:
                # The structured planner is the agentic search-tool decision. Its
                # `rewrite_query` is therefore authoritative for retrieval whenever
                # the schema-validated plan is usable. The older standalone rewriter
                # sees only user turns, so it cannot resolve entities introduced by
                # prior answer/evidence (for example "the herbal decoction used").
                logging.info(
                    "Follow-up planner selected mode=%s query=%r topic_continuation=%r topic_anchor=%r reason=%s",
                    validated.mode,
                    validated.rewrite_query,
                    validated.topic_continuation,
                    validated.topic_anchor,
                    validated.reason,
                )
                if _fresh_plan_override_reason(
                    plan=validated,
                    messages=messages,
                    latest_question=latest_question,
                    prior_turn_state=prior_turn_state,
                    conversation_topic=conversation_topic,
                    conversation_context=conversation_context,
                    candidate_texts=(latest_question, validated.rewrite_query),
                ) == "repeat_query":
                    return _apply_fresh_turn_override(
                        validated,
                        messages=messages,
                        latest_question=latest_question,
                        prior_turn_state=prior_turn_state,
                        conversation_topic=conversation_topic,
                        conversation_context=conversation_context,
                        candidate_texts=(latest_question, validated.rewrite_query),
                    )
                return validated
        except Exception:
            logging.exception("Follow-up planner fallback triggered")

    standalone_query = await _compute_standalone_rewrite(
        tenant_id=tenant_id,
        llm_id=llm_id,
        messages=messages,
        chat_mdl=chat_mdl,
        latest_question=latest_question,
        refine_multiturn=refine_multiturn,
    )

    if planner_available:
        intent = await classify_follow_up_intent(
            tenant_id=tenant_id,
            llm_id=llm_id,
            messages=messages,
            chat_mdl=chat_mdl,
        )
    else:
        intent = "topic_shift"
    policy = follow_up_policy(intent)

    # Sparse-norm continuation gate — AFTER the classifier, guarding only
    # fresh-bound intents (2026-07-17, operator decision). A terse follow-up
    # with prior evidence that the classifier misroutes to topic_shift/fresh
    # is caught here and expanded around the prior anchor instead. Intents
    # that deliberately point AT the prior evidence are never overridden:
    # extraction (reuse + skip_retrieval answers from the exact prior chunks
    # — most extraction follow-ups ARE terse, so a gate-first order made
    # extraction unreachable whenever the sparse model was available) and
    # label_reference (label_resolve). local_expand is the gate's own target.
    distinct_tokens = _query_distinct_token_count(latest_question)
    if (
        _mode_from_intent(intent) == "fresh"
        and distinct_tokens is not None
        and distinct_tokens < _FOLLOWUP_SPARSE_CONTINUATION_MIN_TOKENS
        and (prior_turn_state.get("selected_doc_ids") or prior_turn_state.get("selected_chunks"))
        and not _short_query_introduces_new_topic(
            messages=messages,
            latest_question=latest_question,
            prior_turn_state=prior_turn_state,
        )
    ):
        logging.info(
            "Sparse-norm follow-up gate fallback: routing to local_expand (distinct_tokens=%d < %d, intent=%s)",
            distinct_tokens,
            _FOLLOWUP_SPARSE_CONTINUATION_MIN_TOKENS,
            intent,
        )
        return _enrich_plan(
            mode="local_expand",
            rewrite_query=standalone_query,
            skip_retrieval=False,
            artifact_refs=tuple(),
            need_multimodal=False,
            reason=f"sparse_continuation:tokens={distinct_tokens}",
            prior_turn_state=prior_turn_state,
            fallback_intent="continuation",
            conversation_context=conversation_context,
        )
    fallback_plan = _enrich_plan(
        mode=_mode_from_intent(intent),
        rewrite_query=standalone_query,
        skip_retrieval=policy.allow_skip_retrieval,
        artifact_refs=tuple(),
        need_multimodal=False,
        reason=f"fallback:{intent}",
        prior_turn_state=prior_turn_state,
        fallback_intent=intent,
        conversation_context=conversation_context,
    )
    return _apply_fresh_turn_override(
        fallback_plan,
        messages=messages,
        latest_question=latest_question,
        prior_turn_state=prior_turn_state,
        conversation_topic=conversation_topic,
        conversation_context=conversation_context,
    )


def resolve_plan_prior_chunks(
    plan: FollowUpPlan,
    prior_turn_state: dict[str, Any],
    *,
    max_chunks: int = _MAX_CARRIED_PRIOR_CHUNKS,
) -> list[dict]:
    ledger = EvidenceLedger.from_turn_state(prior_turn_state)
    selected_chunks = list(prior_turn_state.get("selected_chunks") or [])
    _, member_of = membership_map(selected_chunks)
    stored_by_id: dict[str, dict] = {}
    for chunk in selected_chunks:
        chunk_id = _chunk_id(chunk)
        if chunk_id:
            stored_by_id.setdefault(chunk_id, chunk)

    def _hydrate(records) -> list[dict]:
        # R7 leg 2 (2026-07-03): prefer the STORED chunk (full docnm/page/image
        # metadata) over the ledger reconstruction — reconstructions carry
        # empty doc names/pages and degrade citations on redo turns (live
        # session 7549a2cc, audit entry).
        return [stored_by_id.get(record.chunk_id) or record.to_chunk() for record in records]

    def _finalize(matched: list[dict]) -> list[dict]:
        # R7 leg 2: a reuse turn re-presents the prior ANSWER — an artifact ref
        # ("the table") describes its form, not an evidence subset. Union the
        # match with the prior turn's cited evidence and lift the carry cap to
        # the full prior selection; the fixed 4-chunk cap starved a live redo
        # turn (27 persisted → 4 carried, citations 9→3). Downstream token
        # budgeting (evidence allocation) governs the actual prompt size.
        cap = max_chunks
        if plan.mode == "reuse":
            matched = list(matched)
            seen = {cid for chunk in matched if (cid := _chunk_id(chunk))}
            for idx in prior_turn_state.get("cited_indices") or []:
                if isinstance(idx, int) and 0 <= idx < len(selected_chunks):
                    chunk = selected_chunks[idx]
                    chunk_id = _chunk_id(chunk)
                    if not chunk_id or chunk_id not in seen:
                        matched.append(chunk)
                        if chunk_id:
                            seen.add(chunk_id)
            cap = max(max_chunks, _unit_count(matched, member_of))
        # Invariant 231 (S-D, D1): the cap counts units, never cutting one (a superset of the first `cap` chunks);
        # every copy is marked prior (O-s: values kept, unit readers treat it as unscored; O-w: the merge's
        # discriminator), overwriting a persisted mark.
        return [{**deepcopy(chunk), "score_provenance": "prior"}
                for chunk in _admit_by_units(matched, member_of, cap)]

    if plan.artifact_refs and ledger.records:
        matched_records = ledger.resolve_artifact_refs(plan.artifact_refs)
        if matched_records:
            return _finalize(_hydrate(matched_records))
    if plan.prior_entity_ref and ledger.records:
        matched_records = ledger.resolve_prior_entity_ref(plan.prior_entity_ref)
        if matched_records:
            return _finalize(_hydrate(matched_records))

    if not selected_chunks:
        return []

    matched = _resolve_artifact_ref_chunks(plan.artifact_refs, selected_chunks)
    if not matched and (plan.must_include_chunk_ids or plan.must_include_image_ids):
        matched = []
        required_chunk_ids = set(plan.must_include_chunk_ids)
        required_image_ids = set(plan.must_include_image_ids)
        for chunk in selected_chunks:
            chunk_id = _chunk_id(chunk)
            image_ids = set(_chunk_image_ids(chunk))
            if (chunk_id and chunk_id in required_chunk_ids) or image_ids.intersection(required_image_ids):
                matched.append(chunk)
    if not matched and plan.mode in {"reuse", "local_expand", "label_resolve", "compare"}:
        matched = selected_chunks

    return _finalize(matched)


def _tag_prior_prompt_chunks(prior_chunks: list[dict], *, pinned: bool) -> None:
    """Mark priors before merge. `_merge_chunk_lists_local` deepcopies, so a
    post-merge identity check never sees the original dicts."""
    for chunk in prior_chunks:
        if not isinstance(chunk, dict):
            continue
        if pinned:
            chunk["_pinned"] = True
        else:
            chunk["_carried"] = True


def _prior_evidence_chunks(plan: FollowUpPlan, prior_turn_state: dict[str, Any], *, max_chunks: int) -> list[dict]:
    """Prior-turn chunks that may re-enter the prompt. Invariant 160: a saved navigation (TOC/index)
    chunk — e.g. from a turn before the navigation backfill — never re-enters as evidence (logged)."""
    prior_chunks = [
        dict(chunk) for chunk in resolve_plan_prior_chunks(plan, prior_turn_state, max_chunks=max_chunks)
        if isinstance(chunk, dict)
    ]
    kept = [chunk for chunk in prior_chunks if not is_navigation_chunk(chunk)]
    if len(kept) != len(prior_chunks):
        logging.info("Follow-up reuse: skipped %d navigation chunk(s) from the prior turn", len(prior_chunks) - len(kept))
    return kept


def carry_forward_prior_chunks(
    chunks: list[dict],
    plan: FollowUpPlan,
    prior_turn_state: dict[str, Any],
    *,
    max_chunks: int = _MAX_CARRIED_PRIOR_CHUNKS,
) -> list[dict]:
    prior_chunks = _prior_evidence_chunks(plan, prior_turn_state, max_chunks=max_chunks)
    if not prior_chunks:
        return list(chunks)
    if plan.carry_prior_to_prompt:
        _tag_prior_prompt_chunks(prior_chunks, pinned=False)
        return _merge_chunk_lists_local(list(chunks), prior_chunks)
    _tag_prior_prompt_chunks(prior_chunks, pinned=True)
    return _merge_chunk_lists_local(prior_chunks, list(chunks))


def enforce_follow_up_prompt_candidates(
    prompt_candidates: list[dict],
    plan: FollowUpPlan,
    prior_turn_state: dict[str, Any],
    *,
    max_chunks: int,
) -> list[dict]:
    prior_chunks = _prior_evidence_chunks(plan, prior_turn_state, max_chunks=max_chunks)
    if not prior_chunks:
        return list(prompt_candidates)
    # Invariant 231 (S-D, D3): admission counts units (the prior turn's membership map), keeping today's chunk
    # prefix as well (sol F3: id-less priors that collapse in the merge still count in today's limit).
    _, member_of = membership_map(list(prior_turn_state.get("selected_chunks") or []))
    prior_units_n = _unit_count(prior_chunks, member_of)
    if plan.carry_prior_to_prompt:
        _tag_prior_prompt_chunks(prior_chunks, pinned=False)
        merged = _merge_chunk_lists_local(list(prompt_candidates), prior_chunks)
        return _admit_by_units(merged, member_of, max_chunks + min(prior_units_n, 2),
                               prefix=max_chunks + min(len(prior_chunks), 2))
    _tag_prior_prompt_chunks(prior_chunks, pinned=True)
    merged = _merge_chunk_lists_local(prior_chunks, list(prompt_candidates))
    return _admit_by_units(merged, member_of, max(max_chunks, prior_units_n),
                           prefix=max(max_chunks, len(prior_chunks)))


def build_kbinfos_from_prior_state(
    prior_turn_state: dict[str, Any],
    prior_reference: dict | None = None,
    *,
    selected_chunks: list[dict] | None = None,
) -> dict[str, Any]:
    selected_chunks = selected_chunks or list(prior_turn_state.get("selected_chunks") or [])
    doc_aggs = deepcopy(prior_turn_state.get("selected_doc_aggs") or [])
    if not doc_aggs and isinstance(prior_reference, dict):
        doc_aggs = deepcopy(prior_reference.get("doc_aggs") or [])
    selected_chunks = [deepcopy(chunk) for chunk in selected_chunks if isinstance(chunk, dict)]
    return {
        "total": len(selected_chunks),
        "chunks": selected_chunks,
        "doc_aggs": doc_aggs,
    }


def build_turn_state(
    *,
    plan: FollowUpPlan,
    user_query: str,
    retrieval_query: str,
    selection_mode: str,
    selected_chunks: list[dict],
    selected_doc_aggs: list[dict],
    prompt_image_ids: list[str] | None = None,
    prompt_image_specs: list[dict] | None = None,
    used_excerpts: str = "",
    evidence_ledger: EvidenceLedger | list[dict] | None = None,
    cited_indices: list[int] | set[int] | tuple[int, ...] | None = None,
    trace: dict[str, Any] | None = None,
    conversation_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    selected_chunks = [deepcopy(chunk) for chunk in selected_chunks if isinstance(chunk, dict)]
    prompt_image_specs = [deepcopy(spec) for spec in (prompt_image_specs or []) if isinstance(spec, dict)]
    prompt_spec_image_ids = [spec.get("image_id") for spec in prompt_image_specs]
    prompt_image_ids = _dedupe_strings(list(prompt_image_ids or []) + prompt_spec_image_ids)
    selected_chunk_ids = _dedupe_strings([_chunk_id(chunk) for chunk in selected_chunks])
    selected_doc_ids = _dedupe_strings([_chunk_doc_id(chunk) for chunk in selected_chunks])
    selected_image_ids = _dedupe_strings(
        [image_id for chunk in selected_chunks for image_id in _chunk_image_ids(chunk)] + prompt_image_ids
    )
    selected_region_ids = _dedupe_strings(
        [_chunk_id(chunk) for chunk in selected_chunks if _normalize_text(chunk.get("vision_scope")) == "region"]
    )
    selected_page_keys = _dedupe_strings([_chunk_page_key(chunk) for chunk in selected_chunks])
    grounding = []
    for chunk in selected_chunks:
        bbox = chunk.get("grounded_bbox") or []
        if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
            continue
        grounding.append(
            {
                "image_id": _normalize_text(_chunk_image_id(chunk) or ""),
                "bbox": list(bbox),
            }
        )

    resolved_labels = []
    for ref in plan.artifact_refs:
        ledger_obj = evidence_ledger if isinstance(evidence_ledger, EvidenceLedger) else EvidenceLedger.from_dicts(evidence_ledger)
        matched_records = ledger_obj.resolve_artifact_refs((ref,)) if ledger_obj.records else []
        if matched_records:
            resolved_labels.append(_artifact_ref_to_dict(ref, matched_records[0].to_chunk()))
            continue
        matched = _resolve_artifact_ref_chunks((ref,), selected_chunks)
        resolved_labels.append(_artifact_ref_to_dict(ref, matched[0] if matched else None))

    ledger_obj = evidence_ledger if isinstance(evidence_ledger, EvidenceLedger) else EvidenceLedger.from_dicts(evidence_ledger)
    if not ledger_obj.records:
        ledger_obj = EvidenceLedger.from_prompt_chunks(selected_chunks)

    return {
        "mode": plan.mode,
        "selection_mode": _normalize_text(selection_mode) or "ranked",
        "user_query": _normalize_text(user_query),
        "retrieval_query": _normalize_text(retrieval_query),
        "selected_chunks": selected_chunks,
        "selected_doc_aggs": deepcopy(selected_doc_aggs or []),
        "selected_chunk_ids": selected_chunk_ids,
        "selected_doc_ids": selected_doc_ids,
        "selected_image_ids": selected_image_ids,
        "selected_region_ids": selected_region_ids,
        "selected_page_keys": selected_page_keys,
        "selected_labels": resolved_labels,
        "prior_entity_ref": (
            {"kind": plan.prior_entity_ref.kind, "description": plan.prior_entity_ref.description}
            if plan.prior_entity_ref
            else None
        ),
        "topic_continuation": plan.topic_continuation,
        "topic_anchor": plan.topic_anchor,
        "referenced_prior_evidence": list(plan.referenced_prior_evidence),
        "grounding": grounding,
        "prompt_image_specs": prompt_image_specs,
        "evidence_ledger": ledger_obj.to_dicts(),
        "cited_indices": sorted({int(i) for i in (cited_indices or []) if str(i).strip().isdigit()}),
        "trace": deepcopy(trace or {}),
        "retrieval_scope": {
            "hard_doc_ids": list(plan.hard_doc_ids),
            "soft_doc_ids": list(plan.soft_doc_ids),
        },
        "evidence_summary": _summarize_units(selected_chunks),
        # `used_excerpts` is "the evidence content this turn's answer actually
        # drew on" on EVERY answer path. The grounded path passes the refined
        # visual excerpts; when a turn answered from the text path (grounding
        # unavailable or not requested) persist the whole text of the units the
        # answer cited (invariant 231 S-D D8), or the selection's summary when
        # nothing was cited (O-v), so the next turn's planner still has a prior
        # anchor instead of classifying every follow-up as `fresh`.
        "used_excerpts": _normalize_text(used_excerpts) or _normalize_text(
            _units_projection(chunks=selected_chunks, cited_indices=cited_indices, used_excerpts="",
                              ledger=ledger_obj)[1]
            or _summarize_units(selected_chunks)),
        "reason": plan.reason,
        "conversation_context": deepcopy(conversation_context or plan.conversation_context or {}),
    }
