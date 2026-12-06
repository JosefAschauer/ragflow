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
"""Invariant 162: a document section is a unit of evidence.

Pure functions over the persisted page-bearing PDF outline ({ord, title, depth, page}, inv-162 (a)) and the
stored chunks of a document. Nothing here guesses:

- a bookmark is ANCHORED to a HEADING UNIT on its own page by exact normalized text (invariant 201): a unit is a
  tag-matched Docling block of a stored chunk (`source_blocks_json`: text, `flow_ord`, position page) or, for a
  chunk without such blocks, the chunk itself; units are keyed `(page, flow_ord)` because flow ordinals restart
  per parse task and a page never spans two tasks. When a page holds several bookmarks with the same title
  (sibling "Preparation" headings), the k-th bookmark pairs with the k-th such unit in flow order — only when
  every optimal order-preserving alignment agrees;
- a section runs from its anchor to the anchor of the bookmark that closes it (the next bookmark of equal or
  lesser depth for a whole section, the next bookmark of any depth for a heading's own segment); a ranked chunk
  owns the SPAN of the segments its units intersect (`owning_span`);
- members are the chunks whose unit interval intersects the section, ordered by their first unit; a member
  without an ordinal, an unanchored bound or an open end makes the section UNRESOLVED, never an approximate group.

"Unit anchor" here is the bookmark→text anchoring; the group manifest's `anchor` (section_evidence.py) is the
RANKED chunk a group grew from — the two are unrelated.
"""
from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field

from rag.utils.vision_rag import is_navigation_chunk

_LEADING_NUMBER = re.compile(r"^\s*(\d+(?:\.\d+)*)\.?(?=\s|$)")
_NON_WORD = re.compile(r"[\W_]+")
# a section reference in a question: a (dotted) number followed by words; purely structural
_REFERENCE = re.compile(r"(?<![\w.])(\d+(?:\.\d+)*)\.?\s+(?=[^\W\d_])")
_TOKEN = re.compile(r"[^\W_]+")

# the package key naming a member's section group; kb_prompt(groups=...) emits a group whole or not at all
SECTION_GROUP_KEY = "section_group_id"

UNRESOLVED_NO_OUTLINE = "no_outline"
UNRESOLVED_UNANCHORED = "unanchored"
UNRESOLVED_OPEN_END = "open_end"
UNRESOLVED_MISSING_ORDINAL = "missing_ordinal"
UNRESOLVED_EMPTY = "empty"


def heading_key(text) -> str:
    """Casefolded word characters of a heading, leading section numbering removed."""
    return split_heading(text)[1]


def split_heading(text) -> tuple[str | None, str]:
    """(leading section number or None, heading_key) — "5.1 Decoctions" → ("5.1", "decoctions")."""
    text = text or ""
    match = _LEADING_NUMBER.match(text)
    rest = text[match.end():] if match else text
    return (match.group(1) if match else None), _NON_WORD.sub("", rest).casefold()


def chunk_id(chunk: dict) -> str:
    return str(chunk.get("chunk_id") or chunk.get("id") or "")


def chunk_pages(chunk: dict) -> list[int]:
    """The distinct pages a stored row covers (`page_num_int`, one entry per position, repeats included) or a
    ranked chunk's `positions` pages, sorted."""
    pages = chunk.get("page_num_int")
    if pages is None or pages == []:
        positions = chunk.get("positions") or chunk.get("position_int") or []
        pages = [p[0] for p in positions if isinstance(p, (list, tuple)) and p] if isinstance(positions, (list, tuple)) else []
    if not isinstance(pages, (list, tuple)):
        pages = [pages]
    out = set()
    for page in pages:
        try:
            out.add(int(page))
        except (TypeError, ValueError):
            continue
    return sorted(out)


