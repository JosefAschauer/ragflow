"""Claim-local citation attribution helpers.

This module owns deterministic citation alignment and artifact-label
preservation for grounded answers. Entailment-aware attribution is layered on
top in later tasks; the functions here are the cheap, fail-safe baseline.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import json

import json_repair
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from api.db.services.evidence_contract import canonical_artifact_label
from api.db.services.follow_up import EvidenceLedger, extract_artifact_labels
from common.text_utils import normalize_arabic_digits
from common.string_utils import strip_markup
from rag.prompts.generator import CITATION_ATTRIBUTION_PROMPT, PROMPT_JINJA_ENV, _split_evidence_units, prompt_payload_tokens


CITATION_MARKER_PATTERN = re.compile(r"\[(?:ID:)?([0-9\u0660-\u0669\u06F0-\u06F9]+)\]")
# A claim anchor may carry a single id (``{{CLAIM:c1}}``) or several combined
# ids (``{{CLAIM:c9,c10}}``) — the answer model routinely combines ids when one
# clause draws on more than one evidence piece, despite the prompt asking for a
# single id. The capture group accepts the comma-separated list.
# Arabic-Indic digit ranges mirror CITATION_MARKER_PATTERN so a multilingual
# model that numbers anchors with non-ASCII digits (``{{CLAIM:c١}}``) is still
# matched everywhere this pattern is consumed (detection, render, strip);
# otherwise such anchors slip the fallback guard and collapse citations.
_CLAIM_ID_CHARS = r"A-Za-z0-9٠-٩۰-۹_\-"
# Separator between combined ids. Accept the Arabic comma (U+060C) as well as the
# ASCII comma: a model emitting Arabic-Indic digits in an RTL context may also use
# Arabic punctuation (``{{CLAIM:c١،c٢}}``), and an ASCII-only split would mangle
# the whole id list into one unresolvable claim.
_CLAIM_ID_SEP = r"\s*[,،]\s*"
_CLAIM_ID_SEP_RE = re.compile(_CLAIM_ID_SEP)
CLAIM_ANCHOR_RE = re.compile(
    r"\{\{\s*CLAIM\s*:\s*([" + _CLAIM_ID_CHARS + r"]+(?:" + _CLAIM_ID_SEP + r"[" + _CLAIM_ID_CHARS + r"]+)*)\s*\}\}"
)
# Same anchor but also captures one optional leading space/tab (never a newline)
# as group(1); group(2) is the id list. Used to render/strip without leaving a
# "word  ." double space when an anchor is dropped.
_CLAIM_ANCHOR_STRIP_RE = re.compile(r"([ \t]?)" + CLAIM_ANCHOR_RE.pattern)


def _canonical_claim_id(raw: str) -> str:
    """Canonicalize a claim id to ASCII digits.

    The anchor matches Unicode-wide (Arabic-Indic digits), but anchor *keys* must
    be canonical so they agree across the round-trip: the id we send the
    attribution model, the key it returns (LLMs routinely echo ``c٣`` back as
    ``c3``), and the render-time lookup all collapse to the same ASCII form.
    """
    return normalize_arabic_digits(raw) or raw


def _split_claim_ids(raw: str) -> list[str]:
    """Split a claim-anchor capture (``"c9, c10"``) into canonical ids."""
    return [_canonical_claim_id(cid) for cid in _CLAIM_ID_SEP_RE.split((raw or "").strip()) if cid]
_CITATION_ALIGNMENT_TOKEN_RE = re.compile(r"(?u)\b[^\W_][\w\-']*\b")
_ARTIFACT_LABEL_INLINE_RE = re.compile(
    r"\b(?:fig(?:ure)?\.?|table|tab\.?|section|sec\.?|appendix|app\.?|equation|eqn?\.?)\s*"
    r"[A-Za-z]?\d+(?:[.\-]\d+)*(?:[A-Za-z])?\b",
    flags=re.IGNORECASE,
)
_CITATION_ATTRIBUTION_TIMEOUT_SECONDS = 30.0
# Invariant 231 (A1d): the attribution call's own output reserve; the request (system prompt with claims and
# evidence, plus the user message) must fit `max_tokens` minus this.
_ATTRIBUTION_OUTPUT_TOKENS = 512
_ATTRIBUTION_USER_MESSAGE = "Attribute claims."
_TABLE_SEPARATOR_ROW_RE = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?\s*$")
# A fenced-code-block delimiter (``` or ~~~, optionally with an info string). Lines between
# two such delimiters are code, not prose — they must not be segmented into claims, and a
# ``|``-delimited or ``---`` line inside a fence must NOT be mistaken for a table row/separator.
_CODE_FENCE_RE = re.compile(r"^(?:`{3,}|~{3,})")
_SENTENCE_SPAN_RE = re.compile(r"[^.!?\n]+[.!?]+|[^.!?\n]+$")
_MARKDOWN_HEADING_RE = re.compile(r"^\s{0,3}#{1,6}\s+")
_MARKDOWN_LIST_MARKER_RE = re.compile(r"^\s*(?:[-*+]\s+|\d+[.)]\s+)")


def _timeout_seconds(value: float | int | str | None, env_key: str, default: float) -> float | None:
    raw = value if value is not None else os.environ.get(env_key, default)
    try:
        timeout = float(raw)
    except (TypeError, ValueError):
        timeout = default
    return timeout if timeout > 0 else None


@dataclass(frozen=True)
class CitationRepair:
    claim: str
    from_index: int
    to_index: int
    current_score: int
    replacement_score: int


@dataclass(frozen=True)
class CitationAlignmentResult:
    answer: str
    cited_indices: set[int]
    repairs: tuple[CitationRepair, ...] = ()
    ambiguous_claims: tuple[str, ...] = ()


@dataclass(frozen=True)
class ClaimAttributionVerdict:
    claim_id: str
    status: str
    replacement_indices: tuple[int, ...]
    reason: str


@dataclass(frozen=True)
class EntailmentAttributionResult:
    answer: str
    cited_indices: set[int]
    verdicts: tuple[ClaimAttributionVerdict, ...]
    fallback_used: bool = False


def _citation_alignment_tokens(text: str) -> set[str]:
    # Evidence records may be HTML tables (deepdoc TSR keeps table structure as
    # markup). Tokenizing the tags made `table`/`td`/`div`/`colspan` compete as
    # terms, so a table record could never win the highest-overlap tie against a
    # prose record — i.e. the table was never attributed an [ID:N] and looked
    # "skipped" in the answer.
    text = strip_markup(text)
    text = CITATION_MARKER_PATTERN.sub(" ", text or "")
    text = _ARTIFACT_LABEL_INLINE_RE.sub(" ", text)
    tokens = set()
    for match in _CITATION_ALIGNMENT_TOKEN_RE.finditer(text.lower()):
        token = match.group(0).strip("-_ '")
        if not token:
            continue
        # Structural noise filter: very short non-numeric tokens are too
        # ambiguous for citation repair, but compact identifiers like P6 stay.
        if len(token) < 3 and not any(ch.isdigit() for ch in token):
            continue
        tokens.add(token)
    return tokens


def citation_indices_in_answer(answer: str) -> set[int]:
    indices = set()
    for match in CITATION_MARKER_PATTERN.finditer(normalize_arabic_digits(answer or "") or ""):
        try:
            indices.add(int(match.group(1)))
        except Exception:
            continue
    return indices


def citation_claim_window(answer: str, marker_start: int) -> str:
    boundaries = [
        answer.rfind(".", 0, marker_start),
        answer.rfind("?", 0, marker_start),
        answer.rfind("!", 0, marker_start),
        answer.rfind("\n", 0, marker_start),
    ]
    start = max(boundaries)
    return (answer[start + 1: marker_start] if start >= 0 else answer[:marker_start]).strip()


def _claim_has_text(text: str) -> bool:
    stripped = CITATION_MARKER_PATTERN.sub(" ", text or "")
    stripped = _CLAIM_ANCHOR_STRIP_RE.sub(" ", stripped)
    return bool(_citation_alignment_tokens(stripped))


def _nearest_non_empty_claim_window(answer: str, marker_start: int, marker_end: int | None = None) -> str:
    window = citation_claim_window(answer, marker_start)
    if _claim_has_text(window):
        return window

    before = (answer or "")[:marker_start].rstrip(" \t\r\n")
    for line in reversed(before.splitlines()):
        candidate = line.strip()
        if _claim_has_text(candidate):
            return candidate

    after = (answer or "")[marker_end if marker_end is not None else marker_start:]
    for line in after.splitlines():
        candidate = line.strip()
        if _claim_has_text(candidate):
            return candidate

    return window


def _record_alignment_tokens(record) -> set[str]:
    return _citation_alignment_tokens(
        " ".join(
            part
            for part in (
                record.identifier or "",
                " ".join(record.artifact_labels or ()),
                record.text or "",
            )
            if part
        )
    )


def _alignment_overlap_score(claim_tokens: set[str], record_tokens: set[str]) -> int:
    """Count claim tokens that match a record, including glued table cells.

    Deepdoc table HTML often drops spaces (``Blockednose``, ``Disperseswind``).
    Exact-set overlap then misses ``blocked``/``nose``/``wind`` and cannot
    move Magnoliae off the Xanthii table sitting immediately above it.
    """
    if not claim_tokens or not record_tokens:
        return 0
    score = 0
    for tok in claim_tokens:
        if tok in record_tokens:
            score += 1
            continue
        if len(tok) < 4:
            continue
        if any(tok in rec and len(rec) > len(tok) for rec in record_tokens):
            score += 1
    return score


def _artifact_label_pattern(label: str) -> re.Pattern[str]:
    escaped = re.escape(label).replace(r"\ ", r"\s+")
    return re.compile(escaped, flags=re.IGNORECASE)


def _labels_in_text(text: str) -> set[str]:
    return {canonical_artifact_label(label) for label in extract_artifact_labels(text or "")}


def _record_owns_label(record, label: str) -> bool:
    """A record owns a label it is: its ``EXPLICIT`` identifier, or a caption at the start or end of its text
    (``Appendix 4 …``, ``… Fig. 6.``). A label met only mid-body is a cross-reference, so the record does not own it.
    Invariant 234 (D3)."""
    canonical = canonical_artifact_label(label)
    if str(getattr(record, "identifier_state", "") or "").upper() == "EXPLICIT":
        if canonical in _labels_in_text(getattr(record, "identifier", "") or ""):
            return True
    squashed = re.sub(r"\s+", " ", strip_markup(getattr(record, "text", "") or "")).strip().lower()
    # Markdown heading and emphasis marks around a caption (`## Appendix 4`, `**Table 3**`) are not text.
    squashed = re.sub(r"^[#*_\s]+", "", squashed)
    label_squashed = re.sub(r"\s+", " ", label).strip().lower().rstrip(".")
    return bool(label_squashed) and (
        squashed.startswith(label_squashed) or re.sub(r"[\s.:;*_]+$", "", squashed).endswith(label_squashed)
    )


def _select_artifact_label_for_clause(record, labels: list[str], clause: str) -> str | None:
    if not labels:
        return None
    if len(labels) == 1:
        return labels[0] if _record_owns_label(record, labels[0]) else None

    claim_tokens = _citation_alignment_tokens(clause)
    if not claim_tokens:
        return None
    text = record.text or ""
    positions = []
    for label in labels:
        match = _artifact_label_pattern(label).search(text)
        if match:
            positions.append((match.start(), match.end(), label))
    if len(positions) != len(labels):
        return None
    positions.sort()

    scores = []
    for pos, (start, end, label) in enumerate(positions):
        next_start = positions[pos + 1][0] if pos + 1 < len(positions) else len(text)
        segment = text[start:next_start] if start < next_start else text[start:end]
        score = len(claim_tokens & _citation_alignment_tokens(segment))
        if score > 0:
            scores.append((score, label))
    if not scores:
        return None
    scores.sort(reverse=True)
    if len(scores) > 1 and scores[1][0] == scores[0][0]:
        return None
    return scores[0][1]


def _view_records(
    evidence_ledger: EvidenceLedger,
    claim_ids,
    claim_views: Mapping[str, EvidenceLedger],
) -> tuple:
    """The records a rendered marker's claims may search (RFC §4.5 step 4): the union of their views, in ledger
    order; a claim without a view (no verdict) searches the whole ledger."""
    if not claim_ids or any(claim_id not in claim_views for claim_id in claim_ids):
        return evidence_ledger.records
    held = {id(record) for claim_id in claim_ids for record in claim_views[claim_id].records}
    return tuple(record for record in evidence_ledger.records if id(record) in held)


def align_citations_to_claims(
    answer: str,
    evidence_ledger: EvidenceLedger | None,
    claim_views: Mapping[str, EvidenceLedger] | None = None,
    rendered_spans: list[dict[str, Any]] | None = None,
) -> CitationAlignmentResult:
    """Align existing citation markers to the strongest claim-local evidence.

    This deterministic lexical pass never invents a citation when no unique
    stronger evidence exists. Entailment-aware attribution can call this as a
    fallback when model attribution is unavailable or malformed.

    Invariant 231 (A1d): with ``claim_views`` a marker inside a rendered span searches its claims' views only
    (records the attribution model rejected are never re-cited); a marker outside every span searches the whole
    ledger. With ``claim_views=None`` the spans are ignored and the result is today's byte for byte.
    """
    if not answer or not isinstance(evidence_ledger, EvidenceLedger) or not evidence_ledger.records:
        return CitationAlignmentResult(answer, citation_indices_in_answer(answer))

    records_by_index = {record.index: record for record in evidence_ledger.records}
    record_tokens = {record.index: _record_alignment_tokens(record) for record in evidence_ledger.records}
    repaired_indices: set[int] = set()
    repairs: list[CitationRepair] = []

    def _candidates_at(offset: int) -> tuple:
        if claim_views is None:
            return evidence_ledger.records
        for span in rendered_spans or ():
            if int(span["start"]) <= offset < int(span["end"]):
                return _view_records(evidence_ledger, span["claim_ids"], claim_views)
        return evidence_ledger.records

    def _best_index_for_claim(claim: str, current_index: int, candidates: tuple) -> tuple[int, int, int] | None:
        claim_tokens = _citation_alignment_tokens(claim)
        if not claim_tokens:
            return None
        scores = []
        for record in candidates:
            score = _alignment_overlap_score(claim_tokens, record_tokens.get(record.index, set()))
            if score > 0:
                scores.append((score, record.index))
        if not scores:
            return None
        scores.sort(reverse=True)
        best_score, best_index = scores[0]
        if len(scores) > 1 and scores[1][0] == best_score:
            return None
        current_score = _alignment_overlap_score(claim_tokens, record_tokens.get(current_index, set()))
        if best_index != current_index and best_score > current_score:
            # Citation repair is intentionally conservative. A cited chunk with
            # substantial local overlap may be the exact evidence, while a
            # longer nearby/table chunk can win by a few generic tokens. Only
            # rewrite when the replacement is clearly stronger.
            score_gain = best_score - current_score
            if current_score > 2:
                required_gain = max(4, current_score // 2)
                if score_gain < required_gain:
                    logging.info(
                        "Keeping current citation alignment: cited=%s candidate=%s current_score=%s candidate_score=%s claim=%r",
                        current_index,
                        best_index,
                        current_score,
                        best_score,
                        claim[:240],
                    )
                    return None
            return best_index, best_score, current_score
        return None

    def _replace(match: re.Match) -> str:
        try:
            current_index = int(normalize_arabic_digits(match.group(1)) or match.group(1))
        except Exception:
            return match.group(0)
        if current_index not in records_by_index:
            return match.group(0)
        claim = citation_claim_window(answer, match.start())
        replacement = _best_index_for_claim(claim, current_index, _candidates_at(match.start()))
        if replacement is None:
            repaired_indices.add(current_index)
            return f"[ID:{current_index}]"
        best_index, best_score, current_score = replacement
        repaired_indices.add(best_index)
        repairs.append(
            CitationRepair(
                claim=claim,
                from_index=current_index,
                to_index=best_index,
                current_score=current_score,
                replacement_score=best_score,
            )
        )
        logging.warning(
            "Repaired grounded citation alignment: cited=%s replacement=%s current_score=%s replacement_score=%s claim=%r",
            current_index,
            best_index,
            current_score,
            best_score,
            claim[:240],
        )
        return f"[ID:{best_index}]"

    repaired_answer = CITATION_MARKER_PATTERN.sub(_replace, answer)
    for value in citation_indices_in_answer(repaired_answer):
        repaired_indices.add(value)
    return CitationAlignmentResult(repaired_answer, repaired_indices, tuple(repairs))


def preserve_artifact_labels(answer: str, evidence_ledger: EvidenceLedger | None) -> str:
    """Restore source artifact labels only when the local claim identifies them."""
    if not answer or not isinstance(evidence_ledger, EvidenceLedger) or not evidence_ledger.records:
        return answer
    records_by_index = {record.index: record for record in evidence_ledger.records}

    def _labels_for_record(record) -> list[str]:
        labels = []
        for label in record.artifact_labels or ():
            label = str(label or "").strip()
            if label:
                labels.append(label)
        deduped = []
        seen = set()
        for label in labels:
            key = re.sub(r"\s+", " ", label).strip().lower()
            if not key or key in seen:
                continue
            seen.add(key)
            deduped.append(label)
        return deduped

    def _index_of(match: re.Match) -> int | None:
        try:
            return int(normalize_arabic_digits(match.group(1)) or match.group(1))
        except Exception:
            return None

    markers = list(CITATION_MARKER_PATTERN.finditer(answer))

    def _shown_before(start: int) -> set[str]:
        """Canonical labels the answer already shows in front of a marker: back to the previous marker or line
        break. Not the sentence window, which ends at the period inside ``Fig.`` or ``17.1`` (sol diff F3)."""
        begin = answer.rfind("\n", 0, start) + 1
        edge = start
        for previous in reversed(markers):
            if previous.end() > edge:
                continue
            if answer[previous.end():edge].strip():
                # A marker run like `[ID:3] [ID:8]` shares its clause, so only a marker before text bounds it.
                begin = max(begin, previous.end())
                break
            edge = previous.start()
        return _labels_in_text(answer[begin:start])

    # A record's label is shown once per answer: per (record index, canonical label), so another record's label never
    # suppresses this one, and one label of a several-label record never suppresses another (invariant 234, D3).
    labelled: set[tuple[int, str]] = set()
    for match in markers:
        evidence_index = _index_of(match)
        record = records_by_index.get(evidence_index) if evidence_index is not None else None
        if record is not None:
            shown = _shown_before(match.start())
            labelled.update(
                (evidence_index, canonical_artifact_label(label))
                for label in _labels_for_record(record)
                if canonical_artifact_label(label) in shown
            )

    def _replace(match: re.Match) -> str:
        evidence_index = _index_of(match)
        if evidence_index is None:
            return match.group(0)
        record = records_by_index.get(evidence_index)
        if record is None:
            return match.group(0)
        labels = _labels_for_record(record)
        if not labels:
            return match.group(0)
        shown = _shown_before(match.start())
        if any(canonical_artifact_label(label) in shown for label in labels):
            return match.group(0)
        clause = citation_claim_window(answer, match.start())
        label = _select_artifact_label_for_clause(record, labels, clause)
        if not label:
            logging.warning(
                "Not injecting grounded artifact label for citation %s because no unique label matched the local claim: %s",
                evidence_index,
                labels,
            )
            return match.group(0)
        key = (evidence_index, canonical_artifact_label(label))
        if key in labelled:
            return match.group(0)
        labelled.add(key)
        return f"({label}) {match.group(0)}"

    return CITATION_MARKER_PATTERN.sub(_replace, answer)


# Answer-side grounder locators the VLM tends to cite by instead of [ID:N]:
# ``[Page M]``, ``[Text K]``, ``[Image S]`` (and the compound ``[Image S, Page M]``
# the grounder header uses). Square brackets only — round-bracket prose like
# "(Text 3)" must not match. The trailing ``(?!\s*\()`` skips Markdown links
# ``[Page 12](url)``. Digits accept Arabic-Indic ranges, normalized before lookup.
_LOCATOR_DIGITS = r"[0-9٠-٩۰-۹]+"
_LOCATOR_CITATION_RE = re.compile(
    r"\[\s*(Page|Text|Image)\s+(" + _LOCATOR_DIGITS + r")"
    r"(?:\s*,\s*Page\s+(" + _LOCATOR_DIGITS + r"))?"
    r"\s*\](?!\s*\()",
    flags=re.IGNORECASE,
)


def _unique_index(indices: tuple[int, ...] | None) -> int | None:
    """Return the sole evidence index, or None when absent/ambiguous.

    Refusing to rewrite an ambiguous locator (a page number shared by several
    chunks or by different documents) is deliberate: guessing a document would
    fabricate an attribution. Leaving it as raw text is no worse than today.
    """
    return indices[0] if indices and len(indices) == 1 else None


def resolve_locator_citations(answer: str, locator_index: dict[tuple[str, int], tuple[int, ...]]) -> str:
    """Rewrite answer-side grounder locators into canonical ``[ID:I]`` markers.

    VLMs routinely cite by the salient ``[Page M]`` / ``[Text K]`` / ``[Image S]``
    locator they see in the grounded evidence instead of the Evidence index the
    prompt asks for; those leak as plain text because the citation machinery only
    recognizes ``[ID:N]`` / ``{{CLAIM:cN}}``. This maps each locator back to its
    Evidence index via ``build_locator_index`` and rewrites it, so the reference
    resolves to a real document/figure. Only *unambiguous* locators are rewritten
    (see ``_unique_index``); the compound ``[Image S, Page M]`` resolves by image
    slot first, page as fallback. ``Fig. N`` and unmatched locators are untouched.

    Lifecycle invariant: callers pass the answer freshly generated this turn
    together with the map built from this turn's indexed evidence, so the map can
    never be applied to a stale/persisted answer (the persisted answer already
    carries resolved ``[ID:N]`` and has no locators left to rewrite).
    """
    if not answer or not locator_index:
        return answer

    def _replace(match: re.Match) -> str:
        kind = match.group(1).lower()
        primary = normalize_arabic_digits(match.group(2)) or match.group(2)
        try:
            locator = int(primary)
        except (TypeError, ValueError):
            return match.group(0)
        index = _unique_index(locator_index.get((kind, locator)))
        if index is None and kind == "image" and match.group(3):
            page = normalize_arabic_digits(match.group(3)) or match.group(3)
            try:
                index = _unique_index(locator_index.get(("page", int(page))))
            except (TypeError, ValueError):
                index = None
        if index is None:
            return match.group(0)
        return f"[ID:{index}]"

    return _LOCATOR_CITATION_RE.sub(_replace, answer)


def _claim_records(answer: str) -> list[dict[str, Any]]:
    records = []
    normalized = normalize_arabic_digits(answer or "") or ""
    for pos, match in enumerate(CITATION_MARKER_PATTERN.finditer(normalized), start=1):
        try:
            citation_index = int(match.group(1))
        except Exception:
            continue
        records.append(
            {
                "claim_id": f"c{pos}",
                "text": _nearest_non_empty_claim_window(answer, match.start(), match.end()),
                "current_citation_indices": [citation_index],
                "marker_start": match.start(),
                "marker_end": match.end(),
            }
        )
    return records


def _claim_anchor_window(answer: str, marker_start: int) -> str:
    window = _nearest_non_empty_claim_window(answer, marker_start)
    if _citation_alignment_tokens(window):
        return window

    end = marker_start
    while end > 0 and answer[end - 1] in " \t":
        end -= 1
    if end <= 0 or answer[end - 1] not in ".!?":
        return window

    punctuation = end - 1
    boundaries = [
        answer.rfind(".", 0, punctuation),
        answer.rfind("?", 0, punctuation),
        answer.rfind("!", 0, punctuation),
        answer.rfind("\n", 0, punctuation),
    ]
    start = max(boundaries)
    return (answer[start + 1: punctuation] if start >= 0 else answer[:punctuation]).strip()


def _claim_anchor_records(answer: str) -> list[dict[str, Any]]:
    records = []
    # Track which raw spelling first produced each canonical id so two distinct
    # author anchors that collapse to the same key (``{{CLAIM:c٣}}`` and
    # ``{{CLAIM:c3}}``) are observable instead of silently overwriting one
    # another's attribution verdict.
    canonical_origin: dict[str, str] = {}
    for match in CLAIM_ANCHOR_RE.finditer(answer or ""):
        window = _claim_anchor_window(answer, match.start())
        # Combined anchors (``{{CLAIM:c9,c10}}``) become one record per id so
        # attribution validates each evidence claim independently.
        for raw_id in _CLAIM_ID_SEP_RE.split((match.group(1) or "").strip()):
            if not raw_id:
                continue
            claim_id = _canonical_claim_id(raw_id)
            prior = canonical_origin.setdefault(claim_id, raw_id)
            if prior != raw_id:
                logging.warning(
                    "Claim anchors %r and %r canonicalize to the same id %r; attribution verdicts may collide",
                    prior,
                    raw_id,
                    claim_id,
                )
            records.append(
                {
                    "claim_id": claim_id,
                    "text": window,
                    "current_citation_indices": [],
                    "marker_start": match.start(),
                    "marker_end": match.end(),
                }
            )
    return records


def _claim_text_for_attribution(text: str) -> str:
    text = CITATION_MARKER_PATTERN.sub(" ", text or "")
    text = _CLAIM_ANCHOR_STRIP_RE.sub(" ", text)
    text = _MARKDOWN_HEADING_RE.sub("", text)
    text = _MARKDOWN_LIST_MARKER_RE.sub("", text)
    text = text.replace("|", " ")
    text = re.sub(r"[*_`>#]", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip(" \t\r\n-–—:;")


def _table_claim_span(answer: str, line_start: int, line: str) -> tuple[int, int]:
    final_pipe = line.rfind("|")
    if final_pipe <= 0:
        line_end = line_start + len(line)
        return line_end, line_end
    marker_end = line_start + final_pipe
    marker_start = marker_end
    while marker_start > line_start and answer[marker_start - 1] in " \t":
        marker_start -= 1
    return marker_start, marker_end


def _sentence_claim_span(answer: str, start: int, end: int) -> tuple[int, int]:
    marker_end = end
    while marker_end > start and answer[marker_end - 1] in " \t\r\n":
        marker_end -= 1
    if marker_end > start and answer[marker_end - 1] in ".!?":
        punctuation = marker_end - 1
        marker_start = punctuation
        while marker_start > start and answer[marker_start - 1] in " \t":
            marker_start -= 1
        return marker_start, punctuation
    return marker_end, marker_end


def _uncited_claim_records(answer: str) -> list[dict[str, Any]]:
    """Derive attribution claims when a structured answer omitted all markers.

    This is used only when the caller explicitly requires backend attribution.
    It does not invent evidence IDs; it creates claim spans so the normal
    attribution model/lexical fallback can decide which evidence, if any,
    supports each span.
    """
    records: list[dict[str, Any]] = []
    offset = 0
    # Code-fence aware (2026-06-23): track ``` / ~~~ fences and skip everything inside them
    # so a ``|``-delimited or ``---`` line in a code block is NOT misread as a table row /
    # separator and turned into a claim. This is the one concrete gap in the line-scanner;
    # it only matters on the marker-INSERTION path (structured_citation_attribution=ON with a
    # model answer that emitted no [ID:N] / {{CLAIM:cN}}) — the default OFF path replaces
    # markers in place and never reaches here. A full Markdown AST remains an option if this
    # path ever needs richer node-level attribution, but the code-fence case is closed.
    in_code_fence = False
    for raw_line in (answer or "").splitlines(keepends=True):
        line = raw_line.rstrip("\r\n")
        stripped = line.strip()
        line_start = offset
        offset += len(raw_line)
        if _CODE_FENCE_RE.match(stripped):
            in_code_fence = not in_code_fence
            continue
        if in_code_fence:
            continue
        if not stripped or _TABLE_SEPARATOR_ROW_RE.match(stripped):
            continue

        is_table_row = stripped.startswith("|") and stripped.endswith("|")
        if is_table_row:
            claim_text = _claim_text_for_attribution(line)
            if len(_citation_alignment_tokens(claim_text)) < 3:
                continue
            marker_start, marker_end = _table_claim_span(answer, line_start, line)
            records.append(
                {
                    "claim_id": f"c{len(records) + 1}",
                    "text": claim_text,
                    "current_citation_indices": [],
                    "marker_start": marker_start,
                    "marker_end": marker_end,
                }
            )
            continue

        if _MARKDOWN_HEADING_RE.match(line) and not re.search(r"[.!?]", line):
            continue

        for match in _SENTENCE_SPAN_RE.finditer(line):
            raw_claim = match.group(0)
            claim_text = _claim_text_for_attribution(raw_claim)
            if len(_citation_alignment_tokens(claim_text)) < 3:
                continue
            start = line_start + match.start()
            end = line_start + match.end()
            marker_start, marker_end = _sentence_claim_span(answer, start, end)
            records.append(
                {
                    "claim_id": f"c{len(records) + 1}",
                    "text": claim_text,
                    "current_citation_indices": [],
                    "marker_start": marker_start,
                    "marker_end": marker_end,
                }
            )
    return records


def _evidence_records(evidence_ledger: EvidenceLedger) -> list[dict[str, Any]]:
    return [
        {
            "index": record.index,
            "identifier_state": record.identifier_state,
            "identifier": record.identifier,
            "artifact_labels": list(record.artifact_labels or ()),
            "text": record.text or "",
        }
        for record in evidence_ledger.records
    ]


def _attribution_claims_json(claims: list[dict[str, Any]]) -> str:
    return json.dumps(
        [
            {
                "claim_id": claim["claim_id"],
                "text": claim["text"],
                "current_citation_indices": claim["current_citation_indices"],
            }
            for claim in claims
        ],
        ensure_ascii=False,
        indent=2,
    )


def _attribution_prompt(claims_json: str, evidence: list[dict[str, Any]]) -> str:
    return PROMPT_JINJA_ENV.from_string(CITATION_ATTRIBUTION_PROMPT).render(
        claims_json=claims_json,
        evidence_json=json.dumps(evidence, ensure_ascii=False, indent=2),
    )


def _attribution_messages() -> list[dict[str, str]]:
    return [{"role": "user", "content": _ATTRIBUTION_USER_MESSAGE}]


def _attribution_request_tokens(claims_json: str, evidence: list[dict[str, Any]]) -> int:
    """Tokens of the whole attribution request: system prompt (template, claims, evidence) plus the user message."""
    return prompt_payload_tokens(_attribution_prompt(claims_json, evidence), _attribution_messages())


def _attribution_units(evidence_ledger: EvidenceLedger, unit_of_record: Mapping[int, str] | None) -> list[list[int]]:
    """Ledger positions grouped by unit, units in rank (ledger) order. ``unit_of_record`` maps a record's evidence
    index to its unit id; ``None`` or an unmapped index makes the record its own unit."""
    units: dict[Any, list[int]] = {}
    for position, record in enumerate(evidence_ledger.records):
        unit_id = unit_of_record.get(record.index) if unit_of_record is not None else None
        units.setdefault(("unit", unit_id) if unit_id is not None else ("record", position), []).append(position)
    return list(units.values())


def _pack_attribution_calls(
    units: list[list[int]],
    payloads: list[dict[str, Any]],
    fits,
) -> list[list[tuple[int, dict[str, Any]]]]:
    """Invariant 231 (A1d, RFC §4.5 step 1): pack whole records into calls in rank order, never prefix-cut.

    A unit that fits the open call joins it; one that fits an empty call starts the next call; one larger than an
    empty call goes record by record, whole, across consecutive calls. Only a record larger than an empty call is
    split at sentence boundaries, its consecutive sentences in one entry per call; a sentence that fits no call is
    not sent (`unit:member_oversized`). ``fits(entries)`` says whether a request carrying ``entries`` fits.
    """
    calls: list[list[tuple[int, dict[str, Any]]]] = []
    open_call: list[tuple[int, dict[str, Any]]] = []

    def _close() -> None:
        nonlocal open_call
        if open_call:
            calls.append(open_call)
        open_call = []

    for positions in units:
        entries = [(position, payloads[position]) for position in positions]
        if fits(open_call + entries):
            open_call.extend(entries)
            continue
        if fits(entries):
            _close()
            open_call = entries
            continue
        for entry in entries:
            if fits(open_call + [entry]):
                open_call.append(entry)
                continue
            if fits([entry]):
                _close()
                open_call = [entry]
                continue
            position, payload = entry
            sentences = _split_evidence_units(str(payload.get("text") or ""))
            start = 0
            while start < len(sentences):
                end = start
                while end < len(sentences) and fits(
                    open_call + [(position, {**payload, "text": " ".join(sentences[start:end + 1])})]
                ):
                    end += 1
                if end > start:
                    open_call.append((position, {**payload, "text": " ".join(sentences[start:end])}))
                    start = end
                elif open_call:
                    _close()
                else:
                    logging.warning(
                        "unit:member_oversized: evidence %s sentence %d of %d fits no attribution call; not sent "
                        "(invariant 231)",
                        payload.get("index"),
                        start + 1,
                        len(sentences),
                    )
                    start += 1
    _close()
    return calls


def _reduce_attribution_verdicts(
    per_call: list[tuple[ClaimAttributionVerdict, ...] | None],
    call_positions: list[frozenset[int]],
    rank_of_index: Mapping[int, int],
    call_indices: list[frozenset[int]],
) -> tuple[tuple[ClaimAttributionVerdict, ...], dict[str, frozenset[int]]]:
    """Invariant 231 (A1d, RFC §4.5 steps 3-4): one verdict per ``claim_id`` across calls, and the ledger positions
    its post-processing may search.

    ``supported`` in any call wins; the winning call is the supporting one whose replacement indices hold the
    highest-ranked unit, ties broken by the lower call ordinal, then the lower package index; its view is that
    call's records only. Else ``ambiguous``, else ``unsupported`` (first in call order); their view is the union of
    the records of every call that returned a verdict for the claim. A failed call (``None``) contributes nothing;
    a claim no call answered has no verdict and no view (the whole ledger).

    Replacement indices come from the supporting call: a ledger index the call did not carry (``call_indices``) is
    dropped (`unit:attribution_out_of_call`); a supported verdict left with none counts as ``ambiguous`` for that
    call. Indices outside the ledger are kept as today. Verdicts come back in response order (first appearance,
    call by call); a claim id repeated within one response keeps its last verdict, the one rendering uses.
    """
    by_claim: dict[str, list[tuple[int, ClaimAttributionVerdict]]] = {}
    for ordinal, verdicts in enumerate(per_call):
        if verdicts is None:
            continue
        latest: dict[str, ClaimAttributionVerdict] = {}
        for verdict in verdicts:
            if verdict.status == "supported" and verdict.replacement_indices:
                kept = tuple(
                    index for index in verdict.replacement_indices
                    if index in call_indices[ordinal] or index not in rank_of_index
                )
                if kept != verdict.replacement_indices:
                    logging.warning(
                        "unit:attribution_out_of_call: claim %s cites %s outside call %d's evidence; kept %s "
                        "(invariant 231)",
                        verdict.claim_id,
                        list(verdict.replacement_indices),
                        ordinal + 1,
                        list(kept),
                    )
                    verdict = ClaimAttributionVerdict(
                        claim_id=verdict.claim_id,
                        status="supported" if kept else "ambiguous",
                        replacement_indices=kept,
                        reason=verdict.reason,
                    )
            latest[verdict.claim_id] = verdict
        for claim_id, verdict in latest.items():
            by_claim.setdefault(claim_id, []).append((ordinal, verdict))
    missing = float("inf")

    def _support_key(item: tuple[int, ClaimAttributionVerdict]) -> tuple:
        ordinal, verdict = item
        indices = verdict.replacement_indices
        best_rank = min((rank_of_index.get(index, missing) for index in indices), default=missing)
        return best_rank, ordinal, min(indices, default=missing)

    reduced: list[ClaimAttributionVerdict] = []
    views: dict[str, frozenset[int]] = {}
    for claim_id in by_claim:
        answered = by_claim[claim_id]
        supporting = [item for item in answered if item[1].status == "supported"]
        if supporting:
            ordinal, verdict = min(supporting, key=_support_key)
            reduced.append(verdict)
            views[claim_id] = call_positions[ordinal]
            continue
        for status in ("ambiguous", "unsupported"):
            settled = [verdict for _, verdict in answered if verdict.status == status]
            if settled:
                reduced.append(settled[0])
                break
        views[claim_id] = frozenset().union(*(call_positions[ordinal] for ordinal, _ in answered))
    return tuple(reduced), views


def _parse_attribution_response(raw: str) -> tuple[ClaimAttributionVerdict, ...]:
    # Attribution models routinely wrap the JSON in reasoning prefixes and
    # ```json fences. Use the same hygiene as rag/prompts/generator.py:
    # drop everything through a trailing </think>, then json_repair (which
    # tolerates fences, trailing prose, and minor syntax damage).
    cleaned = re.sub(r"^.*</think>", "", raw or "", flags=re.DOTALL).strip()
    try:
        data = json_repair.loads(cleaned or "{}")
    except Exception:
        data = {}
    claims = data.get("claims") if isinstance(data, dict) else None
    verdicts = []
    if not isinstance(claims, list):
        return ()
    for claim in claims:
        if not isinstance(claim, dict):
            continue
        # Canonicalize the model-returned key to ASCII so it matches the
        # canonical anchor ids used at render time even if the model echoed
        # ``c٣`` back as ``c3`` (or vice versa).
        claim_id = _canonical_claim_id(str(claim.get("claim_id") or "").strip())
        status = str(claim.get("status") or "").strip().lower()
        if status not in {"supported", "unsupported", "ambiguous"}:
            continue
        replacements = []
        for value in claim.get("replacement_indices") or []:
            try:
                replacements.append(int(value))
            except (TypeError, ValueError):
                continue
        verdicts.append(
            ClaimAttributionVerdict(
                claim_id=claim_id,
                status=status,
                replacement_indices=tuple(replacements),
                reason=str(claim.get("reason") or "").strip(),
            )
        )
    return tuple(verdicts)


def _citation_marker_text(answer: str, marker_start: int, marker_end: int, indices: tuple[int, ...]) -> str:
    markers = " ".join(f"[ID:{index}]" for index in indices)
    if marker_end < len(answer) and answer[marker_end] == "|":
        return f" {markers} "
    if marker_start > 0 and answer[marker_start - 1] in " \t":
        return markers
    return f" {markers}"


def _apply_attribution_verdicts(
    answer: str,
    verdicts: tuple[ClaimAttributionVerdict, ...],
    claims: list[dict[str, Any]] | None = None,
    spans_out: list[dict[str, Any]] | None = None,
) -> str:
    """Render each claim's verdict at its marker position. With ``spans_out`` (invariant 231, RFC §4.5 step 4)
    every claim walked, replaced or kept, adds a span ``{claim_ids, start, end}`` over its text in the output."""
    by_claim = {verdict.claim_id: verdict for verdict in verdicts}
    claims = claims if claims is not None else _claim_records(answer)
    if not claims:
        return answer

    parts = []
    written = 0
    last = 0
    for claim in sorted(claims, key=lambda item: (int(item["marker_start"]), int(item["marker_end"]))):
        start = int(claim["marker_start"])
        end = int(claim["marker_end"])
        if start < last:
            continue
        parts.append(answer[last:start])
        written += start - last
        verdict = by_claim.get(str(claim["claim_id"]))
        if verdict and verdict.status == "supported" and verdict.replacement_indices:
            piece = _citation_marker_text(answer, start, end, verdict.replacement_indices)
        else:
            piece = answer[start:end]
        parts.append(piece)
        if spans_out is not None:
            spans_out.append({"claim_ids": (str(claim["claim_id"]),), "start": written, "end": written + len(piece)})
        written += len(piece)
        last = end
    parts.append(answer[last:])
    return "".join(parts)


def render_attributed_answer(
    answer: str,
    claim_to_indices: dict[str, tuple[int, ...]],
    spans_out: list[dict[str, Any]] | None = None,
) -> str:
    """Replace structured claim anchors with final `[ID:N]` markers.

    Anchors may combine ids (``{{CLAIM:c9,c10}}``); each id is resolved via
    ``claim_to_indices`` and the de-duplicated union of evidence indices (in
    first-seen order, matching single-id rendering) is emitted. The anchor is
    dropped only when none of its ids resolve. With ``spans_out`` (invariant 231)
    each rendered anchor adds one span ``{claim_ids, start, end}`` over its markers
    in the output, carrying every id of the anchor.
    """
    shift = 0

    def replace(match: re.Match) -> str:
        nonlocal shift
        lead = match.group(1)  # the captured leading space, if any
        claim_ids = _split_claim_ids(match.group(2))
        indices: list[int] = []
        seen: set[int] = set()
        for claim_id in claim_ids:
            for index in claim_to_indices.get(claim_id, ()):
                if index not in seen:
                    seen.add(index)
                    indices.append(index)
        if not indices:
            logging.warning("Dropping unresolved claim anchor %s", match.group(2))
            rendered = ""  # drop the anchor and its leading space (no double space)
        else:
            rendered = lead + " ".join(f"[ID:{index}]" for index in indices)
            if spans_out is not None:
                start = match.start() + shift
                spans_out.append({"claim_ids": tuple(claim_ids), "start": start + len(lead), "end": start + len(rendered)})
        shift += len(rendered) - (match.end() - match.start())
        return rendered

    return _CLAIM_ANCHOR_STRIP_RE.sub(replace, answer)


def _strip_residual_anchors(text: str, spans: list[dict[str, Any]]) -> str:
    """Strip any residual ``{{CLAIM:cN}}`` anchor (same text as ``_CLAIM_ANCHOR_STRIP_RE.sub("", text)``) and move
    ``spans`` so they index the stripped text (invariant 231: spans are computed on the final text)."""
    removed: list[tuple[int, int]] = []

    def _drop(match: re.Match) -> str:
        removed.append((match.start(), match.end()))
        return ""

    stripped = _CLAIM_ANCHOR_STRIP_RE.sub(_drop, text)
    if removed:
        def _moved(offset: int) -> int:
            return offset - sum(min(end, offset) - start for start, end in removed if start < offset)

        for span in spans:
            span["start"], span["end"] = _moved(int(span["start"])), _moved(int(span["end"]))
    return stripped


def _lexical_indices_for_claim_records(
    claims: list[dict[str, Any]],
    evidence_ledger: EvidenceLedger,
) -> dict[str, tuple[int, ...]]:
    """Assign claim records to evidence by lexical token overlap.

    Used when the entailment attribution model is unavailable, slow, or returns
    nothing. Each claim window is scored against every evidence record's tokens;
    the claim is assigned all indices tied for the highest non-zero overlap.
    Approximate (not
    entailment-validated), but it keeps the answer cited instead of dropping
    every citation when attribution fails.
    """
    if not isinstance(evidence_ledger, EvidenceLedger) or not evidence_ledger.records:
        return {}
    record_tokens = {record.index: _record_alignment_tokens(record) for record in evidence_ledger.records}
    claim_to_indices: dict[str, tuple[int, ...]] = {}
    for record in claims:
        claim_id = record["claim_id"]
        if claim_id in claim_to_indices:
            continue
        claim_tokens = _citation_alignment_tokens(record["text"])
        if not claim_tokens:
            continue
        scored = sorted(
            (
                (len(claim_tokens & toks), idx)
                for idx, toks in record_tokens.items()
                if len(claim_tokens & toks) > 0
            ),
            reverse=True,
        )
        if not scored:
            continue
        best_score = scored[0][0]
        claim_to_indices[claim_id] = tuple(idx for score, idx in scored if score == best_score)
    return claim_to_indices


def _lexical_claim_anchor_indices(answer: str, evidence_ledger: EvidenceLedger) -> dict[str, tuple[int, ...]]:
    """Assign each claim anchor to evidence by lexical token overlap."""
    return _lexical_indices_for_claim_records(_claim_anchor_records(answer), evidence_ledger)


# Lexical-anchor guard (2026-06-20): the VLM grounder establishes the correct
# figure<->content association by reading the page image, baked into each
# [Evidence N] block. The text-only entailment pass can still mis-map a claim to an
# adjacent dense block (wrong Fig.N then injected). When a claim carries a DISTINCTIVE
# multi-token phrase (e.g. a named formula/point/figure caption) that appears verbatim
# in exactly ONE evidence record, and the entailment's chosen record does NOT contain
# it, that uniqueness is a stronger signal than the entailment judgment — anchor the
# claim to the record that actually contains it. Structural rarity signal: no wordlist,
# no domain terms.
_ANCHOR_PHRASE_LEN = 3


def _ordered_alignment_tokens(text: str) -> list[str]:
    text = CITATION_MARKER_PATTERN.sub(" ", text or "")
    text = _ARTIFACT_LABEL_INLINE_RE.sub(" ", text)
    tokens: list[str] = []
    for match in _CITATION_ALIGNMENT_TOKEN_RE.finditer(text.lower()):
        token = match.group(0).strip("-_ '")
        if token:
            tokens.append(token)
    return tokens


def _evidence_token_streams(evidence_ledger: EvidenceLedger) -> dict[int, str]:
    streams: dict[int, list[str]] = {}
    for record in evidence_ledger.records:
        streams.setdefault(int(record.index), []).extend(_ordered_alignment_tokens(record.text or ""))
    # Pad with boundary spaces so a phrase match is on whole-token boundaries.
    return {idx: " " + " ".join(toks) + " " for idx, toks in streams.items()}


def _distinctive_anchor_index(claim_text: str, evidence_streams: dict[int, str], chosen: set[int]) -> int | None:
    claim_tokens = _ordered_alignment_tokens(claim_text)
    if len(claim_tokens) < _ANCHOR_PHRASE_LEN:
        return None
    anchor: int | None = None
    for start in range(len(claim_tokens) - _ANCHOR_PHRASE_LEN + 1):
        phrase = " " + " ".join(claim_tokens[start:start + _ANCHOR_PHRASE_LEN]) + " "
        holders = [idx for idx, stream in evidence_streams.items() if phrase in stream]
        if len(holders) != 1:
            continue
        holder = holders[0]
        if holder in chosen:
            continue
        if any(phrase in evidence_streams.get(x, "") for x in chosen):
            # the entailment's pick also contains the phrase — consistent, don't override
            continue
        if anchor is None:
            anchor = holder
        elif anchor != holder:
            return None  # two distinctive phrases point to different records -> ambiguous
    return anchor


def _anchor_verdicts_to_evidence(
    verdicts: tuple[ClaimAttributionVerdict, ...],
    claims: list[dict[str, Any]],
    evidence_ledger: EvidenceLedger | None,
    claim_views: Mapping[str, EvidenceLedger] | None = None,
) -> tuple[ClaimAttributionVerdict, ...]:
    """With ``claim_views`` (invariant 231, A1d) a claim's distinctive phrase is searched in its view only."""
    if not isinstance(evidence_ledger, EvidenceLedger) or not evidence_ledger.records:
        return verdicts
    whole_streams = _evidence_token_streams(evidence_ledger)
    if claim_views is None and len(whole_streams) < 2:
        return verdicts
    claim_text_by_id = {str(claim.get("claim_id")): str(claim.get("text") or "") for claim in claims}
    corrected: list[ClaimAttributionVerdict] = []
    for verdict in verdicts:
        view = (claim_views or {}).get(verdict.claim_id)
        evidence_streams = _evidence_token_streams(view) if view is not None else whole_streams
        if verdict.status == "supported" and verdict.replacement_indices and len(evidence_streams) >= 2:
            anchor = _distinctive_anchor_index(
                claim_text_by_id.get(verdict.claim_id, ""),
                evidence_streams,
                set(verdict.replacement_indices),
            )
            if anchor is not None:
                logging.info(
                    "Citation lexical-anchor override: claim %s %s -> [ID:%d] (distinctive phrase uniquely in evidence)",
                    verdict.claim_id,
                    list(verdict.replacement_indices),
                    anchor,
                )
                corrected.append(
                    ClaimAttributionVerdict(
                        claim_id=verdict.claim_id,
                        status=verdict.status,
                        replacement_indices=(anchor,),
                        reason=(verdict.reason + " | lexical-anchor override").strip(" |"),
                    )
                )
                continue
        corrected.append(verdict)
    return tuple(corrected)


