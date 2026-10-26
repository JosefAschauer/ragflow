#
#  Copyright 2025 The InfiniFlow Authors. All Rights Reserved.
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
from __future__ import annotations

import logging
import re
import base64
import os
import math
import json
from dataclasses import dataclass
from enum import Enum
from io import BytesIO
from os import PathLike
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

import pdfplumber
import requests
from PIL import Image

from deepdoc.parser.landscape import normalize_landscape_pages
from deepdoc.parser.artifact_ownership import introduced_artifact_spans

from common.constants import MAXIMUM_PAGE_NUMBER

try:
    from docling.document_converter import DocumentConverter, PdfFormatOption
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions, TesseractCliOcrOptions
except Exception:
    DocumentConverter = None
    PdfFormatOption = None
    InputFormat = None
    PdfPipelineOptions = None
    TesseractCliOcrOptions = None

try:
    from docling_core.types.io import DocumentStream
except Exception:
    DocumentStream = None

try:
    from deepdoc.parser.pdf_parser import RAGFlowPdfParser
except Exception:

    class RAGFlowPdfParser:
        pass


from deepdoc.parser.utils import extract_pdf_outlines
from deepdoc.parser.ocr_language import OcrResolution, resolve_ocr_language
from rag.utils.vision_rag import NAVIGATION_KIND_DOCUMENT_INDEX

class DoclingContentType(str, Enum):
    IMAGE = "image"
    TABLE = "table"
    TEXT = "text"
    EQUATION = "equation"


@dataclass
class _BBox:
    page_no: int
    x0: float
    y0: float
    x1: float
    y1: float


def _raise_unless_complete(status, errors, from_page, to_page) -> None:
    """Fork (F-D6-1): Docling returns PARTIAL_SUCCESS without raising (pages it could not
    convert are simply missing), and indexing that as a complete parse silently loses pages.
    Anything but success fails the task. The message names no invalid-input wording, so
    naive.by_docling re-raises it instead of falling back to another parser."""
    if status is None:
        return
    value = str(getattr(status, "value", status)).strip().lower()
    if value == "success":
        return
    pages = f" for pages {from_page + 1}-{to_page}" if from_page is not None and to_page is not None else ""
    details = "; ".join(
        str(err.get("error_message", err) if isinstance(err, dict) else getattr(err, "error_message", err))
        for err in (errors or [])
    )[:500]
    raise RuntimeError(f"[Docling] conversion {value}{pages}: {details or 'no error details'}. "
                       "Re-parse, or use a smaller task page size if a page exhausted memory.")


def _extract_bbox_from_prov(item, prov_attr: str = "prov") -> Optional[_BBox]:
    prov = getattr(item, prov_attr, None)
    if not prov:
        return None

    prov_item = prov[0] if isinstance(prov, list) else prov
    pn = getattr(prov_item, "page_no", None)
    bb = getattr(prov_item, "bbox", None)
    if pn is None or bb is None:
        return None

    coords = [getattr(bb, attr) for attr in ("l", "t", "r", "b")]
    if None in coords:
        return None

    return _BBox(page_no=int(pn), x0=coords[0], y0=coords[1], x1=coords[2], y1=coords[3])


def docling_layout_flow(src, *, logger=None) -> list[dict]:
    """Local Docling LAYOUT+ASSEMBLY pass ONLY (artifact-enrichment reconstruction, RFC §3a):
    reading-order elements via ``doc.iterate_items()`` with OCR DISABLED (``do_ocr=False`` — the
    ``scan_policy='never'`` equivalent), NO chunking, NO embedding. Reuses the module's guarded
    docling imports + ``_extract_bbox_from_prov``. Never raises: unavailable docling / missing
    ``iterate_items`` / a failed convert returns []; per-item failures are logged + skipped.

    Returns per element (iterate_items order): ``{flow_ord, self_ref, label, parent, bbox=(x0,y0,x1,y1)|None,
    page}``. bbox is the RAW Docling provenance box (l,t,r,b as x0,y0,x1,y1 — the reconstruction
    matcher applies the same Y-flip/page-conversion the parser uses when it builds position_int).
    Traverses pictures exactly like ``DoclingParser._flow_ord_by_self_ref`` (invariant 147d), so a
    ``flow_ord`` here equals the parser's ordinal for the same item and unlinked picture captions are
    present. ``parent`` lets a consumer mirror the parser's emission rule (body text only)."""
    log = logger or logging.getLogger(__name__)
    if DocumentConverter is None or PdfPipelineOptions is None or PdfFormatOption is None or InputFormat is None:
        log.warning("[Docling] layout-flow: local docling converter unavailable")
        return []
    try:
        pipeline_options = PdfPipelineOptions()
        pipeline_options.do_ocr = False  # layout+assembly only; scan_policy='never' equivalent
        conv = DocumentConverter(format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=pipeline_options)})
        if isinstance(src, (bytes, bytearray)):
            if DocumentStream is None:
                log.warning("[Docling] layout-flow: DocumentStream unavailable for bytes input")
                return []
            source = DocumentStream(name="layout_flow.pdf", stream=BytesIO(bytes(src)))
        else:
            source = str(src)
        doc = conv.convert(source).document
    except Exception:
        log.exception("[Docling] layout-flow convert failed; returning empty flow")
        return []

    iterate_items = getattr(doc, "iterate_items", None)
    if not callable(iterate_items):
        return []
    try:
        entries = list(iterate_items(traverse_pictures=True))
    except Exception:
        log.exception("[Docling] layout-flow: iterate_items failed; returning empty flow")
        return []

    flow: list[dict] = []
    for idx, entry in enumerate(entries):
        try:
            item = entry[0] if isinstance(entry, tuple) else entry
            label = getattr(item, "label", "")
            label = str(getattr(label, "value", label) or "").lower()
            bb = _extract_bbox_from_prov(item)
            flow.append(
                {
                    "flow_ord": idx,
                    "self_ref": str(getattr(item, "self_ref", "") or ""),
                    "label": label,
                    "parent": str(getattr(getattr(item, "parent", None), "cref", "") or ""),
                    "bbox": (bb.x0, bb.y0, bb.x1, bb.y1) if bb else None,
                    "page": int(bb.page_no) if bb else 0,
                }
            )
        except Exception:
            log.exception("[Docling] layout-flow: skipping unreadable item at index %d", idx)
    return flow


_ARTIFACT_RELATION_VERSION = 4


@dataclass(frozen=True)
class _ArtifactCompanion:
    text: str
    bbox: Optional[_BBox]
    relation: str
    boundary: Optional[dict] = None


def _text_item_key(item) -> Optional[tuple]:
    text = (getattr(item, "text", "") or "").strip()
    bb = _extract_bbox_from_prov(item)
    if bb is None and not text:
        return None
    if bb is None:
        return (None, text)
    return (bb.page_no, round(bb.x0, 2), round(bb.y0, 2), round(bb.x1, 2), round(bb.y1, 2), text[:80])


def _union_bbox(a: _BBox, b: _BBox) -> Optional[_BBox]:
    if a.page_no != b.page_no:
        return None
    x0 = min(a.x0, a.x1, b.x0, b.x1)
    x1 = max(a.x0, a.x1, b.x0, b.x1)
    lo_y = min(a.y0, a.y1, b.y0, b.y1)
    hi_y = max(a.y0, a.y1, b.y0, b.y1)
    if a.y0 <= a.y1:
        return _BBox(a.page_no, x0, lo_y, x1, hi_y)
    return _BBox(a.page_no, x0, hi_y, x1, lo_y)


def _is_preceding_table_header(header: _BBox, table: _BBox) -> bool:
    """Return True only when ``header`` is geometrically above ``table``.

    Docling PDF provenance uses a bottom-left origin.  The old symmetric gap
    test attached a label below a table to that preceding table; on catalog
    pages this shifted every herb name by one row.  Direction and column
    ownership are structural, so this deliberately has no pixel/word/character
    cutoff.
    """
    if header.page_no != table.page_no:
        return False
    header_center_y = (header.y0 + header.y1) / 2.0
    table_center_y = (table.y0 + table.y1) / 2.0
    if header_center_y <= table_center_y:
        return False
    table_left, table_right = sorted((table.x0, table.x1))
    header_center = (header.x0 + header.x1) / 2.0
    return table_left <= header_center <= table_right


