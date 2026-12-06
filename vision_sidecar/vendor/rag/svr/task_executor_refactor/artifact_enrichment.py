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
"""Tier1 artifact-group enrichment — discovery (RFC §3a/§3b).

Slice 3b-3a: the reading-order chunk loader + whole-document ungrouped gates. The
§3b predicate (decision table) and the §5 GROUP writer land in later slices. Pure,
store-shaped, and READ-ONLY — this module never mutates the doc store.
"""

import json
import logging
import re
from functools import partial

import xxhash

from api.db.services.evidence_contract import artifact_label_kind_number
from common import settings
from common.constants import ARTIFACT_ENRICHMENT_ANALYSIS_VERSION
from common.doc_store.doc_store_base import OrderByExpr
from common.misc_utils import thread_pool_exec
from common.string_utils import row_has_evidence_text, strip_markup
from rag.nlp import search, is_english, tokenize
from rag.prompts.template import load_prompt
from rag.svr.task_executor_refactor.embedding_utils import EmbeddingUtils
from rag.utils.base64_image import id2image, image2id, img_id_exists
from rag.utils.vision_rag import (
    VISION_DENSE_VECTOR_FIELD,
    VISION_GLOBAL_VECTOR_FIELD,
    VISION_LATE_VECTOR_FIELD,
    VISION_SCOPE_FIELD,
    VISION_SCOPE_GROUP,
    VISION_SOURCE_CHUNK_IDS_FIELD,
    is_toolkit_available,
    task_vision_generation,
    vision_index_name,
    vision_pool_max_rows,
    vision_pool_strategy,
    vision_search_stages,
    vision_use_toolkit,
)

# Fields the discovery walk needs, exactly as they are PERSISTED on a tier0 chunk
# (see rag/nlp/__init__.py tokenize_chunks/tokenize_table): source blocks are the
# `source_blocks_json` string, layout is `doc_type_kwd`, and the reading-order
# ordinals are `chunk_order_int` / `chunk_sub_ord_int`. There is no `source_blocks`
# or `layout_recognize` column on the stored chunk.
ENRICHMENT_SELECT_FIELDS = [
    "id",
    "doc_id",
    "content_with_weight",
    "page_num_int",
    "chunk_order_int",
    "chunk_sub_ord_int",
    "source_blocks_json",
    "doc_type_kwd",
    "artifact_label",
    "docling_self_ref",
    # A tier1 GROUP point carries artifact_group_kind and has NO reading-order
    # ordinals — without excluding it here the ordinal gate would ungroup the
    # whole doc on re-mint, or the GROUP would be treated as a member (§5b).
    "artifact_group_kind",
    # Selected only for the belt-and-suspenders Python skip (also excluded
    # store-side); a leaked compilation row has no ordinals and would ungroup.
    "compile_kwd",
    # §5d needs these to replay the vision region-id mint (the `::region::`
    # fallback keys off img_id + position_int; the `::block::` path off
    # source_blocks_json positions).
    "img_id",
    "position_int",
    # P3: the applied heading-prefix marker, so the re-embed writer can roll back a
    # child whose heading changed or whose flag was turned off (else it can't find
    # previously-prefixed children to restore).
    "heading_prefix_kwd",
    # Invariant 184 (PB-3): the planner decides a target by the same evidence-text rule as the
    # store (questions, content, label), so it must see the questions.
    "question_kwd",
]

_ENRICHMENT_BATCH_SIZE = 500


def enrichment_ungrouped_by_config(parser_config) -> bool:
    """True when the document is left UNGROUPED (tier0-only) from its parse config
    alone, before any chunk is read (RFC §3b P1 gates):

    - a non-empty ``children_delimiter`` splits one merged chunk into N points that
      share ``chunk_order_int`` AND the sub-ordinal → tied keys → an unstable sort
      → a retry mints a different ``artifact_group_id``. Leave such docs ungrouped
      (same enforced-gate shape as ``chunk_token_num``), do not merely advise.
    - fused children require ``chunk_token_num == 0`` (each child is one
      delimiter-split paragraph). Any other value can mix a completed unit with a
      continuation inside one chunk → a false parent.
    """
    pc = parser_config or {}
    # Non-empty means non-empty STRING — do not .strip(): "\n" is the common
    # children_delimiter and is a real delimiter naive.py splits on.
    if str(pc.get("children_delimiter") or "") != "":
        return True
    try:
        if int(pc.get("chunk_token_num")) != 0:
            return True
    except (TypeError, ValueError):
        # Missing / non-numeric: cannot guarantee the fused-children contract.
        return True
    return False


def has_required_ordinals(chunk: dict) -> bool:
    """A chunk carries a usable reading-order position iff BOTH ordinals are
    present and non-empty. The store's ``get_fields`` omits an absent field
    entirely, so key-absence is the "missing" signal — never coerce with
    ``int(x or 0)`` (that treats a legitimate ``0`` as missing and an absent field
    as ``0``, both wrong)."""
    for key in ("chunk_order_int", "chunk_sub_ord_int"):
        if key not in chunk:
            return False
        value = chunk[key]
        if value is None or str(value).strip() == "":
            return False
    return True


async def load_ordered_chunks_for_enrichment(tenant_id, kb_id, doc_id, parser_config=None):
    """Load a document's tier0 chunks in reading order for artifact-group
    discovery (RFC §3a/§3b), or return ``[]`` to leave the whole document
    UNGROUPED (tier0-only, behave as today).

    Reading order is the settle sort ``(page_num_int, chunk_order_int,
    chunk_sub_ord_int)`` pushed to the store — deliberately NOT
    ``_load_chunks_for_doc``'s ``chunk_order_int, page_num_int, top_int``, which
    interleaves every page-task's chunk 0 (the TCM two-column miss). Store order is
    trusted; the rows are never re-sorted in Python (``get_fields`` stringifies the
    ordinals, so a Python sort would order ``"10" < "2"``).

    Whole-document ungrouped gates: the parse-config gates above and a missing index.
    A chunk missing an ordinal is NOT a whole-document gate: it is returned in store
    order (page-first, so it sits on its page) and every order-dependent consumer
    treats it as UNPLACED (``has_required_ordinals`` False) — never a member, and no
    adjacency across its page (``_unplaced_barrier``). What can be grouped is kept.
    READ-ONLY: transient store errors PROPAGATE (so the task retries) rather than
    silently yielding an empty — an empty result must mean "legitimately ungrouped",
    never "the fetch failed".
    """
    if enrichment_ungrouped_by_config(parser_config):
        return []
    index_nm = search.index_name(tenant_id)
    # Invariant 318: a failed probe raises. Read as "no index", it would ungroup the doc and the GC would then
    # delete every GROUP point it has.
    if not settings.docStoreConn.index_exist_strict(index_nm, kb_id):
        return []

    order_by = OrderByExpr()
    order_by.asc("page_num_int")
    order_by.asc("chunk_order_int")
    order_by.asc("chunk_sub_ord_int")
    condition = {"doc_id": [doc_id], "available_int": 1, "must_not": {"exists": ["compile_kwd", "artifact_group_kind"]}}

    ordered: list[dict] = []
    offset = 0
    while True:
        res = await thread_pool_exec(
            settings.docStoreConn.search,
            ENRICHMENT_SELECT_FIELDS,
            [],
            condition,
            [],
            order_by,
            offset,
            _ENRICHMENT_BATCH_SIZE,
            index_nm,
            [kb_id],
        )
        field_map = settings.docStoreConn.get_fields(res, ENRICHMENT_SELECT_FIELDS)
        if not field_map:
            break
        for cid, chunk in field_map.items():
            chunk.setdefault("id", cid)
            # Belt-and-suspenders behind the store-side must_not: a GROUP point or
            # a compilation row must never be read as a tier0 member (neither has
            # ordinals; either would otherwise ungroup the whole doc at the gate).
            if chunk.get("artifact_group_kind") or chunk.get("compile_kwd"):
                continue
            ordered.append(chunk)
        if len(field_map) < _ENRICHMENT_BATCH_SIZE:
            break
        offset += _ENRICHMENT_BATCH_SIZE
    unplaced = [str(c.get("id")) for c in ordered if not has_required_ordinals(c)]
    if unplaced:
        logging.warning("artifact_enrichment: doc %s has %d/%d chunks without reading-order ordinals (unplaced: "
                        "never grouped, no adjacency across their pages); first ids: %s",
                        doc_id, len(unplaced), len(ordered), unplaced[:10])
    return ordered


def _within_page_window(pages: set, other_pages: set, *, unplaced: bool = False) -> bool:
    """The ±1-page caption-partner window. A page-less UNPLACED chunk could be anywhere (the same
    rule `_unplaced_barrier` applies), so it is within every window — it can only make a label
    ambiguous (abstain), never bind."""
    if unplaced and not other_pages:
        return True
    return any(abs(pa - pb) <= 1 for pa in pages for pb in other_pages)


def _unplaced_barrier(chunks: list):
    """Predicate ``crosses(prev, cur)`` — True when an adjacency between ``prev`` and ``cur``
    may pass over an UNPLACED chunk (no ordinals, so its position within its page is
    unknown). Such an edge is not provably adjacent, so it must not form. The span is
    every page from the pair's first to its last; an unplaced chunk with no page at all
    could be anywhere, so it blocks every edge."""
    pages: set = set()
    anywhere = False
    for chunk in chunks:
        if has_required_ordinals(chunk):
            continue
        chunk_pages = _pages(chunk)
        if chunk_pages:
            pages |= chunk_pages
        else:
            anywhere = True

    def crosses(prev: dict, cur: dict) -> bool:
        if anywhere:
            return True
        if not pages:
            return False
        span = _pages(prev) | _pages(cur)
        if not span:
            return True
        lo, hi = min(span), max(span)
        return any(lo <= p <= hi for p in pages)

    return crosses


# ---------------------------------------------------------------------------
# §3b predicate — decision table over the ordered chunk list (slice 3b-3b)
# ---------------------------------------------------------------------------
# Punctuation + layout only; NO wordlists. The label vocabulary lives in
# evidence_contract (_UNIT_LABEL_RE / _LABEL_KIND_ALIASES) — a closed set, reused.

# Sentence-terminal marks (Latin + Cyrillic share ./?/!; add CJK + guillemet/ellipsis).
_TERMINAL_END = ".?!…»。！？"
# Mid-unit tails: a trailing hyphen (broken word) or comma (clause continues).
_MID_END = "-,"
_MARKUP_RE = re.compile(r"<[^>]+>")


def _blocks(chunk: dict) -> list:
    raw = chunk.get("source_blocks_json")
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except (ValueError, TypeError):
        return []
    return data if isinstance(data, list) else []


def _tag_matched_blocks(chunk: dict) -> list:
    """The chunk's own source blocks (tag-matched preferred). A tag-matched block
    is one whose position tag placed it in THIS chunk; substring-matched blocks are
    crop provenance from elsewhere and must not decide this chunk's layout."""
    blocks = _blocks(chunk)
    tagged = [b for b in blocks if b.get("matched_by_tag")]
    return tagged or blocks


def _first_layout(chunk: dict) -> str:
    for b in _tag_matched_blocks(chunk):
        layout = str(b.get("layout") or "").strip().lower()
        if layout:
            return layout
    return ""


def _doc_type(chunk: dict) -> str:
    return str(chunk.get("doc_type_kwd") or "").strip().lower()


def _continuation_kind(chunk: dict) -> str | None:
    """The continuation kind for a table/formula chunk, else None. A picture
    (doc_type_kwd=='image') is NOT a continuation candidate — it binds only via
    caption_bind and otherwise ends a span."""
    if _doc_type(chunk) == "table":
        return "table"
    if _first_layout(chunk) == "formula":
        return "formula"
    return None


def _pages(chunk: dict) -> set:
    raw = chunk.get("page_num_int")
    values = raw if isinstance(raw, list) else [raw]
    pages = set()
    for value in values:
        try:
            pages.add(int(value))
        except (TypeError, ValueError):
            continue
    return pages


def _clean(text) -> str:
    return _MARKUP_RE.sub("", str(text or "")).strip()


def _last_meaningful_char(chunk: dict) -> str:
    text = _clean(chunk.get("content_with_weight"))
    return text[-1] if text else ""


def _starts_lower(chunk: dict) -> bool:
    for ch in _clean(chunk.get("content_with_weight")):
        if ch.isalpha():
            return ch.islower()
    return False


def _kind_number(chunk: dict):
    """(kind, number) label of a chunk from its artifact_label, else its content."""
    return artifact_label_kind_number(chunk.get("artifact_label") or "") or artifact_label_kind_number(chunk.get("content_with_weight") or "")


