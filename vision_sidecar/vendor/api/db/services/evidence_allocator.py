"""Observable evidence allocation traces.

The allocator records budget decisions without changing retrieval semantics.
Runtime callers may persist the trace while continuing to use their existing
prompt chunk order.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class EvidenceAllocationCandidate:
    index: int
    doc_id: str
    page_num: int | None
    modality: str
    score: float
    tokens: int
    cluster_key: str
    uncertainty: float = 0.0


@dataclass(frozen=True)
class EvidenceAllocationTrace:
    index: int
    decision: str
    reason: str
    score: float
    tokens: int
    uncertainty: float = 0.0


@dataclass(frozen=True)
class EvidenceAllocationResult:
    selected: tuple[EvidenceAllocationCandidate, ...]
    trace: tuple[EvidenceAllocationTrace, ...]
    total_tokens: int


def allocate_evidence(
    candidates: list[EvidenceAllocationCandidate],
    token_budget: int | None,
) -> EvidenceAllocationResult:
    selected = []
    trace = []
    used = 0
    for candidate in sorted(candidates, key=lambda item: item.score, reverse=True):
        tokens = max(0, int(candidate.tokens))
        if token_budget is not None and used + tokens > token_budget:
            trace.append(
                EvidenceAllocationTrace(
                    candidate.index,
                    "excluded_budget",
                    f"token_budget used={used} budget={token_budget}",
                    candidate.score,
                    tokens,
                    candidate.uncertainty,
                )
            )
            continue
        selected.append(candidate)
        used += tokens
        trace.append(
            EvidenceAllocationTrace(
                candidate.index,
                "selected",
                f"within_budget uncertainty={candidate.uncertainty:.4f}",
                candidate.score,
                tokens,
                candidate.uncertainty,
            )
        )
    return EvidenceAllocationResult(tuple(selected), tuple(trace), used)
