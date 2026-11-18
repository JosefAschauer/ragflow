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
"""Invariant 162: route explicit numbered-section references and keep a section's evidence together.

- `resolve_section_references`: a question span "<number> <words>" commits to the ONE outline bookmark
  whose whole title equals the words right after the number AND whose heading (unit or title) carries
  that number. None or several → not routed; the answer says so (rag/prompts/section_reference_unresolved.md).
- `assemble_section_groups`: a routed section first, then every selected chunk of an outlined document
  replaced — at its own rank — by the SPAN of the heading segments it intersects (invariant 201) as a GROUP of
  ordinary member chunks; a chunk an earlier group already placed still forms its span, adding only the members
  not yet in the package. kb_prompt emits a group whole or stops (`groups=`, invariant 231 D1(b)); completeness
  is reported per group, and every examined selection chunk leaves an outcome record (`Evidence trace [segments]`).
Every storage error is logged and reported as a status — never silently read as "no section".
A manifest's `anchor` is the RANKED chunk a group grew from; `ranked_score` / `ranked_by` are the group's score
(invariant 231, RFC §3). The anchor is unrelated to the bookmark→heading-unit anchoring in rag/utils/sections.py.
"""
from __future__ import annotations

import logging
from collections import Counter
from dataclasses import dataclass, field

from common import settings
from common.doc_store.doc_store_base import OrderByExpr
from common.misc_utils import thread_pool_exec
from common.token_utils import num_tokens_from_string
from api.db.services.evidence_units import NOT_SENT, ranked_score
from rag.nlp.search import Dealer, index_name
from rag.prompts.template import load_prompt
from rag.utils.sections import (
    SECTION_GROUP_KEY,
    HeadingUnit,
    Section,
    SectionReference,
    anchor_numbers,
    anchor_of,
    chunk_first_page,
    chunk_id,
    chunk_pages,
    chunk_units,
    closing_index,
    heading_key,
    numbered_section_refs,
    outline_nodes,
    owning_span,
    ownership_walk,
    section_members,
    section_pages,
)
from rag.utils.vision_rag import NAVIGATION_KIND_FIELD

_PAGE_BATCH = 256
# the ranked-chunk field set (display crops, artifact labels, vision scope, provenance) + flow order + the Docling
# blocks the heading units are read from (parsed once per row, never kept on the member dict)
_MEMBER_FIELDS = list(dict.fromkeys(["id", *Dealer._base_chunk_fields(), "chunk_order_int", "source_blocks_json"]))


class PageChunks:
    """Lazy, exhaustive per-document page cache: `.get(page)` returns every available source chunk COVERING `page`
    (any page of its `page_num_int`; derived artifacts and navigation excluded store-side) and `.units(chunk)` its
    heading units. A row is filed under each of its pages exactly once, by the call that fetched that page.
    Raises on storage errors."""

    def __init__(self, doc_id: str, *, tenant_ids: list[str], kb_ids: list[str]):
        self.doc_id = doc_id
        self._indexes = [index_name(tid) for tid in tenant_ids]
        self._kb_ids = kb_ids
        self._pages: dict[int, list[dict]] = {}
        self._units: dict[str, list[HeadingUnit]] = {}
        self.searches = 0  # store queries made, for the per-turn section-step log

    def prefetch(self, pages) -> None:
        missing = sorted({int(p) for p in pages if p is not None} - set(self._pages))
        if not missing:
            return
        data_store = settings.retriever.dataStore
        condition = {"doc_id": self.doc_id, "page_num_int": missing, "available_int": 1,
                     "must_not": {"exists": ["artifact_group_kind", "compile_kwd", NAVIGATION_KIND_FIELD]}}
        # Exhaustive: when the first window is full, re-query ONCE sized by the store's exact match count.
        # (Offset paging re-scrolls every match per window on the filter-only Qdrant path: 60 pages
        # took 13 s paged, one sized query the cost of one scroll.)
        self.searches += 1
        res = data_store.search(_MEMBER_FIELDS, [], condition, [], OrderByExpr(), 0, _PAGE_BATCH,
                                self._indexes, self._kb_ids)
        rows: dict[str, dict] = data_store.get_fields(res, _MEMBER_FIELDS) or {}
        total = int(data_store.get_total(res) or 0)
        if len(rows) >= _PAGE_BATCH and total > len(rows):
            self.searches += 1
            res = data_store.search(_MEMBER_FIELDS, [], condition, [], OrderByExpr(), 0, total,
                                    self._indexes, self._kb_ids)
            rows = data_store.get_fields(res, _MEMBER_FIELDS) or {}
            if len(rows) < total:
                raise RuntimeError(f"section page fetch for doc {self.doc_id} returned {len(rows)} of {total} chunks")
        # only this call's pages: a row spanning [p, q] is filed under each of them that this call fetched, once
        # (`chunk_pages` is distinct); the cache takes the pages only once every row converted (a failure caches
        # nothing)
        fetched: dict[int, list[dict]] = {page: [] for page in missing}
        units: dict[str, list[HeadingUnit]] = {}
        for cid, payload in rows.items():
            chunk = _as_chunk(cid, payload)
            # the heading units come from the stored blocks; the member dict keeps the ranked shape
            chunk["source_blocks_json"] = payload.get("source_blocks_json")
            units[cid] = chunk_units(chunk)
            del chunk["source_blocks_json"]
            for page in chunk_pages(chunk):
                if page in fetched:
                    fetched[page].append(chunk)
        self._pages.update(fetched)
        self._units.update(units)

    def __contains__(self, page) -> bool:
        """Whether `page` is cached (read-only: never fetches)."""
        return page is not None and int(page) in self._pages

    def get(self, page, default=None):
        if page is None:
            return []
        if int(page) not in self._pages:
            self.prefetch([page])
        return self._pages[int(page)]

    def units(self, chunk: dict) -> list[HeadingUnit]:
        """The heading units of a cached row (parsed once at fetch time); a dict not from this cache is read as
        a whole-chunk unit."""
        cached = self._units.get(chunk_id(chunk))
        return cached if cached is not None else chunk_units(chunk)