def _member_key(chunk: dict) -> str:
    """Stable member key: canonical id + docling self_ref when present. Canonical
    ids are NOT unique (uncaptioned pictures collide on xxhash(""+doc_id)); the
    self_ref disambiguates. Prefer the top-level ref (table/picture chunks), else
    the first tag-matched block's ref (text chunks)."""
    cid = str(chunk.get("id") or "")
    ref = str(chunk.get("docling_self_ref") or "").strip()
    if not ref:
        for b in _tag_matched_blocks(chunk):
            candidate = b.get("self_ref") or (b.get("self_refs") or [None])[0]
            if candidate:
                ref = str(candidate)
                break
    return f"{cid}::{ref}" if ref else cid


def _chunk_is_mixed(chunk: dict) -> bool:
    """True if a chunk's own blocks mix a COMPLETED unit with a continuation — a
    tag-matched block before the last ends in terminal punctuation (RFC §3b: refuse
    neighbor-attach, not a 3-way OR). Table/picture chunks have no blocks → False."""
    blocks = _tag_matched_blocks(chunk)
    for b in blocks[:-1]:
        text = _clean(b.get("text"))
        if text and text[-1] in _TERMINAL_END:
            return True
    return False


def _settle_key(chunk: dict):
    pages = _pages(chunk)
    return (min(pages) if pages else 0, str(chunk.get("chunk_order_int")), str(chunk.get("chunk_sub_ord_int")))


_FOLIO_RE = re.compile(r"^\d+$")


def _normalize_head(text) -> str:
    """Skip-key normalization ONLY (markup-strip + whitespace-collapse + casefold).
    Kept separate from `_clean` — casefolding `_clean` would break the
    `_starts_lower` paragraph-merge signal."""
    return re.sub(r"\s+", " ", _clean(text)).casefold().strip()


def _folio_stripped_stem(norm: str, pages: set) -> str:
    """Remove an EDGE number token that equals this chunk's own page (page-tracking):
    a running head "chapter 3 41" on page 41 → stem "chapter 3"; a body sentence
    "the value is 41" on page 5 keeps its "41" (41 != 5) so it can never collapse
    with another page's body. No number → stem unchanged."""
    if not pages:
        return norm
    page_token = str(min(pages))
    tokens = norm.split()
    if len(tokens) >= 2 and tokens[-1] == page_token:
        return " ".join(tokens[:-1])
    if len(tokens) >= 2 and tokens[0] == page_token:
        return " ".join(tokens[1:])
    return norm


def _skip_excluded(chunk: dict) -> bool:
    """Never skip a real heading or a caption — those are grouping anchors, not
    boilerplate (a caption may legitimately recur in a TOC)."""
    return _first_layout(chunk) == "section_header" or _kind_number(chunk) is not None


def _compute_skipped_ids(ordered_chunks: list) -> set:
    """Running header/footer, folio, short repeated title (RFC §3b :133-134) — a
    PURE structural signal, no wordlist and no length/percentage cliff:

    - folio: content is entirely a number (``^\\d+$``). (Roman folios deferred to a
      follow-up — a bare "I"/"V"/"X" parses as roman and would over-skip.)
    - running head / repeated title: the folio-stripped, page-tracked STEM recurs
      across ≥2 DISTINCT pages (counted across distinct chunks — one multi-page
      chunk is not a repetition). ``≥2`` is the definition of "repeated", not a tuned
      threshold. Body prose never repeats verbatim across pages; a running head does.

    Over-skip is low-harm: a skipped chunk stays a retrievable tier0 chunk, it just
    does not anchor/join a GROUP (never drops evidence — contract #4/#5)."""
    stem_pages: dict = {}
    per_chunk = []
    for chunk in ordered_chunks:
        pages = _pages(chunk)
        norm = _normalize_head(chunk.get("content_with_weight"))
        excluded = _skip_excluded(chunk)
        is_folio = bool(_FOLIO_RE.match(norm))
        stem = _folio_stripped_stem(norm, pages)
        per_chunk.append((chunk, excluded, is_folio, stem, min(pages) if pages else None))
        if not excluded and stem and not is_folio:
            stem_pages.setdefault(stem, set()).add(min(pages) if pages else None)
    skipped = set()
    for chunk, excluded, is_folio, stem, _mp in per_chunk:
        if excluded:
            continue
        if is_folio:
            skipped.add(str(chunk.get("id")))
            continue
        distinct_pages = {p for p in stem_pages.get(stem, set()) if p is not None}
        if stem and len(distinct_pages) >= 2:
            skipped.add(str(chunk.get("id")))
    return skipped


def _adjacency_relation(prev: dict, cur: dict) -> str | None:
    """The group kind if `cur` continues `prev` in reading order, else None."""
    # table / formula continuation: same kind, adjacent, and cur is not a new heading.
    pkind, ckind = _continuation_kind(prev), _continuation_kind(cur)
    if pkind and pkind == ckind and _first_layout(cur) != "section_header":
        return pkind
    # a picture never paragraph-merges (it binds only via caption_bind).
    if _doc_type(prev) == "image" or _doc_type(cur) == "image":
        return None
    # a heading never continues the text before it: a body ending in "," or "-" used to glue the
    # next heading on, and section edges then merged two sections (invariant 156, review).
    if _first_layout(cur) in _SECTION_HEADING_LAYOUTS:
        return None
    end = _last_meaningful_char(prev)
    if end in _MID_END:
        return "paragraph"
    if end in ":;":
        # colon/semicolon introduces a list ONLY (not a caption — that is caption_bind).
        if _first_layout(cur) == "list_item" and _kind_number(cur) is None:
            return "paragraph"
        return None
    if end and end not in _TERMINAL_END and _starts_lower(cur):
        return "paragraph"
    return None


# Docling layouts that head a section / that are section prose (invariant 156).
_SECTION_HEADING_LAYOUTS = frozenset({"section_header", "title"})
_SECTION_BODY_LAYOUTS = frozenset({"text", "list_item", "paragraph", "code"})


def _component_kind(members: list, edge_kind: dict) -> str:
    mset = set(members)
    kinds = {k for edge, k in edge_kind.items() if edge <= mset}
    for pref in ("caption_bind", "table", "formula", "section", "paragraph"):
        if pref in kinds:
            return pref
    return "paragraph"


def discover_artifact_groups(ordered_chunks: list, doc_id: str):
    """Pure §3b predicate: walk the reading-ordered chunks and return
    ``(groups, chunk_states)``. Writes NOTHING — §5 mints GROUP points and stamps
    member payloads. Deterministic: a fixed input yields identical
    ``artifact_group_id``s (hash over ORDERED member keys).

    ``chunk_states`` maps every chunk id to
    ``unprocessed|grouped|singleton|refused|skipped|unplaced`` + the analysis version.
    ``groups`` is a list of dicts (artifact_group_id, kind, ordered member ids/keys,
    ord, n). The skip filter (running header/folio, slice 3b-3c) is TRANSPARENT
    (walk after skips); refuse (tie-run/mixed) is OPAQUE. Residual VLM (§3c) is out
    of P1 scope here.
    """
    states = {str(c.get("id")): "unprocessed" for c in ordered_chunks}

    # Skip filter is TRANSPARENT (RFC §3b: "adjacent in reading order, AFTER
    # skips") — remove running heads/folios from the walk so the last body chunk on
    # page N and its continuation on page N+1 become neighbours. This is the
    # opposite of refuse (opaque): a refused chunk stays in the walk and BREAKS the
    # chain. Skipped chunks never become members but stay tier0-retrievable.
    skipped_ids = _compute_skipped_ids(ordered_chunks)
    # UNPLACED chunks (no ordinals) are out of the walk and never members; the barrier
    # keeps an adjacency from forming across a page that holds one (it could sit between
    # the pair), so the rest of the document still groups.
    unplaced = [c for c in ordered_chunks if not has_required_ordinals(c) and str(c.get("id")) not in skipped_ids]
    # Skipped chunks (folio / running head) are transparent — they never block an edge.
    crosses_unplaced = _unplaced_barrier([c for c in ordered_chunks if str(c.get("id")) not in skipped_ids])
    walk = [c for c in ordered_chunks if str(c.get("id")) not in skipped_ids and has_required_ordinals(c)]
    m = len(walk)

    # Refuse (opaque): tie-RUNS (adjacent equal settle keys → the store cannot
    # order them, so a spanning group wobbles on re-mint; a tie-PAIR refuse leaves
    # neighbour order free) and mixed chunks (a completed unit + a continuation in
    # one chunk). Computed on the walk order.
    refused_pos = set()
    i = 0
    while i < m:
        j = i + 1
        while j < m and _settle_key(walk[j]) == _settle_key(walk[i]):
            j += 1
        if j - i > 1:
            refused_pos.update(range(i, j))
        i = j
    for w in range(m):
        if _chunk_is_mixed(walk[w]):
            refused_pos.add(w)

    parent = list(range(m))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)  # lower index is root → deterministic

    edge_kind = {}

    # Adjacency edges (merge-paragraph + table/formula continuation): consecutive in
    # the WALK (skips already removed → this is "adjacent after skips"); a refused
    # chunk in the walk breaks the chain (no edge touches it).
    for w in range(1, m):
        if (w - 1) in refused_pos or w in refused_pos or crosses_unplaced(walk[w - 1], walk[w]):
            continue
        kind = _adjacency_relation(walk[w - 1], walk[w])
        if kind:
            union(w - 1, w)
            edge_kind[frozenset((w - 1, w))] = kind

    # Section edges (invariant 156): a run of headings plus the prose after it, up to the next
    # heading, is ONE unit — "5.1 Decoctions › Preparation" and its paragraphs across a page
    # break come back as one citation instead of loose paragraphs. Only prose joins
    # (`_SECTION_BODY_LAYOUTS`); a table/figure/caption/formula keeps its own artifact group and
    # neither joins nor ends the section, so prose after an embedded table still belongs to it.
    # A refused chunk (unorderable) or an unplaced chunk in between ends the section: membership
    # must follow provable reading order.
    anchor = None
    prev_member = None
    prev_was_heading = False
    for w in range(m):
        if w in refused_pos:
            anchor, prev_was_heading = None, False
            continue
        layout = _first_layout(walk[w])
        if prev_member is not None and crosses_unplaced(walk[prev_member], walk[w]):
            anchor, prev_was_heading = None, False
        if layout in _SECTION_HEADING_LAYOUTS:
            if anchor is None or not prev_was_heading:
                anchor = w  # a new heading run opens a new section
            else:
                union(anchor, w)
                edge_kind[frozenset((anchor, w))] = "section"
            prev_member, prev_was_heading = w, True
        elif layout in _SECTION_BODY_LAYOUTS and anchor is not None:
            union(anchor, w)
            edge_kind[frozenset((anchor, w))] = "section"
            prev_member, prev_was_heading = w, False
        else:
            prev_was_heading = False  # a table/figure between two headings: the next heading opens its own section

    # caption_bind: a labelled chunk with EXACTLY ONE same-(kind,number) partner in
    # a ±1-page window binds to it; 0 or ≥2 partners → no bind. A labelled UNPLACED
    # chunk counts as a partner (so an ambiguous label abstains) but is never bound.
    labelled = [(w, _kind_number(walk[w]), _pages(walk[w])) for w in range(m) if w not in refused_pos]
    labelled = [(w, kn, pg) for (w, kn, pg) in labelled if kn]
    unplaced_labelled = [(None, kn, _pages(c)) for c in unplaced if (kn := _kind_number(c))]
    for w, kn, pages in labelled:
        partners = [
            w2 for (w2, kn2, pg2) in labelled + unplaced_labelled
            if w2 != w and kn2 == kn and _within_page_window(pages, pg2, unplaced=w2 is None)
        ]
        if len(partners) == 1 and partners[0] is not None:
            union(w, partners[0])
            edge_kind[frozenset((w, partners[0]))] = "caption_bind"

    components = {}
    for w in range(m):
        if w in refused_pos:
            continue
        components.setdefault(find(w), []).append(w)

    groups = []
    for members in components.values():
        members.sort()  # reading order
        if len(members) < 2:
            states[str(walk[members[0]].get("id"))] = "singleton"
            continue
        member_ids = [str(walk[w].get("id")) for w in members]
        member_keys = [_member_key(walk[w]) for w in members]
        gid = xxhash.xxh64(("group::" + str(doc_id) + "::" + ",".join(member_keys)).encode("utf-8", "surrogatepass")).hexdigest()
        groups.append({
            "artifact_group_id": gid,
            "artifact_group_kind": _component_kind(members, edge_kind),
            "member_ids": member_ids,
            "member_keys": member_keys,
            "artifact_group_n": len(member_ids),
            "_first_index": members[0],
        })
        for w in members:
            states[str(walk[w].get("id"))] = "grouped"

    for w in refused_pos:
        states[str(walk[w].get("id"))] = "refused"
    for chunk in unplaced:
        states[str(chunk.get("id"))] = "unplaced"
    for cid in skipped_ids:
        states[cid] = "skipped"

    groups.sort(key=lambda g: g.pop("_first_index"))
    for ordinal, group in enumerate(groups):
        group["artifact_group_ord"] = ordinal

    for cid in states:
        states[cid] = {"state": states[cid], "analysis_version": ARTIFACT_ENRICHMENT_ANALYSIS_VERSION}
    return groups, states