async def attribute_answer_claims(
    *,
    answer: str,
    evidence_ledger: EvidenceLedger | None,
    chat_mdl,
    max_tokens: int,
    timeout_seconds: float | int | str | None = None,
    require_attribution: bool = False,
    unit_of_record: Mapping[int, str] | None = None,
) -> EntailmentAttributionResult:
    """Use a model to validate claim-local citation IDs, with lexical fallback.

    Invariant 231 (A1d, RFC §4.5): evidence records go whole, grouped by unit (``unit_of_record``: evidence index
    → unit id; ``None`` → each record its own unit), into as many consecutive calls as the request budget
    (``max_tokens`` minus the call's output reserve, over the whole request) needs; every call carries every
    claim. Verdicts are reduced per claim and each claim's override and alignment search its view.
    """
    lexical = align_citations_to_claims(answer, evidence_ledger)
    has_ledger = isinstance(evidence_ledger, EvidenceLedger) and bool(evidence_ledger.records)

    claims = _claim_records(answer)
    anchor_mode = False
    derived_mode = False
    if not claims:
        claims = _claim_anchor_records(answer)
        anchor_mode = bool(claims)
    if not claims and require_attribution and has_ledger:
        claims = _uncited_claim_records(answer)
        derived_mode = bool(claims)
        if derived_mode:
            logging.warning(
                "Structured citation attribution required but answer had no citation markers or claim anchors; deriving %d claim spans",
                len(claims),
            )

    def _lexical_fallback() -> EntailmentAttributionResult:
        # Claim-anchor answers carry {{CLAIM:cN}} anchors and no [ID:N] markers.
        # When the attribution model is unavailable/slow, assign citations
        # lexically so the answer keeps citing its sources instead of losing
        # every citation; otherwise the anchors (an internal protocol that must
        # never reach the user) are stripped. The non-anchor path keeps the
        # deterministic [ID:N] repair the lexical pass already produced.
        if anchor_mode and has_ledger:
            claim_to_indices = _lexical_indices_for_claim_records(claims, evidence_ledger)
            rendered = render_attributed_answer(answer, claim_to_indices)
            return EntailmentAttributionResult(rendered, citation_indices_in_answer(rendered), (), fallback_used=True)
        if derived_mode and has_ledger:
            claim_to_indices = _lexical_indices_for_claim_records(claims, evidence_ledger)
            verdicts = tuple(
                ClaimAttributionVerdict(
                    claim_id=claim_id,
                    status="supported",
                    replacement_indices=indices,
                    reason="lexical fallback",
                )
                for claim_id, indices in claim_to_indices.items()
            )
            rendered = _apply_attribution_verdicts(answer, verdicts, claims)
            return EntailmentAttributionResult(rendered, citation_indices_in_answer(rendered), (), fallback_used=True)
        return EntailmentAttributionResult(
            _CLAIM_ANCHOR_STRIP_RE.sub("", lexical.answer),
            lexical.cited_indices,
            (),
            fallback_used=True,
        )

    # Toggle OFF (require_attribution=False) on the direct [ID:N] path: the contract
    # (GUI tooltip + chat_api default) is "only lexical alignment runs". The answer model
    # wrote [ID:N] directly (claim_anchor_mode was False), so never invoke the entailment
    # model — it would re-derive claim->evidence from text and can mis-rewrite the
    # grounder-chosen IDs (the exact wrong-figure attachment this default avoids). Anchor
    # and derived modes still require the model and fall through.
    if not require_attribution and not anchor_mode and not derived_mode:
        return _lexical_fallback()
    if claims and any(not _claim_has_text(str(claim.get("text") or "")) for claim in claims):
        logging.error(
            "Citation attribution invariant violation: extracted empty claim text; using lexical fallback"
        )
        return _lexical_fallback()
    if not answer or not has_ledger:
        return _lexical_fallback()
    if chat_mdl is None:
        return _lexical_fallback()
    if not claims:
        return EntailmentAttributionResult(answer, citation_indices_in_answer(answer), (), fallback_used=False)

    claims_json = _attribution_claims_json(claims)
    request_budget = int(max_tokens or 0) - _ATTRIBUTION_OUTPUT_TOKENS
    if _attribution_request_tokens(claims_json, []) > request_budget:
        logging.warning(
            "unit:attribution_overflow: %d claims and the attribution template exceed the request budget %d; "
            "model not called, lexical fallback (invariant 231)",
            len(claims),
            request_budget,
        )
        return _lexical_fallback()

    units = _attribution_units(evidence_ledger, unit_of_record)
    calls = _pack_attribution_calls(
        units,
        _evidence_records(evidence_ledger),
        lambda entries: _attribution_request_tokens(claims_json, [payload for _, payload in entries]) <= request_budget,
    )
    rank_of_index: dict[int, int] = {}
    for rank, positions in enumerate(units):
        for position in positions:
            rank_of_index.setdefault(evidence_ledger.records[position].index, rank)
    if len(calls) > 1:
        logging.info("Citation attribution: %d records in %d calls (invariant 231)", len(evidence_ledger.records), len(calls))
    timeout = _timeout_seconds(
        timeout_seconds,
        "CITATION_ATTRIBUTION_TIMEOUT_SECONDS",
        _CITATION_ATTRIBUTION_TIMEOUT_SECONDS,
    )
    per_call: list[tuple[ClaimAttributionVerdict, ...] | None] = []
    for ordinal, call in enumerate(calls, start=1):
        try:
            raw = await asyncio.wait_for(
                chat_mdl.async_chat(
                    _attribution_prompt(claims_json, [payload for _, payload in call]),
                    _attribution_messages(),
                    {"temperature": 0.0, "max_tokens": _ATTRIBUTION_OUTPUT_TOKENS},
                ),
                timeout=timeout,
            )
            call_verdicts = _parse_attribution_response(raw)
            if not call_verdicts:
                raise ValueError("empty attribution verdict")
            per_call.append(call_verdicts)
        except (asyncio.TimeoutError, TimeoutError):
            logging.warning("Citation attribution call %d/%d timed out after %ss", ordinal, len(calls), timeout)
            per_call.append(None)
        except Exception as exc:
            logging.warning("Citation attribution call %d/%d failed: %s", ordinal, len(calls), exc)
            per_call.append(None)
    if all(call_verdicts is None for call_verdicts in per_call):
        logging.warning("Citation attribution: every call failed; using lexical fallback")
        return _lexical_fallback()

    verdicts, view_positions = _reduce_attribution_verdicts(
        per_call,
        [frozenset(position for position, _ in call) for call in calls],
        rank_of_index,
        [frozenset(evidence_ledger.records[position].index for position, _ in call) for call in calls],
    )
    claim_views = {
        claim_id: EvidenceLedger(tuple(evidence_ledger.records[position] for position in sorted(positions)))
        for claim_id, positions in view_positions.items()
    }

    # Respect the grounder's visual association: if the entailment mis-mapped a claim
    # whose distinctive phrase uniquely lives in another evidence record, correct it.
    # Defensive: a flaw in the lexical anchor must never crash attribution (which would
    # blank the whole answer) — fall back to the entailment verdicts as-is.
    try:
        verdicts = _anchor_verdicts_to_evidence(verdicts, claims, evidence_ledger, claim_views)
    except Exception:
        logging.exception("Lexical-anchor verdict override failed; using entailment verdicts as-is")

    rendered_spans: list[dict[str, Any]] = []
    if anchor_mode:
        claim_to_indices = {
            verdict.claim_id: verdict.replacement_indices
            for verdict in verdicts
            if verdict.status == "supported" and verdict.replacement_indices
        }
        attributed_answer = render_attributed_answer(answer, claim_to_indices, spans_out=rendered_spans)
    elif derived_mode:
        attributed_answer = _apply_attribution_verdicts(answer, verdicts, claims, spans_out=rendered_spans)
    else:
        attributed_answer = _apply_attribution_verdicts(answer, verdicts, spans_out=rendered_spans)
    # Defensive: strip any residual ``{{CLAIM:cN}}`` anchors the answer
    # model may have emitted alongside ``[ID:N]`` markers. Rule W in the
    # answer prompt instructs the model to use anchors *instead of*
    # ``[ID:N]`` when claim-anchor mode is active, but model compliance
    # with conflicting/superseding rules is imperfect. When the model
    # emits BOTH ``[ID:N]`` and ``{{CLAIM:cN}}``, ``_claim_records``
    # finds the ``[ID:N]`` form first and ``_apply_attribution_verdicts``
    # runs — leaving the anchors in place. Without this strip, the
    # anchors would leak into the user-visible answer text. Stripping
    # is safe in both branches: in anchor_mode the renderer already
    # replaced known anchors, so anything left is either unresolved
    # (no supporting verdict) or a malformed anchor. The strip moves the
    # rendered spans so they index the final text (invariant 231).
    attributed_answer = _strip_residual_anchors(attributed_answer, rendered_spans)
    # Unsupported claims do not get auto-deleted here. The lexical pass may
    # still repair a clearly wrong ID, while ambiguous claims remain unchanged.
    # Each rendered marker searches its claims' views; any other marker the whole ledger.
    aligned = align_citations_to_claims(
        attributed_answer, evidence_ledger, claim_views=claim_views, rendered_spans=rendered_spans
    )
    return EntailmentAttributionResult(
        aligned.answer,
        aligned.cited_indices,
        verdicts,
        fallback_used=False,
    )