def _as_chunk(cid: str, payload: dict) -> dict:
    """A stored row in EXACTLY the shape retrieval gives a ranked chunk (the canonical builder: display
    crop, artifact label, vision scope, provenance), plus the stored order fields. Not ranked → scores 0."""
    row = dict(payload or {})
    for required in ("content_ltks", "content_with_weight", "kb_id"):
        row.setdefault(required, "")
    chunk = settings.retriever._build_ranked_chunk(cid, row, 0.0, 0.0, 0.0, None)
    chunk["id"] = cid
    for key in ("page_num_int", "chunk_order_int", "top_int"):
        if key in row:
            chunk[key] = row[key]
    return chunk


@dataclass
class OutlinedDoc:
    doc_id: str
    name: str
    nodes: list[dict]
    pages: PageChunks


class OutlineCatalog:
    """Page-bearing outlines of the candidate documents, loaded once per turn."""

    def __init__(self, *, tenant_ids: list[str], kb_ids: list[str]):
        self.tenant_ids, self.kb_ids = tenant_ids, kb_ids
        self._docs: dict[str, OutlinedDoc | None] = {}

    def get(self, doc_id: str) -> OutlinedDoc | None:
        if doc_id not in self._docs:
            from api.db.services.doc_metadata_service import DocMetadataService
            from api.db.services.document_service import DocumentService

            nodes = outline_nodes(DocMetadataService.get_document_metadata_or_raise(doc_id).get("outline"))
            if nodes is None:
                self._docs[doc_id] = None
            else:
                ok, doc = DocumentService.get_by_id(doc_id)
                self._docs[doc_id] = OutlinedDoc(doc_id, doc.name if ok else doc_id, nodes,
                                                 PageChunks(doc_id, tenant_ids=self.tenant_ids, kb_ids=self.kb_ids))
        return self._docs[doc_id]

    def page_searches(self) -> int:
        """Page-chunk store queries made so far this turn, over every loaded document."""
        return sum(doc.pages.searches for doc in self._docs.values() if doc is not None)


@dataclass
class ReferenceResolution:
    reference: SectionReference
    status: str                     # routed | no_match | ambiguous | error | unresolved:<reason>
    section: Section | None = None
    doc_name: str = ""
    candidates: list[str] = field(default_factory=list)

    @property
    def routed(self) -> bool:
        return self.status == "routed"


def _candidate_doc_ids(kb_ids: list[str], doc_ids: list[str] | None) -> list[str]:
    if doc_ids is not None:  # an explicit scope, even an empty one, is honoured exactly as retrieval does
        return list(doc_ids)
    from api.db.services.document_service import DocumentService

    return [row["id"] for row in DocumentService.get_all_doc_ids_by_kb_ids(kb_ids)]


