"""Artifact-enrichment reading-order RECONSTRUCTION matcher (RFC §3a, no-reparse backfill).

WIP — read-only geometry matcher used by the offline reconstruction dry-run. Maps Docling layout
elements (from ``deepdoc.parser.docling_parser.docling_layout_flow``) to already-stored tier0 chunks
by coordinate-normalized geometry, so reading-order ordinals + an atomic flag can later be stamped
onto EXISTING points WITHOUT a reparse. NOT yet wired into enrichment; no writes here.

The hard core (``normalize_element_bbox_to_position_space``, ``match_elements_to_chunks``,
``classify_atomic`` + their helpers) is authored by gpt-6-astra against the real parser coordinate
paths (see docstrings for the mirrored parser functions); this module's preamble (the ``PageEvidence``
contract, policy thresholds, and trivial validators) is written to that code's usage. Deliberately
CONSERVATIVE: every function returns None/False unless a fully-attested, complete per-page
``PageEvidence`` is supplied — "not proved" over "wrongly matched" (a false match would fold unrelated
evidence into a GROUP via §6 collapse). Thresholds below are POLICY defaults, to be calibrated on the
dry-run before any stamping.

RESOLVED 2026-09-19 (was: classify_atomic required exact TEXT match, so a picture element was never
atomic -> figure side of caption_visual never member-eligible). Now: TEXT/caption atomicity keeps the
exact-text rule; ARTIFACT (picture/table) atomicity rests on structural corroboration + bijection
geometry + the no-overlap checks (no text). Pending gpt-5.6-terra review of this refinement. Still WIP,
unwired, no writes.
"""

from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any, Iterable, Mapping, Optional, Sequence

# ---- types ----
Element = Mapping[str, Any]
Chunk = Mapping[str, Any]
Position = tuple[int, int, int, int, int]  # (page, left, right, top, bottom)

# ---- canonical position-path tokens (which parser path built a stored position) ----
TEXT_POSITION_PATH = "text"
ARTIFACT_POSITION_PATH = "artifact"

# ---- Docling label sets ----
TEXT_LABELS = frozenset({"text", "caption", "section_header", "list_item", "paragraph", "title", "footnote", "code"})
ARTIFACT_LABELS = frozenset({"table", "picture"})

# ---- policy thresholds (CALIBRATE on the dry-run; conservative defaults) ----
NUMERIC_EPSILON = 1e-9
MIN_MATCH_SCORE = 0.50          # min IoU for a candidate pairing
STRICT_MATCH_MARGIN = 0.15      # best must beat runner-up by more than this
MIN_COVERAGE = 0.70             # min mutual coverage to accept a match
MIN_ATOMIC_COVERAGE = 0.90      # tighter mutual coverage for atomic
MAX_ATOMIC_EDGE_ERROR = 3       # max per-edge pixel error for atomic
MIN_TEXT_CHARS = 8              # min normalized text length for text corroboration
MIN_TEXT_LENGTH_RATIO = 0.60    # shorter/longer text length ratio for corroboration


@dataclass(frozen=True)
class PageEvidence:
    """Per-page attestation the matcher REQUIRES before it will match anything on that page.
    Every field must be truthfully established by the harness (re-render dims, rotation/scan
    detection, coordinate-space + native-text verification, and complete element/chunk manifests).
    A missing/false attestation vetoes the whole page (conservative)."""

    page: int
    render_width: int
    render_height: int
    render_scale: float
    coordinate_space_verified: bool
    native_text_verified: bool
    rotated: bool
    normalized: bool
    scanned: bool
    uncertain: bool
    text_position_path: str
    artifact_position_path: str
    chunks_complete: bool
    chunk_ids: frozenset[str]
    elements_complete: bool
    element_refs: frozenset[str] = field(default_factory=frozenset)


# ---- trivial validators / accessors (preamble, written to astra's usage) ----
def _positive_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _finite_number(value: Any) -> Optional[float]:
    if isinstance(value, bool):
        return None
    if not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _identifier(value: Any) -> bool:
    return isinstance(value, str) and value.strip() != ""


