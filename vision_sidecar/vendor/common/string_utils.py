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

import html as _html
import re

# HTML element names (the HTML5 element set, i.e. a spec list — NOT a domain
# wordlist). Gating tag removal on real element names is what keeps ordinary
# prose containing angle brackets ("a < b", "List<T>", "x <- y") intact: only
# `<name ...>` / `</name>` where `name` is an actual element is treated as markup.
_HTML_BLOCK_ELEMENTS = frozenset(
    """address article aside blockquote body br caption col colgroup dd details div dl dt
    fieldset figcaption figure footer form h1 h2 h3 h4 h5 h6 head header hgroup hr html li
    main nav ol p pre section table tbody td tfoot th thead tr ul""".split()
)
_HTML_INLINE_ELEMENTS = frozenset(
    """a abbr b bdi bdo button cite code data dfn em i img input kbd label mark meta object
    option output picture q rp rt ruby s samp select small span strong sub summary sup
    template textarea time u var wbr""".split()
)
HTML_ELEMENT_NAMES = _HTML_BLOCK_ELEMENTS | _HTML_INLINE_ELEMENTS

# `<tag ...>`, `</tag>`, `<tag/>` — attributes may contain anything but `>`.
# No whitespace is permitted between `<` and the element name: `< b and c >` is
# prose (browsers treat it as text too), not a `<b>` tag.
_TAG_RE = re.compile(r"</?([A-Za-z][A-Za-z0-9]*)\b[^>]*>")


def strip_markup(text: str | None, *, block_sep: str = "\n", inline_sep: str = " ") -> str:
    """Plain text of an HTML/XML fragment, for code that treats text as words.

    Table markup carries real structure and stays in the LLM prompt (the model
    reads `<table>` fine). But anything that TOKENIZES text or splits it into
    readable segments must not see markup: `table`, `tbody`, `td`, `div`,
    `class`, `colspan` would otherwise become "terms" and dilute every lexical
    overlap score, which is why HTML-heavy chunks lost to prose chunks and were
    never cited.

    Block/row boundaries become line breaks, so a one-line `<table>` becomes one
    line per row and segment splitters have something to split on. Entities are
    unescaped, whitespace collapsed. Idempotent; text with no HTML elements is
    returned unchanged (bar whitespace collapsing).
    """
    if not text:
        return ""
    raw = str(text)

    def _replace(match: re.Match) -> str:
        name = match.group(1).lower()
        if name in _HTML_BLOCK_ELEMENTS:
            return block_sep
        if name in _HTML_INLINE_ELEMENTS:
            return inline_sep
        return match.group(0)  # not an HTML element: leave it alone ("a <b" stays)

    stripped = _TAG_RE.sub(_replace, raw)
    stripped = _html.unescape(stripped)
    # Collapse runs of blank space, keeping line structure (rows stay separate).
    stripped = re.sub(r"[ \t]+", " ", stripped)
    stripped = re.sub(r"\s*\n\s*", "\n", stripped)
    stripped = re.sub(r"\n{2,}", "\n", stripped)
    return stripped.strip()


def remove_redundant_spaces(txt: str):
    """
    Remove redundant spaces around punctuation marks while preserving meaningful spaces.

    This function performs two main operations:
    1. Remove spaces after left-boundary characters (opening brackets, etc.)
    2. Remove spaces before right-boundary characters (closing brackets, punctuation, etc.)

    Args:
        txt (str): Input text to process

    Returns:
        str: Text with redundant spaces removed
    """
    # First pass: Remove spaces after left-boundary characters
    # Matches: [non-alphanumeric-and-specific-right-punctuation] + [non-space]
    # Removes spaces after characters like '(', '<', and other non-alphanumeric chars
    # Examples:
    #   "( test" → "(test"
    txt = re.sub(r"([^a-z0-9.,\)>]) +([^ ])", r"\1\2", txt, flags=re.IGNORECASE)

    # Second pass: Remove spaces before right-boundary characters
    # Matches: [non-space] + [non-alphanumeric-and-specific-left-punctuation]
    # Removes spaces before characters like non-')', non-',', non-'.', and non-alphanumeric chars
    # Examples:
    #   "world !" → "world!"
    return re.sub(r"([^ ]) +([^a-z0-9.,\(<])", r"\1\2", txt, flags=re.IGNORECASE)


def clean_markdown_block(text):
    """
    Remove Markdown code block syntax from the beginning and end of text.

    This function cleans Markdown code blocks by removing:
    - Opening ```Markdown tags (with optional whitespace and newlines)
    - Closing ``` tags (with optional whitespace and newlines)

    Args:
        text (str): Input text that may be wrapped in Markdown code blocks

    Returns:
        str: Cleaned text with Markdown code block syntax removed, and stripped of surrounding whitespace

    """
    # Remove opening ```Markdown tag with optional whitespace and newlines
    # Matches: optional whitespace + ```markdown + optional whitespace + optional newline
    text = re.sub(r"^\s*```markdown\s*\n?", "", text)

    # Remove closing ``` tag with optional whitespace and newlines
    # Matches: optional newline + optional whitespace + ``` + optional whitespace at end
    text = re.sub(r"\n?\s*```\s*$", "", text)

    # Return text with surrounding whitespace removed
    return text.strip()


def chunk_embedding_text(questions, content, artifact_label=None) -> str:
    """The text a chunk is embedded from (dense content side and model sparse):
    its questions that keep text once markup is stripped, else its content; the
    artifact label first; markup stripped; ``""`` when nothing is left. One
    definition for ingestion, the chunk routes and the sparse re-encode
    migration."""
    questions = [q for q in (questions or []) if strip_markup(str(q)).strip()]
    text = "\n".join(questions) or (content or "")
    label = str(artifact_label or "")
    if label:
        text = f"{label}\n{text}"
    # Same markup gap as rag/nlp.tokenize: embedding tbody/thead/div/span text.
    text = strip_markup(text)
    return text if text.strip() else ""


def has_evidence_text(questions, content, artifact_label=None) -> bool:
    """Whether a chunk has evidence text: ``chunk_embedding_text`` is not empty.

    This is the single rule. A chunk without evidence text carries no text
    similarity vectors (dense, sparse, text_lexical); every writer and check
    decides through this function, never through a copy of the rule."""
    return bool(chunk_embedding_text(questions, content, artifact_label))


def row_has_evidence_text(row: dict) -> bool:
    """``has_evidence_text`` of a row's own fields (questions, content, label)."""
    return has_evidence_text(row.get("question_kwd"), row.get("content_with_weight"), row.get("artifact_label"))


def is_chunk_row(row) -> bool:
    """Whether a row is a tokenized chunk: ``content_with_weight`` and
    ``content_ltks`` are both strings. Only a chunk row without evidence text is
    stored without text similarity vectors; any other row without a dense
    vector is refused by the store.

    Fork: a compiled row (``compile_kwd`` set: wiki pages, skills, navigation,
    compiled trees) is never a chunk row. ``update_wiki_page`` writes
    ``content_with_weight`` into a wiki page row without re-embedding it, so the
    rule would drop a cleared page's vectors and refuse every later edit."""
    return (isinstance(row, dict) and not row.get("compile_kwd") and isinstance(row.get("content_with_weight"), str)
            and isinstance(row.get("content_ltks"), str))


def is_content_empty(content: str) -> bool:
    return content is None or not str(content).strip()