def resolve_references_sync(question_texts: list[str], catalog: OutlineCatalog, doc_ids: list[str] | None) -> list[ReferenceResolution]:
    refs = numbered_section_refs(*question_texts)
    if not refs:
        return []
    outlined: list[OutlinedDoc] = []
    not_routable, errored = 0, []
    try:
        candidate_doc_ids = _candidate_doc_ids(catalog.kb_ids, doc_ids)
    except Exception:
        logging.exception("section routing (invariant 162): listing the dialog's documents failed")
        return [ReferenceResolution(ref, "error") for ref in refs if ref.dotted]
    for doc_id in candidate_doc_ids:
        try:
            doc = catalog.get(doc_id)
        except Exception:
            logging.exception("section routing (invariant 162): outline read failed for doc %s", doc_id)
            errored.append(doc_id)
            continue
        if doc is None:
            not_routable += 1
        else:
            outlined.append(doc)
    results = []
    for ref in refs:
        candidates = [(doc, i) for doc in outlined for i, node in enumerate(doc.nodes)
                      if heading_key(node.get("title")) in ref.prefix_keys]
        if not candidates and not ref.dotted:
            continue  # a plain number with no heading of that title anywhere is not a section reference
        confirmed = []
        try:
            for doc, i in candidates:
                anchor = anchor_of(doc.nodes, i, doc.pages)
                if anchor is not None and ref.number in anchor_numbers(doc.nodes[i], anchor):
                    confirmed.append((doc, i))
        except Exception:
            logging.exception("section routing (invariant 162): heading confirmation failed for %r", ref.text)
            results.append(ReferenceResolution(ref, "error"))
            continue
        if confirmed:
            # the most specific whole title wins: "5.1 Decoctions Preparation" names that heading, not a
            # "5.1 Decoctions" elsewhere whose title is only a prefix of the question's words
            longest = max(len(heading_key(doc.nodes[i].get("title"))) for doc, i in confirmed)
            confirmed = [(doc, i) for doc, i in confirmed if len(heading_key(doc.nodes[i].get("title"))) == longest]
        labels = [f"{doc.name} › {doc.nodes[i].get('title')}" for doc, i in confirmed]
        if errored:
            # an unreadable document may hold (another) match: uniqueness cannot be established
            results.append(ReferenceResolution(ref, "error", candidates=labels))
            continue
        if len(confirmed) != 1:
            results.append(ReferenceResolution(ref, "ambiguous" if confirmed else "no_match", candidates=labels))
            continue
        doc, i = confirmed[0]
        try:
            bounds = section_pages(doc.nodes, i, whole_section=True)
            if bounds:
                doc.pages.prefetch(range(bounds[0], bounds[1] + 1))
            section = section_members(doc.doc_id, doc.nodes, i, doc.pages, whole_section=True, number=ref.number)
        except Exception:
            logging.exception("section routing (invariant 162): member fetch failed for %r", ref.text)
            results.append(ReferenceResolution(ref, "error", doc_name=doc.name, candidates=labels))
            continue
        status = "routed" if section.status == "resolved" else section.status
        results.append(ReferenceResolution(ref, status, section=section, doc_name=doc.name, candidates=labels))
    logging.info(
        "Section routing (invariant 162): refs=%s outlined_docs=%d not_routable_docs=%d → %s",
        [r.text for r in refs], len(outlined), not_routable,
        [{"ref": r.reference.text, "status": r.status, "doc": r.doc_name, "candidates": r.candidates,
          "members": len(r.section.members) if r.section else 0} for r in results],
    )
    return results


async def resolve_section_references(question_texts: list[str], catalog: OutlineCatalog,
                                     doc_ids: list[str] | None = None) -> list[ReferenceResolution]:
    if not catalog.kb_ids or not numbered_section_refs(*question_texts):
        return []
    return await thread_pool_exec(resolve_references_sync, question_texts, catalog, doc_ids)


def _group_id(section: Section) -> str:
    first, last = section.span if section.span is not None else (section.node_ord, section.node_ord)
    return f"section:{section.doc_id}:{first}" if first == last else f"section:{section.doc_id}:{first}-{last}"


def _manifest(section: Section, *, routed: bool, anchor: str | None) -> dict:
    return {
        "id": _group_id(section), "doc_id": section.doc_id, "title": section.title, "number": section.number,
        "routed": routed, "anchor": anchor, "expected": section.member_ids,
        "span": list(section.span) if section.span is not None else None, "end_ord": section.end_ord,
    }


