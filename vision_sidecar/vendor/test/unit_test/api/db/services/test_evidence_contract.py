"""Unit tests for the R2 evidence contract (closed citation vocabulary + figure binding)."""

from dataclasses import dataclass, field

import pytest

from api.db.services.evidence_contract import (
    canonical_artifact_label,
    citation_vocabulary,
    enforce_citation_vocabulary,
    validate_figure_bindings,
)


@dataclass
class _Record:
    index: int
    artifact_labels: tuple = field(default_factory=tuple)


@pytest.mark.p1
def test_citation_vocabulary_from_records():
    records = [_Record(3), _Record(5, ("Fig. 10",)), _Record(3)]
    assert citation_vocabulary(records) == frozenset({3, 5})
    assert citation_vocabulary([]) == frozenset()


@pytest.mark.p1
def test_enforce_drops_only_oov_markers():
    vocab = frozenset({3, 5})
    answer = "Use PC 6 [ID:3]. Also LI 5 helps [ID:7]. Formula here [ID:5]."
    enforced, kept, dropped = enforce_citation_vocabulary(answer, {3, 5, 7}, vocab)
    assert "[ID:3]" in enforced and "[ID:5]" in enforced
    assert "[ID:7]" not in enforced
    assert kept == {3, 5}
    assert dropped == [7]
    # prose stays clean where the marker was removed
    assert "helps." in enforced.replace("  ", " ")


@pytest.mark.p1
def test_enforce_handles_bare_numeric_markers():
    enforced, kept, dropped = enforce_citation_vocabulary("Claim [7].", set(), frozenset({3}))
    assert "[7]" not in enforced
    assert dropped == [7]
    assert kept == set()


@pytest.mark.p1
def test_enforce_noop_when_all_in_vocabulary():
    answer = "A [ID:0] and B [ID:1]."
    enforced, kept, dropped = enforce_citation_vocabulary(answer, {0, 1}, frozenset({0, 1}))
    assert enforced == answer
    assert kept == {0, 1}
    assert dropped == []


@pytest.mark.p1
def test_canonical_artifact_label_variants():
    assert canonical_artifact_label("Fig. 10") == "figure 10"
    assert canonical_artifact_label("Figure 10") == "figure 10"
    assert canonical_artifact_label("fig 10") == "figure 10"
    assert canonical_artifact_label("Table 7.13") == "table 7.13"
    assert canonical_artifact_label("Tab. 7.13") == "table 7.13"
    assert canonical_artifact_label("Eq. 2") == "equation 2"
    assert canonical_artifact_label("") == ""


@pytest.mark.p1
def test_figure_binding_bound_and_unbound():
    records = [_Record(3, ("Table 7.13",)), _Record(5, ("Fig. 10",))]
    answer = (
        "Acupoints are listed in Table 7.13 [ID:3]. "
        "Shi Quan Da Bu Tang is shown in Fig. 10 [ID:3]."
    )
    rows = validate_figure_bindings(answer, records)
    by_label = {row["label"]: row for row in rows}
    assert by_label["Table 7.13"]["bound"] is True
    # Fig. 10 belongs to record 5, but the clause cites record 3 → unbound (drift signal)
    assert by_label["Fig. 10"]["bound"] is False
    assert by_label["Fig. 10"]["expected"] == ["table 7.13"]


@pytest.mark.p1
def test_figure_binding_skips_uncited_units_and_labelless_citations():
    records = [_Record(0, ("Fig. 1",))]
    answer = "Fig. 2 appears without citation. A cited claim without labels [ID:0]."
    assert validate_figure_bindings(answer, records) == []


@pytest.mark.p1
def test_figure_binding_table_rows_are_single_units():
    records = [_Record(1, ("Fig. 18",))]
    answer = "| wrist rotations | see Fig. 18 [ID:1] |\n| --- | --- |"
    rows = validate_figure_bindings(answer, records)
    assert len(rows) == 1 and rows[0]["bound"] is True


@pytest.mark.p1
def test_figure_binding_label_variant_matches_record():
    records = [_Record(2, ("Figure 10",))]
    answer = "The formula appears in Fig. 10 [ID:2]."
    rows = validate_figure_bindings(answer, records)
    assert rows[0]["bound"] is True
