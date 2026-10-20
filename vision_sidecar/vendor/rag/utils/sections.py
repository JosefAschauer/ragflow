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

- a bookmark is ANCHORED to its heading chunk on its own page by exact normalized text; when a page holds
  several bookmarks with the same title (sibling "Preparation" headings), the k-th bookmark pairs with the
  k-th such heading chunk in reading order — only when the counts agree;
- a section runs from its anchor to the anchor of the bookmark that closes it (the next bookmark of equal
  or lesser depth for a whole section, the next bookmark of any depth for a heading's own segment);
- members are ordered by (first page, parser flow ordinal); a member without an ordinal, an unanchored
  bound or an open end makes the section UNRESOLVED, never an approximate group.
"""
from __future__ import annotations

import re
from collections.abc import Iterator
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
    except (TypeError, ValueError):
        return None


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


def align_page_anchors(page_nodes: list[dict], page_chunks: list[dict]) -> dict[int, dict]:
    """{node ord: heading chunk} for the bookmarks of ONE page.

    Bookmarks (reading order) are aligned to the page's heading-text chunks (flow order) by the longest
    order-preserving match of equal heading keys. A bookmark is anchored only when EVERY optimal alignment
    pairs it with the same chunk — sibling "Preparation" headings pair in order, and an inline bookmark
    with no heading chunk of its own is left unanchored instead of shifting its neighbours. Without flow
    ordinals the chunks cannot be sequenced: only a key held by exactly one bookmark and one chunk anchors.
    """
    nodes = sorted((n for n in page_nodes if heading_key(n.get("title"))), key=lambda n: int(n["ord"]))
    keys = {heading_key(n.get("title")) for n in nodes}
    chunks = [c for c in page_chunks if heading_key(c.get("content_with_weight")) in keys]
    if any(chunk_ordinal(c) is None for c in chunks):
        anchors = {}
        for key in keys:
            key_nodes = [n for n in nodes if heading_key(n.get("title")) == key]
            key_chunks = [c for c in chunks if heading_key(c.get("content_with_weight")) == key]
            if len(key_nodes) == 1 and len(key_chunks) == 1:
                anchors[int(key_nodes[0]["ord"])] = key_chunks[0]
        return anchors
    chunks.sort(key=chunk_ordinal)
    a = [heading_key(n.get("title")) for n in nodes]
    b = [heading_key(c.get("content_with_weight")) for c in chunks]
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
        # ... and always to the same chunk
        on_optimal = [j for j in range(m) if a[i] == b[j] and fwd[i][j] + 1 + bwd[i + 1][j + 1] == best]
        if len(on_optimal) == 1:
            anchors[int(nodes[i]["ord"])] = chunks[on_optimal[0]]
    return anchors


def anchor_numbers(node: dict, anchor: dict | None) -> set[str]:
    """The section numbers a bookmark is known by: its heading chunk's leading number and/or its title's."""
    numbers = {split_heading(node.get("title"))[0]}
    if anchor is not None:
        numbers.add(split_heading(anchor.get("content_with_weight"))[0])
    return {n for n in numbers if n}


@dataclass
class Section:
    doc_id: str
    node_ord: int
    title: str
    number: str | None
    status: str = "resolved"          # resolved | unresolved:<reason>
    members: list[dict] = field(default_factory=list)

    @property
    def member_ids(self) -> list[str]:
        return [chunk_id(c) for c in self.members]


def section_pages(nodes: list[dict], index: int, *, whole_section: bool) -> tuple[int, int] | None:
    """Pages spanned by the section (start page, closing bookmark's page); None when not boundable."""
    start = nodes[index].get("page")
    end_index = closing_index(nodes, index, whole_section=whole_section)
    if not start or end_index is None or not nodes[end_index].get("page"):
        return None
    return int(start), int(nodes[end_index]["page"])


def section_members(doc_id: str, nodes: list[dict], index: int, chunks_by_page, *,
                    whole_section: bool, number: str | None = None) -> Section:
    """Members of nodes[index]'s section from the chunks of its pages (grouped by FIRST page)."""
    node = nodes[index]
    section = Section(doc_id=doc_id, node_ord=int(node["ord"]), title=str(node.get("title") or ""), number=number)

    def unresolved(reason):
        section.status = f"unresolved:{reason}"
        section.members = []
        return section

    end_index = closing_index(nodes, index, whole_section=whole_section)
    if end_index is None:
        return unresolved(UNRESOLVED_OPEN_END)
    bounds = section_pages(nodes, index, whole_section=whole_section)
    if bounds is None:
        return unresolved(UNRESOLVED_UNANCHORED)
    start_page, end_page = bounds
    start = anchor_of(nodes, index, chunks_by_page)
    end = anchor_of(nodes, end_index, chunks_by_page)
    if start is None or end is None:
        return unresolved(UNRESOLVED_UNANCHORED)
    start_key, end_key = (start_page, chunk_ordinal(start)), (end_page, chunk_ordinal(end))
    if start_key[1] is None or end_key[1] is None:
        return unresolved(UNRESOLVED_MISSING_ORDINAL)
    members = []
    for page in range(start_page, end_page + 1):
        for chunk in chunks_by_page.get(page, []):
            if is_navigation_chunk(chunk):
                continue
            ordinal = chunk_ordinal(chunk)
            if ordinal is None:
                return unresolved(UNRESOLVED_MISSING_ORDINAL)
            if start_key <= (page, ordinal) < end_key:
                members.append(chunk)
    if not members:
        return unresolved(UNRESOLVED_EMPTY)
    section.members = sorted(members, key=lambda c: (chunk_first_page(c), chunk_ordinal(c)))
    return section


def anchor_of(nodes: list[dict], index: int, chunks_by_page) -> dict | None:
    """nodes[index]'s heading chunk (see `align_page_anchors`); `chunks_by_page` needs only `.get(page, [])`."""
    page = nodes[index].get("page")
    if not page:
        return None
    page_nodes = [n for n in nodes if n.get("page") == page]
    return align_page_anchors(page_nodes, chunks_by_page.get(int(page), [])).get(int(nodes[index]["ord"]))


def ownership_walk(nodes: list[dict], page: int) -> Iterator[int]:
    """The bookmarks `owning_node_index` visits for a chunk on `page`, in visiting order: reading order
    reversed, bookmarks without a page or after `page` skipped. Lazy: a bookmark's page is read only when
    the walk reaches it."""
    for index in range(len(nodes) - 1, -1, -1):
        node_page = nodes[index].get("page")
        if node_page and int(node_page) <= page:
            yield index


def owning_node_index(nodes: list[dict], chunk: dict, chunks_by_page) -> int | None:
    """The bookmark whose SEGMENT holds the chunk: the last bookmark (in reading order) anchored at or
    before it. Unanchored bookmarks are skipped here; if one sits between the owner and the chunk it is the
    owner's closing bookmark, and `section_members` then reports the segment unresolved — never a guess."""
    page, ordinal = chunk_first_page(chunk), chunk_ordinal(chunk)
    if page is None or ordinal is None:
        return None
    for index in ownership_walk(nodes, page):
        node_page = nodes[index]["page"]
        anchor = anchor_of(nodes, index, chunks_by_page)
        if anchor is None:
            continue
        anchor_ordinal = chunk_ordinal(anchor)
        if anchor_ordinal is None:
            return None
        if (int(node_page), anchor_ordinal) <= (page, ordinal):
            return index
    return None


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