def assemble_groups_sync(candidates: list[dict], resolutions: list[ReferenceResolution],
                         catalog: OutlineCatalog, group_selected: bool = True) -> tuple[list[dict], list[dict], list[dict]]:
    package: list[dict] = []
    manifests: list[dict] = []
    outcomes: list[dict] = []
    placed: set[str] = set()
    group_of: dict[str, str] = {}   # chunk id → the group that placed it

    def place_group(section: Section, *, routed: bool, anchor: dict | None) -> str:
        manifest = _manifest(section, routed=routed, anchor=chunk_id(anchor) if anchor else None)
        gid = manifest["id"]
        members = []
        for member in section.members:
            mid = chunk_id(member)
            if mid in placed:
                continue  # already in the package (an earlier group or ranked chunk) — not repeated
            chunk = anchor if anchor is not None and mid == chunk_id(anchor) else dict(member)
            chunk[SECTION_GROUP_KEY] = gid
            members.append(chunk)
            placed.add(mid)
            group_of[mid] = gid
        manifest["members"] = [chunk_id(c) for c in members]
        # invariant 231 (RFC §3): the unit's score is its best RANKED owned member, read from the candidates
        manifest["ranked_score"], manifest["ranked_by"] = ranked_score(candidates, manifest["members"])
        manifests.append(manifest)
        package.extend(members)
        return gid

    for res in resolutions:
        if res.routed and res.section is not None and _group_id(res.section) not in {m["id"] for m in manifests}:
            place_group(res.section, routed=True, anchor=None)

    segment_cache: dict[tuple[str, int, int], Section] = {}
    coverage: dict[str, _WalkCoverage] = {}
    searches_before = catalog.page_searches() if group_selected else 0
    if group_selected:
        _prefetch_segment_pages(candidates, catalog)
    for chunk in candidates:
        cid = chunk_id(chunk)
        doc_id = str(chunk.get("doc_id") or "")
        section = None
        outcome = None
        try:
            doc = catalog.get(doc_id) if doc_id and group_selected else None
        except Exception:
            logging.exception("section groups (invariant 162): outline lookup failed for chunk %s; kept alone", cid)
            doc, outcome = None, {"status": "error"}
        if doc is None and outcome is None:
            if cid and cid in placed:
                continue
            chunk.pop(SECTION_GROUP_KEY, None)
            package.append(chunk)
            if cid:
                placed.add(cid)
            continue
        if outcome is None:
            try:
                page = chunk_first_page(chunk)
                # a RANKED chunk carries no flow ordinal: its stored row (same id, same first page) supplies the
                # order and the heading units
                stored = next((c for c in doc.pages.get(page) if chunk_id(c) == cid), None) if page is not None else None
                if stored is None:
                    outcome = {"status": "no_stored_row"}
                else:
                    walk = coverage.setdefault(doc_id, _WalkCoverage(doc))
                    span = owning_span(doc.nodes, stored, walk.reading(chunk_pages(stored)[-1]))
                    if span is None:
                        outcome = {"status": "no_owner"}
                    else:
                        first, last = span
                        key = (doc_id, first, last)
                        if key not in segment_cache:
                            bounds = section_pages(doc.nodes, first, whole_section=False, last_index=last)
                            if bounds and not (_closing_known_unanchored(doc, first) or _closing_known_unanchored(doc, last)):
                                doc.pages.prefetch(range(bounds[0], bounds[1] + 1))
                            segment_cache[key] = section_members(doc_id, doc.nodes, first, doc.pages,
                                                                 whole_section=False, last_index=last)
                        section = segment_cache[key]
                        outcome = {"status": section.status, "span": list(section.span)}
            except Exception:
                logging.exception("section groups (invariant 162): segment lookup failed for chunk %s; kept alone", cid)
                section, outcome = None, {"status": "error"}
        record = {"chunk": cid, "doc_id": doc_id, "status": outcome["status"], "group": None,
                  "span": outcome.get("span"), "member_of": group_of.get(cid)}
        if section is not None and section.status == "resolved" and cid in section.member_ids:
            if cid in placed:
                # an earlier group holds the chunk: its own span still forms, with the members not yet placed;
                # nothing new to place → no manifest (the earlier same-span group already has every member)
                if any(chunk_id(m) not in placed for m in section.members):
                    record.update(status="grouped", group=place_group(section, routed=False, anchor=None))
                else:
                    record["status"] = "member_of"
            else:
                record.update(status="grouped", group=place_group(section, routed=False, anchor=chunk))
            outcomes.append(record)
            continue
        outcomes.append(record)
        if cid and cid in placed:
            continue
        chunk.pop(SECTION_GROUP_KEY, None)
        package.append(chunk)
        if cid:
            placed.add(cid)
    if group_selected:
        logging.info("Section groups (invariant 162): walk coverage prefetches=%d pages=%d; page searches=%d "
                     "over %d walked docs; outcomes=%s", sum(w.calls for w in coverage.values()),
                     sum(w.pages for w in coverage.values()), catalog.page_searches() - searches_before, len(coverage),
                     dict(Counter(o["status"] for o in outcomes)))
    return package, manifests, outcomes