def _label(element: Element) -> str:
    return str(element.get("label") or "").strip().lower()


def _doc_type(chunk: Chunk) -> str:
    return str(chunk.get("doc_type_kwd") or "").strip().lower()


class _HTMLText(HTMLParser):
    """Collects text nodes from HTML (used to normalize a table chunk's <table> content)."""

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


# =========================================================================================
# gpt-6-astra authored core (verbatim) — coordinate normalization, global 1:1 matcher, atomicity.
# Mirrors the parser coordinate paths (_make_line_tag/crop ~docling_parser.py:604,
# cropout_docling_table ~810, add_positions ~rag/nlp/__init__.py:1580). NOT executed yet.
# =========================================================================================
def _page_is_safe(page: Optional[PageEvidence]) -> bool:
    return (
        isinstance(page, PageEvidence)
        and _positive_int(page.page)
        and _positive_int(page.render_width)
        and _positive_int(page.render_height)
        and _finite_number(page.render_scale) == 1.0
        and page.coordinate_space_verified is True
        and page.native_text_verified is True
        and page.rotated is False
        and page.normalized is False
        and page.scanned is False
        and page.uncertain is False
        and page.text_position_path == TEXT_POSITION_PATH
        and page.artifact_position_path == ARTIFACT_POSITION_PATH
    )


def _bbox_values(element: Element) -> Optional[tuple[float, ...]]:
    """Read raw Docling l,t,r,b; never sort or infer coordinate orientation."""
    bbox = element.get("bbox")
    if isinstance(bbox, Mapping):
        origin = bbox.get("coord_origin")
        if origin is not None:
            origin = getattr(origin, "value", origin)
            if not isinstance(origin, str):
                return None
            if origin.strip().upper() != "BOTTOMLEFT":
                return None
        raw = tuple(bbox.get(key) for key in ("l", "t", "r", "b"))
    elif isinstance(bbox, (list, tuple)) and len(bbox) == 4:
        raw = tuple(bbox)
    else:
        return None

    values = tuple(_finite_number(value) for value in raw)
    if any(value is None for value in values):
        return None
    return tuple(float(value) for value in values)


def normalize_element_bbox_to_position_space(
    element: Element,
    page_render_height: int,
    *,
    page_render_width: int,
    position_path: str,
) -> Optional[list[int]]:
    """Reproduce supported current Docling -> stored position_int paths.

    Returns [absolute_1based_page, left, right, top, bottom].
    The corresponding stored top_int entry is result[3].

    _extract_bbox_from_prov copies l,t,r,b without reordering.
    Text: _make_line_tag -> extract_positions -> crop -> add_positions.
    Artifact: cropout_docling_table -> add_positions.

    This routine deliberately refuses the artifact orientation-repair
    branches. Callers must separately establish page safety.
    """
    page_no = element.get("page")
    values = _bbox_values(element)
    if (
        not _positive_int(page_no)
        or not _positive_int(page_render_height)
        or not _positive_int(page_render_width)
        or values is None
    ):
        return None

    left, raw_top, right, raw_bottom = values
    width = page_render_width
    height = page_render_height

    # Bottom-left Docling provenance: top is the larger source Y value.
    # Refuse malformed/degenerate boxes instead of repairing orientation.
    if right <= left or raw_top <= raw_bottom:
        return None

    top = height - raw_top
    bottom = height - raw_bottom

    if position_path == TEXT_POSITION_PATH:
        # Mirror "{:.1f}" in _make_line_tag, then float parsing.
        left, right, top, bottom = (
            float(f"{value:.1f}")
            for value in (left, right, top, bottom)
        )

        # extract_positions' current regex does not accept negative values.
        if min(left, right, top, bottom) < 0:
            return None

        # Exact crop behavior before add_positions' integer conversion.
        if bottom <= top:
            bottom = top + 4
        stored = [
            page_no,
            int(left),
            int(right),
            int(top),
            int(min(bottom, height)),
        ]

    elif position_path == ARTIFACT_POSITION_PATH:
        # These are the rotation triggers in cropout_docling_table.
        if max(left, right) > width + 1 and height >= width:
            return None
        if max(raw_top, raw_bottom) > height + 1 and width >= height:
            return None

        # Canonical position floats are clipped before add_positions.
        # Pixel-envelope crop rounding does not change canonical positions.
        x0 = max(0.0, min(left, width - 1))
        y0 = max(0.0, min(top, height - 1))
        x1 = max(x0 + 1.0, min(right, width))
        y1 = max(y0 + 1.0, min(bottom, height))
        stored = [page_no, int(x0), int(x1), int(y0), int(y1)]

    else:
        return None

    if stored[2] <= stored[1] or stored[4] <= stored[3]:
        return None
    return stored