# caption_visual partner set: the artifact doc_types a labelled caption may bind to across the
# residual-VLM lane. Narrower than _VISUAL_DOC_TYPES on purpose — formula/equation adjacency is
# handled by formula_split and rarely carries a separate "Fig N" caption.
_CAPTION_VISUAL_PARTNER_TYPES = frozenset({"image", "picture", "figure", "table"})


def discover_abstain_candidates(ordered_chunks: list, doc_id: str, grouped_member_ids) -> list:
    """RFC §3c / P2: the deterministic-abstain surface — adjacent reading-order pairs (or a caption
    fan) the P1 predicate DECLINED, surfaced for the residual local-VLM lane. PURE, no VLM, no
    writes; ``discover_artifact_groups`` is untouched (P1 stays bit-identical).

    A candidate is emitted ONLY if NO member is already grouped by the deterministic pass
    (``grouped_member_ids``) — the VLM edges among UNGROUPED members only, so it can never absorb a
    P1 group. De-duplicated by ``frozenset(member_ids)``; emitted in reason-priority order
    (caption_fan > tie_run > broken_ocr / formula_split), so a set surfaced by two reasons keeps its
    highest-priority reason. Reason classes (grok review 2026-09-14 — NO caption-0, which has no
    partner to compare, and NO mixed, which is an intra-chunk split not a pair-merge; the
    formula/broken detectors are NARROW so this stays residual, never a full-doc pass):

    - ``caption_fan`` — a labelled chunk (``_kind_number``) with **≥2** same-``(kind,number)``
      partners in the ±1-page window (P1 binds only on exactly 1).
    - ``tie_run`` — adjacent equal ``_settle_key`` (the store cannot order them → P1 opaque-refuses).
    - ``formula_split`` — adjacency ``None`` between two members BOTH of a visual ``doc_type``.
    - ``broken_ocr`` — adjacency ``None`` where the prev tail char is present but UNRECOGNISED junk
      (not alnum, not a known end/mid/colon punct) → the boundary rule cannot read the sentence end.

    Returns an ordered list of ``{reason, member_ids, crop_img_ids, page_num, walk_positions}``.
    """
    skipped_ids = _compute_skipped_ids(ordered_chunks)
    # Same UNPLACED handling as discover_artifact_groups: out of the walk, no pair across
    # a page holding one, and an unplaced same-label chunk still counts as a partner.
    unplaced = [c for c in ordered_chunks if not has_required_ordinals(c) and str(c.get("id")) not in skipped_ids]
    crosses_unplaced = _unplaced_barrier([c for c in ordered_chunks if str(c.get("id")) not in skipped_ids])
    unplaced_labelled = [(None, kn, _pages(c)) for c in unplaced if (kn := _kind_number(c))]
    walk = [c for c in ordered_chunks if str(c.get("id")) not in skipped_ids and has_required_ordinals(c)]
    m = len(walk)
    grouped = {str(g) for g in (grouped_member_ids or [])}

    ordered: list = []
    seen: set = set()

    def _emit(reason, positions) -> bool:
        """Append a candidate; return True iff one was actually emitted (False on an
        early reject — <2 members, an already-grouped member, or a duplicate set). The
        boolean lets a caller (caption_visual) claim members ONLY on a real emit."""
        ws = sorted(set(positions))
        if len(ws) < 2:
            return False
        member_ids = [str(walk[w].get("id")) for w in ws]
        if any(mid in grouped for mid in member_ids):
            return False  # never touch a chunk the deterministic pass already grouped
        key = frozenset(member_ids)
        if key in seen:
            return False
        seen.add(key)
        pages = sorted({p for w in ws for p in _pages(walk[w])})
        ordered.append({
            "reason": reason,
            "member_ids": member_ids,
            "crop_img_ids": [str(walk[w].get("img_id") or "") for w in ws],
            "page_num": pages[0] if pages else None,
            "walk_positions": ws,
        })
        return True

    # 1) caption_fan (highest priority): a labelled chunk with ≥2 same-(kind,number) partners.
    labelled = [(w, _kind_number(walk[w]), _pages(walk[w])) for w in range(m)]
    labelled = [(w, kn, pg) for (w, kn, pg) in labelled if kn]
    labelled_pos = {w for (w, _kn, _pg) in labelled}
    for w, kn, pages in labelled:
        partners = [
            w2 for (w2, kn2, pg2) in labelled
            if w2 != w and kn2 == kn and any(abs(pa - pb) <= 1 for pa in pages for pb in pg2)
        ]
        if len(partners) >= 2:
            _emit("caption_fan", [w, *partners])

    # 1b) caption_visual (priority just below caption_fan): a labelled caption with NO same-
    # (kind,number) partner (so neither the deterministic caption_bind nor caption_fan owns it) binds
    # to its SINGLE adjacent unlabelled visual region — the figure/table whose region carries the
    # description, not the "Fig N" label. Surfaced for the VLM lane to CONFIRM (a caption next to a
    # text column is rejected there — the lane discriminates figure from prose). Guardrails against
    # unintended unions via build_groups_from_merges' component-union (codex plan-review 2026-09-19):
    #   - a caption with ANY same-label partner is owned by caption_bind (1) or caption_fan (≥2) — the
    #     ownership-precedence guard below (subsumes "skip a fan caption": a fan caption has ≥2
    #     partners, so this same check excludes it — no separate fan-position set needed);
    #   - the visual must be unlabelled (else caption_bind owns the exact-label pair) and, via _emit,
    #     ungrouped;
    #   - EXACTLY ONE eligible adjacent visual (0 or both-sides → abstain, never mis-bind, contract #5);
    #   - RECIPROCAL: that visual must have EXACTLY ONE eligible adjacent labelled-caption anchor
    #     (two captions around one image → abstain, don't fuse into a 3-member group);
    #   - DISJOINT: an accepted caption_visual member is recorded in ``cv_claimed`` and the later
    #     tie_run / formula_split / broken_ocr detectors skip any pair touching it. Otherwise a
    #     caption→image1 pair and a formula_split image1→image2 pair would both MERGE and union-find
    #     into {caption, image1, image2} via build_groups_from_merges (codex diff-review HIGH).
    def _cv_partner(w: int, nb: int, pages: set) -> bool:
        return (0 <= nb < m and not crosses_unplaced(walk[min(w, nb)], walk[max(w, nb)])
                and _doc_type(walk[nb]) in _CAPTION_VISUAL_PARTNER_TYPES
                and _kind_number(walk[nb]) is None
                and any(abs(pa - pb) <= 1 for pa in pages for pb in _pages(walk[nb])))

    cv_claimed: set = set()
    for w, kn, pages in labelled:
        if any(w2 != w and kn2 == kn and _within_page_window(pages, pg2, unplaced=w2 is None)
               for (w2, kn2, pg2) in labelled + unplaced_labelled):
            continue  # has a same-label partner → caption_bind (1) or caption_fan (≥2) owns it
        visuals = [nb for nb in (w - 1, w + 1) if _cv_partner(w, nb, pages)]
        if len(visuals) != 1:
            continue  # 0 or ambiguous (visual on both sides) → abstain
        v = visuals[0]
        cap_anchors = [nb for nb in (v - 1, v + 1) if 0 <= nb < m and nb in labelled_pos]
        if len(cap_anchors) != 1:
            continue  # the visual is claimed by >1 caption → abstain (reciprocal)
        # Claim the members ONLY on a real emit — `_emit` rejects a pair whose caption/visual is
        # already deterministically grouped, and an unconditional claim would then suppress a valid
        # later formula_split/tie_run on that visual (gpt-6-astra review 2026-09-19).
        # Claim the members ONLY on a real emit — `_emit` rejects a pair whose caption/visual is
        # already deterministically grouped, and an unconditional claim would then suppress a valid
        # later formula_split/tie_run on that visual (gpt-6-astra review 2026-09-19).
        if _emit("caption_visual", [w, v]):
            cv_claimed.update((w, v))

    # 2) tie_run: each adjacent pair inside an equal-settle-key run.
    i = 0
    while i < m:
        j = i + 1
        while j < m and _settle_key(walk[j]) == _settle_key(walk[i]):
            j += 1
        if j - i > 1:
            for w in range(i, j - 1):
                if w in cv_claimed or (w + 1) in cv_claimed:
                    continue  # caption_visual owns a member → keep candidates disjoint (no >2 union)
                if crosses_unplaced(walk[w], walk[w + 1]):
                    continue  # not provably adjacent — an unplaced chunk may sit between
                _emit("tie_run", [w, w + 1])
        i = j

    # 3/4) NARROW split detectors: only adjacency pairs the deterministic edge DECLINED (None).
    for w in range(1, m):
        if (w - 1) in cv_claimed or w in cv_claimed:
            continue  # caption_visual owns a member → keep candidates disjoint (no >2 union)
        if crosses_unplaced(walk[w - 1], walk[w]):
            continue  # not provably adjacent — an unplaced chunk may sit between
        if _adjacency_relation(walk[w - 1], walk[w]) is not None:
            continue  # the spine already decided (an edge) — not an abstain pair
        prev, cur = walk[w - 1], walk[w]
        if _doc_type(prev) in _VISUAL_DOC_TYPES and _doc_type(cur) in _VISUAL_DOC_TYPES:
            _emit("formula_split", [w - 1, w])
            continue
        tail = _last_meaningful_char(prev)
        if tail and not tail.isalnum() and tail not in _TERMINAL_END and tail not in _MID_END and tail not in ":;":
            _emit("broken_ocr", [w - 1, w])  # a garbled sentence-end the boundary rule can't classify

    return ordered


def _section_heading_text(chunk: dict) -> str:
    """The heading text if this chunk IS a Docling section header, else ``""``. Only the FIRST line
    of the header's cleaned text is the heading — a header chunk that also captured body text must
    not prefix a whole paragraph onto its children (kimi P3a M2)."""
    if _first_layout(chunk) == "section_header":
        return _clean(chunk.get("content_with_weight")).split("\n", 1)[0].strip()
    return ""


def _starts_with_heading(child_text: str, heading: str) -> bool:
    """Case/whitespace-insensitive: does the child already open with its heading, at a WORD
    BOUNDARY? A raw prefix match false-skips ``"2.10 …"`` under heading ``"2.1"`` or
    ``"Partitioning"`` under ``"Part"`` (kimi P3a M1) — a missed prefix. So the char right after the
    matched heading must be absent (exact match) or non-alphanumeric (space/punctuation)."""
    a = " ".join(child_text.lower().split())
    b = " ".join(heading.lower().split())
    if not b or not a.startswith(b):
        return False
    rest = a[len(b):]
    return rest == "" or not rest[0].isalnum()


def plan_heading_prefixes(ordered_chunks: list) -> list:
    """RFC §10 P3 (PURE): for each tier0 child under a Docling section header, the heading text to
    prefix onto its EMBED/lexical text (never ``content_with_weight``). The nearest PRECEDING
    ``section_header`` in reading order is the source; a nested subheading supersedes its parent
    (nearest wins). Skipped: the heading chunk itself, a child that already starts with its heading,
    an empty child, and any child with no heading in scope. The TOC/``__outline__`` lexicon fallback
    (for docs with no Docling headers) is a documented follow-up, not this slice. Returns
    ``[(chunk_id, heading_text), ...]`` in reading order — the re-embed writer's work list.

    ``ordered_chunks`` MUST be a single document's chunks (the handler calls it per doc); ``current``
    is a flat nearest-heading tracker with no cross-document reset, so concatenating documents would
    leak one doc's last heading into the next's front matter (kimi P3a L4).

    UNPLACED chunks (no ordinals, position within the page unknown) are never prefixed. An
    unplaced HEADING on page P may supersede the heading in scope anywhere from P on, so a child
    is prefixed only when no unplaced heading lies between the scope heading's page and the
    child's page (inclusive) — the returned list stays in the caller's order (the writer rolls back
    any marker left on a chunk the plan no longer covers)."""
    unplaced_heading_pages: set = set()
    heading_anywhere = False
    for chunk in ordered_chunks:
        if not has_required_ordinals(chunk) and _first_layout(chunk) == "section_header" and _section_heading_text(chunk):
            pages = _pages(chunk)
            if pages:
                unplaced_heading_pages |= pages
            else:
                heading_anywhere = True

    out = []
    current = ""
    current_page = None
    for chunk in ordered_chunks:
        if not has_required_ordinals(chunk):
            continue  # unplaced: never a target; an unplaced heading acts via the page set above
        if _first_layout(chunk) == "section_header":
            # A header chunk is NEVER a prefixed child (empty or not); an empty header keeps the
            # previous heading in scope rather than clearing it (kimi P3a L1 — made structural).
            heading = _section_heading_text(chunk)
            if heading:
                current = heading
                current_page = min(_pages(chunk), default=None)
            continue
        if not current:
            continue  # no heading seen yet (e.g. front matter)
        child_pages = _pages(chunk)
        if heading_anywhere or (unplaced_heading_pages and (current_page is None or not child_pages or any(
                current_page <= p <= max(child_pages) for p in unplaced_heading_pages))):
            continue  # an unplaced heading may be the one actually in scope → do not guess
        cid = chunk.get("id")
        text = _clean(chunk.get("content_with_weight"))
        # A child without evidence text carries no text vectors (PB-3) and is never a target.
        if cid is None or not text or not row_has_evidence_text(chunk) or _starts_with_heading(text, current):
            continue
        out.append((str(cid), current))
    return out