class _WalkCoverage:
    """The ownership walk's page reads for ONE document. A cache miss fetches, in one query, the next N
    uncached bookmark pages in the walk's own visiting order (`ownership_walk`), N = 1, 2, 4, … per
    successive miss of ONE walk: about log2(k)+1 queries for a walk over k uncached bookmark pages, at most
    twice the pages that walk reads. A failed fetch is logged once; the document then reads plainly
    (`PageChunks.get`, one page per miss). Pages a fetch adds never change a cached page (`prefetch`)."""

    def __init__(self, doc: OutlinedDoc):
        self.doc = doc
        self.batch = 1
        self.failed = False
        self.calls = 0
        self.pages = 0
        self._order: list[int] = []

    def reading(self, page: int) -> _WalkCoverage:
        """This reader for the walk of a chunk ending on `page`: its visiting order, and doubling from one."""
        order: list[int] = []
        try:
            for index in ownership_walk(self.doc.nodes, page):
                order.append(int(self.doc.nodes[index]["page"]))
        except (TypeError, ValueError):
            pass  # a bookmark page that is not a number: the walk itself fails there, never reads beyond it
        self._order = list(dict.fromkeys(order))
        self.batch = 1
        return self

    def get(self, page, default=None):
        pages = self.doc.pages
        if page is not None and page not in pages and not self.failed:
            ahead = [p for p in self._order if p != int(page) and p not in pages]
            wanted = [int(page), *ahead[:self.batch - 1]]
            self.batch *= 2  # the attempt counts before it runs: a failure is not retried
            self.calls += 1
            self.pages += len(wanted)
            try:
                pages.prefetch(wanted)
            except Exception:
                self.failed = True
                logging.exception("section groups (invariant 162): walk coverage failed for doc %s; "
                                  "reading its pages one at a time", self.doc.doc_id)
        return pages.get(page, default)

    def units(self, chunk: dict) -> list[HeadingUnit]:
        return getattr(self.doc.pages, "units", chunk_units)(chunk)


def _closing_known_unanchored(doc: OutlinedDoc, index: int) -> bool:
    """The segment's closing bookmark sits on a cached page and has no heading unit: `section_members`
    reports the segment unresolved before reading its range, so the range need not be fetched."""
    end = closing_index(doc.nodes, index, whole_section=False)
    if end is None or not doc.nodes[end].get("page"):
        return False
    return int(doc.nodes[end]["page"]) in doc.pages and anchor_of(doc.nodes, end, doc.pages) is None


def _prefetch_segment_pages(candidates: list[dict], catalog: OutlineCatalog) -> None:
    """One store query per outlined document for all its selected chunks: each chunk's pages widened to the
    nearest bookmark pages before its first and after its last page (where its owning heading and closing
    heading sit). Pages the walk still needs later are fetched lazily."""
    pages_by_doc: dict[str, set[tuple[int, int]]] = {}
    for chunk in candidates:
        doc_id, pages = str(chunk.get("doc_id") or ""), chunk_pages(chunk)
        if doc_id and pages:
            pages_by_doc.setdefault(doc_id, set()).add((pages[0], pages[-1]))
    for doc_id, spans in pages_by_doc.items():
        try:
            doc = catalog.get(doc_id)
            if doc is None:
                continue
            node_pages = sorted({int(n["page"]) for n in doc.nodes if n.get("page")})
            wanted: set[int] = set()
            for first, last in spans:
                lo = max((p for p in node_pages if p <= first), default=first)
                hi = min((p for p in node_pages if p > last), default=last)
                wanted.update(range(lo, hi + 1))
            doc.pages.prefetch(wanted)
        except Exception:
            logging.exception("section groups (invariant 162): page prefetch failed for doc %s", doc_id)