def _chunk_positions(chunk: Chunk) -> Optional[tuple[Position, ...]]:
    """Validate stored positions without flattening, deduplication or repair."""
    raw = chunk.get("position_int")
    if not isinstance(raw, (list, tuple)) or not raw:
        return None

    positions: list[Position] = []
    for row in raw:
        if not isinstance(row, (list, tuple)) or len(row) != 5:
            return None
        if not all(_is_int(value) for value in row):
            return None
        page, left, right, top, bottom = row
        if (
            page < 1
            or left < 0
            or top < 0
            or right <= left
            or bottom <= top
        ):
            return None
        positions.append((page, left, right, top, bottom))
    return tuple(positions)


def _element_positions(
    element: Element,
    *,
    pages: Mapping[int, PageEvidence],
) -> Optional[tuple[Position, ...]]:
    page_no = element.get("page")
    if not _positive_int(page_no):
        return None
    evidence = pages.get(page_no)
    if not _page_is_safe(evidence) or evidence.page != page_no:
        return None

    label = _label(element)
    if label in ARTIFACT_LABELS:
        path = evidence.artifact_position_path
    elif label in TEXT_LABELS:
        path = evidence.text_position_path
    else:
        return None

    position = normalize_element_bbox_to_position_space(
        element,
        evidence.render_height,
        page_render_width=evidence.render_width,
        position_path=path,
    )
    if position is None:
        return None
    return (tuple(position),)


def _area(position: Position) -> int:
    return (position[2] - position[1]) * (position[4] - position[3])


def _intersection(a: Position, b: Position) -> int:
    if a[0] != b[0]:
        return 0
    width = max(0, min(a[2], b[2]) - max(a[1], b[1]))
    height = max(0, min(a[4], b[4]) - max(a[3], b[3]))
    return width * height


def _coverage(a: Position, b: Position) -> tuple[float, float]:
    intersection = _intersection(a, b)
    return intersection / _area(a), intersection / _area(b)


def _iou(a: Position, b: Position) -> float:
    intersection = _intersection(a, b)
    return intersection / (_area(a) + _area(b) - intersection)


def _normalized_text(value: Any, *, html: bool = False) -> str:
    if not isinstance(value, str):
        return ""
    if html:
        parser = _HTMLText()
        try:
            parser.feed(value)
            parser.close()
        except Exception:
            return ""
        value = "".join(parser.parts)
    value = unicodedata.normalize("NFKC", value).casefold()
    return re.sub(r"\s+", " ", value).strip()


def _text_pair(element: Element, chunk: Chunk) -> tuple[str, str]:
    element_text = _normalized_text(element.get("text"))
    content = chunk.get("content_with_weight")
    table_html = (
        _doc_type(chunk) == "table"
        and isinstance(content, str)
        and re.search(r"<table\b", content, re.IGNORECASE) is not None
    )
    return element_text, _normalized_text(content, html=table_html)


