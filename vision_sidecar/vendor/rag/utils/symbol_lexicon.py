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

from __future__ import annotations

import json
import logging
import os
import re
from functools import lru_cache
from pathlib import Path

from common.file_utils import get_project_base_directory

# Longest single Title-Case word still treated as a possible fragment of a
# multi-word proper compound (see annotate()._is_compound_fragment): at or
# below this length a lone capitalized word next to another capitalized word
# reads as part of a compound name; longer capitalized words are usually real
# standalone mentions worth annotating.
COMPOUND_FRAGMENT_MAX_LEN = 5


def _surface_key(surface: str) -> str:
    """Normalize word casing while preserving case-significant glyph pairs."""
    # Mathematical maps distinguish one-letter glyphs such as Ω and ω. Written
    # words (ASCII or Unicode) are case-insensitive and never need duplicate
    # title/upper/lower aliases in the dataset.
    if len(surface) == 1 and not surface.isascii():
        return surface
    return surface.casefold()


_PARENTHETICAL_RE = re.compile(r"\(([^()]*)\)")


def _ambiguity_key(surface: str) -> str:
    """Key two surfaces together when only word spacing separates them.

    Romanized CJK is written both spaced and solid ("chen pi" / "chenpi"), so a
    surface that differs from another only by spacing is the same written term.
    Two concepts claiming it are as ambiguous as an exact clash and must fail
    closed together, or one herb's synonyms silently fragment across both rows
    and expansion turns lossy (see scripts/flatten_symbol_aliases.py).

    Hyphens are significant and never folded: homeopathic abbreviations
    distinguish "cocc." (Cocculus) from "coc-c." (Coccus cacti). Non-ASCII
    surfaces carry no word spacing, so they normalize as-is.

    The branch tests the CASEFOLDED key, not the raw surface: some Unicode
    characters casefold to ASCII (K U+212A -> k, ß -> ss), and branching on
    the raw surface would group "K test" and "ktest" differently depending on
    which spelling registered first — the function must be idempotent so both
    ambiguity passes (loader and runtime index) agree.
    """
    key = _surface_key(surface)
    if key.isascii():
        return re.sub(r"[ _]+", "", key)
    return key