async def reembed_heading_prefixes(*, ordered_chunks, doc_id, enabled, get_point, write_point, recompute_embed) -> tuple:
    """RFC §10 P3b: apply / roll back heading prefixes on tier0 children — mutating the EMBED text,
    lexical tokens (``content_ltks``/``content_sm_ltks``) and dense vector ONLY, NEVER
    ``content_with_weight`` (tier0 immutability). Runs under the caller's per-doc single-flight lock
    + parse-generation fence.

    Rollback is RECONSTRUCTION, not a stored before-image: because ``content_with_weight`` is never
    mutated, a child's pre-prefix representation is deterministically recoverable by re-embedding
    from it alone. The ``heading_prefix_kwd`` marker records the applied heading; the writer diffs
    the current work list against the markers on ``ordered_chunks``:
      - in work list, marker differs  → (re-)apply (embed ``heading + "\\n" + content_with_weight``)
      - marker set, NOT in work list  → roll back (embed ``content_with_weight`` alone, clear marker)
      - in work list, marker equal     → idempotent no-op
    Dependencies are injected for testability:
      ``get_point(chunk_id)`` → full point dict | None (scoped read; the writer re-checks ``doc_id``);
      ``write_point(point)``  → truthy errs on failure (full-point atomic upsert);
      ``recompute_embed(embed_text)`` → ``{content_ltks, content_sm_ltks, <dense_field>: vec}``.
    Returns ``(applied, rolled_back, skipped)``. When ``enabled`` is False the work list is EMPTY,
    so every child still carrying a ``heading_prefix_kwd`` marker ROLLS BACK — this is how a
    flag toggle-off reaches the rollback branch (the caller invokes the writer whenever the flag is
    on OR any marker survives). ``plan_heading_prefixes`` is flag-agnostic, so the gate lives here."""
    work = dict(plan_heading_prefixes(ordered_chunks)) if enabled else {}  # {chunk_id: heading}
    applied = rolled_back = skipped = 0
    for chunk in ordered_chunks:
        cid = str(chunk.get("id"))
        heading = work.get(cid)
        marker = str(chunk.get("heading_prefix_kwd") or "")
        if heading is None and not marker:
            continue  # not a target and never prefixed → nothing to do
        if heading is not None and heading == marker:
            continue  # already carries this exact heading prefix → deterministic no-op
        point = await get_point(cid)
        if not point or str(point.get("doc_id")) != str(doc_id):
            skipped += 1  # gone / cross-doc → never write outside this doc
            continue
        base = str(point.get("content_with_weight") or "")
        if heading is not None:
            derived = await recompute_embed(f"{heading}\n{base}")
        else:
            # Rollback re-creates ingestion's embedding of the stored row: its questions and label
            # too (chunk_embedding_text), not the content alone. A child whose evidence is only its
            # questions or label would otherwise get no dense vector (PB-3) and be refused.
            derived = await recompute_embed(base, evidence=point)
        # Drop any stale vector fields (e.g. a q_<old_dim>_vec from a since-changed embedding model)
        # so the re-embedded point carries ONLY the freshly computed representations.
        for stale in [k for k in point if k.startswith("q_") and k.endswith("_vec") and k not in derived]:
            point.pop(stale, None)
        point.update(derived)  # content_ltks/sm_ltks + dense + sparse vectors — NOT content_with_weight
        point["heading_prefix_kwd"] = heading if heading is not None else ""
        # Invariant 172: the text sparse vector of the point as it is now stored (prefix or rollback
        # alike), the same canonical input as every other writer; the derived dict carries none.
        await thread_pool_exec(EmbeddingUtils.attach_sparse_vectors, [point])
        errs = await write_point(point)
        if errs:
            raise RuntimeError(f"artifact_enrichment: P3 re-embed failed for chunk {cid}: {errs}")
        if heading is not None:
            applied += 1
        else:
            rolled_back += 1
    return applied, rolled_back, skipped


async def reembed_heading_prefixes_for_doc(*, tenant_id, kb_id, doc_id, docnm, language, parser_config, ordered_chunks, embedding_model, enabled, cancel_check=None) -> tuple:
    """RFC §10 P3b handler glue: wire the REAL doc store + embedding model into
    ``reembed_heading_prefixes``. The ``embedding_model`` context is entered by the caller.
    ``content_with_weight`` is never mutated; the full read-modify-upsert regenerates the dense +
    text-lexical vectors together (one atomic per-point write). Returns ``(applied, rolled_back,
    skipped)``."""
    from rag.svr.task_executor import embedding

    index_nm = search.index_name(tenant_id)
    eng = is_english([docnm or ""])

    async def _get_point(cid):
        return await thread_pool_exec(settings.docStoreConn.get, cid, index_nm, [kb_id])

    async def _write_point(point):
        # get() returns hit-level aliases alongside the payload; drop them so _make_point sees a
        # clean row (it asserts no "_id" and rebuilds the vectors from the payload fields).
        for k in ("_id", "_score", "score"):
            point.pop(k, None)
        return await thread_pool_exec(settings.docStoreConn.insert, [point], index_nm, kb_id)

    async def _recompute(embed_text, evidence=None):
        if cancel_check:
            cancel_check()  # one embedding call per re-embedded child: the stage's unit of work
        # Embed a THROWAWAY point on the heading-prefixed (or bare, on rollback) text; harvest only
        # the derived fields. The stored content_with_weight is untouched by design. On rollback
        # (``evidence`` = the stored row) the probe carries its questions and label as well.
        temp = {"id": "_hp_probe", "content_with_weight": embed_text, "docnm_kwd": docnm or ""}
        if evidence is not None:
            temp["question_kwd"] = evidence.get("question_kwd") or []
            temp["artifact_label"] = evidence.get("artifact_label") or ""
        tokenize(temp, embed_text, eng, language=language or "English")
        await embedding([temp], embedding_model, parser_config, callback=lambda **_k: None)
        derived = {"content_ltks": temp.get("content_ltks", ""), "content_sm_ltks": temp.get("content_sm_ltks", "")}
        derived.update({k: v for k, v in temp.items() if k.startswith("q_") and k.endswith("_vec")})
        return derived

    return await reembed_heading_prefixes(
        ordered_chunks=ordered_chunks, doc_id=doc_id, enabled=enabled,
        get_point=_get_point, write_point=_write_point, recompute_embed=_recompute,
    )


def abstain_candidates_for_labelling(ordered_chunks: list, doc_id: str) -> list:
    """Pure export helper (RFC §10 P2-4a): the abstain candidates a human should label,
    each paired with its joined member OCR preview so the labeler can judge the crops in
    context. Runs the SAME deterministic pass the executor would — ``discover_artifact_groups``
    for the grouped-member exclusion, then ``discover_abstain_candidates`` — so the exported
    candidates are exactly the set the residual VLM lane would adjudicate. No store, no VLM.
    Returns ``[(candidate, ocr_preview), ...]``."""
    groups, _states = discover_artifact_groups(ordered_chunks, doc_id)
    grouped_ids = {mid for g in groups for mid in g["member_ids"]}
    candidates = discover_abstain_candidates(ordered_chunks, doc_id, grouped_ids)
    by_id = {str(c.get("id")): c for c in ordered_chunks}
    return [(cand, _join_member_ocr(cand.get("member_ids") or [], by_id)) for cand in candidates]


def _parse_adjudication(raw, member_ids: list) -> tuple:
    """Parse the §3c VLM reply into ``(decision, ids)``. Accepts a strict JSON object or one
    embedded in prose/fences. A reply that is no JSON object, or one without a decision, is
    ``("error", None)`` — the call failed, it is not the model declining; it must not let the run
    complete or be stored as an answer (review, 2026-09-24). A non-``merge`` decision, or a member
    set that is not a ≥2 subset of ``member_ids`` → ``("abstain", None)`` (no group).
    ``member_ids`` returned for a merge is the in-order, de-duplicated subset the VLM chose."""
    member_set = set(member_ids)
    obj = None
    try:
        obj = raw if isinstance(raw, dict) else json.loads(raw)
    except Exception:
        try:
            match = re.search(r"\{.*\}", str(raw), re.DOTALL)
            obj = json.loads(match.group(0)) if match else None
        except Exception:
            obj = None
    if not isinstance(obj, dict):
        return "error", None
    decision = str(obj.get("decision") or "").strip().lower()
    if not decision:
        return "error", None
    if decision != "merge":
        return ("split" if decision == "split" else "abstain"), None
    raw_ids = obj.get("member_ids")
    if not isinstance(raw_ids, list):
        return "abstain", None  # missing/non-list ids on merge — do not invent the full candidate
    ids = [str(i) for i in raw_ids]
    if any(i not in member_set for i in ids):
        return "abstain", None  # extras → not a real subset; do not filter-and-merge the rest
    ids = list(dict.fromkeys(ids))  # de-dup, keep order
    if len(ids) < 2:  # a merge of <2 → not a usable edge
        return "abstain", None
    return "merge", ids


def _resolve_adjudication_bundle(tenant_id, model_id, language):
    """Resolve the configured IMAGE2TEXT bundle + adjudication system prompt for the §3c lane,
    or ``None`` when the lane is off (empty ``model_id``) or the bundle is unresolvable/invalid
    (fail-closed to abstain). Shared by the production lane and the P2-4b eval snapshot so both
    speak to the SAME model the picker selected."""
    model_id = str(model_id or "").strip()
    if not model_id:
        return None
    try:
        from api.db.joint_services.tenant_model_service import get_model_config_by_id
        from api.db.services.llm_service import LLMBundle
        from common.constants import LLMType

        model_config = get_model_config_by_id(tenant_id, LLMType.IMAGE2TEXT, model_id)
        bundle = LLMBundle(tenant_id, model_config, lang=language)
        return bundle, load_prompt("artifact_group_adjudication")
    except Exception:
        logging.warning("artifact_enrichment: §3c VLM bundle unresolvable (model=%s) — abstain all", model_id, exc_info=True)
        return None


async def _adjudicate_candidate(cand, bundle, system_prompt, storage_get, crop_exists=None, take_call=None) -> tuple:
    """Adjudicate ONE abstain candidate: load its member crops, ask the model, parse. Returns
    ``(decision, ids)`` with ``decision`` in ``merge|split|abstain|no_crop|error`` — the FULL raw
    decision (split vs abstain distinguished), which the production lane collapses to a merge set
    but the P2-4b eval keeps. Fail-closed: a missing crop → ``no_crop``, an LLM/parse/import failure
    → ``error`` (both = no merge). NEVER a union crop; one data-URI per member, reading order.
    ``take_call`` (the lane's call bound, invariant 212) is asked right before the model call, so
    only a real call counts; ``False`` → ``error`` without a call."""
    member_ids = [str(m) for m in (cand.get("member_ids") or [])]
    crop_ids = [str(c) for c in (cand.get("crop_img_ids") or [])]
    if len(member_ids) < 2:
        return "abstain", None
    if len(crop_ids) != len(member_ids):
        return "no_crop", None  # fewer (or extra) crop ids than members → a missing member crop
    try:
        # Inside the try so a broken vision_pipeline import fail-CLOSES to abstain (kimi Low 1),
        # never propagates out of the residual lane to fail enrichment.
        from api.db.services.vision_pipeline import _image_to_data_uri

        uris = []
        for cid in crop_ids:
            im = await thread_pool_exec(id2image, cid, storage_get) if cid else None
            uri = _image_to_data_uri(im) if im is not None else None
            if uri is None:
                # The storage client answers None for a missing object AND for a failed read. An
                # object that exists but could not be read is a transient failure (retry), not a
                # missing crop that lets the run complete (review, 2026-09-24).
                if cid and crop_exists is not None and await thread_pool_exec(img_id_exists, cid, crop_exists):
                    logging.warning("artifact_enrichment: §3c crop %s exists but could not be read — error", cid)
                    return "error", None
                return "no_crop", None  # any missing member crop → cannot adjudicate
            uris.append(uri)
        locator = json.dumps({"member_ids": member_ids, "reason": cand.get("reason")})
        if take_call is not None and not take_call():
            return "error", None
        raw = await bundle.async_chat(system_prompt, [{"role": "user", "content": locator}], {}, images=uris)
        from rag.llm.chat_model import ERROR_PREFIX

        if isinstance(raw, str) and raw.lstrip().startswith(ERROR_PREFIX):
            # The chat layer reports a failed call (unreachable model, auth, quota) as an
            # "**ERROR**: ..." reply, not an exception. It is an error, never a model verdict.
            logging.warning("artifact_enrichment: §3c VLM call failed for %s: %s", member_ids, raw[:300])
            return "error", None
        return _parse_adjudication(raw, member_ids)
    except Exception:
        logging.warning("artifact_enrichment: §3c adjudication failed for %s — abstain", member_ids, exc_info=True)
        return "error", None