def _is_above_table(header: _BBox, table: _BBox) -> bool:
    if header.page_no != table.page_no:
        return False
    return (header.y0 + header.y1) / 2.0 > (table.y0 + table.y1) / 2.0


def _linked_caption_ids(table_item, doc) -> set[int]:
    return {
        id(item)
        for ref in getattr(table_item, "captions", None) or []
        if (item := _resolve_docling_ref(ref, doc)) is not None
    }


def _is_adjacent_in_document_flow(doc, header_item, table_item) -> Optional[bool]:
    """Use Docling's reading order when the document exposes it.

    The relation is structural: only table-linked captions may occur between a
    section header and its table.  Returning ``None`` means the Docling version
    or a test double does not expose traversal order, so the caller uses the
    geometry-preserving fallback below.
    """
    iterator = getattr(doc, "iterate_items", None)
    if not callable(iterator):
        return None
    try:
        flow = [entry[0] if isinstance(entry, tuple) else entry for entry in iterator()]
        header_idx = next(idx for idx, item in enumerate(flow) if item is header_item)
        table_idx = next(idx for idx, item in enumerate(flow) if item is table_item)
    except (StopIteration, TypeError, ValueError):
        return None
    if header_idx >= table_idx:
        return False
    allowed = _linked_caption_ids(table_item, doc)
    return all(id(item) in allowed for item in flow[header_idx + 1 : table_idx])


def _has_intervening_body_item(doc, owner_item, table_item, header: _BBox, table: _BBox) -> bool:
    header_bottom = min(header.y0, header.y1)
    table_top = max(table.y0, table.y1)
    table_left, table_right = sorted((table.x0, table.x1))
    linked_caption_ids = _linked_caption_ids(table_item, doc)
    items = [*(getattr(doc, "texts", []) or []), *(getattr(doc, "tables", []) or []), *(getattr(doc, "pictures", []) or [])]
    for item in items:
        if item is owner_item:
            continue
        if item is table_item or id(item) in linked_caption_ids:
            continue
        parent_ref = getattr(getattr(item, "parent", None), "cref", "#/body")
        if parent_ref not in ("#/body", ""):
            continue
        bbox = _extract_bbox_from_prov(item)
        if bbox is None or bbox.page_no != table.page_no:
            continue
        center_y = (bbox.y0 + bbox.y1) / 2.0
        center_x = (bbox.x0 + bbox.x1) / 2.0
        if table_top < center_y < header_bottom and table_left <= center_x <= table_right:
            return True
    return False


def _resolve_docling_ref(ref, doc):
    if ref is None:
        return None
    if hasattr(ref, "resolve"):
        try:
            return ref.resolve(doc)
        except Exception:
            return None
    if getattr(ref, "text", None) is not None:
        return ref
    return None


def _structural_parent(item, doc):
    """List containers preserve section flow; artifact containers do not."""
    parent = getattr(item, "parent", None)
    seen = set()
    while parent is not None:
        ref = getattr(parent, "cref", None)
        if ref in seen:
            return None
        seen.add(ref)
        container = _resolve_docling_ref(parent, doc)
        if container is None or str(getattr(container, "label", "")) not in ("list", "ordered_list", "unordered_list"):
            return ref
        parent = getattr(container, "parent", None)
    return None


def _bounded_table_context(doc, flow, table_index, owner_bbox, table_bbox):
    """Retain a syntactically introduced subsection's trailing source blocks.

    These are display context, not reconstructed table cells. An explicit peer
    section boundary is required: an EOF, a new introduction, a different child
    artifact or cross-page/column flow cannot establish a complete local span.
    """
    table = flow[table_index]
    parent = _structural_parent(table, doc)
    owner_left, owner_right = sorted((owner_bbox.x0, owner_bbox.x1))
    table_left, table_right = sorted((table_bbox.x0, table_bbox.x1))
    if not owner_left <= table_left <= table_right <= owner_right:
        return []
    trailing = []
    for item in flow[table_index + 1:]:
        label = str(getattr(item, "label", "") or "")
        item_parent = _structural_parent(item, doc)
        if label == "section_header" and item_parent == parent:
            peer_bbox = _extract_bbox_from_prov(item)
            if trailing and peer_bbox and peer_bbox.page_no == table_bbox.page_no and len(getattr(item, "prov", []) or []) == 1:
                peer_top = max(peer_bbox.y0, peer_bbox.y1)
                context_bottom = min(min(c.bbox.y0, c.bbox.y1) for c in trailing)
                left, right = sorted((owner_bbox.x0, owner_bbox.x1))
                if peer_top <= context_bottom and left <= (peer_bbox.x0 + peer_bbox.x1) / 2 <= right:
                    trailing.append(_ArtifactCompanion(
                        "", _BBox(table_bbox.page_no, left, context_bottom, right, peer_top),
                        "introduced_subsection_extent",
                        {"rule": "exclusive_peer_heading_boundary", "table_ref": getattr(table, "self_ref", None),
                         "peer_ref": getattr(item, "self_ref", None), "page_no": peer_bbox.page_no,
                         "peer_bbox": [peer_bbox.x0, peer_bbox.y0, peer_bbox.x1, peer_bbox.y1]},
                    ))
                    return trailing
            return []
        text = (getattr(item, "text", "") or "").strip()
        bbox = _extract_bbox_from_prov(item)
        if (label not in ("text", "paragraph", "list_item") or item_parent != parent or not text
                or text.endswith((":", "：")) or bbox is None
                or bbox.page_no != table_bbox.page_no or len(getattr(item, "prov", []) or []) != 1):
            return []
        # Geometry only validates the already selected document-order span.
        left, right = sorted((owner_bbox.x0, owner_bbox.x1))
        if not (left <= min(bbox.x0, bbox.x1) <= max(bbox.x0, bbox.x1) <= right):
            return []
        if max(bbox.y0, bbox.y1) > min(table_bbox.y0, table_bbox.y1):
            return []
        trailing.append(_ArtifactCompanion(text, bbox, "introduced_subsection_context"))
    return []