class DomainMap:
    """Symbol mappings for a single domain (e.g. astrology, math, chemistry)."""

    __slots__ = (
        "domain",
        "primary_symbols",
        "symbol_to_name",
        "name_to_symbol",
        "aliases",
        "concept_aliases",
        "relations",
        "_compat_symbol_to_name",
        "legacy_alias_keys",
        "skip_format",
        "dropped_surfaces",
        "_vocab",
    )

    def __init__(self, domain: str, payload: dict):
        self.domain = domain
        self.primary_symbols: dict[str, str] = {}
        self.concept_aliases: dict[str, set[str]] = {}
        self.relations: tuple[dict, ...] = ()
        self._compat_symbol_to_name: dict[str, str] = {}
        self.legacy_alias_keys: set[str] = set()
        self.skip_format: frozenset[str] = frozenset(payload.get("skip_format", []))
        if "concepts" in payload:
            self._load_concepts(payload)
        else:
            self._load_compat(payload)
        self._load_relations(payload)
        self._rebuild_derived()

    def _load_concepts(self, payload: dict) -> None:
        """Load the consolidated v2 format: one row is the whole concept."""
        if payload.get("schema_version") != 2:
            raise ValueError(f"symbol map {self.domain!r}: concepts requires schema_version 2")
        mixed = [key for key in ("aliases", "name_to_symbol", "symbol_to_name") if payload.get(key)]
        if mixed:
            raise ValueError(f"symbol map {self.domain!r}: concepts cannot be mixed with legacy sections {mixed}")
        raw_concepts = payload.get("concepts")
        if not isinstance(raw_concepts, dict):
            raise ValueError(f"symbol map {self.domain!r}: concepts must be an object")

        for concept, row in raw_concepts.items():
            if not isinstance(concept, str) or not concept:
                raise ValueError(f"symbol map {self.domain!r}: concept ids must be non-empty strings")
            if not isinstance(row, dict):
                raise ValueError(f"symbol map {self.domain!r}: concept {concept!r} must be an object")
            unknown = set(row) - {"forms", "primary_symbol"}
            if unknown:
                raise ValueError(f"symbol map {self.domain!r}: concept {concept!r} has unknown fields {sorted(unknown)}")
            forms = row.get("forms", [])
            if not isinstance(forms, list) or not all(isinstance(form, str) and form for form in forms):
                raise ValueError(f"symbol map {self.domain!r}: concept {concept!r} forms must be non-empty strings")
            form_keys = [_surface_key(form) for form in forms]
            if len(form_keys) != len(set(form_keys)):
                raise ValueError(f"symbol map {self.domain!r}: concept {concept!r} has duplicate forms ignoring case")
            if _surface_key(concept) in form_keys:
                raise ValueError(f"symbol map {self.domain!r}: concept {concept!r} redundantly contains its id as a form")
            primary = row.get("primary_symbol")
            if primary is not None:
                if not isinstance(primary, str) or not primary:
                    raise ValueError(f"symbol map {self.domain!r}: concept {concept!r} primary_symbol must be a non-empty string")
                if primary != concept and primary not in forms:
                    raise ValueError(f"symbol map {self.domain!r}: concept {concept!r} primary_symbol must also appear in forms unless it equals the concept id")
                self.primary_symbols[concept] = primary
            self.concept_aliases[concept] = set(forms)

        concept_keys = {_surface_key(concept): concept for concept in raw_concepts}
        form_keys = {_surface_key(form): form for forms in self.concept_aliases.values() for form in forms}
        key_leaf_overlap = set(concept_keys) & set(form_keys)
        if key_leaf_overlap:
            overlaps = sorted({concept_keys[key] for key in key_leaf_overlap} | {form_keys[key] for key in key_leaf_overlap})
            raise ValueError(f"symbol map {self.domain!r}: forms also used as concept ids ignoring case: {overlaps}")

    def _load_compat(self, payload: dict) -> None:
        """Dual-read legacy edge lists and the transitional concept-list format."""
        raw_aliases = payload.get("aliases", {}) or {}
        raw_name_to_symbol = payload.get("name_to_symbol", {}) or {}
        raw_symbol_to_name = payload.get("symbol_to_name", {}) or {}
        if not isinstance(raw_aliases, dict):
            raise ValueError(f"symbol map {self.domain!r}: aliases must be an object")
        if not isinstance(raw_name_to_symbol, dict) or not isinstance(raw_symbol_to_name, dict):
            raise ValueError(f"symbol map {self.domain!r}: glyph maps must be objects")
        if not all(isinstance(name, str) and name and isinstance(symbol, str) and symbol for name, symbol in raw_name_to_symbol.items()):
            raise ValueError(f"symbol map {self.domain!r}: name_to_symbol must map non-empty strings")
        if not all(isinstance(symbol, str) and symbol and isinstance(name, str) and name for symbol, name in raw_symbol_to_name.items()):
            raise ValueError(f"symbol map {self.domain!r}: symbol_to_name must map non-empty strings")

        self.primary_symbols.update(raw_name_to_symbol)
        self._compat_symbol_to_name.update(raw_symbol_to_name)
        for concept in raw_name_to_symbol:
            self.concept_aliases.setdefault(concept, set())

        value_kinds = {"str" if isinstance(value, str) else "list" if isinstance(value, list) else "other" for value in raw_aliases.values()}
        if len(value_kinds) > 1 or "other" in value_kinds:
            raise ValueError(f"symbol map {self.domain!r}: aliases must be uniformly legacy strings or transitional lists")
        for key, value in raw_aliases.items():
            if not isinstance(key, str) or not key:
                raise ValueError(f"symbol map {self.domain!r}: alias/concept keys must be non-empty strings")
            if isinstance(value, str):
                if not value:
                    raise ValueError(f"symbol map {self.domain!r}: legacy alias targets must be non-empty strings")
                self.concept_aliases.setdefault(value, set()).add(key)
                self.legacy_alias_keys.add(key)
            elif isinstance(value, list) and all(isinstance(form, str) and form for form in value):
                if len(value) != len(set(value)):
                    raise ValueError(f"symbol map {self.domain!r}: concept {key!r} has duplicate forms")
                self.concept_aliases.setdefault(key, set()).update(value)
            else:
                raise ValueError(f"symbol map {self.domain!r}: aliases entries must be legacy surface->concept strings or transitional concept->[forms] lists")

    def _load_relations(self, payload: dict) -> None:
        relations = payload.get("relations", []) or []
        if not isinstance(relations, list):
            raise ValueError(f"symbol map {self.domain!r}: relations must be a list")
        for relation in relations:
            if not isinstance(relation, dict) or not all(isinstance(relation.get(key), str) and relation[key] for key in ("from", "type", "to")):
                raise ValueError(f"symbol map {self.domain!r}: malformed relation {relation!r}")
            if relation["from"] not in self.concept_aliases or relation["to"] not in self.concept_aliases:
                raise ValueError(f"symbol map {self.domain!r}: relation endpoints must name concepts: {relation!r}")
        self.relations = tuple(relations)

    def _rebuild_derived(self) -> None:
        """Derive every compatibility index from the concept rows."""
        self.name_to_symbol = dict(self.primary_symbols)

        # A concept id is a surface of its own concept (the index scans it like
        # any form), so it participates in ownership: a form that collides with
        # ANOTHER concept's id is just as ambiguous as one colliding with its form.
        form_owners: dict[str, set[str]] = {}
        for concept, forms in self.concept_aliases.items():
            form_owners.setdefault(_ambiguity_key(concept), set()).add(concept)
            for form in forms:
                form_owners.setdefault(_ambiguity_key(form), set()).add(concept)
        self.aliases = {
            form: next(iter(form_owners[_ambiguity_key(form)]))
            for forms in self.concept_aliases.values()
            for form in forms
            if len(form_owners[_ambiguity_key(form)]) == 1
        }
        # A surface two concepts both claim resolves to neither. Dropping it is
        # the fail-closed half; recording it is the other half, so a dropped
        # term surfaces as a vocabulary gap instead of a concept that silently
        # went unsearchable (consumed by rag/utils/corpus_coverage.py).
        self.dropped_surfaces = {
            surface: tuple(sorted(form_owners[_ambiguity_key(surface)]))
            for concept, forms in self.concept_aliases.items()
            for surface in (concept, *forms)
            if len(form_owners[_ambiguity_key(surface)]) > 1
        }

        symbol_owners: dict[str, set[str]] = {}
        for concept, symbol in self.primary_symbols.items():
            symbol_owners.setdefault(_surface_key(symbol), set()).add(concept)
        for symbol, concept in self._compat_symbol_to_name.items():
            symbol_owners.setdefault(_surface_key(symbol), set()).add(concept)
        # A consolidated row deliberately has no second reverse table. Every
        # non-ASCII form is therefore also a recognizable written symbol; ASCII
        # notation remains recognizable when selected as primary_symbol.
        for concept, forms in self.concept_aliases.items():
            for form in forms:
                if not form.isascii():
                    symbol_owners.setdefault(_surface_key(form), set()).add(concept)
        symbols = {*self.primary_symbols.values(), *self._compat_symbol_to_name}
        symbols.update(form for forms in self.concept_aliases.values() for form in forms if not form.isascii())
        self.symbol_to_name = {
            symbol: next(iter(symbol_owners[_surface_key(symbol)]))
            for symbol in symbols
            if len(symbol_owners[_surface_key(symbol)]) == 1
        }
        # Glyph collisions drop from symbol_to_name the same way form collisions
        # drop from aliases — record them too. On the legacy format a shared
        # glyph never appears in `forms`, so without this the runtime index
        # drops it while the vocabulary-gap report stays blind.
        self.dropped_surfaces.update({
            symbol: tuple(sorted(symbol_owners[_surface_key(symbol)]))
            for symbol in symbols
            if len(symbol_owners[_surface_key(symbol)]) > 1
        })
        if self.dropped_surfaces:
            logging.warning(
                "symbol map %r: %d ambiguous surface(s) dropped, each claimed by several concepts: %s",
                self.domain,
                len(self.dropped_surfaces),
                "; ".join(f"{form!r} -> {list(owners)}" for form, owners in sorted(self.dropped_surfaces.items())),
            )
        self._rebuild_vocab()

    def _rebuild_vocab(self) -> None:
        # Vocabulary index for domain detection: canonical ids and surface forms.
        self._vocab: frozenset[str] = frozenset({_surface_key(concept) for concept in self.concept_aliases} | {_surface_key(form) for forms in self.concept_aliases.values() for form in forms})

    def extend(self, other: "DomainMap") -> None:
        """Overlay another file for the same domain without losing ambiguity."""
        # Preserve historical overlay behavior for legacy edge-list files: an
        # explicit mounted surface->concept entry replaces the bundled target.
        # Concept rows are multi-valued by construction, so duplicate claims from
        # those rows remain visible to the ambiguity pass instead.
        for alias in other.legacy_alias_keys:
            for forms in self.concept_aliases.values():
                forms.discard(alias)
        for concept, forms in other.concept_aliases.items():
            self.concept_aliases.setdefault(concept, set()).update(forms)
        self.primary_symbols.update(other.primary_symbols)
        self._compat_symbol_to_name.update(other._compat_symbol_to_name)
        self.relations = tuple([*self.relations, *other.relations])
        self.legacy_alias_keys.update(other.legacy_alias_keys)
        self.skip_format = frozenset(self.skip_format | other.skip_format)
        self._rebuild_derived()


