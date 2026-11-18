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
"""Invariant 231: a section group is ONE evidence unit (RFC `rfc_section_evidence_unit.md` §2-§3).

A unit is an ordered set of package positions: the members of one section-group manifest (contiguous by
assembly), or one chunk. Within a turn a member is addressed by its package index; across turns by its chunk
id; the persisted `SECTION_GROUP_KEY` is only the next turn's membership map, never a unit.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Callable

from rag.utils.sections import SECTION_GROUP_KEY, chunk_id

SCORE_KEYS = ("similarity", "vector_similarity", "term_similarity")
NOT_SENT = "unit:not_sent"
_BLOCK_ID = re.compile(r"\s*ID:\s*(\d+)")
_SEPARATOR = "\n\n------\n\n"  # KNOWLEDGE_SEPARATOR (rag/prompts/generator.py), joining packed blocks


@dataclass(frozen=True)
class EvidenceUnit:
    id: str
    kind: str                      # "selected" | "routed" | "overlap" | "singleton"
    indices: tuple[int, ...]       # package positions, in package order
    member_ids: tuple[str, ...]
    expected_ids: tuple[str, ...]  # the invariant 201 span (completeness only)
    rank: int                      # ordinal in package order (invariant 163: rank order is package order)
    score: float | None
    scored: bool

    @property
    def is_group(self) -> bool:
        return self.kind != "singleton"


def best_signal(chunk: dict) -> float | None:
    """The max of the retrieval signals `relevance_sized_region_budget` reads; None when the chunk carries none."""
    best = None
    for key in SCORE_KEYS:
        try:
            value = float(chunk.get(key))
        except (TypeError, ValueError):
            continue
        best = value if best is None or value > best else best
    return best


def ranked_score(candidates: list[dict], member_ids) -> tuple[float | None, str | None]:
    """RFC §3: the maximum best signal over the RANKED candidates whose chunk id is a member the unit owns, and
    the chunk id that gave it. Read from the candidate list, so a member substituted by a stored row keeps it.
    A prior copy (`score_provenance: "prior"`, S-D) carries no current-turn score, as in `_singleton`."""
    owned = set(member_ids)
    score, by = None, None
    for chunk in candidates:
        cid = chunk_id(chunk)
        if cid not in owned or chunk.get("score_provenance") == "prior":
            continue
        signal = best_signal(chunk)
        if signal is not None and (score is None or signal > score):
            score, by = signal, cid
    return score, by


def _singleton(index: int, chunk: dict, rank: int) -> EvidenceUnit:
    cid = chunk_id(chunk)
    score = None if chunk.get("score_provenance") == "prior" else best_signal(chunk)
    return EvidenceUnit(id=cid or f"index:{index}", kind="singleton", indices=(index,), member_ids=(cid,),
                        expected_ids=(cid,), rank=rank, score=score, scored=score is not None)


def evidence_units(package: list[dict], manifests: list[dict] | None) -> list[EvidenceUnit]:
    """One unit per manifest (its members' package positions), one per other chunk, in package order.

    Failure state (D2): members that are not contiguous degrade to singletons, logged `unit:non_contiguous`
    at error level. Assembly appends members contiguously, so this is a guard against a later package
    mutation; re-forming the unit would reorder the package (invariant 163).
    """
    position = {}
    for index, chunk in enumerate(package):
        position.setdefault(chunk_id(chunk), index)
    group_at: dict[int, tuple[dict, tuple[int, ...]]] = {}
    claimed: set[int] = set()
    for manifest in manifests or []:
        indices = tuple(sorted({position[m] for m in manifest.get("members") or [] if m in position}))
        if not indices:
            continue
        if indices != tuple(range(indices[0], indices[-1] + 1)):
            logging.error("unit:non_contiguous: section group %s members at package positions %s; kept as "
                          "singletons (invariant 231)", manifest["id"], list(indices))
            continue
        if claimed.intersection(indices):
            # assembly places every chunk once, so two manifests never share a member; refused, never looped on
            logging.error("unit:overlapping: section group %s members at package positions %s already belong to "
                          "another unit; not formed (invariant 231)", manifest["id"], list(indices))
            continue
        claimed.update(indices)
        group_at[indices[0]] = (manifest, indices)
    units: list[EvidenceUnit] = []
    index = 0
    while index < len(package):
        if index not in group_at:
            units.append(_singleton(index, package[index], len(units)))
            index += 1
            continue
        manifest, indices = group_at[index]
        kind = "routed" if manifest.get("routed") else ("selected" if manifest.get("anchor") else "overlap")
        score = manifest.get("ranked_score")
        units.append(EvidenceUnit(
            id=str(manifest["id"]), kind=kind, indices=indices,
            member_ids=tuple(chunk_id(package[i]) for i in indices),
            expected_ids=tuple(manifest.get("expected") or ()), rank=len(units),
            score=score, scored=score is not None))
        index = indices[-1] + 1
    return units


def unit_of(units: list[EvidenceUnit], index: int) -> EvidenceUnit | None:
    return next((u for u in units if index in u.indices), None)


def qualifying_units(units: list[EvidenceUnit], *, ceiling: int, min_relative: float) -> int:
    """Relevance sizing (G6a) over units, RFC §3: top score and threshold over SCORED units only; every unscored
    unit qualifies (it qualifies by its tag); the ceiling clamps; all units unscored → the ceiling."""
    ceiling = max(1, ceiling)
    scored = [u.score for u in units if u.scored]
    top = max(scored) if scored else 0.0
    if top <= 0.0:
        return ceiling
    threshold = top * max(0.0, min(min_relative, 1.0))
    qualifying = sum(1 for u in units if not u.scored or u.score >= threshold)
    return max(1, min(qualifying, ceiling))


def unit_key_runs(selected_chunks: list[dict]) -> list[list[str]]:
    """Persisted membership (RFC §2): consecutive chunks of `selected_chunks` sharing one `SECTION_GROUP_KEY`, in
    stored order; every other chunk is a run of its own. Input to the next turn's membership map (S-D)."""
    runs: list[list[str]] = []
    previous_key = None
    for chunk in selected_chunks or []:
        key = chunk.get(SECTION_GROUP_KEY)
        if key and key == previous_key:
            runs[-1].append(chunk_id(chunk))
        else:
            runs.append([chunk_id(chunk)])
        previous_key = key
    return runs


def membership_map(selected_chunks: list[dict]) -> tuple[dict[str, list[str]], dict[str, str]]:
    """S-D (D0): the next turn's membership map from the persisted `selected_chunks`, keyed by the
    `SECTION_GROUP_KEY` VALUE, not by adjacency (a merge can put a fresh chunk between a unit's prior members).
    Returns `(prior_units, member_of)`: each key's chunk ids in stored order, and chunk id → key. A side map,
    never written onto a chunk; a chunk without a key (a ledger reconstruction included) is its own unit."""
    prior: dict[str, list[str]] = {}
    member_of: dict[str, str] = {}
    for chunk in selected_chunks or []:
        key = chunk.get(SECTION_GROUP_KEY) if isinstance(chunk, dict) else None
        cid = chunk_id(chunk) if isinstance(chunk, dict) else ""
        if not key or not cid:
            continue
        member_of.setdefault(cid, str(key))
        prior.setdefault(str(key), [])
        if cid not in prior[str(key)]:
            prior[str(key)].append(cid)
    return prior, member_of


def join_grounded_block(ledger, selected_chunks: list[dict], evidence_index: int) -> list[str] | str:
    """A grounded block's `[Evidence N]` is a package (ledger) index; `selected_chunks` is the compacted persisted
    list. Join through the ledger's chunk id, never by position: returns the persisted unit (its key run) that
    holds the chunk, or "unmapped"."""
    record = next((r for r in getattr(ledger, "records", ()) if r.index == evidence_index), None)
    if record is None or not record.chunk_id:
        return "unmapped"
    for run in unit_key_runs(selected_chunks):
        if record.chunk_id in run:
            return run
    return "unmapped"


_EVIDENCE_INDEX = re.compile(r"\[Evidence\s+(\d+)")
_TRAILING_RULE = re.compile(r"\s*-{6}\s*$")  # the knowledge separator's rule left at a block's end


def block_evidence_index(block: str) -> int | None:
    match = _EVIDENCE_INDEX.search(block or "")
    return int(match.group(1)) if match else None


def unit_index_map(units: list[EvidenceUnit]) -> dict[int, str]:
    return {i: u.id for u in units for i in u.indices}


def window_units(blocks: list[str], unit_of_index: dict[int, str]) -> tuple[list[str], list[str]]:
    """G26 (S-C C2d): consecutive `[Evidence N]` blocks of one unit joined with the knowledge separator into ONE
    partition unit, so a section group packs into answer windows as a whole (W5 orders blocks by index, so a unit's
    blocks are adjacent). An unnumbered or unmapped block stays its own unit. Returns the partition units and their
    unit ids; with no group in the package the units are the blocks themselves, byte for byte."""
    texts: list[str] = []
    ids: list[str] = []
    for pos, block in enumerate(blocks):
        index = block_evidence_index(block)
        unit_id = unit_of_index.get(index) if index is not None else None
        if unit_id is not None and ids and ids[-1] == unit_id:
            texts[-1] = f"{texts[-1]}{_SEPARATOR}{block}"
            continue
        texts.append(block)
        ids.append(unit_id if unit_id is not None else f"block:{pos}")
    return texts, ids


def prior_units(used_excerpts: str, ledger, selected_chunks: list[dict]) -> list[tuple[str, list[str]]]:
    """G25 (S-C C2c): the prior turn's persisted excerpt as units, in stored order. Each `[Evidence N]` block joins
    its prior unit through the prior ledger and `selected_chunks` (`join_grounded_block`, never by position);
    consecutive blocks of one unit form one unit; an unmapped or unnumbered block is a unit of its own. Returns
    `(label, blocks)` per unit, the label naming the unit for `prior:not_sent`. The excerpt is split at its block
    headers, not at the separator: the persisted state is whitespace-normalised on load (`load_prior_turn_state`),
    which turns the separator into ` ------ `."""
    text = used_excerpts or ""
    starts = [m.start() for m in _EVIDENCE_INDEX.finditer(text)]
    bounds = ([0] if not starts or text[:starts[0]].strip() else []) + starts + [len(text)]
    pieces = [_TRAILING_RULE.sub("", text[a:b].strip()) for a, b in zip(bounds, bounds[1:])]
    units: list[tuple[str, list[str]]] = []
    previous = None
    for pos, block in enumerate(p for p in pieces if p.strip()):
        index = block_evidence_index(block)
        run = join_grounded_block(ledger, selected_chunks, index) if index is not None else "unmapped"
        key = tuple(run) if isinstance(run, list) else None
        if key is not None and key == previous:
            units[-1][1].append(block)
            continue
        label = (",".join(key) if key else f"unmapped:{index if index is not None else pos}")
        units.append((label, [block]))
        previous = key
    return units


def pack_prior_units(units: list[tuple[str, list[str]]], fits: Callable[[list[str]], bool]) -> tuple[list[str], list[str]]:
    """G25: whole units in stored order while `fits(kept blocks)`; at the first unit that does not fit, packing stops
    and it and every later unit are `prior:not_sent` (D1(b)). Returns the kept blocks and the labels not sent."""
    kept: list[str] = []
    for pos, (label, blocks) in enumerate(units):
        if fits(kept + blocks):
            kept.extend(blocks)
            continue
        return kept, [lbl for lbl, _ in units[pos:]]
    return kept, []


def first_units(candidates: list[int], unit_of_index: dict[int, str], cap: int) -> tuple[set[int], int]:
    """A1a (S-C C2h): the cap counts units. The first `cap` units of the candidate indices (rank order), each with
    every one of its members among the candidates. Returns those indices and the number of candidate units."""
    order: list[str] = []
    members: dict[str, list[int]] = {}
    for index in sorted(candidates):
        unit_id = unit_of_index.get(index, f"index:{index}")
        if unit_id not in members:
            order.append(unit_id)
            members[unit_id] = []
        members[unit_id].append(index)
    return {i for unit_id in order[:cap] for i in members[unit_id]}, len(order)


def close_over_units(indices, units: list[EvidenceUnit], limit: int) -> list[int]:
    """A2a/A2b (S-C C2i): every retained index pulls its whole unit (the members below `limit`, the package length)
    into the selection, in package order."""
    keep = {int(i) for i in indices if 0 <= int(i) < limit}
    for unit in units:
        if keep.intersection(unit.indices):
            keep.update(i for i in unit.indices if i < limit)
    return sorted(keep)


def pack_condensed_blocks(blocks: list[str], units: list[EvidenceUnit], *, limit: int,
                          cost: Callable[[list[str], str], int],
                          trim: Callable[[list[str], str], tuple[str | None, dict]]) -> tuple[list[str], dict[int, str]]:
    """G28 (condensed fallback), packed by unit. Blocks are `ID: <package index>` locator blocks in the
    fallback's order (image-locator blocks, then text-only blocks). With a section group in the package they are
    packed in RANK order (package index; stable, so a chunk's several blocks keep their order), so no lower-ranked
    unit is kept ahead of a group that then stops (D1(b)); without one the fallback's order is kept, as today. A
    group unit's blocks go together, whole or not at all: the first group that does not fit stops packing, and it
    and every later block are `unit:not_sent`. A singleton keeps today's rule: whole, else its leading sentences,
    else skipped. `cost(kept, body)` is the prompt cost with `body` appended after `kept` (it fits at exactly
    `limit`); `trim(kept, body)` returns its longest leading-sentence prefix that fits."""
    group_of = {i: u for u in units if u.is_group for i in u.indices}

    def fits(kept: list[str], body: str) -> bool:
        return cost(kept, body) <= limit

    def index_of(block: str) -> int | None:
        match = _BLOCK_ID.match(block)
        return int(match.group(1)) if match else None

    if group_of:
        blocks = sorted(blocks, key=lambda b: (index_of(b) is None, index_of(b) or 0))  # unnumbered blocks last

    kept: list[str] = []
    status: dict[int, str] = {}
    consumed: set[int] = set()
    for pos, block in enumerate(blocks):
        if pos in consumed:
            continue
        index = index_of(block)
        unit = group_of.get(index)
        if unit is not None:
            members = [p for p in range(pos, len(blocks)) if index_of(blocks[p]) in unit.indices]
            consumed.update(members)
            body = _SEPARATOR.join(blocks[p] for p in members)
            if fits(kept, body):
                kept.extend(blocks[p] for p in members)
                for p in members:
                    status[index_of(blocks[p])] = "in_answer_prompt"
                continue
            # blocks of an earlier, kept group can sit after this one; they already have a status
            not_sent = list(dict.fromkeys(i for p in range(pos, len(blocks))
                                          if (i := index_of(blocks[p])) is not None and i not in status))
            for i in not_sent:
                status[i] = NOT_SENT
            logging.info("condensed fallback: section unit %s (%d blocks) does not fit; packing stops, %d later "
                         "evidence(s) not sent (invariant 231, D1(b))", unit.id, len(members),
                         len({i for i in not_sent if i not in unit.indices}))
            break
        if fits(kept, block):
            kept.append(block)
            if index is not None:
                status[index] = "in_answer_prompt"
            continue
        prefix, reduction = trim(kept, block)
        if prefix:
            kept.append(prefix)
            if index is not None:
                status.setdefault(index, "in_answer_prompt_trimmed")
            logging.info("kept %s/%s leading sentences of a condensed fallback unit",
                         reduction.get("kept"), reduction.get("total"))
            continue
        if index is not None:  # not in the prompt: the trace and the R3 note name it (S-C review F2)
            status.setdefault(index, NOT_SENT)
        logging.info("condensed fallback unit still irreducible remaining=%s", len(blocks) - pos - 1)
    return kept, status