async def assemble_section_groups(candidates: list[dict], resolutions: list[ReferenceResolution],
                                  catalog: OutlineCatalog, *, group_selected: bool = True) -> tuple[list[dict], list[dict], list[dict]]:
    """`group_selected=False` (a catalog turn): only routed sections become groups. Returns the package, the
    group manifests and one outcome record per examined selection chunk (invariant 201)."""
    return await thread_pool_exec(assemble_groups_sync, candidates, resolutions, catalog, group_selected)


def unresolved_reference_items(resolutions: list[ReferenceResolution], completeness: list[dict] | None) -> list[dict]:
    """What the answer must state (operator rule): every section reference not routed, and every routed
    section whose group did not reach the prompt whole. `completeness=None` → the worst case (every routed
    group incomplete), which is what the token reserve is sized on BEFORE kb_prompt runs."""
    items = []
    by_group = {c["id"]: c for c in (completeness or [])}
    for res in resolutions:
        if not res.routed:
            status = res.status if res.status in ("no_match", "ambiguous", "error") else "unresolved"
            items.append({"reference": res.reference.text, "status": status, "candidates": res.candidates})
            continue
        report = by_group.get(_group_id(res.section)) if completeness is not None else None
        if completeness is None or report is None or report["status"] != "complete":
            # the worst case (completeness=None) renders the LONGEST status, so the reserve bounds every note
            # (invariant 231 S-C review F3: "incomplete" is shorter than "over_budget")
            status = "over_budget" if completeness is None or (report or {}).get("emission") == NOT_SENT else "incomplete"
            items.append({"reference": res.reference.text, "status": status, "candidates": res.candidates})
    return items


def render_unresolved_note(items: list[dict]) -> str:
    from rag.prompts.generator import PROMPT_JINJA_ENV

    if not items:
        return ""
    return "\n\n" + PROMPT_JINJA_ENV.from_string(load_prompt("section_reference_unresolved")).render(references=items).strip()


def render_unresolved_reply(items: list[dict]) -> str:
    from rag.prompts.generator import PROMPT_JINJA_ENV

    items = [item for item in items if item["status"] in ("no_match", "ambiguous", "error", "unresolved")]
    if not items:
        return ""
    return PROMPT_JINJA_ENV.from_string(load_prompt("section_reference_unresolved_reply")).render(references=items).strip()


_TEXT_STAGES = ("assembled", "planned", "submitted", "kept")
_MEMBER_OVERSIZED = "unit:member_oversized"  # grounding_fragments.MEMBER_OVERSIZED


def _unit_label(unit, package: list[dict], manifests_by_id: dict) -> str:
    manifest = manifests_by_id.get(unit.id)
    if manifest is not None:
        title = manifest.get("title") or unit.id
        return f"{title} ({manifest['number']})" if manifest.get("number") else title
    chunk = package[unit.indices[0]] if unit.indices and unit.indices[0] < len(package) else {}
    name = chunk.get("docnm_kwd") or chunk.get("doc_id") or unit.id
    page = chunk_first_page(chunk)
    page = chunk.get("page_num") if page is None else page
    return f"{name}, page {page}" if page is not None else str(name)


_IMAGE_STAGES = ("admitted", "submitted")


def member_image_states(record, specs, admitted) -> dict[int, str]:
    """Per package member, the first image coverage it missed (review F4, RFC §8: visual completeness by member):
    `admitted` when one of its enumerated specs was not admitted (admission returns the enumerated spec objects, so
    identity tells) or was admitted and failed to load; `submitted` when an admitted spec was planned but not sent.
    A spec names the members it shows (`members`, else its `chunk_index`); spec ids in the record index `admitted`."""
    out: dict[int, str] = {}

    def mark(spec, stage):
        members = spec.get("members") or ([spec["chunk_index"]] if spec.get("chunk_index") is not None else [])
        for m in members:
            if m not in out or _IMAGE_STAGES.index(stage) < _IMAGE_STAGES.index(out[m]):
                out[m] = stage

    kept = {id(spec) for spec in admitted or ()}
    for spec in specs or ():
        if isinstance(spec, dict) and id(spec) not in kept:
            mark(spec, "admitted")
    for unit_delivery in (record.units.values() if record is not None else ()):
        for sid, _cause in unit_delivery.images_not_admitted:
            if 0 <= sid < len(admitted):
                mark(admitted[sid], "admitted")
        for sid in unit_delivery.planned_specs - unit_delivery.submitted_specs:
            if 0 <= sid < len(admitted):
                mark(admitted[sid], "submitted")
    return out


