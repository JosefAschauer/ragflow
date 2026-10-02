"""Low-dependency structural ownership tests; no OCR/model downloads."""

import importlib.util
from pathlib import Path
from types import SimpleNamespace as NS


_PATH = Path(__file__).resolve().parents[4] / "deepdoc/parser/artifact_ownership.py"
_SPEC = importlib.util.spec_from_file_location("artifact_ownership", _PATH)
_MODULE = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_MODULE)
introduced_artifact_spans = _MODULE.introduced_artifact_spans


def item(ref, label, text="", parent="#/body", page=1, x=10):
    return NS(self_ref=ref, label=label, text=text, parent=NS(cref=parent),
              prov=[NS(page_no=page, bbox=NS(l=x, r=x + 10, t=100, b=90))])


def group(ref, label, children):
    return NS(self_ref=ref, label=label, parent=NS(cref="#/body"),
              children=[NS(cref=child.self_ref) for child in children])


def doc(flow, groups=()):
    return NS(groups=groups, iterate_items=lambda **_: iter((entry, 0) for entry in flow))


def test_cross_column_key_value_first_row_stays_in_shared_context():
    heading = item("h", "section_header", "Section")
    intro = item("i", "list_item", "The following entries:", parent="list")
    a, b = item("a", "text", "First", parent="kv"), item("b", "text", "Value", parent="kv")
    table = item("t", "table", x=300)
    stop = item("stop", "section_header", "Next section")
    document = doc([heading, intro, a, b, table, stop], [group("list", "list", [intro]), group("kv", "key_value_area", [a, b])])
    spans = introduced_artifact_spans(document)
    assert spans["t"]["items"] == [heading, intro, a, b, table]
    assert spans["kv"]["items"] == spans["t"]["items"]
    assert spans["t"]["selected"] == [table]
    assert spans["t"]["siblings"] == [{"ref": "kv", "items": [a, b]}]


def test_list_group_context_keeps_real_subsection_without_inventing_hierarchy():
    headings = [item("h1", "section_header", "Treatment"), item("h2", "section_header", "Excess type")]
    name = item("n", "list_item", "Wind-Cold", parent="list")
    paragraph = item("p", "list_item", "Symptoms", parent="list", x=300)
    intro = item("i", "list_item", "The recommended formula is:", parent="list", x=300)
    table = item("t", "table", x=300)
    flow = headings + [name, paragraph, intro, table]
    assert introduced_artifact_spans(doc(flow, [group("list", "list", [name, paragraph, intro])]))["t"]["items"] == flow


def test_consecutive_alternatives_share_context_but_keep_original_items():
    intro, first, second = item("i", "text", "Choose either:"), item("a", "table"), item("b", "table", x=300)
    spans = introduced_artifact_spans(doc([intro, first, second]))
    assert set(spans) == {"a", "b"}
    assert spans["a"]["items"] == spans["b"]["items"] == [intro, first, second]
    assert spans["a"]["items"][1] is first and spans["a"]["items"][2] is second
    assert spans["a"]["selected"] == [first]
    assert spans["b"]["selected"] == [second]
    assert spans["a"]["context"] == [intro]
    assert spans["a"]["relation"] == "shared_introduced_context"


def test_unrelated_paragraph_ends_artifact_sequence():
    intro, table = item("i", "text", "Entries:"), item("a", "table")
    other, second = item("p", "text", "Unrelated prose"), item("b", "table")
    spans = introduced_artifact_spans(doc([intro, table, other, second]))
    assert set(spans) == {"a"}
    assert spans["a"]["items"] == [intro, table]


def test_wrong_parent_and_cross_page_are_not_owned():
    intro = item("i", "text", "Entries:")
    assert introduced_artifact_spans(doc([intro, item("t", "table", parent="other")])) == {}
    assert introduced_artifact_spans(doc([intro, item("t", "table", page=2)])) == {}


def test_picture_and_peer_heading_are_boundaries():
    intro, table = item("i", "text", "Entries:"), item("t", "table")
    for boundary in [item("p", "picture"), item("h", "section_header", "Other")]:
        assert introduced_artifact_spans(doc([intro, boundary, table])) == {}


def test_missing_provenance_does_not_claim_complete_span():
    intro, table = item("i", "text", "Entries:"), item("t", "table")
    table.prov = []
    assert introduced_artifact_spans(doc([intro, table])) == {}


def test_plain_previous_paragraph_is_not_attached_to_unheaded_intro():
    prior, intro, table = item("p", "text", "Unrelated"), item("i", "text", "Entries:"), item("t", "table")
    assert introduced_artifact_spans(doc([prior, intro, table]))["t"]["items"] == [intro, table]


def test_no_syntactic_introduction_does_not_create_sequence():
    heading, text, table = item("h", "section_header", "Section"), item("p", "text", "Prose."), item("t", "table")
    assert introduced_artifact_spans(doc([heading, text, table])) == {}


def test_noncontiguous_key_value_group_is_not_silently_reassembled():
    intro = item("i", "text", "Entries:")
    a, b = item("a", "text", "First", parent="kv"), item("b", "text", "Value", parent="kv")
    unrelated, table = item("p", "text", "Other prose"), item("t", "table")
    document = doc([intro, a, unrelated, b, table], [group("kv", "key_value_area", [a, b])])
    assert introduced_artifact_spans(document) == {}


def test_previous_introduction_does_not_leak_into_new_introduction():
    first, second, table = item("a", "list_item", "First:", parent="list"), item("b", "list_item", "Second:", parent="list"), item("t", "table")
    document = doc([first, second, table], [group("list", "list", [first, second])])
    assert introduced_artifact_spans(document)["t"]["context"] == [second]