def _text_corroborates(element: Element, chunk: Chunk) -> bool:
    source, stored = _text_pair(element, chunk)
    if min(len(source), len(stored)) < MIN_TEXT_CHARS:
        return False
    shorter, longer = sorted((source, stored), key=len)
    return (
        len(shorter) / len(longer) >= MIN_TEXT_LENGTH_RATIO
        and shorter in longer
    )


def _corroborates(element: Element, chunk: Chunk) -> bool:
    """Use text for text/captions, independently stored type for artifacts."""
    label = _label(element)
    kind = _doc_type(chunk)

    if label == "table":
        return kind == "table"
    if label == "picture":
        return kind == "image"
    if label in TEXT_LABELS:
        return kind in {"", "text"} and _text_corroborates(element, chunk)
    return False


def _manifest(value: Any) -> bool:
    return isinstance(value, frozenset) and all(
        _identifier(item) for item in value
    )


def _inventories_complete(
    elements: Sequence[Element],
    chunks: Sequence[Chunk],
    *,
    pages: Mapping[int, PageEvidence],
) -> bool:
    """Check exact page manifests and the full document chunk inventory.

    Elements may cover a subset of pages, but each supplied page must have
    its entire element inventory. Chunks must cover the whole document.
    """
    if not pages:
        return False

    for page_no, evidence in pages.items():
        if (
            not _positive_int(page_no)
            or not isinstance(evidence, PageEvidence)
            or evidence.page != page_no
            or evidence.chunks_complete is not True
            or not _manifest(evidence.chunk_ids)
        ):
            return False

    element_refs: set[str] = set()
    flow_ords: set[int] = set()
    elements_by_page: dict[int, set[str]] = {}
    for element in elements:
        if not isinstance(element, Mapping):
            return False
        ref = element.get("self_ref")
        page_no = element.get("page")
        flow_ord = element.get("flow_ord")
        if (
            not _identifier(ref)
            or ref in element_refs
            or not _positive_int(page_no)
            or page_no not in pages
            or not _is_int(flow_ord)
            or flow_ord < 0
            or flow_ord in flow_ords
        ):
            return False
        element_refs.add(ref)
        flow_ords.add(flow_ord)
        elements_by_page.setdefault(page_no, set()).add(ref)

    # Enforce the element manifest for EVERY supplied page — not only pages that happened to have
    # passed elements. A page with zero passed elements must attest an EMPTY element_refs; otherwise
    # it could claim an unchecked manifest (terra review 2026-09-19).
    for page_no, evidence in pages.items():
        seen_refs = elements_by_page.get(page_no, set())
        if (
            evidence.elements_complete is not True
            or not _manifest(evidence.element_refs)
            or seen_refs != evidence.element_refs
        ):
            return False

    actual_by_page: dict[int, set[str]] = {
        page_no: set() for page_no in pages
    }
    chunk_ids: set[str] = set()
    for chunk in chunks:
        if not isinstance(chunk, Mapping):
            return False
        chunk_id = chunk.get("id")
        positions = _chunk_positions(chunk)
        if (
            not _identifier(chunk_id)
            or chunk_id in chunk_ids
            or positions is None
        ):
            return False
        chunk_ids.add(chunk_id)
        for position in positions:
            if position[0] not in pages:
                return False
            actual_by_page[position[0]].add(chunk_id)

    return all(
        actual_by_page[page_no] == evidence.chunk_ids
        for page_no, evidence in pages.items()
    )


def _strict_best(
    candidates: Iterable[tuple[str, float]],
) -> Optional[str]:
    """Ties and insufficient separation abstain; IDs only stabilize sorting."""
    ranked = sorted(candidates, key=lambda item: (-item[1], item[0]))
    if not ranked:
        return None
    best_id, best_score = ranked[0]
    runner_up = ranked[1][1] if len(ranked) > 1 else 0.0
    if best_score < MIN_MATCH_SCORE:
        return None
    if best_score - runner_up <= STRICT_MATCH_MARGIN + NUMERIC_EPSILON:
        return None
    return best_id