def chunk_first_page(chunk: dict) -> int | None:
    """First page of a stored row (`page_num_int`) or of a ranked chunk, which carries only `positions`
    ([[page, x0, x1, top, bottom], ...], the same 1-based page)."""
    pages = chunk.get("page_num_int")
    if pages is None or pages == []:
        positions = chunk.get("positions") or chunk.get("position_int") or []
        first = positions[0] if isinstance(positions, (list, tuple)) and positions else None
        pages = first[0] if isinstance(first, (list, tuple)) and first else None
    if isinstance(pages, (list, tuple)):
        pages = pages[0] if pages else None
    try:
        return int(pages) if pages is not None else None
    except (TypeError, ValueError):
        return None


def chunk_ordinal(chunk: dict) -> int | None:
    """The parser flow ordinal (stored as a string); None when the chunk has none (child splits, etc.)."""
    value = chunk.get("chunk_order_int")
    if isinstance(value, (list, tuple)):
        value = value[0] if value else None
    try:
        return int(value) if value is not None and value != "" else None
    except (TypeError, ValueError, OverflowError):  # OverflowError: a non-finite float (RC-410 sol F1)
        return None


@dataclass(eq=False)
class HeadingUnit:
    """A candidate heading on a page: a tag-matched Docling block of `chunk`, or the whole chunk. Its position
    `(page, flow)` orders units within a page (flow ordinals are task-local; a page never spans two tasks)."""
    chunk: dict
    page: int | None
    flow: int | None
    text: str

    @property
    def position(self) -> tuple[int, int] | None:
        return (self.page, self.flow) if self.page is not None and self.flow is not None else None


def _source_blocks(chunk: dict) -> list[dict]:
    raw = chunk.get("source_blocks_json")
    if not raw:
        return []
    try:
        blocks = json.loads(raw) if isinstance(raw, str) else raw
    except (TypeError, ValueError):
        return []
    return [b for b in blocks if isinstance(b, dict)] if isinstance(blocks, list) else []


def chunk_units(chunk: dict) -> list[HeadingUnit]:
    """The heading units of a stored row: one per block matched to the chunk by position tag that carries a flow
    ordinal and a position (substring-matched blocks have a non-contiguous ordinal and are not units); a row
    without such blocks — or without a chunk ordinal, whose cloned blocks cannot be sequenced — is one unit, the
    whole chunk at `(first page, ordinal)`. The whole-chunk unit is the pre-201 rule, so documents without blocks
    keep their anchors."""
    units: list[HeadingUnit] = []
    if chunk_ordinal(chunk) is not None:
        for block in _source_blocks(chunk):
            if not block.get("matched_by_tag") or block.get("flow_ord") is None:
                continue
            positions = block.get("positions") or []
            first = positions[0] if isinstance(positions, (list, tuple)) and positions else None
            if not isinstance(first, (list, tuple)) or not first:
                continue
            try:
                page, flow = int(first[0]), int(block["flow_ord"])
            except (TypeError, ValueError):
                continue
            units.append(HeadingUnit(chunk, page, flow, str(block.get("text") or "")))
    if units:
        return units
    return [HeadingUnit(chunk, chunk_first_page(chunk), chunk_ordinal(chunk), str(chunk.get("content_with_weight") or ""))]


UnitsOf = Callable[[dict], list[HeadingUnit]]


def _units_of(chunks_by_page) -> UnitsOf:
    """The units accessor of a page cache (`PageChunks.units`, parsed once per row) or the pure parser."""
    return getattr(chunks_by_page, "units", chunk_units)


def chunk_interval(chunk: dict, units: UnitsOf = chunk_units) -> tuple[tuple[int, int], tuple[int, int]] | None:
    """[first unit position, last unit position] of a chunk; None when a unit has no position (no ordinal)."""
    positions = [u.position for u in units(chunk)]
    if not positions or any(p is None for p in positions):
        return None
    return min(positions), max(positions)


def outline_nodes(outline) -> list[dict] | None:
    """The persisted outline in reading order, or None when it is not the page-bearing form (inv-162 (a)):
    an older page-less outline makes the document not routable — never a guess."""
    entries = [e for e in (outline or []) if isinstance(e, dict)]
    if not entries or any("ord" not in e for e in entries) or not any(e.get("page") for e in entries):
        return None
    return sorted(entries, key=lambda e: int(e["ord"]))