def unit_labels(units, package: list[dict], manifests: list[dict] | None) -> dict[str, str]:
    """How the note and the reply suffixes name a unit: a group by its title (number), a chunk by document and page."""
    manifests_by_id = {str(m["id"]): m for m in manifests or []}
    return {u.id: _unit_label(u, package, manifests_by_id) for u in units}


def delivery_unit_items(record, units, package: list[dict], manifests: list[dict] | None, *,
                        not_admitted=(), not_sent=(), partial: str | None = None,
                        kept_status: dict[int, str] | None = None,
                        member_images: dict[int, str] | None = None) -> list[dict]:
    """RFC §8 T6/T7 (invariant 231, S-C C2f): one item per unit that did not reach the answer whole, read from the
    route's `DeliveryRecord` (never a trace sink). Text is measured over the unit's expected span (the invariant 201
    span, unioned over whichever unit delivered a member): the first coverage missed, `assembled` (an expected member
    is not in the package) → `planned` → `submitted`; with `kept_status` (R3) the condensed prompt's kept status
    replaces the grounder coverage (`kept`). Images: `admitted` (the unit's specs were not admitted, only partly
    admitted — `partial`, the single call's cut unit — or some failed to load) → `submitted`; an expected member
    another unit owns contributes its own member-level state (`member_images`, from `member_image_states`), so the
    expected-span union holds for images as for text. Input-delivery failures carry their cause and whether stored text stands in for them (on
    R3 the grounder's text failures are not the answer's input: only G28's `unit:not_sent` is reported)."""
    manifests_by_id = {str(m["id"]): m for m in manifests or []}
    position: dict[str, int] = {}
    for index, chunk in enumerate(package):
        position.setdefault(chunk_id(chunk), index)
    member_delivery = {}
    for unit_delivery in (record.units.values() if record is not None else ()):
        member_delivery.update(unit_delivery.members)
    not_admitted, not_sent = set(not_admitted or ()), set(not_sent or ())
    items = []
    for unit in units:
        stages = []
        for member in unit.expected_ids or unit.member_ids:
            index = position.get(member)
            if index is None:
                stages.append("assembled")
            elif kept_status is not None:
                if kept_status.get(index) in (NOT_SENT, "in_answer_prompt_trimmed"):
                    stages.append("kept")
            elif record is not None:
                md = member_delivery.get(index)
                if md is None:
                    stages.append("planned")
                elif md.positions and len(md.planned) < md.positions:
                    stages.append("planned")
                elif md.submitted != md.planned:
                    stages.append("submitted")
        text = min(stages, key=_TEXT_STAGES.index) if stages else None
        unit_delivery = record.units.get(unit.id) if record is not None else None
        causes: dict[str, bool] = {}
        images = None
        if unit.id in not_admitted:
            images = "admitted"
            causes["unit:images_not_admitted"] = False
        elif unit.id == partial:  # the single call admitted only part of its images (G10b; review F1)
            images = "admitted"
            causes["unit:images_partial"] = False
        elif unit_delivery is not None and unit_delivery.images_not_admitted:
            images = "admitted"
            causes["unit:images_partial" if unit_delivery.submitted_specs else "unit:images_not_admitted"] = False
        elif unit_delivery is not None and unit_delivery.planned_specs - unit_delivery.submitted_specs:
            images = "submitted"
        # review F4: an expected member another unit owns (an overlap span) brings its own image state, by member
        foreign = [member_images[i] for i in (position.get(mid) for mid in unit.expected_ids or unit.member_ids)
                   if i is not None and i not in unit.indices and i in (member_images or {})]
        if foreign:
            stage = min(foreign, key=_IMAGE_STAGES.index)
            if images is None or _IMAGE_STAGES.index(stage) < _IMAGE_STAGES.index(images):
                images = stage
            causes.setdefault("unit:images_partial", False)
        grounder_failures = record.input_delivery_failures if record is not None and kept_status is None else ()
        for failure_unit, member, _run, cause in grounder_failures:
            if failure_unit == unit.id:
                md = member_delivery.get(member)
                causes[cause] = causes.get(cause, False) or bool(md is not None and md.unplanned_runs)
        if unit.id in not_sent or (kept_status is not None and any(
                kept_status.get(i) == NOT_SENT for i in unit.indices)):
            causes.setdefault(NOT_SENT, False)
        if text is None and images is None and not causes:
            continue
        items.append({"unit_id": unit.id, "label": _unit_label(unit, package, manifests_by_id), "group": unit.is_group,
                      "text": text, "images": images,
                      "failures": [{"cause": c, "fallback": f} for c, f in sorted(causes.items())]})
    return items