_SETTLED_DECISIONS = ("merge", "split", "abstain")


def _decision_field(model_id, cand, parse_generation=None) -> str:
    """Hash field of one candidate's decision: everything the answer depends on — lane version,
    model, members, crops, the candidate's reason (it is in the prompt) and the parse generation
    (a reparse re-renders crops under the same ids, so an old answer must not survive it)."""
    from common.constants import ARTIFACT_ENRICHMENT_VLM_VERSION

    ident = json.dumps([ARTIFACT_ENRICHMENT_VLM_VERSION, str(model_id or "").strip(),
                        [str(m) for m in (cand.get("member_ids") or [])],
                        [str(c) for c in (cand.get("crop_img_ids") or [])],
                        str(cand.get("reason") or ""), str(parse_generation or "")])
    return xxhash.xxh64(ident.encode("utf-8")).hexdigest()


class _DecisionStore:
    """The lane's settled decisions for one document (Redis hash), so a retry after failed calls
    re-asks only the failed candidates (invariant 153e) and a later re-enrichment only NEW
    candidates (invariant 156). A reparse starts a new parse generation, so its candidates simply
    miss; the hash is deleted at that reparse and at document delete (RC-51, invariant 216,
    ``DocumentService.drop_artifact_enrichment_vlm_decisions``). A Redis failure is logged and costs only a
    re-ask; it never changes a decision."""

    def __init__(self, kb_id, doc_id):
        from rag.utils.redis_conn import REDIS_CONN
        from rag.utils.vision_rag import artifact_enrichment_vlm_decisions_key

        self._redis = REDIS_CONN.REDIS
        self._key = artifact_enrichment_vlm_decisions_key(kb_id, doc_id)

    def get(self, field):
        try:
            raw = self._redis.hget(self._key, field)
        except Exception:
            logging.warning("artifact_enrichment: §3c decision store read failed (%s) — re-asking", self._key, exc_info=True)
            return None
        if raw is None:
            return None
        stored = json.loads(raw)
        return stored["decision"], stored["ids"]

    def put(self, field, decision, ids):
        try:
            self._redis.hset(self._key, field, json.dumps({"decision": decision, "ids": ids}))
        except Exception:
            logging.warning("artifact_enrichment: §3c decision store write failed (%s)", self._key, exc_info=True)


async def adjudicate_abstain_candidates(*, candidates, tenant_id, kb_id, model_id, language="English", doc_id=None, cancel_check=None, parse_generation=None) -> set:
    """RFC §3c (P2-2): the residual local-VLM lane. For each abstain candidate
    (``discover_abstain_candidates``), load its member CROPS and ask the CONFIGURED IMAGE2TEXT
    model (``model_id`` — the dataset's ``artifact_enrichment_vlm_model`` picker, never the tenant
    default) whether they are one artifact (merge), separate (split), or unclear (abstain).

    Returns the SET of ``frozenset(member_ids)`` the VLM MERGED — edges the caller unions into the
    same group machinery (so a VLM-formed group is downstream-indistinguishable from a
    deterministic one). Fail-CLOSED to abstain (→ no merge, the honest P1 leftover) on every
    uncertain path: empty ``model_id`` (lane OFF), an unresolvable/invalid IMAGE2TEXT bundle, a
    missing member crop, an LLM error, unparseable output, a non-``merge`` decision, or a returned
    id set not a ≥2 subset of the candidate. Stops calling after the first ``error`` decision and
    after ``ARTIFACT_ENRICHMENT_VLM_CALL_CAP`` store misses (0 = unbounded); every later miss is an
    ``error`` without a call, so the run raises and is not stamped (invariant 212, never a silent
    overflow). A stored answer is still reused after a stop. NEVER invents boxes / rewrites OCR (prompt-forbidden; only the decision +
    the member-id subset is consumed). Crops are loaded per member (``id2image``), never a union.
    Telemetry-logged. Pure w.r.t. the store — writes nothing; the caller mints via the §5 writer.
    """
    merges: set = set()
    if not candidates:
        return merges
    resolved = _resolve_adjudication_bundle(tenant_id, model_id, language)
    if resolved is None:
        if str(model_id or "").strip():
            # A model IS configured but cannot be resolved: the lane failed, it is not "off".
            raise ResidualVlmLaneError(merges, {"unresolvable_model": 1, "candidates": len(candidates)}, model_id)
        return merges  # lane OFF (no picker selection) → honest P1 leftovers
    bundle, system_prompt = resolved
    storage_get = partial(settings.STORAGE_IMPL.get)
    from common import constants

    cap = constants.ARTIFACT_ENRICHMENT_VLM_CALL_CAP
    if cap < 0:
        raise ValueError(f"ARTIFACT_ENRICHMENT_VLM_CALL_CAP must be >= 0, got {cap}")
    stats = {"merge": 0, "split": 0, "abstain": 0, "no_crop": 0, "error": 0, "reused": 0, "calls": 0, "stopped_at_cap": False}
    stopped = False  # after the first error or at the cap: no further call this run

    def _take_call():
        # Counts only a real model call: a candidate that ends before it (no_crop, < 2 members)
        # is never stored, so counting it would spend the bound again on every run.
        nonlocal stopped
        if cap and stats["calls"] >= cap:
            stopped = True
            stats["stopped_at_cap"] = True
            return False
        stats["calls"] += 1
        return True

    # With a doc_id (the production handler), settled answers survive a failed run: its retry
    # re-asks only the failed candidates. Without one (unit callers) every candidate is asked.
    store = _DecisionStore(kb_id, doc_id) if doc_id else None

    for cand in candidates:
        if cancel_check:
            cancel_check()  # outside _adjudicate_candidate's catch-all: a cancel must propagate
        field = _decision_field(model_id, cand, parse_generation) if store else None
        settled = store.get(field) if store else None
        if settled:
            decision, ids = settled
            stats["reused"] += 1
        elif stopped:
            decision, ids = "error", None
        else:
            decision, ids = await _adjudicate_candidate(cand, bundle, system_prompt, storage_get, partial(settings.STORAGE_IMPL.obj_exist), _take_call)
            if decision == "error":
                stopped = True
            elif store and decision in _SETTLED_DECISIONS:
                if cancel_check:
                    # One call can outlast the lease (timeout x retries): a run that lost it, or was
                    # cancelled by a delete, must not write the hash after the drop (invariant 221, RC-60).
                    cancel_check()
                store.put(field, decision, ids)
        stats[decision] = stats.get(decision, 0) + 1
        if decision == "merge" and ids:
            merges.add(frozenset(ids))

    logging.info("artifact_enrichment: §3c VLM adjudication model=%s stats=%s merges=%d", str(model_id or "").strip(), stats, len(merges))
    if stats["error"]:
        # Any failed call means the lane did not finish its job: surface it (the caller keeps the
        # merges that did succeed but must not stamp the VLM version, so the doc retries — and the
        # retry reuses every settled answer from the store).
        raise ResidualVlmLaneError(merges, stats, model_id)
    # The store is NOT cleared on a complete run: a decision is keyed by lane version + model +
    # members + crops, so it stays valid, and a later re-enrichment (an analysis-version bump,
    # invariant 156) reuses it instead of paying for the same answer again.
    return merges


class ResidualVlmLaneError(RuntimeError):
    """The §3c residual-VLM lane could not finish: the configured model is unresolvable or some
    adjudication calls failed. Carries the merges that DID succeed so the caller can still use
    them, and the stats for the operator-visible message."""

    def __init__(self, merges: set, stats: dict, model_id):
        self.merges = merges
        self.stats = stats
        self.model_id = str(model_id or "").strip()
        failed = stats.get("error", 0) or stats.get("unresolvable_model", 0)
        super().__init__(f"grouping VLM {self.model_id!r} failed ({failed} failed; stats {stats})")


async def adjudicate_decisions_for_eval(*, candidates, tenant_id, kb_id, model_id, language="English") -> list:
    """P2-4b eval snapshot: the SAME residual-VLM lane, but returns the FULL per-candidate raw
    decision (``merge``/``split``/``abstain``/``no_crop``/``error``) instead of collapsing to a
    merge set — so the A/B metric can tell a false SPLIT from an abstain (a missed merge). Shares
    ``_resolve_adjudication_bundle`` + ``_adjudicate_candidate`` with the production lane, so the
    snapshot measures the real model the picker selected. Returns
    ``[{"member_ids", "decision", "merged_ids"}, ...]``. An unresolvable bundle (wrong/missing
    model) ⇒ every candidate ``lane_off`` — DISTINCT from a genuine ``abstain`` so a caller can tell
    "the lane never ran" from "the model declined to merge" (kimi Low 4); the metric still normalizes
    ``lane_off`` to an abstain OUTCOME, so scoring is unaffected."""
    resolved = _resolve_adjudication_bundle(tenant_id, model_id, language)
    if resolved is None:
        return [{"member_ids": [str(m) for m in (c.get("member_ids") or [])], "decision": "lane_off", "merged_ids": None} for c in candidates]
    bundle, system_prompt = resolved
    storage_get = partial(settings.STORAGE_IMPL.get)
    out = []
    for cand in candidates:
        decision, ids = await _adjudicate_candidate(cand, bundle, system_prompt, storage_get, partial(settings.STORAGE_IMPL.obj_exist))
        out.append({"member_ids": [str(m) for m in (cand.get("member_ids") or [])], "decision": decision, "merged_ids": ids})
    return out


def _merge_kind(mids: list, by_id: dict) -> str:
    """artifact_group_kind for a VLM-formed group (display only — collapse/card/§6-4 key on the
    field's PRESENCE + the gid, not its value). A labelled member ⇒ caption_bind; all-visual ⇒
    table/formula; else paragraph."""
    if any(_kind_number(by_id[m]) for m in mids):
        return "caption_bind"
    types = {_doc_type(by_id[m]) for m in mids if _doc_type(by_id[m])}
    if types and types <= _VISUAL_DOC_TYPES:
        return "table" if "table" in types else "formula"
    return "paragraph"


def build_groups_from_merges(merges, ordered_chunks: list, doc_id: str) -> list:
    """Turn §3c VLM merge decisions (``frozenset(member_ids)``) into tier1 group dicts of the SAME
    shape + IDENTITY as ``discover_artifact_groups`` — so a VLM-formed group is
    downstream-indistinguishable (same ``artifact_group_id`` = xxhash over the ORDERED member keys,
    same §5 writer / §6 collapse / §8 card).

    OVERLAPPING merges are unioned into ONE group before minting. The VLM adjudicates candidates
    independently, and ``discover_abstain_candidates`` can surface candidates that SHARE a member —
    a tie-run emits ``{i,i+1}`` and ``{i+1,i+2}``; a same-label caption fan can span a page chain.
    Two MERGE verdicts touching the same chunk describe ONE artifact, so we take the connected
    components of the merge sets (union-find, order-independent) and mint one group per component.
    This preserves the invariant every downstream stage relies on — a chunk belongs to AT MOST ONE
    group (a chunk stamped with two gids would corrupt §6 collapse and §5e GC). Members are ordered
    by reading order (position in ``ordered_chunks``); a component with <2 resolvable members is
    dropped; ``artifact_group_ord`` is a placeholder reassigned by ``merge_vlm_groups``."""
    by_id = {str(c.get("id")): c for c in ordered_chunks}
    pos = {str(c.get("id")): i for i, c in enumerate(ordered_chunks)}

    # Union the (possibly overlapping) merge sets into connected components over RESOLVABLE members
    # only. A member absent from ``ordered_chunks`` never enters the graph, so a merge with <2
    # resolvable members contributes no edge and mints nothing (same as the old <2 drop).
    parent: dict = {}

    def find(x):
        parent.setdefault(x, x)
        root = x
        while parent[root] != root:
            root = parent[root]
        while parent[x] != root:
            parent[x], x = root, parent[x]
        return root

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for members in merges:
        mids = [str(m) for m in members if str(m) in by_id]
        for other in mids[1:]:
            union(mids[0], other)

    components: dict = {}
    for node in parent:
        components.setdefault(find(node), []).append(node)

    out = []
    for members in components.values():
        mids = sorted(members, key=lambda m: pos[m])  # reading order; every member resolvable
        if len(mids) < 2:
            continue
        member_keys = [_member_key(by_id[m]) for m in mids]
        gid = xxhash.xxh64(("group::" + str(doc_id) + "::" + ",".join(member_keys)).encode("utf-8", "surrogatepass")).hexdigest()
        out.append({
            "artifact_group_id": gid,
            "artifact_group_kind": _merge_kind(mids, by_id),
            "member_ids": mids,
            "member_keys": member_keys,
            "artifact_group_n": len(mids),
            "artifact_group_ord": 0,
        })
    return out