def match_elements_to_chunks(
    elements: Iterable[Element],
    chunks: Iterable[Chunk],
    *,
    pages: Mapping[int, PageEvidence],
) -> dict[str, Optional[str]]:
    """Compute global mutual-best matches without greedy reassignment.

    Every geometric competitor participates before corroboration gates.
    Multi-position chunks can block a match but cannot receive one.
    Unsupported/malformed elements on a safe page veto that entire page.
    """
    element_list = list(elements)
    chunk_list = list(chunks)

    # These errors make the requested output key space unrepresentable.
    if any(
        not isinstance(element, Mapping)
        or not _identifier(element.get("self_ref"))
        for element in element_list
    ):
        raise ValueError("Every element must have a nonempty self_ref")

    refs = [element["self_ref"] for element in element_list]
    if len(refs) != len(set(refs)):
        raise ValueError("Duplicate element self_ref values")

    result: dict[str, Optional[str]] = {
        ref: None for ref in sorted(refs)
    }
    if not _inventories_complete(element_list, chunk_list, pages=pages):
        return result

    elements_by_ref = {
        element["self_ref"]: element for element in element_list
    }
    chunks_by_id = {chunk["id"]: chunk for chunk in chunk_list}
    element_positions = {
        ref: _element_positions(element, pages=pages)
        for ref, element in elements_by_ref.items()
    }
    chunk_positions = {
        chunk_id: _chunk_positions(chunk)
        for chunk_id, chunk in chunks_by_id.items()
    }

    blocked_pages = {
        element["page"]
        for ref, element in elements_by_ref.items()
        if element_positions[ref] is None
    }

    rows: dict[str, list[tuple[str, float]]] = {
        ref: [] for ref in elements_by_ref
    }
    columns: dict[str, list[tuple[str, float]]] = {
        chunk_id: [] for chunk_id in chunks_by_id
    }

    for ref in sorted(elements_by_ref):
        positions = element_positions[ref]
        if positions is None or positions[0][0] in blocked_pages:
            continue
        element_position = positions[0]
        for chunk_id in sorted(chunks_by_id):
            positions_for_chunk = chunk_positions[chunk_id]
            # Inventory validation has already checked every chunk position.
            if positions_for_chunk is None:
                continue
            score = max(
                _iou(element_position, position)
                for position in positions_for_chunk
            )
            if score > 0:
                rows[ref].append((chunk_id, score))
                columns[chunk_id].append((ref, score))

    row_best = {ref: _strict_best(row) for ref, row in rows.items()}
    column_best = {
        chunk_id: _strict_best(column)
        for chunk_id, column in columns.items()
    }

    for ref in sorted(elements_by_ref):
        chunk_id = row_best[ref]
        if chunk_id is None or column_best[chunk_id] != ref:
            continue

        source_positions = element_positions[ref]
        stored_positions = chunk_positions[chunk_id]
        if (
            source_positions is None
            or stored_positions is None
            or len(stored_positions) != 1
        ):
            continue

        source_position = source_positions[0]
        stored_position = stored_positions[0]
        if min(_coverage(source_position, stored_position)) < MIN_COVERAGE:
            continue
        if not _corroborates(
            elements_by_ref[ref], chunks_by_id[chunk_id]
        ):
            continue
        result[ref] = chunk_id

    return result