def closing_index(nodes: list[dict], index: int, *, whole_section: bool) -> int | None:
    """The bookmark that closes nodes[index]: the next of equal or lesser depth (whole section, subsections
    inside) or simply the next bookmark (the heading's own segment). None: the section runs to the end."""
    depth = nodes[index]["depth"]
    for j in range(index + 1, len(nodes)):
        if not whole_section or nodes[j]["depth"] <= depth:
            return j
    return None


def align_page_anchors(page_nodes: list[dict], page_chunks: list[dict], units: UnitsOf = chunk_units) -> dict[int, HeadingUnit]:
    """{node ord: heading unit} for the bookmarks of ONE page.

    `page_chunks` are the stored chunks covering the page (any page of their `page_num_int`); their units ON that
    page whose text has a bookmark's key are the candidates, one per `(page, flow)` — a block two overlapping
    chunks both hold belongs to the earlier chunk by (first page, ordinal). Bookmarks (reading order) are aligned
    to the candidates (flow order) by the longest order-preserving match of equal heading keys. A bookmark is
    anchored only when EVERY optimal alignment pairs it with the same unit — sibling "Preparation" headings pair
    in order, and an inline bookmark with no unit of its own is left unanchored instead of shifting its
    neighbours. Without flow ordinals the units cannot be sequenced: only a key held by exactly one bookmark and
    one unit anchors.
    """
    nodes = sorted((n for n in page_nodes if heading_key(n.get("title"))), key=lambda n: int(n["ord"]))
    keys = {heading_key(n.get("title")) for n in nodes}
    page = next((int(n["page"]) for n in nodes if n.get("page")), None)
    candidates: dict[tuple[int, int] | int, HeadingUnit] = {}
    ordered_chunks = sorted(page_chunks, key=lambda c: (chunk_first_page(c) if chunk_first_page(c) is not None else -1,
                                                        chunk_ordinal(c) if chunk_ordinal(c) is not None else -1))
    for chunk in ordered_chunks:
        for unit in units(chunk):
            if unit.page != page or heading_key(unit.text) not in keys:
                continue
            key = unit.position if unit.position is not None else id(unit)
            candidates.setdefault(key, unit)
    chunks = list(candidates.values())
    if any(c.position is None for c in chunks):
        anchors = {}
        for key in keys:
            key_nodes = [n for n in nodes if heading_key(n.get("title")) == key]
            key_chunks = [c for c in chunks if heading_key(c.text) == key]
            if len(key_nodes) == 1 and len(key_chunks) == 1:
                anchors[int(key_nodes[0]["ord"])] = key_chunks[0]
        return anchors
    chunks.sort(key=lambda u: u.position)
    a = [heading_key(n.get("title")) for n in nodes]
    b = [heading_key(c.text) for c in chunks]
    n, m = len(a), len(b)
    fwd = [[0] * (m + 1) for _ in range(n + 1)]   # fwd[i][j]: best alignment of a[:i], b[:j]
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            fwd[i][j] = fwd[i - 1][j - 1] + 1 if a[i - 1] == b[j - 1] else max(fwd[i - 1][j], fwd[i][j - 1])
    bwd = [[0] * (m + 2) for _ in range(n + 2)]   # bwd[i][j]: best alignment of a[i:], b[j:]
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            bwd[i][j] = bwd[i + 1][j + 1] + 1 if a[i] == b[j] else max(bwd[i + 1][j], bwd[i][j + 1])
    best = fwd[n][m]
    anchors = {}
    for i in range(n):
        # matched in every optimal alignment: skipping bookmark i loses a match
        if max(fwd[i][j] + bwd[i + 1][j] for j in range(m + 1)) == best:
            continue
        # ... and always to the same unit
        on_optimal = [j for j in range(m) if a[i] == b[j] and fwd[i][j] + 1 + bwd[i + 1][j + 1] == best]
        if len(on_optimal) == 1:
            anchors[int(nodes[i]["ord"])] = chunks[on_optimal[0]]
    return anchors