def merge_vlm_groups(det_groups: list, vlm_groups: list, ordered_chunks: list) -> list:
    """Combine the deterministic groups with the §3c VLM-formed groups into one ordered list.
    Dedup by ``artifact_group_id`` (a VLM group can never touch an already-grouped member, so a
    collision is not reachable — defensive), then reassign ``artifact_group_ord`` by the reading
    order of each group's first member, so the ordinal is deterministic across a re-mint. Every
    group member is a chunk id from ``ordered_chunks`` (det groups walk it; VLM groups filter to it),
    so ``pos[m]`` must resolve — a KeyError here is a real membership bug and MUST surface, never be
    masked by a sentinel."""
    pos = {str(c.get("id")): i for i, c in enumerate(ordered_chunks)}
    seen = {g["artifact_group_id"] for g in det_groups}
    combined = list(det_groups)
    for g in vlm_groups:
        if g["artifact_group_id"] not in seen:
            seen.add(g["artifact_group_id"])
            combined.append(g)
    combined.sort(key=lambda g: min(pos[m] for m in g["member_ids"]))
    for ordinal, g in enumerate(combined):
        g["artifact_group_ord"] = ordinal
    return combined


# ---------------------------------------------------------------------------
# §5c-2 — ordinary (native-text) GROUP point writer + member stamp
# ---------------------------------------------------------------------------

def _join_member_ocr(member_ids: list, chunk_by_id: dict) -> str:
    """Join members' OCR in reading order for the GROUP point's content. Markup is
    stripped (a table member's HTML must not land in the joined OCR — it would trip
    the grounder's Path-1 `<table` detection, RFC §5). A trailing hyphen glues
    without a space (a broken word), else members join on a newline."""
    parts = [strip_markup(chunk_by_id.get(mid, {}).get("content_with_weight") or "").strip() for mid in member_ids]
    parts = [p for p in parts if p]
    if not parts:
        return ""
    joined = parts[0]
    for nxt in parts[1:]:
        joined = joined[:-1] + nxt if joined.endswith("-") else joined + "\n" + nxt
    return joined


# A parser crop (DoclingParser.crop / RAGFlowPdfParser.crop) is composed on a (245,245,245)
# canvas as: [dimmed context above] GAP [region piece(s), GAP-separated] GAP [dimmed context
# below] GAP, the context bands darkened by a 50%-black overlay (no band pixel above 127 before
# encoding). Stored crops are JPEG, so nothing is matched exactly: a GAP separator is a run of
# flat, canvas-coloured rows (JPEG ringing included), and a context band is judged as a WHOLE —
# dark on average and (virtually) never paper white, which every region row reaches. Single rows
# inside a band (a shaded box on the page, a ringing pixel) do not decide anything.
_CROP_CANVAS = 245
_GAP_MEAN_TOL = 6
_GAP_SPREAD_MAX = 60
_GAP_MIN_ROWS = 3  # GAP is 6 rows; JPEG may soften the ones next to content
_BAND_MEAN_MAX = 150
# Paper white is 252+; canvas pixels beside a band narrower than the canvas stay <= ~251.
_PAPER_WHITE = 252
_BAND_WHITE_SHARE_MAX = 0.005
# Display-panel object version: v2 = members stitched WITHOUT their context bands; v3 = same pixels,
# plus the member layout (display_members_json) the citation hover highlights (invariant 157).
GROUP_DISPLAY_VERSION = "v3"
_MEMBER_SPACING = 8


def _gap_runs(gap) -> list:
    """``[(start, end_exclusive)]`` runs of at least ``_GAP_MIN_ROWS`` consecutive GAP rows."""
    runs, start = [], None
    for idx, is_gap in enumerate(list(gap) + [False]):
        if is_gap and start is None:
            start = idx
        elif not is_gap and start is not None:
            if idx - start >= _GAP_MIN_ROWS:
                runs.append((start, idx))
            start = None
    return runs


def _is_context_band(rows) -> bool:
    # Judge the band's own pixels: canvas-coloured ones (beside a band narrower than the canvas)
    # would lift the mean of a genuinely dimmed band.
    import numpy as np

    content = rows[np.abs(rows - _CROP_CANVAS) > _GAP_MEAN_TOL]
    return content.size > 0 and content.mean() <= _BAND_MEAN_MAX and (rows >= _PAPER_WHITE).mean() <= _BAND_WHITE_SHARE_MAX


def _strip_crop_context(im):
    """Return the region part of a parser crop, without its dimmed context bands.

    Decodes the crop's own composition (see ``_CROP_CANVAS``): the rows above the FIRST GAP run
    are the top context band, the rows between the LAST inner GAP run and the trailing GAP are the
    bottom band — each dropped only when it really is a band (``_is_context_band``). Trailing GAP
    rows are always dropped. Independent of the parser, zoom and page size; a crop without context
    (a table/figure crop) is returned unchanged apart from trailing canvas rows."""
    import numpy as np

    a = np.asarray(im.convert("L"), dtype=np.int16)
    h = a.shape[0]
    mean = a.mean(axis=1)
    gap = (np.abs(mean - _CROP_CANVAS) <= _GAP_MEAN_TOL) & ((a.max(axis=1) - a.min(axis=1)) <= _GAP_SPREAD_MAX)
    runs = _gap_runs(gap)
    bottom = h
    while bottom > 0 and gap[bottom - 1]:
        bottom -= 1  # trailing canvas
    top = 0
    if runs and runs[0][0] > 0 and _is_context_band(a[: runs[0][0]]):
        top = runs[0][1]
    inner = [r for r in runs if r[1] <= bottom and r[1] > top]
    if inner and inner[-1][1] < bottom and _is_context_band(a[inner[-1][1]:bottom]):
        bottom = inner[-1][0]
    if bottom <= top:
        return im
    return im.crop((0, top, im.width, bottom))


async def _stitch_group_display(gid: str, member_ids: list, chunk_by_id: dict, tenant_id: str, kb_id: str) -> tuple[str, str]:
    """RFC §5 step 4 (§7 dependency): stitch the members' REAL crops into ONE display
    panel (vertical, reading order == member order) and persist it, returning
    ``(display_img_id, display_members_json)`` — or ``("", "")`` (OCR-only) when there is nothing
    to stitch or the panel would be TORN. Never a short panel (a silently torn artifact that looks
    complete). ``display_members_json`` records where each crop-bearing member sits in the panel
    (``{"width", "height", "members": [{"id", "top", "width", "height"}]}``, pixels) so the citation
    hover can highlight the cited member inside its group (invariant 157).

    - A member ABSENT from ``chunk_by_id`` → torn → ``""`` (an integrity failure, not a
      text member). A member present with an empty ``img_id`` is a legitimate text member
      (e.g. a Neygauz continuation paragraph) → skip it, not a miss. A member whose ``img_id``
      is set but whose object fails to load → torn → ``""``.
    - No member carries a crop (native-text GROUP) → ``""`` (OCR-only card; grounder uses
      OCR). The GROUP's own ``img_id`` stays ``""`` regardless.
    - Display is SUPPLEMENTAL (the GROUP already has joined OCR + vectors + members[]), so
      the whole stitch is best-effort: any exception (load, PIL allocation, encode/upload)
      degrades to ``""`` (OCR-only) and is logged, never aborting ingestion. No fixed panel
      cap (contract #2 — no hard caps); an allocation failure is caught here instead. Do NOT
      call ``_transfer_to_tables`` (raises on cross-column/page) or ``_union_bbox``.
    """
    try:
        from PIL import Image

        storage_get = partial(settings.STORAGE_IMPL.get)
        crops = []  # (member_id, crop)
        for mid in member_ids:  # reading order == member order
            member = chunk_by_id.get(mid)
            if member is None:
                logging.warning("artifact_enrichment: group %s member %s missing from chunk_by_id — OCR-only display", gid, mid)
                return "", ""  # torn: an expected member is gone, never a short panel
            img_id = str(member.get("img_id") or "")
            if not img_id:
                continue  # legitimate text member: no crop, not a miss
            im = await thread_pool_exec(id2image, img_id, storage_get)
            if im is None:
                logging.warning("artifact_enrichment: group %s member %s crop %s failed to load — OCR-only display", gid, mid, img_id)
                return "", ""  # torn: an expected crop is missing
            # The panel shows the members only: a TEXT member's parser crop carries dimmed context
            # above and below its region, and stacked members repeated that context line for line.
            # Table/picture/formula crops are cropped without context, so they are never decoded —
            # a figure's own light band must not be mistaken for a separator (inv-156d review).
            crops.append((str(mid), im if _doc_type(member) in _VISUAL_DOC_TYPES else _strip_crop_context(im)))
        if not crops:
            return "", ""  # native-text GROUP: nothing to stitch, OCR-only

        height = sum(c.height for _mid, c in crops) + _MEMBER_SPACING * (len(crops) - 1)
        width = max(c.width for _mid, c in crops)
        panel = Image.new("RGB", (width, height), "white")
        offset, layout = 0, []
        for mid, c in crops:
            panel.paste(c, (0, offset))
            layout.append({"id": mid, "top": offset, "width": c.width, "height": c.height})
            offset += c.height + _MEMBER_SPACING

        holder = {"image": panel}
        await image2id(
            holder,
            partial(settings.STORAGE_IMPL.put, tenant_id=tenant_id),
            f"{gid}.display.{GROUP_DISPLAY_VERSION}",
            kb_id,
            fail_closed=False,  # supplemental display — degrade to OCR-only, never fail ingestion
        )
        # image2id popped "image" and set a str "img_id" (or nothing on best-effort failure);
        # coerce so the -> str contract is honest to a static reader, not "Image | str".
        img_id = str(holder.get("img_id") or "")
        if not img_id:
            return "", ""
        return img_id, json.dumps({"width": width, "height": height, "members": layout})
    except Exception:
        logging.exception("artifact_enrichment: display panel stitch failed for group %s — OCR-only", gid)
        return "", ""