def _absorbed_table_headers(doc) -> tuple[list[list[_ArtifactCompanion]], set[tuple]]:
    """Per-table additive structural display companions and caption skip keys.

    A table header belongs to the same Docling region as the table body.
    Captions linked on the Table item and structurally adjacent section headers
    above the table are absorbed so they are not emitted as their own vision
    regions. Reading-order adjacency owns the relation even when a heading is
    left-aligned outside a narrow table; geometry-only fallback still requires
    same-column ownership.
    """
    tables = list(getattr(doc, "tables", []) or [])
    extras: list[list[_ArtifactCompanion]] = [[] for _ in tables]
    skip: set[tuple] = set()
    table_bboxes: list[Optional[_BBox]] = [_extract_bbox_from_prov(tab) for tab in tables]

    for idx, tab in enumerate(tables):
        for ref in getattr(tab, "captions", None) or []:
            item = _resolve_docling_ref(ref, doc)
            if item is None:
                continue
            text = (getattr(item, "text", "") or "").strip()
            bb = _extract_bbox_from_prov(item)
            key = _text_item_key(item)
            if key:
                skip.add(key)
            if text:
                extras[idx].append(_ArtifactCompanion(text, bb, "linked_caption"))
        try:
            caption_text = tab.caption_text(doc=doc)
        except Exception:
            caption_text = ""
        if isinstance(caption_text, str) and caption_text.strip():
            if not any(caption_text.strip() == existing.text for existing in extras[idx]):
                extras[idx].append(_ArtifactCompanion(caption_text.strip(), None, "linked_caption"))

    for item in getattr(doc, "texts", []) or []:
        label = str(getattr(item, "label", "") or "")
        parent = getattr(item, "parent", "")
        ref = getattr(parent, "cref", "")
        # Picture captions stay R5 standalone sections. Table-linked captions
        # were already absorbed from tab.captions above.
        if label != "section_header":
            continue
        if ref not in ("#/body",):
            continue
        text = (getattr(item, "text", "") or "").strip()
        if not text:
            continue
        header_bb = _extract_bbox_from_prov(item)
        if header_bb is None:
            continue
        key = _text_item_key(item)
        if key and key in skip:
            continue
        candidates = []
        for idx, table_bb in enumerate(table_bboxes):
            if table_bb is None or not _is_above_table(header_bb, table_bb):
                continue
            adjacency = _is_adjacent_in_document_flow(doc, item, tables[idx])
            owns_table = (
                adjacency
                if adjacency is not None
                else _is_preceding_table_header(header_bb, table_bb)
                and not _has_intervening_body_item(doc, item, tables[idx], header_bb, table_bb)
            )
            if owns_table:
                candidates.append((idx, tables[idx], table_bb))
        # In bottom-left coordinates the closest table below has the greatest
        # top edge not exceeding the header's bottom edge.
        candidates.sort(key=lambda pair: max(pair[2].y0, pair[2].y1), reverse=True)
        if candidates:
            idx, _table, table_bb = candidates[0]
            if key:
                skip.add(key)
            extras[idx].append(_ArtifactCompanion(text, header_bb, "preceding_section_header"))
    # A colon is an explicit syntactic introduction, unlike plain proximity.
    # Keep the entire Docling paragraph/list item, including multi-line names.
    # One introduction may introduce several consecutive tables; it must not
    # absorb those tables into one canonical evidence item.
    iterator = getattr(doc, "iterate_items", None)
    if callable(iterator):
        try:
            flow = [entry[0] if isinstance(entry, tuple) else entry for entry in iterator()]
        except (TypeError, ValueError):
            flow = []
        table_indices = {id(table): idx for idx, table in enumerate(tables)}
        owner = None
        section_prefix = []
        for flow_index, item in enumerate(flow):
            if id(item) in table_indices:
                idx = table_indices[id(item)]
                if owner is not None:
                    owner_bbox = _extract_bbox_from_prov(owner)
                    table_bbox = table_bboxes[idx]
                    if (owner_bbox and table_bbox and _is_above_table(owner_bbox, table_bbox)
                            and len(getattr(owner, "prov", []) or []) == 1
                            and len(getattr(item, "prov", []) or []) == 1):
                        text = (getattr(owner, "text", "") or "").strip()
                        extras[idx].append(_ArtifactCompanion(text, owner_bbox, "introducing_paragraph"))
                        extras[idx].extend(_bounded_table_context(doc, flow, flow_index, owner_bbox, table_bbox))
                        # Do not skip the owner's independent text evidence:
                        # unlike an artifact caption, it remains a paragraph.
                    else:
                        logging.getLogger(__name__).info(
                            "Artifact companion unresolved: table=%s reason=owner_cross_page_or_invalid_geometry",
                            getattr(item, "self_ref", idx),
                        )
                elif len(section_prefix) > 1:
                    table_bbox = table_bboxes[idx]
                    parent = _structural_parent(item, doc)
                    bounds = [_extract_bbox_from_prov(block) for block in section_prefix]
                    if table_bbox and len(getattr(item, "prov", []) or []) == 1 and all(
                        bbox and _is_above_table(bbox, table_bbox)
                        and _structural_parent(block, doc) == parent
                        and len(getattr(block, "prov", []) or []) == 1
                        for block, bbox in zip(section_prefix, bounds)
                    ):
                        extras[idx].extend(
                            _ArtifactCompanion((getattr(block, "text", "") or "").strip(), bbox, "section_prefix")
                            for block, bbox in zip(section_prefix, bounds)
                        )
                section_prefix = []
                continue
            label = str(getattr(item, "label", "") or "")
            text = (getattr(item, "text", "") or "").strip()
            owner = item if label in ("text", "paragraph", "list_item") and text.endswith((":", "：")) else None
            if label == "section_header":
                section_prefix = [item]
            elif section_prefix and label in ("text", "paragraph", "list_item") and text:
                section_prefix.append(item)
            else:
                section_prefix = []
    # Explicit introduction spans retain section/list context across column
    # changes. Sibling artifacts are not merged: they can be alternatives.
    # The helper exposes sibling relationships, but they are not persisted or
    # rendered here until the product can distinguish candidate context.
    spans = introduced_artifact_spans(doc)
    for idx, table in enumerate(tables):
        span = spans.get(getattr(table, "self_ref", None))
        if not span:
            continue
        context = span["context"]
        context_keys = {_text_item_key(item) for item in context}
        retained = [c for c in extras[idx] if c.relation not in (
            "introducing_paragraph", "section_prefix", "preceding_section_header")]
        extras[idx] = [
            _ArtifactCompanion(
                (getattr(item, "text", "") or "").strip(),
                _extract_bbox_from_prov(item), "introduced_structural_context",
                {"rule": "explicit_introduction_context", "source_ref": getattr(item, "self_ref", None),
                 "table_ref": getattr(table, "self_ref", None)},
            ) for item in context
        ] + retained
        # These are independently valid text evidence, not absorbed captions.
        skip.difference_update(context_keys)
    return extras, skip


