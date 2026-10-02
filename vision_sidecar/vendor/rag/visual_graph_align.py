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
"""Cross-modal entity↔figure alignment (slice 3): shared-space, no VLM.

Operator decision (plan v2.1): the PRIMARY alignment path embeds each
knowledge-graph entity with the vision bundle's TEXT tower — jina-v4 is one
text+vision space — and matches entities to figure crops by MUTUAL rank
membership, exactly the rule the crop↔crop edges use. Literal spectral
clustering (MMGraphRAG's SpecLink) consumes affinity magnitudes, which are
rank artifacts on this space; mutual bipartite rank matching is the
degeneracy-immune equivalent. No VLM call anywhere in this path — the
budgeted VLM pass is a VERIFIER for the ambiguous band, never the generator.

Pure core (this module, fully testable offline):
  - ``mutual_bipartite_edges``  — entity→figure ranks × figure→entity ranks
                                  → mutual ``depicted_in`` candidates.
  - ``ambiguous_band``          — edges/orphans the optional VLM verifier
                                  should audit first.
"""

from __future__ import annotations

from collections import defaultdict

DEFAULT_ALIGN_K = 8

DEPICTED_IN_REL = "depicted_in"
ALIGN_SOURCE_SHARED_SPACE = "shared_space"


def mutual_bipartite_edges(
    entity_to_figures: dict[str, list[str]],
    figure_to_entities: dict[str, list[str]],
) -> list[tuple[str, str, int]]:
    """Mutual (entity, figure, worst_rank) pairs, rank 1 = closest.

    ``entity_to_figures[e]`` is e's figure ids in rank order (the text→crop
    MaxSim retrieval order); ``figure_to_entities[f]`` is f's entity names in
    rank order (crop-vector vs entity-embedding ranking). An edge exists only
    when EACH side ranks the other — absolute similarity never participates.
    """
    edges: list[tuple[str, str, int]] = []
    for entity, figs in entity_to_figures.items():
        for rank, fig in enumerate(figs, start=1):
            back = figure_to_entities.get(fig)
            if not back or entity not in back:
                continue
            back_rank = back.index(entity) + 1
            edges.append((entity, fig, max(rank, back_rank)))
    return sorted(edges)


def ambiguous_band(
    edges: list[tuple[str, str, int]],
    figure_ids: list[str],
    *,
    band_from_rank: int = 3,
) -> dict[str, list]:
    """What the budgeted VLM verifier should audit, in priority order.

    - ``orphan_figures``: figures with NO mutual entity at all (the point-map
      case — visually rich, textually silent). Highest priority.
    - ``weak_edges``: mutual edges whose worst rank is deep (>= band_from_rank)
      — mutual but not confidently so. ``band_from_rank`` is operator
      configuration, not a hidden cliff.
    """
    linked: set[str] = {fig for _e, fig, _r in edges}
    orphans = [fig for fig in figure_ids if fig not in linked]
    weak = [(e, f, r) for e, f, r in edges if r >= band_from_rank]
    weak.sort(key=lambda item: -item[2])
    return {"orphan_figures": orphans, "weak_edges": weak}


def entity_rank_lists(
    affinity_ranks: dict[str, dict[str, int]],
    k: int = DEFAULT_ALIGN_K,
) -> dict[str, list[str]]:
    """Convert {a: {b: rank}} maps into top-k rank-ordered lists per key."""
    out: dict[str, list[str]] = defaultdict(list)
    for key, ranked in affinity_ranks.items():
        ordered = sorted(ranked.items(), key=lambda kv: (kv[1], kv[0]))
        out[key] = [other for other, _rank in ordered[:k]]
    return dict(out)