async def restitch_group_displays(*, tenant_id: str, kb_id: str, doc_id: str, commit: bool) -> dict:
    """Rebuild the display panel of every existing GROUP of one document at the current
    ``GROUP_DISPLAY_VERSION`` — no VLM, no re-embedding: only the panel image and the point's
    ``display_img_id`` change (validated field-scoped write). The superseded panel object is KEPT:
    saved chat sessions snapshot the cited ``display_image_id`` (32 sessions cited v1 panels on
    2026-09-24), and deleting it would break their citation images. For groups enriched before
    a panel-format change (v2: members without context; v3: + ``display_members_json`` layout).
    The caller holds the document's enrichment lock. ``commit=False`` only counts.
    Returns ``{"current", "restitched", "ocr_only", "kept_old"}``: ``kept_old`` = a panel could
    not be rebuilt (a member crop missing), so the old one stays and is reported."""
    suffix = f".display.{GROUP_DISPLAY_VERSION}"
    fields = ["id", "artifact_group_id", "kb_id", "doc_id", "display_img_id", VISION_SOURCE_CHUNK_IDS_FIELD]
    text_index = search.index_name(tenant_id)
    stats = {"current": 0, "restitched": 0, "ocr_only": 0, "kept_old": 0}
    # RC-267 (invariant 291): the dataset's current generation, read strictly (payload-only writes below).
    from api.db.services.knowledgebase_service import KnowledgebaseService

    generation = await thread_pool_exec(KnowledgebaseService.get_vision_generation, kb_id)
    if generation is None:
        raise RuntimeError(f"artifact_enrichment: dataset {kb_id} not found")
    for index_nm in (text_index, vision_index_name(tenant_id, kb_id, generation=generation)):
        if not settings.docStoreConn.index_exist(index_nm, kb_id):
            continue
        points, offset, page = {}, 0, 1000
        while True:
            res = await thread_pool_exec(
                settings.docStoreConn.search, fields, [],
                {"doc_id": [doc_id], VISION_SCOPE_FIELD: [VISION_SCOPE_GROUP]}, [],
                OrderByExpr(), offset, page, index_nm, [kb_id],
            )
            found = settings.docStoreConn.get_fields(res, fields) or {}
            points.update({pid: p for pid, p in found.items() if str(p.get("kb_id")) == str(kb_id) and p.get("doc_id") == doc_id})
            if len(found) < page:
                break
            offset += page
        for pid, p in points.items():
            old = str(p.get("display_img_id") or "")
            if not old:
                stats["ocr_only"] += 1  # a native-text GROUP never had a panel
                continue
            if old.endswith(suffix):
                stats["current"] += 1
                continue
            if not commit:
                stats["restitched"] += 1
                continue
            member_ids = [str(m) for m in (p.get(VISION_SOURCE_CHUNK_IDS_FIELD) or [])]
            member_fields = ["id", "img_id", "doc_type_kwd"]  # doc type decides whether a crop carries context
            res = await thread_pool_exec(
                settings.docStoreConn.search, member_fields, [], {"id": member_ids}, [],
                OrderByExpr(), 0, max(len(member_ids), 1), text_index, [kb_id],
            )
            chunk_by_id = {str(cid): {"id": cid, **row} for cid, row in (settings.docStoreConn.get_fields(res, member_fields) or {}).items()}
            gid = str(p.get("artifact_group_id") or pid)
            new, layout = await _stitch_group_display(gid, member_ids, chunk_by_id, tenant_id, kb_id)
            if not new:
                stats["kept_old"] += 1  # the stitch logged why; the old panel stays visible
                continue
            fields_to_write = {"display_img_id": new, "display_members_json": layout}
            if settings.docStoreConn.set_payload_fields(index_nm, kb_id, pid, fields_to_write, expect_doc_id=doc_id) is None:
                raise RuntimeError(f"artifact_enrichment: GROUP {pid} vanished while re-stitching its panel")
            stats["restitched"] += 1
    return stats


async def build_and_index_ordinary_groups(*, tenant_id, kb_id, doc_id, docnm, language, parser_config, groups, chunk_by_id, embedding_model, cancel_check=None) -> int:
    """Mint an ORDINARY (native-text) tier1 GROUP point per group and stamp its
    members (RFC §5 native path). Returns the number of GROUP points written.

    Writes ONLY new GROUP points + field-scoped member stamps — never re-embeds or
    re-inserts a tier0 member (RFC "no member re-embed"), never `update()`. The
    member stamp goes through the §9 validated `set_payload_fields` (same-(kb,doc)
    check). Idempotent: the point id IS the artifact_group_id, so a re-mint upserts;
    member stamps are idempotent. Order (RFC §5, grok): insert the GROUP point,
    THEN stamp members — never leave a member pointing at a not-yet-written parent.
    """
    from rag.svr.task_executor import embedding

    index_nm = search.index_name(tenant_id)
    eng = is_english([docnm or ""])
    written = 0
    for group in groups:
        if cancel_check:
            cancel_check()
        gid = group["artifact_group_id"]
        member_ids = group["member_ids"]
        joined = _join_member_ocr(member_ids, chunk_by_id)
        if not joined:
            logging.info("artifact_enrichment: group %s has no member OCR; skipping", gid)
            continue
        display_img_id, display_members_json = await _stitch_group_display(gid, member_ids, chunk_by_id, tenant_id, kb_id)
        point = {
            "id": gid,  # ranked chunk_id == artifact_group_id (RFC §5); _to_qdrant_point_id uuid5s it for storage
            "doc_id": doc_id,
            "kb_id": kb_id,
            "docnm_kwd": docnm or "",
            VISION_SCOPE_FIELD: VISION_SCOPE_GROUP,
            "artifact_group_id": gid,
            "artifact_group_kind": group["artifact_group_kind"],
            "artifact_group_ord": group.get("artifact_group_ord", 0),
            "artifact_group_n": group["artifact_group_n"],
            VISION_SOURCE_CHUNK_IDS_FIELD: list(member_ids),
            "available_int": 1,  # members are available_int=1 by the loader gate
            "img_id": "",
            # Panel stitch of member crops in reading order (§5d-2) + where each member sits in it
            # (invariant 157 hover highlight); "" (OCR-only) for a native-text GROUP or a torn panel.
            "display_img_id": display_img_id,
            "display_members_json": display_members_json,
        }
        # content_with_weight + content_ltks/sm_ltks from the (markup-free) joined OCR.
        tokenize(point, joined, eng, language=language or "English")
        # Dense (+ optional sparse) of the joined OCR — mutates `point` in place.
        await embedding([point], embedding_model, parser_config, callback=lambda **_k: None)
        errs = await thread_pool_exec(settings.docStoreConn.insert, [point], index_nm, kb_id)
        if errs:  # insert returns [] on success, error strings otherwise
            raise RuntimeError(f"artifact_enrichment: failed to insert GROUP point {gid}: {errs}")
        # Stamp each member with the parent id + ordinal (never artifact_group_kind).
        # Fail closed: set_payload_fields returns None for a missing / cross-(kb,doc)
        # point — leaving a retrievable GROUP whose children do not point back at it.
        # Raise so the version is NOT stamped and settle re-enriches (RFC §5).
        for ordinal, mid in enumerate(member_ids):
            stamped = settings.docStoreConn.set_payload_fields(
                index_nm, kb_id, mid,
                {"artifact_group_id": gid, "artifact_group_ord": ordinal},
                expect_doc_id=doc_id,
            )
            if stamped is None:
                raise RuntimeError(f"artifact_enrichment: member {mid} of GROUP {gid} could not be stamped (missing/cross-doc)")
        written += 1
    return written


# ---------------------------------------------------------------------------
# §5d — vision-authoritative GROUP writer (F1 late pool)
# ---------------------------------------------------------------------------

# Visual doc_type_kwd set — mirrors the mint's native-skip (task_executor
# _region_chunk_candidates): only a genuinely visual chunk gets a `::region::` id.
_VISUAL_DOC_TYPES = frozenset({"image", "picture", "figure", "table", "formula", "equation"})


def _member_region_candidates(doc_id: str, chunk: dict) -> tuple[list[str], str]:
    """The region-point ids the vision mint (task_executor) can have minted for a member, WITHOUT re-encoding —
    the RFC forbids reverse-looking-up source_chunk_ids_kwd (page units store it as every chunk on the page →
    N-scale flood). Returns ``(block_ids, region_id)``: one `::block::{chunk}::{block_id}::{page}` id per visual
    (block, page), and the `::region::{chunk_id}` id when the member is an img_id region candidate ("" otherwise).
    A plain text member yields neither (not a miss).

    Which of them exist is the mint's decision: invariant 208 cuts a structural block only on pages with a vision
    frame, and a chunk with no structural cut keeps its parser region crop
    (_load_structural_region_vision_units / _load_region_vision_units). ``_minted_member_region_ids`` resolves it
    from the stored points."""
    from rag.svr.task_executor import _is_visual_block, _parse_chunk_source_blocks, _region_position_int

    cid = str(chunk.get("id") or "")
    block_ids = []
    for block in _parse_chunk_source_blocks(chunk):
        if not _is_visual_block(block):
            continue
        for page_num in sorted({pos[0] for pos in (block.get("positions") or [])}):
            block_ids.append(xxhash.xxh64(
                f"vision::{doc_id}::block::{cid}::{block['id']}::{page_num}".encode("utf-8", "surrogatepass")
            ).hexdigest())
    # The `::region::` candidate (img_id region candidate). The mint's native-skip keys off
    # source_region_provenance, which is NOT on the text-index chunk enrichment loads — a Docling
    # PREVIEW img_id on ordinary prose would otherwise derive a region id that was never minted, forcing
    # the whole group to OCR-fallback. Gate on the same visual doc_type_kwd set the mint's native-skip
    # uses so only a genuinely visual chunk has a `::region::` candidate.
    region_id = ""
    if chunk.get("img_id") and _region_position_int(chunk) \
            and str(chunk.get("doc_type_kwd") or "").strip().lower() in _VISUAL_DOC_TYPES:
        region_id = xxhash.xxh64(f"vision::{doc_id}::region::{cid}".encode("utf-8", "surrogatepass")).hexdigest()
    return block_ids, region_id


def _minted_member_region_ids(candidates: tuple[list[str], str], minted: set[str]) -> list[str] | None:
    """The member's minted region ids: its stored block points, else its stored region point (the mint's skip rule:
    a chunk with any structural cut gets no region unit). ``[]`` for a text member; None when a visual member has
    no stored point at all, a true miss that sends the group to its fallback.

    Existence is the mint's decision because vision indexing is fail-closed: a unit the mint decided to cut cannot
    be silently absent. It also holds for documents indexed before invariant 208 (every block was cut) and in the
    gap before backfill B2 (design_RC28 §16.4)."""
    block_ids, region_id = candidates
    if not block_ids and not region_id:
        return []
    stored_blocks = [rid for rid in block_ids if rid in minted]
    if stored_blocks:
        return stored_blocks
    if region_id and region_id in minted:
        return [region_id]
    return None


def pool_group_vectors(member_lates: list, vision_model, parser_config: dict) -> dict:
    """A vision GROUP's named vectors from its members' stacked lates (RFC §5 F1): the late pooled to the largest
    member's rows, the dense pooled from it with the KB's strategy, and the global when the KB searches three stages.
    Shared by the group writer and backfill B2 (design_RC28 §16.14)."""
    import numpy as np

    target = max(m.shape[0] for m in member_lates)
    group_late = vision_model.pool_multivector_rows(np.vstack(member_lates), max_rows=target)
    # The page writer's rule (_encode_vision_units): without the toolkit the dataset strategy is not used (RC-247).
    use_toolkit = vision_use_toolkit(parser_config) and is_toolkit_available()
    vision_dense = vision_model.pool_multivector_toolkit(
        group_late, strategy=vision_pool_strategy(parser_config) if use_toolkit else "row_mean",
        max_rows=vision_pool_max_rows(parser_config),
        model_name=parser_config.get("vision_retrieval_id") or "",
    )
    vectors = {
        VISION_DENSE_VECTOR_FIELD: vision_dense.tolist() if hasattr(vision_dense, "tolist") else vision_dense,
        VISION_LATE_VECTOR_FIELD: group_late.tolist() if hasattr(group_late, "tolist") else group_late,
    }
    if vision_search_stages(parser_config) >= 3 and hasattr(vision_model, "pool_multivector"):
        gv = vision_model.pool_multivector(group_late)
        vectors[VISION_GLOBAL_VECTOR_FIELD] = gv.tolist() if hasattr(gv, "tolist") else gv
    return vectors


