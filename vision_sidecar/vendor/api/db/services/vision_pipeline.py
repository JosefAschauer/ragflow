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
"""Vision RAG pipeline helpers.

All functions in this module are new to the feat/vision-rag-phase1 branch.
They were extracted from dialog_service.py to reduce file size and minimize
rebase conflicts with upstream changes.
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import math
import os
import re
import xxhash

from collections import defaultdict
from copy import deepcopy
from dataclasses import dataclass
from functools import partial
from io import BytesIO
from typing import Callable

from peewee import PeeweeException
from PIL import Image

from api.db import FileType
from api.db.db_models import DB, Document
from api.db.services.doc_metadata_service import DocMetadataService
from api.db.services.evidence_units import qualifying_units, unit_key_runs
from api.db.services.knowledgebase_service import KnowledgebaseService
from api.db.services.llm_service import LLMBundle
from api.db.services.tenant_llm_service import TenantLLMService
from api.db.joint_services.tenant_model_service import get_model_config_by_id, get_tenant_default_model_by_type
from common.constants import LLMType
from common.doc_store.doc_store_base import OrderByExpr
from common.misc_utils import thread_pool_exec
from common.string_utils import strip_markup
from common.token_utils import num_tokens_from_string
from api.db.services.reference_payload import chunk_is_visual_artifact, chunk_text
from common import settings
from rag.nlp import rag_tokenizer
from rag.nlp.search import index_name
from rag.prompts.generator import chunks_format, GROUNDER_UNIT_LOCATOR_TEMPLATE, PROMPT_JINJA_ENV, VISION_ANSWER_CONTRACT_SUFFIX_PROMPT, VISION_ANSWER_EXPANSION_PROMPT
from rag.utils.base64_image import id2image
from rag.utils.sparse_vector import get_sparse_embedding_model
from rag.utils.symbol_lexicon import get_symbol_lexicon
from rag.utils.vision_rag import VISION_SCOPE_GROUP, VISION_SCOPE_PAGE, VISION_SCOPE_REGION, VISION_SOURCE_CHUNK_IDS_FIELD
from rag.utils.vision_rag import NAVIGATION_KIND_FIELD, VISION_REGION_CHUNK_ID_FIELD, is_navigation_chunk
from rag.utils.vision_frame import (
    VISION_CROP_VERSION_FIELD,
    VISION_FRAME_FIELD,
    expand_within_content,
    frame_for_image,
    points_to_stored_pixels,
)


def _extract_page_num(chunk: dict):
    positions = chunk.get("positions") or chunk.get("position_int") or []
    if isinstance(positions, list) and positions:
        first = positions[0]
        if isinstance(first, (list, tuple)) and first:
            return first[0]
    pages = chunk.get("page_num_int") or []
    if isinstance(pages, list) and pages:
        return pages[0]
    return None


def _normalize_scalar(value):
    while isinstance(value, (list, tuple)):
        if not value:
            return None
        value = value[0]
    return value


def _normalize_int(value) -> int | None:
    try:
        if value is None or isinstance(value, bool):
            return None
        return int(value)
    except Exception:
        return None


def _chunk_page_signature(chunk: dict):
    return (
        _normalize_scalar(chunk.get("doc_id") or chunk.get("document_id")) or "",
        _normalize_scalar(chunk.get("image_id")) or "",
        _extract_page_num(chunk),
    )


def _contains_domain_symbols(text: str) -> bool:
    return get_symbol_lexicon().contains_symbol(text)


def known_symbol_domains(values, lexicon=None) -> set[str]:
    """The known symbol domains named by a str or list/set/tuple of str.

    Shared by ``_detect_symbol_domains`` and the coverage route's checked Auto
    resolution (invariant 254), so both read a value the same way. ``lexicon``:
    the one the caller already checked for listing errors (R-10).
    """
    known = (lexicon or get_symbol_lexicon()).known_domains
    out: set[str] = set()
    if isinstance(values, str):
        values = [values]
    if isinstance(values, (list, set, tuple)):
        for v in values:
            if isinstance(v, str) and v.strip().lower() in known:
                out.add(v.strip().lower())
    return out


def _detect_symbol_domains(kb_ids: list[str]) -> set[str] | None:
    """Resolve the symbol-map domain(s) for a set of KBs.

    Authoritative source is the KB-level setting
    ``parser_config.symbol_domain`` (str or list) — one deterministic place,
    set by the operator. Falls back to the per-document
    ``meta_fields['domain']`` the operator bulk-applies in the dataset GUI.
    Returns None when nothing resolves — and None means the symbol contract
    is OFF (no expansion, no annotation), NEVER "consult every map" (which
    mixed astrology/music/homeopathy symbols into TCM answers and corrupted
    prose).

    Dataset-NAME auto-matching was removed 2026-07-17 (operator decision): a
    KB merely NAMED like a map filename silently activated that map, which is
    wrong for multiple datasets of one domain and unownable as a contract —
    application is always an explicit operator act (config or bulk meta).
    """
    if not kb_ids:
        return None
    _known = known_symbol_domains

    # 1. KB-level explicit domain (authoritative). Never inferred from the
    #    dataset name — activation is an explicit operator act.
    configured: set[str] = set()
    for kb_id in kb_ids:
        ok, kb = KnowledgebaseService.get_by_id(kb_id)
        if not (ok and kb is not None):
            continue
        configured |= _known((kb.parser_config or {}).get("symbol_domain"))
    if configured:
        return configured

    # 2. Legacy per-document metadata fallback (operator bulk-applies a
    #    `domain` meta_field in the dataset GUI).
    try:
        metas = DocMetadataService.get_flatted_meta_by_kbs(kb_ids)
        detected = _known(list((metas.get("domain") or {}).keys()))
        if detected:
            return detected
    except Exception:
        # OFF is the safe default, but the defect itself must not be hidden.
        logging.warning("symbol-domain meta_fields fallback failed for kbs %s", kb_ids, exc_info=True)

    # 3. Undetermined -> contract OFF (never all-maps).
    return None


# Public name: this resolver is also consumed outside this module (GraphRAG
# feeds the chunk glossary from it).
detect_symbol_domains = _detect_symbol_domains


def _format_domain_symbols(answer: str, meta_domains: set[str] | None = None,
                           evidence_text: str | None = None) -> str:
    """Annotate mapped answer terms with forms attested by the evidence.

    The full concept equivalence set remains available to retrieval and
    GraphRAG, but display annotation may emit only aliases/glyphs actually
    written in *evidence_text*. Empty evidence means annotate nothing. This
    both prevents cross-language collisions (German "gegen" vs pinyin
    "ge gen") and keeps map-only vocabulary out of the answer."""
    lexicon = get_symbol_lexicon()
    evidence_forms = None
    if evidence_text is not None:
        evidence_forms = lexicon.concept_forms_in_text(evidence_text, domains=meta_domains)
    return lexicon.annotate(
        answer,
        domains=meta_domains,
        evidence_forms_by_concept=evidence_forms,
    )


def _expand_query_with_symbols(query: str, domains: set[str] | None = None) -> str:
    """Phrase-aware query expansion: append each concept's glyph + readable
    aliases so "governing vessel" also retrieves 督脉 / Du Mai. No-op when the
    domain is unresolved (domains is None)."""
    if not query:
        return query
    return get_symbol_lexicon().expand_query(query, domains=domains)


def _query_needs_symbol_sensitive_expansion(query: str) -> bool:
    normalized = (query or "").strip().lower()
    if not normalized:
        return False
    if get_symbol_lexicon().contains_symbol(normalized):
        return True
    hints = [
        "symbol",
        "symbols",
        "glyph",
        "glyphs",
        "sign",
        "signs",
        "character",
        "characters",
        "literal",
        "transcribe",
    ]
    return any(hint in normalized for hint in hints)


def _needs_symbol_sensitive_expansion(query: str, chunks: list[dict]) -> bool:
    if not _query_needs_symbol_sensitive_expansion(query):
        return False
    lexicon = get_symbol_lexicon()
    for chunk in chunks[:4]:
        content = chunk.get("content_with_weight") or ""
        if lexicon.contains_symbol(content):
            return True
    return False


def _is_passage_extraction_query(query: str) -> bool:
    normalized = (query or "").strip().lower()
    exact_hints = [
        "full text",
        "full passage",
        "exact passage",
        "exact text",
        "expand the full text",
        "expand full text",
        "expand the text",
        "cite the paragraph",
        "cite the text",
        "cite the example",
        "quote the passage",
        "quote the text",
        "verbatim",
        "transcribe",
        "transcription",
        "extract the passage",
        "extract the text",
    ]
    if any(hint in normalized for hint in exact_hints):
        return True

    extraction_verbs = [
        "cite",
        "citation",
        "extract",
        "quote",
        "transcribe",
        "transcription",
        "verbatim",
        "expand",
    ]
    extraction_targets = [
        "according text",
        "according paragraph",
        "corresponding text",
        "corresponding paragraph",
        "text",
        "passage",
        "paragraph",
        "example",
        "section",
        "excerpt",
    ]
    return any(verb in normalized for verb in extraction_verbs) and any(
        target in normalized for target in extraction_targets
    )


def _normalize_answer_block(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip().lower()


def _is_fence_line(line: str) -> bool:
    """A line that opens or closes a backtick code fence. A line that also closes a backtick run later (inline code
    such as ```x``` at the start of prose) is not a fence (sol r2 F3)."""
    stripped = line.lstrip()
    return stripped.startswith("```") and "```" not in stripped.lstrip("`")


def _is_heading_block(block: str) -> bool:
    return "\n" not in block.strip() and _HEADING_RE.match(block.strip()) is not None


def _dedupe_repetitive_answer(answer: str, max_duplicate_blocks: int = 1) -> str:
    """Drop a paragraph the model repeated verbatim; everything else is kept byte for byte (RC-224 follow-up).

    Only a substantive block (``_is_dedupable_sentence``: 4+ words) that is not a heading and not inside fenced code
    can be dropped. A repeated sub-heading, label or rule under different sections is structure, not repetition. The
    block's own text and the separators between kept blocks are not rewritten."""
    if not answer:
        return answer

    parts = re.split(r"(\n{2,})", answer)  # [block, separator, block, ...]
    kept: list[str] = []
    seen: dict[str, int] = {}
    fenced = False
    dropped = False
    for i in range(0, len(parts), 2):
        block = parts[i]
        fence_lines = sum(1 for line in block.split("\n") if _is_fence_line(line))
        droppable = not fenced and not fence_lines and _is_dedupable_sentence(block) and not _is_heading_block(block)
        if fence_lines % 2:
            fenced = not fenced
        if droppable:
            normalized = _normalize_answer_block(block)
            count = seen.get(normalized, 0)
            if count >= max_duplicate_blocks:
                dropped = True
                continue
            seen[normalized] = count + 1
        if kept:
            kept.append(parts[i - 1])
        kept.append(block)

    return "".join(kept).strip() if dropped else answer


_BULLET_LINE_RE = re.compile(r"^(?P<indent>[ \t]*)(?P<marker>[-*+]|\d+\.)\s+", re.MULTILINE)
_HEADING_RE = re.compile(r"^(?P<hashes>#{1,6})(?P<rest>\s+\S)", re.MULTILINE)
# The inline splitters match horizontal space only: `\s` also crosses a newline, which turned an item ending in `.`
# followed by the next item's own line into a loose list. An item starts with a capital or with a `**bold**` name
# (the answer contract's item-name form); digits and lowercase stay unsplit (`Score: - 5`, `approx. - 5 g`).
# Invariant 234 (D1).
_INLINE_ITEM_START = r"(?:[A-Z]|\*\*)"
_INLINE_HEADING_RE = re.compile(r"(?<=\S)[ \t]+(#{1,6}[ \t]+[A-Z])")
_INLINE_BULLET_AFTER_COLON_RE = re.compile(r"(:)[ \t]+(-[ \t]+" + _INLINE_ITEM_START + ")")
# A heading glued to its first bold bullet (`### Heading - **Item** … [ID:3]`). Headings do not cite, so the split
# needs a citation marker after the bullet; `### Yin - **Yang** Theory` stays a heading (invariant 234, D1).
_HEADING_GLUED_BULLET_RE = re.compile(r"^(#{1,6}[ \t]+\S.*?)[ \t]+(-[ \t]+\*\*.*\[ID:\d+\].*)$")

# Detect where a `### Heading Text Content sentence...` line ends the heading
# and starts content. Heuristic: heading is title-cased words and connectives
# until we see "CapitalWord <auxiliary-verb>" which is a strong
# sentence-start signal. Captures (heading_with_hashes, content_starts_here).
_HEADING_INLINE_END_RE = re.compile(
    r"(#{1,6}[ \t]+"
    r"[A-Z][A-Za-z0-9'‐‑‒–—‘’\-]*"
    r"(?:[ \t]+(?:and|or|of|with|on|in|the|for|to|a|an|but|nor|so|yet|by|via|from|"
    r"&|\+|/|"
    r"[A-Z][A-Za-z0-9'‐‑‒–—‘’\-]*))*"
    r")"
    r"[ \t]+"  # space/tab only — NOT newline; once split, the regex stops matching
    r"(?=[A-Z][a-z][A-Za-z'‐‑‒–—‘’\-]*"
    r"[ \t]+(?:is|are|was|were|has|have|had|can|may|might|must|will|would|should|could|"
    r"does|do|did|provides?|describes?|includes?|covers?|requires?|consists?|"
    r"contains?|supports?|relies|relies on|uses|treats?|applies|appears?|"
    r"helps?|allows?|enables?|offers?|gives?|takes?|works?|involves?|"
    r"means?|refers?|points?|targets?|seems?|looks?|comes?|goes?|"
    r"may be|can be|should be|will be|would be)\b)"
)

# Detect bullet lines that should be on their own line but the model emitted
# them inline within a sentence (` ... text. - LU-9 Taiyuan ...`). Apply when
# the dash is preceded by a sentence-ending mark + whitespace.
_INLINE_BULLET_AFTER_SENTENCE_RE = re.compile(r"([.!?])[ \t]+(-[ \t]+" + _INLINE_ITEM_START + ")")


def _sub_outside_table_rows(pattern: re.Pattern, repl: str, text: str) -> str:
    """``pattern.sub`` on every line except table rows and fenced code, so a cell such as ``| Herbs: - **A** |``
    stays one cell and code keeps its text."""
    out, fenced = [], False
    for line in text.split("\n"):
        if line.lstrip().startswith("```"):
            fenced = not fenced
            out.append(line)
        elif fenced or line.lstrip().startswith("|"):
            out.append(line)
        else:
            out.append(pattern.sub(repl, line))
    return "\n".join(out)

# A GFM table delimiter row, e.g. ``| :--- | ---: | --- |``. Its presence marks
# the line directly above it as the table header row.
_TABLE_SEPARATOR_RE = re.compile(r"^\s*\|?(?:\s*:?-{2,}:?\s*\|)+\s*:?-{2,}:?\s*\|?\s*$")


def _normalize_markdown_tables(answer: str) -> str:
    """Repair GFM tables the answer model commonly emits malformed.

    When the user asks for a table, production VLMs emit it two ways that
    break Markdown table rendering:

    1. The header row is glued to the preceding prose on one physical line
       (``... please: | A | B |``), so the renderer never starts a table.
    2. A cell carries multi-line content (e.g. a ``•`` bullet list), which
       splits one logical row across several physical lines — a newline ends
       a table row, so the table shatters into plain text.

    Fix: (1) fold a row whose cells spilled onto following lines back into a
    single line, joining the spilled fragments with ``<br>`` (the only in-cell
    line break GFM honors); (2) split prose off the header line and guarantee a
    blank line before the header. Idempotent; only rejoins rows and moves the
    header onto its own line — never drops content.
    """
    if "|" not in answer or "---" not in answer:
        return answer

    # Pass 1 — fold rows whose cell content spilled onto the next line(s).
    lines = answer.split("\n")
    folded: list[str] = []
    i, n = 0, len(lines)
    while i < n:
        stripped = lines[i].strip()
        is_row = stripped.startswith("|") and not _TABLE_SEPARATOR_RE.match(lines[i])
        if is_row and not stripped.endswith("|"):
            parts = [stripped]
            i += 1
            while i < n:
                cont = lines[i].strip()
                if cont:
                    parts.append(cont)
                if cont.endswith("|"):
                    break
                i += 1
            folded.append("<br>".join(parts))
        else:
            folded.append(lines[i])
        i += 1

    # Pass 2 — split prose glued before a header row and guarantee a blank
    # line before the header so the renderer parses a table, not inline text.
    out: list[str] = []
    for line in folded:
        if _TABLE_SEPARATOR_RE.match(line) and out and "|" in out[-1]:
            header = out.pop()
            first_pipe = header.find("|")
            prose = header[:first_pipe].rstrip()
            table_header = header[first_pipe:].rstrip()
            if prose:
                out.append(prose)
            if out and out[-1].strip() != "":
                out.append("")
            out.append(table_header)
        out.append(line)

    return "\n".join(out)


def _normalize_markdown_structure(answer: str) -> str:
    """Normalize Markdown so headings and bullet lists render as intended.

    The grounded answer prompt's rule U1 asks the model to put blank lines
    around each `###` heading and each bullet on its own line. Production
    VLMs frequently ignore that and emit:

        - headings inline with the preceding/following text
        - bullets inline after a colon ("include: - item1 - item2")
        - bullet items separated by single newlines (no blank line before
          the list)
        - 4-space-indented "bullet" lines that were meant to be top-level
          list items but render as code blocks

    This post-processor enforces the structure the prompt described:

    1. Force a blank line BEFORE every `^#+ ` heading line (so Markdown
       renderers parse it as a heading rather than inline text).
    2. Force a blank line AFTER every `^#+ ` heading line.
    3. Split inline headings out onto their own line (`foo. ### Bar` →
       `foo.\n\n### Bar`).
    4. Split inline bullets after a colon (`include: - item` →
       `include:\n\n- item`).
    5. Collapse leading indentation on bullet lines to none unless the
       bullet is actually nested under a parent bullet (a parent line
       starting with `- ` or `* ` exists immediately above).
    6. Force a blank line before the FIRST bullet of a list when the
       previous line is non-blank non-bullet (paragraph→list transition).

    Idempotent: running it twice gives the same output as running once.
    Never destroys content; only inserts whitespace and reformats line
    starts.
    """
    if not answer:
        return answer

    # Step 0 — repair tables first (fold multi-line cells, unglue the header)
    # before the heading/bullet passes. Table rows start with `|` and cells use
    # `•`, so they are untouched by the `- `/`* ` bullet passes below.
    answer = _normalize_markdown_tables(answer)

    # Step 3a — inline heading: any "<sentence>. ### Heading" → split BEFORE.
    # Apply BEFORE the line-based passes so the heading lands on its own line.
    answer = _sub_outside_table_rows(_INLINE_HEADING_RE, r"\n\n\1", answer)

    # Step 3b — inline heading end: when a `### Heading Content sentence...`
    # runs inline, find the boundary where the heading ends and the content
    # sentence starts, then insert a blank line. The regex uses a lookahead
    # to NOT consume the content, then we sub with `\1\n\n` where \1 is the
    # heading-with-hashes portion. Repeat to catch multiple headings.
    prev = None
    while prev != answer:
        prev = answer
        answer = _HEADING_INLINE_END_RE.sub(r"\1\n\n", answer, count=1)

    # Step 3c — a heading glued to its first bold bullet: "### Heading - **X** … [ID:3]" → heading, then the bullet.
    answer = _sub_outside_table_rows(_HEADING_GLUED_BULLET_RE, r"\1\n\n\2", answer)

    # Step 4a — inline bullet after colon: "include: - LU-9" → "include:\n\n- LU-9".
    answer = _sub_outside_table_rows(_INLINE_BULLET_AFTER_COLON_RE, r"\1\n\n\2", answer)

    # Step 4b — inline bullet after sentence punctuation: ". - LU-9" → ".\n\n- LU-9".
    answer = _sub_outside_table_rows(_INLINE_BULLET_AFTER_SENTENCE_RE, r"\1\n\n\2", answer)

    lines = answer.split("\n")
    out: list[str] = []
    for i, raw in enumerate(lines):
        line = raw

        # Step 5 — strip accidental 4+ space indent from a bullet line when
        # the previous non-blank line is not itself a bullet (i.e. this is
        # a top-level item, not a nested one).
        stripped = line.lstrip(" \t")
        if stripped.startswith(("- ", "* ", "+ ")) and line != stripped:
            # Find the previous non-blank line in `out`.
            prev_non_blank = ""
            for prev in reversed(out):
                if prev.strip():
                    prev_non_blank = prev
                    break
            prev_stripped = prev_non_blank.lstrip(" \t")
            prev_is_bullet = prev_stripped.startswith(("- ", "* ", "+ "))
            if not prev_is_bullet:
                line = stripped

        # Step 1+2 — ensure blank line before AND after a heading line.
        if _HEADING_RE.match(line):
            # Blank line before.
            if out and out[-1].strip() != "":
                out.append("")
            out.append(line)
            # Blank line after — but only when the next line is non-blank.
            if i + 1 < len(lines) and lines[i + 1].strip() != "":
                out.append("")
            continue

        # Step 6 — paragraph-to-list transition: when this line starts a
        # bullet and the previous emitted line is non-blank non-bullet,
        # insert a blank line.
        if line.lstrip(" \t").startswith(("- ", "* ", "+ ")):
            prev = out[-1] if out else ""
            prev_stripped = prev.lstrip(" \t")
            prev_is_bullet = prev_stripped.startswith(("- ", "* ", "+ "))
            if prev.strip() and not prev_is_bullet:
                out.append("")

        out.append(line)

    # Collapse runs of 3+ blank lines down to a single blank line.
    normalized = "\n".join(out)
    normalized = re.sub(r"\n{3,}", "\n\n", normalized)
    return normalized.strip()


_DEDUP_MIN_WORDS = 4


def _is_dedupable_sentence(text: str) -> bool:
    """True when a sentence fragment is substantial enough to dedupe.

    The naive split-on-`[.!?]\\s+` produces a lot of tiny fragments that
    LOOK like sentences but are actually abbreviations or citation
    suffixes — e.g. splitting `... trauma (p. 496) Fig. 24.` produces:

        - `... trauma (p.`
        - `496) Fig.`
        - `24.`

    Multiple bullets in a herbal-formula list legitimately end with the
    same `(p. 496) Fig. 24.` citation. Deduping the short fragments
    drops the page number and figure label from every bullet after the
    first — observed in production 2026-05-22 as bullets truncated to
    `Ren Shen Zai Zao Wan ... – a patent remedy (p.`.

    Substantial-sentence threshold (4+ word tokens) gates dedup so
    citation fragments survive. Whole-sentence repetition is still
    caught — a model echoing a 10+ word sentence verbatim is the case
    the dedup was built for.
    """
    return len(re.findall(r"\w+", text or "")) >= _DEDUP_MIN_WORDS


def _dedupe_repetitive_sentences(answer: str, max_duplicate_sentences: int = 1) -> str:
    """Remove repeated sentences while PRESERVING newlines + short fragments.

    History:
    - Pre-P9 implementation used ``re.split(r"(?<=[.!?])\\s+", answer)``
      over the whole answer and rejoined with `" "`, flattening every
      Markdown newline. P9 (2026-05-22) split by `\\n` first and rejoined
      with `\\n`, preserving structure.
    - P12 (2026-05-22) adds the short-fragment guard. Sentence fragments
      below ``_DEDUP_MIN_WORDS`` (4 word tokens) are NEVER deduped,
      because they're abbreviation/citation artifacts, not real
      sentences. Whole-sentence repetition catches what the dedup was
      built for; the short-fragment gate prevents the bullet-truncation
      regression.

    Sentence-level dedup still works for within-line repetition (the
    original use case — VLMs sometimes echo a substantive sentence
    verbatim immediately after itself in the same paragraph). Blank
    lines and citation suffixes (`(p. 245)`, `Fig. 24.`, `Text 4`)
    pass through untouched.
    """
    if not answer:
        return answer

    lines = answer.split("\n")
    seen: dict[str, int] = {}
    deduped_lines: list[str] = []
    fenced = False
    for line in lines:
        # RC-224 follow-up: fenced code and table rows pass through verbatim (the `_sub_outside_table_rows` rule).
        if _is_fence_line(line):
            fenced = not fenced
            deduped_lines.append(line)
            continue
        if fenced or line.lstrip().startswith("|") or _HEADING_RE.match(line) or not line.strip():
            # Blank lines are preserved so paragraph + heading boundaries survive; a repeated heading is structure.
            deduped_lines.append(line)
            continue
        sentences = re.split(r"(?<=[.!?])\s+", line)
        kept: list[str] = []
        for sentence in sentences:
            normalized = _normalize_answer_block(sentence)
            if not normalized:
                continue
            if _is_dedupable_sentence(sentence):
                count = seen.get(normalized, 0)
                if count >= max_duplicate_sentences:
                    continue
                seen[normalized] = count + 1
            # Short fragments (citations, abbreviations) always kept; they
            # do not contribute to the dedup `seen` map either, so a
            # downstream substantive sentence won't be falsely deduped
            # because it shares a citation suffix with an earlier line.
            kept.append(sentence.strip())
        if kept:
            # RC-224 follow-up: the line keeps its indentation (nested lists) and trailing spaces (a hard break).
            stripped = line.strip()
            indent, trail = line[: len(line) - len(line.lstrip())], line[len(line.rstrip()) :]
            joined = " ".join(kept)
            deduped_lines.append(line if joined == stripped else indent + joined + trail)
    return "\n".join(deduped_lines).strip()


def _prior_doc_ids(prior_reference: dict | None):
    if not isinstance(prior_reference, dict):
        return []
    doc_ids = []
    for chunk in chunks_format(prior_reference):
        if not isinstance(chunk, dict):
            continue
        doc_id = chunk.get("document_id") or chunk.get("doc_id")
        if doc_id and doc_id not in doc_ids:
            doc_ids.append(doc_id)
    return doc_ids


def _prior_reference_chunks(prior_reference: dict | None) -> list[dict]:
    if not isinstance(prior_reference, dict):
        return []
    raw_chunks = prior_reference.get("chunks") or []
    if not isinstance(raw_chunks, list):
        return []
    return [deepcopy(chunk) for chunk in raw_chunks if isinstance(chunk, dict)]


def _merge_chunk_lists(primary: list[dict], secondary: list[dict]) -> list[dict]:
    merged = []
    seen = set()
    for chunk in primary + secondary:
        chunk_id = chunk.get("chunk_id") or chunk.get("id")
        sig = chunk_id or _chunk_page_signature(chunk)
        if sig in seen:
            continue
        seen.add(sig)
        merged.append(chunk)
    return merged


def _merge_doc_aggs(primary: list[dict] | None, secondary: list[dict] | None) -> list[dict]:
    merged = []
    seen = set()
    for doc in (primary or []) + (secondary or []):
        if not isinstance(doc, dict):
            continue
        doc_id = _normalize_scalar(doc.get("doc_id"))
        if not doc_id or doc_id in seen:
            continue
        seen.add(doc_id)
        merged.append(doc)
    return merged


def _is_heading_like_layout(layout: str) -> bool:
    normalized = (layout or "").strip().lower()
    if not normalized:
        return False
    return bool(
        normalized in {"title", "section_header", "subtitle", "heading", "header"}
        or normalized.startswith("title_")
        or normalized.startswith("header_")
        or re.fullmatch(r"h[1-6]", normalized) is not None
    )