class DoclingParser(RAGFlowPdfParser):
    def __init__(self, docling_server_url: str = "", request_timeout: int = 600):
        self.logger = logging.getLogger(self.__class__.__name__)
        self.page_images: list[Image.Image] = []
        self.page_from = 0
        self.page_to = 10_000
        self.outlines = []
        self.docling_server_url = (docling_server_url or "").rstrip("/")
        self.request_timeout = request_timeout

    def _effective_server_url(self, docling_server_url: Optional[str] = None) -> str:
        return (docling_server_url or self.docling_server_url or "").rstrip("/") or (os.environ.get("DOCLING_SERVER_URL", "").rstrip("/"))

    @staticmethod
    def _is_invalid_input_error(exc: Exception) -> bool:
        message = str(exc).lower()
        return (
            "input document" in message and "is not valid" in message
        ) or "could not load document" in message

    def _convert_local_with_retries(
        self,
        converter,
        *,
        source_name: str,
        src_path: Path,
        effective_path: Path,
        binary_bytes: bytes | None,
        callback: Optional[Callable],
        page_range: tuple[int, int],
    ):
        attempts: list[tuple[str, object]] = [("primary-path", str(effective_path))]
        if effective_path != src_path:
            attempts.append(("original-path", str(src_path)))
        if binary_bytes is not None and DocumentStream is not None:
            attempts.append(
                (
                    "input-stream",
                    DocumentStream(name=source_name, stream=BytesIO(binary_bytes)),
                )
            )

        last_error = None
        for idx, (label, source) in enumerate(attempts):
            try:
                if idx > 0:
                    self.logger.warning(
                        "[Docling] retrying conversion via %s after invalid primary input for %s",
                        label,
                        source_name,
                    )
                    if callback:
                        callback(0.12, f"[Docling] Retrying conversion via {label}...")
                return converter.convert(source, page_range=page_range), label
            except Exception as exc:
                last_error = exc
                if not self._is_invalid_input_error(exc) or idx == len(attempts) - 1:
                    raise

        raise last_error

    def _resync_page_images_to_convert_source(
        self,
        convert_source: str,
        *,
        src_path: Path,
        effective_path: Path,
        binary_bytes: bytes | None,
        from_page: int,
        to_page: int,
    ) -> None:
        """Crops use ``page_images``; Docling bboxes come from ``convert()``.

        ``_convert_local_with_retries`` may fall back to the un-normalized PDF
        after landscape rewrite. ``__images__`` already ran on ``effective_path``.
        Cropping rotated rasters with original-orientation boxes is the 90°
        clockwise hover-crop bug. Re-render from the source convert actually used.
        """
        if convert_source == "primary-path":
            return
        if convert_source == "input-stream" and binary_bytes is not None:
            source = binary_bytes
        else:
            source = str(src_path)
        self.logger.warning(
            "[Docling] convert used %s; re-rendering page_images from the same source so crops match bboxes",
            convert_source,
        )
        self.__images__(source, zoomin=1, page_from=from_page, page_to=to_page)

    @staticmethod
    def _is_http_endpoint_valid(url: str, timeout: int = 5) -> bool:
        try:
            response = requests.head(url, timeout=timeout, allow_redirects=True)
            return response.status_code in [200, 301, 302, 307, 308]
        except Exception:
            try:
                response = requests.get(url, timeout=timeout, allow_redirects=True)
                return response.status_code in [200, 301, 302, 307, 308]
            except Exception:
                return False

    def check_installation(self, docling_server_url: Optional[str] = None) -> bool:
        server_url = self._effective_server_url(docling_server_url)
        if server_url:
            for path in ("/openapi.json", "/docs", "/v1/convert/source"):
                if self._is_http_endpoint_valid(f"{server_url}{path}", timeout=5):
                    return True
            self.logger.warning(f"[Docling] external server not reachable: {server_url}")
            return False

        if DocumentConverter is None:
            self.logger.warning("[Docling] 'docling' is not importable, please: pip install docling")
            return False
        try:
            _ = DocumentConverter()
            return True
        except Exception as e:
            self.logger.error(f"[Docling] init DocumentConverter failed: {e}")
            return False

    def __images__(self, fnm, zoomin: int = 1, page_from=0, page_to=MAXIMUM_PAGE_NUMBER, callback=None):
        self.page_from = page_from
        self.page_to = page_to
        bytes_io = None
        try:
            if not isinstance(fnm, (str, PathLike)):
                bytes_io = BytesIO(fnm)

            opener = pdfplumber.open(fnm) if isinstance(fnm, (str, PathLike)) else pdfplumber.open(bytes_io)
            with opener as pdf:
                pages = pdf.pages[page_from:page_to]
                self.page_images = [p.to_image(resolution=72 * zoomin, antialias=True).original for p in pages]
        except Exception as e:
            self.page_images = []
            self.logger.exception(e)
        finally:
            if bytes_io:
                bytes_io.close()

    def _relative_page_index(self, abs_page_index_0based: int) -> int:
        """Map an ABSOLUTE 0-based page index to the index into this task's
        ``page_images`` slice.

        ``page_images`` holds only the ``[page_from:page_to]`` slice for the
        current from_page/to_page task, while bbox/tag page numbers are absolute.
        Every site that indexes ``page_images`` MUST apply this single shift;
        callers still range-check the result before indexing (out-of-slice
        positions are dropped, not clamped). Keeping the shift in one place means
        an upstream rewrite of any crop method only re-attaches this one call.
        """
        return abs_page_index_0based - getattr(self, "page_from", 0)

    def _make_line_tag(self,bbox: _BBox) -> str:
        if bbox is None:
            return ""
        x0,x1, top, bott = bbox.x0, bbox.x1, bbox.y0, bbox.y1
        page_idx = self._relative_page_index(bbox.page_no - 1)
        if hasattr(self, "page_images") and self.page_images and 0 <= page_idx < len(self.page_images):
            _, page_height = self.page_images[page_idx].size
            top, bott = page_height-top ,page_height-bott
        return "@@{}\t{:.1f}\t{:.1f}\t{:.1f}\t{:.1f}##".format(
            bbox.page_no, x0,x1, top, bott
        )

    def _bbox_in_selected_page_range(self, bbox: Optional[_BBox]) -> bool:
        if bbox is None:
            return getattr(self, "page_from", 0) <= 0 and getattr(self, "page_to", 10_000) >= 10_000
        page_no = int(getattr(bbox, "page_no", 0) or 0)
        return getattr(self, "page_from", 0) < page_no <= getattr(self, "page_to", 10_000)

    @staticmethod
    def extract_positions(txt: str) -> list[tuple[list[int], float, float, float, float]]:
        poss = []
        for tag in re.findall(r"@@[0-9-]+\t[0-9.\t]+##", txt):
            pn, left, right, top, bottom = tag.strip("#").strip("@").split("\t")
            left, right, top, bottom = float(left), float(right), float(top), float(bottom)
            poss.append(([int(p) - 1 for p in pn.split("-")], left, right, top, bottom))
        return poss

    @staticmethod
    def _pixel_columns(left: float, right: float) -> tuple[int, int]:
        """Pixel columns [x0, x1) for a region, never empty: Docling can report a
        zero-width text bbox (l == r, e.g. a lone glyph), and int() truncation can
        collapse a sub-pixel width. Such a region is the one pixel column that
        contains it — the same rule ``cropout_docling_table`` applies — rather than
        a 0-wide crop that the fail-closed image encoder rejects, failing the task."""
        x0 = int(left)
        return x0, max(x0 + 1, int(right))

    def crop(self, text: str, ZM: int = 1, need_position: bool = False):
        imgs = []
        poss = self.extract_positions(text)
        if not poss:
            return (None, None) if need_position else None

        # extract_positions yields ABSOLUTE 0-based page indices (the @@page## tag
        # carries bbox.page_no), but self.page_images is the RELATIVE slice for this
        # from_page/to_page task. Shift to relative via _relative_page_index before
        # indexing — otherwise a paged task (e.g. pages 13~25, page_from=12) overruns
        # page_images and raises "list index out of range" at self.page_images[pns[0]]
        # below. The returned positions stay absolute via the existing
        # `pns[0] + self.page_from`. A page that still falls outside the slice
        # (degenerate/empty region) is dropped.
        page_count = len(getattr(self, "page_images", None) or [])
        rel_poss = []
        for pns, *rest in poss:
            rel = [self._relative_page_index(pn) for pn in pns]
            if rel and all(0 <= pn < page_count for pn in rel):
                rel_poss.append((rel, *rest))
        poss = rel_poss
        if not poss:
            return (None, None) if need_position else None

        GAP = 6
        pos = poss[0]
        poss.insert(0, ([pos[0][0]], pos[1], pos[2], max(0, pos[3] - 120), max(pos[3] - GAP, 0)))
        pos = poss[-1]
        poss.append(([pos[0][-1]], pos[1], pos[2], min(self.page_images[pos[0][-1]].size[1], pos[4] + GAP), min(self.page_images[pos[0][-1]].size[1], pos[4] + 120)))
        positions = []
        for ii, (pns, left, right, top, bottom) in enumerate(poss):
            if bottom <= top:
                bottom = top + 4
            img0 = self.page_images[pns[0]]
            x0, x1 = self._pixel_columns(left, right)
            y0, y1 = int(top), int(min(bottom, img0.size[1]))

            crop0 = img0.crop((x0, y0, x1, y1))
            imgs.append(crop0)
            if 0 < ii < len(poss) - 1:
                positions.append((pns[0] + self.page_from, x0, x1, y0, y1))
            remain_bottom = bottom - img0.size[1]
            for pn in pns[1:]:
                if remain_bottom <= 0:
                    break
                page = self.page_images[pn]
                x0, x1 = self._pixel_columns(left, right)
                y0, y1 = 0, int(min(remain_bottom, page.size[1]))
                cimgp = page.crop((x0, y0, x1, y1))
                imgs.append(cimgp)
                if 0 < ii < len(poss) - 1:
                    positions.append((pn + self.page_from, x0, x1, y0, y1))
                remain_bottom -= page.size[1]

        if not imgs:
            return (None, None) if need_position else None

        height = sum(i.size[1] + GAP for i in imgs)
        width = max(i.size[0] for i in imgs)
        pic = Image.new("RGB", (width, int(height)), (245, 245, 245))
        h = 0
        for ii, img in enumerate(imgs):
            if ii == 0 or ii + 1 == len(imgs):
                img = img.convert("RGBA")
                overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
                overlay.putalpha(128)
                img = Image.alpha_composite(img, overlay).convert("RGB")
            pic.paste(img, (0, int(h)))
            h += img.size[1] + GAP

        return (pic, positions) if need_position else pic

    @staticmethod
    def _flow_ord_by_self_ref(doc) -> dict[str, int]:
        """Artifact-enrichment reading-order walk (RFC §3a): map each item's
        Docling ``self_ref`` to its document flow ordinal, built from
        ``doc.iterate_items()`` — the ONLY reliable reading order that includes
        tables/pictures. Looked up by self_ref (never index-zipped against
        ``_iter_doc_items`` / ``doc.tables`` / ``doc.pictures``, which differ in
        order). Absent ``iterate_items`` -> empty map -> ordinals stay unset ->
        the doc is left ungrouped downstream, never mis-ordered.

        ``traverse_pictures=True`` is load-bearing: by default Docling skips a
        picture's children unless they are linked in ``picture.captions``, but
        ``_iter_doc_items`` emits EVERY caption. A caption Docling parents under a
        picture without linking it (e.g. a photo grid with one label per photo)
        would get no ordinal, and one ordinal-less chunk ungroups the whole doc."""
        flow_ord_by_ref: dict[str, int] = {}
        iterate_items = getattr(doc, "iterate_items", None)
        if callable(iterate_items):
            try:
                for idx, entry in enumerate(iterate_items(traverse_pictures=True)):
                    item = entry[0] if isinstance(entry, tuple) else entry
                    ref = str(getattr(item, "self_ref", "") or "")
                    if ref:
                        flow_ord_by_ref.setdefault(ref, idx)
            except Exception:
                logging.exception("docling: iterate_items flow-ord map failed; doc left ungrouped")
                return {}
        return flow_ord_by_ref

    def _iter_doc_items(self, doc, skip_keys: Optional[set] = None) -> Iterable[tuple[str, Any, Optional[_BBox], str, str]]:
        # NOTE: every yield here MUST be a 5-tuple
        # (typ, payload, bbox, label, self_ref) — R5 leg 2 widened the contract
        # to 4; the artifact-enrichment reading-order walk (RFC §3a) added the
        # Docling ``self_ref`` as a 5th element so ``_transfer_to_sections`` can
        # look up each item's flow ordinal in the ``iterate_items`` map WITHOUT
        # index-zipping (different order). ``_transfer_to_sections`` unpacks 5.
        # Formulas are yielded ONLY by the dedicated loop below (which matches
        # both "FORMULA" and "formula" labels); upstream #16645's inline
        # 3-tuple formula yield was folded in by the v0.26.3 merge and both
        # crashed the unpack and duplicated every equation.
        skip_keys = skip_keys or set()
        for t in getattr(doc, "texts", []):
            parent = getattr(t, "parent", "")
            ref = getattr(parent, "cref", "")
            label = getattr(t, "label", "")
            # R5 leg 2 (2026-07-03): captions were previously dropped entirely
            # (their parent is the picture, not #/body), so figure-caption text
            # never reached chunks or blocks. They now flow through with their
            # element label preserved. Table-linked captions and stub headers
            # are absorbed into the table region (skip_keys) so they are not
            # also emitted as their own structural vision crop.
            if (label in ("section_header", "text") and ref in ("#/body",)) or label in ("list_item", "caption"):
                key = _text_item_key(t)
                if key and key in skip_keys:
                    continue
                text = getattr(t, "text", "") or ""
                bbox = _extract_bbox_from_prov(t)
                yield (DoclingContentType.TEXT.value, text, bbox, str(label), str(getattr(t, "self_ref", "") or ""))

        for item in getattr(doc, "texts", []):
            # Docling labels formulas "FORMULA" (older) or "formula" (newer /
            # with do_formula_enrichment, #16645) depending on version; match
            # both and fall back to `orig` for the LaTeX source when `text`
            # is empty.
            if getattr(item, "label", "") in ("FORMULA", "formula"):
                text = getattr(item, "text", "") or getattr(item, "orig", "")
                bbox = _extract_bbox_from_prov(item)
                yield (DoclingContentType.EQUATION.value, text, bbox, "formula", str(getattr(item, "self_ref", "") or ""))

    def _transfer_to_sections(self, doc, parse_method: str, skip_keys: Optional[set] = None) -> list[tuple[str, ...]]:
        sections: list[tuple[str, ...]] = []
        # R5 leg 2: docling element labels, aligned index-for-index with the
        # returned sections. The section tuple shape is consumed by many
        # merge paths (strict 2-tuples in naive_merge), so labels travel on
        # the parser instance instead of widening the tuples.
        self.section_labels: list[str] = []
        # Artifact-enrichment reading-order walk (RFC §3a): document flow
        # ordinal + self_ref per section, again as instance-side parallel lists
        # (never widen the section tuple — naive_merge hard-unpacks it). The
        # flow-ord map is built from ``doc.iterate_items()`` (the ONLY reliable
        # reading order that includes tables/pictures) and looked up by
        # self_ref — never index-zipped against ``_iter_doc_items`` (different
        # order). Absent ``iterate_items`` -> ordinals stay None -> the doc is
        # left ungrouped downstream (missing-field rule), never mis-ordered.
        self.section_flow_ords: list = []
        self.section_self_refs: list[str] = []
        flow_ord_by_ref = self._flow_ord_by_self_ref(doc)
        for typ, payload, bbox, label, self_ref in self._iter_doc_items(doc, skip_keys=skip_keys):
            if not self._bbox_in_selected_page_range(bbox):
                continue
            if typ == DoclingContentType.TEXT.value:
                section = payload.strip()
                if not section:
                    continue
            elif typ == DoclingContentType.EQUATION.value:
                section = payload.strip()
                if not section:
                    continue
            else:
                continue

            tag = self._make_line_tag(bbox) if isinstance(bbox,_BBox) else ""
            if parse_method in {"manual", "pipeline"}:
                sections.append((section, typ, tag))
            elif parse_method == "paper":
                sections.append((section + tag, typ))
            else:
                sections.append((section, tag))
            self.section_labels.append(str(label or ""))
            self.section_self_refs.append(str(self_ref or ""))
            # None when this item is not in the iterate_items map -> the block
            # gets no flow ordinal -> ungrouped (never mis-ordered).
            self.section_flow_ords.append(flow_ord_by_ref.get(self_ref))
        return sections

    def cropout_docling_table(self, page_no: int, bbox: tuple[float, float, float, float], zoomin: int = 1, *, pixel_envelope: bool = False, exclusive_bottom: bool = False):
        if not getattr(self, "page_images", None):
            return None, ""

        idx = self._relative_page_index(page_no - 1)
        if idx < 0 or idx >= len(self.page_images):
            return None, ""

        page_img = self.page_images[idx]
        left, top, right, bott = bbox
        W, H = page_img.size
        # Layout boxes from an un-normalized (landscape) convert on a portrait
        # raster (or the reverse) crop a transposed window — the hover looks
        # 90° clockwise. Rotate the raster to the box's orientation first.
        need_w = max(left, right)
        if need_w > W + 1 and H >= W:
            page_img = page_img.rotate(90, expand=True)
            W, H = page_img.size
        elif max(top, bott) > H + 1 and W >= H:
            page_img = page_img.rotate(90, expand=True)
            W, H = page_img.size

        x0 = float(left)
        y0 = float(H - top)
        x1 = float(right)
        y1 = float(H - bott)

        x0, y0 = max(0.0, min(x0, W - 1)), max(0.0, min(y0, H - 1))
        x1, y1 = max(x0 + 1.0, min(x1, W)), max(y0 + 1.0, min(y1, H))

        try:
            pixel_box = ((math.floor(x0), math.floor(y0), math.ceil(x1), math.floor(y1) if exclusive_bottom else math.ceil(y1))
                         if pixel_envelope else (int(x0), int(y0), int(x1), int(y1)))
            crop = page_img.crop(pixel_box).convert("RGB")
        except Exception:
            return None, ""

        pos = (page_no - 1 if page_no > 0 else 0, x0, x1, y0, y1)
        return crop, [pos]

    def _bbox_position(self, bbox: _BBox):
        idx = self._relative_page_index(bbox.page_no - 1)
        if idx < 0 or idx >= len(self.page_images):
            return None
        height = self.page_images[idx].size[1]
        top = float(height - max(bbox.y0, bbox.y1))
        bottom = float(height - min(bbox.y0, bbox.y1))
        return (bbox.page_no - 1, float(min(bbox.x0, bbox.x1)), float(max(bbox.x0, bbox.x1)), top, bottom)

    def _transfer_to_tables(self, doc, extra_headers: Optional[list[list[_ArtifactCompanion]]] = None):
        tables = []
        extras = extra_headers or []
        # Artifact-enrichment reading-order walk (RFC §3a): flow ordinal per
        # table/picture, looked up by self_ref (same map as the section path).
        flow_ord_by_ref = self._flow_ord_by_self_ref(doc)
        for idx, tab in enumerate(getattr(doc, "tables", [])):
            img = None
            positions = ""
            bbox = _extract_bbox_from_prov(tab)
            display_bbox = bbox
            companions: list[_ArtifactCompanion] = []
            if idx < len(extras):
                companions = list(extras[idx])
                for companion in companions:
                    if display_bbox is not None and companion.bbox is not None:
                        unioned = _union_bbox(display_bbox, companion.bbox)
                        if unioned is not None:
                            display_bbox = unioned
            if not self._bbox_in_selected_page_range(bbox):
                continue
            if bbox:
                img, positions = self.cropout_docling_table(bbox.page_no, (bbox.x0, bbox.y0, bbox.x1, bbox.y1))
            display_img = None
            display_positions = list(positions or [])
            if bbox is not None and any(c.relation == "introduced_structural_context" for c in companions):
                # Disjoint source regions must never become a bounding rectangle
                # across columns: that would introduce unrelated page content.
                before = [c for c in companions if c.bbox and c.relation not in (
                    "introduced_subsection_context", "introduced_subsection_extent")]
                after = [c for c in companions if c.bbox and c.relation in (
                    "introduced_subsection_context", "introduced_subsection_extent")]
                source_regions = [(c.bbox, False) for c in before] + [(bbox, False)] + [
                    (c.bbox, c.relation == "introduced_subsection_extent") for c in after]
                source_positions = [p for region, _ in source_regions if (p := self._bbox_position(region))]
                if any(c.relation == "introduced_subsection_extent" for c in after):
                    # A previously proven continuous subsection includes pixels
                    # between OCR boxes through an exclusive peer boundary.
                    # Splitting those boxes would reintroduce truncated rows.
                    owner = next((c for c in reversed(before) if c.relation == "introduced_structural_context"), None)
                    if owner is None:
                        raise ValueError("Continuous artifact context has no source introduction")
                    owner_left, owner_right = sorted((owner.bbox.x0, owner.bbox.x1))
                    table_left, table_right = sorted((bbox.x0, bbox.x1))
                    if not owner_left <= table_left <= table_right <= owner_right:
                        raise ValueError("Continuous artifact context crosses source columns")
                    continuous = _union_bbox(owner.bbox, bbox)
                    for companion in after:
                        if continuous is None:
                            raise ValueError("Continuous artifact context crosses source pages")
                        continuous = _union_bbox(continuous, companion.bbox)
                    if continuous is None:
                        raise ValueError("Continuous artifact context crosses source pages")
                    source_regions = [(c.bbox, False) for c in before if c is not owner] + [(continuous, True)]
                panels = []
                for region, exclusive in source_regions:
                    panel, _ = self.cropout_docling_table(
                        region.page_no, (region.x0, region.y0, region.x1, region.y1),
                        pixel_envelope=True, exclusive_bottom=exclusive,
                    )
                    if panel is None:
                        raise ValueError(
                            f"Artifact context render failed for {getattr(tab, 'self_ref', idx)} "
                            f"on page {region.page_no}; refusing an incomplete display companion"
                        )
                    panels.append(panel)
                if panels:
                    display_img = Image.new("RGB", (max(p.width for p in panels), sum(p.height for p in panels)), "white")
                    offset = 0
                    for panel in panels:
                        display_img.paste(panel, (0, offset))
                        offset += panel.height
                    display_positions = source_positions
            elif display_bbox is not None and display_bbox != bbox:
                display_img, _ = self.cropout_docling_table(
                    display_bbox.page_no,
                    (display_bbox.x0, display_bbox.y0, display_bbox.x1, display_bbox.y1),
                    pixel_envelope=True,
                    exclusive_bottom=any(c.boundary for c in companions),
                )
                display_positions = [p for p in (
                    self._bbox_position(c.bbox) for c in companions
                    if c.bbox and c.relation not in ("introduced_subsection_context", "introduced_subsection_extent")
                ) if p]
                display_positions.extend(list(positions or []))
                display_positions.extend(p for p in (
                    self._bbox_position(c.bbox) for c in companions
                    if c.bbox and c.relation in ("introduced_subsection_context", "introduced_subsection_extent")
                ) if p)
            html = ""
            try:
                html = tab.export_to_html(doc=doc)
            except Exception:
                pass
            metadata = {
                "artifact_label": "\n".join(c.text for c in companions if c.text),
                "artifact_relation": "+".join(dict.fromkeys(c.relation for c in companions)),
                "artifact_relation_ver": _ARTIFACT_RELATION_VERSION,
                "artifact_boundary_json": json.dumps([c.boundary for c in companions if c.boundary], sort_keys=True),
                "display_image": display_img,
                "display_positions": display_positions,
            }
            # Invariant 160: Docling's layout model labels table-of-contents / back-of-book index
            # regions `document_index` (a TableItem). Keep that structure: navigation is a pointer,
            # never evidence, and retrieval excludes it by this field.
            _tab_label = getattr(tab, "label", "")
            if str(getattr(_tab_label, "value", _tab_label) or "").lower() == NAVIGATION_KIND_DOCUMENT_INDEX:
                metadata["navigation_kind"] = NAVIGATION_KIND_DOCUMENT_INDEX
            _tab_ref = str(getattr(tab, "self_ref", "") or "")
            if _tab_ref:
                metadata["docling_self_ref"] = _tab_ref
                _tab_flow_ord = flow_ord_by_ref.get(_tab_ref)
                if _tab_flow_ord is not None:
                    metadata["docling_flow_ord"] = _tab_flow_ord
            tables.append(((img, html), positions if positions else "", metadata))
        for pic in getattr(doc, "pictures", []):
            img = None
            positions = ""
            bbox = _extract_bbox_from_prov(pic)
            if not self._bbox_in_selected_page_range(bbox):
                continue
            if bbox:
                img, positions = self.cropout_docling_table(bbox.page_no, (bbox.x0, bbox.y0, bbox.x1, bbox.y1))
            captions = ""
            try:
                captions = pic.caption_text(doc=doc)
            except Exception:
                pass
            # RFC §3a: every picture now carries a metadata dict (was a 2-tuple)
            # so its reading-order ordinal reaches tokenize_table.
            # unpack_table_artifact already accepts 2- or 3-tuples.
            pic_metadata: dict = {}
            _pic_ref = str(getattr(pic, "self_ref", "") or "")
            if _pic_ref:
                pic_metadata["docling_self_ref"] = _pic_ref
                _pic_flow_ord = flow_ord_by_ref.get(_pic_ref)
                if _pic_flow_ord is not None:
                    pic_metadata["docling_flow_ord"] = _pic_flow_ord
            tables.append(((img, [captions]), positions if positions else "", pic_metadata))
        return tables

    @staticmethod
    def _sections_from_remote_text(text: str, parse_method: str) -> list[tuple[str, ...]]:
        txt = (text or "").strip()
        if not txt:
            return []
        if parse_method in {"manual", "pipeline"}:
            return [(txt, DoclingContentType.TEXT.value, "")]
        if parse_method == "paper":
            return [(txt, DoclingContentType.TEXT.value)]
        return [(txt, "")]

    @staticmethod
    def _extract_remote_document_entries(payload: Any) -> list[dict[str, Any]]:
        if not isinstance(payload, dict):
            return []
        if isinstance(payload.get("document"), dict):
            return [payload["document"]]
        if isinstance(payload.get("documents"), list):
            return [d for d in payload["documents"] if isinstance(d, dict)]
        if isinstance(payload.get("results"), list):
            docs = []
            for it in payload["results"]:
                if isinstance(it, dict):
                    if isinstance(it.get("document"), dict):
                        docs.append(it["document"])
                    elif isinstance(it.get("result"), dict):
                        docs.append(it["result"])
                    else:
                        docs.append(it)
            return docs
        return []

    @staticmethod
    def _looks_like_chunk_response(payload: Any) -> bool:
        """Return True iff ``payload`` looks like a chunking endpoint response.

        A chunk response is either a non-empty top-level list or a dict that
        carries a non-empty ``results`` or ``chunks`` list. A standard
        conversion response (``{"document": ..., "status": ...}``) does not
        match, so a server that silently ignored the ``do_chunking`` flag is
        correctly classified as standard even when the request payload asked
        for chunking.
        """
        if isinstance(payload, list):
            return bool(payload)
        if isinstance(payload, dict):
            for key in ("results", "chunks"):
                value = payload.get(key)
                if isinstance(value, list) and value:
                    return True
        return False

    def _parse_pdf_remote(
        self,
        filepath: str | PathLike[str],
        binary: BytesIO | bytes | None = None,
        callback: Optional[Callable] = None,
        *,
        from_page: int = 0,
        to_page: int = 10_000,
        parse_method: str = "raw",
        docling_server_url: Optional[str] = None,
        request_timeout: Optional[int] = None,
        ocr_resolution: Optional[OcrResolution] = None,
    ):
        self.page_from = from_page
        self.page_to = to_page
        server_url = self._effective_server_url(docling_server_url)
        if not server_url:
            raise RuntimeError("[Docling] DOCLING_SERVER_URL is not configured.")

        timeout = request_timeout or self.request_timeout
        if binary is not None:
            if isinstance(binary, (bytes, bytearray)):
                pdf_bytes = bytes(binary)
            else:
                pdf_bytes = bytes(binary.getbuffer())
        else:
            src_path = Path(filepath)
            if not src_path.exists():
                raise FileNotFoundError(f"PDF not found: {src_path}")
            with open(src_path, "rb") as f:
                pdf_bytes = f.read()

        if callback:
            callback(0.2, f"[Docling] Requesting external server: {server_url}")

        filename = Path(filepath).name or "input.pdf"
        b64 = base64.b64encode(pdf_bytes).decode("ascii")

        conversion_options = {
            "from_formats": ["pdf"],
            "to_formats": ["json", "md", "text"],
        }
        if ocr_resolution is not None:
            conversion_options.update(
                {
                    "do_ocr": ocr_resolution.do_ocr,
                    "force_ocr": ocr_resolution.force_full_page_ocr,
                }
            )
            if ocr_resolution.do_ocr:
                conversion_options.update(
                    {
                        # Docling Serve v1 still accepts this spelling; newer
                        # releases call the same selection an OCR preset.
                        "ocr_engine": "tesseract",
                        "ocr_lang": list(ocr_resolution.tesseract_languages),
                    }
                )

        # Standard payloads
        # Standard fallback payloads (no chunking)
        v1_payload_standard = {
            "options": dict(conversion_options),
            "sources": [{"kind": "file", "filename": filename, "base64_string": b64}],
        }
        v1alpha_payload_standard = {
            "options": dict(conversion_options),
            "file_sources": [{"filename": filename, "base64_string": b64}],
        }

        # --- NEW: Correct API Contract for Chunking ---
        chunking_opts = {
            **conversion_options,
            "do_chunking": True,
            "chunking_options": {
                "max_tokens": 512,
                "overlap": 50,
                "tokenizer": "sentencepiece",  # Required by Docling contract
            },
        }
        v1_payload_chunked = {
            "options": chunking_opts,
            "sources": [{"kind": "file", "filename": filename, "base64_string": b64}],
        }
        v1alpha_payload_chunked = {
            "options": chunking_opts,
            "file_sources": [{"filename": filename, "base64_string": b64}],
        }

        errors = []
        response_json = None
        is_chunked_response = False

        # Try chunked endpoints first, then fall back to standard if the server is older
        for endpoint, payload, chunk_flag in (
            ("/v1/convert/source", v1_payload_chunked, True),
            ("/v1alpha/convert/source", v1alpha_payload_chunked, True),
            ("/v1/convert/source", v1_payload_standard, False),
            ("/v1alpha/convert/source", v1alpha_payload_standard, False),
        ):
            try:
                resp = requests.post(
                    f"{server_url}{endpoint}",
                    json=payload,
                    timeout=timeout,
                )
                if resp.status_code < 300:
                    response_json = resp.json()
                    response_is_chunk = self._looks_like_chunk_response(response_json)
                    is_chunked_response = chunk_flag and response_is_chunk

                    if chunk_flag and response_is_chunk:
                        self.logger.info(f"[Docling] Successfully used native chunking on: {endpoint}")
                    elif chunk_flag:
                        self.logger.warning(f"[Docling] Server ignored chunking request on {endpoint}; treating response as standard conversion.")
                    else:
                        self.logger.info(f"[Docling] Chunking unavailable, fell back to standard: {endpoint}")
                    break

                # If chunking request is rejected (e.g., 422 Unprocessable Entity on older servers),
                # log it and let the loop naturally fall back to the standard payload.
                if chunk_flag:
                    self.logger.warning(f"[Docling] Server rejected chunking parameters: HTTP {resp.status_code}")
                    continue

                errors.append(f"{endpoint}: HTTP {resp.status_code} {resp.text[:300]}")

            except Exception as exc:
                self.logger.error(f"[Docling] Request error on {endpoint}: {exc}")
                errors.append(f"{endpoint}: {exc}")

        if response_json is None:
            raise RuntimeError("[Docling] remote convert failed: " + " | ".join(errors))
        if isinstance(response_json, dict) and "status" in response_json:
            _raise_unless_complete(response_json.get("status"), response_json.get("errors"), None, None)

        sections: list[tuple[str, ...]] = []
        tables = []

        # --- NEW: Handle Native Chunked Response ---
        if is_chunked_response:
            # The chunking endpoint returns an array of chunk items
            chunks = response_json if isinstance(response_json, list) else response_json.get("results", [])
            for chunk_data in chunks:
                if not isinstance(chunk_data, dict):
                    continue
                # Depending on the exact docling-serve spec, the text might be nested
                chunk_text = chunk_data.get("text", "")
                if not chunk_text and isinstance(chunk_data.get("chunk"), dict):
                    chunk_text = chunk_data["chunk"].get("text", "")

                if isinstance(chunk_text, str) and chunk_text.strip():
                    # Feed the pre-sliced chunks directly into RAGFlow's expected format
                    sections.extend(self._sections_from_remote_text(chunk_text, parse_method=parse_method))

            if callback:
                callback(0.95, f"[Docling] Native chunks received: {len(sections)}")
            if sections:
                return sections, tables

            self.logger.warning("[Docling] Native chunking returned no usable chunks; trying standard response parsing.")

        # --- FALLBACK: Standard RAGFlow parsing for older docling servers ---
        docs = self._extract_remote_document_entries(response_json)
        if not docs:
            raise RuntimeError("[Docling] remote response does not contain parsed documents.")

        for doc in docs:
            md = doc.get("md_content")
            txt = doc.get("text_content")
            if isinstance(md, str) and md.strip():
                sections.extend(self._sections_from_remote_text(md, parse_method=parse_method))
            elif isinstance(txt, str) and txt.strip():
                sections.extend(self._sections_from_remote_text(txt, parse_method=parse_method))

            json_content = doc.get("json_content")
            if isinstance(json_content, dict):
                md_fallback = json_content.get("md_content")
                if isinstance(md_fallback, str) and md_fallback.strip() and not sections:
                    sections.extend(self._sections_from_remote_text(md_fallback, parse_method=parse_method))

        if callback:
            callback(0.95, f"[Docling] Remote sections: {len(sections)}")
        return sections, tables

    def parse_pdf(
        self,
        filepath: str | PathLike[str],
        binary: BytesIO | bytes | None = None,
        callback: Optional[Callable] = None,
        *,
        from_page: int = 0,
        to_page: int = 10_000,
        output_dir: Optional[str] = None, 
        lang: Optional[str] = None,        
        method: str = "auto",             
        ocr_config: Optional[dict[str, Any]] = None,
        delete_output: bool = True,
        parse_method: str = "raw",
        docling_server_url: Optional[str] = None,
        request_timeout: Optional[int] = None,
    ):
        self.outlines = extract_pdf_outlines(binary if binary is not None else filepath)

        if not self.check_installation(docling_server_url=docling_server_url):
            raise RuntimeError("Docling not available, please install `docling`")

        # --- Materialize binary to a temp file if needed ---
        binary_bytes: bytes | None = None
        source_name = Path(filepath).name or "input.pdf"
        if binary is not None:
            tmpdir = Path(output_dir) if output_dir else Path.cwd() / ".docling_tmp"
            tmpdir.mkdir(parents=True, exist_ok=True)
            if isinstance(binary, (bytes, bytearray)):
                binary_bytes = bytes(binary)
            else:
                binary_bytes = binary.getvalue()
            name = source_name
            tmp_pdf = tmpdir / name
            with open(tmp_pdf, "wb") as f:
                f.write(binary_bytes)
            src_path = tmp_pdf
        else:
            src_path = Path(filepath)
            if not src_path.exists():
                raise FileNotFoundError(f"PDF not found: {src_path}")

        # --- Landscape normalization (applies to both local and remote paths) ---
        rotated_path = normalize_landscape_pages(src_path, self.logger)
        effective_path = rotated_path or src_path

        # OCR preflight reads page pixels but never mutates page_images or any
        # Docling provenance. Region detection/cropping below continues to use
        # the original rendered page slice and absolute Docling bounding boxes.
        self.page_from = from_page
        self.page_to = to_page
        try:
            self.__images__(str(effective_path), zoomin=1, page_from=from_page, page_to=to_page)
        except Exception as e:
            self.logger.warning(f"[Docling] render pages failed: {e}")

        try:
            ocr_resolution = resolve_ocr_language(
                pdf_path=effective_path,
                page_images=self.page_images,
                config=ocr_config,
                language_hint=lang,
                from_page=from_page,
                to_page=to_page,
            )
        except Exception:
            if binary is not None and delete_output:
                try:
                    Path(src_path).unlink(missing_ok=True)
                except Exception:
                    pass
            if rotated_path:
                try:
                    rotated_path.unlink(missing_ok=True)
                except Exception:
                    pass
            raise
        if callback:
            callback(
                0.08,
                "[Docling] OCR profile: "
                f"{ocr_resolution.language or 'disabled'} "
                f"via {ocr_resolution.source} "
                f"(confidence={ocr_resolution.confidence:.3f})",
            )

        server_url = self._effective_server_url(docling_server_url)
        if server_url:
            try:
                # Re-read the (possibly rotated) PDF bytes for the remote server
                effective_binary = effective_path.read_bytes()
                return self._parse_pdf_remote(
                    filepath=filepath,
                    binary=effective_binary,
                    callback=callback,
                    from_page=from_page,
                    to_page=to_page,
                    parse_method=parse_method,
                    docling_server_url=server_url,
                    request_timeout=request_timeout,
                    ocr_resolution=ocr_resolution,
                )
            finally:
                if binary is not None and delete_output:
                    try:
                        Path(src_path).unlink(missing_ok=True)
                    except Exception:
                        pass
                if rotated_path:
                    try:
                        rotated_path.unlink(missing_ok=True)
                    except Exception:
                        pass

        if callback:
            convert_msg = f"[Docling] Converting: {effective_path}"
            if effective_path != src_path:
                convert_msg += f" (normalized from {src_path})"
            callback(0.1, convert_msg)

        try:
            # Optional formula enrichment (#16645, env-gated). Guarded so a
            # differing docling version (the pipeline-options API is not stable
            # across releases) degrades to the default converter instead of
            # breaking the local parse path.
            do_formula_enrichment = os.environ.get("DOCLING_FORMULA_ENRICHMENT", "0").strip().lower() in ("1", "true", "yes", "on")
            try:
                pipeline_options = PdfPipelineOptions()
                pipeline_options.do_formula_enrichment = do_formula_enrichment
                pipeline_options.do_ocr = ocr_resolution.do_ocr
                if ocr_resolution.do_ocr:
                    if TesseractCliOcrOptions is None:
                        raise RuntimeError(
                            "Docling Tesseract CLI OCR options are unavailable."
                        )
                    pipeline_options.ocr_options = TesseractCliOcrOptions(
                        lang=list(ocr_resolution.tesseract_languages),
                        force_full_page_ocr=ocr_resolution.force_full_page_ocr,
                        tesseract_cmd=os.environ.get("TESSERACT_CMD", "tesseract"),
                    )
                conv = DocumentConverter(format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=pipeline_options)})
            except Exception as e:
                # Never fall back to Docling's default RapidOCR converter after
                # an OCR profile was explicitly or automatically resolved: that
                # is the original silent Chinese/English-only corruption.
                if ocr_resolution.do_ocr:
                    raise RuntimeError(
                        f"[Docling] configured OCR pipeline unavailable: {e}"
                    ) from e
                self.logger.warning(f"[Docling] formula-enrichment pipeline unavailable ({e}); using default converter")
                conv = DocumentConverter()
            # Convert ONLY this task's pages. Without page_range docling runs its
            # full pipeline (layout + OCR + tables) over the ENTIRE document and
            # _bbox_in_selected_page_range then discards everything outside the
            # task's window — with task_page_size=1 that is ~N whole-book converts
            # per N-page book (measured: 268s/task vs 0.3-5s with page_range on a
            # 447-page book). Docling's page_range is 1-based inclusive, so our
            # 0-based [from_page, to_page) maps to (from_page+1, to_page); an end
            # past the last page clamps safely, a start past it raises (fail-closed
            # — such a task indicates inconsistent task generation). page_no stays
            # ABSOLUTE under page_range, so the downstream bbox filter and
            # _relative_page_index seam are unchanged.
            conv_res, convert_source = self._convert_local_with_retries(
                conv,
                source_name=source_name,
                src_path=src_path,
                effective_path=effective_path,
                binary_bytes=binary_bytes,
                callback=callback,
                page_range=(from_page + 1, to_page),
            )
            self._resync_page_images_to_convert_source(
                convert_source,
                src_path=src_path,
                effective_path=effective_path,
                binary_bytes=binary_bytes,
                from_page=from_page,
                to_page=to_page,
            )
            _raise_unless_complete(getattr(conv_res, "status", None), getattr(conv_res, "errors", None), from_page, to_page)
            doc = conv_res.document
            if callback:
                callback(
                    0.7,
                    f"[Docling] Parsed doc: {getattr(doc, 'num_pages', 'n/a')} pages via {convert_source}",
                )

            extra_headers, skip_keys = _absorbed_table_headers(doc)
            sections = self._transfer_to_sections(doc, parse_method=parse_method, skip_keys=skip_keys)
            tables = self._transfer_to_tables(doc, extra_headers=extra_headers)

            if callback:
                callback(0.95, f"[Docling] Sections: {len(sections)}, Tables: {len(tables)}")
        finally:
            if binary is not None and delete_output:
                try:
                    Path(src_path).unlink(missing_ok=True)
                except Exception:
                    pass
            if rotated_path:
                try:
                    rotated_path.unlink(missing_ok=True)
                except Exception:
                    pass

        if callback:
            callback(0.8, "[Docling] Parsing done.")
        return sections, tables


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    parser = DoclingParser()
    print("Docling available:", parser.check_installation())
    sections, tables = parser.parse_pdf(filepath="test_docling/toc.pdf", binary=None)
    print(len(sections), len(tables))