async def build_and_index_vision_groups(*, task, groups, chunk_by_id, vision_model, cancel_check=None, generation_check=None) -> tuple[int, list]:
    """Mint VISION-authoritative tier1 GROUP points (RFC §5, F1 late pool) for a
    vision-ON doc. Returns ``(vision_written, ordinary_fallback_groups)``: a group
    whose members yield no region id, or where ANY derived region id has no stored
    late, goes into ``ordinary_fallback_groups`` (caller mints it via the 5c-2
    writer) — NEVER a subset concat (RFC §5 F1).

    F1: ``group_late = pool_multivector_rows(concat, max_rows=max(member late
    rows))`` — the data-derived, unit-aligned budget (no fixed cap). ``vision_dense``
    = ``pool_multivector_toolkit(group_late, ...)`` over group_late, with the KB's
    own strategy/model. Vision point → the vision index; the text twin (same
    artifact_group_id) is DELETED so RRF cannot double-count the parent.

    RC-267 (N18, invariant 291): the vision index is the task's stamped generation; ``generation_check`` (raises
    when the dataset moved on) runs after each GROUP insert and before its text-index changes (twin delete, member
    stamps), so no text change pairs with a GROUP point that a newer generation does not hold.
    """
    import numpy as np

    from rag.svr.task_executor import _effective_vision_parser_config

    doc_id = task["doc_id"]
    kb_id = task["kb_id"]
    tenant_id = task["tenant_id"]
    language = task.get("language") or "English"
    pc = _effective_vision_parser_config(task)
    vindex = vision_index_name(tenant_id, kb_id, generation=task_vision_generation(task))
    text_index = search.index_name(tenant_id)
    eng = is_english([task.get("name") or ""])

    vision_written = 0
    fallback = []
    for group in groups:
        if cancel_check:
            cancel_check()
        gid = group["artifact_group_id"]
        member_ids = group["member_ids"]
        # Candidate region ids PER MEMBER, in reading order (member order; block/page
        # order within a member). A text member has none.
        member_candidates = [(mid, _member_region_candidates(doc_id, chunk_by_id.get(mid, {"id": mid}))) for mid in member_ids]
        candidate_ids = [rid for _mid, (blocks, region) in member_candidates for rid in [*blocks, region] if rid]
        if not candidate_ids:
            fallback.append(group)  # no vision units → OCR-only ordinary GROUP
            continue
        late_map = settings.docStoreConn.retrieve_vision_vectors(candidate_ids, vindex)

        def _usable(rid):
            late = late_map.get(rid, {}).get("vision_late")
            arr = np.asarray(late, dtype=np.float32) if late is not None else None
            return arr if (arr is not None and arr.ndim == 2 and arr.shape[0] > 0) else None

        # Each member's minted region ids (invariant 208: what the mint cut = the points stored for it). A visual
        # member with no stored point, or a minted point without a usable late → fall back for the WHOLE group (no
        # subset concat).
        # Existence is read apart from the lates: retrieve_vision_vectors omits a stored point without a late.
        minted = set(settings.docStoreConn.get_points_payloads(candidate_ids, [vindex]))
        member_region_ids = [(mid, _minted_member_region_ids(candidates, minted)) for mid, candidates in member_candidates]
        all_region_ids = [rid for _mid, rids in member_region_ids for rid in rids or []]
        missing = any(rids is None for _mid, rids in member_region_ids) or any(_usable(rid) is None for rid in all_region_ids)

        # Stack each member's region lates into one member-late; target = the
        # LARGEST single member's rows (F1 "one member's worth", RFC §5) — a
        # data-derived, unit-aligned budget, never a fixed cap.
        member_lates = [np.vstack([_usable(rid) for rid in rids]) for _mid, rids in member_region_ids if rids] if not missing else []
        if missing or not member_lates:
            fallback.append(group)
            continue
        vectors = pool_group_vectors(member_lates, vision_model, pc)

        joined = _join_member_ocr(member_ids, chunk_by_id)
        display_img_id, display_members_json = await _stitch_group_display(gid, member_ids, chunk_by_id, tenant_id, kb_id)
        point = {
            "id": gid,
            "doc_id": doc_id,
            "kb_id": kb_id,
            "docnm_kwd": task.get("name") or "",
            VISION_SCOPE_FIELD: VISION_SCOPE_GROUP,
            "artifact_group_id": gid,
            "artifact_group_kind": group["artifact_group_kind"],
            "artifact_group_ord": group.get("artifact_group_ord", 0),
            "artifact_group_n": group["artifact_group_n"],
            VISION_SOURCE_CHUNK_IDS_FIELD: list(member_ids),
            "artifact_group_region_ids": list(all_region_ids),
            "available_int": 1,
            "img_id": "",
            # Panel stitch of member crops in reading order (§5d-2) + where each member sits in it
            # (invariant 157 hover highlight); "" (OCR-only) when no member carries a crop or the
            # panel would be torn.
            "display_img_id": display_img_id,
            "display_members_json": display_members_json,
            **vectors,
        }
        # OCR for sparse/text (content_ltks); markup already stripped by the joiner.
        tokenize(point, joined, eng, language=language)

        errs = await thread_pool_exec(settings.docStoreConn.insert, [point], vindex, kb_id)
        if errs:
            raise RuntimeError(f"artifact_enrichment: failed to insert vision GROUP {gid}: {errs}")
        if generation_check:
            generation_check()
        # Dual-index dedup: drop any text twin of this artifact_group_id so RRF
        # (keyed doc_id::group::gid) cannot merge two branches for one parent.
        await thread_pool_exec(settings.docStoreConn.delete, {"id": gid}, text_index, kb_id)
        # Stamp members on the TEXT index (ordinary child ids), fail-closed.
        for ordinal, mid in enumerate(member_ids):
            stamped = settings.docStoreConn.set_payload_fields(
                text_index, kb_id, mid,
                {"artifact_group_id": gid, "artifact_group_ord": ordinal},
                expect_doc_id=doc_id,
            )
            if stamped is None:
                raise RuntimeError(f"artifact_enrichment: member {mid} of vision GROUP {gid} could not be stamped (missing/cross-doc)")
        vision_written += 1
    return vision_written, fallback


def probe_group_gc_indexes(*, tenant_id, kb_id, vision_generation) -> dict[str, bool]:
    """Invariant 318 (C3-F5 R2-4): one strict existence probe per index the Remint GC touches, the text index and
    the stamped vision collection, all taken BEFORE the first GROUP delete. A failed probe raises here, while
    nothing is deleted yet. A probe failing between ``gc_stale_group_points``'s deletes and
    ``gc_stale_member_stamps`` would lose the removed gid set, and their member stamps would never be cleared.
    Returns ``{index_name: exists}``, passed as ``present=`` to both GC functions."""
    names = (search.index_name(tenant_id), vision_index_name(tenant_id, kb_id, generation=vision_generation))
    return {index_nm: bool(settings.docStoreConn.index_exist_strict(index_nm, kb_id)) for index_nm in names}


async def gc_stale_group_points(*, tenant_id, kb_id, doc_id, keep_gids, vision_generation, present=None) -> set:
    """RFC §5 Remint GC (required). ``artifact_group_id`` is a hash of ordered members, so
    a re-parse with changed membership (A+B → A+B+C) mints a NEW GROUP point and leaves the
    OLD one stored — a stale parent that still ranks and double-chips. Delete every tier1
    GROUP point for this doc whose ``artifact_group_id`` is NOT in ``keep_gids`` (the current
    run's minted set), across BOTH the text index (ordinary GROUPs) and this KB's vision
    collection (vision GROUPs): the vision writer's dual-index dedup only drops the CURRENT
    parent's text twin, never a stale one, so both indexes must be swept.

    ENUMERATE (paginated) then DELETE BY ID — deliberately NOT a ``must_not artifact_group_id``
    delete predicate: the Infinity backend SILENTLY DROPS a ``must_not`` field:value condition
    (``infinity_conn_base``), which would turn the delete into "every GROUP for the doc" and
    wipe the freshly-minted parents. The enumeration uses only ``must`` conditions
    (``{doc_id, vision_scope=group}`` — honored on every backend), computes the stale set in
    Python (artifact_group_id ∉ keep_gids, with a per-point (kb,doc) provenance check), and
    deletes by explicit id scoped to the doc. Sweeps BOTH the text index (ordinary GROUPs) and
    this KB's vision collection (vision GROUPs) — the vision writer's dual-index dedup only drops
    the CURRENT parent's text twin, never a stale one. Empty ``keep_gids`` (the doc is now
    ungrouped) → every GROUP for the doc is stale. A GC failure PROPAGATES (the task retries): a
    silently skipped GC leaves the double-chip §5e exists to prevent. MUST run under the caller's
    per-doc single-flight lock + parse-generation check, so a concurrent reparse run cannot GC
    with a stale keep set. Returns the SET of artifact_group_ids actually removed — the
    authoritative "confirmed removed" contract the ex-member stamp cleanup (§5e-2) consumes (a
    member stamp is cleared only for a gid PROVEN deleted here, never merely "not in keep").

    RC-267 (N19): ``vision_generation`` is the enrichment task's stamp, the collection its writer used; the caller
    checks it against the dataset before calling.

    Invariant 318: ``present`` is ``probe_group_gc_indexes``'s map. Without it, both indexes are probed strictly
    here, before the first delete, so a failed vision probe cannot follow a text delete.
    """
    keep = {str(g) for g in (keep_gids or []) if g}
    fields = ["id", "artifact_group_id", "kb_id", "doc_id"]
    page = 1000
    removed: set[str] = set()
    if present is None:
        present = probe_group_gc_indexes(tenant_id=tenant_id, kb_id=kb_id, vision_generation=vision_generation)
    for index_nm in (search.index_name(tenant_id), vision_index_name(tenant_id, kb_id, generation=vision_generation)):
        if not present[index_nm]:
            continue
        stale_pts: list[str] = []
        stale_gids: list[str] = []
        offset = 0
        while True:  # paginate — never a single "large limit" that could truncate the sweep
            res = await thread_pool_exec(
                settings.docStoreConn.search, fields, [],
                {"doc_id": [doc_id], VISION_SCOPE_FIELD: [VISION_SCOPE_GROUP]}, [],
                OrderByExpr(), offset, page, index_nm, [kb_id],
            )
            found = settings.docStoreConn.get_fields(res, fields) or {}
            for point_id, payload in found.items():
                if str(payload.get("kb_id")) != str(kb_id) or payload.get("doc_id") != doc_id:
                    continue  # provenance: never delete another (kb,doc)'s point
                agid = str(payload.get("artifact_group_id") or "")
                if agid and agid not in keep:
                    stale_pts.append(str(point_id))
                    stale_gids.append(agid)
            if len(found) < page:
                break
            offset += page
        if stale_pts:
            await thread_pool_exec(
                settings.docStoreConn.delete, {"id": stale_pts, "doc_id": [doc_id]}, index_nm, kb_id,
            )
            removed.update(stale_gids)  # only after a successful delete → "confirmed removed"
    return removed


async def gc_stale_member_stamps(*, tenant_id, kb_id, doc_id, removed_gids, present=None) -> int:
    """RFC §5 Remint GC, "rewrite child artifact_group_id" (§5e-2). After the GROUP points of a
    reminted doc are deleted (``gc_stale_group_points`` → ``removed_gids``), a chunk that WAS a
    member of one of those GROUPs still carries its stale ``artifact_group_id``/
    ``artifact_group_ord`` stamp. §6-3a collapse keeps RANKING correct (fetch-miss → the ex-member
    stays tier0), but the stamp is referential debris; clear it so member metadata is consistent
    with the surviving GROUPs.

    Targets ONLY gids PROVEN deleted (``removed_gids``, the confirmed-removed set), never "not in
    the minted set" — so a still-live GROUP's members can never be cleared, and a chunk reparented
    to a NEW gid (not in the removed set) is never touched. Enumeration is a portable ``must``
    MatchAny (``{doc_id, artifact_group_id ∈ removed_gids}`` — no ``exists``/``must_not`` that a
    backend could drop), returning exactly the ex-members on the TEXT index (where members are
    stamped). Each is cleared via the §9 validated ``delete_payload_fields`` (field-scoped,
    same-(kb,doc), never vectors). A real transport failure RAISES → propagates (fail-closed, task
    retries); a benign scoped-refusal (``False``: point vanished / cross-doc) is logged and
    skipped — nothing to clean there, and §6-3a fetch-miss remains the ranking backstop. MUST run
    under the caller's single-flight lock + parse-generation guard (the only writer of
    ``artifact_group_id`` is the enrichment path, so no concurrent reparent within the run).
    Returns the count of stamps cleared.

    Invariant 318: ``present`` is the probe map taken before ``gc_stale_group_points``'s deletes, so no probe runs
    here after them. Without it (a direct call), the text index is probed strictly."""
    removed = [str(g) for g in (removed_gids or []) if g]
    if not removed:
        return 0
    text_index = search.index_name(tenant_id)
    exists = present[text_index] if present is not None else settings.docStoreConn.index_exist_strict(text_index, kb_id)
    if not exists:
        return 0
    fields = ["id", "artifact_group_id", "kb_id", "doc_id"]
    page = 1000
    # ENUMERATE fully first, THEN clear — never mutate during offset-pagination. Clearing a stamp
    # removes the row from the `{artifact_group_id ∈ removed}` filter, so deleting inside the
    # paginated loop would shift later rows into already-visited offsets and silently skip them
    # (same enumerate-then-act shape as gc_stale_group_points).
    to_clear: list[str] = []
    offset = 0
    while True:
        res = await thread_pool_exec(
            settings.docStoreConn.search, fields, [],
            {"doc_id": [doc_id], "artifact_group_id": removed}, [],
            OrderByExpr(), offset, page, text_index, [kb_id],
        )
        found = settings.docStoreConn.get_fields(res, fields) or {}
        for point_id, payload in found.items():
            if str(payload.get("kb_id")) != str(kb_id) or payload.get("doc_id") != doc_id:
                continue  # provenance
            if str(payload.get("artifact_group_id") or "") not in removed:
                continue  # defense-in-depth: only a confirmed-removed gid
            to_clear.append(str(point_id))
        if len(found) < page:
            break
        offset += page

    cleared = 0
    for point_id in to_clear:
        ok = await thread_pool_exec(
            settings.docStoreConn.delete_payload_fields,
            text_index, kb_id, point_id, ["artifact_group_id", "artifact_group_ord"], doc_id,
        )
        if ok:
            cleared += 1
        else:
            logging.warning("artifact_enrichment: stale member stamp clear refused (gone/cross-doc) point=%s doc=%s", point_id, doc_id)
    return cleared
