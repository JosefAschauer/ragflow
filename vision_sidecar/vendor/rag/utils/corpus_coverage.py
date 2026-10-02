"""Shared symbol-map probe mechanics for corpus coverage analysis."""

from __future__ import annotations

import json
import re
from pathlib import Path

from rag.utils.symbol_lexicon import SymbolLexicon


def _humanize(name: str) -> str:
    return name.replace("_", " ").strip()


def load_symbol_map_vocabulary_gaps(vocab_path: Path) -> dict[str, tuple[str, ...]]:
    """Surfaces the map knows but cannot resolve, because several concepts claim them.

    A dropped surface is a gap in the *vocabulary*, not in the corpus: the term
    is unsearchable no matter what the corpus holds, and a concept reachable by
    no other spelling scores as missing for a reason no amount of ingestion can
    fix. Reported separately so the two are never read as the same finding.
    """
    data = json.loads(vocab_path.read_text(encoding="utf-8"))
    domain = vocab_path.stem
    lexicon = SymbolLexicon()
    lexicon.add_domain(domain, data)
    return lexicon.dropped_surfaces({domain})


def load_symbol_map_probes(vocab_path: Path) -> list[dict]:
    """Compile one probe per concept from every unambiguous equivalent form."""
    data = json.loads(vocab_path.read_text(encoding="utf-8"))
    domain = vocab_path.stem
    lexicon = SymbolLexicon()
    lexicon.add_domain(domain, data)
    catalog = lexicon.concept_catalog({domain})

    probes = []
    for name, info in sorted(catalog.items()):
        human = str(info.get("display") or _humanize(name)).strip()
        forms = [human, *info.get("aliases", ())]
        glyph = info.get("glyph")
        if isinstance(glyph, str) and glyph.strip():
            forms.append(glyph.strip())

        # Case variants are the same form. Keep the first data spelling and
        # query native scripts and short notation too: excluding either makes
        # OR-presence depend on which writing system the corpus happened to use.
        unique_forms: dict[str, str] = {}
        for form in forms:
            if not isinstance(form, str) or not form.strip():
                continue
            written = _humanize(form.strip())
            unique_forms.setdefault(written.casefold(), written)

        # More specific phrases go first only to find covered concepts sooner;
        # callers must attempt the whole list unless an explicit operational cap
        # is configured.
        queries = sorted(unique_forms.values(), key=lambda value: (len(value.split()), len(value)), reverse=True)
        probes.append({"concept": name, "queries": queries, "terms": queries.copy()})
    return probes


def select_symbol_map(domains: set[str] | None, available: dict[str, Path]) -> tuple[str | None, str]:
    """Pick the dataset's own symbol map from its resolved domains.

    Returns ``(map_name, "")`` on success, ``(None, reason)`` otherwise.
    Mirrors the chat contract: no resolved domain means the symbol contract
    is OFF for this dataset — never "probe every map"; several resolved
    domains need an explicit operator choice.
    """
    candidates = sorted(domain for domain in (domains or set()) if domain in available)
    if len(candidates) == 1:
        return candidates[0], ""
    if not candidates:
        return None, (
            "No symbol map resolves for this dataset. Set the dataset's "
            "parser_config.symbol_domain, name the dataset after a map, or "
            f"apply a 'domain' meta field. Available maps: {sorted(available)}"
        )
    return None, f"Dataset resolves multiple symbol domains {candidates}; pass an explicit symbol_map."


def probe_queries(probe: dict, max_queries: int = 0) -> list[str]:
    """Return every equivalent query unless an operator explicitly caps it."""
    queries = probe["queries"]
    return queries[:max_queries] if max_queries > 0 else queries


def chunk_branch(chunk: dict) -> str:
    """Name the retrieval branch a fused chunk came from.

    The Dealer stamps ``source_branch`` during fusion ("text", "vision",
    "vision+text", sparse sources); the REST serializer passes the field
    through unchanged, so both the in-process and HTTP probes see it.
    ``modality`` is the fallback for vision chunks from older fusion paths;
    absent both, the chunk predates branch stamping and is text-branch.
    """
    branch = str(chunk.get("source_branch") or "").strip()
    if branch:
        return branch
    if str(chunk.get("modality") or "").strip() == "vision":
        return "vision"
    return "text"


def ground_rank(chunks: list[dict], terms: list[str]) -> tuple[int, str, str]:
    """Return (rank, term, branch) of the first chunk containing any
    equivalent form, case-insensitively; (0, "", "") when none does."""
    for rank, chunk in enumerate(chunks, start=1):
        content = ""
        for key in ("content_with_weight", "content", "content_ltks"):
            value = chunk.get(key)
            if isinstance(value, str) and value:
                content = value
                break
        folded = content.casefold()
        for term in terms:
            needle = term.casefold()
            if term.isascii():
                matched = re.search(rf"(?<!\w){re.escape(needle)}(?!\w)", folded) is not None
            elif len(term) == 1:
                # Ω/ω can be distinct mathematical concepts; CJK glyphs have
                # no case, so exact matching is correct for both categories.
                matched = term in content
            else:
                matched = needle in folded
            if matched:
                return rank, term, chunk_branch(chunk)
    return 0, "", ""