def classify_atomic(
    chunk: Chunk,
    matched_element: Optional[Element],
    all_elements_on_page: Iterable[Element],
    *,
    all_chunks: Iterable[Chunk],
    pages: Mapping[int, PageEvidence],
) -> bool:
    """Conservative evidence-based atomic classification, not provenance proof.

    Requires complete inventories, a recomputed mutual 1:1 match, near-exact
    geometry, and no overlapping other source element or stored chunk. The
    content check is label-dependent: TEXT/caption chunks must match the
    element's normalized text exactly (merged prose is never atomic); ARTIFACT
    (picture/table) chunks have no source text, so their atomicity rests on
    structural corroboration + the bijection geometry + the no-overlap checks
    (refinement 2026-09-19 — the text-exact rule alone made a figure never
    atomic, defeating caption_visual).
    """
    if not isinstance(chunk, Mapping):
        return False
    if not isinstance(matched_element, Mapping):
        return False

    elements = list(all_elements_on_page)
    chunks = list(all_chunks)
    page_no = matched_element.get("page")
    if not _positive_int(page_no):
        return False
    if not _page_is_safe(pages.get(page_no)):
        return False
    if any(
        not isinstance(element, Mapping)
        or element.get("page") != page_no
        for element in elements
    ):
        return False
    if not _inventories_complete(elements, chunks, pages=pages):
        return False

    ref = matched_element.get("self_ref")
    chunk_id = chunk.get("id")
    if not _identifier(ref) or not _identifier(chunk_id):
        return False

    source_matches = [
        element for element in elements if element["self_ref"] == ref
    ]
    stored_matches = [
        candidate for candidate in chunks if candidate["id"] == chunk_id
    ]
    if len(source_matches) != 1 or len(stored_matches) != 1:
        return False
    if dict(source_matches[0]) != dict(matched_element):
        return False
    if dict(stored_matches[0]) != dict(chunk):
        return False

    matches = match_elements_to_chunks(elements, chunks, pages=pages)
    if matches.get(ref) != chunk_id:
        return False
    if sum(value == chunk_id for value in matches.values()) != 1:
        return False
    if not _corroborates(matched_element, chunk):
        return False

    source_positions = _element_positions(matched_element, pages=pages)
    stored_positions = _chunk_positions(chunk)
    if (
        source_positions is None
        or stored_positions is None
        or len(source_positions) != 1
        or len(stored_positions) != 1
    ):
        return False

    source_position = source_positions[0]
    stored_position = stored_positions[0]
    if source_position[0] != stored_position[0]:
        return False
    if min(_coverage(source_position, stored_position)) < MIN_ATOMIC_COVERAGE:
        return False
    if max(
        abs(source_position[index] - stored_position[index])
        for index in range(1, 5)
    ) > MAX_ATOMIC_EDGE_ERROR:
        return False

    # Atomicity of the CONTENT (not just a geometric match):
    #  - TEXT/caption: the chunk must be EXACTLY that one element's text, so merged prose can't be
    #    called atomic on a coincidental bbox match (astra's original rule).
    #  - ARTIFACT (picture/table): there is no source text to compare — a picture chunk's content is
    #    its VLM description. Atomicity rests on the structural corroboration (`_corroborates`, already
    #    checked), the bijection geometry, and the no-overlap checks below (no other element/chunk
    #    intersects its region). Requiring text here made a figure NEVER atomic, defeating
    #    caption_visual (found on integration 2026-09-19; keep text-exact for text only).
    atomic_label = _label(matched_element)
    if atomic_label in TEXT_LABELS:
        source_text, stored_text = _text_pair(matched_element, chunk)
        if len(source_text) < MIN_TEXT_CHARS or source_text != stored_text:
            return False
    elif atomic_label not in ARTIFACT_LABELS:
        return False

    # Any positive-area overlap blocks atomic classification. No hidden
    # exclusions for captions, nested elements, or unsupported labels.
    for element in elements:
        if element["self_ref"] == ref:
            continue
        positions = _element_positions(element, pages=pages)
        if positions is None:
            return False
        if any(
            _intersection(position, source_position) > 0
            or _intersection(position, stored_position) > 0
            for position in positions
        ):
            return False

    # Include multi-position and multi-page competitors in this check.
    for other_chunk in chunks:
        if other_chunk["id"] == chunk_id:
            continue
        positions = _chunk_positions(other_chunk)
        if positions is None:
            return False
        if any(
            _intersection(position, source_position) > 0
            or _intersection(position, stored_position) > 0
            for position in positions
        ):
            return False

    return True