def delivery_completeness(manifests: list[dict] | None, units, items: list[dict]) -> list[dict]:
    """The completeness report `unresolved_reference_items` reads, from the delivery items: a group is complete iff
    its unit is in the turn and reached the answer whole; a group with a part not sent is `unit:not_sent`."""
    present = {u.id for u in units}
    by_unit = {item["unit_id"]: item for item in items}
    report = []
    for manifest in manifests or []:
        gid = str(manifest["id"])
        item = by_unit.get(gid)
        complete = gid in present and item is None
        not_sent = item is not None and any(f["cause"] == NOT_SENT for f in item["failures"])
        report.append({"id": gid, "status": "complete" if complete else "incomplete",
                       "emission": NOT_SENT if not_sent else ("delivered" if gid in present else "none")})
    return report


def _render_units(**context) -> str:
    from rag.prompts.generator import PROMPT_JINJA_ENV

    return PROMPT_JINJA_ENV.from_string(load_prompt("section_note_units")).render(**context).strip()


def render_delivery_note(unresolved_items: list[dict], unit_items: list[dict]) -> str:
    """The grounded answer's note (T7): the unresolved-reference note with routed groups' status from the delivery
    record, then one line per unit that did not reach the answer whole (`section_note_units.md`)."""
    note = render_unresolved_note(unresolved_items)
    if unit_items:
        note += "\n\n" + _render_units(kind="note", units=unit_items)
    return note


def worst_case_delivery_note(resolutions: list[ReferenceResolution], units, package: list[dict],
                             manifests: list[dict] | None) -> str:
    """C2g: the longest delivery note the turn's units can produce (every reference unresolved or incomplete, every
    unit incomplete with its longest line), reserved before the note is known, as 2119 reserves the text-path note."""
    manifests_by_id = {str(m["id"]): m for m in manifests or []}
    causes = [_MEMBER_OVERSIZED, NOT_SENT, "unit:images_not_admitted", "unit:images_partial"]
    notes = []
    for text in _TEXT_STAGES:
        for images in ("admitted", "submitted"):
            items = [{"unit_id": u.id, "label": _unit_label(u, package, manifests_by_id), "group": u.is_group,
                      "text": text, "images": images, "failures": [{"cause": c, "fallback": True} for c in causes]}
                     for u in units]
            notes.append(render_delivery_note(unresolved_reference_items(resolutions, None), items))
    return max(notes, key=num_tokens_from_string)


def render_delivery_reply(kind: str, labels: list[str]) -> str:
    """O-o / O-q: a fixed suffix of the answer naming the units a failed answer window or the extraction call did
    not cover (`kind` = "window_failed" | "not_sent")."""
    return _render_units(kind=kind, labels=labels) if labels else ""


def render_repetition_notice() -> str:
    """RC-144 U6: the fixed suffix of an answer whose runaway repetition was stopped and trimmed. Rendered on its own,
    independent of the unit suffix, so both can appear in one turn."""
    return _render_units(kind="repetition_stopped", labels=[])


def group_completeness(manifests: list[dict], emission: list[dict]) -> list[dict]:
    """Per group: complete iff every expected member id was emitted in full ANYWHERE in the prompt (union
    across groups and ranked chunks — overlap keeps the original expected ids). A member kb_prompt found
    EMPTY (an image-only chunk: no prompt text) is not text evidence and not expected here."""
    emitted = {str(e["id"]) for e in emission if e.get("status") == "full"}
    empty = {str(e["id"]) for e in emission if str(e.get("status")) in ("removed:empty", "dropped:empty")}
    report = []
    for manifest in manifests:
        missing = [mid for mid in manifest["expected"] if mid not in emitted and mid not in empty]
        group_record = next((e for e in emission if str(e.get("id")) == manifest["id"]), None)
        report.append({
            "id": manifest["id"], "routed": manifest["routed"], "title": manifest["title"],
            "number": manifest["number"], "span": manifest.get("span"), "emission": group_record.get("status") if group_record else "none",
            "status": "complete" if not missing else "incomplete",
            "expected": len(manifest["expected"]), "missing": missing,
            # image-only members: grounding evidence, subject to the grounder's own image budget
            "image_only": sorted(mid for mid in manifest["expected"] if mid in empty),
        })
    return report