def anchor_numbers(node: dict, anchor: HeadingUnit | None) -> set[str]:
    """The section numbers a bookmark is known by: its heading unit's leading number and/or its title's."""
    numbers = {split_heading(node.get("title"))[0]}
    if anchor is not None:
        numbers.add(split_heading(anchor.text)[0])
    return {n for n in numbers if n}


@dataclass
class Section:
    doc_id: str
    node_ord: int
    title: str
    number: str | None
    status: str = "resolved"          # resolved | unresolved:<reason>
    members: list[dict] = field(default_factory=list)
    span: tuple[int, int] | None = None   # (first bookmark ord, last bookmark ord) the section covers
    end_ord: int | None = None            # the closing bookmark's ord

    @property
    def member_ids(self) -> list[str]:
        return [chunk_id(c) for c in self.members]


def section_pages(nodes: list[dict], index: int, *, whole_section: bool, last_index: int | None = None) -> tuple[int, int] | None:
    """Pages spanned by the section (start page, closing bookmark's page); None when not boundable. A span of
    several segments closes at the LAST segment's closing bookmark."""
    start = nodes[index].get("page")
    end_index = closing_index(nodes, index if last_index is None else last_index, whole_section=whole_section)
    if not start or end_index is None or not nodes[end_index].get("page"):
        return None
    return int(start), int(nodes[end_index]["page"])


def section_members(doc_id: str, nodes: list[dict], index: int, chunks_by_page, *,
                    whole_section: bool, number: str | None = None, last_index: int | None = None) -> Section:
    """Members of nodes[index]'s section — or of the span nodes[index]..nodes[last_index] — from the chunks
    covering its pages: every chunk whose unit interval intersects [start anchor, closing anchor)."""
    node = nodes[index]
    last_index = index if last_index is None else last_index
    section = Section(doc_id=doc_id, node_ord=int(node["ord"]), title=str(node.get("title") or ""), number=number,
                      span=(int(node["ord"]), int(nodes[last_index]["ord"])))

    def unresolved(reason):
        section.status = f"unresolved:{reason}"
        section.members = []
        return section

    end_index = closing_index(nodes, last_index, whole_section=whole_section)
    if end_index is None:
        return unresolved(UNRESOLVED_OPEN_END)
    section.end_ord = int(nodes[end_index]["ord"])
    bounds = section_pages(nodes, index, whole_section=whole_section, last_index=last_index)
    if bounds is None:
        return unresolved(UNRESOLVED_UNANCHORED)
    start_page, end_page = bounds
    start = anchor_of(nodes, index, chunks_by_page)
    end = anchor_of(nodes, end_index, chunks_by_page)
    if start is None or end is None:
        return unresolved(UNRESOLVED_UNANCHORED)
    if last_index != index:
        # the start side of a span: an unanchored bookmark between the first segment's heading and the next
        # heading leaves the first segment's end unknown — the chunk may start in that bookmark's section
        first_end = closing_index(nodes, index, whole_section=whole_section)
        if first_end is None or anchor_of(nodes, first_end, chunks_by_page) is None:
            return unresolved(UNRESOLVED_UNANCHORED)
    start_pos, end_pos = start.position, end.position
    if start_pos is None or end_pos is None:
        return unresolved(UNRESOLVED_MISSING_ORDINAL)
    units = _units_of(chunks_by_page)
    members, seen = [], set()
    for page in range(start_page, end_page + 1):
        for chunk in chunks_by_page.get(page, []):
            cid = chunk_id(chunk)
            if cid and cid in seen:
                continue  # a row covering several pages is served under each of them
            seen.add(cid)
            if is_navigation_chunk(chunk):
                continue
            interval = chunk_interval(chunk, units)
            if interval is None:
                return unresolved(UNRESOLVED_MISSING_ORDINAL)
            lo, hi = interval
            if lo < end_pos and hi >= start_pos:
                members.append((lo, chunk))
    if not members:
        return unresolved(UNRESOLVED_EMPTY)
    members.sort(key=lambda m: m[0])
    section.members = [chunk for _lo, chunk in members]
    return section