class SymbolLexicon:
    def __init__(self):
        self._domains: dict[str, DomainMap] = {}
        # Multi-value reverse map derived from concept rows across all domains.
        self._all_symbol_names: dict[str, set[str]] = {}
        # Flat compatibility views; active consumers use the multi-valued index.
        self._name_to_symbol: dict[str, str] = {}
        self._aliases: dict[str, str] = {}
        # R-10: map locations whose listing failed; a lexicon with any is not "every map there is".
        self.listing_errors: list[str] = []

    # ------------------------------------------------------------------
    # Backward-compatible properties for dormant modules
    # (symbol_classifier, symbol_recognizer)
    # ------------------------------------------------------------------
    @property
    def symbol_to_name(self) -> dict[str, str]:
        """Unambiguous name per symbol (backward compat for external callers)."""
        return {symbol: next(iter(names)) for symbol, names in self._all_symbol_names.items() if len(names) == 1}

    @property
    def known_symbols(self) -> frozenset[str]:
        """All recognizable symbols, including cross-domain ambiguities."""
        return frozenset(self._all_symbol_names)

    @property
    def name_to_symbol(self) -> dict[str, str]:
        return self._name_to_symbol

    @property
    def aliases(self) -> dict[str, str]:
        return self._aliases

    @property
    def _SKIP_FORMAT(self) -> frozenset[str]:
        """Union of all domains' skip_format sets (backward compat)."""
        result: set[str] = set()
        for dm in self._domains.values():
            result |= dm.skip_format
        return frozenset(result)

    # ------------------------------------------------------------------
    # Loading
    # ------------------------------------------------------------------
    def _rebuild_indexes(self):
        # Both concept views are derived from the domain maps; invalidate BOTH
        # on rebuild. Leaving the id view warm is fail-OPEN: an id an added
        # domain has just made ambiguous would keep resolving.
        for cached in (type(self)._concept_index_cached, type(self)._concept_id_index_cached):
            try:
                cached.cache_clear()
            except AttributeError:
                pass
        self._all_symbol_names = {}
        self._name_to_symbol = {}
        self._aliases = {}
        for dm in self._domains.values():
            # Preserve all symbol owners here. The public reverse view filters
            # ambiguity, while recognizers still need to know that an ambiguous
            # glyph is a symbol at all.
            for name, symbol in dm.primary_symbols.items():
                self._all_symbol_names.setdefault(symbol, set()).add(name)
            for symbol, name in dm._compat_symbol_to_name.items():
                self._all_symbol_names.setdefault(symbol, set()).add(name)
            for name, forms in dm.concept_aliases.items():
                for form in forms:
                    if not form.isascii():
                        self._all_symbol_names.setdefault(form, set()).add(name)
            self._name_to_symbol.update(dm.name_to_symbol)
            self._aliases.update(dm.aliases)

    def add_domain(self, domain: str, payload: dict):
        """Register or extend a domain's symbol map.

        Mounted symbol maps may intentionally add local vocabulary for a built-in
        domain. Treat them as overlays so omitted sections such as skip_format do
        not erase safety rules from the default map.
        """
        incoming = DomainMap(domain, payload)
        if domain in self._domains:
            self._domains[domain].extend(incoming)
        else:
            self._domains[domain] = incoming
        self._rebuild_indexes()

    def merge(self, payload: dict):
        """Backward compat: merge without explicit domain name."""
        self.add_domain(f"_unnamed_{len(self._domains)}", payload)

    # ------------------------------------------------------------------
    # Query / detection
    # ------------------------------------------------------------------
    @property
    def known_domains(self) -> set[str]:
        """Domain names that have a loaded symbol map (= each map's filename stem)."""
        return set(self._domains.keys())

    def dropped_surfaces(self, domains: set[str] | None = None) -> dict[str, tuple[str, ...]]:
        """Surfaces that resolve to nothing because several concepts claim them.

        These are written terms the map knows yet cannot expand or annotate, so
        a concept reachable by no other spelling is unsearchable while still
        looking present in the catalog. The gap analyzer reports them as
        vocabulary gaps rather than letting them read as corpus gaps.

        Drops are computed PER DOMAIN (a surface dropped in several requested
        domains gets the union of owners). A surface unique inside each map
        that only collides when several domains are active is not reported —
        the coverage consumers are single-map by contract.
        """
        active = set(domains) if domains is not None else set(self._domains)
        dropped: dict[str, tuple[str, ...]] = {}
        for domain in sorted(active):
            entry = self._domains.get(domain)
            if entry is None:
                continue
            for surface, owners in entry.dropped_surfaces.items():
                merged = set(dropped.get(surface, ())) | set(owners)
                dropped[surface] = tuple(sorted(merged))
        return dropped

    def contains_symbol(self, text: str) -> bool:
        """True when a domain glyph occurs in *text*. ASCII symbols ("p",
        "mp", "n.") must match on word boundaries or ordinary words trip the
        check ("example" contains the piano glyph "p"); non-ASCII glyphs
        (♐, ☯, 督) are safe to match verbatim."""
        text = text or ""
        for symbol in self._all_symbol_names:
            if symbol.isascii():
                # Lookarounds instead of \b: dotted symbols ("n.") end in a
                # non-word char, where a trailing \b can never match.
                if re.search(rf"(?<!\w){re.escape(symbol)}(?!\w)", text):
                    return True
            elif symbol in text:
                return True
        return False

    def detect_domains(self, text: str) -> set[str]:
        """Score text against each domain's vocabulary. Return domains with hits.

        Falls back to all domains when no vocabulary matches are found.
        """
        if not self._domains:
            return set()
        if not text:
            return set(self._domains.keys())
        tokens = set(re.split(r"\s+", text.casefold()))
        scores: dict[str, int] = {}
        for domain_name, dm in self._domains.items():
            score = len(tokens & dm._vocab)
            for symbol in dm.symbol_to_name:
                if symbol in text:
                    score += 1
            if score > 0:
                scores[domain_name] = score
        if not scores:
            return set(self._domains.keys())
        max_score = max(scores.values())
        if max_score <= 1:
            return set(scores.keys())
        return {domain_name for domain_name, score in scores.items() if score == max_score}

    @staticmethod
    def _display_name(name: str) -> str:
        if not name:
            return name
        if name.isupper():
            return name
        if len(name) <= 4 and name.upper() == name:
            return name
        return name.replace("_", " ").title()

    def format_symbols(self, text: str, domains: set[str] | None = None) -> str:
        """Replace symbols with 'Name (symbol)' using domain-specific names and skip rules.

        Domains are scored against the text; the highest-scoring domain that
        owns a symbol decides the display name and whether to skip formatting.
        If a domain skips a symbol, lower-scoring domains cannot override that
        decision (the owning domain's intent is authoritative).
        """
        if not text:
            return text

        active = domains if domains else set(self._domains.keys())

        # Score active domains against text for priority ordering
        tokens = set(re.split(r"\s+", text.casefold()))
        scored: list[tuple[int, str, DomainMap]] = []
        for domain_name in active:
            dm = self._domains.get(domain_name)
            if not dm:
                continue
            score = len(tokens & dm._vocab)
            for symbol in dm.symbol_to_name:
                if symbol in text:
                    score += 1
            scored.append((score, domain_name, dm))
        scored.sort(key=lambda t: t[0], reverse=True)

        # Build formatting map: highest-scoring domain that owns a symbol wins.
        # If that domain skips the symbol, the symbol stays unformatted.
        format_map: dict[str, str] = {}
        decided: set[str] = set()
        for _, _domain_name, dm in scored:
            for symbol, canonical_name in dm.symbol_to_name.items():
                if symbol in decided:
                    continue
                decided.add(symbol)
                if symbol in dm.skip_format:
                    continue
                format_map[symbol] = self._display_name(canonical_name)

        formatted = text
        for symbol, display_name in format_map.items():
            esc = re.escape(symbol)
            # ASCII symbols ("p", "n.", "f") must match on word boundaries, or
            # they corrupt ordinary words ("Jupiter" -> "JuPiano (p)iter").
            # Non-ASCII glyphs (♐, ☯, 督) are safe to match verbatim.
            pattern = rf"(?<!\()\b{esc}\b(?!\))" if symbol.isascii() else rf"(?<!\(){esc}(?!\))"
            formatted = re.sub(pattern, f"{display_name} ({symbol})", formatted)
        return formatted

    # ------------------------------------------------------------------
    # Phrase-aware concept matching (the symbol-map contract)
    #
    # Aliases are multi-word synonyms of ONE concept ("governing vessel",
    # "yin yang", "du mai" -> the same meridian). Token-level lookup misses
    # them, so both query expansion and answer annotation must match whole
    # phrases. Prose is scanned only for READABLE surface forms (>=3-char ASCII
    # words or CJK) — never bare short glyphs like "n."/"p"/"f", which would
    # substring-match inside ordinary words. Those glyphs still appear in the
    # bracketed annotation; they are just never used to scan text.
    # ------------------------------------------------------------------

    @staticmethod
    def _is_scannable_surface(surface: str) -> bool:
        s = (surface or "").strip()
        if not s:
            return False
        if s.isascii():
            return len(s) >= 3 and any(c.isalpha() for c in s)
        return True  # CJK / non-ASCII forms are safe to match verbatim

    def _concept_index(self, domains: frozenset[str] | None):
        # No resolved domain (None or empty) means the contract is OFF: fail
        # CLOSED with an empty index, never fall back to consulting every map.
        return self._concept_index_cached(frozenset(domains or ()))

    @lru_cache(maxsize=32)
    def _concept_index_cached(self, active: frozenset[str]):
        """Per-concept view for the active domains.

        Returns (surface_to_concept, concept_info, max_words) where
        concept_info[concept] = {glyph, display, aliases(set of readable forms)}
        and surface_to_concept maps every SCANNABLE surface form -> concept.
        """
        surface_to_concept: dict[str, str] = {}
        concept_info: dict[str, dict] = {}
        ambiguous_surfaces: set[str] = set()
        # Romanized CJK is written both spaced and solid ("chen pi" / "chenpi"),
        # so ownership is tracked per WRITTEN TERM (_ambiguity_key), not per
        # exact spelling: two concepts whose surfaces differ only by spacing
        # claim the same term and must fail closed together, or one herb's
        # synonyms fragment across both rows and expansion turns lossy.
        owners_by_written: dict[str, set[str]] = {}
        for dname in active:
            dm = self._domains.get(dname)
            if not dm:
                continue
            concepts = set(dm.concept_aliases)
            for concept in concepts:
                info = concept_info.setdefault(concept, {"glyph": None, "display": self._display_name(concept), "aliases": set()})
                glyph = dm.primary_symbols.get(concept)
                if glyph:
                    info["glyph"] = glyph
                forms = set(dm.concept_aliases.get(concept, set()))
                forms |= {concept, concept.replace("_", " ")}
                if glyph:
                    # A bare glyph in a query/text is a mention of the concept
                    # (♐ -> sagittarius) — index it as a surface (not as a
                    # readable alias: annotate() appends the glyph separately).
                    # Primary notation is explicit data, so even short ASCII
                    # glyphs ("p", "mp") are indexed; the matcher applies word
                    # boundaries and therefore cannot hit inside ordinary words.
                    # One-letter non-ASCII mathematical glyphs keep their case.
                    glyph_key = _surface_key(glyph)
                    if surface_to_concept.setdefault(glyph_key, concept) != concept:
                        ambiguous_surfaces.add(glyph_key)
                    owners_by_written.setdefault(_ambiguity_key(glyph), set()).add(concept)
                for surf in forms:
                    if not surf:
                        continue
                    info["aliases"].add(surf.replace("_", " "))
                    # Ownership is registered for EVERY form — scannability
                    # gates only index insertion. A non-scannable surface two
                    # concepts share is still ambiguous, and the bidirectional
                    # filter below must stop both concepts from EMITTING it
                    # (expand_query/glossary), not merely fail to look it up.
                    owners_by_written.setdefault(_ambiguity_key(surf), set()).add(concept)
                    if self._is_scannable_surface(surf):
                        key = _surface_key(surf)
                        if surface_to_concept.setdefault(key, concept) != concept:
                            ambiguous_surfaces.add(key)
        # AMBIGUOUS SURFACES CARRY NO INFORMATION. If one written form resolves
        # to two different concepts inside the active domains, it cannot be
        # disambiguated lexically — "shen" is the pinyin of BOTH 肾 (kidney) and
        # 神 (spirit), so annotating "calming Shen" with the kidney's aliases is
        # simply wrong half the time, and expanding a query on it retrieves the
        # wrong concept. Drop such surfaces instead of letting last-writer-wins
        # pick one. (Multi-word surfaces — "shen shu", "shen jing" — stay: they
        # are unambiguous.)
        for key in list(surface_to_concept):
            if len(owners_by_written.get(_ambiguity_key(key), ())) > 1:
                ambiguous_surfaces.add(key)
        for surface in ambiguous_surfaces:
            surface_to_concept.pop(surface, None)
        # The drop must be BIDIRECTIONAL. Removing the surface only from the
        # lookup index blocks surface -> concept (annotation of "Shen" as the
        # kidney) but leaves concept -> surface open: `expand_query` would still
        # append "shen" to a kidney query (retrieving 神/spirit chunks — the very
        # failure this rule exists to prevent), `annotate` would still list it as
        # an alias, and the GraphRAG glossary would tell the extractor that
        # "shen" means Kidney while also naming Shen a separate concept.
        for info in concept_info.values():
            aliases_by_key: dict[str, str] = {}
            for alias in sorted(info["aliases"], key=lambda value: (_surface_key(value), value != value.casefold(), value)):
                key = _surface_key(alias)
                if key not in ambiguous_surfaces and len(owners_by_written.get(_ambiguity_key(alias), ())) <= 1:
                    aliases_by_key.setdefault(key, alias)
            info["aliases"] = set(aliases_by_key.values())
            glyph = info.get("glyph")
            if glyph and (_surface_key(glyph) in ambiguous_surfaces or len(owners_by_written.get(_ambiguity_key(glyph), ())) > 1):
                info["glyph"] = None
        max_words = max((len(s.split()) for s in surface_to_concept), default=1)
        return surface_to_concept, concept_info, max_words

    def _iter_concept_hits(self, text: str, active: frozenset[str]):
        """Yield (start, end, concept) for longest-match concept surface forms
        in *text*, on word boundaries, non-overlapping."""
        surface_to_concept, _info, max_words = self._concept_index(active)
        if not surface_to_concept:
            return
        # The joined-form lookup below must not be capped by the word count of
        # SPACED surfaces (an unrelated part of the map): its window is bounded
        # by the character length of the longest unspaced ASCII surface, which
        # any spaced writing of that surface can never exceed.
        max_joined = max((len(s) for s in surface_to_concept if " " not in s and s.isascii()), default=0)
        # Word spans for ASCII n-gram assembly.
        words = [(m.start(), m.end()) for m in re.finditer(r"\w[\w.-]*", text)]
        used = [False] * len(text)

        def mark(a, b):
            for i in range(a, b):
                used[i] = True

        # Multi-word ASCII phrases first (longest first), then CJK verbatim.
        for i in range(len(words)):
            for n in range(min(max(max_words, max_joined), len(words) - i), 0, -1):
                a = words[i][0]
                b = words[i + n - 1][1]
                if used[a] or used[b - 1]:
                    continue
                phrase = text[a:b].casefold()
                concept = surface_to_concept.get(phrase) if n <= max_words else None
                if concept is None and n <= max_words:
                    # Tolerate trailing punctuation kept by the word tokenizer
                    # ("yin yang." -> "yin yang"); the alias keys have none.
                    # The >=3 floor is an ASCII calibration (don't re-match
                    # fragments like "co."); CJK terms are routinely 2 chars
                    # ("山药."), so non-ASCII trims need only 2 — single
                    # glyphs stay with the case-exact verbatim pass below.
                    trimmed = phrase.rstrip(".,;:!?)")
                    min_len = 3 if trimmed.isascii() else 2
                    if trimmed != phrase and len(trimmed) >= min_len:
                        concept = surface_to_concept.get(trimmed)
                        if concept:
                            b = a + len(trimmed)
                if concept is None and n >= 2:
                    # Compound terms are often written spaced in prose but stored
                    # unspaced in the map. Match the joined form as ONE concept so
                    # a multi-word name is not split into per-word annotations.
                    trimmed = phrase.rstrip(".,;:!?)")
                    joined = trimmed.replace(" ", "")
                    if 3 <= len(joined) <= max_joined:
                        concept = surface_to_concept.get(joined)
                        if concept:
                            b = a + len(trimmed)
                if concept:
                    mark(a, b)
                    yield a, b, concept
                    break
        # Non-ASCII (CJK/glyph) surface forms. Unicode words are case-insensitive;
        # one-letter mathematical glyph pairs remain distinct in _surface_key.
        # Matches are resolved leftmost-first, longest at the same position —
        # the ASCII pass's semantics — never by dict insertion order, or a
        # single glyph (山) could claim the span and block the compound (山药).
        candidates: list[tuple[int, int, str, str]] = []
        for surf, concept in surface_to_concept.items():
            if surf.isascii():
                continue
            flags = 0 if len(surf) == 1 else re.IGNORECASE
            for match in re.finditer(re.escape(surf), text, flags=flags):
                candidates.append((match.start(), -len(surf), surf, concept))
        for idx, neg_len, surf, concept in sorted(candidates):
            end = idx - neg_len
            if not any(used[idx:end]):
                mark(idx, end)
                yield idx, end, concept

    def expand_query(self, query: str, domains: set[str] | None = None) -> str:
        """Append concept equivalents (glyph + readable aliases) for every
        concept phrase found in *query*. Domain-scoped; returns the query
        unchanged when no domain is resolved (the contract stays OFF rather
        than consulting every map)."""
        if not query or domains is None:
            return query
        active = frozenset(domains)
        _s2c, concept_info, _mw = self._concept_index(active)
        seen = {t.casefold() for t in query.split()}
        additions: list[str] = []
        for _a, _b, concept in self._iter_concept_hits(query, active):
            info = concept_info.get(concept, {})
            candidates = []
            if info.get("glyph"):
                candidates.append(info["glyph"])
            candidates.extend(sorted(info.get("aliases", []), key=len, reverse=True))
            for cand in candidates:
                cl = cand.casefold()
                if cl not in seen:
                    seen.add(cl)
                    additions.append(cand)
        return query + " " + " ".join(additions) if additions else query

    def _glossary_line(self, concept: str, info: dict) -> str:
        canonical = info.get("display") or self._display_name(concept)
        forms = {a for a in info.get("aliases", set()) if a and a.casefold() != canonical.casefold()}
        if info.get("glyph"):
            forms.add(info["glyph"])
        if not forms:
            return ""
        return f"- {canonical}: {', '.join(sorted(forms))}"

    def domain_glossary(self, domains: set[str] | None = None, max_concepts: int = 400) -> str:
        """Full glossary of a domain's concepts and their aliases. Prefer
        `glossary_for_text` in per-chunk contexts — dumping every concept into
        an extraction prompt is expensive and noisy for concepts the text never
        mentions."""
        if domains is None:
            return ""
        active = frozenset(domains)
        _s2c, concept_info, _mw = self._concept_index(active)
        lines: list[str] = []
        for concept in sorted(concept_info):
            line = self._glossary_line(concept, concept_info[concept])
            if line:
                lines.append(line)
            if len(lines) >= max_concepts:
                break
        return "\n".join(lines)

    def glossary_for_text(self, text: str, domains: set[str] | None = None) -> str:
        """Glossary lines ONLY for concepts whose own terms actually appear in
        *text* — so GraphRAG entity extraction is told about the multi-spelling
        concepts present in THIS chunk, not the whole map. Empty when no domain
        resolves or no concept is present (the common case), so most chunks pay
        zero extra prompt tokens."""
        if not text or domains is None:
            return ""
        active = frozenset(domains)
        _s2c, concept_info, _mw = self._concept_index(active)
        seen: set[str] = set()
        lines: list[str] = []
        for _a, _b, concept in self._iter_concept_hits(text, active):
            if concept in seen:
                continue
            seen.add(concept)
            line = self._glossary_line(concept, concept_info.get(concept, {}))
            if line:
                lines.append(line)
        return "\n".join(lines)

    def query_concept_aliases(self, query: str, domains: set[str] | None = None):
        """For each concept mentioned in *query*, return
        (surface_as_written, [other alias search terms incl. glyph]).

        Used to add every alias as an equal-weight retrieval term: the caller
        weights each alias at the weight of the surface term the user typed, so
        a hit on any spelling counts as much as a hit on the original."""
        if not query or domains is None:
            return []
        active = frozenset(domains)
        _s2c, concept_info, _mw = self._concept_index(active)
        out: list[tuple[str, list[str]]] = []
        seen: set[str] = set()
        for a, b, concept in self._iter_concept_hits(query, active):
            if concept in seen:
                continue
            seen.add(concept)
            surface = query[a:b]
            info = concept_info.get(concept, {})
            aliases = set(info.get("aliases", set()))
            if info.get("glyph"):
                aliases.add(info["glyph"])
            aliases = {al for al in aliases if al and al.casefold() != surface.casefold()}
            # Canonical ids contribute both a display form ("Du Mai") and a
            # normalized form ("du mai"). They are one lexical term, not two
            # equal-weight clauses. Prefer the lowercase spelling when present;
            # evidence-aware answer annotation still preserves source casing.
            aliases_by_key: dict[str, str] = {}
            for alias in sorted(aliases, key=lambda value: (_surface_key(value), value != value.casefold(), value)):
                aliases_by_key.setdefault(_surface_key(alias), alias)
            aliases = set(aliases_by_key.values())
            if aliases:
                out.append((surface, sorted(aliases)))
        return out

    def concept_catalog(self, domains: set[str] | None = None) -> dict[str, dict]:
        """Return the resolved concept catalog for non-chat consumers.

        The corpus gap analyzer uses this instead of reparsing JSON itself, so
        consolidated concept rows and both compatibility formats have identical
        coverage semantics. Ambiguous forms have already been removed by the
        same bidirectional rule used by retrieval and GraphRAG.
        """
        if domains is None:
            return {}
        _s2c, concept_info, _mw = self._concept_index(frozenset(domains))
        return {
            concept: {
                "display": info.get("display") or self._display_name(concept),
                "aliases": tuple(sorted(info.get("aliases", set()))),
                "glyph": info.get("glyph"),
            }
            for concept, info in concept_info.items()
        }

    def canonical_concept(self, surface: str, domains: set[str] | None = None) -> str | None:
        """Resolve one complete written form to its canonical concept id.

        This is intentionally exact (apart from ASCII case): GraphRAG uses it
        after extraction to make entity identity deterministic without finding
        concept fragments inside a longer entity name. Ambiguous forms fail
        closed because they have already been removed from the compiled index.
        """
        written = (surface or "").strip()
        if not written or domains is None:
            return None
        key = _surface_key(written)
        active = frozenset(domains)
        surface_to_concept, _concept_info, _max_words = self._concept_index(active)
        # A concept id is explicit data, but a short ASCII one ("MC", "IC") is
        # not SCANNABLE, so prose scanning never indexes it. An extracted entity
        # name is a complete written form, not a fragment found inside prose, so
        # it may resolve on the id itself — otherwise a document's own "MC"
        # never collapses onto the concept "midheaven" already resolves to.
        lookup = {**self._concept_id_index(active), **surface_to_concept}
        concept = lookup.get(key)
        if concept:
            return concept
        return self._appositive_concept(written, lookup, active)

    def _concept_id_index(self, active: frozenset[str]) -> dict[str, str]:
        return self._concept_id_index_cached(active)

    @lru_cache(maxsize=32)
    def _concept_id_index_cached(self, active: frozenset[str]) -> dict[str, str]:
        """Concept ids as exact-lookup keys, under the SAME fail-closed rule the
        scan index applies: ownership is counted over every form of every active
        concept — ids, aliases and glyphs alike — so an id another concept also
        writes ("earth" is astrology's planet AND a TCM element's alias) carries
        no information and resolves to nothing. Ownership is per (domain,
        concept): one id string reused by two maps names two different things
        (math's ξ and TCM's 細 are both "xi"), so it fails closed too."""
        by_key: dict[str, str] = {}
        owners: dict[str, set[tuple[str, str]]] = {}
        for dname in active:
            dm = self._domains.get(dname)
            if not dm:
                continue
            for concept, aliases in dm.concept_aliases.items():
                ids = {concept, concept.replace("_", " ")}
                for form in ids:
                    by_key.setdefault(_surface_key(form), concept)
                glyph = dm.primary_symbols.get(concept)
                for form in ids | set(aliases) | ({glyph} if glyph else set()):
                    owners.setdefault(_ambiguity_key(form), set()).add((dname, concept))
        return {key: concept for key, concept in by_key.items() if len(owners.get(_ambiguity_key(key), ())) <= 1}

    def _appositive_concept(self, written: str, surface_to_concept: dict[str, str], active: frozenset[str]) -> str | None:
        """Resolve a name an extractor glossed with its own alias.

        Models routinely write the apposition "ASCENDANT (ASC)" or "SQUARE (90°
        ASPECT)" instead of a bare name; exact lookup misses those, so the same
        concept enters the graph as several nodes. The head outside the
        parentheses is the entity and must resolve on its own — a parenthetical
        is only a gloss, so it may repeat the concept or name nothing the map
        knows. A parenthetical that MENTIONS a different concept fails closed:
        it is a qualifier, not a gloss ("SUN (LEO, 5TH HOUSE)"), and collapsing
        it would merge two entities. Mention detection is a safety check on the
        parenthetical alone, never identity resolution, so the no-fragment
        contract on the entity name itself still holds.
        """
        parts = _PARENTHETICAL_RE.findall(written)
        if not parts:
            return None
        head = _PARENTHETICAL_RE.sub(" ", written).strip()
        concept = surface_to_concept.get(_surface_key(head)) if head else None
        if not concept:
            return None
        for part in parts:
            part = part.strip()
            if not part:
                continue
            exact = surface_to_concept.get(_surface_key(part))
            if exact and exact != concept:
                return None
            if any(mentioned != concept for _start, _end, mentioned in self._iter_concept_hits(part, active)):
                return None
        return concept

    def canonical_display_name(self, surface: str, domains: set[str] | None = None) -> str | None:
        """Resolve a form to the display spelling used as a GraphRAG node id."""
        concept = self.canonical_concept(surface, domains)
        return self._display_name(concept) if concept else None

    def concept_forms_in_text(self, text: str, domains: set[str] | None = None) -> dict[str, tuple[str, ...]]:
        """Forms actually written in *text*, grouped by resolved concept.

        Order follows first appearance in the evidence. This is deliberately
        narrower than ``concepts_in_text``: answer annotation must expose only
        aliases supported by the selected/cited evidence, not arbitrary forms
        that happen to exist elsewhere in the map.
        """
        if not text or domains is None:
            return {}
        active = frozenset(domains)
        forms: dict[str, list[str]] = {}
        seen: dict[str, set[str]] = {}
        for a, b, concept in self._iter_concept_hits(text, active):
            surface = text[a:b].strip()
            if not surface:
                continue
            key = _surface_key(surface)
            concept_seen = seen.setdefault(concept, set())
            if key in concept_seen:
                continue
            concept_seen.add(key)
            forms.setdefault(concept, []).append(surface)
        return {concept: tuple(items) for concept, items in forms.items()}

    def concepts_in_text(self, text: str, domains: set[str] | None = None) -> frozenset[str]:
        """Concepts (canonical names) whose surface forms appear in *text*.
        Empty when no domain is resolved."""
        return frozenset(self.concept_forms_in_text(text, domains))

    def annotate(
        self,
        text: str,
        domains: set[str] | None = None,
        max_aliases: int = 2,
        allowed_concepts: frozenset[str] | set[str] | None = None,
        evidence_forms_by_concept: dict[str, tuple[str, ...] | list[str]] | None = None,
    ) -> str:
        """Annotate the FIRST mention of each concept with its other forms:
        "governing vessel" -> "governing vessel (Du Mai, 督脉)". Anchors on the
        term as written (never replaces it), word-boundary safe, domain-scoped.
        Returns text unchanged when no domain is resolved.

        When *evidence_forms_by_concept* is given, only forms actually present
        in the selected/cited evidence may be emitted. This is stronger than
        *allowed_concepts*, which scopes the concept but can still choose an
        arbitrary map alias. The original answer surface always remains the
        anchor; annotation never rewrites model prose."""
        if not text or domains is None:
            return text
        active = frozenset(domains)
        _s2c, concept_info, _mw = self._concept_index(active)

        def _is_compound_fragment(a: int, b: int) -> bool:
            """A short single Title-Case word flanked by another Title-Case word
            is almost certainly part of a multi-word proper compound the map did
            not match as a whole; annotating just the fragment would bind it to
            the wrong concept, so skip it. Lowercase common-noun mentions and
            multi-word matches are unaffected."""
            surface = text[a:b]
            if " " in surface or len(surface) > COMPOUND_FRAGMENT_MAX_LEN or not surface.isascii() or not surface[:1].isupper():
                return False
            nxt = re.match(r"\s+([A-Z][a-z]+)", text[b:])
            prev = re.search(r"([A-Z][a-z]+)\s+$", text[:a])
            return bool(nxt or prev)

        # Collect first hit per concept, then insert right-to-left so offsets hold.
        first: dict[str, tuple[int, int]] = {}
        for a, b, concept in self._iter_concept_hits(text, active):
            if concept in first or _is_compound_fragment(a, b):
                continue
            if allowed_concepts is not None and concept not in allowed_concepts:
                continue
            if evidence_forms_by_concept is not None and concept not in evidence_forms_by_concept:
                continue
            first[concept] = (a, b)
        def _parenthetical_at(a: int, b: int) -> tuple[int, str, bool] | None:
            """The parenthetical directly after the hit, or the one directly enclosing it: (position of its
            closing paren, its text, enclosing?)."""
            # An emphasis closer may sit between the hit and the paren: `**Fu Ling** (Poria)`, `(**Neiguan**)`.
            after = re.match(r"(?:[ \t]*(?:\*{1,2}|_{1,2}))?[ \t]*\(([^()]*)\)", text[b:])
            if after:
                return b + after.end() - 1, after.group(1), False
            closing = re.match(r"(?:[ \t]*(?:\*{1,2}|_{1,2}))?[ \t]*\)", text[b:])
            opening = text.rfind("(", 0, a)
            if closing and opening >= 0 and ")" not in text[opening:a] and "\n" not in text[opening:a]:
                close_at = b + closing.end() - 1
                return close_at, text[opening + 1:close_at], True
            return None

        inserts: list[tuple[int, str]] = []
        for concept, (a, b) in first.items():
            info = concept_info.get(concept, {})
            surface = text[a:b]
            surface_key = _ambiguity_key(surface)
            glyph = info.get("glyph")
            if evidence_forms_by_concept is None:
                candidates = sorted(info.get("aliases", []), key=len, reverse=True)
                attested_glyph = glyph
            else:
                candidates = list(evidence_forms_by_concept.get(concept, ()))
                attested_glyph = next(
                    (candidate for candidate in candidates if glyph and candidate == glyph),
                    None,
                )

            # A form the adjacent or enclosing parenthetical already shows is not repeated (dropped before the alias
            # cap, so it never takes a slot), and the rest joins that parenthetical instead of stacking or nesting a
            # second one; a dose or cross-reference parenthetical that shows none of them keeps a separate
            # annotation (invariant 234, D2).
            parenthetical = _parenthetical_at(a, b)
            shown_keys: set[str] = set()
            if parenthetical:
                shown_keys = {
                    _ambiguity_key(part.strip()) for part in re.split(r"[,;]", parenthetical[1]) if part.strip()
                }
            matched_shown = False

            # Aliases compare by `_ambiguity_key`, which folds word spacing: an OCR-spaced spelling of the answer's
            # own surface ("Ye Jiao T eng") is the same written term, not an alias (invariant 234, D4).
            extras: list[str] = []
            seen_extras: set[str] = set()
            for alias in candidates:
                if not isinstance(alias, str) or not alias or alias == attested_glyph:
                    continue
                alias_key = _ambiguity_key(alias)
                if alias_key in shown_keys:
                    matched_shown = True
                    continue
                if alias_key != surface_key and alias_key not in surface_key:
                    if alias_key in seen_extras:
                        continue
                    seen_extras.add(alias_key)
                    extras.append(alias)
            extras = extras[:max_aliases]
            if attested_glyph and attested_glyph != surface:
                if _ambiguity_key(attested_glyph) in shown_keys:
                    matched_shown = True
                else:
                    extras.append(attested_glyph)
            if parenthetical and (parenthetical[2] or matched_shown):
                if extras:
                    inserts.append((parenthetical[0], ", " + ", ".join(extras)))
                continue
            if extras:
                inserts.append((b, " (" + ", ".join(extras) + ")"))
        for pos, frag in sorted(inserts, key=lambda t: t[0], reverse=True):
            text = text[:pos] + frag + text[pos:]
        return text

    def expand_term(self, term: str, domains: set[str] | None = None) -> set[str]:
        """Expand a term to equivalent symbols/names.

        When *domains* is None, expands across all loaded domains (broad retrieval).
        When *domains* is given, only those domains' maps are consulted.
        """
        original = (term or "").strip()
        if not original:
            return set()

        if domains is None:
            # Resolve each domain independently. The same glyph can legitimately
            # mean different things in different domains (△ = trine/triangle),
            # while ambiguity *inside* a domain still fails closed.
            results = {_surface_key(original)}
            for domain in self._domains:
                results.update(self._expand_term_scoped(original, frozenset({domain})))
            return results
        return self._expand_term_scoped(original, frozenset(domains))

    def _expand_term_scoped(self, original: str, active: frozenset[str]) -> set[str]:
        normalized = _surface_key(original)
        results: set[str] = {normalized}
        surface_to_concept, concept_info, _max_words = self._concept_index(active)
        concept = surface_to_concept.get(normalized)
        if concept is None:
            return results
        info = concept_info.get(concept, {})
        results.add(concept)
        results.add(info.get("display") or self._display_name(concept))
        results.update(info.get("aliases", set()))
        if info.get("glyph"):
            results.add(info["glyph"])
        return {item for item in results if item}