def _normalize_section_heading(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip().lower()


def _best_section_heading_from_payload(
    payload: dict,
    *,
    prompt_page: int | None,
    query_terms: set[str] | None = None,
) -> tuple[str, str, int] | None:
    best = None
    for block in _parse_source_blocks(payload):
        if not _is_heading_like_layout(block.get("layout") or ""):
            continue
        heading_text = re.sub(r"\s+", " ", (block.get("text") or "").strip())
        if not heading_text:
            continue
        block_pages = {
            int(pos[0])
            for pos in block.get("positions") or []
            if isinstance(pos, (list, tuple)) and len(pos) >= 1
        }
        same_page = prompt_page is not None and int(prompt_page) in block_pages
        overlap = _weighted_query_overlap_score(heading_text, query_terms)
        score = (
            0 if same_page else 1,
            -overlap,
            len(heading_text),
        )
        normalized = _normalize_section_heading(heading_text)
        candidate = (score, normalized, heading_text, overlap)
        if best is None or candidate < best:
            best = candidate
    if best is None:
        return None
    _, normalized, heading_text, overlap = best
    return normalized, heading_text, overlap


def _section_page_cluster_from_payloads(
    chunks: list[dict],
    source_chunk_payloads: dict[str, dict],
    *,
    query_terms: set[str] | None = None,
    max_chunks: int = 4,
) -> list[tuple[str, int]]:
    if not chunks or not source_chunk_payloads:
        return []

    analysis_window = chunks[: max(max_chunks * 4, 12)]
    grouped = {}
    for rank, chunk in enumerate(analysis_window):
        doc_id = _chunk_doc_id(chunk)
        page_num = _chunk_page_num(chunk)
        if not doc_id or page_num is None:
            continue

        best_heading = None
        for source_chunk_id in _multimodal_source_chunk_ids(chunk):
            payload = source_chunk_payloads.get(str(source_chunk_id)) or {}
            if not payload:
                continue
            heading = _best_section_heading_from_payload(
                payload,
                prompt_page=int(page_num),
                query_terms=query_terms,
            )
            if heading is None:
                continue
            if best_heading is None or heading[2] > best_heading[2]:
                best_heading = heading
            if heading[2] > 0:
                break

        if best_heading is None:
            continue
        heading_key, heading_text, overlap = best_heading
        group_key = (doc_id, heading_key)
        group = grouped.setdefault(
            group_key,
            {
                "pages": set(),
                "ranks": [],
                "overlap": 0,
                "heading": heading_text,
            },
        )
        group["pages"].add((doc_id, int(page_num)))
        group["ranks"].append(rank)
        group["overlap"] += overlap

    best_group = None
    best_score = None
    for payload in grouped.values():
        if len(payload["pages"]) <= 1:
            continue
        score = (
            len(payload["pages"]),
            payload["overlap"],
            -sum(payload["ranks"]),
        )
        if best_score is None or score > best_score:
            best_score = score
            best_group = payload

    if not best_group:
        return []

    ranked_pages = []
    page_set = best_group["pages"]
    seen = set()
    for chunk in analysis_window:
        page_key = (_chunk_doc_id(chunk), _chunk_page_num(chunk))
        if page_key not in page_set or page_key in seen:
            continue
        seen.add(page_key)
        ranked_pages.append(page_key)
    return ranked_pages


async def _section_page_cluster(
    chunks: list[dict],
    *,
    tenant_ids: list[str],
    kb_ids: list[str],
    query_terms: set[str] | None = None,
    max_chunks: int = 4,
) -> list[tuple[str, int]]:
    source_chunk_ids = []
    for chunk in chunks[: max(max_chunks * 4, 12)]:
        source_chunk_ids.extend(_multimodal_source_chunk_ids(chunk))
    if not source_chunk_ids:
        return []
    source_chunk_payloads = await _fetch_source_chunk_fields(
        tenant_ids,
        kb_ids,
        source_chunk_ids,
        ["page_num_int", "source_blocks_json"],
    )
    return _section_page_cluster_from_payloads(
        chunks,
        source_chunk_payloads,
        query_terms=query_terms,
        max_chunks=max_chunks,
    )


_PRIOR_CLUSTER_NEAR_RADIUS = 2
_COMPETING_CLUSTER_SUPPORT_RATIO = 0.72
_PROMPT_EVIDENCE_SUFFICIENT_COVERAGE = 0.60
_PROMPT_EVIDENCE_AMBIGUOUS_COVERAGE = 0.45


@dataclass(frozen=True)
class _PageClusterAnalysis:
    primary_pages: tuple[tuple[str, int], ...] = ()
    competitor_pages: tuple[tuple[str, int], ...] = ()
    has_competitor: bool = False
    primary_support: float = 0.0
    competitor_support: float = 0.0


@dataclass(frozen=True)
class _PromptEvidenceAssessment:
    sufficient: bool
    selected_support: float
    available_support: float
    coverage: float


@dataclass(frozen=True)
class _PromptSelectionDiagnostics:
    selection_mode: str
    preferred_pages: tuple[tuple[str, int], ...] = ()
    cluster_analysis: _PageClusterAnalysis = _PageClusterAnalysis()
    evidence_assessment: _PromptEvidenceAssessment = _PromptEvidenceAssessment(
        True, 0.0, 0.0, 1.0
    )


def _chunk_identity(chunk: dict):
    chunk_id = chunk.get("chunk_id") or chunk.get("id")
    return chunk_id or _chunk_page_signature(chunk)


def _branch_rank_score(rank: int) -> float:
    return 1.0 / float(rank + 1)


def _fuse_retrieval_chunks(
    global_chunks: list[dict],
    anchored_chunks: list[dict],
    *,
    prior_chunks: list[dict] | None = None,
    prior_weight: float = 1.0,
) -> list[dict]:
    """Fuse global and anchored retrieval branches with weighted scoring.

    ``prior_weight`` (0.0–1.0) scales the influence of the anchored branch
    and the proximity-to-prior bonus.  Even at the minimum floor, anchored
    pages contribute a meaningful score so conversational continuity is
    never fully lost.
    """
    if not anchored_chunks:
        return list(global_chunks)
    if not global_chunks:
        return list(anchored_chunks)

    # Imported lazily to avoid a circular import: follow_up.py imports chunk
    # helpers from this module at top level.
    from api.db.services.follow_up import _prior_anchor_pages_by_doc, _page_distance_to_prior

    prior_pages_by_doc = _prior_anchor_pages_by_doc(prior_chunks)
    candidates = {}

    def register(branch_chunks: list[dict], branch_name: str):
        for rank, chunk in enumerate(branch_chunks):
            ident = _chunk_identity(chunk)
            if ident not in candidates:
                candidates[ident] = {
                    "chunk": chunk,
                    "global_rank": None,
                    "anchored_rank": None,
                    "distance": _page_distance_to_prior(chunk, prior_pages_by_doc),
                }
            if branch_name == "global":
                candidates[ident]["global_rank"] = rank
            else:
                candidates[ident]["anchored_rank"] = rank
                if candidates[ident]["distance"] is None:
                    candidates[ident]["distance"] = _page_distance_to_prior(chunk, prior_pages_by_doc)

    register(global_chunks, "global")
    register(anchored_chunks, "anchored")

    def sort_key(item):
        payload = item[1]
        global_rank = payload["global_rank"]
        anchored_rank = payload["anchored_rank"]
        branch_hits = int(global_rank is not None) + int(anchored_rank is not None)
        score = 0.0
        if global_rank is not None:
            score += _branch_rank_score(global_rank)
        if anchored_rank is not None:
            score += _branch_rank_score(anchored_rank) * prior_weight
        # Proximity to prior is additive to the score, not a tiebreaker.
        # Scaled by prior_weight so weak-overlap turns get a small boost
        # while strong-overlap turns get a large one.
        distance = payload["distance"]
        if distance is not None:
            proximity_bonus = prior_weight * 0.4 / (1.0 + distance)
            score += proximity_bonus
        best_rank = min(
            rank for rank in (global_rank, anchored_rank) if rank is not None
        )
        return (
            score,
            branch_hits,
            -best_rank,
        )

    ordered = sorted(candidates.items(), key=sort_key, reverse=True)
    return [payload["chunk"] for _, payload in ordered]


def _query_terms(query: str) -> set[str]:
    terms = set()
    try:
        token_source = rag_tokenizer.tokenize(query or "").split()
    except Exception:
        # Keep lightweight query intent/ranking helpers independent of optional
        # tokenizer resources such as NLTK punkt models.
        token_source = re.findall(r"\w+", query or "", flags=re.UNICODE)
    for token in token_source:
        token = token.strip().lower()
        if len(token) >= 3:
            terms.add(token)
    return terms


def _salient_query_terms(query_terms: set[str] | None) -> set[str]:
    query_terms = set(query_terms or [])
    if not query_terms:
        return set()
    salient = {
        term
        for term in query_terms
        if term not in _GENERIC_EXTRACTION_TERMS and term not in _LOW_SIGNAL_LOCATOR_TERMS
    }
    return salient or query_terms


def _domain_answer_guidance(question_text: str, meta_domains: set[str] | None = None) -> dict[str, str]:
    labels = sorted({str(domain).strip() for domain in (meta_domains or set()) if str(domain).strip()}, key=str.lower)
    domain_context = ", ".join(labels) if labels else "the domain represented by the retrieved documents"

    return {
        "domain_context": domain_context,
    }


def _domain_professional_style_suffix(question_text: str, meta_domains: set[str] | None = None) -> str:
    guidance = _domain_answer_guidance(question_text, meta_domains)
    rendered = PROMPT_JINJA_ENV.from_string(VISION_ANSWER_CONTRACT_SUFFIX_PROMPT).render(
        domain_context=guidance["domain_context"],
    )
    return "\n\n" + rendered


def _query_term_variants(term: str) -> set[str]:
    normalized = str(term or "").strip().lower()
    if len(normalized) < 3:
        return set()

    variants = {normalized}
    if normalized.endswith("ies") and len(normalized) > 4:
        variants.add(normalized[:-3] + "y")
    if normalized.endswith("es") and len(normalized) > 4:
        variants.add(normalized[:-2])
    if normalized.endswith("s") and len(normalized) > 3:
        variants.add(normalized[:-1])
    return {variant for variant in variants if len(variant) >= 3}


def _text_terms(text: str) -> set[str]:
    # Markup is structure, not vocabulary: without stripping, `table`, `tbody`,
    # `td`, `div`, `class`, `colspan` become terms and dilute every overlap
    # ratio computed from these tokens — which is why table chunks lost their
    # lexical ties to prose chunks and never made it into the prompt.
    return {
        token.strip().lower()
        for token in re.findall(r"\w+", strip_markup(text), flags=re.UNICODE)
        if len(token.strip()) >= 3
    }


def _query_term_matches_text(term: str, text_terms: set[str]) -> bool:
    if not text_terms:
        return False
    return bool(_query_term_variants(term) & text_terms)


def _query_term_weights(segments: list[str], query_terms: set[str] | None) -> dict[str, int]:
    query_terms = _salient_query_terms(query_terms)
    if not query_terms or not segments:
        return {}

    segment_terms = [_text_terms(segment) for segment in segments]
    weights = {}
    for term in query_terms:
        match_count = sum(
            1 for terms in segment_terms if _query_term_matches_text(term, terms)
        )
        base_weight = 2 if len(term) >= 8 else 1
        if match_count <= 1:
            rarity_bonus = 2
        elif match_count == 2:
            rarity_bonus = 1
        else:
            rarity_bonus = 0
        weights[term] = base_weight + rarity_bonus
    return weights


_SPARSE_CATALOG_TOP_K = 6
_SPARSE_CATALOG_COSINE_MAX = 0.25


def _sparse_cosine(left, right) -> float:
    if not left.indices or not right.indices:
        return 0.0
    left_map = dict(zip(left.indices, left.values))
    dot = 0.0
    for index, value in zip(right.indices, right.values):
        other = left_map.get(index)
        if other is not None:
            dot += value * other
    if dot == 0.0:
        return 0.0
    left_norm = math.sqrt(sum(value * value for value in left.values))
    right_norm = math.sqrt(sum(value * value for value in right.values))
    if left_norm == 0.0 or right_norm == 0.0:
        return 0.0
    return dot / (left_norm * right_norm)


def _mean_pairwise_sparse_cosine(analysis_window: list[dict]) -> float | None:
    """Mean pairwise sparse cosine over the top-K analysis chunks, or None.

    Returns None when the sparse model is unavailable, when fewer than two
    chunks carry text, or when no chunk produces a non-empty sparse vector.
    Otherwise returns a value in [0, 1] where higher = more topic-coherent.
    """
    model = get_sparse_embedding_model()
    if model is None:
        return None
    texts: list[str] = []
    for chunk in analysis_window[:_SPARSE_CATALOG_TOP_K]:
        text = (chunk.get("content_with_weight") or chunk.get("content") or "").strip()
        if text:
            texts.append(text)
    if len(texts) < 2:
        return None
    vectors, _ = model.encode(texts)
    vectors = [vector for vector in vectors if vector.indices]
    if len(vectors) < 2:
        return None
    pair_count = 0
    cosine_sum = 0.0
    for i in range(len(vectors)):
        for j in range(i + 1, len(vectors)):
            cosine_sum += _sparse_cosine(vectors[i], vectors[j])
            pair_count += 1
    if pair_count == 0:
        return None
    return cosine_sum / pair_count


def _perplexity_catalog_signal(analysis_window: list[dict]) -> bool:
    """Fallback catalog gate based on rank-weighted page-mass perplexity.

    Used when the sparse model is unavailable (non-Qdrant doc engine) or when
    the analysis window has too little text to compute a meaningful spread.
    Catalog mode requires effective_pages > 3.0 — at least roughly four pages
    of comparable mass — which keeps "one dominant page plus a diffuse tail"
    out of the catalog regime.
    """
    page_score_mass: dict[tuple, float] = {}
    for rank, chunk in enumerate(analysis_window):
        page_key = _chunk_page_key(chunk)
        if page_key is None:
            continue
        page_score_mass[page_key] = page_score_mass.get(page_key, 0.0) + _branch_rank_score(rank)
    total = sum(page_score_mass.values())
    if total <= 0:
        return False
    entropy = 0.0
    for mass in page_score_mass.values():
        probability = mass / total
        if probability > 0:
            entropy -= probability * math.log(probability)
    return math.exp(entropy) > 3.0


def _has_structural_catalog_signal(analysis_window: list[dict]) -> bool:
    """Decide catalog mode from sparse-vector spread of the retrieval window.

    Two structural conditions, each grounded in what enumeration requires:

    1. Region-scope hits must land on more than one distinct page. A single
       region page never warrants enumeration — there is no second source.
    2. The mean pairwise sparse cosine of the top-K analysis chunks must fall
       below 0.25. Sparse vectors are language-agnostic BM25-style hashed
       token weights, so this is a true topic-coherence measure that needs no
       wordlists. A topic-dense section (e.g. "acupuncture for nausea") shares
       many high-weight tokens across its top hits and lands well above 0.25;
       a catalog/index page where each hit is a different figure or item
       shares almost no topic tokens and lands well below 0.25.

    When the sparse model is unavailable (non-Qdrant engine) or the window
    carries too little text to encode, we fall back to the perplexity gate,
    which is unit-aligned in effective page count rather than arbitrary
    fractions of mass.
    """
    if not analysis_window:
        return False

    region_pages: set[tuple] = set()
    for chunk in analysis_window:
        page_key = _chunk_page_key(chunk)
        if page_key is None:
            continue
        if _chunk_visual_scope(chunk) == VISION_SCOPE_REGION:
            region_pages.add(page_key)
    if len(region_pages) < 2:
        return False

    mean_cosine = _mean_pairwise_sparse_cosine(analysis_window)
    if mean_cosine is None:
        return _perplexity_catalog_signal(analysis_window)
    return mean_cosine < _SPARSE_CATALOG_COSINE_MAX


def _weighted_query_overlap_score(
    text: str,
    query_terms: set[str] | None,
    *,
    term_weights: dict[str, int] | None = None,
) -> int:
    query_terms = _salient_query_terms(query_terms)
    if not query_terms:
        return 0
    text_terms = _text_terms(text)
    if not text_terms:
        return 0
    score = 0
    for term in query_terms:
        if _query_term_matches_text(term, text_terms):
            score += (term_weights or {}).get(term, 2 if len(term) >= 8 else 1)
    return score


def _split_locator_segments(text: str) -> list[str]:
    # A one-line HTML table has no paragraph breaks and no sentence punctuation,
    # so it used to yield a single "segment" of raw markup and the excerpt became
    # 600 chars of `<td>`. strip_markup turns each row into its own line, giving
    # the splitters something real to split on.
    text = strip_markup(text)
    paragraphs = [segment.strip() for segment in re.split(r"\n\s*\n+", text or "") if segment.strip()]
    if len(paragraphs) > 1:
        return paragraphs
    return [
        segment.strip()
        for segment in re.split(r"(?<=[.!?])\s+|\n+", text or "")
        if segment.strip()
    ]


def _trim_text_to_token_limit(text: str, max_tokens: int | None) -> str:
    text = (text or "").strip()
    if max_tokens is None:
        return text
    if max_tokens <= 0 or not text:
        return ""
    if num_tokens_from_string(text) <= max_tokens:
        return text

    lo, hi = 0, len(text)
    best = ""
    while lo <= hi:
        mid = (lo + hi) // 2
        candidate = text[:mid].rstrip()
        if " " in candidate and mid < len(text):
            candidate = candidate.rsplit(" ", 1)[0].rstrip()
        if not candidate:
            lo = mid + 1
            continue
        if num_tokens_from_string(candidate) <= max_tokens:
            best = candidate
            lo = mid + 1
        else:
            hi = mid - 1
    return best


def _mixed_locator_token_budgets(
    *,
    prompt_chunk_count: int,
    text_only_count: int,
    shared_token_budget: int | None,
    include_main_locator: bool,
    prompt_unit_count: int | None = None,
    text_only_unit_count: int | None = None,
) -> tuple[int | None, int | None, int | None]:
    """Split one locator-token budget between image-attached and text-only evidence.

    Invariant 231 (G4): given both unit counts, the shares divide by units (a text-only unit is one with no
    image-eligible member) instead of chunks; the image reservation is not counted here (invariant 196)."""
    if (prompt_unit_count is None) != (text_only_unit_count is None):
        raise ValueError("prompt_unit_count and text_only_unit_count are given together or not at all")
    if prompt_unit_count is not None:
        prompt_chunk_count, text_only_count = prompt_unit_count, text_only_unit_count
    if shared_token_budget is None:
        return None, None, None
    budget = max(0, int(shared_token_budget))
    if budget <= 0 or text_only_count <= 0:
        return budget, 0, 0
    text_only_count = max(0, int(text_only_count))
    prompt_chunk_count = max(1, int(prompt_chunk_count))
    if not include_main_locator:
        per_text_block = (budget + text_only_count - 1) // text_only_count
        return 0, budget, per_text_block

    text_budget = (budget * text_only_count + prompt_chunk_count - 1) // prompt_chunk_count
    text_budget = min(budget, max(0, text_budget))
    main_budget = max(0, budget - text_budget)
    per_text_block = (text_budget + text_only_count - 1) // text_only_count if text_budget > 0 else 0
    return main_budget, text_budget, per_text_block


def _locator_sections_within_budget(
    primary: str,
    secondary: str,
    *,
    max_tokens: int | None,
) -> tuple[str, str]:
    """The (primary, secondary) locator sections kept under a shared budget, trimming primary first.

    Each kept section is a prefix of its stripped input, so ``_locator_blocks_within``
    can map it back to the blocks that survived."""
    primary = (primary or "").strip()
    secondary = (secondary or "").strip()
    if not primary:
        return "", _trim_text_to_token_limit(secondary, max_tokens)
    if not secondary:
        return _trim_text_to_token_limit(primary, max_tokens), ""
    if max_tokens is None:
        return primary, secondary

    secondary = _trim_text_to_token_limit(secondary, max_tokens)
    if not secondary:
        return _trim_text_to_token_limit(primary, max_tokens), ""

    remaining_for_primary = max(
        0,
        max_tokens - num_tokens_from_string(secondary) - num_tokens_from_string("\n\n------\n\n"),
    )
    return _trim_text_to_token_limit(primary, remaining_for_primary), secondary


def _join_locator_sections_preserving_secondary(
    primary: str,
    secondary: str,
    *,
    max_tokens: int | None,
) -> str:
    """Join locator sections while trimming primary first if the shared budget is tight."""
    return "\n\n------\n\n".join(
        section
        for section in _locator_sections_within_budget(primary, secondary, max_tokens=max_tokens)
        if section
    )


def _locator_blocks_within(blocks: list[tuple[int, str]], kept: str) -> dict[int, list[str]]:
    """Map a budget-trimmed locator section back to its chunks' blocks.

    ``blocks`` are the section's ``(chunk_index, block)`` pairs in join order and
    ``kept`` is a prefix of their ``\n\n------\n\n`` join (a token trim). A block
    inside the prefix is kept whole; the block the trim cuts keeps its cut text
    when its header line and some body survive; later blocks are gone."""
    separator = "\n\n------\n\n"
    kept_blocks: dict[int, list[str]] = {}
    offset = 0
    for chunk_index, block in blocks:
        if offset >= len(kept):
            break
        end = offset + len(block)
        if end <= len(kept):
            piece = block
        else:
            piece = kept[offset:].rstrip()
            header, _, body = piece.partition("\n")
            if not (header and body.strip()):
                break
        kept_blocks.setdefault(chunk_index, []).append(piece)
        offset = end + len(separator)
    return kept_blocks


def _best_locator_excerpt(text: str, query_terms: set[str] | None, *, max_chars: int | None = 900) -> str:
    raw_text = (text or "").strip()
    if not raw_text:
        return ""

    segments = _split_locator_segments(raw_text)
    if not segments:
        normalized = re.sub(r"\s+", " ", raw_text).strip()
        return normalized if max_chars is None else normalized[:max_chars].strip()

    term_weights = _query_term_weights(segments, query_terms)
    scores = [
        _weighted_query_overlap_score(segment, query_terms, term_weights=term_weights)
        for segment in segments
    ]
    best_idx = max(range(len(segments)), key=lambda idx: (scores[idx], -idx))
    best_score = scores[best_idx]
    if best_score <= 0:
        return re.sub(r"\s+", " ", raw_text)[:max_chars].strip()

    selected_indexes = [best_idx]
    best_segment = segments[best_idx].strip().lower()
    if best_idx > 0 and (
        len(segments[best_idx]) < 240
        or best_segment.startswith(_LOCATOR_CONNECTIVE_PREFIXES)
    ):
        selected_indexes.insert(0, best_idx - 1)
    if best_idx + 1 < len(segments) and (
        scores[best_idx + 1] > 0 or len(segments[best_idx]) < 200
    ):
        selected_indexes.append(best_idx + 1)

    excerpt = " ".join(segments[idx].strip() for idx in selected_indexes if 0 <= idx < len(segments))
    excerpt = re.sub(r"\s+", " ", excerpt).strip()
    if max_chars is None:
        return excerpt
    if len(excerpt) <= max_chars:
        return excerpt

    trimmed = excerpt[:max_chars].rstrip()
    if " " in trimmed:
        trimmed = trimmed.rsplit(" ", 1)[0]
    return trimmed


def _artifact_grounding_content(chunk: dict) -> str:
    body = str(chunk.get("content_with_weight") or chunk.get("content") or "").strip()
    label = str(chunk.get("artifact_label") or "").strip()
    return "\n".join(part for part in (label, body) if part)


_GENERIC_EXTRACTION_TERMS = {
    "a",
    "an",
    "and",
    "about",
    "according",
    "all",
    "any",
    "can",
    "could",
    "do",
    "does",
    "did",
    "extract",
    "find",
    "for",
    "from",
    "get",
    "help",
    "here",
    "how",
    "i",
    "it",
    "its",
    "just",
    "like",
    "me",
    "more",
    "my",
    "of",
    "on",
    "or",
    "our",
    "please",
    "provide",
    "text",
    "texts",
    "example",
    "examples",
    "passage",
    "passages",
    "paragraph",
    "paragraphs",
    "section",
    "sections",
    "excerpt",
    "excerpts",
    "cite",
    "cited",
    "citation",
    "citations",
    "quote",
    "quotes",
    "quoted",
    "full",
    "exact",
    "verbatim",
    "transcribe",
    "transcription",
    "expand",
    "show",
    "give",
    "tell",
    "the",
    "their",
    "them",
    "there",
    "these",
    "this",
    "that",
    "those",
    "to",
    "us",
    "what",
    "when",
    "where",
    "which",
    "who",
    "why",
    "with",
    "would",
    "you",
    "your",
}

_LOW_SIGNAL_LOCATOR_TERMS = {
    "actual",
    "answer",
    "answers",
    "ask",
    "calculated",
    "calculate",
    "calculation",
    "city",
    "context",
    "document",
    "documents",
    "evidence",
    "exists",
    "exist",
    "found",
    "include",
    "including",
    "information",
    "question",
    "questions",
    "related",
    "shown",
    "specific",
}

_LOCATOR_CONNECTIVE_PREFIXES = (
    "since ",
    "therefore ",
    "thus ",
    "however ",
    "but ",
    "because ",
    "although ",
    "the method ",
    "this method ",
    "these ",
    "they ",
    "it ",
)


def _query_overlap_score(chunk: dict, query_terms: set[str]) -> int:
    # Wire/carried-forward chunks carry only `content` (see generator.chunks_format):
    # reading `content_with_weight` alone scored them 0 and dropped them from
    # evidence selection on every follow-up turn.
    return _weighted_query_overlap_score(chunk_text(chunk), query_terms)


def _chunk_visual_scope(chunk: dict) -> str:
    scope = str(chunk.get("vision_scope", "") or "").strip().lower()
    if scope:
        return scope
    doc_type = str(chunk.get("doc_type_kwd") or chunk.get("doc_type") or "").strip().lower()
    if chunk.get("image_id") and doc_type in {"image", "figure", "table", "table_or_figure", "vision_image"}:
        return VISION_SCOPE_REGION
    return ""


def _chunk_page_num(chunk: dict):
    page_num = _normalize_scalar(chunk.get("page_num"))
    if page_num is None:
        page_num = _normalize_scalar(chunk.get("page_num_int"))
    if page_num is not None:
        return page_num
    positions = chunk.get("positions") or chunk.get("position_int") or []
    if isinstance(positions, list) and positions:
        first = positions[0]
        if isinstance(first, (list, tuple)) and first:
            return first[0]
    return None


def _chunk_doc_id(chunk: dict) -> str:
    return _normalize_scalar(chunk.get("doc_id") or chunk.get("document_id")) or ""


def _chunk_page_key(chunk: dict) -> tuple[str, int] | None:
    doc_id = _chunk_doc_id(chunk)
    page_num = _chunk_page_num(chunk)
    if not doc_id or page_num is None:
        return None
    try:
        return doc_id, int(page_num)
    except (TypeError, ValueError):
        return None


def _factual_continuation_cluster(chunks: list[dict], max_chunks: int, *, fallback_to_ranked: bool = True) -> list[dict]:
    if not chunks:
        return []
    anchor = chunks[0]
    anchor_page_key = _chunk_page_key(anchor)
    if anchor_page_key is None:
        return chunks[:max_chunks] if fallback_to_ranked else [anchor]
    anchor_doc_id, anchor_page = anchor_page_key

    page_chunks = {}
    for chunk in chunks[: max(max_chunks * 3, 8)]:
        if _chunk_doc_id(chunk) != anchor_doc_id:
            continue
        if _chunk_visual_scope(chunk) == VISION_SCOPE_REGION:
            continue
        page_key = _chunk_page_key(chunk)
        if page_key is None:
            continue
        _, page_num = page_key
        if page_num in page_chunks:
            continue
        page_chunks[page_num] = chunk

    if anchor_page not in page_chunks:
        page_chunks[anchor_page] = anchor

    forward = [anchor_page]
    next_page = anchor_page + 1
    while next_page in page_chunks and len(forward) < max_chunks:
        forward.append(next_page)
        next_page += 1

    backward = []
    prev_page = anchor_page - 1
    while prev_page in page_chunks and len(forward) + len(backward) < max_chunks:
        backward.insert(0, prev_page)
        prev_page -= 1

    selected_pages = backward + forward
    if len(selected_pages) <= 1:
        return chunks[:max_chunks] if fallback_to_ranked else [anchor]
    return [page_chunks[page_num] for page_num in selected_pages]


def _visual_prompt_selection(
    chunks: list[dict],
    max_chunks: int,
    *,
    preferred_pages: list[tuple[str, int]] | None = None,
    selection_mode: str = "visual",
) -> list[dict]:
    if not chunks:
        return []

    def page_key(chunk: dict) -> tuple[str, int | None]:
        return _chunk_page_key(chunk) or ("", None)

    # Catalog mode: maximize page diversity — one representative per page,
    # preferring regions when available, then filling with pages.
    if selection_mode == "catalog":
        return _catalog_prompt_selection(chunks, max_chunks)

    selected = []
    selected_keys = set()
    page_context_by_page = {}
    preferred_page_set = set(preferred_pages or [])
    for chunk in chunks:
        if _chunk_visual_scope(chunk) == VISION_SCOPE_REGION:
            continue
        key = page_key(chunk)
        page_context_by_page.setdefault(key, chunk)

    def add_chunk(chunk: dict):
        key = (
            _chunk_doc_id(chunk),
            _chunk_page_num(chunk),
            _chunk_visual_scope(chunk) or "page",
            _normalize_scalar(chunk.get("image_id")) or _normalize_scalar(chunk.get("expansion_image_id")) or "",
        )
        if key in selected_keys or len(selected) >= max_chunks:
            return
        selected.append(chunk)
        selected_keys.add(key)

    preferred_chunks = chunks
    remaining_chunks = []
    if preferred_page_set:
        preferred_chunks = [chunk for chunk in chunks if page_key(chunk) in preferred_page_set]
        remaining_chunks = [chunk for chunk in chunks if page_key(chunk) not in preferred_page_set]

    def select_regions(pool: list[dict]):
        for chunk in pool:
            if len(selected) >= max_chunks:
                break
            if _chunk_visual_scope(chunk) != VISION_SCOPE_REGION:
                continue
            add_chunk(chunk)
            page_context = page_context_by_page.get(page_key(chunk))
            if page_context is not None:
                add_chunk(page_context)

    select_regions(preferred_chunks)
    if not selected and preferred_page_set:
        for chunk in preferred_chunks:
            if len(selected) >= max_chunks:
                break
            add_chunk(chunk)
    if not selected:
        select_regions(chunks)
    if not selected:
        return chunks[:max_chunks]

    for chunk in preferred_chunks + remaining_chunks:
        if len(selected) >= max_chunks:
            break
        add_chunk(chunk)
    return selected


def _catalog_prompt_selection(
    chunks: list[dict],
    max_chunks: int,
) -> list[dict]:
    """Select one representative chunk per distinct page, maximizing coverage.

    Prefers region chunks when available for a page, otherwise uses the
    page-level chunk.  This gives the grounding model the most diverse
    set of figure/table pages to enumerate.
    """
    def page_key(chunk: dict) -> tuple[str, int | None]:
        return _chunk_page_key(chunk) or ("", None)

    best_per_page: dict[tuple, dict] = {}
    for chunk in chunks:
        pk = page_key(chunk)
        if pk in best_per_page:
            existing_scope = _chunk_visual_scope(best_per_page[pk])
            new_scope = _chunk_visual_scope(chunk)
            if existing_scope == VISION_SCOPE_REGION or new_scope != VISION_SCOPE_REGION:
                continue
        best_per_page[pk] = chunk

    selected = list(best_per_page.values())[:max_chunks]
    if not selected:
        return chunks[:max_chunks]
    return selected


def _prior_anchor_pages(prior_chunks: list[dict] | None) -> dict[str, list[int]]:
    anchors = defaultdict(set)
    for chunk in prior_chunks or []:
        doc_id = _chunk_doc_id(chunk)
        page_num = _chunk_page_num(chunk)
        if not doc_id or page_num is None:
            continue
        anchors[doc_id].add(int(page_num))
    return {doc_id: sorted(pages) for doc_id, pages in anchors.items() if pages}


def _topic_page_cluster(
    chunks: list[dict],
    *,
    max_chunks: int,
    prior_chunks: list[dict] | None = None,
    section_pages: list[tuple[str, int]] | None = None,
    selection_mode: str = "ranked",
    query_terms: set[str] | None = None,
    prior_weight: float = 0.0,
) -> list[tuple[str, int]]:
    if not chunks:
        return []
    if section_pages:
        return list(section_pages)

    analysis_window = chunks[: max(max_chunks * 4, 12)]
    page_entries = []
    seen_pages = set()
    for rank, chunk in enumerate(analysis_window):
        page_key = _chunk_page_key(chunk)
        if page_key is None:
            continue
        if page_key in seen_pages:
            continue
        seen_pages.add(page_key)
        doc_id, page_num = page_key
        page_entries.append(
            {
                "doc_id": doc_id,
                "page_num": page_num,
                "rank": rank,
                "page_key": page_key,
                "query_overlap": _query_overlap_score(chunk, query_terms or set()),
            }
        )
    if len(page_entries) <= 1:
        return []

    pages_by_doc = defaultdict(list)
    for entry in page_entries:
        pages_by_doc[entry["doc_id"]].append(entry)

    anchor_pages = _prior_anchor_pages(prior_chunks)
    page_span = max(4, max_chunks * 2)
    best_entries = []
    best_score = float("-inf")

    for doc_id, entries in pages_by_doc.items():
        entries = sorted(entries, key=lambda entry: entry["page_num"])
        for idx, start_entry in enumerate(entries):
            high = start_entry["page_num"] + page_span
            window_group = []
            for entry in entries[idx:]:
                if entry["page_num"] > high:
                    break
                window_group.append(entry)
            group = window_group
            if len(group) <= 1:
                continue
            overlap = 0
            anchored_pages = anchor_pages.get(doc_id) or []
            if anchored_pages:
                overlap = sum(
                    1
                    for entry in group
                    if any(abs(entry["page_num"] - page) <= _PRIOR_CLUSTER_NEAR_RADIUS for page in anchored_pages)
                )
            query_overlap = sum(entry["query_overlap"] for entry in group)
            rank_density = sum(_branch_rank_score(entry["rank"]) for entry in group)
            rank_sum = sum(entry["rank"] for entry in group)
            span = group[-1]["page_num"] - group[0]["page_num"]
            score = (
                query_overlap * 10.0
                + len(group) * 3.0
                + rank_density
                + overlap * prior_weight * 2.0
                - span * 0.1
                - rank_sum * 0.01
            )
            if score > best_score:
                best_score = score
                best_entries = sorted(group, key=lambda entry: entry["rank"])

    return [entry["page_key"] for entry in best_entries]


def _cluster_support_for_pages(
    chunks: list[dict],
    page_keys: set[tuple[str, int]],
    *,
    query_terms: set[str] | None = None,
    analysis_window: int,
) -> float:
    if not page_keys:
        return 0.0
    support = 0.0
    for rank, chunk in enumerate(chunks[:analysis_window]):
        page_key = _chunk_page_key(chunk)
        if page_key not in page_keys:
            continue
        support += _branch_rank_score(rank) + 0.2 * _query_overlap_score(chunk, query_terms or set())
    return support


def _analyze_page_clusters(
    chunks: list[dict],
    *,
    max_chunks: int,
    prior_chunks: list[dict] | None = None,
    section_pages: list[tuple[str, int]] | None = None,
    query_terms: set[str] | None = None,
    prior_weight: float = 0.0,
) -> _PageClusterAnalysis:
    primary_pages = _topic_page_cluster(
        chunks,
        max_chunks=max_chunks,
        prior_chunks=prior_chunks,
        section_pages=section_pages,
        selection_mode="ranked",
        query_terms=query_terms,
        prior_weight=prior_weight,
    )
    if not primary_pages:
        return _PageClusterAnalysis()

    primary_set = set(primary_pages)
    remaining = [
        chunk for chunk in chunks
        if _chunk_page_key(chunk) not in primary_set
    ]
    competitor_pages = _topic_page_cluster(
        remaining,
        max_chunks=max_chunks,
        prior_chunks=prior_chunks,
        section_pages=None,
        selection_mode="ranked",
        query_terms=query_terms,
        prior_weight=0.0,
    )
    if len(competitor_pages) < 2:
        return _PageClusterAnalysis(
            primary_pages=tuple(primary_pages),
            primary_support=_cluster_support_for_pages(
                chunks,
                primary_set,
                query_terms=query_terms,
                analysis_window=max(max_chunks * 4, 12),
            ),
        )

    competitor_set = set(competitor_pages)
    analysis_window = max(max_chunks * 4, 12)
    primary_support = _cluster_support_for_pages(
        chunks,
        primary_set,
        query_terms=query_terms,
        analysis_window=analysis_window,
    )
    competitor_support = _cluster_support_for_pages(
        chunks,
        competitor_set,
        query_terms=query_terms,
        analysis_window=analysis_window,
    )
    has_competitor = (
        primary_support <= 0 and competitor_support > 0
    ) or competitor_support >= primary_support * _COMPETING_CLUSTER_SUPPORT_RATIO
    return _PageClusterAnalysis(
        primary_pages=tuple(primary_pages),
        competitor_pages=tuple(competitor_pages),
        has_competitor=has_competitor,
        primary_support=primary_support,
        competitor_support=competitor_support,
    )


def _has_competing_page_cluster(
    chunks: list[dict],
    *,
    max_chunks: int,
    prior_chunks: list[dict] | None = None,
    section_pages: list[tuple[str, int]] | None = None,
    query_terms: set[str] | None = None,
    prior_weight: float = 0.0,
) -> bool:
    analysis = _analyze_page_clusters(
        chunks,
        max_chunks=max_chunks,
        prior_chunks=prior_chunks,
        section_pages=section_pages,
        query_terms=query_terms,
        prior_weight=prior_weight,
    )
    return analysis.has_competitor


def _reorder_chunks_by_page_cluster(
    chunks: list[dict],
    preferred_pages: list[tuple[str, int]] | None,
) -> list[dict]:
    if not chunks or not preferred_pages:
        return list(chunks)

    preferred_order = {}
    for index, page_key in enumerate(preferred_pages):
        preferred_order.setdefault(page_key, index)

    clustered = []
    remainder = []
    for order, chunk in enumerate(chunks):
        page_key = _chunk_page_key(chunk)
        if page_key in preferred_order:
            clustered.append((preferred_order[page_key], order, chunk))
        else:
            remainder.append(chunk)
    clustered.sort(key=lambda item: (item[0], item[1]))
    return [chunk for _, _, chunk in clustered] + remainder


_CATALOG_ALLOWED_FOLLOWUP_MODES = frozenset({"fresh"})


def _structural_prompt_selection_mode(
    chunks: list[dict],
    *,
    max_chunks: int,
    symbol_sensitive_query: bool,
    prior_chunks: list[dict] | None = None,
    section_pages: list[tuple[str, int]] | None = None,
    query_terms: set[str] | None = None,
    prior_weight: float = 0.0,
    cluster_analysis: _PageClusterAnalysis | None = None,
    follow_up_mode: str | None = None,
    answer_shape: str | None = None,
) -> str:
    """``answer_shape`` (invariant 158): the classified shape of the latest request. The result
    SHAPE (``_has_structural_catalog_signal``) only makes a turn a catalog CANDIDATE; only an
    ``enumerate`` request enters catalog; ``focused`` and ``unresolved`` (classifier timed out /
    failed) are answered ranked. ``None`` = no classification was asked for (direct callers keep
    the structural decision). Shape can only narrow catalog entry."""
    if not chunks:
        return "empty"
    if symbol_sensitive_query:
        return "visual"

    factual_cluster = _factual_continuation_cluster(chunks, max_chunks=max_chunks, fallback_to_ranked=False)
    cluster_analysis = cluster_analysis or _analyze_page_clusters(
        chunks,
        max_chunks=max_chunks,
        prior_chunks=prior_chunks,
        section_pages=section_pages,
        query_terms=query_terms,
        prior_weight=prior_weight,
    )
    primary_pages = list(cluster_analysis.primary_pages)
    primary_overlaps_prior = False
    if primary_pages and prior_chunks and prior_weight > 0:
        anchor_pages = _prior_anchor_pages(prior_chunks)
        for doc_id, page_num in primary_pages:
            anchors = anchor_pages.get(doc_id) or []
            if any(abs(int(page_num) - int(anchor_page)) <= _PRIOR_CLUSTER_NEAR_RADIUS for anchor_page in anchors):
                primary_overlaps_prior = True
                break
    if len(factual_cluster) > 1 and primary_overlaps_prior and not cluster_analysis.has_competitor:
        return "factual"

    analysis_window = chunks[: max(max_chunks * 2, 8)]
    if _has_structural_catalog_signal(analysis_window):
        # Catalog enumeration is a breadth-request mode. Continuation follow-up
        # modes (local_expand, label_resolve, compare, reuse) already carry an
        # established focus from the prior turn, so a diffuse retrieval shape
        # in that regime is not a list request — it is the follow-up query
        # pulling nearby context. Gate catalog on the planner's intent.
        if follow_up_mode is None or follow_up_mode in _CATALOG_ALLOWED_FOLLOWUP_MODES:
            if answer_shape in ("focused", "unresolved"):
                # invariant 158: one subject — the scattered shape is corpus noise. An UNRESOLVED
                # classification also answers ranked: measured, catalog broke 4/5 focused questions
                # while ranked still answered both list questions; ranked is the safe side.
                return "ranked"
            return "catalog"
    return "ranked"


def catalog_candidate(
    chunks: list[dict],
    *,
    symbol_sensitive_query: bool,
    max_chunks: int,
    prior_chunks: list[dict] | None = None,
    section_pages: list[tuple[str, int]] | None = None,
    query_terms: set[str] | None = None,
    prior_weight: float = 0.0,
    follow_up_mode: str | None = None,
) -> bool:
    """Invariant 158, phase 1 of 3 (candidate → classify → select once): would the structural
    decision enter catalog mode for these chunks? Pure; same inputs as ``_select_prompt_evidence``.
    Only a candidate turn pays for the answer-shape classification."""
    if not chunks:
        return False
    return _structural_prompt_selection_mode(
        chunks,
        max_chunks=max_chunks,
        symbol_sensitive_query=symbol_sensitive_query,
        prior_chunks=prior_chunks,
        section_pages=section_pages,
        query_terms=query_terms,
        prior_weight=prior_weight,
        follow_up_mode=follow_up_mode,
    ) == "catalog"


def _assess_prompt_evidence(
    selected_chunks: list[dict],
    candidate_chunks: list[dict],
    *,
    query_terms: set[str] | None = None,
    max_chunks: int,
) -> _PromptEvidenceAssessment:
    salient_terms = _salient_query_terms(query_terms)
    if not salient_terms:
        return _PromptEvidenceAssessment(True, 0.0, 0.0, 1.0)

    analysis_window = max(max_chunks * 4, 12)
    available_support = 0.0
    for rank, chunk in enumerate(candidate_chunks[:analysis_window]):
        overlap = _query_overlap_score(chunk, salient_terms)
        if overlap <= 0:
            continue
        available_support += _branch_rank_score(rank) * overlap
    if available_support <= 0:
        return _PromptEvidenceAssessment(True, 0.0, 0.0, 1.0)

    selected_pages = {
        page_key for chunk in selected_chunks
        if (page_key := _chunk_page_key(chunk)) is not None
    }
    positive_selected_pages = 0
    for page_key in selected_pages:
        if _cluster_support_for_pages(
            candidate_chunks,
            {page_key},
            query_terms=salient_terms,
            analysis_window=analysis_window,
        ) > 0:
            positive_selected_pages += 1

    selected_support = _cluster_support_for_pages(
        candidate_chunks,
        selected_pages,
        query_terms=salient_terms,
        analysis_window=analysis_window,
    )
    coverage = selected_support / available_support if available_support > 0 else 1.0
    sufficient = (
        coverage >= _PROMPT_EVIDENCE_SUFFICIENT_COVERAGE
        or (coverage >= _PROMPT_EVIDENCE_AMBIGUOUS_COVERAGE and positive_selected_pages >= 2)
    )
    return _PromptEvidenceAssessment(sufficient, selected_support, available_support, coverage)


def _select_prompt_evidence(
    chunks: list[dict],
    *,
    symbol_sensitive_query: bool,
    max_chunks: int,
    prior_chunks: list[dict] | None = None,
    section_pages: list[tuple[str, int]] | None = None,
    query_terms: set[str] | None = None,
    prior_weight: float = 0.0,
    return_diagnostics: bool = False,
    follow_up_mode: str | None = None,
    answer_shape: str | None = None,
) -> tuple[list[dict], str] | tuple[list[dict], str, _PromptSelectionDiagnostics]:
    if not chunks:
        empty_diagnostics = _PromptSelectionDiagnostics(selection_mode="empty")
        if return_diagnostics:
            return [], "empty", empty_diagnostics
        return [], "empty"

    cluster_analysis = _analyze_page_clusters(
        chunks,
        max_chunks=max_chunks,
        prior_chunks=prior_chunks,
        section_pages=section_pages,
        query_terms=query_terms,
        prior_weight=prior_weight,
    )
    selection_mode = _structural_prompt_selection_mode(
        chunks,
        max_chunks=max_chunks,
        symbol_sensitive_query=symbol_sensitive_query,
        prior_chunks=prior_chunks,
        section_pages=section_pages,
        query_terms=query_terms,
        prior_weight=prior_weight,
        cluster_analysis=cluster_analysis,
        follow_up_mode=follow_up_mode,
        answer_shape=answer_shape,
    )
    primary_pages = list(cluster_analysis.primary_pages)
    preferred_pages = []
    if selection_mode in {"catalog", "factual"} or (prior_chunks and prior_weight > 0) or section_pages:
        preferred_pages = list(primary_pages)
    if preferred_pages and selection_mode != "factual" and cluster_analysis.has_competitor:
        primary_set = set(primary_pages)
        competitor_chunks = [
            chunk for chunk in chunks
            if _chunk_page_key(chunk) not in primary_set
        ]
        preferred_pages.extend(
            list(cluster_analysis.competitor_pages) or _topic_page_cluster(
                competitor_chunks,
                max_chunks=max_chunks,
                prior_chunks=None,
                section_pages=None,
                selection_mode="ranked",
                query_terms=query_terms,
                prior_weight=0.0,
            )
        )
    prioritized_chunks = _reorder_chunks_by_page_cluster(chunks, preferred_pages)
    if selection_mode in {"catalog", "visual"}:
        selected = _visual_prompt_selection(
            prioritized_chunks,
            max_chunks=max_chunks,
            preferred_pages=preferred_pages,
            selection_mode=selection_mode,
        )
        logging.info(
            "Prompt evidence selection: %s query (shape=%s) selected %s preferred_pages=%s",
            selection_mode,
            answer_shape or "unclassified",
            [(_chunk_doc_id(chunk), _chunk_page_num(chunk), _chunk_visual_scope(chunk) or "page") for chunk in selected],
            preferred_pages,
        )
        diagnostics = _PromptSelectionDiagnostics(
            selection_mode=selection_mode,
            preferred_pages=tuple(preferred_pages),
            cluster_analysis=cluster_analysis,
            evidence_assessment=_assess_prompt_evidence(
                selected,
                chunks,
                query_terms=query_terms,
                max_chunks=max_chunks,
            ),
        )
        if return_diagnostics:
            return selected, selection_mode, diagnostics
        return selected, selection_mode

    if selection_mode == "factual":
        selected = _factual_continuation_cluster(prioritized_chunks, max_chunks=max_chunks)
    else:
        # R4c rev 1/2 (2026-07-02, REVERTED 2026-07-03): adjacency-grown package
        # reordering measured NEGATIVE twice on the tcm-004 cross-book anchor —
        # package ORDER feeds the grounding map-reduce batch composition, so
        # upstream reordering changes grounding outcomes unpredictably. A future
        # R4c must act on the grounding-region BUDGET allocation
        # (_select_grounding_regions), not on this rank order. See audit doc
        # 2026-07-02/03 R4c entries before re-attempting.
        selected = prioritized_chunks[:max_chunks]

    assessment = _assess_prompt_evidence(
        selected,
        chunks,
        query_terms=query_terms,
        max_chunks=max_chunks,
    )
    if not assessment.sufficient and cluster_analysis.competitor_pages:
        broadened_pages = list(preferred_pages)
        for page_key in cluster_analysis.competitor_pages:
            if page_key not in broadened_pages:
                broadened_pages.append(page_key)
        prioritized_chunks = _reorder_chunks_by_page_cluster(chunks, broadened_pages)
        selected = prioritized_chunks[:max_chunks]
        preferred_pages = broadened_pages
        selection_mode = "ranked"
        assessment = _assess_prompt_evidence(
            selected,
            chunks,
            query_terms=query_terms,
            max_chunks=max_chunks,
        )
        logging.info(
            "Prompt evidence fallback: broadened selection coverage=%.2f support=%.2f/%.2f preferred_pages=%s",
            assessment.coverage,
            assessment.selected_support,
            assessment.available_support,
            preferred_pages,
        )

    logging.info(
        "Prompt evidence selection: %s query (shape=%s) selected %s preferred_pages=%s",
        selection_mode,
        answer_shape or "unclassified",
        [(_chunk_doc_id(chunk), _chunk_page_num(chunk), _chunk_visual_scope(chunk) or "page") for chunk in selected],
        preferred_pages,
    )
    diagnostics = _PromptSelectionDiagnostics(
        selection_mode=selection_mode,
        preferred_pages=tuple(preferred_pages),
        cluster_analysis=cluster_analysis,
        evidence_assessment=assessment,
    )
    if return_diagnostics:
        return selected, selection_mode, diagnostics
    return selected, selection_mode


def _multimodal_final_answer_enabled(dialog) -> bool:
    return bool((getattr(dialog, "llm_setting", None) or {}).get("vision_multimodal_answer"))


def _multimodal_answer_mode(*, passage_extraction_query: bool, selection_mode: str) -> str:
    if passage_extraction_query:
        return "extraction"
    if selection_mode == "catalog":
        return "catalog"
    return "qa"


def _multimodal_prefers_source_chunk_crops(
    *,
    multimodal_answer_mode: str,
    prompt_chunks: list[dict] | None,
    symbol_sensitive_expansion: bool,
) -> bool:
    # Preserve chunk-local crops whenever the turn needs localized visual
    # evidence. Symbol-sensitive turns still need page context, but if the
    # retrieved evidence is a region then the crop is part of the evidence and
    # must be sent with that context.
    has_region_evidence = any(_chunk_visual_scope(chunk) == VISION_SCOPE_REGION for chunk in prompt_chunks or [])
    if symbol_sensitive_expansion:
        return has_region_evidence
    if multimodal_answer_mode != "catalog":
        return True
    return has_region_evidence


# VLM image-token cost. A page-sized image at typical resolutions tiles to
# roughly this many tokens for current open-weights VLMs (MiniCPM-V, Qwen2-VL,
# InternVL). Used only as a unit-conversion factor between the model's
# token-context budget and the image count we can afford to send.
_VLM_PER_IMAGE_TOKENS = 2000

# Headroom inside the VLM context window for the grounded-evidence response
# the model is expected to emit, plus tokenizer-vs-server rounding slack.
_VLM_RESPONSE_RESERVE_TOKENS = 512
_VLM_BUDGET_SAFETY_TOKENS = 256

# Most multi-page evidence spans 1-3 pages (paragraph continuation, two-page
# figure spreads). Used as a coarse over-allocation factor when the budget
# caller doesn't pre-compute exact pages-per-chunk; the spec builder enforces
# the actual count per chunk, so over-allocation is safe — VLM token budget
# still caps the final image count.
_MULTIMODAL_MAX_PAGES_PER_CHUNK = 3

# Minimum locator-text reservation for the grounder (F3, 2026-05-22).
# When the chunk set is large and `prefer_source_chunk_crops=True`, the
# image-token protection can otherwise consume the entire model context,
# leaving the grounder to operate blind on images with no text guidance.
# 4000 tokens ≈ 2-3 full pages of locator text — enough for substantive
# guidance without overwhelming the image budget.
_MIN_LOCATOR_TOKENS = 4000

# Locator breadth scales with the selected evidence window. This is not a
# truncation cap; it is a proportional reservation derived from the same image
# token unit used by the VLM budget. A selected evidence unit needs enough
# locator text to tell Stage 1 why it was retrieved, especially when linked
# continuation pages carry details without repeating the user's exact terms.
_LOCATOR_TOKENS_PER_SELECTED_CHUNK = max(1, _VLM_PER_IMAGE_TOKENS // 4)


@dataclass(frozen=True)
class _MultimodalImageBudget:
    prompt_chunk_count: int
    prefer_source_chunk_crops: bool
    multiplier: int
    mode_cap: int
    budget_cap: int | None
    final_limit: int
    model_max_tokens: int
    text_prompt_tokens: int
    available_tokens: int
    trimmed_by_budget: bool


@dataclass(frozen=True)
class _MultimodalLocatorTextBudget:
    token_limit: int | None
    model_max_tokens: int
    base_prompt_tokens: int
    available_tokens: int
    protected_image_slots: int
    protected_image_tokens: int
    mode_cap: int
    limited_by_context: bool


def _locator_token_floor_for_selected_evidence(
    *,
    prompt_chunk_count: int,
    available_tokens: int,
) -> int:
    if available_tokens <= 0:
        return 0
    proportional_floor = max(0, int(prompt_chunk_count)) * _LOCATOR_TOKENS_PER_SELECTED_CHUNK
    return min(available_tokens, max(_MIN_LOCATOR_TOKENS, proportional_floor))


def _multimodal_image_budget(
    mode: str,
    *,
    prompt_chunk_count: int = 0,
    pages_per_chunk: list[int] | None = None,
    prefer_source_chunk_crops: bool = False,
    model_max_tokens: int = 0,
    text_prompt_tokens: int = 0,
) -> _MultimodalImageBudget:
    if prompt_chunk_count <= 0:
        return _MultimodalImageBudget(
            prompt_chunk_count=0,
            prefer_source_chunk_crops=prefer_source_chunk_crops,
            multiplier=0,
            mode_cap=0,
            budget_cap=0 if model_max_tokens > 0 else None,
            final_limit=0,
            model_max_tokens=max(0, model_max_tokens),
            text_prompt_tokens=max(0, text_prompt_tokens),
            available_tokens=0,
            trimmed_by_budget=False,
        )
    multiplier = 2 if prefer_source_chunk_crops else 1
    # Top-N controls the number of evidence units (chunks). A unit may span
    # multiple pages and therefore needs more visual slots than a single-page
    # one. When the caller pre-computed exact pages-per-chunk, sum them; else
    # over-allocate by the multi-page hint (the spec builder caps to actual).
    if pages_per_chunk:
        total_pages = sum(max(1, n) for n in pages_per_chunk)
    else:
        total_pages = prompt_chunk_count * _MULTIMODAL_MAX_PAGES_PER_CHUNK
    mode_cap = max(1, total_pages * multiplier)

    if model_max_tokens <= 0:
        return _MultimodalImageBudget(
            prompt_chunk_count=prompt_chunk_count,
            prefer_source_chunk_crops=prefer_source_chunk_crops,
            multiplier=multiplier,
            mode_cap=mode_cap,
            budget_cap=None,
            final_limit=mode_cap,
            model_max_tokens=0,
            text_prompt_tokens=max(0, text_prompt_tokens),
            available_tokens=0,
            trimmed_by_budget=False,
        )

    available = model_max_tokens - max(0, text_prompt_tokens) - _VLM_RESPONSE_RESERVE_TOKENS - _VLM_BUDGET_SAFETY_TOKENS
    if available <= 0:
        return _MultimodalImageBudget(
            prompt_chunk_count=prompt_chunk_count,
            prefer_source_chunk_crops=prefer_source_chunk_crops,
            multiplier=multiplier,
            mode_cap=mode_cap,
            budget_cap=0,
            final_limit=0,
            model_max_tokens=model_max_tokens,
            text_prompt_tokens=max(0, text_prompt_tokens),
            available_tokens=max(0, available),
            trimmed_by_budget=True,
        )
    budget_cap = available // _VLM_PER_IMAGE_TOKENS
    final_limit = max(0, min(mode_cap, budget_cap))
    return _MultimodalImageBudget(
        prompt_chunk_count=prompt_chunk_count,
        prefer_source_chunk_crops=prefer_source_chunk_crops,
        multiplier=multiplier,
        mode_cap=mode_cap,
        budget_cap=budget_cap,
        final_limit=final_limit,
        model_max_tokens=model_max_tokens,
        text_prompt_tokens=max(0, text_prompt_tokens),
        available_tokens=max(0, available),
        trimmed_by_budget=budget_cap < mode_cap,
    )


def _multimodal_image_limit(
    mode: str,
    *,
    prompt_chunk_count: int = 0,
    prefer_source_chunk_crops: bool = False,
    model_max_tokens: int = 0,
    text_prompt_tokens: int = 0,
) -> int:
    return _multimodal_image_budget(
        mode,
        prompt_chunk_count=prompt_chunk_count,
        prefer_source_chunk_crops=prefer_source_chunk_crops,
        model_max_tokens=model_max_tokens,
        text_prompt_tokens=text_prompt_tokens,
    ).final_limit


def _multimodal_locator_text_budget(
    mode: str,
    *,
    prompt_chunk_count: int = 0,
    pages_per_chunk: list[int] | None = None,
    prefer_source_chunk_crops: bool = False,
    model_max_tokens: int = 0,
    base_prompt_tokens: int = 0,
    image_eligible_chunk_count: int | None = None,
) -> _MultimodalLocatorTextBudget:
    """Compute the locator-text token budget for the grounding prompt.

    ``image_eligible_chunk_count`` is the count of chunks that will actually
    produce image_specs (i.e. survive ``_has_image_eligible_evidence``).
    When None, falls back to ``prompt_chunk_count`` for backward
    compatibility. P7 (2026-05-21) — without this parameter the budget
    reserves image-token slots for text-only chunks that won't render
    any images, starving the locator text in mixed-mode KBs:

        24 chunks, 20 text-only, 4 image-bearing, prefer_source_chunk_crops=True
        → protected_image_slots = min(mode_cap, 24*2) = 48
        → protected_image_tokens = 48 * 2000 = 96000
        → available_locator_tokens = max(0, 65536 - prompt - 96000) = 0

    With the correct image-eligible count:

        → protected_image_slots = min(mode_cap, 4*2) = 8
        → protected_image_tokens = 8 * 2000 = 16000
        → available_locator_tokens = max(0, 65536 - prompt - 16000) ≈ 47000

    so the [Text K | text-only] section actually reaches the grounder
    and text-only evidence is grounded with proper identifiers (Fix B).
    """
    # F3 (2026-05-22): the previous P7 fix capped `slot_basis` at
    # `image_eligible_chunk_count` but still multiplied by the
    # ``prefer_source_chunk_crops`` factor of 2 AND capped at
    # ``mode_budget.mode_cap`` rather than the actual ``final_limit``.
    # For a 16-chunk all-image-eligible case with crops:
    #   protected_image_slots = min(52, 16*2) = 32
    #   protected_image_tokens = 32 * 2000 = 64000
    #   available = 65536 - 2182 - 768 = 62586
    #   token_limit = max(0, 62586 - 64000) = 0  ← LOCATOR STARVED
    # The actual image budget caps at ~31 images (62586/2000), but the
    # locator math over-reserves for 32 slots, leaving 0 for locator text.
    # Pass `model_max_tokens` and `base_prompt_tokens` into the image
    # budget so it returns the realistic `final_limit`, then protect
    # ONLY that many slots.
    mode_budget = _multimodal_image_budget(
        mode,
        prompt_chunk_count=prompt_chunk_count,
        pages_per_chunk=pages_per_chunk,
        prefer_source_chunk_crops=prefer_source_chunk_crops,
        model_max_tokens=model_max_tokens,
        text_prompt_tokens=base_prompt_tokens,
    )
    if prompt_chunk_count <= 0:
        return _MultimodalLocatorTextBudget(
            token_limit=0,
            model_max_tokens=max(0, model_max_tokens),
            base_prompt_tokens=max(0, base_prompt_tokens),
            available_tokens=0,
            protected_image_slots=0,
            protected_image_tokens=0,
            mode_cap=0,
            limited_by_context=False,
        )

    multiplier = 2 if prefer_source_chunk_crops else 1
    # Use image-eligible count when caller supplied it (P7); else fall back
    # to total chunk count for the legacy / pure-vision path.
    if image_eligible_chunk_count is None:
        slot_basis = prompt_chunk_count
    else:
        slot_basis = max(1, int(image_eligible_chunk_count))
    # F3: cap at the ACTUAL final_limit (after token budget), not just
    # mode_cap. When the image count gets clipped by the model context
    # (the common case for 65k-context VLMs with multi-page evidence),
    # the locator must not reserve protection for images that will
    # never be sent.
    #
    # Edge case: when `model_max_tokens` was supplied but `final_limit`
    # came back as 0 (context too small for even one image), the
    # protection should also be 0 — no images means nothing to
    # protect. When `model_max_tokens == 0` (caller didn't supply,
    # context unknown), `final_limit == mode_cap` from the
    # _multimodal_image_budget early-return, so the ceiling is still
    # mode_cap and that's the right fallback. The condition uses
    # `model_max_tokens > 0` as the discriminator so the two cases
    # don't conflate.
    if model_max_tokens > 0:
        # Realistic ceiling — may be 0 if context can't fit any image.
        image_count_ceiling = mode_budget.final_limit
    else:
        # Context unknown — fall back to theoretical mode_cap.
        image_count_ceiling = mode_budget.mode_cap
    if model_max_tokens <= 0:
        protected_image_slots = min(max(0, image_count_ceiling), max(1, slot_basis * multiplier)) if image_count_ceiling > 0 else 0
        protected_image_tokens = protected_image_slots * _VLM_PER_IMAGE_TOKENS
        return _MultimodalLocatorTextBudget(
            token_limit=None,
            model_max_tokens=0,
            base_prompt_tokens=max(0, base_prompt_tokens),
            available_tokens=0,
            protected_image_slots=protected_image_slots,
            protected_image_tokens=protected_image_tokens,
            mode_cap=mode_budget.mode_cap,
            limited_by_context=False,
        )

    available = (
        model_max_tokens
        - max(0, base_prompt_tokens)
        - _VLM_RESPONSE_RESERVE_TOKENS
        - _VLM_BUDGET_SAFETY_TOKENS
    )
    locator_floor = _locator_token_floor_for_selected_evidence(
        prompt_chunk_count=prompt_chunk_count,
        available_tokens=max(0, available),
    )
    protected_image_slots = min(max(0, image_count_ceiling), max(1, slot_basis * multiplier)) if image_count_ceiling > 0 else 0
    if locator_floor > _MIN_LOCATOR_TOKENS:
        # Large selected evidence windows need locator breadth more than they
        # need a crop for every page. Trade image slots back to locator text
        # before the floor is breached; the actual image builder will still
        # spend every remaining image slot fairly across selected chunks.
        image_slots_after_locator = max(0, (max(0, available) - locator_floor) // _VLM_PER_IMAGE_TOKENS)
        protected_image_slots = min(protected_image_slots, image_slots_after_locator)
    protected_image_tokens = protected_image_slots * _VLM_PER_IMAGE_TOKENS

    # F3+: reserve locator guidance so the grounder does not operate blind.
    # The reservation scales with selected evidence breadth; image protection
    # is the movable side of the budget when the context cannot hold both.
    token_limit = max(locator_floor, available - protected_image_tokens)
    token_limit = max(0, min(token_limit, available))
    return _MultimodalLocatorTextBudget(
        token_limit=token_limit,
        model_max_tokens=model_max_tokens,
        base_prompt_tokens=max(0, base_prompt_tokens),
        available_tokens=max(0, available),
        protected_image_slots=protected_image_slots,
        protected_image_tokens=protected_image_tokens,
        mode_cap=mode_budget.mode_cap,
        limited_by_context=token_limit < max(0, available),
    )


def _selected_prompt_image_ids(chunks: list[dict], max_units: int = 3) -> list[str]:
    """Invariant 231 (A2c, S-C C2j): the cap counts image-bearing UNITS (`unit_key_runs`: a section group's members
    are one unit, every other chunk its own): every image id of the first `max_units` such units, in order."""
    image_ids = []
    seen = set()
    units = 0
    start = 0
    for run in unit_key_runs(chunks):
        members, start = chunks[start:start + len(run)], start + len(run)
        added = False
        for chunk in members:
            image_id = _normalize_scalar(chunk.get("image_id")) or _normalize_scalar(chunk.get("expansion_image_id"))
            if not image_id or image_id in seen:
                continue
            seen.add(image_id)
            image_ids.append(image_id)
            added = True
        units += added
        if units >= max_units:
            break
    return image_ids


def _multimodal_source_chunk_ids(chunk: dict) -> list[str]:
    source_chunk_ids = []
    seen = set()

    def add(raw_value):
        value = _normalize_scalar(raw_value)
        if value is None:
            return
        value = str(value)
        if value in seen:
            return
        seen.add(value)
        source_chunk_ids.append(value)

    for raw_values in (
        chunk.get(VISION_SOURCE_CHUNK_IDS_FIELD) or [],
        chunk.get("expansion_source_chunk_ids") or [],
    ):
        if not isinstance(raw_values, (list, tuple, set)):
            raw_values = [raw_values]
        for raw_value in raw_values:
            add(raw_value)

    add(chunk.get("chunk_id"))
    add(chunk.get("id"))

    return source_chunk_ids


def _ranked_source_chunk_matches(
    prompt_chunk: dict,
    source_chunk_payloads: dict[str, dict],
    *,
    query_terms: set[str] | None = None,
    require_content: bool = False,
    require_image: bool = False,
) -> list[tuple[str, dict]]:
    query_terms = query_terms or set()
    matches = []
    prompt_page = _chunk_page_num(prompt_chunk)
    for order, source_chunk_id in enumerate(_multimodal_source_chunk_ids(prompt_chunk)):
        payload = source_chunk_payloads.get(source_chunk_id) or {}
        if not payload or not _source_chunk_matches_prompt_chunk(prompt_chunk, payload):
            continue
        content = (payload.get("content_with_weight") or "").strip()
        image_id = _normalize_scalar(payload.get("img_id"))
        if require_content and not content:
            continue
        if require_image and not image_id:
            continue
        source_pages = _source_chunk_pages(payload)
        exact_page_match = prompt_page is not None and prompt_page in source_pages
        overlap = _query_overlap_score(payload, query_terms)
        matches.append(
            (
                source_chunk_id,
                payload,
                (
                    -overlap,
                    0 if exact_page_match else 1,
                    0 if image_id else 1,
                    0 if content else 1,
                    order,
                ),
            )
        )
    matches.sort(key=lambda item: item[2])
    return [(source_chunk_id, payload) for source_chunk_id, payload, _ in matches]


def _direct_chunk_image_id(chunk: dict) -> str:
    # A tier1 GROUP's display panel (RFC §7) is allowed into the GROUNDER stack
    # ONLY via the exclusive emitter (which reads display_image_id directly). This
    # helper feeds page-context and citation-gold image ids, so it must NEVER hand
    # out the panel — the single chokepoint that keeps the panel out of both.
    if _chunk_visual_scope(chunk) == VISION_SCOPE_GROUP:
        return ""
    image_id = (
        _normalize_scalar(chunk.get("display_image_id"))
        or _normalize_scalar(chunk.get("display_img_id"))
        or _normalize_scalar(chunk.get("image_id"))
        or _normalize_scalar(chunk.get("expansion_image_id"))
    )
    return str(image_id) if image_id else ""


def _group_panel_image_id(chunk: dict) -> str:
    """The display-panel image id a tier1 GROUP contributes to the grounder, or "".

    A GROUP is image-eligible IFF it is emittable: a non-empty ``artifact_group_id``
    AND a display panel (``display_image_id`` / ``display_img_id``). This is the SINGLE
    predicate shared by image-eligibility, text-only classification, and the exclusive
    emitter — they must never disagree, else a GROUP that is called image-eligible but
    refused by the emitter would vanish (no image spec AND no ``[Text K]`` locator). A
    GROUP that is not emittable (native-text, torn panel, or malformed) is OCR-only.
    """
    if _chunk_visual_scope(chunk) != VISION_SCOPE_GROUP:
        return ""
    gid = _normalize_scalar(chunk.get("artifact_group_id")) or ""
    panel = _normalize_scalar(chunk.get("display_image_id")) or _normalize_scalar(chunk.get("display_img_id")) or ""
    return str(panel) if (gid and panel) else ""


def _source_page_image_id(
    chunk: dict,
    source_chunk_payloads: dict[str, dict],
    *,
    query_terms: set[str] | None = None,
) -> str:
    for _, payload in _ranked_source_chunk_matches(
        chunk,
        source_chunk_payloads,
        query_terms=query_terms,
        require_image=True,
    ):
        image_id = _normalize_scalar(payload.get("img_id"))
        if image_id:
            return str(image_id)
    return ""


def _position_pages(positions) -> list[int]:
    pages = []
    seen = set()
    for pos in positions or []:
        if not isinstance(pos, (list, tuple)) or not pos:
            continue
        page_num = _normalize_int(pos[0])
        if page_num is None or page_num in seen:
            continue
        seen.add(page_num)
        pages.append(page_num)
    return pages


def _visual_pages_for_chunk(
    chunk: dict,
    source_chunk_payloads: dict[str, dict] | None = None,
    *,
    query_terms: set[str] | None = None,
) -> list[int | None]:
    """Return the ordered list of pages this chunk's evidence covers.

    A chunk represents one logical evidence unit. That unit may span multiple
    pages (paragraph continuation, two-page figure spread). The grounder needs
    one image per page in the span to read the full evidence. Pages are
    constrained to include the chunk's prompt page when one is set, so we never
    drift to an unrelated multi-page source block.
    """
    # RFC §7: a tier1 GROUP is ONE evidence unit occupying ONE image slot (its
    # display panel), regardless of how many pages its members span. Force a single
    # [None] entry so the spec builder emits the panel once and every page-count
    # budget (_pages_per_chunk / locator budget) counts the GROUP as 1 — never
    # len(members) or member pages (that was the N-slot design this lock replaces).
    if _chunk_visual_scope(chunk) == VISION_SCOPE_GROUP:
        return [None]
    source_chunk_payloads = source_chunk_payloads or {}
    prompt_page = _normalize_int(_chunk_page_num(chunk))
    pages: list[int | None] = []
    seen: set[int] = set()

    def add_page(page):
        page = _normalize_int(page)
        if page is None or page in seen:
            return
        seen.add(page)
        pages.append(page)

    if prompt_page is not None:
        add_page(prompt_page)

    structural_matches = _ranked_structural_block_matches(
        chunk, source_chunk_payloads, query_terms=query_terms, require_content=False,
    )
    for _, _, source_block in structural_matches:
        block_pages = _position_pages(source_block.get("positions") or [])
        if not block_pages:
            continue
        if prompt_page is not None and prompt_page not in block_pages:
            continue
        for page in block_pages:
            add_page(page)
        return pages

    ranked_payloads = _ranked_source_chunk_matches(
        chunk, source_chunk_payloads, query_terms=query_terms, require_content=False,
    )
    for _, payload in ranked_payloads:
        position_pages = _position_pages(payload.get("position_int") or [])
        if not position_pages:
            continue
        if prompt_page is not None and prompt_page not in position_pages:
            continue
        for page in position_pages:
            add_page(page)
        return pages

    if not pages and prompt_page is None:
        return [None]
    return pages


def _payload_image_id_for_page(payload: dict, page_num: int | None) -> str:
    image_ids = payload.get("display_img_id") or payload.get("img_id")
    if isinstance(image_ids, (list, tuple)):
        pages = _source_chunk_pages(payload)
        if page_num is not None and len(image_ids) == len(pages):
            for image_id, payload_page in zip(image_ids, pages):
                if _normalize_int(payload_page) == int(page_num):
                    image_id = _normalize_scalar(image_id)
                    return str(image_id) if image_id else ""
        image_id = _normalize_scalar(image_ids)
        return str(image_id) if image_id else ""
    image_id = _normalize_scalar(image_ids)
    if image_id and page_num is not None:
        pages = _source_chunk_pages(payload)
        if pages and int(page_num) != int(pages[0]):
            return ""
    return str(image_id) if image_id else ""


def _derived_vision_page_image_id(chunk: dict, page_num: int | None) -> str:
    page = _normalize_int(page_num)
    if page is None:
        return ""
    doc_id = _normalize_scalar(chunk.get("doc_id") or chunk.get("document_id"))
    kb_id = _normalize_scalar(chunk.get("kb_id"))
    if not doc_id or not kb_id:
        return ""
    page_unit_id = xxhash.xxh64(f"vision::{doc_id}::{page}".encode("utf-8", "surrogatepass")).hexdigest()
    return f"{kb_id}-{page_unit_id}"


def _page_context_image_id_for_page(
    chunk: dict,
    source_chunk_payloads: dict[str, dict],
    page_num: int | None,
    *,
    query_terms: set[str] | None = None,
    derive_page: bool = True,
) -> str:
    # RFC §7: a tier1 GROUP's only grounder image is its display panel (via the
    # exclusive emitter). Page context would add the source page's OTHER column /
    # figure. Guard here too — not only via _direct_chunk_image_id — because the
    # ranked-source-match path below could return a member image once §8 hydrates
    # source_chunk_payloads, and other callers may reach this helper.
    if _chunk_visual_scope(chunk) == VISION_SCOPE_GROUP:
        return ""
    prompt_page = _normalize_int(_chunk_page_num(chunk))
    direct_image_id = _direct_chunk_image_id(chunk)
    is_region = _chunk_visual_scope(chunk) == VISION_SCOPE_REGION
    same_page = (
        prompt_page is not None and page_num is not None and int(prompt_page) == int(page_num)
    )
    if same_page and not is_region and direct_image_id:
        return direct_image_id

    for _, payload in _ranked_source_chunk_matches(
        chunk,
        source_chunk_payloads,
        query_terms=query_terms,
        require_image=True,
    ):
        source_pages = _source_chunk_pages(payload)
        if page_num is not None and source_pages and int(page_num) not in {int(page) for page in source_pages}:
            continue
        image_id = _payload_image_id_for_page(payload, page_num)
        if not image_id:
            continue
        # For region-scope chunks, `_multimodal_source_chunk_ids(...)` falls
        # back to the chunk's own id when no separate source-chunk link is
        # set. The matched payload is then the region itself, so its img_id
        # is the cropped region — not the full page we need as page context.
        # Skip self-matches and let the derived page-unit id take over.
        if is_region and direct_image_id and image_id == direct_image_id:
            continue
        return image_id

    # `_derived_vision_page_image_id(...)` computes the stable
    # `vision::<doc_id>::<page>` id. The hash formula matches `image2id`
    # at ingestion time exactly — `_render_vision_units` renders every page
    # and `build_vision_points` stores each with the same hash. The prior
    # constraint on primary-page-only was a premature optimisation that
    # dropped valid page-context images for continuation pages.
    # invariant 205: only PDF and VISUAL documents have page images; for any other document a derived id names an
    # object that was never stored, and the chunk's own image is not a page image either.
    if not derive_page:
        return ""
    derived_image_id = _derived_vision_page_image_id(chunk, page_num)
    if derived_image_id:
        return derived_image_id
    return direct_image_id


def _prompt_page_context_image_id(
    chunk: dict,
    source_chunk_payloads: dict[str, dict],
    *,
    query_terms: set[str] | None = None,
) -> str:
    source_image_id = _source_page_image_id(chunk, source_chunk_payloads, query_terms=query_terms)
    direct_image_id = _direct_chunk_image_id(chunk)
    if _chunk_visual_scope(chunk) == VISION_SCOPE_REGION and source_image_id:
        return source_image_id
    return direct_image_id or source_image_id


async def _fetch_source_chunk_image_ids(tenant_ids: list[str], kb_ids: list[str], chunk_ids: list[str]) -> dict[str, str]:
    payloads = await _fetch_source_chunk_fields(tenant_ids, kb_ids, chunk_ids, ["img_id"])
    image_ids = {}
    for chunk_id, payload in payloads.items():
        image_id = _normalize_scalar((payload or {}).get("img_id"))
        if image_id:
            image_ids[str(chunk_id)] = str(image_id)
    return image_ids


async def _fetch_source_chunk_fields(
    tenant_ids: list[str],
    kb_ids: list[str],
    chunk_ids: list[str],
    fields: list[str],
) -> dict[str, dict]:
    unique_chunk_ids = [chunk_id for chunk_id in dict.fromkeys(chunk_ids) if chunk_id]
    if not unique_chunk_ids or not tenant_ids or not kb_ids:
        return {}

    data_store = getattr(getattr(settings, "retriever", None), "dataStore", None)
    if data_store is None:
        logging.warning("Multimodal source chunk image lookup skipped: retriever dataStore unavailable")
        return {}

    try:
        select_fields = list(dict.fromkeys((fields or []) + ["img_id"]))
        res = await thread_pool_exec(
            data_store.search,
            select_fields,
            [],
            {"id": unique_chunk_ids, "available_int": 1},
            [],
            OrderByExpr(),
            0,
            len(unique_chunk_ids),
            [index_name(tid) for tid in tenant_ids],
            kb_ids,
        )
        fetched = data_store.get_fields(res, select_fields) or {}
    except Exception as exc:
        logging.warning("Multimodal source chunk lookup failed: %s", exc)
        return {}

    return {str(chunk_id): payload or {} for chunk_id, payload in fetched.items()}


async def _hydrate_group_members(chunks: list[dict], tenant_ids: list[str], kb_ids: list[str]) -> None:
    """RFC §8: hydrate region-backed ``members[]`` onto each tier1 GROUP chunk for the
    citation card. Ordered ``{region_id, image_id, positions, content, source_chunk_id}``
    from ``artifact_group_region_ids`` — the card's per-member gold, NOT the grounder
    image stack (the grounder reads only ``display_image_id`` + ``content_with_weight``;
    ``kb_prompt`` reads only content, so ``members[]`` is inert to the LLM prompt).

    Region ids are vision point hashes, so ONE batched ``get_points_payloads`` over the
    vision collections — never a per-member ordinary ``_fetch_source_chunk_fields``
    (which searches the text index). ``get_points_payloads`` is subset-tolerant and does
    NOT filter kb/doc, so we validate ownership here.

    COMPLETE-ONLY (RFC §8): ``members[]`` is set only when EVERY region id resolves to a
    valid, ``(kb,doc)``-owned member with a crop (``img_id``). Any miss / malformed /
    cross-(kb,doc) member omits ``members[]`` entirely — the card falls back to the
    display stitch + joined OCR, never a partial ``members[]`` that looks complete
    (mirrors the 5d-2 "never a short panel" rule). A native-text GROUP (no region ids)
    gets no ``members[]`` (OCR-only card). Best-effort: any failure leaves chunks
    unchanged. Mutates ``chunks`` in place.
    """
    def _region_ids(chunk: dict) -> list[str]:
        # Fail-soft + hydratable-only: the declared region ids, or [] (→ no members[],
        # OCR-only card) when the field is malformed (not a list) OR carries any blank /
        # non-string id. Returning [] for a malformed list — rather than silently
        # filtering blanks — keeps complete-only honest: a partial list never yields a
        # partial members[] that looks complete.
        raw = chunk.get("artifact_group_region_ids")
        if not isinstance(raw, (list, tuple)) or any(not isinstance(r, str) or not r for r in raw):
            return []
        return list(raw)

    retriever = getattr(settings, "retriever", None)
    data_store = getattr(retriever, "dataStore", None)
    if retriever is None or data_store is None or not tenant_ids or not kb_ids:
        return  # guard `retriever` directly so its `_vision_collection_names` use below is provably safe
    group_chunks = [
        c for c in chunks
        if isinstance(c, dict) and _chunk_visual_scope(c) == VISION_SCOPE_GROUP and _region_ids(c)
    ]
    if not group_chunks:
        return
    all_region_ids: list[str] = []
    for c in group_chunks:
        all_region_ids.extend(_region_ids(c))
    try:
        # RC-267: the carrier reads each dataset's generation (strict); a failed read skips the hydration, logged.
        collections = await thread_pool_exec(retriever._vision_collection_names, tenant_ids, kb_ids)
        payloads = await thread_pool_exec(
            data_store.get_points_payloads, list(dict.fromkeys(all_region_ids)), collections
        )
    except Exception:
        logging.warning("group members hydrate: get_points_payloads failed", exc_info=True)
        return

    for c in group_chunks:
        region_ids = _region_ids(c)
        chunk_kb = _normalize_scalar(c.get("kb_id")) or ""
        chunk_doc = _chunk_doc_id(c)
        members: list[dict] = []
        complete = True
        for rid in region_ids:  # order follows the region-id list, not the payload map
            p = payloads.get(rid)
            img_id = _normalize_scalar((p or {}).get("img_id")) or ""
            # A valid member is resolved, (kb,doc)-owned, and carries a crop. get_points_payloads
            # does not filter kb/doc, so this is where cross-(kb,doc) points are rejected.
            if (
                not p
                or not img_id
                or (_normalize_scalar(p.get("kb_id")) or "") != chunk_kb
                or _chunk_doc_id(p) != chunk_doc
            ):
                complete = False
                break
            src = p.get(VISION_SOURCE_CHUNK_IDS_FIELD) or []
            members.append({
                "region_id": rid,
                "image_id": str(img_id),
                "positions": p.get("position_int") or [],
                "content": p.get("content_with_weight") or "",
                "source_chunk_id": str(src[0]) if isinstance(src, (list, tuple)) and src else "",
            })
        if complete and members:
            c["members"] = members
        # else: incomplete / torn -> no members[] (OCR-only card); the evidence chunk is kept


def _parse_source_blocks(payload: dict) -> list[dict]:
    raw_value = (payload or {}).get("source_blocks_json")
    if not raw_value:
        return []
    if isinstance(raw_value, str):
        try:
            raw_blocks = json.loads(raw_value)
        except Exception:
            return []
    elif isinstance(raw_value, list):
        raw_blocks = raw_value
    else:
        return []

    blocks = []
    for idx, block in enumerate(raw_blocks):
        if not isinstance(block, dict):
            continue
        text = (block.get("text") or "").strip()
        layout = _normalize_scalar(block.get("layout")) or ""
        positions = []
        for pos in block.get("positions") or []:
            if not isinstance(pos, (list, tuple)) or len(pos) < 5:
                continue
            try:
                positions.append((int(pos[0]), int(pos[1]), int(pos[2]), int(pos[3]), int(pos[4])))
            except Exception:
                continue
        if not text and not positions:
            continue
        blocks.append(
            {
                "id": str(block.get("id") or f"block-{idx}"),
                "text": text,
                "layout": str(layout),
                "positions": positions,
            }
        )
    return blocks


def _source_block_matches_prompt_chunk(prompt_chunk: dict, source_block: dict) -> bool:
    prompt_page = _chunk_page_num(prompt_chunk)
    if prompt_page is None:
        return True
    pages = {int(pos[0]) for pos in source_block.get("positions") or [] if isinstance(pos, (list, tuple)) and len(pos) >= 1}
    if not pages:
        return True
    try:
        return int(prompt_page) in pages
    except Exception:
        return True


def _ranked_structural_block_matches(
    prompt_chunk: dict,
    source_chunk_payloads: dict[str, dict],
    *,
    query_terms: set[str] | None = None,
    require_content: bool = False,
) -> list[tuple[str, dict, dict]]:
    query_terms = query_terms or set()
    matches = []
    prompt_page = _chunk_page_num(prompt_chunk)
    order = 0
    for source_chunk_id, payload in _ranked_source_chunk_matches(
        prompt_chunk,
        source_chunk_payloads,
        query_terms=query_terms,
        require_content=False,
    ):
        for block in _parse_source_blocks(payload):
            if not _source_block_matches_prompt_chunk(prompt_chunk, block):
                continue
            content = (block.get("text") or "").strip()
            if require_content and not content:
                continue
            block_pages = {int(pos[0]) for pos in block.get("positions") or [] if isinstance(pos, (list, tuple)) and len(pos) >= 1}
            exact_page_match = prompt_page is not None and int(prompt_page) in block_pages
            overlap = _weighted_query_overlap_score(content, query_terms)
            matches.append(
                (
                    source_chunk_id,
                    payload,
                    block,
                    (
                        -overlap,
                        0 if exact_page_match else 1,
                        0 if block.get("positions") else 1,
                        order,
                    ),
                )
            )
            order += 1
    matches.sort(key=lambda item: item[3])
    return [(source_chunk_id, payload, block) for source_chunk_id, payload, block, _ in matches]


def _resolved_prompt_image_ids(
    chunks: list[dict],
    max_images: int = 3,
    *,
    prefer_source_chunk_crops: bool = False,
    source_chunk_payloads: dict[str, dict] | None = None,
    query_terms: set[str] | None = None,
) -> list[str]:
    source_chunk_payloads = source_chunk_payloads or {}
    image_ids = []
    seen = set()

    if prefer_source_chunk_crops:
        page_image_ids = []
        crop_image_ids = []

        for chunk in chunks:
            page_image_id = _prompt_page_context_image_id(
                chunk,
                source_chunk_payloads,
                query_terms=query_terms,
            )
            if page_image_id:
                if page_image_id not in seen:
                    seen.add(page_image_id)
                    page_image_ids.append(page_image_id)

        for chunk in chunks:
            local_image_id = _direct_chunk_image_id(chunk)
            local_is_region = _chunk_visual_scope(chunk) == VISION_SCOPE_REGION
            structural_crop_added = False
            for _, payload, block in _ranked_structural_block_matches(
                chunk,
                source_chunk_payloads,
                query_terms=query_terms,
                require_content=False,
            ):
                prompt_page = _chunk_page_num(chunk)
                bbox = _source_chunk_crop_bbox(
                    {"position_int": block.get("positions") or []},
                    prompt_page,
                    excerpt=block.get("text") or "",
                )
                if not bbox:
                    continue
                payload_image_id = _normalize_scalar(payload.get("img_id"))
                crop_image_id = local_image_id if local_is_region and local_image_id else payload_image_id
                if crop_image_id and str(crop_image_id) not in seen:
                    crop_image_id = str(crop_image_id)
                    seen.add(crop_image_id)
                    crop_image_ids.append(crop_image_id)
                elif local_image_id and local_image_id not in seen:
                    seen.add(local_image_id)
                    crop_image_ids.append(local_image_id)
                structural_crop_added = True
                break

            if structural_crop_added:
                continue

            for _, payload in _ranked_source_chunk_matches(
                chunk,
                source_chunk_payloads,
                query_terms=query_terms,
                require_image=True,
            ):
                image_id = local_image_id if local_is_region and local_image_id else _normalize_scalar(payload.get("img_id"))
                if image_id:
                    image_id = str(image_id)
                    if image_id not in seen:
                        seen.add(image_id)
                        crop_image_ids.append(image_id)
                    break

        return (page_image_ids + crop_image_ids)[:max_images]

    seen.clear()
    for chunk in chunks:
        candidates = []
        for raw_image_id in (chunk.get("image_id"), chunk.get("expansion_image_id")):
            image_id = _normalize_scalar(raw_image_id)
            if image_id:
                candidates.append(str(image_id))

        for image_id in candidates:
            if image_id in seen:
                continue
            seen.add(image_id)
            image_ids.append(image_id)
            if not prefer_source_chunk_crops or len(candidates) <= 1:
                break
            if len(image_ids) >= max_images:
                break

        if len(image_ids) >= max_images:
            break
    return image_ids


def _page_clause_member(chunk: dict, page_image_doc_ids: set[str] | None) -> bool:
    """Invariant 231 (RFC G1, U-P): a prose chunk whose document has stored page images (invariant 205; an unknown set
    never qualifies) is image-eligible through its page. The one predicate the spec builder and the invariant 196
    count share."""
    return (
        isinstance(chunk, dict)
        and page_image_doc_ids is not None
        and _chunk_visual_scope(chunk) != VISION_SCOPE_GROUP
        and bool(_chunk_doc_id(chunk))
        and _chunk_doc_id(chunk) in page_image_doc_ids
        and bool(_derived_vision_page_image_id(chunk, _chunk_page_num(chunk)))
    )


def _build_prompt_image_specs(
    chunks: list[dict],
    max_images: int | None = 3,
    *,
    prefer_source_chunk_crops: bool = False,
    source_chunk_payloads: dict[str, dict] | None = None,
    query_terms: set[str] | None = None,
    include_chunk_indices: bool = False,
    page_image_doc_ids: set[str] | None = None,
    page_frames: dict[str, dict] | None = None,
    units: list | None = None,
    page_clause: bool = False,
) -> list[dict]:
    """Build image specs for the grounder, preserving per-chunk fairness.

    `max_images=None` enumerates every spec (invariant 231, G11: metadata only; admission and fragmentation decide
    what is sent). `units` (`EvidenceUnit`s over `chunks`) tags every spec with its `unit_id` and `members` (the chunk
    indices whose image it shows), keys the dedupe by unit (G12: an image shared by two members of one unit is one
    spec with both members; shared by two units, one spec per unit) and orders the stack unit by unit in rank order,
    members in flow order, page before crop (RFC §5). `page_clause` (U-P) makes a prose member of a document with
    stored page images send its pages (`_page_clause_member`); off, the eligible set is B's (U-T).

    `page_image_doc_ids` names the documents that have page images (`_page_image_doc_ids`); None means unknown and
    keeps the derived page-context fallback for every document (invariant 205).

    `page_frames` maps a stored page image id to its `vision_frame` (`_fetch_page_frames`). A positional crop is cut
    only from a page image with a frame, its box mapped into that image's pixels (invariant 208); a page without
    one is sent whole.

    Each chunk is one evidence unit. When the budget is tight, every chunk
    gets its primary page+crop before any chunk gets a second page. When the
    budget is generous, multi-page evidence expands to all its pages.

    For region-scope chunks (figure crops), the crop spec uses the chunk's
    pre-cropped stored image_id when available. The full source-page image is
    still emitted as the page-context spec, but the crop the UI displays
    points at the actual figure crop, not at a bbox over the page.
    """
    source_chunk_payloads = source_chunk_payloads or {}
    unit_of: dict[int, object] = {}
    member_rank: dict[int, tuple[int, int]] = {}
    for unit_rank, unit in enumerate(units or ()):
        for flow, index in enumerate(unit.indices):
            unit_of[index] = unit
            member_rank[index] = (unit_rank, flow)
    if units is not None:
        include_chunk_indices = True
    page_clause_indices = {
        idx for idx, chunk in enumerate(chunks)
        if page_clause and not _has_image_eligible_evidence(chunk, source_chunk_payloads)
        and _page_clause_member(chunk, page_image_doc_ids)
    }
    # Bounded only when a bound is given; the unit path is cut after its unit-major sort.
    limit = float("inf") if (max_images is None or units is not None) else max_images

    # Filter text-only chunks (Fix B leak fix, 2026-05-21). Chunks with no
    # image_id of their own AND no source-payload image link route through
    # the `[Text K | text-only]` locator branch — they are NOT image
    # evidence and must not get image_specs. Without this filter, mixed
    # text-only + vision KBs produce phantom image_ids via the
    # `_derived_vision_page_image_id` hash fallback, which then fail to
    # load from MinIO and starve the grounder of real images.
    indexed_chunks = [
        (idx, chunk)
        for idx, chunk in enumerate(chunks)
        if _has_image_eligible_evidence(chunk, source_chunk_payloads) or idx in page_clause_indices
    ]
    chunks = [chunk for _, chunk in indexed_chunks]

    specs = []
    seen = set()

    def spec_key(spec: dict) -> tuple:
        unit = unit_of.get(_normalize_int(spec.get("chunk_index")))
        return (
            spec.get("kind"),
            spec.get("image_id"),
            _normalize_int(spec.get("page_num")),
            tuple(spec.get("bbox") or ()),
            # artifact_group_id (RFC §7): a constant "" for non-GROUP specs, so it
            # never changes their dedupe; for GROUP panels it keeps two distinct
            # GROUPs as two specs even if a panel image_id ever collided.
            spec.get("artifact_group_id") or "",
            # Invariant 231 (G12): "" without units, so the dedupe without units is today's.
            unit.id if unit is not None else "",
        )

    # Invariant 231 (RFC §5): for each spec, the page round in which each of its members reached it, so a page merged
    # by G12 sorts under the earliest member in flow order, at that member's own page position.
    placed: dict[int, dict[int | None, int]] = {}
    page_round = [0]

    def add_spec(spec: dict) -> bool:
        if not spec or len(specs) >= limit:
            return False
        key = spec_key(spec)
        if key in seen:
            if spec.get("grounded"):
                # Invariant 207: the kept twin of a grounded crop is the grounded box too, so it is never glued.
                for kept in specs:
                    if spec_key(kept) == key:
                        kept["grounded"] = True
            if "members" in spec:
                # Invariant 231 (G12): one spec per unit, with the union of the members that reached it.
                for kept in specs:
                    if spec_key(kept) == key:
                        kept["members"] = sorted(set(kept["members"]) | set(spec["members"]))
                        placed[id(kept)].setdefault(_normalize_int(spec.get("chunk_index")), page_round[0])
            return False
        seen.add(key)
        specs.append(spec)
        placed[id(spec)] = {_normalize_int(spec.get("chunk_index")): page_round[0]}
        return True

    def build_specs_for_page(
        chunk: dict,
        page_num: int | None,
    ) -> tuple[dict | None, dict | None]:
        local_image_id = _direct_chunk_image_id(chunk)
        prompt_page = _chunk_page_num(chunk)
        is_region = _chunk_visual_scope(chunk) == VISION_SCOPE_REGION
        same_page_as_prompt = (
            _normalize_int(page_num) == _normalize_int(prompt_page)
            if prompt_page is not None and page_num is not None
            else page_num is None and prompt_page is None
        )

        if not prefer_source_chunk_crops:
            page_image_id = _prompt_page_context_image_id(
                chunk, source_chunk_payloads, query_terms=query_terms,
            )
            if not page_image_id:
                return None, None
            return ({"kind": "page", "image_id": page_image_id, "page_num": prompt_page}, None)

        has_page_images = page_image_doc_ids is None or _chunk_doc_id(chunk) in page_image_doc_ids
        page_image_id = _page_context_image_id_for_page(
            chunk, source_chunk_payloads, page_num, query_terms=query_terms, derive_page=has_page_images,
        )
        if not page_image_id:
            # invariant 205: a region of a document without page images (an EPUB figure) is its own image, once.
            if not has_page_images and is_region and same_page_as_prompt and local_image_id:
                return None, {"kind": "stored", "image_id": local_image_id, "page_num": page_num}
            return None, None
        page_spec = {"kind": "page", "image_id": page_image_id, "page_num": page_num}
        # Invariant 208: positional boxes are mapped into this exact image's pixels, or there are none.
        frame = frame_for_image((page_frames or {}).get(page_image_id), page_image_id)

        def framed_crop(box: tuple[int, int, int, int]) -> dict:
            return {"kind": "page-crop", "image_id": page_image_id, "page_num": page_num, "bbox": box,
                    "frame_image_id": page_image_id}

        # For region-scope chunks on their primary page, prefer the stored
        # pre-cropped image. The UI resolves spec.image_id to display the
        # actual figure crop; bbox-over-page would resolve to the full page.
        if is_region and same_page_as_prompt and local_image_id and local_image_id != page_image_id:
            if _is_unmarked_structural_crop(chunk):
                # Invariant 208: a structural crop cut before the fix shows the wrong part of the page; the page
                # goes instead, through the page-only emit.
                return page_spec, None
            stored = {"kind": "stored", "image_id": local_image_id, "page_num": page_num}
            stored_bbox = _framed_crop_bbox(chunk, page_num, frame)
            if stored_bbox:
                # Where the stored crop sits on the page image (the glue's input), in that image's pixels.
                stored["bbox"] = stored_bbox
                stored["frame_image_id"] = page_image_id
            # After-parse repair may have unioned a stub header into the
            # table's source_blocks. Prefer that larger structural crop over
            # the stored sliver so already-indexed docs don't need a re-embed.
            structural_bbox = None
            for _, _, source_block in _ranked_structural_block_matches(
                chunk, source_chunk_payloads, query_terms=query_terms, require_content=False,
            ):
                block_pages = _position_pages(source_block.get("positions") or [])
                if page_num is not None and block_pages and int(page_num) not in block_pages:
                    continue
                candidate = _framed_crop_bbox(
                    {"position_int": source_block.get("positions") or []},
                    page_num,
                    frame,
                    excerpt=source_block.get("text") or "",
                )
                if candidate:
                    structural_bbox = candidate
                    break
            if (
                structural_bbox
                and stored_bbox
                and _bbox_area(structural_bbox) > _bbox_area(stored_bbox) * 1.15
            ):
                return page_spec, framed_crop(structural_bbox)
            return page_spec, stored

        # Invariant 207: a grounded page shows the model the patch-grounded box, ahead of any source-text crop.
        # The box binds to the image it was measured on, so a continuation page never takes it.
        grounded_bbox = _grounded_page_crop_bbox(chunk, page_image_id)
        if grounded_bbox:
            return page_spec, {
                "kind": "page-crop",
                "image_id": page_image_id,
                "page_num": page_num,
                "bbox": grounded_bbox,
                "grounded": True,
            }

        ranked_payloads = _ranked_source_chunk_matches(
            chunk, source_chunk_payloads, query_terms=query_terms, require_content=False,
        )
        structural_matches = _ranked_structural_block_matches(
            chunk, source_chunk_payloads, query_terms=query_terms, require_content=False,
        )

        crop_spec: dict | None = None
        for _, _, source_block in structural_matches:
            block_pages = _position_pages(source_block.get("positions") or [])
            if page_num is not None and block_pages and int(page_num) not in block_pages:
                continue
            bbox = _framed_crop_bbox(
                {"position_int": source_block.get("positions") or []},
                page_num,
                frame,
                excerpt=source_block.get("text") or "",
            )
            if bbox:
                crop_spec = framed_crop(bbox)
                break

        if crop_spec is None:
            for _, payload in ranked_payloads:
                source_pages = _source_chunk_pages(payload)
                if page_num is not None and source_pages and int(page_num) not in {int(page) for page in source_pages}:
                    continue
                excerpt = _best_locator_excerpt(payload.get("content_with_weight") or "", query_terms, max_chars=900)
                bbox = _framed_crop_bbox(payload, page_num, frame, excerpt=excerpt)
                if bbox:
                    crop_spec = framed_crop(bbox)
                    break

                crop_image_id = _payload_image_id_for_page(payload, page_num)
                if local_image_id and local_image_id != page_image_id and same_page_as_prompt:
                    crop_image_id = local_image_id
                if crop_image_id:
                    crop_image_id = str(crop_image_id)
                    if crop_image_id == page_image_id:
                        continue
                    crop_spec = {"kind": "stored", "image_id": crop_image_id, "page_num": page_num}
                    break

        return page_spec, crop_spec

    def with_chunk_index(spec: dict | None, chunk_index: int, chunk: dict | None = None) -> dict | None:
        if spec is None or not include_chunk_indices:
            return spec
        spec = dict(spec)
        spec["chunk_index"] = chunk_index
        # R4 (2026-07-03): document attribution travels with the spec so the
        # grounding-region budget can guarantee cross-document representation.
        if chunk is not None:
            doc_id = _chunk_doc_id(chunk)
            if doc_id:
                spec["doc_id"] = doc_id
        unit = unit_of.get(chunk_index)
        if unit is not None:
            spec["unit_id"] = unit.id
            spec["members"] = [chunk_index]
        return spec

    def emit_page(chunk_index: int, chunk: dict, page_num: int | None) -> bool:
        if chunk_index in page_clause_indices:
            # U-P: a prose member sends its stored page only; it owns no crop.
            page_image_id = _derived_vision_page_image_id(chunk, page_num)
            page_spec = {"kind": "page", "image_id": page_image_id, "page_num": page_num} if page_image_id else None
            return add_spec(with_chunk_index(page_spec, chunk_index, chunk)) if page_spec else False
        page_spec, crop_spec = build_specs_for_page(chunk, page_num)
        page_spec = with_chunk_index(page_spec, chunk_index, chunk)
        crop_spec = with_chunk_index(crop_spec, chunk_index, chunk)
        if page_spec is None and crop_spec is None:
            return False
        added_any = False
        if crop_spec is not None and crop_spec.get("grounded"):
            # Invariant 207: the grounded box is a hint and the page is the evidence, so the page goes first.
            if page_spec is not None and add_spec(page_spec):
                added_any = True
            if add_spec(crop_spec):
                added_any = True
        elif crop_spec is not None:
            # Reserve the last slot for the crop when budget is tight.
            if len(specs) + 1 < limit and page_spec is not None:
                if add_spec(page_spec):
                    added_any = True
            if add_spec(crop_spec):
                added_any = True
        elif page_spec is not None:
            if add_spec(page_spec):
                added_any = True
        return added_any

    def emit_group_panel(chunk_index: int, chunk: dict) -> bool:
        # RFC §7 exclusive emitter: a tier1 GROUP contributes EXACTLY ONE spec — its
        # display panel (kind=stored, the ranked display_image_id) — never a page
        # spec, never a bbox/crop, never member crops. chunk_index / doc_id /
        # artifact_group_id are stamped UNCONDITIONALLY (not via with_chunk_index,
        # which no-ops unless include_chunk_indices and never writes artifact_group_id).
        image_id = _group_panel_image_id(chunk)  # shared emittable predicate (gid + panel)
        if not image_id:
            return False  # a malformed GROUP or an empty panel is OCR-only, never a page spec
        gid = _normalize_scalar(chunk.get("artifact_group_id")) or ""
        spec = {
            "kind": "stored",
            "image_id": str(image_id),
            "chunk_index": chunk_index,
            "artifact_group_id": str(gid),
            "vision_scope": VISION_SCOPE_GROUP,  # glue rejects a GROUP panel by scope OR gid
        }
        doc_id = _chunk_doc_id(chunk)
        if doc_id:
            spec["doc_id"] = doc_id
        unit = unit_of.get(chunk_index)
        if unit is not None:
            spec["unit_id"] = unit.id
            spec["members"] = [chunk_index]
        return add_spec(spec)

    if not chunks:
        return specs

    pages_per_chunk = [
        _visual_pages_for_chunk(chunk, source_chunk_payloads, query_terms=query_terms)
        for chunk in chunks
    ]
    max_pages = max((len(p) for p in pages_per_chunk), default=0)

    for page_idx in range(max_pages):
        progressed = False
        page_round[0] = page_idx
        for (chunk_index, chunk), pages in zip(indexed_chunks, pages_per_chunk):
            if page_idx >= len(pages):
                continue
            if len(specs) >= limit:
                break
            # RFC §7: a GROUP emits its one panel via the exclusive emitter, in ranked
            # order inside this fairness round (its pages == [None], so only page_idx 0),
            # NEVER emit_page (which always adds a page spec = the source page's other
            # column/figure). A pre-pass would let 12 GROUPs shut out a higher-ranked
            # figure; here a GROUP competes for a slot like any other unit.
            if _chunk_visual_scope(chunk) == VISION_SCOPE_GROUP:
                if page_idx == 0 and emit_group_panel(chunk_index, chunk):
                    progressed = True
                continue
            if emit_page(chunk_index, chunk, pages[page_idx]):
                progressed = True
        # A round of G12 merges only adds nothing yet is not the end of the pages; the bounded path keeps today's stop.
        if (not progressed and limit != float("inf")) or len(specs) >= limit:
            break

    if units is not None:
        # RFC §5: unit by unit in rank order, members in flow order, each member's pages in order: a spec sorts under
        # its earliest member in flow order (a page merged by G12 included), at that member's page round, then
        # emission order (page before crop). Specs of chunks outside every unit keep their place after the units.
        order = {id(spec): k for k, spec in enumerate(specs)}

        def unit_order(spec: dict) -> tuple:
            marks = [(member_rank[m], rnd) for m, rnd in placed.get(id(spec), {}).items() if m in member_rank]
            if not marks:
                return (len(member_rank), 0, 0, order[id(spec)])
            (unit_rank, flow), rnd = min(marks)
            return (unit_rank, flow, rnd, order[id(spec)])

        specs.sort(key=unit_order)
    return specs[:max_images]


def _multimodal_supporting_text(
    chunks: list[dict],
    max_chars: int | None = None,
    max_tokens: int | None = None,
    *,
    query_terms: set[str] | None = None,
) -> str:
    blocks = []
    per_block_chars = max(1, max_chars // max(1, len(chunks))) if max_chars is not None else None
    per_block_tokens = max(1, max_tokens // max(1, len(chunks))) if max_tokens is not None else None
    for chunk in chunks:
        content = (chunk.get("content_with_weight") or chunk.get("content") or "").strip()
        if not content:
            continue
        excerpt = _best_locator_excerpt(content, query_terms, max_chars=per_block_chars)
        content = excerpt or re.sub(r"\s+", " ", content).strip()
        content = _trim_text_to_token_limit(content, per_block_tokens)
        if not content:
            continue
        page_num = _chunk_page_num(chunk)
        scope = _chunk_visual_scope(chunk) or "page"
        header = f"[Page {page_num} | scope={scope}]" if page_num is not None else f"[Scope={scope}]"
        block = f"{header}\n{content}"
        candidate = "\n\n------\n\n".join([*blocks, block])
        if max_chars is not None and len(candidate) > max_chars:
            remaining_chars = max_chars - len("\n\n------\n\n".join(blocks))
            if blocks:
                remaining_chars -= len("\n\n------\n\n")
            if remaining_chars > 0:
                trimmed = block[:remaining_chars].rstrip()
                if trimmed:
                    blocks.append(trimmed)
            break
        if max_tokens is not None and num_tokens_from_string(candidate) > max_tokens:
            prefix = "\n\n------\n\n".join(blocks)
            remaining_tokens = max_tokens - (num_tokens_from_string(prefix) if prefix else 0)
            if blocks:
                remaining_tokens -= num_tokens_from_string("\n\n------\n\n")
            trimmed = _trim_text_to_token_limit(block, remaining_tokens)
            if trimmed:
                blocks.append(trimmed)
            break
        blocks.append(block)
    return "\n\n------\n\n".join(blocks)


def _source_chunk_pages(payload: dict) -> list[int]:
    value = payload.get("page_num_int")
    if isinstance(value, list):
        pages = []
        for item in value:
            try:
                if item is not None:
                    pages.append(int(item))
            except Exception:
                continue
        if pages:
            return pages
    page_num = _normalize_scalar(value)
    if page_num is not None:
        try:
            return [int(page_num)]
        except Exception:
            return []
    positions = payload.get("position_int") or []
    if isinstance(positions, list) and positions:
        pages = []
        for pos in positions:
            if isinstance(pos, (list, tuple)) and pos:
                try:
                    pages.append(int(pos[0]))
                except Exception:
                    continue
        if pages:
            return pages
    return []


def _source_chunk_page_num(payload: dict):
    pages = _source_chunk_pages(payload)
    if pages:
        return pages[0]
    return None


def _source_chunk_positions_for_page(payload: dict, page_num) -> list[tuple[int, int, int, int, int]]:
    positions = payload.get("position_int") or []
    normalized = []
    for pos in positions:
        if not isinstance(pos, (list, tuple)) or len(pos) < 5:
            continue
        try:
            current_page = int(pos[0])
            if page_num is not None and current_page != int(page_num):
                continue
            left = int(pos[1])
            right = int(pos[2])
            top = int(pos[3])
            bottom = int(pos[4])
        except Exception:
            continue
        if right <= left or bottom <= top:
            continue
        normalized.append((current_page, left, right, top, bottom))
    # Invariant 208: positions only. A ``grounded_bbox`` is in stored-image pixels, not points; invariant 207's
    # grounded crop is its one consumer.
    return normalized


def _source_chunk_relevant_positions(
    payload: dict,
    page_num,
    *,
    excerpt: str = "",
) -> list[tuple[int, int, int, int, int]]:
    page_positions = _source_chunk_positions_for_page(payload or {}, page_num)
    if not page_positions or not excerpt:
        return page_positions

    all_positions = _source_chunk_positions_for_page(payload or {}, None)
    if len(all_positions) <= len(page_positions):
        return page_positions

    full_text = re.sub(r"\s+", " ", (payload.get("content_with_weight") or "")).strip().lower()
    excerpt_text = re.sub(r"\s+", " ", excerpt).strip().lower()
    if not full_text or not excerpt_text:
        return page_positions

    probe = excerpt_text[: min(len(excerpt_text), 180)]
    start = full_text.find(probe)
    if start < 0:
        return page_positions

    total_chars = max(1, len(full_text))
    start_ratio = start / total_chars
    end_ratio = min(1.0, (start + len(excerpt_text)) / total_chars)
    start_idx = max(0, min(len(all_positions) - 1, int(start_ratio * len(all_positions))))
    end_idx = max(start_idx + 1, min(len(all_positions), int(end_ratio * len(all_positions)) + 1))
    relevant = all_positions[max(0, start_idx - 1): min(len(all_positions), end_idx + 1)]
    filtered = [pos for pos in relevant if page_num is None or pos[0] == int(page_num)]
    return filtered or page_positions


def _is_unmarked_structural_crop(chunk: dict) -> bool:
    """Invariant 208: a structural child (region id ``chunk::block::page``) whose crop predates the fix.

    Those crops were cut at half scale and show the wrong part of the page (RC-28 design §16.1). A parser-made
    region crop has a plain region id and its own correct image, so the id shape, not the marker alone, decides.
    """
    parts = str(chunk.get(VISION_REGION_CHUNK_ID_FIELD) or "").rsplit("::", 2)
    return len(parts) == 3 and all(parts) and parts[2].isdigit() and not chunk.get(VISION_CROP_VERSION_FIELD)


def _grounded_page_crop_bbox(chunk: dict, page_image_id: str) -> tuple[int, int, int, int] | None:
    """Invariant 207: a page candidate's patch-grounded box, only for the image it was measured on.

    The box is in pixels of the stored page image grounding scored (``grounded_image_id``); any other
    image, including a display image, has another frame.
    """
    if not page_image_id or str(chunk.get("grounded_image_id") or "") != str(page_image_id):
        return None
    raw = chunk.get("grounded_bbox")
    if not isinstance(raw, (list, tuple)) or len(raw) != 4:
        return None
    try:
        box = tuple(int(value) for value in raw)
    except (TypeError, ValueError):
        return None
    if box[2] <= box[0] or box[3] <= box[1]:
        return None
    return box


def _source_chunk_crop_bbox(
    payload: dict,
    page_num,
    *,
    excerpt: str = "",
    page_size: tuple[int, int] | None = None,
    margin: int = 24,
) -> tuple[int, int, int, int] | None:
    """The box of a payload's positions on ``page_num``, in the positions' own frame (PDF points)."""
    positions = _source_chunk_relevant_positions(payload or {}, page_num, excerpt=excerpt)
    if not positions:
        return None
    left = min(pos[1] for pos in positions)
    right = max(pos[2] for pos in positions)
    top = min(pos[3] for pos in positions)
    bottom = max(pos[4] for pos in positions)
    left -= margin
    top -= margin
    right += margin
    bottom += margin
    if page_size:
        width, height = page_size
        left = max(0, min(left, width))
        right = max(0, min(right, width))
        top = max(0, min(top, height))
        bottom = max(0, min(bottom, height))
    if right <= left or bottom <= top:
        return None
    return int(left), int(top), int(right), int(bottom)


_CROP_MARGIN_PX = 24


def _framed_crop_bbox(payload: dict, page_num, frame: dict | None, *, excerpt: str = "") -> tuple[int, int, int, int] | None:
    """Invariant 208: a payload's positions as a crop box in pixels of the page image ``frame`` was recorded for.

    The bare point box is mapped, then the margin is added in stored pixels within the page content. No frame,
    no box: a point box cut from a stored page image lands on the wrong part of it (RC-28 design §16).
    """
    if frame is None:
        return None
    box = _source_chunk_crop_bbox(payload, page_num, excerpt=excerpt, margin=0)
    if box is None:
        return None
    mapped = points_to_stored_pixels(box, frame)
    if mapped is None:
        return None
    return expand_within_content(mapped, _CROP_MARGIN_PX, frame)


_GLUE_MAX_GAP_PX = 32
_GLUE_MIN_OVERLAP = 0.25
_GLUE_HEADER_MAX_SHORT_SIDE = 120


def _bbox_interval_gap(a0: int, a1: int, b0: int, b1: int) -> int:
    lo_a, hi_a = (a0, a1) if a0 <= a1 else (a1, a0)
    lo_b, hi_b = (b0, b1) if b0 <= b1 else (b1, b0)
    if hi_a < lo_b:
        return lo_b - hi_a
    if hi_b < lo_a:
        return lo_a - hi_b
    return 0


def _bbox_overlap_ratio(a0: int, a1: int, b0: int, b1: int) -> float:
    lo_a, hi_a = (a0, a1) if a0 <= a1 else (a1, a0)
    lo_b, hi_b = (b0, b1) if b0 <= b1 else (b1, b0)
    inter = max(0, min(hi_a, hi_b) - max(lo_a, lo_b))
    denom = min(hi_a - lo_a, hi_b - lo_b)
    if denom <= 0:
        return 0.0
    return inter / denom


def _bboxes_are_adjacent_table_fragments(
    a: tuple[int, int, int, int],
    b: tuple[int, int, int, int],
) -> bool:
    """True when two same-page crops look like a stub header + table body."""
    ax0, ay0, ax1, ay1 = a
    bx0, by0, bx1, by1 = b
    y_gap = _bbox_interval_gap(ay0, ay1, by0, by1)
    x_gap = _bbox_interval_gap(ax0, ax1, bx0, bx1)
    x_ov = _bbox_overlap_ratio(ax0, ax1, bx0, bx1)
    y_ov = _bbox_overlap_ratio(ay0, ay1, by0, by1)
    a_h, a_w = abs(ay1 - ay0), abs(ax1 - ax0)
    b_h, b_w = abs(by1 - by0), abs(bx1 - bx0)
    taller_h, shorter_h = max(a_h, b_h), min(a_h, b_h)
    taller_w, shorter_w = max(a_w, b_w), min(a_w, b_w)
    # A stub header is a sliver next to a much larger sibling. Two already-
    # complete 1–2 row tables are both short; do not glue those.
    sliver = (
        shorter_h <= _GLUE_HEADER_MAX_SHORT_SIDE and taller_h >= shorter_h * 2.5
    ) or (
        shorter_w <= _GLUE_HEADER_MAX_SHORT_SIDE and taller_w >= shorter_w * 2.5
    )
    if not sliver:
        return False
    stacked = y_gap <= _GLUE_MAX_GAP_PX and x_ov >= _GLUE_MIN_OVERLAP
    side_by_side = x_gap <= _GLUE_MAX_GAP_PX and y_ov >= _GLUE_MIN_OVERLAP
    return stacked or side_by_side


def _union_pixel_bbox(
    a: tuple[int, int, int, int],
    b: tuple[int, int, int, int],
) -> tuple[int, int, int, int]:
    return (
        min(a[0], b[0]),
        min(a[1], b[1]),
        max(a[2], b[2]),
        max(a[3], b[3]),
    )


def _bbox_area(box: tuple[int, int, int, int]) -> int:
    return max(0, box[2] - box[0]) * max(0, box[3] - box[1])


def _spec_crop_bbox(spec: dict) -> tuple[int, int, int, int] | None:
    raw = spec.get("bbox") if isinstance(spec, dict) else None
    if not (isinstance(raw, (list, tuple)) and len(raw) >= 4):
        return None
    try:
        box = (int(raw[0]), int(raw[1]), int(raw[2]), int(raw[3]))
    except (TypeError, ValueError):
        return None
    if box[2] <= box[0] or box[3] <= box[1]:
        return None
    return box


def _glue_adjacent_region_crop_specs(
    specs: list[dict],
    source_chunk_payloads: dict[str, dict] | None = None,
) -> list[dict]:
    """Union a stub header crop with the table body it belongs to.

    Index-time Docling should already emit one table region. This is the
    already-indexed safety net: when two selected crops on the same page
    sit immediately above/beside each other and one is a short header
    sliver, send one page-crop of the union instead of two broken figures.
    """
    del source_chunk_payloads
    if len(specs) < 2:
        return specs
    crops: list[tuple[int, dict, tuple[int, int, int, int]]] = []
    for idx, spec in enumerate(specs):
        if not isinstance(spec, dict):
            continue
        if spec.get("kind") not in {"stored", "page-crop"}:
            continue
        # RFC §7: never glue a tier1 GROUP panel to an adjacent crop — the union
        # would be a rectangle over two artifacts. Reject by scope OR gid (scope is
        # the robust signal if a gid is ever missing). The panel carries no bbox
        # anyway, but this is the explicit lock.
        if spec.get("vision_scope") == VISION_SCOPE_GROUP or (spec.get("artifact_group_id") or ""):
            continue
        # Invariant 207: a grounded box is a hint at the asked cells, not a table fragment.
        if spec.get("grounded"):
            continue
        # Invariant 208: only boxes mapped into one page image are comparable, and the union is cut from it.
        bbox = _spec_crop_bbox(spec)
        if bbox and spec.get("frame_image_id"):
            crops.append((idx, spec, bbox))
    if len(crops) < 2:
        return specs

    absorbed: set[int] = set()
    glued = [dict(spec) if isinstance(spec, dict) else spec for spec in specs]
    for i, (idx_a, spec_a, box_a) in enumerate(crops):
        if idx_a in absorbed:
            continue
        for idx_b, spec_b, box_b in crops[i + 1 :]:
            if idx_b in absorbed:
                continue
            page_image_id = spec_a["frame_image_id"]
            if spec_b["frame_image_id"] != page_image_id:
                continue
            # Invariant 231 (G13): glue only within one unit; a union across units would merge two units' images.
            if spec_a.get("unit_id") != spec_b.get("unit_id"):
                continue
            if not _bboxes_are_adjacent_table_fragments(box_a, box_b):
                continue
            union = _union_pixel_bbox(box_a, box_b)
            keep_idx, drop_idx = (idx_a, idx_b) if (box_a[3] - box_a[1]) >= (box_b[3] - box_b[1]) else (idx_b, idx_a)
            keep = dict(glued[keep_idx])
            keep["kind"] = "page-crop"
            keep["image_id"] = page_image_id
            keep["bbox"] = union
            if "members" in keep:
                keep["members"] = sorted(set(spec_a.get("members") or ()) | set(spec_b.get("members") or ()))
            glued[keep_idx] = keep
            absorbed.add(drop_idx)
            logging.info(
                "Glued adjacent table-region crops page=%s chunks=%s+%s into one bbox",
                spec_a.get("page_num"),
                spec_a.get("chunk_index"),
                spec_b.get("chunk_index"),
            )
            box_a = union
            spec_a = keep
            idx_a = keep_idx
    return [spec for idx, spec in enumerate(glued) if idx not in absorbed]


def _crop_image_by_bbox(image: Image.Image, bbox: tuple[int, int, int, int]) -> Image.Image | None:
    if image is None or not bbox:
        return None
    left, top, right, bottom = bbox
    width, height = image.size
    left = max(0, min(int(left), width))
    right = max(0, min(int(right), width))
    top = max(0, min(int(top), height))
    bottom = max(0, min(int(bottom), height))
    if right <= left or bottom <= top:
        return None
    return image.crop((left, top, right, bottom))


def _source_chunk_matches_prompt_chunk(prompt_chunk: dict, source_chunk_payload: dict) -> bool:
    prompt_page = _chunk_page_num(prompt_chunk)
    source_pages = _source_chunk_pages(source_chunk_payload or {})
    if prompt_page is None or not source_pages:
        return True
    try:
        return int(prompt_page) in {int(page) for page in source_pages}
    except Exception:
        return True


def _multimodal_locator_text_from_source_chunks(
    chunks: list[dict],
    source_chunk_payloads: dict[str, dict],
    *,
    query_terms: set[str] | None = None,
    max_matches_per_chunk: int = 1,
    max_chars: int | None = None,
    max_tokens: int | None = None,
    cite_by_chunk_index: bool = False,
    chunk_blocks: dict[int, list[str]] | None = None,
) -> str:
    """Build the image-attached locator section.

    Default headers are ``[Page M | locator]``, which the grounder grounds
    against. When ``cite_by_chunk_index`` is set, each block is headed
    ``ID: <index of the chunk in ``chunks``>`` instead, so the condensed
    retrieved-text fallback can feed it to the answer model as ``[ID:N]``-citeable
    knowledge (page numbers repeat across chunks and would be ambiguous; the chunk
    index is unique). See ``_text_only_locator_blocks`` for the text-only half.

    When ``chunk_blocks`` is given, it receives each emitted block under the index
    of the chunk that produced it, in emission order, so a grounding batch can be
    handed exactly its own chunks' excerpts from this one build. The returned
    string is unchanged: it is the blocks of every chunk joined in order.
    """
    if not source_chunk_payloads:
        return ""

    blocks = []
    block_chunks: list[int] = []
    seen_locator_keys = set()
    per_block_chars = max(1, max_chars // max(1, len(chunks))) if max_chars is not None else None
    per_block_tokens = max(1, max_tokens // max(1, len(chunks))) if max_tokens is not None else None

    def add_block(block: str, chunk_index: int) -> bool:
        candidate = "\n\n------\n\n".join([*blocks, block])
        if max_chars is not None and len(candidate) > max_chars:
            prefix = "\n\n------\n\n".join(blocks)
            remaining_chars = max_chars - len(prefix)
            if blocks:
                remaining_chars -= len("\n\n------\n\n")
            if remaining_chars > 0:
                trimmed = block[:remaining_chars].rstrip()
                if trimmed:
                    blocks.append(trimmed)
                    block_chunks.append(chunk_index)
            return False
        if max_tokens is not None and num_tokens_from_string(candidate) > max_tokens:
            prefix = "\n\n------\n\n".join(blocks)
            remaining_tokens = max_tokens - (num_tokens_from_string(prefix) if prefix else 0)
            if blocks:
                remaining_tokens -= num_tokens_from_string("\n\n------\n\n")
            trimmed = _trim_text_to_token_limit(block, remaining_tokens)
            if trimmed:
                blocks.append(trimmed)
                block_chunks.append(chunk_index)
            return False
        blocks.append(block)
        block_chunks.append(chunk_index)
        return True

    def finish() -> str:
        if chunk_blocks is not None:
            for owner, block in zip(block_chunks, blocks):
                chunk_blocks.setdefault(owner, []).append(block)
        return "\n\n------\n\n".join(blocks)

    for chunk_index, chunk in enumerate(chunks):
        structural_matches_added = 0
        for source_chunk_id, _, source_block in _ranked_structural_block_matches(
            chunk,
            source_chunk_payloads,
            query_terms=query_terms,
            require_content=True,
        ):
            content = (source_block.get("text") or "").strip()
            if not content:
                continue
            prompt_page = _chunk_page_num(chunk)
            block_pages = [int(pos[0]) for pos in source_block.get("positions") or [] if isinstance(pos, (list, tuple)) and len(pos) >= 1]
            page_num = prompt_page if prompt_page in block_pages else (block_pages[0] if block_pages else prompt_page)
            locator_key = (source_chunk_id, source_block.get("id"), page_num)
            if locator_key in seen_locator_keys:
                continue
            seen_locator_keys.add(locator_key)
            excerpt = _best_locator_excerpt(content, query_terms, max_chars=per_block_chars)
            content = excerpt or re.sub(r"\s+", " ", content).strip()
            content = _trim_text_to_token_limit(content, per_block_tokens)
            if not content:
                continue
            if cite_by_chunk_index:
                header = f"ID: {chunk_index}"
            else:
                header = f"[Page {page_num} | locator]" if page_num is not None else "[Locator]"
            block = f"{header}\n{content}"
            if not add_block(block, chunk_index):
                return finish()
            structural_matches_added += 1
            if structural_matches_added >= max_matches_per_chunk:
                break

        if structural_matches_added:
            continue

        matches_added = 0
        for source_chunk_id, payload in _ranked_source_chunk_matches(
            chunk,
            source_chunk_payloads,
            query_terms=query_terms,
            require_content=True,
        ):
            content = _artifact_grounding_content(payload)
            if not content:
                continue
            prompt_page = _chunk_page_num(chunk)
            source_pages = _source_chunk_pages(payload)
            page_num = prompt_page if prompt_page in source_pages else _source_chunk_page_num(payload)
            locator_key = (source_chunk_id, page_num)
            if locator_key in seen_locator_keys:
                continue
            seen_locator_keys.add(locator_key)
            excerpt = _best_locator_excerpt(content, query_terms, max_chars=per_block_chars)
            content = excerpt or re.sub(r"\s+", " ", content).strip()
            content = _trim_text_to_token_limit(content, per_block_tokens)
            if not content:
                continue
            if cite_by_chunk_index:
                header = f"ID: {chunk_index}"
            else:
                header = f"[Page {page_num} | locator]" if page_num is not None else "[Locator]"
            block = f"{header}\n{content}"
            if not add_block(block, chunk_index):
                return finish()
            matches_added += 1
            if matches_added >= max_matches_per_chunk:
                break
    return finish()


def _merge_locator_text(primary: str, secondary: str, *, max_chars: int) -> str:
    primary = (primary or "").strip()
    secondary = (secondary or "").strip()
    if not primary:
        return secondary[:max_chars]
    if not secondary:
        return primary[:max_chars]
    if secondary in primary:
        return primary[:max_chars]
    merged = f"{primary}\n\n------\n\n{secondary}"
    return merged[:max_chars]


def _image_eligible_chunk_indices(
    prompt_chunks: list[dict],
    source_chunk_payloads: dict[str, dict] | None = None,
    *,
    page_clause: bool = False,
    page_image_doc_ids: set[str] | None = None,
) -> list[int]:
    """Indices of `prompt_chunks` that produce image evidence (P3, 2026-05-21).

    Used to build the slot index map that ties grounder ``[Image S | ...]``
    output back to chunk index. Must apply the same filter as
    ``_build_prompt_image_specs`` so slot S in the evidence summary maps to
    the same chunk the grounder sees as image S in the image stack.

    Invariant 231 (G1, G3): with `page_clause` (U-P) a prose chunk of a document with stored page images counts
    (`_page_clause_member`, the spec builder's predicate); off, the set is B's. Members are counted, never units.
    """
    return [
        i for i, chunk in enumerate(prompt_chunks)
        if _has_image_eligible_evidence(chunk, source_chunk_payloads)
        or (page_clause and _page_clause_member(chunk, page_image_doc_ids))
    ]


def _multimodal_evidence_summary(
    chunks: list[dict],
    max_items: int | None = None,
    *,
    source_chunk_payloads: dict[str, dict] | None = None,
    image_specs: list[dict] | None = None,
) -> str:
    """Render the grounder's "Evidence order" section with slot indices.

    When actual image specs are supplied, each image in the exact stack sent to
    the VLM gets a 1-based slot number ``[Image S]``. Without specs, each
    image-eligible chunk gets a legacy 1-based slot number. In both cases the
    grounder uses the slot in ``[Image S | Page P | Identifier: STATE]`` and
    the page number is informational only.

    Text-only chunks are excluded — they route through the
    ``[Text K | text-only]`` locator branch (Fix B) and use their own
    numbering.
    """
    if image_specs is not None:
        # Group specs by chunk_index (candidate) so the grounder sees which
        # image slots belong to the same evidence unit. Without this grouping
        # the VLM extracts one block per slot, duplicating evidence for
        # page+crop pairs and wasting output budget on identical text — which
        # truncates later candidates (e.g. formula pages appearing once while
        # earlier pages appear twice). The VLM still receives a flat image
        # array; this section tells it which slots are one region.
        candidate_groups: dict[int, list[tuple[int, dict]]] = {}
        ungrouped: list[tuple[int, dict]] = []
        for slot_index, spec in enumerate(image_specs, start=1):
            if not isinstance(spec, dict):
                ungrouped.append((slot_index, {"_ungrouped": True}))
                continue
            chunk_index = _normalize_int(spec.get("chunk_index"))
            if chunk_index is not None:
                candidate_groups.setdefault(chunk_index, []).append((slot_index, spec))
            else:
                ungrouped.append((slot_index, spec))

        # Region-anchor scheme (Slice 1, 2026-06-21): each candidate is presented under a
        # stable [Region <chunk_index>] header — the anchor the grounder echoes back in
        # its JSON (region: <chunk_index>). The image position span is reading guidance
        # only (which images in the flat stack belong to this region); it is NOT the
        # citation key, so a miscounted position can never mis-target a citation.
        lines: list[str] = []
        for chunk_index, group in candidate_groups.items():
            slots = [si for si, _ in group]
            pages = sorted({_normalize_int(s.get("page_num")) for _, s in group if _normalize_int(s.get("page_num")) is not None})
            page_label = ", ".join(f"Page {p}" for p in pages) if pages else "unpaged"
            span = f"image {slots[0]}" if len(slots) == 1 else f"images {slots[0]}-{slots[-1]} (read together)"
            chunk = chunks[chunk_index] if 0 <= chunk_index < len(chunks) else None
            # A tier1 GROUP is ONE artifact stitched into ONE panel image (RFC §7) —
            # say so explicitly instead of a per-page/scope breakdown that implies
            # N images. A 9-row table reads as "one artifact", the same as a figure.
            if chunk is not None and _chunk_visual_scope(chunk) == VISION_SCOPE_GROUP:
                line = f"[Region {chunk_index}] {span} (one artifact)"
            else:
                line = f"[Region {chunk_index}] {span} | {page_label}"
                if chunk is not None:
                    scope = _chunk_visual_scope(chunk) or "page"
                    line += f" | scope={scope}"
                    if chunk.get("source_branch"):
                        line += f" | source={chunk.get('source_branch')}"
            lines.append(line)
            if max_items is not None and len(lines) >= max_items:
                break
        for slot_index, spec in ungrouped:
            chunk_index = _normalize_int(spec.get("chunk_index")) if isinstance(spec, dict) else None
            if chunk_index is None:
                continue
            page_num = _normalize_int(spec.get("page_num")) if isinstance(spec, dict) else None
            page_label = f"Page {page_num}" if page_num is not None else "unpaged"
            lines.append(f"[Region {chunk_index}] image {slot_index} | {page_label}")
            if max_items is not None and len(lines) >= max_items:
                break
        return "\n".join(lines) or "- no image evidence metadata available"

    lines: list[str] = []
    seen = set()
    for chunk_index, chunk in enumerate(chunks):
        # Only image-eligible chunks get a [Region] header. Text-only chunks belong
        # in the locator's [Text K] branch (Fix B). The region anchor = chunk_index.
        if not _has_image_eligible_evidence(chunk, source_chunk_payloads):
            continue
        page_num = _chunk_page_num(chunk)
        scope = _chunk_visual_scope(chunk) or "page"
        image_id = _normalize_scalar(chunk.get("image_id")) or _normalize_scalar(chunk.get("expansion_image_id")) or ""
        # 5th element = artifact_group_id (RFC §7 M1): tier1 GROUPs have empty image_id
        # and scope="group", so two GROUPs on the same doc+page would otherwise share a
        # key and the second [Region N] would be dropped from the first grounding prompt.
        key = (_chunk_doc_id(chunk), page_num, scope, image_id, chunk.get("artifact_group_id") or "")
        if key in seen:
            continue
        seen.add(key)
        label = f"Page {page_num}" if page_num is not None else "unpaged"
        line = f"[Region {chunk_index}] {label} | scope={scope}"
        if chunk.get("source_branch"):
            line += f" | source={chunk.get('source_branch')}"
        lines.append(line)
        if max_items is not None and len(lines) >= max_items:
            break
    return "\n".join(lines) or "- no image evidence metadata available"


_INDEX_ENTRY_LINE = re.compile(
    # An index/TOC entry: an optional bracketed marker, a short word phrase,
    # then a separator (em/en/hyphen dash, dotted leader, or 2+ spaces), then
    # one or more page numbers possibly comma-separated. Whole-line match.
    r"^\s*(?:\[[^\]]+\]\s*)*"          # optional [Section N] / [Page N] markers
    r"[A-Za-z][A-Za-z\s,'./()\-]{0,40}" # short title text
    r"\s*(?:[—–\-]|\.{2,}|\s{2,})\s*"  # separator: em/en/hyphen, dots, or wide gap
    r"\d+(?:[\s,]+\d+)*"               # one or more page numbers
    r"\s*$",
)

_PREAMBLE_ONLY = re.compile(
    # The grounder occasionally emits a meta-introducer ("Here is the
    # relevant evidence:", "The extracted text is as follows:") with
    # nothing actually following the colon. Treat as no-evidence so the
    # answer pipeline falls back to the text path instead of trying to
    # ground in an empty preamble.
    r"\s*[^:\n]*\b(?:evidence|relevant|extract\w*|follow\w*|below|list\w*|show\w*|present\w*|provid\w*)\b[^:\n]*:\s*",
    re.IGNORECASE,
)


_GROUNDING_IMAGE_LIMIT_ENV = "GROUNDING_MAX_IMAGES_PER_REQUEST"
# Smallest per-request image count a provider accepted for a given grounder model,
# learned from parametric "Too many images in request: X > N" provider errors.
# OpenRouter routes one model across providers with different per-request image
# caps (e.g. DeepInfra 30, Venice 10); caching the MIN right-sizes the next
# request so it fits EVERY provider in the pool — no provider-pinning headers
# needed. Process-local, cleared on restart. The optional env var is a
# per-deployment ceiling; the cache learns the rest. Default is unknown (None),
# never a literal — see docs/develop/vision_rag_phase1_audit.md 2026-06-17 (d).
_GROUNDING_IMAGE_LIMIT_CACHE: dict[str, int] = {}
# Provider-roulette safety bound on the discovery retries: OpenRouter's provider
# pool is finite, so a few strictly-shrinking attempts converge on the smallest
# accepting limit. This bounds discovery round-trips only — it never caps the
# evidence (Slice 2 will batch to preserve all of it).
_GROUNDING_IMAGE_LIMIT_MAX_ATTEMPTS = 3
# Cold-start per-request image cap: the smallest known provider per-request IMAGE-COUNT
# cap (Venice=10) — used to SIZE the grounding call until the real min is learned from a
# parametric "X > N" error. This is a known provider constraint, not a quality knob: it
# stops the first call from flooding the grounder (which 400s, wastes a round-trip, and
# forces a thin single-call answer), and lets the batched path engage on turn one. The
# MIN-caching converges here anyway. Override the whole resolution via the
# GROUNDING_MAX_IMAGES_PER_REQUEST deployment ceiling when a deployment's provider pool
# differs (e.g. DeepInfra-only → 30).
_GROUNDING_COLD_START_IMAGE_CAP = 10
_IMAGE_LIMIT_ERROR_RES = (
    re.compile(r"too many images[^0-9]*?(\d+)\s*>\s*(\d+)", re.IGNORECASE),
    re.compile(r"at most (\d+)\s+image", re.IGNORECASE),
    re.compile(r"maximum (?:of )?(\d+)\s+image", re.IGNORECASE),
)

# Slice 2b — catalog map-reduce batching of the grounding call.
_GROUNDING_MAX_CALLS_ENV = "GROUNDING_MAX_CALLS"
_GROUNDER_IMAGE_SLOT_RE = re.compile(r"\[\s*Image\s+(\d+)", re.IGNORECASE)


def _grounding_max_calls() -> int:
    """Per-deployment cap on grounding VLM calls per turn (catalog map-reduce).

    Default 1 = single-call (batching disabled; behavior byte-identical to today).
    >1 lets ``catalog`` mode ground more evidence than one well-attended call holds,
    in sequential batches each sized to the quality knee. This is a cost/latency
    policy the operator owns — NOT a quality knee and NOT a learned provider limit,
    so it is a per-deployment setting with a conservative default of 1 (the feature
    stays off until an operator opts in). See audit 2026-06-17 (g) / invariant 20.
    """
    val = os.environ.get(_GROUNDING_MAX_CALLS_ENV)
    if val:
        try:
            parsed = int(val)
            if parsed >= 1:
                return parsed
        except ValueError:
            logging.warning("Ignoring non-integer %s=%r", _GROUNDING_MAX_CALLS_ENV, val)
    return 1


def _grounder_slots_in_range(text: str, num_specs: int) -> bool:
    """True iff every ``[Image S]`` the grounder emitted is within ``1..num_specs``.

    Defensive guard for batched grounding (Option B): each batch is rendered with
    LOCAL slots ``1..len(specs_b)`` (identical shape to the single-call path), so a
    slot outside that range means the grounder mis-numbered the batch. Such a batch
    must be dropped rather than indexed, otherwise ``_index_grounded_evidence`` would
    map the stray slot to the wrong global chunk — a silent citation misalignment.
    """
    for match in _GROUNDER_IMAGE_SLOT_RE.finditer(text or ""):
        slot = int(match.group(1))
        if slot < 1 or slot > num_specs:
            return False
    return True


# Sentence/markup terminals: a chunk whose text ends on one of these completed
# its last unit; anything else (a bare "Step 4", a dangling colon, a cut word)
# was torn mid-structure by the token-budget merge and its successor chunk
# carries the continuation. One binary structural predicate — no thresholds.
_CONTINUATION_TERMINAL_TAIL = ".!?。！？…\"'”’>)]"


def chunk_ends_mid_structure(chunk: dict) -> bool:
    text = str(chunk.get("content_with_weight") or chunk.get("content") or "").rstrip()
    if not text:
        return False
    return text[-1] not in _CONTINUATION_TERMINAL_TAIL


async def extend_with_continuation_chunks(
    chunks: list[dict],
    *,
    tenant_ids: list[str],
    kb_ids: list[str],
) -> list[dict]:
    """Continuation pull-in (2026-07-06, durable fix for the Fig.16/Step-4 tear).

    For every selected chunk that ends mid-structure, fetch the SUCCESSOR
    chunk (same doc, next page/pseudo-page, topmost) and APPEND it to the
    package — never reorder (the R4c lesson: order feeds grounding batch
    composition). Reflowable docs use sequential pseudo-pages so the successor
    is exact; for PDFs the topmost next-page chunk is the natural
    continuation of a page-bottom tear. Appended chunks are marked
    ``continuation_pull_in`` for telemetry, deduped against the package, one
    successor per torn chunk. Fetch failures degrade to the unextended
    package — pull-in is additive evidence, never a failure source.
    """
    if not chunks or not tenant_ids or not kb_ids:
        return chunks
    data_store = getattr(getattr(settings, "retriever", None), "dataStore", None)
    if data_store is None:
        return chunks
    present_ids = {str(c.get("chunk_id") or c.get("id") or "") for c in chunks}
    extended = list(chunks)
    select_fields = [
        "id", "doc_id", "docnm_kwd", "kb_id", "content_with_weight",
        "page_num_int", "position_int", "top_int", "img_id", "doc_type_kwd",
        "important_kwd", "available_int", NAVIGATION_KIND_FIELD,
    ]
    pulled = 0
    for chunk in chunks:
        if not chunk_ends_mid_structure(chunk):
            continue
        doc_id = _chunk_doc_id(chunk)
        page = _chunk_page_num(chunk)
        if not doc_id or page is None:
            continue
        try:
            res = await thread_pool_exec(
                data_store.search,
                select_fields,
                [],
                # invariant 160: a navigation (TOC/index) chunk is never a continuation
                {"doc_id": doc_id, "page_num_int": int(page) + 1, "available_int": 1,
                 "must_not": {"exists": NAVIGATION_KIND_FIELD}},
                [],
                OrderByExpr(),
                0,
                4,
                [index_name(tid) for tid in tenant_ids],
                kb_ids,
            )
            fetched = data_store.get_fields(res, select_fields) or {}
        except Exception as exc:
            logging.warning("Continuation pull-in fetch failed for doc %s page %s: %s", doc_id, page, exc)
            continue
        candidates = []
        for cid, payload in fetched.items():
            payload = dict(payload or {})
            if is_navigation_chunk(payload):
                logging.info("Continuation pull-in: skipped navigation chunk %s", cid)
                continue
            payload.setdefault("id", cid)
            payload.setdefault("chunk_id", cid)
            candidates.append(payload)
        if not candidates:
            continue

        def _top(c):
            try:
                return int(c.get("top_int")[0] if isinstance(c.get("top_int"), list) else c.get("top_int") or 0)
            except (TypeError, ValueError):
                return 0

        successor = sorted(candidates, key=_top)[0]
        successor_id = str(successor.get("chunk_id") or successor.get("id") or "")
        if not successor_id or successor_id in present_ids:
            continue
        successor["continuation_pull_in"] = True
        extended.append(successor)
        present_ids.add(successor_id)
        pulled += 1
    if pulled:
        logging.info("Continuation pull-in: appended %d successor chunk(s) for torn evidence", pulled)
    return extended


def relevance_sized_region_budget(
    chunks: list[dict],
    *,
    ceiling: int,
    min_relative: float,
    units: list | None = None,
) -> int:
    """Size the grounding-region budget by relevance instead of a fixed fill.

    Budget = number of candidates whose best retrieval signal is within
    ``min_relative`` of the top candidate's — the same continuous dial the
    rerank gate already exposes — clamped to ``[1, ceiling]``. No candidate
    scores → ceiling (never silently starve grounding on missing telemetry).
    Invariant 231 (G6a): given ``units``, the candidates are the evidence units (``qualifying_units``).
    """
    if units is not None:
        return qualifying_units(units, ceiling=ceiling, min_relative=min_relative)
    if ceiling < 1:
        ceiling = 1
    scores = []
    for chunk in chunks or []:
        best = 0.0
        for key in ("similarity", "vector_similarity", "term_similarity"):
            try:
                val = float(chunk.get(key))
            except (TypeError, ValueError):
                continue
            if val > best:
                best = val
        scores.append(best)
    top = max(scores) if scores else 0.0
    if top <= 0.0:
        return ceiling
    qualifying = sum(1 for s in scores if s >= top * max(0.0, min(min_relative, 1.0)))
    return max(1, min(qualifying, ceiling))


def _allocate_region_budget_across_docs(
    units: list[tuple[list[dict], list[str]]],
    region_budget: int,
) -> list[tuple[list[dict], list[str]]]:
    """R4 (2026-07-03): rank-preserving cross-document region-budget allocation.

    The candidate units are relevance-ordered; a flat ``[:region_budget]`` slice
    lets one document's long candidate tail crowd every other document out of
    the grounder package (the tcm-004 cross-book failure class). Instead,
    apportion the budget across documents by candidate share (largest-remainder
    method — proportional, deterministic, no tuning dial), guaranteeing every
    represented document at least one slot while slots remain (best-ranked
    documents first when there are more documents than budget). Each document
    fills its quota with its own highest-ranked units; unused quota returns to
    the global rank order. Output preserves the original relevance order.

    Single-document candidate sets and budgets >= len(units) return the flat
    slice unchanged — identical to prior behavior.
    """
    if region_budget >= len(units):
        return list(units)
    doc_of_unit: list[object] = []
    for index, (unit_specs, _unit_uris) in enumerate(units):
        doc = next((s.get("doc_id") for s in unit_specs if isinstance(s, dict) and s.get("doc_id")), None)
        doc_of_unit.append(doc if doc is not None else ("__unit__", index))
    bucket_units: dict[object, list[int]] = {}
    for index, doc in enumerate(doc_of_unit):
        bucket_units.setdefault(doc, []).append(index)
    if len(bucket_units) <= 1:
        return list(units[:region_budget])

    total = len(units)
    # Buckets ordered by their best (lowest) unit rank — used for min-1
    # priority and deterministic tie-breaking.
    ordered_buckets = sorted(bucket_units, key=lambda d: bucket_units[d][0])
    if region_budget < len(bucket_units):
        # Fewer slots than documents: the best-ranked documents get one each.
        selected = sorted(bucket_units[doc][0] for doc in ordered_buckets[:region_budget])
        return [units[i] for i in selected]

    base_quota = {doc: (region_budget * len(bucket_units[doc])) // total for doc in ordered_buckets}
    remainders = sorted(
        ordered_buckets,
        key=lambda d: (-((region_budget * len(bucket_units[d])) % total), bucket_units[d][0]),
    )
    leftover = region_budget - sum(base_quota.values())
    for doc in remainders:
        if leftover <= 0:
            break
        base_quota[doc] += 1
        leftover -= 1
    # Min-1 guarantee: pull a slot from the largest quota for any zeroed doc.
    for doc in ordered_buckets:
        if base_quota[doc] == 0:
            donor = max(ordered_buckets, key=lambda d: base_quota[d])
            if base_quota[donor] > 1:
                base_quota[donor] -= 1
                base_quota[doc] = 1

    selected_indices: list[int] = []
    for doc in ordered_buckets:
        selected_indices.extend(bucket_units[doc][: base_quota[doc]])
    # Return unused quota (docs with fewer candidates than quota) to global rank.
    if len(selected_indices) < region_budget:
        chosen = set(selected_indices)
        for index in range(total):
            if len(selected_indices) >= region_budget:
                break
            if index not in chosen:
                selected_indices.append(index)
                chosen.add(index)
    return [units[i] for i in sorted(selected_indices)[:region_budget]]


def _specs_by_unit(image_specs: list[dict], units: list) -> tuple[list[str], dict[str, list[dict]]]:
    by_unit: dict[str, list[dict]] = {}
    for spec in image_specs or []:
        if isinstance(spec, dict) and spec.get("unit_id"):
            by_unit.setdefault(spec["unit_id"], []).append(spec)
    return [unit.id for unit in units if unit.id in by_unit], by_unit


def admit_units(
    image_specs: list[dict],
    units: list,
    *,
    region_budget: int,
) -> tuple[list[dict], list[str], list[str]]:
    """Invariant 231 (G16, G17): image admission on the fragmented route, over the COMPLETE enumeration (metadata).

    `vision_grounding_topk` counts image-bearing units; quotas per document are by unit count
    (`_allocate_region_budget_across_docs`). An apportioned unit's specs are admitted whole, whatever their count:
    no trailing-image cut (the mega-candidate guard of the former `_select_grounding_regions`); a unit larger than
    one call is fragmented afterwards (`grounding_fragments.cut_fragments`). A unit outside the quota is
    `unit:images_not_admitted`; image admission never decides text admission. Returns `(admitted specs in rank
    order, admitted unit ids, not-admitted unit ids)`."""
    bearing, by_unit = _specs_by_unit(image_specs, units)
    candidates = [(by_unit[unit_id], []) for unit_id in bearing]
    chosen = {id(c) for c in _allocate_region_budget_across_docs(candidates, max(1, int(region_budget)))}
    admitted = [unit_id for unit_id, c in zip(bearing, candidates) if id(c) in chosen]
    rejected = [unit_id for unit_id, c in zip(bearing, candidates) if id(c) not in chosen]
    if rejected:
        logging.info("Grounding admission (invariant 231): %d of %d image-bearing units admitted; "
                     "unit:images_not_admitted %s", len(admitted), len(bearing), rejected)
    return [spec for unit_id in admitted for spec in by_unit[unit_id]], admitted, rejected


def _crop_pairs_with_page(page: dict, crop: dict) -> bool:
    """The ordinary crop the builder emits right after its page: same members and page, kind `page-crop` or
    `stored`, not grounded."""
    return (page.get("kind") == "page" and crop.get("kind") in {"page-crop", "stored"} and not crop.get("grounded")
            and list(crop.get("members") or ()) == list(page.get("members") or ())
            and crop.get("page_num") == page.get("page_num"))


def admit_units_single_call(
    image_specs: list[dict],
    units: list,
    *,
    max_images: int,
) -> tuple[list[dict], str | None, list[str]]:
    """Invariant 231 (G10b): a single call admits images unit by unit in rank order up to `max_images`. The first
    unit whose images do not all fit is admitted partly (`unit:images_partial`); later units' images are not admitted
    (`unit:images_not_admitted`). Text is never decided here. Returns `(admitted specs, partial unit id,
    not-admitted unit ids)`.

    R6 (plan §4.4c, RFC §5's reserved last slot): in the partial unit, when one slot is left and the next spec is a
    page whose ordinary crop pairs with it, the crop takes the slot and the page is not admitted, as the bounded
    builder does (`emit_page`). A grounded crop never takes it (invariant 207: its page is the evidence)."""
    bearing, by_unit = _specs_by_unit(image_specs, units)
    room = max(0, int(max_images))
    admitted: list[dict] = []
    partial, rejected = None, []
    for unit_id in bearing:
        specs = by_unit[unit_id]
        if room <= 0:
            rejected.append(unit_id)
            continue
        if len(specs) > room:
            partial = unit_id
            kept = specs[:room]
            if _crop_pairs_with_page(specs[room - 1], specs[room]):
                kept[-1] = specs[room]
            admitted.extend(kept)
            room = 0
            continue
        admitted.extend(specs)
        room -= len(specs)
    if partial or rejected:
        logging.info("Grounding single-call admission (invariant 231): unit:images_partial %s, "
                     "unit:images_not_admitted %s", partial, rejected)
    return admitted, partial, rejected


def _parse_grounding_image_limit(error_text: str) -> int | None:
    """Extract the provider's per-request image limit from a 400 error string.

    Returns the limit ``N`` from "Too many images in request: X > N",
    "At most N images", "maximum of N images". None when not an image-limit error
    (the caller then leaves the existing visible-fallback path untouched — no
    guessed cap, per the no-hidden-problems contract).
    """
    if not error_text:
        return None
    for pattern in _IMAGE_LIMIT_ERROR_RES:
        match = pattern.search(error_text)
        if match:
            return int(match.groups()[-1])
    return None


def _grounding_image_limit_for(model_key: str) -> int | None:
    """Resolved up-front per-request image limit: min(env ceiling, learned min)."""
    limits: list[int] = []
    env_value = os.environ.get(_GROUNDING_IMAGE_LIMIT_ENV)
    if env_value:
        try:
            parsed = int(env_value)
            if parsed > 0:
                limits.append(parsed)
        except ValueError:
            logging.warning("Ignoring non-integer %s=%r", _GROUNDING_IMAGE_LIMIT_ENV, env_value)
    cached = _GROUNDING_IMAGE_LIMIT_CACHE.get(model_key) if model_key else None
    if cached:
        limits.append(cached)
    return min(limits) if limits else None


def _record_grounding_image_limit(model_key: str, limit: int) -> None:
    """Cache the smallest observed per-request image limit for a grounder model."""
    if not model_key or limit <= 0:
        return
    previous = _GROUNDING_IMAGE_LIMIT_CACHE.get(model_key)
    if previous is None or limit < previous:
        _GROUNDING_IMAGE_LIMIT_CACHE[model_key] = limit


def _clean_multimodal_grounded_text(text: str, locator_text: str = "") -> str:
    if not text:
        return ""
    # `cv_model.py` returns "**ERROR**: <reason>" when the underlying VLM call
    # fails (HTTP 413, gateway-translated safety blocks like
    # `'NoneType' object is not subscriptable`, auth failures, timeouts). This
    # string is NOT grounded evidence — passing it through to Stage 2 produces
    # confused "I don't have information" answers that hide the real fault.
    # Surface the error in the log and return empty so the caller falls back.
    if text.lstrip().startswith("**ERROR**"):
        logging.warning("Grounder returned error response, treating as no evidence: %s", text[:500])
        return ""
    text = re.sub(r"^.*?</think>", "", text, flags=re.DOTALL).strip()
    fence_match = re.fullmatch(r"```(?:text)?\s*(.*?)\s*```", text, flags=re.DOTALL | re.IGNORECASE)
    if fence_match:
        text = fence_match.group(1).strip()
    text = text.strip()
    if re.fullmatch(r"NO_RELEVANT_PASSAGE\.?", text, flags=re.IGNORECASE):
        logging.info("Grounded text rejected: model declared NO_RELEVANT_PASSAGE")
        return ""
    if _PREAMBLE_ONLY.fullmatch(text):
        logging.warning("Grounded text rejected as preamble-only: %r", text[:300])
        return ""
    # Reject when every non-empty line looks like an alphabetical-index entry
    # ("Nausea — 69", "Headache ............ 12, 14"). Index pages survive
    # vision recall because the topic word is literally on the page, but they
    # don't contain body content the answer model can ground in. The page
    # they point to (where the body lives) typically wasn't retrieved.
    candidate_lines = [ln.strip() for ln in re.split(r"[\r\n]+", text) if ln.strip()]
    if candidate_lines and all(_INDEX_ENTRY_LINE.match(ln) for ln in candidate_lines):
        logging.warning("Grounded text rejected as index-page entries (%d lines): %r", len(candidate_lines), text[:300])
        return ""
    material_text = re.sub(r"\[(?:Page|Section)\s+\d+(?:\s*\|[^\]]+)?\]", " ", text)
    material_text = re.sub(r"[-_=]{2,}", " ", material_text)
    material_text = re.sub(r"\s+", " ", material_text).strip()
    if not re.search(r"\w", material_text):
        logging.warning("Grounded text rejected: no material content outside locator markers: %r", text[:300])
        return ""
    # Numbers (page references, figure numbers) inflate the token count
    # without contributing semantic substance — exclude from the floor check.
    material_tokens = {
        t
        for t in re.findall(r"\w+", material_text.lower())
        if len(t) >= 2 and not t.isdigit()
    }
    if material_tokens and len(material_tokens) <= 2 and locator_text:
        locator_tokens = {t for t in re.findall(r"\w+", locator_text.lower()) if len(t) >= 2}
        if locator_tokens and material_tokens.isdisjoint(locator_tokens):
            logging.warning("Grounded text rejected: material tokens %s disjoint from locator: %r", sorted(material_tokens), text[:300])
            return ""
    return text


_LOCATOR_HEADER_RE = re.compile(r"\[Page\s+(\d+)\s*\|\s*locator\]")
_LOCATOR_BARE_RE = re.compile(r"\[Locator\]")


def _locator_text_for_grounder(locator_text: str) -> str:
    """Reformat locator text into a prose navigation hint.

    The grounder's required output starts with `[Page N]`. Feeding it a
    locator block whose header is `[Page N | locator]` invites the model
    to echo the locator marker verbatim instead of reading the images.
    Converting to a parenthesised prose form keeps the page hint visible
    without giving the model a bracket-shaped template to copy.
    """
    if not locator_text:
        return locator_text
    text = _LOCATOR_HEADER_RE.sub(r"(navigation hint — page \1)", locator_text)
    text = _LOCATOR_BARE_RE.sub("(navigation hint)", text)
    return text


def _chunk_has_image(chunk: dict) -> bool:
    """True when the chunk carries any flavor of image_id.

    `_direct_chunk_image_id(chunk)` only checks `image_id`/`expansion_image_id`
    and misses `img_id`, `display_img_id`, and `display_image_id`. For
    text-only-vs-image-bearing classification we MUST consult all five keys,
    otherwise chunks stored with only `img_id` (common for regular text-indexed
    chunks with attached preview images) would be misclassified as text-only.
    """
    if not isinstance(chunk, dict):
        return False
    for key in ("display_image_id", "display_img_id", "image_id", "img_id", "expansion_image_id"):
        value = chunk.get(key)
        if value is None:
            continue
        if isinstance(value, str) and value.strip():
            return True
        if not isinstance(value, str) and value:
            return True
    return False


def _has_image_eligible_evidence(
    chunk: dict, source_chunk_payloads: dict[str, dict] | None,
) -> bool:
    """True when this chunk has actual image evidence the grounder can see.

    Two ways a chunk is image-eligible:

    1. The chunk itself carries an ``image_id`` / ``img_id`` /
       ``expansion_image_id``.
    2. The chunk references source chunks (via ``source_chunk_ids_kwd``,
       ``source_chunk_id``, etc.) and at least one of those source payloads
       carries an image_id.

    Returns False for pure text-only chunks (no image_id, no source-payload
    image link). Those chunks belong in the Fix B ``[Text K | text-only]``
    locator branch and MUST NOT leak into ``_build_prompt_image_specs``.

    Why this matters: ``_page_context_image_id_for_page`` has a
    ``_derived_vision_page_image_id`` fallback that computes a
    deterministic hash from ``kb_id`` + ``doc_id`` + ``page_num``. For a
    vision-ingested doc that hash actually exists in MinIO. For a
    text-only doc the hash points at a key MinIO never wrote, and every
    page load fails with ``NoSuchKey``. Filtering text-only chunks here
    is the only way to keep the spec builder honest without re-traversing
    storage to verify each computed id.
    """
    if not isinstance(chunk, dict):
        return False
    # Path 1: table/figure/HTML artifacts with a stored image.
    if chunk_is_visual_artifact(chunk) and _chunk_has_image(chunk):
        return True
    # Path 2 (2026-08-23): vision-scope chunks from vision-ingested docs.
    # Their ``img_id`` was written to MinIO during ingestion — it is a real
    # stored object, NOT a phantom hash from ``_derived_vision_page_image_id``.
    # Without this path, scanned-PDF text pages (``doc_type != table/figure``)
    # are rejected and the grounder gets zero images despite valid evidence.
    scope = _chunk_visual_scope(chunk)
    # VISION_SCOPE_GROUP (RFC §7): a tier1 GROUP is image-eligible IFF it is emittable
    # (gid + display panel) — the SAME predicate the exclusive emitter uses, so a GROUP
    # is never called image-eligible while the emitter refuses it (which would drop it
    # from BOTH the image stack and the [Text K] locator). A non-emittable GROUP
    # (native-text, torn panel, malformed) is OCR-only.
    if scope == VISION_SCOPE_GROUP:
        return bool(_group_panel_image_id(chunk))
    if scope in (VISION_SCOPE_REGION, VISION_SCOPE_PAGE) and _chunk_has_image(chunk):
        return True
    # Path 3: source-chunk payloads carry an image for this chunk.
    if not source_chunk_payloads or not chunk_is_visual_artifact(chunk):
        return False
    for chunk_id in _multimodal_source_chunk_ids(chunk):
        payload = source_chunk_payloads.get(chunk_id)
        if payload and _chunk_has_image(payload):
            return True
    return False


def _text_only_chunk_indices(prompt_chunks: list[dict]) -> list[int]:
    """Indices of prompt_chunks that need a ``[Text K]`` locator.

    Used by Fix B (mixed-evidence grounding, 2026-05-19) to assign each
    non-image-backed chunk a stable 1-based locator. Chunks with image
    evidence — visual artifacts (table/figure) or vision-scope chunks from
    scanned PDFs — stay on the ``[Page N]`` / image-stack path.
    """
    def _locator_image_backed(chunk: dict) -> bool:
        # RFC §7: a GROUP is image-backed IFF emittable (gid + panel) — the SAME
        # predicate as _has_image_eligible_evidence, so an emittable GROUP is not
        # [Text K] and a non-emittable GROUP IS [Text K] (OCR-only).
        if _chunk_visual_scope(chunk) == VISION_SCOPE_GROUP:
            return bool(_group_panel_image_id(chunk))
        return _chunk_has_image(chunk) and (
            chunk_is_visual_artifact(chunk)
            or _chunk_visual_scope(chunk) in (VISION_SCOPE_REGION, VISION_SCOPE_PAGE)
        )

    return [
        i for i, chunk in enumerate(prompt_chunks)
        if isinstance(chunk, dict) and not _locator_image_backed(chunk)
    ]


def _trace_spec_keys(specs: list) -> list[str]:
    """Stable keys for prompt image specs in the invariant 231 turn trace (telemetry only)."""
    keys = []
    for spec in specs or []:
        if not isinstance(spec, dict):
            continue
        bbox = spec.get("bbox")
        keys.append(":".join(str(part) for part in (
            spec.get("chunk_index"), spec.get("kind") or "", spec.get("image_id") or "", spec.get("page_num"),
            ",".join(str(v) for v in bbox) if isinstance(bbox, (list, tuple)) else "",
        )))
    return keys


def render_unit_locator(
    items: list[tuple[int, str]],
    *,
    unit_of: dict[int, str],
    meta: dict[str, dict],
    member_page: dict[int, int | None],
    text_only: set[int],
) -> str:
    """Invariant 231 (RFC §5 "Text"): the grounder locator of one call. `items` are `(member, stored text)` pairs in
    flow order (`grounding_fragments.fragment_text_items`); each unit present gets one `[Section unit U | title | pages]` header in
    first-appearance (rank) order, then each member as `[Region N | page P]`, `[Region N | text-only]` or `[Region N]`.
    Every header starts a line. `meta[unit]` holds `title`, `number` and `pages` (the unit's pages in reading order);
    a singleton is rendered with its own header (plan §4.4c O2). Units are joined by the locator separator."""
    template = PROMPT_JINJA_ENV.from_string(GROUNDER_UNIT_LOCATOR_TEMPLATE)
    order: list[str] = []
    blocks: dict[str, list[dict]] = {}
    for m, text in items:
        unit_id = unit_of[m]
        if unit_id not in blocks:
            order.append(unit_id)
            blocks[unit_id] = []
        blocks[unit_id].append({"region": m, "text": text, "text_only": m in text_only, "page": member_page.get(m)})
    sections = []
    for unit_id in order:
        info = meta.get(unit_id) or {}
        sections.append(template.render(
            unit_id=unit_id, title=info.get("title"), number=info.get("number"),
            pages=", ".join(str(p) for p in info.get("pages") or ()), blocks=blocks[unit_id]).strip())
    return "\n\n------\n\n".join(sections)


def unit_locator_cost(*, unit_of: dict[int, str], meta: dict[str, dict], member_page: dict[int, int | None],
                      text_only: set[int]) -> Callable[[list[tuple[int, str]]], int]:
    """The `locator_cost` of the fragmented route: the token count of the rendered unit locator, headers included."""
    def cost(items: list[tuple[int, str]]) -> int:
        return num_tokens_from_string(render_unit_locator(
            items, unit_of=unit_of, meta=meta, member_page=member_page, text_only=text_only))
    return cost


def _text_only_locator_blocks(
    prompt_chunks: list[dict],
    *,
    query_terms: set[str] | None = None,
    max_tokens_per_block: int | None = None,
    max_chars_per_block: int | None = None,
    cite_by_chunk_index: bool = False,
    region_anchor: bool = False,
    chunk_blocks: list[tuple[int, str]] | None = None,
) -> str:
    """Build a locator section for text-only chunks (Fix B).

    Output format::

        [Text 1 | text-only]
        <excerpt of text-only chunk content>

        [Text 2 | text-only]
        ...

    The grounder prompt's text-only rule references the `Text K` numbering;
    `_index_grounded_evidence` maps each `[Text K | Identifier: ...]` block
    in the grounder output back to the K-th text-only chunk in
    `multimodal_prompt_chunks`. Empty string when there are no text-only
    chunks — caller appends only when non-empty.

    When ``cite_by_chunk_index`` is set, each block is headed ``ID: <chunk index
    in prompt_chunks>`` instead of ``[Text K | text-only]``. The condensed
    retrieved-text fallback (used when grounding yields no usable evidence) feeds
    this directly to the answer model so it cites ``[ID:N]`` against
    ``prompt_chunks`` — otherwise the model echoes the bare ``[Text K]`` locator
    and it leaks to the user with no resolvable reference.

    When ``chunk_blocks`` is given, it receives each emitted ``(chunk index, block)``
    pair in join order (see ``_locator_blocks_within``).
    """
    if not prompt_chunks:
        return ""
    text_only_idx = _text_only_chunk_indices(prompt_chunks)
    if not text_only_idx:
        return ""
    blocks: list[str] = []
    for k, idx in enumerate(text_only_idx, start=1):
        chunk = prompt_chunks[idx]
        content = (chunk.get("content_with_weight") or chunk.get("content") or "").strip()
        if not content:
            continue
        excerpt = _best_locator_excerpt(content, query_terms, max_chars=max_chars_per_block) if max_chars_per_block else content
        excerpt = excerpt or re.sub(r"\s+", " ", content).strip()
        if max_tokens_per_block:
            excerpt = _trim_text_to_token_limit(excerpt, max_tokens_per_block)
        if not excerpt:
            continue
        if region_anchor:
            header = f"[Region {idx} | text-only]"
        elif cite_by_chunk_index:
            header = f"ID: {idx}"
        else:
            header = f"[Text {k} | text-only]"
        blocks.append(f"{header}\n{excerpt}")
        if chunk_blocks is not None:
            chunk_blocks.append((idx, blocks[-1]))
    return "\n\n------\n\n".join(blocks)


_GROUNDED_REGION_HEADER_RE = re.compile(
    r"\[Region\s+(\d+)\s*"
    r"(?:\|\s*Page\s+(\d+)\s*)?"
    r"\|\s*Identifier\s*:\s*(EXPLICIT\s*:\s*.+?|MISSING|NOT_APPLICABLE)\s*\]",
    flags=re.IGNORECASE,
)


def _parse_grounded_regions(
    raw: str,
    valid_regions: set[int],
    prompt_chunks: list[dict],
    *,
    targets=None,
    text_only: list[int] | None = None,
) -> str:
    """Parse the grounder's bracket output into the internal ``[Evidence I, ...]`` form.

    Region-anchor scheme (2026-06-22): the grounder emits one block per region headed
    ``[Region N | Page P | Identifier: STATE] <text>`` where N = the GLOBAL ``chunk_index``
    anchor echoed from the ``[Region N]`` evidence summary — so there is no positional
    ``[Image S]`` slot to miscount. N MUST be in ``valid_regions`` (the chunks sent in this
    call/batch); a block citing any other region is dropped+logged, never guessed — so a
    garbled anchor can neither fabricate nor mis-target a citation. After a valid
    parse, ``_reassign_explicit_evidence_to_owner`` may rewrite the Evidence
    index onto another retrieved visual chunk on the same document page when
    an ``EXPLICIT:`` excerpt uniquely matches that chunk. The bracket (not JSON)
    encoding is deliberate: JSON output made this VLM self-limit to ``{"evidence":[]}`` and
    extract almost nothing (live 2026-06-21/22), while this transcription-style format
    extracts richly. Returns the indexed string, or "" when nothing usable was parsed.

    `targets` (invariant 231, G21b parse path) restricts reassignment to the call's carried members; None searches
    the whole package (today's rule). `text_only` (invariant 231, B2b-2a) is the turn's text-only list the grounder
    saw, so a U-P prose member with a page spec is headed `Page P` as in its locator and its fallback; None recomputes
    `_text_only_chunk_indices` (today's rule).
    """
    if not raw:
        return ""
    cleaned = _clean_multimodal_grounded_text(raw, locator_text="")
    if not cleaned:
        return ""
    matches = list(_GROUNDED_REGION_HEADER_RE.finditer(cleaned))
    if not matches:
        return ""
    if text_only is None:
        text_only = _text_only_chunk_indices(prompt_chunks)
    text_only_k = {idx: k for k, idx in enumerate(text_only, start=1)}
    lines: list[str] = []
    dropped: list = []
    for i, m in enumerate(matches):
        region = _normalize_int(m.group(1))
        page = _normalize_int(m.group(2))
        state = (m.group(3) or "NOT_APPLICABLE").strip()
        start = m.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(cleaned)
        text = cleaned[start:end].strip()
        if region is None or not text:
            continue
        if region not in valid_regions:
            dropped.append((m.group(1), m.group(0), text[:200]))
            continue
        meta = f" | Identifier: {state}"
        if region in text_only_k:
            header = f"[Evidence {region}, Text {text_only_k[region]}{meta}]"
        else:
            if page is None and 0 <= region < len(prompt_chunks):
                page = _chunk_page_num(prompt_chunks[region])
            header = (
                f"[Evidence {region}, Page {page}{meta}]"
                if page is not None
                else f"[Evidence {region}, Image 1{meta}]"
            )
        lines.append(f"{header} {text}")
    if dropped:
        for region_s, header, preview in dropped:
            logging.warning(
                "Grounder cited region %s not sent in this batch; dropped header=%s body=%r",
                region_s,
                header,
                preview,
            )
    return _reassign_explicit_evidence_to_owner("\n\n".join(lines), prompt_chunks, targets=targets)


# A header the pipeline wrote starts its line: every writer (`_parse_grounded_regions`, `_fallback_header`,
# `fallback_run_blocks`) emits `<header> <body>` blocks joined by blank lines. Anchored (RC-127), so an
# `[Evidence N, …]` literal inside a block body (quoted by a stored chunk or a transcription) is body text,
# never a split point.
_INDEXED_EVIDENCE_HEADER_RE = re.compile(r"^\[Evidence\s+(\d+),\s*([^\]]+)\]", flags=re.IGNORECASE | re.MULTILINE)
_EXPLICIT_IDENTIFIER_RE = re.compile(
    r"Identifier\s*:\s*EXPLICIT\s*:\s*(.+)$",
    flags=re.IGNORECASE,
)
_REASSIGN_TOKEN_RE = re.compile(r"(?u)\b[^\W_][\w\-']*\b")


def _reassign_token_set(text: str) -> set[str]:
    tokens = set()
    for match in _REASSIGN_TOKEN_RE.finditer(strip_markup(text or "").lower()):
        token = match.group(0).strip("-_ '")
        if len(token) >= 3 or any(ch.isdigit() for ch in token):
            tokens.add(token)
    return tokens


def _reassign_overlap_score(query_tokens: set[str], blob_tokens: set[str]) -> int:
    """Exact tokens plus claim tokens glued inside a table cell (Blockednose)."""
    if not query_tokens or not blob_tokens:
        return 0
    score = 0
    for tok in query_tokens:
        if tok in blob_tokens:
            score += 1
            continue
        if len(tok) >= 4 and any(tok in rec and len(rec) > len(tok) for rec in blob_tokens):
            score += 1
    return score


def _chunk_alignment_blob(chunk: dict) -> str:
    return " ".join(
        part
        for part in (
            chunk.get("content_with_weight") or chunk.get("content") or "",
            str(chunk.get("identifier") or ""),
        )
        if part
    )


def _reassign_explicit_evidence_to_owner(indexed: str, prompt_chunks: list[dict], targets=None) -> str:
    """Move an EXPLICIT block onto the retrieved chunk that owns that excerpt.

    Isolated grounding sends one region per batch but still attaches the full
    page JPEG. The grounder then extracts every herb on that page and both
    blocks inherit the batch owner's ``[Evidence I]``. Remap only when the
    current owner is a visual chunk and an ``EXPLICIT:`` name+excerpt uniquely
    matches another visual chunk on the same document page. Do not invent an
    owner, do not leave the current page, and do not steal a tied match.

    `targets` (invariant 231, G21b): the indices a block may move to. The owner is found over the whole package as
    today; when it falls outside `targets` the block stays where the parser put it (logged). None = every index.
    """
    if not indexed or not prompt_chunks:
        return indexed
    allowed = None if targets is None else set(targets)
    kept_outside: list[tuple[int, int, str]] = []
    matches = list(_INDEXED_EVIDENCE_HEADER_RE.finditer(indexed))
    if not matches:
        return indexed

    visual: list[tuple[int, tuple[str, int], set[str]]] = []
    for idx, chunk in enumerate(prompt_chunks):
        if not isinstance(chunk, dict) or not chunk_is_visual_artifact(chunk):
            continue
        key = _chunk_page_key(chunk)
        if key is None:
            continue
        visual.append((idx, key, _reassign_token_set(_chunk_alignment_blob(chunk))))
    if not visual:
        return indexed

    pieces: list[str] = []
    cursor = 0
    remaps: list[tuple[int, int, str]] = []
    for pos, match in enumerate(matches):
        pieces.append(indexed[cursor:match.start()])
        header_rest = match.group(2) or ""
        try:
            current = int(match.group(1))
        except (TypeError, ValueError):
            pieces.append(match.group(0))
            cursor = match.end()
            continue
        if re.match(r"Text\s+\d+", header_rest.strip(), flags=re.IGNORECASE):
            pieces.append(match.group(0))
            cursor = match.end()
            continue
        name = ""
        ident = _EXPLICIT_IDENTIFIER_RE.search(header_rest)
        if ident:
            name = (ident.group(1) or "").strip()
        if not name:
            pieces.append(match.group(0))
            cursor = match.end()
            continue
        current_chunk = prompt_chunks[current] if 0 <= current < len(prompt_chunks) else None
        if not isinstance(current_chunk, dict) or not chunk_is_visual_artifact(current_chunk):
            pieces.append(match.group(0))
            cursor = match.end()
            continue
        owner_key = _chunk_page_key(current_chunk)
        if owner_key is None:
            pieces.append(match.group(0))
            cursor = match.end()
            continue
        end = matches[pos + 1].start() if pos + 1 < len(matches) else len(indexed)
        body = indexed[match.end():end].strip()
        query_tokens = _reassign_token_set(f"{name} {body}")
        current_score = _reassign_overlap_score(
            query_tokens, _reassign_token_set(_chunk_alignment_blob(current_chunk))
        )
        scored = []
        for idx, key, tokens in visual:
            if key != owner_key:
                continue
            score = _reassign_overlap_score(query_tokens, tokens)
            if score > 0:
                scored.append((score, idx))
        if not scored:
            pieces.append(match.group(0))
            cursor = match.end()
            continue
        scored.sort(reverse=True)
        best_score, best_idx = scored[0]
        tied = len(scored) > 1 and scored[1][0] == best_score
        if best_idx == current or tied or best_score <= current_score:
            pieces.append(match.group(0))
            cursor = match.end()
            continue
        if allowed is not None and best_idx not in allowed:
            kept_outside.append((current, best_idx, name[:80]))
            pieces.append(match.group(0))
            cursor = match.end()
            continue
        remaps.append((current, best_idx, name[:80]))
        pieces.append(re.sub(r"^\[Evidence\s+\d+", f"[Evidence {best_idx}", match.group(0), count=1))
        cursor = match.end()
    pieces.append(indexed[cursor:])
    if remaps:
        logging.info(
            "Reassigned EXPLICIT evidence off the batch owner: %s",
            "; ".join(f"{src}->{dst} ({label})" for src, dst, label in remaps),
        )
    if kept_outside:
        logging.info(
            "EXPLICIT evidence owner outside the call's carried members; kept on the batch owner (invariant 231): %s",
            "; ".join(f"{src} (owner {dst}, {label})" for src, dst, label in kept_outside),
        )
    return "".join(pieces)


# Transient-error retry bound for a single grounding batch (loop-safety only, not a
# quality knob): a provider hiccup / 429 shouldn't cost the batch's reranker-approved
# evidence. Image-count errors ("X > N") are NOT retried — they can't recover by re-sending
# the same batch — they're recorded and the batch falls back to text (Slice 2, 2026-06-22).
_GROUNDING_BATCH_RETRY_ATTEMPTS = 3

# The reply of a grounder request that outran vision_grounding_request_timeout_seconds
# (_async_multimodal_chat). Not retried by a batch: the wait already spans the model
# client's and the SDK's retries.
GROUNDING_TIMEOUT_ERROR_PREFIX = "**ERROR**: grounding request timed out after "


def _merge_grounded_parts(
    parts: list[str],
    keyed_blocks: dict[int, list[str]] | None = None,
) -> tuple[str, int]:
    """Merge grounded parts into one Stage-2 evidence string; returns (evidence, duplicates dropped).

    Each part is split at its line-start ``[Evidence N, ...]`` headers (block bodies may hold
    blank lines). Blocks are grouped by evidence index in ascending order, which is
    the rank order of the prompt chunks; within an index they keep part order. An
    exact repeat of a block under the same index is kept once. One evidence index =
    one Stage-2 unit: its blocks joined by a blank line, units joined by
    ``\n\n------\n\n`` (KNOWLEDGE_SEPARATOR).

    `keyed_blocks` (RC-127): blocks already keyed by evidence index (the stored-text fallback,
    `fallback_run_blocks`), added after the parts and never re-parsed, so a stored body that
    quotes a header literal, even at a line start, stays in its own block."""
    by_index: dict[int, list[str]] = {}
    duplicates = 0
    for part in parts:
        duplicates += _collect_indexed_blocks(part, by_index)
    for index, blocks in (keyed_blocks or {}).items():
        for block in blocks:
            duplicates += _add_indexed_block(by_index, index, block.strip())
    merged = "\n\n------\n\n".join("\n\n".join(by_index[index]) for index in sorted(by_index))
    return merged, duplicates


def _collect_indexed_blocks(part: str, by_index: dict[int, list[str]]) -> int:
    """Slice one grounded part at its ``[Evidence N, ...]`` headers into ``by_index`` (part order within an index,
    an exact repeat kept once; text before the first header dropped with a warning). Returns the repeats dropped."""
    part = part or ""
    duplicates = 0
    headers = list(_INDEXED_EVIDENCE_HEADER_RE.finditer(part))
    stray = part[:headers[0].start()] if headers else part
    if stray.strip():
        logging.warning("Grounded part text outside any evidence block dropped: %r", stray[:200])
    for pos, header in enumerate(headers):
        end = headers[pos + 1].start() if pos + 1 < len(headers) else len(part)
        duplicates += _add_indexed_block(by_index, int(header.group(1)), part[header.start():end].strip())
    return duplicates


def _add_indexed_block(by_index: dict[int, list[str]], index: int, block: str) -> int:
    """File `block` under `index` (an exact repeat kept once); returns 1 for a dropped repeat, else 0."""
    blocks = by_index.setdefault(index, [])
    if block in blocks:
        return 1
    blocks.append(block)
    return 0


def split_indexed_blocks(indexed: str) -> dict[int, str]:
    """Invariant 231 (`CallOutcome.blocks`): one grounder call's parsed ``[Evidence N, ...]`` output as one block per
    evidence index, sliced as ``_merge_grounded_parts`` slices it; a repeated index's blocks joined by a blank line."""
    by_index: dict[int, list[str]] = {}
    _collect_indexed_blocks(indexed, by_index)
    return {index: "\n\n".join(blocks) for index, blocks in by_index.items()}


def _fallback_evidence_blocks(
    chunk_indices: list[int],
    prompt_chunks: list[dict],
    *,
    query_terms: set[str] | None = None,
    max_chars_per_block: int | None = None,
) -> str:
    """Build ``[Evidence N, ...]`` blocks from reranker-approved chunks' RETRIEVED text.

    Slice 2 (2026-06-22): used when grounding a batch fails (transient error after retries,
    or the grounder returned no usable evidence) so chunks that passed retrieval+rerank
    still reach the answer instead of being silently dropped. The text is the retrieved
    chunk content (not image-grounded), labeled ``NOT_APPLICABLE``; the answer model's
    faithfulness step can still ignore any block that doesn't bear on the question.

    This string reaches the answer model, so the retrieved unit is kept whole. The
    unused excerpt kwargs stay for callers; they no longer slice answer evidence.
    """
    del query_terms, max_chars_per_block
    text_only = _text_only_chunk_indices(prompt_chunks)
    text_only_k = {idx: k for k, idx in enumerate(text_only, start=1)}
    blocks: list[str] = []
    for idx in chunk_indices:
        if not (0 <= idx < len(prompt_chunks)):
            continue
        chunk = prompt_chunks[idx]
        content = member_stored_text(chunk)
        if not content:
            continue
        blocks.append(f"{_fallback_header(idx, chunk, text_only_k)} {content}")
    return "\n\n".join(blocks)


def member_stored_text(chunk: dict) -> str:
    """A member's stored text: what the fallback renders and what the grounder's unit locator carries (invariant
    231, `member_text`)."""
    return (chunk.get("content_with_weight") or chunk.get("content") or "").strip()


def _fallback_header(idx: int, chunk: dict, text_only_k: dict[int, int]) -> str:
    if idx in text_only_k:
        return f"[Evidence {idx}, Text {text_only_k[idx]} | Identifier: NOT_APPLICABLE]"
    page = _chunk_page_num(chunk)
    if page is not None:
        return f"[Evidence {idx}, Page {page} | Identifier: NOT_APPLICABLE]"
    return f"[Evidence {idx}, Image 1 | Identifier: NOT_APPLICABLE]"


def fallback_run_blocks(
    runs: list[tuple[int, tuple[int, int]]],
    prompt_chunks: list[dict],
    *,
    member_text: dict[int, str],
    spans: dict[int, list[tuple[int, int]]],
    text_only: list[int],
) -> dict[int, list[str]]:
    """Invariant 231 (§6.3): the stored-text fallback of each `(member, [i, j))` position run, keyed by member and
    never re-parsed (a body may hold a header literal). The block is `_fallback_evidence_blocks`'s with the run's
    stored slice as its body; `text_only` is the turn's text-only list, so the header class is the one the grounder
    saw (a U-P prose member with a page spec is not text-only there)."""
    text_only_k = {idx: k for k, idx in enumerate(text_only, start=1)}
    out: dict[int, list[str]] = {}
    for m, (i, j) in runs:
        body = member_text[m][spans[m][i][0]:spans[m][j - 1][1]] if j > i else ""
        if body:
            out.setdefault(m, []).append(f"{_fallback_header(m, prompt_chunks[m], text_only_k)} {body}")
    return out


def _index_grounded_evidence(
    evidence_text: str,
    prompt_chunks: list[dict],
    *,
    source_chunk_payloads: dict[str, dict] | None = None,
    image_specs: list[dict] | None = None,
) -> str:
    """Replace ``[Image S]`` / ``[Page N]`` / ``[Text K]`` markers with
    ``[Evidence I, ...]``.

    The grounding model outputs one of three label forms:

    - ``[Image S | Page P | Identifier: STATE]`` — slot-indexed image
      reference (P3, 2026-05-21). S is the 1-based position in the
      evidence summary; P is the visible page number for display only.
      Slot indexing is robust against printed-page-vs-PDF-page drift
      because S comes from the prompt's evidence summary, not from
      whatever number happens to be visible in the page header.
    - ``[Page N | Identifier: STATE]`` — legacy/fallback image label
      (pre-P3). Mapped by page number; relies on the grounder's emitted
      page number matching the chunk's ``page_num`` metadata.
    - ``[Text K | Identifier: STATE]`` — text-only locator label (Fix B,
      2026-05-19). K is the 1-based position in the text-only chunk
      sequence.

    All three forms are rewritten to ``[Evidence I, ...]`` so the answer
    model can cite by chunk index. ``[I]`` then maps directly to
    ``prompt_chunks[I]`` regardless of modality.

    ``source_chunk_payloads`` is the same dict used by
    ``_build_prompt_image_specs``; it lets the slot map and the image
    spec builder agree on which chunks are image-eligible.
    """
    if not evidence_text or not prompt_chunks:
        return evidence_text

    # Slot S (1-based) → index in prompt_chunks. When actual image specs are
    # supplied, S is the exact image-stack position the VLM saw. Without specs,
    # keep the legacy P3 mapping where S is the image-eligible chunk slot.
    slot_to_index: list[int] = []
    slot_to_page: list[int | None] = []
    if image_specs is not None:
        for spec in image_specs:
            if not isinstance(spec, dict):
                continue
            chunk_index = _normalize_int(spec.get("chunk_index"))
            if chunk_index is None:
                continue
            slot_to_index.append(chunk_index)
            slot_to_page.append(_normalize_int(spec.get("page_num")))
    else:
        slot_to_index = _image_eligible_chunk_indices(prompt_chunks, source_chunk_payloads)
        slot_to_page = [None] * len(slot_to_index)

    page_to_index: dict[int, int] = {}
    for i, chunk in enumerate(prompt_chunks):
        page = _chunk_page_num(chunk)
        if page is not None:
            page_int = int(page)
            if page_int not in page_to_index:
                page_to_index[page_int] = i

    # K-th text-only chunk (1-based) → its index in prompt_chunks (Fix B).
    text_only_indices = _text_only_chunk_indices(prompt_chunks)

    def _replace_image(m: re.Match) -> str:
        try:
            slot = int(m.group(1))
        except (TypeError, ValueError):
            return m.group(0)
        page_part = m.group(2)
        meta = m.group(3) or ""
        meta = meta if re.search(r"\bIdentifier\s*:", meta, flags=re.IGNORECASE) else ""
        if 1 <= slot <= len(slot_to_index):
            idx = slot_to_index[slot - 1]
            spec_page = slot_to_page[slot - 1] if slot - 1 < len(slot_to_page) else None
            chunk_page = _chunk_page_num(prompt_chunks[idx]) if image_specs is None else None
            # Prefer the chunk's metadata page over the grounder-emitted
            # page for legacy chunk-slot output. For actual image-stack specs,
            # prefer the spec page: continuation images can legitimately be on
            # a different page from the selected prompt chunk.
            display_page = spec_page if spec_page is not None else (chunk_page if chunk_page is not None else page_part)
            page_clause = f", Page {display_page}" if display_page is not None else ""
            return f"[Evidence {idx}, Image {slot}{page_clause}{meta}]"
        return m.group(0)

    def _replace_page(m: re.Match) -> str:
        page_num = int(m.group(1))
        meta = m.group(2) or ""
        meta = meta if re.search(r"\bIdentifier\s*:", meta, flags=re.IGNORECASE) else ""
        idx = page_to_index.get(page_num)
        if idx is not None:
            return f"[Evidence {idx}, Page {page_num}{meta}]"
        return m.group(0)

    def _replace_text(m: re.Match) -> str:
        try:
            k = int(m.group(1))
        except (TypeError, ValueError):
            return m.group(0)
        meta = m.group(2) or ""
        meta = meta if re.search(r"\bIdentifier\s*:", meta, flags=re.IGNORECASE) else ""
        # 1-based K → 0-based position in the text-only-chunk list
        if 1 <= k <= len(text_only_indices):
            idx = text_only_indices[k - 1]
            return f"[Evidence {idx}, Text {k}{meta}]"
        return m.group(0)

    # Image-slot form takes precedence; remaining bare [Page N | ...] is
    # the pre-P3 fallback when the grounder didn't emit a slot index.
    # F10 (2026-05-22): case-insensitive "Page" match — grounders sometimes
    # mimic lowercase from the evidence-summary line format. Without this,
    # the Page group falls through to the meta group and the rewrite
    # emits a duplicate page ref.
    evidence_text = re.sub(
        r"\[Image\s+(\d+)(?:\s*\|\s*Page\s+(\d+))?(\s*\|[^\]]+)?\]",
        _replace_image,
        evidence_text,
        flags=re.IGNORECASE,
    )
    evidence_text = re.sub(
        r"\[Page\s+(\d+)(\s*\|[^\]]+)?\]",
        _replace_page,
        evidence_text,
        flags=re.IGNORECASE,
    )
    evidence_text = re.sub(
        r"\[Text\s+(\d+)(\s*\|[^\]]+)?\]",
        _replace_text,
        evidence_text,
        flags=re.IGNORECASE,
    )
    # Invariant 231 (G21b): the index path keeps today's whole-package search, passed explicitly.
    return _reassign_explicit_evidence_to_owner(evidence_text, prompt_chunks, targets=range(len(prompt_chunks)))


def _multimodal_insufficient_visible_evidence(mode: str) -> str:
    if mode == "catalog":
        return "I couldn't clearly identify relevant figures or examples in the retrieved images."
    if mode == "extraction":
        return "The relevant passage is not clearly visible in the retrieved images."
    return "The answer is not clearly visible in the retrieved images."


def _multimodal_generation_config(gen_conf: dict | None) -> dict:
    config = deepcopy(gen_conf or {})
    config.setdefault("temperature", 0.0)
    return config


def _bound_grounding_gen_conf(
    gen_conf: dict | None,
    *,
    max_completion_tokens: int | None = None,
) -> dict:
    """Apply the operator's grounder completion cap.

    Chat backends drop ``max_tokens`` in ``_clean_conf``; ``max_completion_tokens``
    survives ``ALLOWED_GEN_CONF_KEYS``. ``max_completion_tokens<=0`` or ``None``
    means send no cap (provider default). The caller supplies the operator
    value from ``vision_grounding_max_completion_tokens`` — this function
    does not invent a hidden maximum.
    """
    conf = deepcopy(gen_conf or {})
    if max_completion_tokens is None or int(max_completion_tokens) <= 0:
        conf.pop("max_completion_tokens", None)
        conf.pop("max_tokens", None)
        return conf
    bound = int(max_completion_tokens)
    conf["max_completion_tokens"] = bound
    conf["max_tokens"] = bound
    return conf


def _multimodal_grounding_failure_answer(mode: str) -> str | None:
    if mode == "extraction":
        return _multimodal_insufficient_visible_evidence(mode)
    return None


def _should_run_vision_answer_expansion(
    *,
    expansion_enabled: bool,
    multimodal_final_answer_active: bool,
    symbol_sensitive_expansion: bool,
    retrieval_visual_expansion: bool,
) -> bool:
    if not expansion_enabled or multimodal_final_answer_active:
        return False
    return symbol_sensitive_expansion or retrieval_visual_expansion


# Long-edge cap and JPEG quality used when sending page/crop images to the
# grounder. Hosted VLM endpoints (featherless, OVHcloud, etc.) commonly cap
# request bodies at 10–25 MB; full-resolution 144 DPI page images at PNG
# can each be 1–3 MB, blowing past that with ~10 images. 1280px long-edge
# at JPEG quality 75 keeps OCR-grade legibility for body text and figure
# captions while bringing per-image size down to roughly 100–250 KB.
_GROUNDER_IMAGE_LONG_EDGE = 1280
_GROUNDER_IMAGE_JPEG_QUALITY = 75


def _image_to_data_uri(image) -> str | None:
    if image is None:
        return None
    try:
        if hasattr(image, "convert") and getattr(image, "mode", "") not in ("RGB", "L"):
            image = image.convert("RGB")
        size = getattr(image, "size", None)
        if size and isinstance(size, tuple) and len(size) == 2:
            long_edge = max(size)
            if long_edge > _GROUNDER_IMAGE_LONG_EDGE and hasattr(image, "thumbnail"):
                image.thumbnail(
                    (_GROUNDER_IMAGE_LONG_EDGE, _GROUNDER_IMAGE_LONG_EDGE),
                    resample=getattr(Image, "LANCZOS", 1),
                )
    except Exception:
        # Resize is best-effort — fall through to encode whatever we have.
        pass
    with BytesIO() as buffered:
        fmt = "JPEG"
        try:
            image.save(buffered, format=fmt, quality=_GROUNDER_IMAGE_JPEG_QUALITY, optimize=True)
        except Exception:
            try:
                buffered.seek(0)
                buffered.truncate()
                fmt = "PNG"
                image.save(buffered, format=fmt)
            except Exception:
                return None
        data = base64.b64encode(buffered.getvalue()).decode("utf-8")
    return f"data:image/{fmt.lower()};base64,{data}"


async def _fetch_source_chunk_payloads_for_specs(
    chunks: list[dict],
    *,
    tenant_ids: list[str] | None,
    kb_ids: list[str] | None,
) -> dict[str, dict]:
    """Pre-fetch the source-chunk payloads referenced by these chunks.

    Returns the same payload dict the spec builder consumes. Empty dict when
    no chunk references a source. Caller can pass the result to both
    `_multimodal_image_budget(pages_per_chunk=...)` and
    `enumerate_unit_specs(payloads=...)` so the fetch happens once.
    """
    source_chunk_ids = []
    for chunk in chunks:
        source_chunk_ids.extend(_multimodal_source_chunk_ids(chunk))
    if not source_chunk_ids:
        return {}
    return await _fetch_source_chunk_fields(
        tenant_ids or [],
        kb_ids or [],
        source_chunk_ids,
        ["img_id", "display_img_id", "display_position_int", "artifact_label", "artifact_relation", "artifact_relation_ver", "page_num_int", "position_int", "content_with_weight", "source_blocks_json"],
    )


async def _fetch_page_frames(
    chunks: list[dict],
    source_chunk_payloads: dict[str, dict] | None,
    *,
    tenant_ids: list[str] | None,
    kb_ids: list[str] | None,
    query_terms: set[str] | None = None,
) -> dict[str, dict]:
    """Invariant 208: the ``vision_frame`` of every stored page image the spec builder can cut from.

    One batched read of the canonical page points (``vision::<doc>::<page>``) of the chunks' visual pages,
    continuation pages included. ``get_points_payloads`` filters neither kb nor doc, so each point is checked to
    belong to the chunk's (kb, doc); a frame is kept only for the exact image it was recorded on. Returns
    ``{page image id: frame}``; a page without a frame is absent, and the builder sends it whole.
    """
    retriever = getattr(settings, "retriever", None)
    data_store = getattr(retriever, "dataStore", None)
    if retriever is None or data_store is None or not tenant_ids or not kb_ids:
        return {}
    owners: dict[str, tuple[str, str]] = {}
    for chunk in chunks:
        doc_id, kb_id = _chunk_doc_id(chunk), _normalize_scalar(chunk.get("kb_id"))
        if not doc_id or not kb_id:
            continue
        for page in _visual_pages_for_chunk(chunk, source_chunk_payloads, query_terms=query_terms):
            page = _normalize_int(page)
            if page is not None:
                point_id = xxhash.xxh64(f"vision::{doc_id}::{page}".encode("utf-8", "surrogatepass")).hexdigest()
                owners[point_id] = (kb_id, doc_id)
    if not owners:
        return {}
    collections = await thread_pool_exec(retriever._vision_collection_names, tenant_ids, kb_ids)
    payloads = await thread_pool_exec(data_store.get_points_payloads, list(owners), collections)
    frames: dict[str, dict] = {}
    for point_id, payload in (payloads or {}).items():
        kb_id, doc_id = owners.get(str(point_id), ("", ""))
        if (_normalize_scalar(payload.get("kb_id")) or "") != kb_id or _chunk_doc_id(payload) != doc_id:
            continue
        image_id = _normalize_scalar(payload.get("img_id")) or ""
        frame = frame_for_image(payload.get(VISION_FRAME_FIELD), image_id)
        if frame is not None:
            frames[image_id] = frame
    return frames


def _pages_per_chunk(
    chunks: list[dict],
    source_chunk_payloads: dict[str, dict],
    *,
    query_terms: set[str] | None = None,
) -> list[int]:
    """Return the page count per chunk (each chunk is one evidence unit).

    A unit may span 1+ pages; this powers the multi-page-aware budget.
    """
    return [
        max(1, len(_visual_pages_for_chunk(chunk, source_chunk_payloads, query_terms=query_terms)))
        for chunk in chunks
    ]


_PAGE_IMAGE_DOC_TYPES = (FileType.PDF.value, FileType.VISUAL.value)


async def _page_image_doc_ids(doc_ids) -> set[str]:
    """The documents that have page images: ingestion renders page units for PDF and VISUAL documents only
    (`task_executor._render_vision_units`); every other type has region units only (invariant 205)."""
    doc_ids = [doc_id for doc_id in dict.fromkeys(doc_ids) if doc_id]
    if not doc_ids:
        return set()

    def _query() -> set[str]:
        with DB.connection_context():
            rows = Document.select(Document.id, Document.type).where(Document.id.in_(doc_ids))
            return {row.id for row in rows if row.type in _PAGE_IMAGE_DOC_TYPES}

    return await thread_pool_exec(_query)


async def _page_image_doc_ids_for_chunks(chunks: list[dict]) -> set[str] | None:
    """`_page_image_doc_ids` over the chunks' documents; None (derive for every document, the behaviour before
    invariant 205) when the database is unavailable, which is logged. Any other error is a bug and raises."""
    try:
        return await _page_image_doc_ids(_chunk_doc_id(chunk) for chunk in chunks)
    except PeeweeException:
        logging.warning("page-image document lookup failed; page-context ids are derived for every document", exc_info=True)
        return None


def enumerate_unit_specs(
    chunks: list[dict],
    *,
    units: list,
    page_clause: bool,
    payloads: dict[str, dict] | None,
    page_image_doc_ids: set[str] | None,
    page_frames: dict[str, dict] | None,
    query_terms: set[str] | None,
    prefer_source_chunk_crops: bool,
) -> list[dict]:
    """Invariant 231 (B2b-2a, W1): the fragmented route's complete enumeration, metadata only. Every spec is tagged
    with its `unit_id` and `members` and ordered unit-major (RFC §5); nothing is loaded here (admission and
    fragmentation decide what is sent, `grounding_waves.load_fragment_images` loads it)."""
    specs = _build_prompt_image_specs(
        chunks,
        max_images=None,
        prefer_source_chunk_crops=prefer_source_chunk_crops,
        source_chunk_payloads=payloads,
        query_terms=query_terms,
        include_chunk_indices=True,
        page_image_doc_ids=page_image_doc_ids,
        page_frames=page_frames,
        units=units,
        page_clause=page_clause,
    )
    return _glue_adjacent_region_crop_specs(specs, payloads) if specs else []


async def _prompt_image_ids(
    chunks: list[dict],
    *,
    tenant_ids: list[str] | None = None,
    kb_ids: list[str] | None = None,
    prefer_source_chunk_crops: bool = False,
    query_terms: set[str] | None = None,
    page_clause: bool = False,
) -> list[str]:
    """The preflight (invariant 231, RFC P4): a pure existence check, independent of admission and of any image
    budget. The shared enumerator stops at the first eligible spec, so a first unit larger than any budget still
    activates the path. Returns that spec's image id, or [] when none exists; an enumeration error is logged and is
    [] (today's text path). Invariant 205 gating applies here as at delivery; `page_clause` is delivery's (G1)."""
    try:
        source_chunk_payloads = {}
        if prefer_source_chunk_crops:
            source_chunk_ids = []
            for chunk in chunks:
                source_chunk_ids.extend(_multimodal_source_chunk_ids(chunk))
            source_chunk_payloads = await _fetch_source_chunk_fields(
                tenant_ids or [],
                kb_ids or [],
                source_chunk_ids,
                ["img_id", "display_img_id", "display_position_int", "artifact_label", "artifact_relation", "artifact_relation_ver", "page_num_int", "position_int", "content_with_weight", "source_blocks_json"],
            )

        specs = _build_prompt_image_specs(
            chunks,
            max_images=1,  # the short-circuit: the first eligible spec answers the question
            prefer_source_chunk_crops=prefer_source_chunk_crops,
            source_chunk_payloads=source_chunk_payloads,
            query_terms=query_terms,
            page_image_doc_ids=await _page_image_doc_ids_for_chunks(chunks) if prefer_source_chunk_crops else None,
            page_frames=await _fetch_page_frames(
                chunks, source_chunk_payloads, tenant_ids=tenant_ids, kb_ids=kb_ids, query_terms=query_terms,
            ) if prefer_source_chunk_crops else None,
            page_clause=page_clause,
        )
    except Exception:
        logging.exception("multimodal preflight enumeration failed; grounding is not activated (invariant 231)")
        return []
    return [str(spec["image_id"]) for spec in specs if spec.get("image_id")][:1]


def _is_vlm_capable(model) -> bool:
    """A model is VLM-capable if its registered model_type is image2text, or
    its factory listing tags include IMAGE2TEXT. Hybrid chat models such as
    Gemini 2.5 Pro are typed CHAT but carry the IMAGE2TEXT capability tag."""
    if model is None:
        return False
    cfg = getattr(model, "model_config", {}) or {}
    model_type = str(cfg.get("model_type") or "").lower()
    if model_type == LLMType.IMAGE2TEXT.value:
        return True
    llm_name = cfg.get("llm_name")
    if not llm_name:
        return False
    try:
        from api.db.services.llm_service import LLMService
        row = LLMService.query(llm_name=llm_name).first()
    except Exception as exc:
        logging.debug("VLM capability lookup failed for %s: %s", llm_name, exc)
        return False
    if row is None:
        return False
    tags = str(getattr(row, "tags", "") or "").upper()
    return "IMAGE2TEXT" in tags


def _resolve_grounder_model(dialog, chat_mdl):
    """Stage 1 model: VLM that extracts visible evidence from page images.

    Three-tier resolution:
      1. Per-dialog `vision_grounding_id` (explicit override).
      2. `chat_mdl` if it is VLM-capable (avoids spinning up a second model).
      3. Tenant's default IMAGE2TEXT model (`tenant.img2txt_id`).

    Returns ``None`` when no VLM is available; the caller falls back to the
    text-only answer path.
    """
    llm_setting = getattr(dialog, "llm_setting", None) or {}
    grounding_id = llm_setting.get("vision_grounding_id")
    tenant_grounding_id = llm_setting.get("tenant_vision_grounding_id")
    if grounding_id or tenant_grounding_id:
        try:
            from api.db.joint_services.tenant_model_service import get_model_config_by_id, get_text_generation_model_config_by_name
            model_config = (
                get_model_config_by_id(dialog.tenant_id, LLMType.IMAGE2TEXT, tenant_grounding_id)
                if tenant_grounding_id
                else get_text_generation_model_config_by_name(dialog.tenant_id, grounding_id)
            )
            if model_config:
                bundle = LLMBundle(dialog.tenant_id, model_config)
                # Validate the configured grounder is actually image-capable.
                # Without this check, a misconfigured text-only model (e.g.
                # DeepSeek-V3, Qwen3-A3B MoE) silently accepts the `images`
                # kwarg and produces fabricated structured output from the
                # locator text alone. Fall back to the tenant default rather
                # than honouring an invalid override.
                if _is_vlm_capable(bundle):
                    return bundle
                logging.warning(
                    "Configured vision grounder=%s for tenant %s is not VLM-capable "
                    "(model_type or factory tags do not include IMAGE2TEXT). "
                    "Falling back to tenant IMAGE2TEXT default. Update the dialog's "
                    "Vision Grounding Model to an actual VLM (e.g. Gemini 2.5 Pro, "
                    "Qwen2.5-VL, MiniCPM-V) to restore Stage 1 grounding.",
                    tenant_grounding_id or grounding_id,
                    dialog.tenant_id,
                )
        except Exception as exc:
            logging.warning(
                "vision grounder=%s lookup failed for tenant %s: %s",
                tenant_grounding_id or grounding_id,
                dialog.tenant_id,
                exc,
            )

    if _is_vlm_capable(chat_mdl):
        return chat_mdl

    try:
        model_config = get_tenant_default_model_by_type(dialog.tenant_id, LLMType.IMAGE2TEXT)
    except Exception as exc:
        logging.warning(
            "Grounder skipped: no IMAGE2TEXT default for tenant %s and chat_mdl is not VLM-capable (%s)",
            dialog.tenant_id,
            exc,
        )
        return None
    if not model_config:
        logging.warning(
            "Grounder skipped: no IMAGE2TEXT default for tenant %s and chat_mdl is not VLM-capable",
            dialog.tenant_id,
        )
        return None
    try:
        return LLMBundle(dialog.tenant_id, model_config)
    except Exception as exc:
        logging.warning(
            "Grounder skipped: failed to bind tenant IMAGE2TEXT default for tenant %s: %s",
            dialog.tenant_id,
            exc,
        )
        return None


def _resolve_answer_model(chat_mdl):
    """Stage 2 model: text-to-text answer synthesis. Always uses chat_mdl —
    the grounded evidence is plain text, so the user's chat model produces
    the final answer."""
    return chat_mdl


def _dialog_llm_type(dialog) -> str:
    llm_id = getattr(dialog, "llm_id", None)
    llm_type = TenantLLMService.llm_id2llm_type(llm_id) if llm_id else None
    return llm_type or LLMType.CHAT.value


def _model_config_matches_dialog_llm(model_config: dict | None, dialog) -> bool:
    if not model_config or not getattr(dialog, "llm_id", None):
        return False
    dialog_llm_id = str(dialog.llm_id)
    if dialog_llm_id.count("@") >= 2:
        from api.db.joint_services.tenant_model_service import split_model_name

        llm_name, _instance_name, llm_factory = split_model_name(dialog_llm_id)
    else:
        llm_name, llm_factory = TenantLLMService.split_model_name_and_factory(dialog_llm_id)
    config_name = _normalize_scalar(model_config.get("llm_name"))
    config_factory = _normalize_scalar(model_config.get("llm_factory"))
    if config_name and str(config_name) != str(llm_name):
        return False
    if llm_factory and config_factory and str(config_factory) != str(llm_factory):
        return False
    expected_type = _dialog_llm_type(dialog)
    config_type = _normalize_scalar(model_config.get("model_type"))
    if config_type and str(config_type) != str(expected_type):
        return False
    return True


def _model_config_matches_dialog_type(model_config: dict | None, dialog) -> bool:
    if not model_config:
        return False
    expected_type = _dialog_llm_type(dialog)
    config_type = _normalize_scalar(model_config.get("model_type"))
    if config_type is None:
        return False
    if str(config_type) != str(expected_type):
        return False
    return True


def _resolve_dialog_model_config(dialog) -> dict:
    llm_id = getattr(dialog, "llm_id", None)
    llm_type = _dialog_llm_type(dialog)
    resolved_by_name = None
    if llm_id:
        # 3-part refs (model@instance@provider) live in the provider-instance
        # tables; the legacy resolver cannot parse them. 1/2-part refs stay on
        # the legacy tenant_llm path.
        if str(llm_id).count("@") >= 2:
            try:
                from api.db.joint_services.tenant_model_service import get_model_config_from_provider_instance

                resolved_by_name = get_model_config_from_provider_instance(dialog.tenant_id, llm_type, llm_id)
            except Exception as exc:
                logging.warning("Dialog model lookup by llm_id failed for %s: %s", llm_id, exc)
        else:
            try:
                resolved_by_name = TenantLLMService.get_model_config(dialog.tenant_id, llm_type, llm_id)
            except Exception as exc:
                logging.warning("Dialog model lookup by llm_id failed for %s: %s", llm_id, exc)

    resolved_by_id = None
    tenant_llm_id = getattr(dialog, "tenant_llm_id", None)
    if tenant_llm_id:
        try:
            resolved_by_id = get_model_config_by_id(
                dialog.tenant_id,
                llm_type,
                str(tenant_llm_id),
            )
        except Exception as exc:
            logging.warning("Dialog model lookup by tenant_llm_id failed for %s: %s", tenant_llm_id, exc)

    if resolved_by_name and _model_config_matches_dialog_llm(resolved_by_name, dialog):
        if resolved_by_id and not _model_config_matches_dialog_llm(resolved_by_id, dialog):
            logging.warning(
                "Dialog model mismatch: preferring exact llm_id=%s over stale tenant_llm_id=%s (%s@%s type=%s)",
                llm_id,
                tenant_llm_id,
                resolved_by_id.get("llm_name", ""),
                resolved_by_id.get("llm_factory", ""),
                resolved_by_id.get("model_type", ""),
            )
        return resolved_by_name

    if _model_config_matches_dialog_type(resolved_by_id, dialog):
        if resolved_by_name and not _model_config_matches_dialog_llm(resolved_by_id, dialog):
            logging.info(
                "Dialog model binding prefers tenant_llm_id=%s (%s@%s type=%s) over stale llm_id=%s",
                tenant_llm_id,
                resolved_by_id.get("llm_name", ""),
                resolved_by_id.get("llm_factory", ""),
                resolved_by_id.get("model_type", ""),
                llm_id,
            )
        return resolved_by_id

    if resolved_by_name:
        if resolved_by_id and not _model_config_matches_dialog_type(resolved_by_id, dialog):
            logging.warning(
                "Dialog model mismatch: preferring llm_id=%s over stale tenant_llm_id=%s (%s@%s type=%s)",
                llm_id,
                tenant_llm_id,
                resolved_by_id.get("llm_name", ""),
                resolved_by_id.get("llm_factory", ""),
                resolved_by_id.get("model_type", ""),
            )
        return resolved_by_name

    if resolved_by_id:
        return resolved_by_id

    if llm_type == LLMType.IMAGE2TEXT.value:
        fallback = get_tenant_default_model_by_type(dialog.tenant_id, LLMType.IMAGE2TEXT)
    else:
        fallback = get_tenant_default_model_by_type(dialog.tenant_id, LLMType.CHAT)
    if not fallback:
        raise LookupError(f"No dialog model configured for tenant {dialog.tenant_id}")
    return fallback


def _multimodal_model_uses_chat_messages(multimodal_mdl, *, llm_type: str | None = None) -> bool:
    if llm_type and str(llm_type) != str(LLMType.IMAGE2TEXT.value):
        return True
    model_config = getattr(multimodal_mdl, "model_config", {}) or {}
    model_type = str(model_config.get("model_type", "")).lower()
    if model_type == str(LLMType.CHAT.value).lower() or model_type == "chat":
        return True
    factory = str(model_config.get("llm_factory", "")).lower()
    return factory in ("openai", "openai-api-compatible", "anthropic")


async def _async_multimodal_chat(
    multimodal_mdl,
    system_prompt: str,
    history: list[dict],
    gen_conf: dict,
    image_data_uris: list[str],
    *,
    llm_type: str | None = None,
    timeout_seconds: float | None = None,
):
    gen_conf = _llm_generation_config(gen_conf)
    multimodal_history = deepcopy(history)
    if _multimodal_model_uses_chat_messages(multimodal_mdl, llm_type=llm_type):
        factory = ((getattr(multimodal_mdl, "model_config", {}) or {}).get("llm_factory", "") or "")
        # Late import to avoid circular dependency with dialog_service.py
        from api.db.services.dialog_service import convert_last_user_msg_to_multimodal
        convert_last_user_msg_to_multimodal(multimodal_history, image_data_uris, factory)
        call = multimodal_mdl.async_chat(system_prompt, multimodal_history, gen_conf)
    else:
        call = multimodal_mdl.async_chat(system_prompt, multimodal_history, gen_conf, images=image_data_uris)
    if timeout_seconds is None:
        return await call
    # Wall clock, not the SDK's per-read httpx timeout: a trickling or silent provider
    # never trips that one, and the SDK then retries. Cancelling closes the client-side
    # request; the provider may still finish (and bill) the generation. An outside
    # cancellation is not converted: it propagates as CancelledError. Neither is a
    # TimeoutError raised inside the call: only this wait's own expiry is a timeout.
    try:
        async with asyncio.timeout(timeout_seconds) as deadline:
            return await call
    except TimeoutError:
        if not deadline.expired():
            raise
        logging.warning(
            "Grounding request timed out after %gs (vision_grounding_request_timeout_seconds); images=%d",
            timeout_seconds,
            len(image_data_uris or []),
        )
        return f"{GROUNDING_TIMEOUT_ERROR_PREFIX}{timeout_seconds:g}s"


def _should_collapse_children_to_parents(chunks: list[dict], *, prefer_vision_regions: bool) -> bool:
    return (not prefer_vision_regions) and (not _retrieval_prefers_visual_expansion(chunks))

def _visual_hits(chunks: list[dict]) -> list[dict]:
    return [
        chunk
        for chunk in (chunks or [])
        if (chunk.get("image_id") or chunk.get("expansion_image_id")) and (chunk.get("modality") == "vision" or chunk.get("vision_hit"))
    ]


def _chunk_visual_image_id(chunk: dict, *, for_expansion: bool = False, prefer_attached_region: bool = False) -> str:
    if for_expansion and prefer_attached_region:
        image_id = _normalize_scalar(chunk.get("expansion_image_id"))
        if image_id:
            return image_id
    return _normalize_scalar(
        chunk.get("display_image_id")
        or chunk.get("display_img_id")
        or chunk.get("image_id")
        or chunk.get("img_id")
        or chunk.get("chunk_id")
        or chunk.get("id")
    ) or ""


def _chunk_visual_scope_for_expansion(chunk: dict, *, prefer_attached_region: bool = False) -> str:
    if prefer_attached_region:
        scope = str(chunk.get("expansion_scope", "") or "").strip().lower()
        if scope:
            return scope
    return _chunk_visual_scope(chunk) or "page"


def _visual_hit_key(chunk: dict, *, prefer_attached_region: bool = False):
    doc_id = _normalize_scalar(chunk.get("doc_id") or chunk.get("document_id")) or ""
    page_num = _chunk_page_num(chunk)
    scope = _chunk_visual_scope_for_expansion(chunk, prefer_attached_region=prefer_attached_region)
    if scope == VISION_SCOPE_REGION:
        image_id = _chunk_visual_image_id(
            chunk,
            for_expansion=True,
            prefer_attached_region=prefer_attached_region,
        )
        return ("region", doc_id, page_num, image_id)
    return ("page", doc_id, page_num)


def _top_visual_hits_for_expansion(chunks: list[dict], limit: int = 2, *, prefer_attached_regions: bool = False) -> list[dict]:
    selected = []
    selected_keys = set()
    for chunk in _visual_hits(chunks):
        evidence_key = _visual_hit_key(chunk, prefer_attached_region=prefer_attached_regions)
        if evidence_key in selected_keys:
            continue
        doc_id = _normalize_scalar(chunk.get("doc_id") or chunk.get("document_id")) or ""
        page_num = _chunk_page_num(chunk)
        page_key = ("page", doc_id, page_num)
        scope = _chunk_visual_scope_for_expansion(chunk, prefer_attached_region=prefer_attached_regions)
        if prefer_attached_regions and scope != VISION_SCOPE_REGION and any(
            key[:3] == ("region", doc_id, page_num) for key in selected_keys
        ):
            continue
        if scope == VISION_SCOPE_REGION and page_key in selected_keys:
            for idx, existing in enumerate(selected):
                if _visual_hit_key(existing, prefer_attached_region=prefer_attached_regions) == page_key:
                    selected[idx] = chunk
                    selected_keys.remove(page_key)
                    selected_keys.add(evidence_key)
                    break
            continue
        if len(selected) >= limit:
            continue
        selected.append(chunk)
        selected_keys.add(evidence_key)
    return selected


def _retrieval_prefers_visual_expansion(chunks: list[dict], window: int = 4) -> bool:
    return bool(_top_visual_hits_for_expansion((chunks or [])[:window], limit=2))


async def expand_vision_hits(question: str, chunks: list[dict], tenant_id: str, max_hits: int = 2):
    logging.info("expand_vision_hits: %d chunks, checking for vision hits", len(chunks))
    raw_vision_hits = _visual_hits(chunks)
    if not raw_vision_hits:
        logging.info("expand_vision_hits: no vision hits found (modality/vision_hit check). chunk fields: %s",
                     [(c.get("image_id", "")[:20], c.get("modality"), c.get("vision_hit"), c.get("source_branch")) for c in chunks[:5]])
        return
    prefer_attached_regions = any(
        _chunk_visual_scope(chunk) == VISION_SCOPE_REGION
        or str(chunk.get("expansion_scope") or "").strip().lower() == VISION_SCOPE_REGION
        for chunk in raw_vision_hits[: max(max_hits * 2, 4)]
    )
    vision_hits = _top_visual_hits_for_expansion(
        raw_vision_hits,
        limit=max_hits,
        prefer_attached_regions=prefer_attached_regions,
    )
    logging.info(
        "expand_vision_hits: selected %d/%d vision hits for expansion (max_hits=%d prefer_attached_regions=%s)",
        len(vision_hits),
        len(raw_vision_hits),
        max_hits,
        prefer_attached_regions,
    )

    try:
        model_config = get_tenant_default_model_by_type(tenant_id, LLMType.IMAGE2TEXT)
    except Exception as exc:
        logging.warning("Vision answer expansion skipped: %s", exc)
        return
    if not model_config:
        logging.warning("Vision answer expansion skipped: no IMAGE2TEXT model configured for tenant %s", tenant_id)
        return
    image2text_mdl = LLMBundle(tenant_id, model_config)
    if not image2text_mdl:
        logging.warning("Vision answer expansion skipped: failed to bind IMAGE2TEXT model for tenant %s", tenant_id)
        return

    logging.info("expand_vision_hits: using IMAGE2TEXT model, expanding %d hits", len(vision_hits))
    prompt = VISION_ANSWER_EXPANSION_PROMPT.format(question=question)

    def _load_image(image_id: str):
        return id2image(image_id, partial(settings.STORAGE_IMPL.get))

    _NEGATIVE_VLM_PATTERNS = re.compile(
        r"(?i)^(EMPTY|there (is|are) no |no relevant|not found|nothing (relevant|found)|"
        r"this page (does not|doesn't) contain|I (cannot|could not|couldn't) find)",
    )

    def _clean_vision_evidence(expansion: str) -> str:
        expansion = (expansion or "").strip()
        # Discard negative/empty VLM responses — they poison the knowledge
        # and cause the chat LLM to echo "not found" even when text evidence exists.
        if _NEGATIVE_VLM_PATTERNS.match(expansion):
            return ""
        return expansion

    async def _expand_chunk(idx_label, chunk, img_id):
        image = await thread_pool_exec(_load_image, img_id)
        if image is None:
            logging.warning("expand_vision_hits: [%s] image not found: %s", idx_label, img_id)
            return
        try:
            logging.info("expand_vision_hits: [%s] calling IMAGE2TEXT describe_with_prompt", idx_label)
            expansion = await thread_pool_exec(image2text_mdl.describe_with_prompt, image, prompt)
        except Exception as exc:
            logging.warning("Vision answer expansion failed for image %s: %s", img_id, exc)
            return
        finally:
            try:
                image.close()
            except Exception:
                pass
        expansion = _clean_vision_evidence(expansion)
        if expansion:
            existing = chunk.get("content_with_weight", "") or ""
            chunk["vision_expansion"] = expansion
            logging.info(
                "expand_vision_hits: [%s] stored visual evidence (vision=%d chars, text=%d chars)",
                idx_label,
                len(expansion),
                len(existing),
            )
        else:
            logging.warning("expand_vision_hits: [%s] IMAGE2TEXT returned empty/negative evidence for %s", idx_label, img_id)

    for i, chunk in enumerate(vision_hits):
        img_id = _chunk_visual_image_id(
            chunk,
            for_expansion=True,
            prefer_attached_region=prefer_attached_regions,
        )
        logging.info("expand_vision_hits: [%d/%d] loading image %s", i + 1, len(vision_hits), img_id)
        await _expand_chunk(f"{i+1}/{len(vision_hits)}", chunk, img_id)


def _fallback_answer_markers(prompt_config: dict | None) -> list[str]:
    prompt_config = prompt_config or {}
    markers = [
        (prompt_config.get("empty_response") or "").strip(),
        "The answer you are looking for is not found in the knowledge base!",
        "The answer you are looking for is not found in the dataset!",
        "Sorry! No relevant content was found in the knowledge base!",
        "Sorry! No relevant content was found in the dataset!",
    ]
    deduped = []
    seen = set()
    for marker in markers:
        if not marker or marker in seen:
            continue
        seen.add(marker)
        deduped.append(marker)
    return deduped


def _sanitize_system_prompt(system_prompt: str, prompt_config: dict | None) -> str:
    if not system_prompt:
        return ""
    fallback_markers = [marker.lower() for marker in _fallback_answer_markers(prompt_config)]
    lines = []
    changed = False
    for line in system_prompt.splitlines():
        normalized = " ".join(line.split()).lower()
        if any(marker and marker in normalized for marker in fallback_markers) and (
            "when information is unavailable" in normalized
            or "only when no relevant information exists at all" in normalized
            or "must contain this exact sentence" in normalized
            or "response must contain this exact sentence" in normalized
            or "respond with" in normalized
        ):
            changed = True
            continue
        lines.append(line)
    cleaned = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    if changed:
        logging.info("Sanitized fallback-answer instruction from system prompt before LLM call")
    return cleaned


def _llm_generation_config(llm_setting: dict | None) -> dict:
    config = deepcopy(llm_setting or {})
    filtered = {}
    for key, value in config.items():
        key_text = str(key or "")
        if key_text.startswith("vision_"):
            continue
        if key_text.lower().endswith("enabled"):
            continue
        if value is None:
            continue
        # Invariant 195: a stored switch that is off (an API-written dialog; the web drops the key instead)
        # means the value is not sent.
        if not config.get(f"{key_text}_enabled", True):
            continue
        filtered[key] = value
    return filtered


def _marker_gap(match: re.Match, placeholder: str) -> str:
    """What replaces a run of removed fallback markers and the whitespace around it (RC-224, invariant 246).

    The strongest break of the whitespace segments in the match (before, between and after the markers) stays: a
    paragraph break, else a line break, else one space (at the start or end of the answer the caller's strip removes
    it). The indentation of the line after the run belongs to that line and is not part of the match."""
    newlines = max(segment.count("\n") for segment in match.group(0).split(placeholder))
    return "\n\n" if newlines >= 2 else "\n" if newlines else " "


def _marker_placeholder(text: str) -> str:
    """A private-use character absent from ``text``: a removed marker becomes it, so adjacent markers collapse into
    one gap and no character of the answer is mistaken for a marker (sol r2 F2)."""
    return next(ch for ch in map(chr, range(0xE000, 0xF900)) if ch not in text)


def _marker_gap_re(placeholder: str) -> re.Pattern:
    """One run of placeholders with the whitespace around it. ``(?<!\\s)`` starts the lead at the beginning of a
    whitespace run only, so the scan stays linear on long runs (sol r1 F1: a bare leading ``\\s*`` was quadratic)."""
    ph = re.escape(placeholder)
    return re.compile(r"(?P<lead>(?<!\s)\s+|)" + ph + r"(?:\s*" + ph + r")*" + r"(?P<trail>(?:[^\S\n]*\n)+|[^\S\n]*)")


def _strip_fallback_answer_text(answer: str, prompt_config: dict | None) -> str:
    """Remove fallback markers; the answer's own whitespace (paragraphs, indentation, hard breaks) is kept."""
    cleaned = answer or ""
    placeholder = _marker_placeholder(cleaned)
    for marker in _fallback_answer_markers(prompt_config):
        parts = [re.escape(part) for part in re.split(r"\s+", marker.strip()) if part]
        if not parts:
            continue
        cleaned = re.sub(r"\s*".join(parts), placeholder, cleaned, flags=re.IGNORECASE)
    if placeholder in cleaned:
        cleaned = _marker_gap_re(placeholder).sub(lambda match: _marker_gap(match, placeholder), cleaned)
    return cleaned.strip()
