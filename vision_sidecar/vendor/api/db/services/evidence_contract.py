"""R2 evidence contract: closed citation vocabulary + figure-binding validation.

The grounder's parsed evidence records (``EvidenceLedger``) define the ONLY citation
vocabulary Stage-2 may use in a grounded multimodal answer. ``[ID:N]`` markers whose
``N`` has no grounded record are removed deterministically — an out-of-vocabulary
citation cannot reach the frontend by construction, and every removal is surfaced in
the reference telemetry (never silently).

Figure-binding validation checks the visual link the grounder established: when a
sentence (or table row) cites ``[ID:N]`` and names an artifact label ("Fig. 10",
"Table 7.13"), the label must appear in a cited record's ``artifact_labels``. R2 leg 1
only VALIDATES and reports (assertions/telemetry per the roadmap — measurement via the
R1 harness decides whether any correction pass is warranted).

Pure functions on strings + ledger records; no I/O, unit-tested without a live stack.
"""

from __future__ import annotations

import re
from typing import Any, Iterable

CITATION_MARKER_RE = re.compile(r"\[(?:ID:)?(\d+)\]")

_LABEL_KIND_ALIASES = {
    "fig": "figure",
    "figure": "figure",
    "tab": "table",
    "table": "table",
    "sec": "section",
    "section": "section",
    "app": "appendix",
    "appendix": "appendix",
    "eq": "equation",
    "eqn": "equation",
    "equation": "equation",
}

_LABEL_PARTS_RE = re.compile(r"^([A-Za-z]+)\.?\s*(.+)$")


def canonical_artifact_label(label: str) -> str:
    """Normalize label variants to ``<kind> <number>`` so "Fig. 10", "fig 10" and
    "Figure 10" compare equal. Unrecognized shapes fall back to a squashed lowercase."""
    squashed = re.sub(r"\s+", " ", (label or "").strip()).lower()
    match = _LABEL_PARTS_RE.match(squashed)
    if not match:
        return squashed
    kind = _LABEL_KIND_ALIASES.get(match.group(1))
    if not kind:
        return squashed
    return f"{kind} {match.group(2).strip()}"


def artifact_label_kind_number(text: str) -> tuple[str, str] | None:
    """Extract the FIRST artifact label in ``text`` as a ``(kind, number)`` pair,
    e.g. "Fig. 2. Cross-section" -> ("figure", "2"), "Table 2.1" -> ("table",
    "2.1"). Returns None when no label is present.

    Used by artifact-group caption binding (RFC §3b): binding compares the
    ``(kind, number)`` token, NOT the whole canonical label — ``canonical_artifact_label``
    keeps descriptive suffix, so "figure 2" and "figure 2: Magnoliae Flos" would
    wrongly differ. ``_UNIT_LABEL_RE`` stops at the number, so "Fig. 2" != "Fig. 2.1".
    """
    match = _UNIT_LABEL_RE.search(text or "")
    if not match:
        return None
    canonical = canonical_artifact_label(match.group(0))
    parts = canonical.split(" ", 1)
    if len(parts) != 2 or not parts[1].strip():
        return None
    return parts[0], parts[1].strip()


def citation_vocabulary(records: Iterable[Any]) -> frozenset[int]:
    """The grounded evidence indices Stage-2 is allowed to cite."""
    vocabulary = set()
    for record in records or ():
        index = getattr(record, "index", None)
        if index is not None:
            vocabulary.add(int(index))
    return frozenset(vocabulary)


def enforce_citation_vocabulary(
    answer: str,
    cited_indices: set[int],
    vocabulary: frozenset[int],
) -> tuple[str, set[int], list[int]]:
    """Remove ``[ID:N]`` markers whose N is outside the grounded vocabulary.

    Returns ``(answer, cited_indices, dropped)`` — cited indices intersected with the
    vocabulary, dropped indices reported for telemetry. Whitespace left behind by a
    removed marker is collapsed so the prose stays clean.
    """
    dropped: list[int] = []

    def replace(match: re.Match) -> str:
        value = int(match.group(1))
        if value in vocabulary:
            return match.group(0)
        if value not in dropped:
            dropped.append(value)
        return ""

    enforced = CITATION_MARKER_RE.sub(replace, answer or "")
    if dropped:
        enforced = re.sub(r"[ \t]+([.,;:!?])", r"\1", re.sub(r"[ \t]{2,}", " ", enforced))
    kept = {int(i) for i in cited_indices or set() if int(i) in vocabulary}
    return enforced, kept, sorted(dropped)


def _split_units(answer: str) -> list[str]:
    """Locality units for label↔citation binding: table rows whole, prose by sentence.
    Sentences split only before a capital so "Fig. 10" / "Tab. 3" are not broken apart."""
    units: list[str] = []
    for raw_line in (answer or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("|") and line.endswith("|"):
            units.append(line)
            continue
        units.extend(s.strip() for s in re.split(r"(?<=[.!?])\s+(?=[A-Z])", line) if s.strip())
    return units


_UNIT_LABEL_RE = re.compile(
    r"\b(?:fig(?:ure)?\.?|table|tab\.?|section|sec\.?|appendix|app\.?|equation|eqn?\.?)\s*"
    r"[A-Za-z]?\d+(?:[.\-]\d+)*(?:[A-Za-z])?\b",
    flags=re.IGNORECASE,
)


def validate_figure_bindings(answer: str, records: Iterable[Any]) -> list[dict]:
    """For every unit that cites ``[ID:N]`` AND names an artifact label, check the
    label exists in a cited record's ``artifact_labels``. Uncited labels are skipped —
    there is no record to validate them against."""
    labels_by_index: dict[int, set[str]] = {}
    for record in records or ():
        index = getattr(record, "index", None)
        if index is None:
            continue
        labels_by_index[int(index)] = {
            canonical_artifact_label(label) for label in (getattr(record, "artifact_labels", ()) or ())
        }

    results: list[dict] = []
    for unit in _split_units(answer):
        cited = [int(m.group(1)) for m in CITATION_MARKER_RE.finditer(unit)]
        if not cited:
            continue
        unit_labels = [re.sub(r"\s+", " ", m.group(0).strip()) for m in _UNIT_LABEL_RE.finditer(unit)]
        if not unit_labels:
            continue
        expected: set[str] = set()
        for index in cited:
            expected |= labels_by_index.get(index, set())
        for label in unit_labels:
            results.append(
                {
                    "label": label,
                    "cited_indices": sorted(set(cited)),
                    "bound": canonical_artifact_label(label) in expected,
                    "expected": sorted(expected),
                }
            )
    return results