def _default_symbol_map_dir() -> Path:
    return Path(get_project_base_directory()) / "rag" / "res" / "symbol_maps"


def list_symbol_map_files(directory: Path, missing_ok: bool = True) -> list[Path]:
    """The ``*.json`` entries of one symbol-map directory, sorted by name (what ``sorted(glob("*.json"))`` gave).

    A missing directory has none when ``missing_ok``. Any other listing error raises (a file raises
    ``NotADirectoryError``): ``Path.glob`` answers ``[]`` for a directory it cannot read, and ``Path.is_dir``
    answers False for a symlink loop, which read as "no map" (R-10)."""
    try:
        with os.scandir(directory) as entries:
            names = sorted(entry.name for entry in entries if entry.name.endswith(".json"))
    except FileNotFoundError:
        if missing_ok:
            return []
        raise
    return [directory / name for name in names]


def _iter_symbol_map_paths() -> tuple[list[Path], list[str]]:
    """The map files to load, and the locations whose listing failed (logged; R-10)."""
    paths: list[Path] = []
    errors: list[str] = []

    def _list(directory: Path) -> None:
        try:
            paths.extend(list_symbol_map_files(directory))
        except OSError as exc:
            logging.error("Symbol map directory %s could not be listed: %s", directory, exc)
            errors.append(f"{directory}: {exc}")

    _list(_default_symbol_map_dir())

    extra_paths = os.environ.get("RAGFLOW_SYMBOL_MAP_PATHS", "")
    for raw_path in extra_paths.split(os.pathsep):
        raw_path = raw_path.strip()
        if not raw_path:
            continue
        path = Path(raw_path)
        try:
            # A configured location is listed, not probed with is_dir (False for a symlink loop or a missing path).
            paths.extend(list_symbol_map_files(path, missing_ok=False))
            continue
        except NotADirectoryError as exc:
            if path.is_file():
                paths.append(path)  # one map file named directly
                continue
            error = exc  # a component of the path is not a directory
        except OSError as exc:
            error = exc
        logging.error("Symbol map path %s could not be listed: %s", path, error)
        errors.append(f"{path}: {error}")

    deduped: list[Path] = []
    seen = set()
    for path in paths:
        resolved = str(path.resolve())
        if resolved in seen:
            continue
        seen.add(resolved)
        deduped.append(path)
    return deduped, errors


@lru_cache(maxsize=1)
def get_symbol_lexicon() -> SymbolLexicon:
    lexicon = SymbolLexicon()
    # R-10: the locations that could not be listed travel with the lexicon (loaded once per process, as every map
    # change already needs a restart), so a reader can tell "no such map" from "maps not read".
    paths, lexicon.listing_errors = _iter_symbol_map_paths()
    for path in paths:
        try:
            with open(path, "r", encoding="utf-8") as f:
                payload = json.load(f)
            domain = path.stem
            lexicon.add_domain(domain, payload)
        except Exception as exc:
            logging.warning("Failed to load symbol map %s: %s", path, exc)
    return lexicon