def anchor_of(nodes: list[dict], index: int, chunks_by_page) -> HeadingUnit | None:
    """nodes[index]'s heading unit (see `align_page_anchors`); `chunks_by_page` needs `.get(page, [])` returning
    the chunks covering `page`, and may offer `.units(chunk)` (parsed once per row)."""
    page = nodes[index].get("page")
    if not page:
        return None
    page_nodes = [n for n in nodes if n.get("page") == page]
    return align_page_anchors(page_nodes, chunks_by_page.get(int(page), []), _units_of(chunks_by_page)).get(int(nodes[index]["ord"]))


def ownership_walk(nodes: list[dict], page: int) -> Iterator[int]:
    """The bookmarks `owning_span` visits for a chunk ending on `page`, in visiting order: reading order
    reversed, bookmarks without a page or after `page` skipped. Lazy: a bookmark's page is read only when
    the walk reaches it."""
    for index in range(len(nodes) - 1, -1, -1):
        node_page = nodes[index].get("page")
        if node_page and int(node_page) <= page:
            yield index


def owning_span(nodes: list[dict], chunk: dict, chunks_by_page) -> tuple[int, int] | None:
    """The bookmarks whose SEGMENTS the chunk's units intersect, as (first, last) indices: `last` is the last
    bookmark (reading order) anchored at or before the chunk's last unit, `first` the last one anchored at or
    before its first unit. Unanchored bookmarks are skipped here; one sitting between `first` and the chunk is
    `first`'s closing bookmark, and `section_members` then reports the span unresolved — never a guess. None
    when no bookmark is anchored at or before the chunk, or when a position is missing."""
    interval = chunk_interval(chunk, _units_of(chunks_by_page))
    if interval is None:
        return None
    lo, hi = interval
    first = last = None
    for index in ownership_walk(nodes, hi[0]):
        anchor = anchor_of(nodes, index, chunks_by_page)
        if anchor is None:
            continue
        position = anchor.position
        if position is None:
            return None
        if last is None:
            if position > hi:
                continue
            last = index
        if position <= lo:
            first = index
            break
    if first is None:
        return None
    return first, last


@dataclass
class SectionReference:
    number: str
    text: str                       # the question text from the number on (for the unresolved note)
    prefix_keys: set[str] = field(default_factory=set)  # whole-word prefixes after the number, as heading keys

    @property
    def dotted(self) -> bool:
        return "." in self.number


def numbered_section_refs(*texts: str) -> list[SectionReference]:
    """Every "<n>(.<n>)* <words>" span in the question text(s). The same text given twice (the user's words
    and the retrieval/translated question) merges by (number, k-th occurrence of that number), so "5.1
    Decoctions and 5.1 Pills" stays TWO references. A title matches only as a WHOLE run of words starting
    right after the number (prefix keys) — no partial or fuzzy match."""
    refs: dict[tuple[str, int], SectionReference] = {}
    for text in texts:
        seen: dict[str, int] = {}
        for match in _REFERENCE.finditer(text or ""):
            number = match.group(1)
            occurrence = seen[number] = seen.get(number, -1) + 1
            rest = text[match.end():]
            ref = refs.setdefault((number, occurrence), SectionReference(number=number, text=f"{number} {_first_clause(rest)}"))
            key = ""
            for token in _TOKEN.finditer(rest):
                key += token.group(0).casefold()
                ref.prefix_keys.add(key)
    return list(refs.values())


def _first_clause(text: str) -> str:
    return re.split(r"[.?!;:\n]", text, maxsplit=1)[0].strip()
