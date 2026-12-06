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
"""Slice 3b-3a: reading-order chunk loader + whole-doc ungrouped gates for
artifact-group discovery. Store-shaped fixtures (get_fields stringifies ordinals
and omits absent fields), read-only."""

import json

import pytest

from rag.svr.task_executor_refactor import artifact_enrichment as ae


# ---- pure config gate ----

def test_ungrouped_by_config_gates():
    # children_delimiter non-empty -> ungrouped (tied sub-ords)
    assert ae.enrichment_ungrouped_by_config({"children_delimiter": "\n", "chunk_token_num": 0}) is True
    # chunk_token_num must be exactly 0 for fused children
    assert ae.enrichment_ungrouped_by_config({"children_delimiter": "", "chunk_token_num": 128}) is True
    # missing / non-numeric chunk_token_num -> ungrouped (can't guarantee fused)
    assert ae.enrichment_ungrouped_by_config({"children_delimiter": ""}) is True
    assert ae.enrichment_ungrouped_by_config({"chunk_token_num": "x"}) is True
    assert ae.enrichment_ungrouped_by_config(None) is True
    # the ONLY groupable config: empty children_delimiter AND chunk_token_num == 0
    assert ae.enrichment_ungrouped_by_config({"children_delimiter": "", "chunk_token_num": 0}) is False


# ---- pure ordinal presence (key-absent = missing; "0" is valid) ----

def test_has_required_ordinals():
    assert ae.has_required_ordinals({"chunk_order_int": "0", "chunk_sub_ord_int": "0"}) is True
    assert ae.has_required_ordinals({"chunk_order_int": "5", "chunk_sub_ord_int": "2"}) is True
    assert ae.has_required_ordinals({"chunk_sub_ord_int": "0"}) is False          # order absent
    assert ae.has_required_ordinals({"chunk_order_int": "3"}) is False            # sub absent
    assert ae.has_required_ordinals({"chunk_order_int": "", "chunk_sub_ord_int": "0"}) is False
    assert ae.has_required_ordinals({"chunk_order_int": None, "chunk_sub_ord_int": "0"}) is False


# ---- async loader ----

class _FakeStore:
    """Store shaped like qdrant get_fields: one dict keyed by id, ordinals as
    strings, absent fields omitted. `batches` maps offset -> ordered {id: fields}."""

    def __init__(self, batches, exists=True, raise_on_search=False):
        self._batches = batches
        self._exists = exists
        self._raise = raise_on_search

    def index_exist(self, _idx, _kb):
        return self._exists

    index_exist_strict = index_exist  # invariant 318

    def search(self, _fields, _hl, _cond, _sel, _order, offset, _size, _idx, _kbs):
        if self._raise:
            raise RuntimeError("transient store failure")
        return offset  # sentinel; get_fields keys off it

    def get_fields(self, res, _fields):
        return self._batches.get(res, {})


@pytest.fixture(autouse=True)
def _patch_env(monkeypatch):
    async def _passthrough(fn, *args):
        return fn(*args)

    monkeypatch.setattr(ae, "thread_pool_exec", _passthrough)
    monkeypatch.setattr(ae.search, "index_name", lambda _t: "idx")


async def _load(store, monkeypatch, parser_config=None):
    from common import settings

    monkeypatch.setattr(settings, "docStoreConn", store)
    return await ae.load_ordered_chunks_for_enrichment("t1", "kb1", "doc1", parser_config or {"chunk_token_num": 0})


@pytest.mark.asyncio
async def test_loader_returns_ordered_chunks(monkeypatch):
    store = _FakeStore({0: {
        "c1": {"id": "c1", "chunk_order_int": "0", "chunk_sub_ord_int": "0", "page_num_int": ["1"]},
        "c2": {"id": "c2", "chunk_order_int": "1", "chunk_sub_ord_int": "0", "page_num_int": ["1"]},
    }})
    out = await _load(store, monkeypatch)
    assert [c["id"] for c in out] == ["c1", "c2"]  # store order trusted, not re-sorted


@pytest.mark.asyncio
async def test_loader_ungrouped_when_config_gate(monkeypatch):
    # children_delimiter non-empty short-circuits BEFORE any store call.
    store = _FakeStore({}, exists=True)
    out = await _load(store, monkeypatch, parser_config={"children_delimiter": "\n", "chunk_token_num": 0})
    assert out == []


@pytest.mark.asyncio
async def test_loader_ungrouped_when_index_missing(monkeypatch):
    store = _FakeStore({}, exists=False)
    out = await _load(store, monkeypatch)
    assert out == []


@pytest.mark.asyncio
async def test_loader_keeps_ordinal_less_chunks_as_unplaced_not_whole_doc_ungrouped(monkeypatch):
    # 2026-09-23: one ordinal-less chunk used to ungroup the WHOLE doc (Medical Herbology:
    # 356/22,513 → 0 groups). It is now returned in store order and consumers treat it as
    # unplaced, so the rest of the document can still group.
    store = _FakeStore({0: {
        "c1": {"id": "c1", "chunk_order_int": "0", "chunk_sub_ord_int": "0"},
        "c2": {"id": "c2", "chunk_sub_ord_int": "0"},  # missing chunk_order_int
    }})
    out = await _load(store, monkeypatch)
    assert [c["id"] for c in out] == ["c1", "c2"]
    assert [ae.has_required_ordinals(c) for c in out] == [True, False]


def _unplaced(cid, text="", page=1, label=None):
    c = _chunk(cid, 0, text=text, page=page, label=label)
    del c["chunk_order_int"], c["chunk_sub_ord_int"]
    return c


def test_unplaced_chunk_blocks_adjacency_on_its_page_but_rest_of_doc_groups():
    # p1 pair (comma tail) is on a page with no unplaced chunk → groups. The p2 pair would
    # merge too, but an unplaced chunk on p2 may sit between them → no edge.
    a = _chunk("a", 0, page=1, text="He listed the items,")
    b = _chunk("b", 1, page=1, text="and closed the meeting.")
    c = _chunk("c", 2, page=2, text="She listed the steps,")
    d = _chunk("d", 3, page=2, text="and began the work.")
    u = _unplaced("u", text="stray caption", page=2)
    groups, states = ae.discover_artifact_groups([a, b, c, d, u], "docX")
    assert [set(g["member_ids"]) for g in groups] == [{"a", "b"}]
    assert _state(states, "u") == "unplaced"
    assert _state(states, "c") == "singleton" and _state(states, "d") == "singleton"


def test_unplaced_chunk_blocks_an_edge_that_spans_its_page():
    a = _chunk("a", 0, page=1, text="He listed the items,")
    b = _chunk("b", 1, page=3, text="and closed the meeting.")
    groups, _ = ae.discover_artifact_groups([a, b, _unplaced("u", page=2)], "docX")
    assert groups == []


def test_unplaced_same_label_partner_makes_caption_bind_abstain():
    cap = _chunk("cap", 5, text="Fig. 2. Cross-section of the point", page=3,
                 blocks=[{"layout": "caption", "matched_by_tag": True, "text": "Fig. 2. Cross-section"}])
    pic = _chunk("pic", 6, page=3, doc_type="image", label="Figure 2", self_ref="#/pictures/0")
    ghost = _unplaced("ghost", page=4, label="Figure 2")
    groups, _ = ae.discover_artifact_groups([cap, pic, ghost], "docX")
    assert groups == []  # two partners for "cap" → ambiguous → no bind, never a guess


def test_pageless_unplaced_same_label_still_makes_caption_bind_abstain():
    # A page-less unplaced chunk could be anywhere (the barrier treats it so); as a caption
    # partner it must likewise count everywhere → the label is ambiguous → no bind.
    cap = _chunk("cap", 5, text="Fig. 2. Cross-section of the point", page=3,
                 blocks=[{"layout": "caption", "matched_by_tag": True, "text": "Fig. 2. Cross-section"}])
    pic = _chunk("pic", 6, page=3, doc_type="image", label="Figure 2", self_ref="#/pictures/0")
    ghost = _unplaced("ghost", label="Figure 2")
    del ghost["page_num_int"]
    groups, _ = ae.discover_artifact_groups([cap, pic, ghost], "docX")
    assert [g for g in groups if g["artifact_group_kind"] == "caption_bind"] == []


def test_skipped_unplaced_folio_does_not_block_adjacency():
    # A folio is skip-transparent: even without ordinals it must not block the continuation
    # across its page (review finding #3).
    a = _chunk("a", 0, page=1, text="He listed the items,")
    b = _chunk("b", 1, page=2, text="and closed the meeting.")
    folio_1, folio_2 = _unplaced("f1", text="12", page=1), _unplaced("f2", text="13", page=2)
    groups, _ = ae.discover_artifact_groups([a, folio_1, b, folio_2], "docX")
    assert [set(g["member_ids"]) for g in groups] == [{"a", "b"}]


def test_abstain_pairs_never_cross_an_unplaced_page():
    prev = _chunk("p", 0, page=2, text="Unreadable tail ¤")
    cur = _chunk("c", 1, page=2, text="Next part.")
    assert _by_reason(_abstain([prev, cur]), "broken_ocr")  # baseline: a candidate
    assert _abstain([prev, cur, _unplaced("u", page=2)]) == []


@pytest.mark.asyncio
async def test_loader_skips_group_points_without_ungrouping_the_doc(monkeypatch):
    # A tier1 GROUP point (artifact_group_kind set, NO ordinals) must be SKIPPED,
    # not treated as an ordinal-less member (which would ungroup the whole doc).
    store = _FakeStore({0: {
        "c1": {"id": "c1", "chunk_order_int": "0", "chunk_sub_ord_int": "0"},
        "g1": {"id": "g1", "artifact_group_kind": "table"},  # GROUP: no ordinals
        "c2": {"id": "c2", "chunk_order_int": "1", "chunk_sub_ord_int": "0"},
    }})
    out = await _load(store, monkeypatch)
    assert [c["id"] for c in out] == ["c1", "c2"]  # GROUP skipped, doc still grouped


@pytest.mark.asyncio
async def test_loader_propagates_transient_store_error(monkeypatch):
    # A fetch failure must NOT masquerade as "legitimately ungrouped" (empty) —
    # it propagates so the task retries without stamping the version.
    store = _FakeStore({}, raise_on_search=True)
    with pytest.raises(RuntimeError):
        await _load(store, monkeypatch)


# ---- §3b predicate (slice 3b-3b): pure decision table ----

def _chunk(cid, order, sub=0, text="", page=1, doc_type=None, label=None, blocks=None, self_ref=None):
    c = {
        "id": cid,
        "chunk_order_int": str(order),
        "chunk_sub_ord_int": str(sub),
        "content_with_weight": text,
        "page_num_int": [str(page)],
    }
    if doc_type is not None:
        c["doc_type_kwd"] = doc_type
    if label is not None:
        c["artifact_label"] = label
    if self_ref is not None:
        c["docling_self_ref"] = self_ref
    if blocks is not None:
        c["source_blocks_json"] = json.dumps(blocks)
    return c


def _state(states, cid):
    return states[cid]["state"]


# ---- invariant 156: section groups (heading run + its prose up to the next heading) ----

def _h(cid, order, text, page):
    return _chunk(cid, order, text=text, page=page, blocks=[{"layout": "section_header", "matched_by_tag": True, "text": text}])


def _t(cid, order, text, page, layout="text"):
    return _chunk(cid, order, text=text, page=page, blocks=[{"layout": layout, "matched_by_tag": True, "text": text}])


def _group_of(groups, cid):
    return next((g for g in groups if cid in g["member_ids"]), None)


def test_section_joins_heading_run_and_its_prose_across_the_page_break():
    # The reported case: Yang, printed p.11-12 — "5 Form…", "5.1 Decoctions", "Preparation" and the
    # steps continuing on the next page came back as loose paragraphs, never as one citation.
    chunks = [
        _h("h48", 146, "4.8 Adjusting dosage in light of the patient's medical history", 20),
        _t("b48", 147, "The dosages prescribed should take proper account of the history.", 20),
        _h("h5", 151, "5 Form of administration, preparation methods and their applications", 20),
        _h("h51", 152, "5.1 Decoctions", 20),
        _h("hprep", 153, "Preparation", 20),
        _t("place", 154, "Place the dry herbal ingredients in a pot. Strain the decoction into a receptacle.", 20),
        _t("pour", 156, "Pour another 200 ml of cold water onto the herbs and cook for 20 minutes.", 21),
        _t("finally", 157, "Finally, divide the decoction into two or three doses.", 21),
        _h("hspecial", 160, "Special preparation procedures", 21),
        _t("because", 161, "Because some herbs have particular properties, special procedures are required.", 21),
    ]
    groups, _states = ae.discover_artifact_groups(chunks, "doc")
    section = _group_of(groups, "hprep")
    assert section is not None and section["artifact_group_kind"] == "section"
    assert section["member_ids"] == ["h5", "h51", "hprep", "place", "pour", "finally"]
    assert _group_of(groups, "h48")["member_ids"] == ["h48", "b48"]
    assert _group_of(groups, "hspecial")["member_ids"] == ["hspecial", "because"]


def test_section_keeps_prose_after_an_embedded_table_but_not_the_table():
    chunks = [
        _h("h", 1, "3.2 Dosage", 5),
        _t("p1", 2, "Doses are given below.", 5),
        _chunk("tbl", 3, text="<table><tr><td>a</td></tr></table>", page=5, doc_type="table"),
        _t("p2", 4, "Children take less.", 5),
    ]
    groups, _states = ae.discover_artifact_groups(chunks, "doc")
    assert _group_of(groups, "h")["member_ids"] == ["h", "p1", "p2"]
    assert _group_of(groups, "tbl") is None


def test_heading_after_a_table_opens_its_own_section():
    chunks = [
        _h("h1", 1, "Table 1 heading", 5),
        _chunk("tbl", 2, text="<table><tr><td>Dose</td></tr></table>", page=5, doc_type="table"),
        _h("h2", 3, "Next section", 5),
        _t("p", 4, "Body of the next section.", 5),
    ]
    groups, _states = ae.discover_artifact_groups(chunks, "doc")
    assert _group_of(groups, "h2")["member_ids"] == ["h2", "p"]
    assert _group_of(groups, "h1") is None  # nothing but a table under it


def test_section_ends_at_an_unplaced_chunk_in_between():
    chunks = [
        _h("h", 1, "Heading", 1),
        _t("p1", 2, "First body paragraph.", 1),
        {"id": "u", "content_with_weight": "no ordinals", "page_num_int": ["2"]},
        _t("p3", 3, "Body on page three.", 3),
    ]
    groups, _states = ae.discover_artifact_groups(chunks, "doc")
    assert _group_of(groups, "h")["member_ids"] == ["h", "p1"]
    assert _group_of(groups, "p3") is None


def test_parse_chunk_id_keeps_repeated_text_at_different_positions_apart():
    # 2026-09-24: every repeated "Preparation" subheading of a book collapsed into one chunk id.
    from rag.utils.chunk_identity import parse_chunk_id

    a = {"content_with_weight": "\nPreparation", "position_int": [[20, 286, 376, 590, 600]]}
    b = {"content_with_weight": "\nPreparation", "position_int": [[22, 39, 120, 300, 310]]}
    assert parse_chunk_id(a, "doc") != parse_chunk_id(b, "doc")
    assert parse_chunk_id(a, "doc") == parse_chunk_id(dict(a), "doc")  # deterministic
    no_pos = {"content_with_weight": "x"}
    import xxhash
    assert parse_chunk_id(no_pos, "doc") == xxhash.xxh64("xdoc".encode()).hexdigest()  # upstream identity kept


def test_caption_bind_unique_partner():
    caption = _chunk("cap", 5, text="Fig. 2. Cross-section of the point", page=3,
                     blocks=[{"layout": "caption", "matched_by_tag": True, "text": "Fig. 2. Cross-section"}])
    picture = _chunk("pic", 6, page=3, doc_type="image", label="Figure 2", self_ref="#/pictures/0")
    groups, states = ae.discover_artifact_groups([caption, picture], "docX")
    assert len(groups) == 1
    g = groups[0]
    assert g["artifact_group_kind"] == "caption_bind"
    assert set(g["member_ids"]) == {"cap", "pic"}
    assert _state(states, "cap") == "grouped" and _state(states, "pic") == "grouped"


def test_caption_bind_refuses_ambiguous_partners():
    a = _chunk("a", 0, text="Figure 2 alpha", page=1)
    b = _chunk("b", 1, text="Figure 2 beta", page=1)
    c = _chunk("c", 2, text="Figure 2 gamma", page=1)
    groups, _ = ae.discover_artifact_groups([a, b, c], "docX")
    assert [g for g in groups if g["artifact_group_kind"] == "caption_bind"] == []


def test_merge_paragraph_on_comma_tail():
    prev = _chunk("p", 0, text="He listed the following items,",
                  blocks=[{"layout": "text", "matched_by_tag": True, "text": "He listed the following items,"}])
    cur = _chunk("c", 1, text="and then closed the meeting.",
                 blocks=[{"layout": "text", "matched_by_tag": True, "text": "and then closed the meeting."}])
    groups, _ = ae.discover_artifact_groups([prev, cur], "docX")
    assert len(groups) == 1 and groups[0]["artifact_group_kind"] == "paragraph"


def test_completed_sentence_does_not_merge():
    prev = _chunk("p", 0, text="Hold for one minute.")
    cur = _chunk("c", 1, text="Next step begins here.")
    groups, states = ae.discover_artifact_groups([prev, cur], "docX")
    assert groups == []
    assert _state(states, "p") == "singleton" and _state(states, "c") == "singleton"


def test_colon_merges_into_list_item_but_not_into_a_caption():
    intro = _chunk("i", 0, text="The points are:",
                   blocks=[{"layout": "paragraph", "matched_by_tag": True, "text": "The points are:"}])
    item = _chunk("l", 1, text="first point",
                  blocks=[{"layout": "list_item", "matched_by_tag": True, "text": "first point"}])
    groups, _ = ae.discover_artifact_groups([intro, item], "docX")
    assert len(groups) == 1 and groups[0]["artifact_group_kind"] == "paragraph"

    intro2 = _chunk("i2", 0, text="See the following:")
    figref = _chunk("f2", 1, text="Fig. 3 shows the layout",
                    blocks=[{"layout": "caption", "matched_by_tag": True, "text": "Fig. 3 shows the layout"}])
    groups2, _ = ae.discover_artifact_groups([intro2, figref], "docX")
    assert [g for g in groups2 if g["artifact_group_kind"] == "paragraph"] == []


def test_table_continuation_no_cap_and_pictures_do_not_merge():
    tables = [_chunk(f"t{i}", i, doc_type="table", text=f"<table>row{i}</table>") for i in range(9)]
    groups, _ = ae.discover_artifact_groups(tables, "docX")
    assert len(groups) == 1 and groups[0]["artifact_group_n"] == 9 and groups[0]["artifact_group_kind"] == "table"

    pics = [_chunk("p0", 0, doc_type="image", self_ref="#/pictures/0"),
            _chunk("p1", 1, doc_type="image", self_ref="#/pictures/1")]
    groups2, _ = ae.discover_artifact_groups(pics, "docX")
    assert groups2 == []


def test_mixed_chunk_is_refused():
    mixed = _chunk("m", 0, text="Done. And more",
                   blocks=[{"layout": "text", "matched_by_tag": True, "text": "Done."},
                           {"layout": "text", "matched_by_tag": True, "text": "And more,"}])
    nxt = _chunk("n", 1, text="continuing text")
    groups, states = ae.discover_artifact_groups([mixed, nxt], "docX")
    assert _state(states, "m") == "refused"
    assert all("m" not in g["member_ids"] for g in groups)


def test_tie_run_refused():
    a = _chunk("a", 0, sub=0, text="alpha,", page=1)
    b = _chunk("b", 0, sub=0, text="beta continues", page=1)
    groups, states = ae.discover_artifact_groups([a, b], "docX")
    assert groups == []
    assert _state(states, "a") == "refused" and _state(states, "b") == "refused"


def test_group_id_is_deterministic_and_uses_member_keys():
    def build():
        return [_chunk("t0", 0, doc_type="table", self_ref="#/tables/0", text="<table>a</table>"),
                _chunk("t1", 1, doc_type="table", self_ref="#/tables/1", text="<table>b</table>")]
    g1, _ = ae.discover_artifact_groups(build(), "docX")
    g2, _ = ae.discover_artifact_groups(build(), "docX")
    assert g1[0]["artifact_group_id"] == g2[0]["artifact_group_id"]
    assert g1[0]["member_keys"] == ["t0::#/tables/0", "t1::#/tables/1"]
    g3, _ = ae.discover_artifact_groups(build(), "docY")
    assert g3[0]["artifact_group_id"] != g1[0]["artifact_group_id"]


# ---- §3b skip filter (slice 3b-3c): transparent removal, no wordlist/cliff ----

def test_pure_numeric_folio_is_skipped():
    folio = _chunk("f", 0, text="42", page=42)
    body = _chunk("b", 1, text="Real body sentence.", page=42)
    _, states = ae.discover_artifact_groups([folio, body], "docX")
    assert _state(states, "f") == "skipped"
    assert _state(states, "b") in ("singleton", "unprocessed")


def test_number_inside_a_sentence_is_not_a_folio():
    c = _chunk("c", 0, text="The treatment costs 42 dollars.", page=3)
    _, states = ae.discover_artifact_groups([c], "docX")
    assert _state(states, "c") != "skipped"


def test_verbatim_running_head_across_pages_is_skipped():
    h1 = _chunk("h1", 0, text="Journal of Examples", page=1)
    h2 = _chunk("h2", 0, text="Journal of Examples", page=2)  # same order/sub, diff page
    uniq = _chunk("u", 1, text="A unique line that appears once", page=1)
    _, states = ae.discover_artifact_groups([h1, h2, uniq], "docX")
    assert _state(states, "h1") == "skipped" and _state(states, "h2") == "skipped"
    assert _state(states, "u") != "skipped"


def test_folio_carrying_running_head_is_skipped_via_page_tracking():
    # "Chapter 3   <page>" — NOT verbatim, but the stem "chapter 3" recurs and the
    # trailing number tracks the page.
    h1 = _chunk("h1", 0, text="Chapter 3 41", page=41)
    h2 = _chunk("h2", 0, text="Chapter 3 42", page=42)
    _, states = ae.discover_artifact_groups([h1, h2], "docX")
    assert _state(states, "h1") == "skipped" and _state(states, "h2") == "skipped"


def test_unique_multi_page_chunk_is_not_a_running_head():
    # one chunk spanning two pages is not repetition.
    c = _chunk("c", 0, text="A long paragraph that spans a page break")
    c["page_num_int"] = ["3", "4"]
    _, states = ae.discover_artifact_groups([c], "docX")
    assert _state(states, "c") != "skipped"


def test_section_header_and_caption_are_never_skipped():
    # a heading whose text equals a running head must NOT be skipped.
    head_layout = {"layout": "section_header", "matched_by_tag": True, "text": "Methods"}
    h1 = _chunk("h1", 0, text="Methods", page=1, blocks=[head_layout])
    h2 = _chunk("h2", 0, text="Methods", page=2, blocks=[head_layout])
    _, states = ae.discover_artifact_groups([h1, h2], "docX")
    assert _state(states, "h1") != "skipped" and _state(states, "h2") != "skipped"


def test_skip_is_transparent_merge_across_a_running_head():
    # body,  <running head>,  continuation  -> the head is removed from the walk so
    # the two body paragraphs become adjacent and merge (skip is transparent).
    prev = _chunk("p", 0, text="He listed the following items,", page=1)
    head = _chunk("h1", 1, text="Journal of Examples", page=1)
    head2 = _chunk("h2", 1, text="Journal of Examples", page=2)  # makes the head repeat
    cur = _chunk("c", 2, text="and then closed the meeting.", page=2)
    groups, states = ae.discover_artifact_groups([prev, head, cur, head2], "docX")
    assert _state(states, "h1") == "skipped"
    para = [g for g in groups if g["artifact_group_kind"] == "paragraph"]
    assert len(para) == 1 and set(para[0]["member_ids"]) == {"p", "c"}


# ---- §5c-2 ordinary GROUP point writer ----

class _WriteStore:
    def __init__(self, insert_errs=None):
        self.inserted = []
        self.stamps = []
        self._insert_errs = insert_errs or []

    def insert(self, points, index_name, kb_id):
        self.inserted.append((points, index_name, kb_id))
        return list(self._insert_errs)

    def set_payload_fields(self, index_name, kb_id, point_id, fields, expect_doc_id):
        self.stamps.append({"point_id": point_id, "fields": fields, "expect_doc_id": expect_doc_id})
        return {"present": {}, "missing": list(fields)}


async def _fake_embedding(docs, mdl, parser_config=None, callback=None):
    for d in docs:
        d["q_1_vec"] = [0.1]
    return 1, 1


@pytest.fixture
def _write_env(monkeypatch):
    import rag.svr.task_executor as te
    from common import settings

    monkeypatch.setattr(te, "embedding", _fake_embedding)
    monkeypatch.setattr(ae.search, "index_name", lambda _t: "idx")
    store = _WriteStore()
    monkeypatch.setattr(settings, "docStoreConn", store)
    return store


@pytest.mark.asyncio
async def test_ordinary_group_writer_mints_point_and_stamps_members(_write_env):
    groups = [{
        "artifact_group_id": "g1", "artifact_group_kind": "table",
        "member_ids": ["m0", "m1"], "member_keys": ["m0::#/t/0", "m1::#/t/1"],
        "artifact_group_n": 2, "artifact_group_ord": 0,
    }]
    chunk_by_id = {
        "m0": {"id": "m0", "content_with_weight": "<table><tr><td>row0</td></tr></table>"},
        "m1": {"id": "m1", "content_with_weight": "row1 continues"},
    }
    written = await ae.build_and_index_ordinary_groups(
        tenant_id="t1", kb_id="kb1", doc_id="d1", docnm="doc.pdf", language="English",
        parser_config={}, groups=groups, chunk_by_id=chunk_by_id, embedding_model=object(),
    )
    assert written == 1
    (points, index_name, kb_id) = _write_env.inserted[0]
    p = points[0]
    assert index_name == "idx" and kb_id == "kb1"
    assert p["id"] == "g1" and p["artifact_group_id"] == "g1"
    assert p["vision_scope_kwd"] == "group" and p["artifact_group_kind"] == "table"
    assert p["source_chunk_ids_kwd"] == ["m0", "m1"] and p["img_id"] == ""
    assert "q_1_vec" in p  # dense attached
    assert "<table" not in p["content_with_weight"]  # markup stripped from joined OCR
    # members stamped with parent id + ordinal, expect_doc_id set, NEVER the kind
    assert [s["point_id"] for s in _write_env.stamps] == ["m0", "m1"]
    for s in _write_env.stamps:
        assert s["expect_doc_id"] == "d1"
        assert set(s["fields"]) == {"artifact_group_id", "artifact_group_ord"}
        assert "artifact_group_kind" not in s["fields"]


@pytest.mark.asyncio
async def test_ordinary_group_writer_fails_closed_on_insert_error(monkeypatch):
    import rag.svr.task_executor as te
    from common import settings

    monkeypatch.setattr(te, "embedding", _fake_embedding)
    monkeypatch.setattr(ae.search, "index_name", lambda _t: "idx")
    store = _WriteStore(insert_errs=["boom"])
    monkeypatch.setattr(settings, "docStoreConn", store)
    groups = [{"artifact_group_id": "g1", "artifact_group_kind": "paragraph",
               "member_ids": ["m0"], "member_keys": ["m0"], "artifact_group_n": 1, "artifact_group_ord": 0}]
    with pytest.raises(RuntimeError):
        await ae.build_and_index_ordinary_groups(
            tenant_id="t1", kb_id="kb1", doc_id="d1", docnm="d", language="English",
            parser_config={}, groups=groups, chunk_by_id={"m0": {"id": "m0", "content_with_weight": "x"}},
            embedding_model=object(),
        )
    assert store.stamps == []  # never stamp members when the GROUP insert failed


@pytest.mark.asyncio
async def test_ordinary_group_writer_fails_closed_when_member_stamp_refused(monkeypatch):
    # set_payload_fields returns None for a missing / cross-(kb,doc) member — the
    # writer must RAISE (not silently leave a GROUP with unlinked children, then
    # let the version stamp persist).
    import rag.svr.task_executor as te
    from common import settings

    monkeypatch.setattr(te, "embedding", _fake_embedding)
    monkeypatch.setattr(ae.search, "index_name", lambda _t: "idx")

    class _RefusingStore(_WriteStore):
        def set_payload_fields(self, *a, **k):
            return None  # refused

    store = _RefusingStore()
    monkeypatch.setattr(settings, "docStoreConn", store)
    groups = [{"artifact_group_id": "g1", "artifact_group_kind": "paragraph",
               "member_ids": ["m0"], "member_keys": ["m0"], "artifact_group_n": 1, "artifact_group_ord": 0}]
    with pytest.raises(RuntimeError):
        await ae.build_and_index_ordinary_groups(
            tenant_id="t1", kb_id="kb1", doc_id="d1", docnm="d", language="English",
            parser_config={}, groups=groups, chunk_by_id={"m0": {"id": "m0", "content_with_weight": "x"}},
            embedding_model=object(),
        )


# ---- §5d vision-authoritative writer + region-id derivation ----

def _visual_chunk(cid, layout="table", block_id="b0", page=1):
    return {"id": cid, "content_with_weight": "<table>x</table>",
            "source_blocks_json": json.dumps([{"layout": layout, "id": block_id,
                                               "positions": [[page, 0, 10, 0, 10]], "text": "cell"}])}


def test_member_region_candidates_block_region_and_none():
    import xxhash
    chunk = _visual_chunk("m0", layout="table", block_id="b0", page=3)
    expect = xxhash.xxh64("vision::d1::block::m0::b0::3".encode("utf-8", "surrogatepass")).hexdigest()
    assert ae._member_region_candidates("d1", chunk) == ([expect], "")
    assert ae._member_region_candidates("d1", {"id": "t0", "content_with_weight": "prose"}) == ([], "")
    cand = {"id": "r0", "img_id": "img-1", "position_int": [[1, 0, 10, 0, 10]], "doc_type_kwd": "image"}
    rexpect = xxhash.xxh64("vision::d1::region::r0".encode("utf-8", "surrogatepass")).hexdigest()
    assert ae._member_region_candidates("d1", cand) == ([], rexpect)


# Invariant 208: a member's minted ids are what the mint stored. It cuts a block only on pages with a vision frame
# and gives a chunk with no structural cut its parser region crop.
@pytest.mark.parametrize("candidates, minted, expected", [
    pytest.param((["b3", "b4"], ""), {"b3", "b4"}, ["b3", "b4"], id="every-block-minted (pre-208 docs)"),
    pytest.param((["b3", "b4"], "r"), {"b3", "r"}, ["b3"], id="mixed-pages: only the minted blocks, no region"),
    pytest.param((["b4"], "r"), {"r"}, ["r"], id="blocks-only-on-unframed-pages: the region crop"),
    pytest.param((["b4"], ""), set(), None, id="visual-member-nothing-minted: a miss"),
    pytest.param(([], "r"), set(), None, id="region-member-not-minted: a miss"),
    pytest.param(([], ""), set(), [], id="text-member"),
])
def test_minted_member_region_ids(candidates, minted, expected):
    assert ae._minted_member_region_ids(candidates, minted) == expected


@pytest.mark.asyncio
async def test_vision_writer_uses_the_region_crop_when_no_block_was_minted(_vision_env):
    """Invariant 208: a figure on a page without a frame has no ::block:: point; its ::region:: point is the member."""
    import xxhash

    figure = dict(_visual_chunk("fig", layout="figure", block_id="b0", page=1), img_id="kb1-fig",
                  position_int=[[1, 0, 10, 0, 10]], doc_type_kwd="figure")
    region_id = xxhash.xxh64("vision::d1::region::fig".encode("utf-8", "surrogatepass")).hexdigest()
    _vision_env.stored = {region_id}
    groups = [{"artifact_group_id": "g1", "artifact_group_kind": "caption_bind",
               "member_ids": ["fig"], "member_keys": ["fig"], "artifact_group_n": 1, "artifact_group_ord": 0}]
    vwritten, fallback = await ae.build_and_index_vision_groups(
        task=_vision_task(), groups=groups, chunk_by_id={"fig": figure}, vision_model=_FakeVisionModel(),
    )
    assert vwritten == 1 and fallback == []
    assert _vision_env.inserted[0][0][0]["artifact_group_region_ids"] == [region_id]


@pytest.mark.asyncio
async def test_vision_writer_falls_back_when_a_minted_block_lost_its_late(_vision_env):
    """Review r1: a stored block point without a usable late is a miss, never a smaller group (RFC §5 F1)."""
    import json as _json
    import xxhash

    chunk = {"id": "m0", "content_with_weight": "<table>x</table>", "source_blocks_json": _json.dumps([
        {"layout": "table", "id": "a", "positions": [[1, 0, 10, 0, 10]], "text": "x"},
        {"layout": "table", "id": "b", "positions": [[1, 0, 10, 20, 30]], "text": "y"}])}
    block_b = xxhash.xxh64("vision::d1::block::m0::b::1".encode("utf-8", "surrogatepass")).hexdigest()
    _vision_env.without_late = {block_b}
    groups = [{"artifact_group_id": "g1", "artifact_group_kind": "table",
               "member_ids": ["m0"], "member_keys": ["m0"], "artifact_group_n": 1, "artifact_group_ord": 0}]
    vwritten, fallback = await ae.build_and_index_vision_groups(
        task=_vision_task(), groups=groups, chunk_by_id={"m0": chunk}, vision_model=_FakeVisionModel(),
    )
    assert vwritten == 0 and fallback == groups and _vision_env.inserted == []


class _VisionStore:
    """``stored`` (None = every requested id) are the points that exist; ``lates_present`` whether they carry a late."""

    def __init__(self, lates_present=True, stored=None, without_late=()):
        self.lates_present = lates_present
        self.stored = stored
        self.without_late = set(without_late)
        self.inserted = []
        self.deleted = []
        self.stamps = []

    def _exists(self, rid):
        return self.stored is None or rid in self.stored

    def get_points_payloads(self, point_ids, index_names):
        return {rid: {"id": rid} for rid in point_ids if self._exists(rid)}

    def retrieve_vision_vectors(self, region_ids, index_name):
        import numpy as np
        if not self.lates_present:
            return {}
        return {rid: {"vision_late": np.ones((4, 8), dtype=np.float32)} for rid in region_ids
                if self._exists(rid) and rid not in self.without_late}

    def insert(self, points, index_name, kb_id):
        self.inserted.append((points, index_name, kb_id))
        return []

    def delete(self, condition, index_name, kb_id):
        self.deleted.append((condition, index_name, kb_id))
        return 0

    def set_payload_fields(self, index_name, kb_id, point_id, fields, expect_doc_id):
        self.stamps.append(point_id)
        return {"present": {}, "missing": list(fields)}


class _FakeVisionModel:
    def __init__(self):
        self.rows_max_rows = None

    def pool_multivector_rows(self, mv, max_rows=32):
        import numpy as np
        self.rows_max_rows = max_rows  # capture the F1 target
        return np.ones((max_rows, 8), dtype=np.float32)

    def pool_multivector_toolkit(self, mv, *, strategy="auto", max_rows=32, model_name=""):
        import numpy as np
        return np.ones((max_rows, 8), dtype=np.float32)


def _vision_task():
    return {"doc_id": "d1", "kb_id": "kb1", "tenant_id": "t1", "language": "English",
            "name": "doc.pdf", "parser_config": {}, "kb_parser_config": {}, "vision_generation": 0}


@pytest.fixture
def _vision_env(monkeypatch):
    import rag.svr.task_executor as te
    from common import settings

    monkeypatch.setattr(te, "_effective_vision_parser_config", lambda _t: {})  # stages default 2 -> no global
    monkeypatch.setattr(ae.search, "index_name", lambda _t: "txt")
    monkeypatch.setattr(ae, "vision_index_name", lambda _t, _k, *, generation: "vidx" if generation == 0 else f"vidx_g{generation}")
    store = _VisionStore()
    monkeypatch.setattr(settings, "docStoreConn", store)
    return store


@pytest.mark.asyncio
async def test_rc267_vision_writer_uses_the_tasks_stamped_generation(_vision_env):
    groups = [{"artifact_group_id": "g1", "artifact_group_kind": "table",
               "member_ids": ["m0"], "member_keys": ["m0"], "artifact_group_n": 1, "artifact_group_ord": 0}]
    await ae.build_and_index_vision_groups(
        task={**_vision_task(), "vision_generation": 3}, groups=groups, chunk_by_id={"m0": _visual_chunk("m0")},
        vision_model=_FakeVisionModel(),
    )
    assert [vindex for _p, vindex, _kb in _vision_env.inserted] == ["vidx_g3"]


@pytest.mark.asyncio
async def test_rc267_vision_writer_refuses_a_task_without_a_stamp(_vision_env):
    task = _vision_task()
    del task["vision_generation"]
    with pytest.raises(RuntimeError, match="no vision_generation stamp"):
        await ae.build_and_index_vision_groups(task=task, groups=[], chunk_by_id={}, vision_model=_FakeVisionModel())


@pytest.mark.asyncio
async def test_rc267_a_generation_change_stops_before_any_text_index_change(_vision_env):
    """N18: the check runs after the GROUP insert (old generation, swept later) and BEFORE the text twin delete and
    the member stamps, which live in the shared text index."""
    groups = [{"artifact_group_id": "g1", "artifact_group_kind": "table",
               "member_ids": ["m0"], "member_keys": ["m0"], "artifact_group_n": 1, "artifact_group_ord": 0}]

    def _moved_on():
        raise RuntimeError("generation moved")

    with pytest.raises(RuntimeError, match="generation moved"):
        await ae.build_and_index_vision_groups(
            task=_vision_task(), groups=groups, chunk_by_id={"m0": _visual_chunk("m0")}, vision_model=_FakeVisionModel(),
            generation_check=_moved_on,
        )
    assert _vision_env.deleted == [] and _vision_env.stamps == []


@pytest.mark.asyncio
async def test_vision_writer_mints_vision_point_and_dedups_text_twin(_vision_env):
    groups = [{"artifact_group_id": "g1", "artifact_group_kind": "table",
               "member_ids": ["m0"], "member_keys": ["m0"], "artifact_group_n": 1, "artifact_group_ord": 0}]
    vwritten, fallback = await ae.build_and_index_vision_groups(
        task=_vision_task(), groups=groups, chunk_by_id={"m0": _visual_chunk("m0")}, vision_model=_FakeVisionModel(),
    )
    assert vwritten == 1 and fallback == []
    (points, vindex, _kb) = _vision_env.inserted[0]
    p = points[0]
    assert vindex == "vidx"
    assert p["vision_dense_vec"] and p["vision_late_vec"]
    assert p["artifact_group_region_ids"]
    assert _vision_env.deleted and _vision_env.deleted[0][0] == {"id": "g1"} and _vision_env.deleted[0][1] == "txt"
    assert _vision_env.stamps == ["m0"]


@pytest.mark.asyncio
async def test_vision_writer_falls_back_when_late_missing(monkeypatch):
    import rag.svr.task_executor as te
    from common import settings

    monkeypatch.setattr(te, "_effective_vision_parser_config", lambda _t: {})
    monkeypatch.setattr(ae.search, "index_name", lambda _t: "txt")
    monkeypatch.setattr(ae, "vision_index_name", lambda _t, _k, *, generation: "vidx" if generation == 0 else f"vidx_g{generation}")
    store = _VisionStore(lates_present=False)
    monkeypatch.setattr(settings, "docStoreConn", store)
    groups = [{"artifact_group_id": "g1", "artifact_group_kind": "table",
               "member_ids": ["m0"], "member_keys": ["m0"], "artifact_group_n": 1, "artifact_group_ord": 0}]
    vwritten, fallback = await ae.build_and_index_vision_groups(
        task=_vision_task(), groups=groups, chunk_by_id={"m0": _visual_chunk("m0")}, vision_model=_FakeVisionModel(),
    )
    assert vwritten == 0 and fallback == groups
    assert store.inserted == []


@pytest.mark.asyncio
async def test_vision_writer_text_only_group_falls_back(_vision_env):
    groups = [{"artifact_group_id": "g1", "artifact_group_kind": "caption_bind",
               "member_ids": ["t0", "t1"], "member_keys": ["t0", "t1"], "artifact_group_n": 2, "artifact_group_ord": 0}]
    chunk_by_id = {"t0": {"id": "t0", "content_with_weight": "a"}, "t1": {"id": "t1", "content_with_weight": "b"}}
    vwritten, fallback = await ae.build_and_index_vision_groups(
        task=_vision_task(), groups=groups, chunk_by_id=chunk_by_id, vision_model=_FakeVisionModel(),
    )
    assert vwritten == 0 and fallback == groups


@pytest.mark.asyncio
async def test_vision_writer_caption_bind_with_preview_img_prose_still_mints(_vision_env):
    # grok H1: a caption text member carrying a Docling PREVIEW img_id (doc_type not
    # visual) must NOT derive a bogus ::region:: id and force the whole figure+caption
    # group to OCR-fallback. The visual member's ::block:: late is enough to mint.
    figure = _visual_chunk("fig", layout="figure", block_id="b0", page=1)
    caption = {"id": "cap", "content_with_weight": "Figure 2. Cross-section", "img_id": "preview-1",
               "position_int": [[1, 0, 10, 0, 10]], "doc_type_kwd": "text"}  # NOT a visual doc_type
    groups = [{"artifact_group_id": "g1", "artifact_group_kind": "caption_bind",
               "member_ids": ["fig", "cap"], "member_keys": ["fig", "cap"], "artifact_group_n": 2, "artifact_group_ord": 0}]
    vwritten, fallback = await ae.build_and_index_vision_groups(
        task=_vision_task(), groups=groups, chunk_by_id={"fig": figure, "cap": caption}, vision_model=_FakeVisionModel(),
    )
    assert vwritten == 1 and fallback == []  # minted a vision GROUP, no bogus-region fallback


@pytest.mark.asyncio
async def test_vision_writer_f1_target_is_largest_member_rows(_vision_env, monkeypatch):
    # F1: target = max member late rows (the fake store returns 4-row lates), NOT a
    # fixed cap (32). Pins the ranking-critical budget.
    vm = _FakeVisionModel()
    groups = [{"artifact_group_id": "g1", "artifact_group_kind": "table",
               "member_ids": ["m0"], "member_keys": ["m0"], "artifact_group_n": 1, "artifact_group_ord": 0}]
    await ae.build_and_index_vision_groups(
        task=_vision_task(), groups=groups, chunk_by_id={"m0": _visual_chunk("m0")}, vision_model=vm,
    )
    assert vm.rows_max_rows == 4  # the retrieved member late row count, not 32


# ---- §5d-2 display panel stitch ----

from types import SimpleNamespace  # noqa: E402

from PIL import Image as _PILImage  # noqa: E402


def _crop(w, h, color):
    return _PILImage.new("RGB", (w, h), color)


async def _wrap(v):  # an awaitable returning v (the writer awaits the stitch helper)
    return v


@pytest.fixture
def _stitch_env(monkeypatch):
    from common import settings

    async def _pass(fn, *a, **k):
        return fn(*a, **k)

    monkeypatch.setattr(ae, "thread_pool_exec", _pass)
    monkeypatch.setattr(settings, "STORAGE_IMPL", SimpleNamespace(get=lambda **k: b"", put=lambda **k: "ok"))
    calls = {"image2id": 0}

    async def _fake_image2id(holder, put, objname, bucket, *, fail_closed=True):
        calls["image2id"] += 1
        calls["objname"] = objname
        calls["bucket"] = bucket
        calls["fail_closed"] = fail_closed
        calls["panel"] = holder.get("image")  # capture the built panel for geometry checks
        holder.pop("image", None)
        holder["img_id"] = f"{bucket}-{objname}"

    monkeypatch.setattr(ae, "image2id", _fake_image2id)
    return calls


@pytest.mark.asyncio
async def test_stitch_returns_composite_and_stacks_in_order(_stitch_env, monkeypatch):
    requested = []

    def _id2image(img_id, _get):
        requested.append(img_id)
        return {"c-a": _crop(10, 4, "red"), "c-b": _crop(6, 8, "blue")}[img_id]

    monkeypatch.setattr(ae, "id2image", _id2image)
    chunk_by_id = {"m0": {"id": "m0", "img_id": "c-a"}, "m1": {"id": "m1", "img_id": "c-b"}}
    out, layout = await ae._stitch_group_display("g1", ["m0", "m1"], chunk_by_id, "t1", "kb1")

    assert out == "kb1-g1.display.v3"                       # composite {bucket}-{objname}
    assert _stitch_env["objname"] == "g1.display.v3" and _stitch_env["bucket"] == "kb1"
    assert _stitch_env["fail_closed"] is False              # supplemental -> best-effort
    assert requested == ["c-a", "c-b"]                      # reading order preserved
    panel = _stitch_env["panel"]
    # max width, summed height + one member spacing (P2 geometry; plain crops carry no context)
    assert panel.mode == "RGB" and panel.size == (10, 12 + ae._MEMBER_SPACING)
    # invariant 157: where each member sits in the panel, for the citation hover highlight
    assert json.loads(layout) == {"width": 10, "height": 12 + ae._MEMBER_SPACING, "members": [
        {"id": "m0", "top": 0, "width": 10, "height": 4},
        {"id": "m1", "top": 4 + ae._MEMBER_SPACING, "width": 6, "height": 8},
    ]}


# ---- v2 panels: members without their parser context (2026-09-24) ----

def _text_page(w=400, h=800):
    """A white page with dark 'text' strokes every few rows, so context bands and regions both
    carry ink and paper — the shape of a real page crop."""
    from PIL import ImageDraw

    page = _PILImage.new("RGB", (w, h), (255, 255, 255))
    draw = ImageDraw.Draw(page)
    for y in range(4, h, 11):
        for x in range(8, w - 8, 37):
            draw.rectangle((x, y, x + 25, y + 4), fill=(20, 20, 20))
    return page


def _parser_crop(tag, page=None):
    """A crop exactly as ingestion stores it: DoclingParser.crop, then a JPEG round trip."""
    import io

    from deepdoc.parser import docling_parser

    parser = docling_parser.DoclingParser()
    parser.page_images = [page or _text_page()]
    parser.page_from = 0
    buf = io.BytesIO()
    parser.crop(tag).save(buf, format="JPEG", quality=85)
    buf.seek(0)
    return _PILImage.open(buf).convert("RGB")


@pytest.mark.parametrize("tag,region_h", [
    ("x @@1\t50.0\t300.0\t400.0\t430.0##", 30),                                  # mid page
    ("x @@1\t50.0\t300.0\t760.0\t800.0##", 40),                                  # at the page bottom: no band below
    ("x @@1\t120.0\t200.0\t300.0\t320.0## y @@1\t20.0\t380.0\t330.0\t400.0##", 20 + 6 + 70),  # band narrower than canvas
])
def test_strip_crop_context_keeps_exactly_the_region(tag, region_h):
    # The panel used to repeat each member's dimmed context line for line (2026-09-24).
    im = _parser_crop(tag)
    out = ae._strip_crop_context(im)
    assert out.width == im.width
    assert abs(out.height - region_h) <= 2, (im.size, out.size)


def test_strip_crop_context_leaves_a_context_free_crop_alone():
    # A table/figure crop has no context bands: nothing to strip.
    im = _text_page(300, 200)
    assert ae._strip_crop_context(im).size == im.size


@pytest.mark.asyncio
async def test_stitch_panel_shows_members_without_their_context(_stitch_env, monkeypatch):
    crops = {"c-a": _parser_crop("x @@1\t50.0\t300.0\t400.0\t430.0##"), "c-b": _parser_crop("y @@1\t50.0\t300.0\t500.0\t520.0##")}
    monkeypatch.setattr(ae, "id2image", lambda img_id, _g: crops[img_id])
    chunk_by_id = {"m0": {"id": "m0", "img_id": "c-a"}, "m1": {"id": "m1", "img_id": "c-b"}}
    assert (await ae._stitch_group_display("g1", ["m0", "m1"], chunk_by_id, "t1", "kb1"))[0] == "kb1-g1.display.v3"
    assert abs(_stitch_env["panel"].height - (30 + ae._MEMBER_SPACING + 20)) <= 4  # two regions, one spacing


class _RestitchStore:
    """docStoreConn fake for restitch_group_displays: GROUP points by index + member chunks."""

    def __init__(self, groups):
        self.groups = groups  # {index: {pid: payload}}
        self.writes = []

    def index_exist(self, index_nm, kb_id):
        return index_nm in self.groups

    index_exist_strict = index_exist  # invariant 318

    def search(self, fields, _h, cond, *_a):
        idx = _a[-2]
        if "id" in cond:
            return {cid: {"img_id": f"c-{cid}"} for cid in cond["id"]}
        return dict(self.groups.get(idx, {})) if _a[2] == 0 else {}

    def get_fields(self, res, _fields):
        return res

    def set_payload_fields(self, index_nm, kb_id, pid, fields, expect_doc_id):
        self.writes.append((index_nm, pid, fields))
        return {"present": {}, "missing": []}


@pytest.mark.asyncio
async def test_restitch_updates_only_outdated_panels_and_keeps_the_old_object(monkeypatch):
    from api.db.services.knowledgebase_service import KnowledgebaseService
    from common import settings

    # RC-267: the dataset is at vision generation 0 (the store fake serves today's name).
    monkeypatch.setattr(KnowledgebaseService, "get_vision_generation", classmethod(lambda cls, kb_id: 0))

    async def _pass(fn, *a, **k):
        return fn(*a, **k)

    removed = []
    monkeypatch.setattr(ae, "thread_pool_exec", _pass)
    monkeypatch.setattr(settings, "STORAGE_IMPL", SimpleNamespace(rm=lambda *a, **k: removed.append(a)))

    async def _stitch(gid, member_ids, chunk_by_id, tenant_id, kb_id):
        assert [chunk_by_id[m]["img_id"] for m in member_ids] == [f"c-{m}" for m in member_ids]
        return f"{kb_id}-{gid}.display.v3", '{"layout": "' + gid + '"}'

    monkeypatch.setattr(ae, "_stitch_group_display", _stitch)
    text = ae.search.index_name("t1")
    base = {"kb_id": "kb1", "doc_id": "d1", ae.VISION_SOURCE_CHUNK_IDS_FIELD: ["a", "b"]}
    store = _RestitchStore({text: {
        "g1": {**base, "artifact_group_id": "g1", "display_img_id": "kb1-g1.display.v1"},
        "g2": {**base, "artifact_group_id": "g2", "display_img_id": "kb1-g2.display.v3"},
        "g3": {**base, "artifact_group_id": "g3", "display_img_id": ""},
        "g4": {**base, "artifact_group_id": "g4", "display_img_id": "kb1-g4.display.v2"},  # v2: no layout yet
    }})
    monkeypatch.setattr(settings, "docStoreConn", store)

    dry = await ae.restitch_group_displays(tenant_id="t1", kb_id="kb1", doc_id="d1", commit=False)
    assert dry == {"current": 1, "restitched": 2, "ocr_only": 1, "kept_old": 0} and store.writes == []
    done = await ae.restitch_group_displays(tenant_id="t1", kb_id="kb1", doc_id="d1", commit=True)
    assert done["restitched"] == 2
    assert store.writes == [
        (text, "g1", {"display_img_id": "kb1-g1.display.v3", "display_members_json": '{"layout": "g1"}'}),
        (text, "g4", {"display_img_id": "kb1-g4.display.v3", "display_members_json": '{"layout": "g4"}'}),
    ]
    assert removed == []  # saved chat sessions still cite the older panels


@pytest.mark.asyncio
async def test_stitch_missing_expected_crop_is_ocr_only_and_no_upload(_stitch_env, monkeypatch):
    # Two members BOTH with img_id; the second crop is gone. The result must be "" (torn),
    # NOT a short one-crop panel — so the guard must return early on the miss, not skip it.
    def _id2image(img_id, _g):
        return _crop(4, 4, "red") if img_id == "c-a" else None  # c-b object gone

    monkeypatch.setattr(ae, "id2image", _id2image)
    chunk_by_id = {"m0": {"id": "m0", "img_id": "c-a"}, "m1": {"id": "m1", "img_id": "c-b"}}
    out = await ae._stitch_group_display("g1", ["m0", "m1"], chunk_by_id, "t1", "kb1")
    assert out == ("", "") and _stitch_env["image2id"] == 0  # torn -> OCR-only, never a short panel


@pytest.mark.asyncio
async def test_stitch_absent_member_is_torn_not_a_text_member(_stitch_env, monkeypatch):
    # P0: a member absent from chunk_by_id is an integrity failure (torn), NOT a text member.
    monkeypatch.setattr(ae, "id2image", lambda _i, _g: _crop(4, 4, "red"))
    out = await ae._stitch_group_display("g1", ["m0", "gone"], {"m0": {"id": "m0", "img_id": "c-a"}}, "t1", "kb1")
    assert out == ("", "") and _stitch_env["image2id"] == 0


@pytest.mark.asyncio
async def test_stitch_all_text_members_is_ocr_only(_stitch_env, monkeypatch):
    monkeypatch.setattr(ae, "id2image", lambda _i, _g: _crop(4, 4, "red"))
    chunk_by_id = {"m0": {"id": "m0"}, "m1": {"id": "m1", "img_id": ""}}  # no crops
    out = await ae._stitch_group_display("g1", ["m0", "m1"], chunk_by_id, "t1", "kb1")
    assert out == ("", "") and _stitch_env["image2id"] == 0  # native-text GROUP -> OCR-only


@pytest.mark.asyncio
async def test_stitch_text_member_interleaved_is_skipped_not_torn(_stitch_env, monkeypatch):
    requested = []

    def _id2image(img_id, _g):
        requested.append(img_id)
        return _crop(4, 4, "red")

    monkeypatch.setattr(ae, "id2image", _id2image)
    # m1 is a text member (no img_id) between two crop members -> skipped, panel = 2 crops.
    chunk_by_id = {"m0": {"id": "m0", "img_id": "c-a"}, "m1": {"id": "m1"}, "m2": {"id": "m2", "img_id": "c-c"}}
    out, layout = await ae._stitch_group_display("g1", ["m0", "m1", "m2"], chunk_by_id, "t1", "kb1")
    assert out == "kb1-g1.display.v3" and requested == ["c-a", "c-c"]  # text member skipped, not a miss
    assert [m["id"] for m in json.loads(layout)["members"]] == ["m0", "m2"]  # no box for the text member


@pytest.mark.asyncio
async def test_stitch_upload_failure_degrades_to_ocr_only(_stitch_env, monkeypatch):
    monkeypatch.setattr(ae, "id2image", lambda _i, _g: _crop(4, 4, "red"))

    async def _boom_image2id(holder, *a, **k):
        holder.pop("image", None)  # image2id best-effort left no img_id

    monkeypatch.setattr(ae, "image2id", _boom_image2id)
    out = await ae._stitch_group_display("g1", ["m0"], {"m0": {"id": "m0", "img_id": "c-a"}}, "t1", "kb1")
    assert out == ("", "")                                    # no img_id set -> OCR-only, no orphan layout


@pytest.mark.asyncio
async def test_stitch_exception_is_swallowed_to_ocr_only(_stitch_env, monkeypatch):
    def _raise(_i, _g):
        raise RuntimeError("storage down")

    monkeypatch.setattr(ae, "id2image", _raise)
    out = await ae._stitch_group_display("g1", ["m0"], {"m0": {"id": "m0", "img_id": "c-a"}}, "t1", "kb1")
    assert out == ("", "")                                    # best-effort: never abort ingestion


@pytest.mark.asyncio
async def test_ordinary_writer_wires_stitched_display_img_id(_write_env, monkeypatch):
    monkeypatch.setattr(ae, "_stitch_group_display", lambda *a, **k: _wrap(("kb1-g1.display.v3", '{"members": []}')))
    groups = [{"artifact_group_id": "g1", "artifact_group_kind": "table",
               "member_ids": ["m0"], "member_keys": ["m0"], "artifact_group_n": 1, "artifact_group_ord": 0}]
    await ae.build_and_index_ordinary_groups(
        tenant_id="t1", kb_id="kb1", doc_id="d1", docnm="d", language="English",
        parser_config={}, groups=groups, chunk_by_id={"m0": {"id": "m0", "content_with_weight": "x"}},
        embedding_model=object(),
    )
    point = _write_env.inserted[0][0][0]
    assert point["display_img_id"] == "kb1-g1.display.v3"  # wired onto the point
    assert point["display_members_json"] == '{"members": []}'


@pytest.mark.asyncio
async def test_vision_writer_wires_stitched_display_img_id(_vision_env, monkeypatch):
    monkeypatch.setattr(ae, "_stitch_group_display", lambda *a, **k: _wrap(("kb1-g1.display.v3", '{"members": []}')))
    groups = [{"artifact_group_id": "g1", "artifact_group_kind": "table",
               "member_ids": ["m0"], "member_keys": ["m0"], "artifact_group_n": 1, "artifact_group_ord": 0}]
    await ae.build_and_index_vision_groups(
        task=_vision_task(), groups=groups, chunk_by_id={"m0": _visual_chunk("m0")}, vision_model=_FakeVisionModel(),
    )
    inserted_vision = [pt for (pts, idx, kb) in _vision_env.inserted for pt in pts if pt.get("vision_scope_kwd") == "group"]
    assert inserted_vision and inserted_vision[0]["display_img_id"] == "kb1-g1.display.v3"
    assert inserted_vision[0]["display_members_json"] == '{"members": []}'


# ---- §5e remint GC (enumerate + delete-by-id; NEVER a must_not delete predicate, which the
# Infinity backend silently drops -> would wipe fresh GROUPs) ----

class _GCStore:
    def __init__(self, groups_by_index=None, existing=("idx", "vidx"), delete_raises=False):
        # groups_by_index: {index: [(point_id, artifact_group_id, kb, doc), ...]}
        self.groups = groups_by_index or {}
        self.existing = set(existing)
        self.delete_raises = delete_raises
        self.deletes = []
        self.searched = []

    def index_exist(self, idx, kb):
        raise AssertionError("invariant 318: the GC probes with index_exist_strict")

    def index_exist_strict(self, idx, kb):
        return idx in self.existing

    def search(self, fields, hl, cond, match, order, off, lim, idx, kbs):
        self.searched.append((cond, idx, kbs))
        return (idx, self.groups.get(idx, [])[off:off + lim])

    def get_fields(self, res, fields):
        _idx, rows = res
        return {pid: {"artifact_group_id": agid, "kb_id": kb, "doc_id": doc} for (pid, agid, kb, doc) in rows}

    def delete(self, condition, idx, kb):
        if self.delete_raises:
            raise RuntimeError("store down")
        self.deletes.append((condition, idx, kb))
        return len(condition.get("id", []))


@pytest.fixture
def _gc_env(monkeypatch):
    from common import settings

    async def _pass(fn, *a, **k):
        return fn(*a, **k)

    monkeypatch.setattr(ae, "thread_pool_exec", _pass)
    monkeypatch.setattr(ae.search, "index_name", lambda _t: "idx")
    monkeypatch.setattr(ae, "vision_index_name", lambda _t, _k, *, generation: "vidx" if generation == 0 else f"vidx_g{generation}")

    def _make(store):
        monkeypatch.setattr(settings, "docStoreConn", store)
        return store

    return _make


@pytest.mark.asyncio
async def test_rc267_gc_sweeps_the_stamped_generation(_gc_env):
    store = _gc_env(_GCStore({"idx": [], "vidx_g2": [("gv_old", "gv_old", "kb1", "d1")], "vidx": [("gv0", "gv0", "kb1", "d1")]},
                             existing=("idx", "vidx", "vidx_g2")))
    removed = await ae.gc_stale_group_points(tenant_id="t1", kb_id="kb1", doc_id="d1", vision_generation=2, keep_gids=set())
    assert removed == {"gv_old"}
    assert {idx for _c, idx, _kb in store.deletes} == {"vidx_g2"}


@pytest.mark.asyncio
async def test_gc_deletes_only_stale_groups_by_id_on_both_indexes(_gc_env):
    store = _gc_env(_GCStore({
        "idx": [("g_old", "g_old", "kb1", "d1"), ("g_new", "g_new", "kb1", "d1")],
        "vidx": [("gv_old", "gv_old", "kb1", "d1"), ("gv_new", "gv_new", "kb1", "d1")],
    }))
    removed = await ae.gc_stale_group_points(tenant_id="t1", kb_id="kb1", doc_id="d1", vision_generation=0, keep_gids={"g_new", "gv_new"})
    assert removed == {"g_old", "gv_old"}  # the CONFIRMED-removed gid set; fresh kept
    by_index = {idx: cond for cond, idx, _kb in store.deletes}
    assert by_index["idx"] == {"id": ["g_old"], "doc_id": ["d1"]}    # delete-by-id, doc-scoped
    assert by_index["vidx"] == {"id": ["gv_old"], "doc_id": ["d1"]}
    # the enumeration itself is scoped to the doc's GROUP points only
    for cond, _idx, kbs in store.searched:
        assert cond["doc_id"] == ["d1"] and cond["vision_scope_kwd"] == ["group"] and kbs == ["kb1"]


@pytest.mark.asyncio
async def test_gc_empty_keep_deletes_every_group(_gc_env):
    store = _gc_env(_GCStore({"idx": [("g_a", "g_a", "kb1", "d1"), ("g_b", "g_b", "kb1", "d1")], "vidx": []}))
    await ae.gc_stale_group_points(tenant_id="t1", kb_id="kb1", doc_id="d1", vision_generation=0, keep_gids=set())
    assert store.deletes[0][0] == {"id": ["g_a", "g_b"], "doc_id": ["d1"]}  # all groups stale


@pytest.mark.asyncio
async def test_gc_provenance_never_deletes_cross_doc_group(_gc_env):
    # get_fields does not filter kb/doc; a cross-(kb,doc) row must NOT be deleted.
    store = _gc_env(_GCStore({"idx": [("g_x", "g_x", "kb1", "OTHER"), ("g_y", "g_y", "kbOTHER", "d1")], "vidx": []}))
    removed = await ae.gc_stale_group_points(tenant_id="t1", kb_id="kb1", doc_id="d1", vision_generation=0, keep_gids=set())
    assert removed == set() and store.deletes == []  # neither cross-doc nor cross-kb touched


@pytest.mark.asyncio
async def test_gc_nothing_stale_issues_no_delete(_gc_env):
    store = _gc_env(_GCStore({"idx": [("g", "g", "kb1", "d1")], "vidx": []}))
    removed = await ae.gc_stale_group_points(tenant_id="t1", kb_id="kb1", doc_id="d1", vision_generation=0, keep_gids={"g"})
    assert removed == set() and store.deletes == []


@pytest.mark.asyncio
async def test_gc_skips_nonexistent_index(_gc_env):
    store = _gc_env(_GCStore({"idx": [("g_old", "g_old", "kb1", "d1")]}, existing=("idx",)))  # vidx absent
    removed = await ae.gc_stale_group_points(tenant_id="t1", kb_id="kb1", doc_id="d1", vision_generation=0, keep_gids=set())
    assert removed == {"g_old"} and [idx for _c, idx, _k in store.deletes] == ["idx"]


@pytest.mark.asyncio
async def test_gc_failure_propagates(_gc_env):
    _gc_env(_GCStore({"idx": [("g_old", "g_old", "kb1", "d1")]}, delete_raises=True))
    with pytest.raises(RuntimeError):
        await ae.gc_stale_group_points(tenant_id="t1", kb_id="kb1", doc_id="d1", vision_generation=0, keep_gids=set())


# ---- §5e-2 ex-member stamp cleanup (clear stale artifact_group_id on chunks whose GROUP was
# confirmed-removed; keyed on the removed set, never "not in keep"; portable MatchAny search) ----

class _MemberStampStore:
    def __init__(self, rows=None, existing=("idx",), clear_refuse=None, clear_raises=False):
        self.rows = rows or []  # (point_id, artifact_group_id, kb, doc)
        self.existing = set(existing)
        self.clear_refuse = set(clear_refuse or [])
        self.clear_raises = clear_raises
        self.cleared = []
        self.searched = []

    def index_exist(self, idx, kb):
        raise AssertionError("invariant 318: the member-stamp GC probes with index_exist_strict")

    def index_exist_strict(self, idx, kb):
        return idx in self.existing

    def search(self, fields, hl, cond, match, order, off, lim, idx, kbs):
        self.searched.append((cond, idx, kbs))
        want = set(cond.get("artifact_group_id") or [])  # emulate must MatchAny on artifact_group_id
        rows = [r for r in self.rows if r[1] in want]
        return ("res", rows[off:off + lim])

    def get_fields(self, res, fields):
        _t, rows = res
        return {pid: {"artifact_group_id": agid, "kb_id": kb, "doc_id": doc} for (pid, agid, kb, doc) in rows}

    def delete_payload_fields(self, index, kb, point_id, keys, expect_doc_id):
        if self.clear_raises:
            raise RuntimeError("store down")
        if point_id in self.clear_refuse:
            return False
        self.cleared.append((point_id, tuple(keys), index, kb, expect_doc_id))
        return True


@pytest.mark.asyncio
async def test_member_stamp_cleanup_clears_only_confirmed_removed(_gc_env):
    # only m0 (gid g_old ∈ removed) is searched/cleared; m1 (g_new) is never even matched.
    store = _gc_env(_MemberStampStore(rows=[("m0", "g_old", "kb1", "d1"), ("m1", "g_new", "kb1", "d1")]))
    cleared = await ae.gc_stale_member_stamps(tenant_id="t1", kb_id="kb1", doc_id="d1", removed_gids={"g_old"})
    assert cleared == 1
    assert store.cleared == [("m0", ("artifact_group_id", "artifact_group_ord"), "idx", "kb1", "d1")]
    for cond, _idx, kbs in store.searched:
        assert cond["doc_id"] == ["d1"] and set(cond["artifact_group_id"]) == {"g_old"} and kbs == ["kb1"]


@pytest.mark.asyncio
async def test_member_stamp_cleanup_empty_removed_is_noop(_gc_env):
    store = _gc_env(_MemberStampStore(rows=[("m0", "g_old", "kb1", "d1")]))
    cleared = await ae.gc_stale_member_stamps(tenant_id="t1", kb_id="kb1", doc_id="d1", removed_gids=set())
    assert cleared == 0 and store.searched == [] and store.cleared == []  # nothing removed -> nothing to clean


@pytest.mark.asyncio
async def test_member_stamp_cleanup_provenance_skips_cross_doc(_gc_env):
    store = _gc_env(_MemberStampStore(rows=[("m0", "g_old", "kb1", "OTHER")]))  # cross-doc row
    cleared = await ae.gc_stale_member_stamps(tenant_id="t1", kb_id="kb1", doc_id="d1", removed_gids={"g_old"})
    assert cleared == 0 and store.cleared == []  # provenance: not this doc -> not cleared


@pytest.mark.asyncio
async def test_member_stamp_cleanup_refused_clear_is_skipped_not_fatal(_gc_env):
    # a False (point gone/cross-doc) is logged + skipped; the sweep continues, count = successes.
    store = _gc_env(_MemberStampStore(rows=[("m0", "g_old", "kb1", "d1"), ("m1", "g_old", "kb1", "d1")],
                                      clear_refuse={"m0"}))
    cleared = await ae.gc_stale_member_stamps(tenant_id="t1", kb_id="kb1", doc_id="d1", removed_gids={"g_old"})
    assert cleared == 1 and [c[0] for c in store.cleared] == ["m1"]


@pytest.mark.asyncio
async def test_member_stamp_cleanup_transport_failure_propagates(_gc_env):
    # a real transport failure RAISES -> propagates (fail-closed; the task retries).
    _gc_env(_MemberStampStore(rows=[("m0", "g_old", "kb1", "d1")], clear_raises=True))
    with pytest.raises(RuntimeError):
        await ae.gc_stale_member_stamps(tenant_id="t1", kb_id="kb1", doc_id="d1", removed_gids={"g_old"})


# ---- P2-1: deterministic abstain-candidate extraction (§3c input; pure, no VLM) ----

def _abstain(chunks, grouped=None):
    return ae.discover_abstain_candidates(chunks, "docX", grouped or set())


def _by_reason(cands, reason):
    return [c for c in cands if c["reason"] == reason]


def test_abstain_caption_fan_ge2_partners():
    # a labelled chunk with >=2 same-(kind,number) partners in +-1 page -> caption_fan (P1 binds
    # only on exactly 1). NOT adjacent, so no formula_split noise between the partners.
    cap = _chunk("cap", 0, label="Figure 2", page=2, text="see figure 2")
    f1 = _chunk("f1", 1, label="Figure 2", page=2, doc_type="image", self_ref="#/pictures/0")
    mid = _chunk("mid", 2, page=2, text="Intervening prose that stands alone.")
    f2 = _chunk("f2", 3, label="Figure 2", page=3, doc_type="image", self_ref="#/pictures/1")
    fans = _by_reason(_abstain([cap, f1, mid, f2]), "caption_fan")
    assert any(set(c["member_ids"]) == {"cap", "f1", "f2"} for c in fans)


def test_abstain_caption_exactly_one_partner_is_not_a_candidate():
    # exactly 1 partner -> P1 binds it (caption_bind) -> NOT an abstain candidate.
    cap = _chunk("cap", 0, label="Figure 2", page=2, text="see figure 2")
    f1 = _chunk("f1", 1, label="Figure 2", page=2, doc_type="image", self_ref="#/pictures/0")
    assert _by_reason(_abstain([cap, f1]), "caption_fan") == []


def test_abstain_caption_zero_partners_is_not_a_candidate():
    # caption-0 has no partner to compare -> dropped from the classes (grok).
    cap = _chunk("cap", 0, label="Figure 9", page=2, text="see figure 9")
    other = _chunk("o", 1, page=2, text="Unrelated prose.")
    assert _abstain([cap, other]) == []


def test_abstain_tie_run_pair():
    # adjacent equal settle keys (same page/order/sub) -> tie_run pair (P1 opaque-refuses).
    a = _chunk("a", 5, sub=0, page=1, text="left half")
    b = _chunk("b", 5, sub=0, page=1, text="right half")
    ties = _by_reason(_abstain([a, b]), "tie_run")
    assert len(ties) == 1 and set(ties[0]["member_ids"]) == {"a", "b"}


def test_abstain_formula_split_two_visual_none_edge():
    # two adjacent images -> adjacency None (images never paragraph-merge) + both visual -> formula_split.
    p0 = _chunk("p0", 0, page=1, doc_type="image", self_ref="#/pictures/0")
    p1 = _chunk("p1", 1, page=1, doc_type="image", self_ref="#/pictures/1")
    fs = _by_reason(_abstain([p0, p1]), "formula_split")
    assert len(fs) == 1 and set(fs[0]["member_ids"]) == {"p0", "p1"}


def test_abstain_broken_ocr_unreadable_tail():
    # prev (text) ends in unrecognised junk, cur starts uppercase -> adjacency None -> broken_ocr.
    prev = _chunk("p", 0, page=1, text="the value is 3¤")   # '¤' not alnum / end / mid / colon
    cur = _chunk("c", 1, page=1, text="Next sentence here.")
    br = _by_reason(_abstain([prev, cur]), "broken_ocr")
    assert len(br) == 1 and set(br[0]["member_ids"]) == {"p", "c"}


def test_abstain_clean_sentence_boundary_is_not_broken_ocr():
    # a clean terminal '.' is a legitimate split, not broken OCR -> no candidate.
    prev = _chunk("p", 0, page=1, text="A complete sentence.")
    cur = _chunk("c", 1, page=1, text="Another complete sentence.")
    assert _abstain([prev, cur]) == []


def test_abstain_excludes_already_grouped_members():
    # a tie_run pair where one member is already grouped by the deterministic pass -> NOT a
    # candidate (the VLM never absorbs a P1 group).
    a = _chunk("a", 5, sub=0, page=1, text="left")
    b = _chunk("b", 5, sub=0, page=1, text="right")
    assert _abstain([a, b], grouped={"a"}) == []


def test_abstain_candidates_for_labelling_pairs_with_ocr_preview():
    # Two tie-run members (equal settle key) neither of which P1 groups → one abstain
    # candidate, paired with the joined member OCR so a labeler sees the crops in context.
    a = _chunk("a", 5, sub=0, page=4, text="left half")
    b = _chunk("b", 5, sub=0, page=4, text="right half")
    out = ae.abstain_candidates_for_labelling([a, b], "doc1")
    assert len(out) == 1
    candidate, preview = out[0]
    assert candidate["member_ids"] == ["a", "b"]
    assert preview == "left half\nright half"


def test_abstain_candidate_shape():
    a = _chunk("a", 5, sub=0, page=4, text="left")
    b = _chunk("b", 5, sub=0, page=4, text="right")
    c = _abstain([a, b])[0]
    assert set(c) == {"reason", "member_ids", "crop_img_ids", "page_num", "walk_positions"}
    assert c["member_ids"] == ["a", "b"] and c["page_num"] == 4


# ---- caption_visual: a labelled caption binds to its adjacent UNLABELLED figure/table (RFC §3c
# extension — the figure region carries the description, not the "Fig N" label, so caption_bind /
# caption_fan never own it). VLM-adjudicated downstream. ----

def test_abstain_caption_visual_binds_adjacent_unlabelled_figure():
    cap = _chunk("cap", 0, label="Figure 9", page=2, text="Figure 9 chemical structure of dioscorin")
    fig = _chunk("fig", 1, page=2, doc_type="image", self_ref="#/pictures/0", text="a described chart")
    cv = _by_reason(_abstain([cap, fig]), "caption_visual")
    assert len(cv) == 1 and set(cv[0]["member_ids"]) == {"cap", "fig"}


def test_abstain_caption_visual_binds_adjacent_unlabelled_table():
    cap = _chunk("cap", 0, label="Table 3", page=1, text="Table 3 herb comparison")
    tbl = _chunk("tbl", 1, page=1, doc_type="table", self_ref="#/tables/0", text="<table><tbody></tbody></table>")
    cv = _by_reason(_abstain([cap, tbl]), "caption_visual")
    assert len(cv) == 1 and set(cv[0]["member_ids"]) == {"cap", "tbl"}


def test_abstain_caption_visual_not_when_partner_is_labelled():
    # figure ALSO carries the label -> caption_bind (deterministic) owns the exact-label pair.
    cap = _chunk("cap", 0, label="Figure 2", page=1, text="see figure 2")
    fig = _chunk("fig", 1, label="Figure 2", page=1, doc_type="image", self_ref="#/pictures/0")
    assert _by_reason(_abstain([cap, fig]), "caption_visual") == []


def test_abstain_caption_visual_yields_to_caption_bind_partner():
    # 'a' has an exact-label partner 'b' (NON-adjacent, so _cv_partner does not exclude it) ->
    # caption_bind owns 'a'; caption_visual must not also claim 'a' via its adjacent image. Isolates
    # the same-label ownership guard (reciprocal cannot catch this: the image has one caption anchor).
    a = _chunk("a", 0, label="Figure 2", page=1, text="figure 2")
    img = _chunk("img", 1, page=1, doc_type="image", self_ref="#/pictures/0")  # adjacent, unlabelled
    x = _chunk("x", 2, page=1, text="Unrelated standalone prose.")
    b = _chunk("b", 3, label="Figure 2", page=1, text="figure 2 also")  # non-adjacent same-label partner
    assert _by_reason(_abstain([a, img, x, b]), "caption_visual") == []


def test_abstain_caption_visual_ambiguous_two_visuals_abstains():
    # a visual on BOTH sides of the caption -> which is its figure is ambiguous -> abstain.
    a = _chunk("a", 0, page=1, doc_type="image", self_ref="#/pictures/0")
    cap = _chunk("cap", 1, label="Figure 5", page=1, text="figure 5")
    b = _chunk("b", 2, page=1, doc_type="image", self_ref="#/pictures/1")
    assert _by_reason(_abstain([a, cap, b]), "caption_visual") == []


def test_abstain_caption_visual_reciprocal_two_captions_one_image_abstains():
    # two captions around ONE image -> the image is claimed by both -> abstain (never fuse a
    # 3-member group via the merge component-union).
    cap1 = _chunk("cap1", 0, label="Figure 1", page=1, text="figure 1")
    fig = _chunk("fig", 1, page=1, doc_type="image", self_ref="#/pictures/0")
    cap2 = _chunk("cap2", 2, label="Figure 2", page=1, text="figure 2")
    assert _by_reason(_abstain([cap1, fig, cap2]), "caption_visual") == []


def test_abstain_caption_visual_disjoint_from_formula_split():
    # caption→image1 (caption_visual) then image1→image2 (formula_split) must NOT both emit, else
    # build_groups_from_merges would union {cap, img1, img2}. The later detectors skip a member a
    # caption_visual already claimed (codex diff-review HIGH).
    cap = _chunk("cap", 0, label="Figure 9", page=1, text="figure 9")
    img1 = _chunk("img1", 1, page=1, doc_type="image", self_ref="#/pictures/0")
    img2 = _chunk("img2", 2, page=1, doc_type="image", self_ref="#/pictures/1")
    cands = _abstain([cap, img1, img2])
    cv = _by_reason(cands, "caption_visual")
    assert len(cv) == 1 and set(cv[0]["member_ids"]) == {"cap", "img1"}
    # no OTHER candidate may touch img1 (a shared member would transitively fuse a 3-member group).
    assert all("img1" not in c["member_ids"] for c in cands if c["reason"] != "caption_visual")


def test_abstain_caption_visual_rejected_pair_does_not_claim_member():
    # caption already deterministically grouped -> caption_visual can't emit for it, and must NOT
    # claim its adjacent image, so a valid formula_split(img1,img2) still surfaces (gpt-6-astra HIGH:
    # cv_claimed must be gated on a real _emit, not the attempt).
    cap = _chunk("cap", 0, label="Figure 9", page=1, text="figure 9")
    img1 = _chunk("img1", 1, page=1, doc_type="image", self_ref="#/pictures/0")
    img2 = _chunk("img2", 2, page=1, doc_type="image", self_ref="#/pictures/1")
    cands = _abstain([cap, img1, img2], grouped={"cap"})
    assert _by_reason(cands, "caption_visual") == []
    fs = _by_reason(cands, "formula_split")
    assert len(fs) == 1 and set(fs[0]["member_ids"]) == {"img1", "img2"}


def test_abstain_caption_visual_suppressed_for_fan_caption():
    # a caption that is a >=2 fan anchor is surfaced ONLY as caption_fan, never also caption_visual.
    cap = _chunk("cap", 0, label="Figure 2", page=2, text="figure 2")
    fig = _chunk("fig", 1, page=2, doc_type="image", self_ref="#/pictures/0")  # unlabelled, adjacent
    f1 = _chunk("f1", 2, label="Figure 2", page=2, text="figure 2 again")
    f2 = _chunk("f2", 3, label="Figure 2", page=3, text="figure 2 continued")
    cands = _abstain([cap, fig, f1, f2])
    assert any(c["reason"] == "caption_fan" for c in cands)
    assert _by_reason(cands, "caption_visual") == []


def test_abstain_caption_visual_excludes_already_grouped_figure():
    # the deterministic pass already grouped the figure -> the VLM lane never re-touches it.
    cap = _chunk("cap", 0, label="Figure 9", page=2, text="figure 9")
    fig = _chunk("fig", 1, page=2, doc_type="image", self_ref="#/pictures/0")
    assert _by_reason(_abstain([cap, fig], grouped={"fig"}), "caption_visual") == []


# ---- P2-2: residual-VLM adjudicator (§3c) — configured model, fail-closed to abstain ----

def test_parse_adjudication_fail_closed():
    assert ae._parse_adjudication('{"decision":"merge","member_ids":["a","b"]}', ["a", "b"]) == ("merge", ["a", "b"])
    assert ae._parse_adjudication('prefix {"decision":"merge","member_ids":["a","b"]} suffix', ["a", "b"]) == ("merge", ["a", "b"])
    assert ae._parse_adjudication('{"decision":"split","member_ids":[]}', ["a", "b"]) == ("split", None)
    assert ae._parse_adjudication('{"decision":"abstain"}', ["a", "b"]) == ("abstain", None)
    # A reply without a JSON decision is a failed call, not the model declining (review 2026-09-24):
    assert ae._parse_adjudication("not json at all", ["a", "b"]) == ("error", None)
    assert ae._parse_adjudication("", ["a", "b"]) == ("error", None)
    assert ae._parse_adjudication('{"member_ids":["a","b"]}', ["a", "b"]) == ("error", None)
    # merge with a non-subset / <2 valid ids -> abstain
    assert ae._parse_adjudication('{"decision":"merge","member_ids":["a","zzz"]}', ["a", "b"]) == ("abstain", None)
    assert ae._parse_adjudication('{"decision":"merge","member_ids":["a"]}', ["a", "b"]) == ("abstain", None)
    # extras among an otherwise ≥2 valid set is still not a real subset
    assert ae._parse_adjudication('{"decision":"merge","member_ids":["a","b","zzz"]}', ["a", "b"]) == ("abstain", None)
    # missing / empty ids on merge must not fall back to the full candidate
    assert ae._parse_adjudication('{"decision":"merge"}', ["a", "b"]) == ("abstain", None)
    assert ae._parse_adjudication('{"decision":"merge","member_ids":[]}', ["a", "b"]) == ("abstain", None)
    # a real ≥2 subset (caption-fan pick) is kept
    assert ae._parse_adjudication('{"decision":"merge","member_ids":["a","c"]}', ["a", "b", "c"]) == ("merge", ["a", "c"])


def _cand(member_ids, crops=None, reason="tie_run"):
    return {"reason": reason, "member_ids": list(member_ids),
            "crop_img_ids": list(crops or [f"c-{m}" for m in member_ids]),
            "page_num": 1, "walk_positions": list(range(len(member_ids)))}


@pytest.fixture
def _adj_env(monkeypatch):
    from common import settings

    async def _pass(fn, *a, **k):
        return fn(*a, **k)

    monkeypatch.setattr(ae, "thread_pool_exec", _pass)
    monkeypatch.setattr(ae, "load_prompt", lambda _n: "SYSTEM PROMPT")
    monkeypatch.setattr(ae, "id2image", lambda cid, _g: None if cid in ("MISSING", "kb1-UNREADABLE") else object())
    # obj_exist: an UNREADABLE crop exists in storage but its read failed (transient).
    monkeypatch.setattr(settings, "STORAGE_IMPL", SimpleNamespace(
        get=lambda **k: b"", obj_exist=lambda bucket, filename, tenant_id=None: filename == "UNREADABLE"))
    monkeypatch.setattr("api.db.services.vision_pipeline._image_to_data_uri",
                        lambda im: ("data:image/jpeg;base64,x" if im is not None else None))

    calls = {"n": 0, "images": [], "resolve": 0}

    def _resolve(_t, _ty, mid):
        calls["resolve"] += 1
        return {"llm_name": mid}

    monkeypatch.setattr("api.db.joint_services.tenant_model_service.get_model_config_by_id", _resolve)

    def _install(replies, resolve_raises=False):
        if resolve_raises:
            def _boom(*a, **k):
                raise RuntimeError("no such model")
            monkeypatch.setattr("api.db.joint_services.tenant_model_service.get_model_config_by_id", _boom)

        class _Bundle:
            def __init__(self, *a, **k):
                pass

            async def async_chat(self, system, history, gen_conf, images=None, **k):
                calls["images"].append(images)
                i = calls["n"]
                calls["n"] += 1
                r = replies[i] if i < len(replies) else replies[-1]
                if isinstance(r, Exception):
                    raise r
                return r

        monkeypatch.setattr("api.db.services.llm_service.LLMBundle", _Bundle)
        return calls

    return _install


@pytest.mark.asyncio
async def test_adjudicate_merge_subset_becomes_edge(_adj_env):
    _adj_env(['{"decision":"merge","member_ids":["a","b"]}'])
    merges = await ae.adjudicate_abstain_candidates(
        candidates=[_cand(["a", "b"])], tenant_id="t1", kb_id="kb1", model_id="qwen-vl")
    assert merges == {frozenset({"a", "b"})}


@pytest.mark.asyncio
async def test_adjudicate_split_and_abstain_make_no_edge(_adj_env):
    _adj_env(['{"decision":"split"}', '{"decision":"abstain"}'])
    merges = await ae.adjudicate_abstain_candidates(
        candidates=[_cand(["a", "b"]), _cand(["c", "d"])], tenant_id="t1", kb_id="kb1", model_id="qwen-vl")
    assert merges == set()


@pytest.mark.asyncio
async def test_adjudicate_no_model_is_lane_off(_adj_env):
    calls = _adj_env(['{"decision":"merge","member_ids":["a","b"]}'])
    merges = await ae.adjudicate_abstain_candidates(
        candidates=[_cand(["a", "b"])], tenant_id="t1", kb_id="kb1", model_id="")
    assert merges == set() and calls["n"] == 0 and calls["resolve"] == 0  # never resolved / called the VLM


@pytest.mark.asyncio
async def test_adjudicate_unresolvable_configured_model_is_a_lane_failure(_adj_env):
    # invariant 153: a CONFIGURED model that cannot be resolved is a failure, not "lane off".
    calls = _adj_env(['{"decision":"merge","member_ids":["a","b"]}'], resolve_raises=True)
    with pytest.raises(ae.ResidualVlmLaneError) as err:
        await ae.adjudicate_abstain_candidates(
            candidates=[_cand(["a", "b"])], tenant_id="t1", kb_id="kb1", model_id="bad")
    assert err.value.merges == set() and calls["n"] == 0  # bundle unresolved -> no VLM call


@pytest.mark.asyncio
async def test_adjudicate_missing_crop_abstains_that_candidate(_adj_env):
    calls = _adj_env(['{"decision":"merge","member_ids":["a","b"]}'])
    merges = await ae.adjudicate_abstain_candidates(
        candidates=[_cand(["a", "b"], crops=["c-a", "MISSING"])], tenant_id="t1", kb_id="kb1", model_id="qwen-vl")
    assert merges == set() and calls["n"] == 0  # never called the VLM without all crops


@pytest.mark.asyncio
async def test_adjudicate_crop_count_mismatch_abstains(_adj_env):
    calls = _adj_env(['{"decision":"merge","member_ids":["a","b"]}'])
    merges = await ae.adjudicate_abstain_candidates(
        candidates=[_cand(["a", "b"], crops=["c-a"])], tenant_id="t1", kb_id="kb1", model_id="qwen-vl")
    assert merges == set() and calls["n"] == 0  # one crop for two members → missing crop, no group


@pytest.mark.asyncio
async def test_adjudicate_llm_error_fails_the_lane_but_keeps_the_answered_merges(_adj_env):
    _adj_env(['{"decision":"merge","member_ids":["a","b"]}', RuntimeError("boom")])
    with pytest.raises(ae.ResidualVlmLaneError) as err:
        await ae.adjudicate_abstain_candidates(
            candidates=[_cand(["a", "b"]), _cand(["c", "d"])], tenant_id="t1", kb_id="kb1", model_id="qwen-vl")
    assert err.value.merges == {frozenset({"a", "b"})}  # the merge answered before the error is kept
    assert err.value.stats["error"] == 1


@pytest.mark.asyncio
async def test_adjudicate_error_reply_is_an_error_not_an_abstain(_adj_env):
    # 2026-09-23: an unreachable model came back as "**ERROR**: ..." replies and was logged as
    # abstain: 1816, error: 0 — the outage was hidden and the doc stamped as done.
    _adj_env(["**ERROR**: 111 - Connection refused"])
    with pytest.raises(ae.ResidualVlmLaneError) as err:
        await ae.adjudicate_abstain_candidates(
            candidates=[_cand(["a", "b"]), _cand(["c", "d"])], tenant_id="t1", kb_id="kb1", model_id="qwen-vl")
    assert err.value.stats["error"] == 2 and err.value.stats["abstain"] == 0


class _FakeRedis:
    def __init__(self):
        self.h = {}

    def hget(self, key, field):
        return self.h.get(key, {}).get(field)

    def hset(self, key, field, value):
        self.h.setdefault(key, {})[field] = value

    def delete(self, key):
        self.h.pop(key, None)


@pytest.mark.asyncio
async def test_adjudicate_retry_reasks_only_the_failed_candidates(_adj_env, monkeypatch):
    # 153e: ~6% of hosted-VLM calls failed transiently; a failed run left the doc unstamped and the
    # retry re-asked all ~1,800 candidates (hours, paid), failing again — it could never finish.
    import rag.utils.redis_conn as redis_conn

    fake = _FakeRedis()
    monkeypatch.setattr(redis_conn, "REDIS_CONN", SimpleNamespace(REDIS=fake))
    cands = [_cand(["a", "b"]), _cand(["c", "d"]), _cand(["e", "f"])]
    calls = _adj_env(['{"decision":"merge","member_ids":["a","b"]}', RuntimeError("502"), '{"decision":"split"}'])
    with pytest.raises(ae.ResidualVlmLaneError):
        await ae.adjudicate_abstain_candidates(candidates=cands, tenant_id="t1", kb_id="kb1", model_id="vl", doc_id="d1")
    assert calls["n"] == 2  # inv-212: no call after the first error

    calls = _adj_env(['{"decision":"merge","member_ids":["c","d"]}', '{"decision":"split"}'])
    calls["n"] = 0
    merges = await ae.adjudicate_abstain_candidates(candidates=cands, tenant_id="t1", kb_id="kb1", model_id="vl", doc_id="d1")
    assert calls["n"] == 2  # only the failed and the never-asked candidates were asked
    assert merges == {frozenset({"a", "b"}), frozenset({"c", "d"})}

    # inv-156: a complete run KEEPS the answers, so a re-enrichment (version bump) asks nothing again.
    calls = _adj_env(['{"decision":"abstain"}'])
    calls["n"] = 0
    again = await ae.adjudicate_abstain_candidates(candidates=cands, tenant_id="t1", kb_id="kb1", model_id="vl", doc_id="d1")
    assert calls["n"] == 0 and again == merges


@pytest.mark.asyncio
async def test_adjudicate_stored_answer_is_not_reused_for_another_model(_adj_env, monkeypatch):
    import rag.utils.redis_conn as redis_conn

    monkeypatch.setattr(redis_conn, "REDIS_CONN", SimpleNamespace(REDIS=_FakeRedis()))
    cands = [_cand(["a", "b"]), _cand(["c", "d"])]
    _adj_env(['{"decision":"merge","member_ids":["a","b"]}', RuntimeError("502")])
    with pytest.raises(ae.ResidualVlmLaneError):
        await ae.adjudicate_abstain_candidates(candidates=cands, tenant_id="t1", kb_id="kb1", model_id="vl-1", doc_id="d1")
    calls = _adj_env(['{"decision":"split"}'])
    calls["n"] = 0
    merges = await ae.adjudicate_abstain_candidates(candidates=cands, tenant_id="t1", kb_id="kb1", model_id="vl-2", doc_id="d1")
    assert calls["n"] == 2 and merges == set()


@pytest.mark.asyncio
async def test_adjudicate_cancel_propagates_and_is_not_an_error(_adj_env):
    # 153f: the check runs per candidate OUTSIDE _adjudicate_candidate's catch-all, so a cancel
    # stops the lane instead of being counted as one failed call and the loop carrying on.
    from common.exceptions import TaskCanceledException

    calls = _adj_env(['{"decision":"split"}'])
    seen = {"n": 0}

    def _cancel_after_first():
        seen["n"] += 1
        if seen["n"] > 1:
            raise TaskCanceledException("canceled")

    with pytest.raises(TaskCanceledException):
        await ae.adjudicate_abstain_candidates(
            candidates=[_cand(["a", "b"]), _cand(["c", "d"]), _cand(["e", "f"])],
            tenant_id="t1", kb_id="kb1", model_id="vl", cancel_check=_cancel_after_first)
    assert calls["n"] == 1  # stopped before the second VLM call


class _LeaseLost(Exception):
    pass


@pytest.mark.asyncio
async def test_adjudicate_lost_lease_after_the_call_writes_no_decision(_adj_env, monkeypatch):
    # inv-221 (RC-60): one call can outlast the 1800 s lease; a document delete then drops the hash,
    # and a store.put without a check recreated it for a document that is gone.
    import rag.utils.redis_conn as redis_conn

    fake = _FakeRedis()
    monkeypatch.setattr(redis_conn, "REDIS_CONN", SimpleNamespace(REDIS=fake))
    calls = _adj_env(['{"decision":"merge","member_ids":["a","b"]}'])
    checks = {"n": 0}

    def _lease_lost_during_call():
        checks["n"] += 1
        if checks["n"] > 1:  # the per-candidate check passes; the lease is gone once the call returns
            raise _LeaseLost()

    with pytest.raises(_LeaseLost):
        await ae.adjudicate_abstain_candidates(
            candidates=[_cand(["a", "b"])], tenant_id="t1", kb_id="kb1", model_id="vl", doc_id="d1",
            cancel_check=_lease_lost_during_call)
    assert calls["n"] == 1 and checks["n"] == 2
    assert fake.h == {}  # nothing written after the lease was lost


@pytest.mark.asyncio
async def test_adjudicate_checks_once_more_only_before_a_store_write(_adj_env, monkeypatch):
    # inv-221: a held lease still stores the answer; the extra check runs only for a write, so a
    # store-less caller, a reused answer and an error see one check per candidate.
    import rag.utils.redis_conn as redis_conn

    fake = _FakeRedis()
    monkeypatch.setattr(redis_conn, "REDIS_CONN", SimpleNamespace(REDIS=fake))
    checks = {"n": 0}

    def _count():
        checks["n"] += 1

    cands = [_cand(["a", "b"]), _cand(["c", "d"])]
    _adj_env(['{"decision":"merge","member_ids":["a","b"]}', '{"decision":"split"}'])
    merges = await ae.adjudicate_abstain_candidates(
        candidates=cands, tenant_id="t1", kb_id="kb1", model_id="vl", doc_id="d1", cancel_check=_count)
    assert merges == {frozenset({"a", "b"})} and checks["n"] == 4  # 2 candidates + 2 writes
    assert sum(len(v) for v in fake.h.values()) == 2

    checks["n"] = 0
    calls = _adj_env(['{"decision":"abstain"}'])
    calls["n"] = 0
    again = await ae.adjudicate_abstain_candidates(
        candidates=cands, tenant_id="t1", kb_id="kb1", model_id="vl", doc_id="d1", cancel_check=_count)
    assert again == merges and calls["n"] == 0 and checks["n"] == 2  # reused: no write, no extra check

    checks["n"] = 0
    _adj_env(['{"decision":"merge","member_ids":["a","b"]}'])
    await ae.adjudicate_abstain_candidates(
        candidates=[_cand(["a", "b"])], tenant_id="t1", kb_id="kb1", model_id="vl", cancel_check=_count)
    assert checks["n"] == 1  # no doc_id: no store, no extra check

    checks["n"] = 0
    _adj_env([RuntimeError("502")])
    with pytest.raises(ae.ResidualVlmLaneError):
        await ae.adjudicate_abstain_candidates(
            candidates=[_cand(["e", "f"])], tenant_id="t1", kb_id="kb1", model_id="vl", doc_id="d1", cancel_check=_count)
    assert checks["n"] == 1  # an error is not stored, so no extra check


class _Canceled(Exception):
    pass


def _raise_canceled():
    raise _Canceled()


_GROUP = {"artifact_group_id": "g1", "member_ids": ["a", "b"], "artifact_group_kind": "paragraph"}


@pytest.mark.asyncio
async def test_ordinary_group_writer_checks_cancel_before_each_group(monkeypatch):
    # 153f: a cancel stops the writer before the next GROUP is embedded/written.
    monkeypatch.setattr(ae, "_join_member_ocr", lambda *a: pytest.fail("worked past a cancel"))
    with pytest.raises(_Canceled):
        await ae.build_and_index_ordinary_groups(
            tenant_id="t", kb_id="kb", doc_id="d", docnm="x", language="English", parser_config={},
            groups=[_GROUP], chunk_by_id={}, embedding_model=None, cancel_check=_raise_canceled)


@pytest.mark.asyncio
async def test_vision_group_writer_checks_cancel_before_each_group(monkeypatch):
    monkeypatch.setattr(ae, "_member_region_candidates", lambda *a: pytest.fail("worked past a cancel"))
    task = {"doc_id": "d", "kb_id": "kb", "tenant_id": "t", "name": "x", "parser_config": {}, "kb_parser_config": {}, "vision_generation": 0}
    with pytest.raises(_Canceled):
        await ae.build_and_index_vision_groups(
            task=task, groups=[_GROUP], chunk_by_id={}, vision_model=None, cancel_check=_raise_canceled)


@pytest.mark.asyncio
async def test_heading_reembed_checks_cancel_before_each_embedding(monkeypatch):
    async def _fake_reembed(**kw):
        await kw["recompute_embed"]("Heading\nbody")
        pytest.fail("worked past a cancel")

    monkeypatch.setattr(ae, "reembed_heading_prefixes", _fake_reembed)
    with pytest.raises(_Canceled):
        await ae.reembed_heading_prefixes_for_doc(
            tenant_id="t", kb_id="kb", doc_id="d", docnm="x", language="English", parser_config={},
            ordered_chunks=[], embedding_model=None, enabled=True, cancel_check=_raise_canceled)


@pytest.mark.asyncio
async def test_adjudicate_unreadable_existing_crop_is_an_error_not_a_missing_crop(_adj_env):
    # Review 2026-09-24: the storage client returns None for a failed read too; counted as
    # no_crop, a transient storage fault let the run complete and stamp.
    calls = _adj_env(['{"decision":"merge","member_ids":["a","b"]}'])
    with pytest.raises(ae.ResidualVlmLaneError) as err:
        await ae.adjudicate_abstain_candidates(
            candidates=[_cand(["a", "b"], crops=["c-a", "kb1-UNREADABLE"])], tenant_id="t1", kb_id="kb1", model_id="vl")
    assert err.value.stats["error"] == 1 and err.value.stats["no_crop"] == 0 and calls["n"] == 0


def test_decision_field_depends_on_reason_and_parse_generation():
    # Review 2026-09-24: a reparse re-renders crops under the same ids, and the reason is in the
    # prompt — neither may reuse an old answer.
    cand = _cand(["a", "b"])
    base = ae._decision_field("vl", cand, "gen-1")
    assert base != ae._decision_field("vl", cand, "gen-2")
    assert base != ae._decision_field("vl", {**cand, "reason": "caption_fan"}, "gen-1")
    assert base == ae._decision_field("vl", dict(cand), "gen-1")


def test_section_is_not_merged_into_the_next_one_by_a_trailing_comma():
    # Review 2026-09-24: body1 ending in "," glued heading2 on through the paragraph rule, and the
    # section edges then made both sections one group.
    chunks = [
        _h("h1", 1, "First section", 5),
        _t("b1", 2, "The body ends mid-list,", 5),
        _h("h2", 3, "Second section", 5),
        _t("b2", 4, "Second body.", 5),
    ]
    groups, _states = ae.discover_artifact_groups(chunks, "doc")
    assert _group_of(groups, "h1")["member_ids"] == ["h1", "b1"]
    assert _group_of(groups, "h2")["member_ids"] == ["h2", "b2"]


@pytest.mark.asyncio
async def test_stitch_never_strips_a_visual_members_crop(_stitch_env, monkeypatch):
    # Review 2026-09-24: a figure whose own light band looked like a separator lost real content.
    # Only TEXT members' parser crops carry context; tables/pictures are taken as they are.
    crop = _parser_crop("x @@1\t50.0\t300.0\t400.0\t430.0##")  # has context bands
    monkeypatch.setattr(ae, "id2image", lambda img_id, _g: crop)
    chunk_by_id = {"m0": {"id": "m0", "img_id": "c-a", "doc_type_kwd": "image"}}
    await ae._stitch_group_display("g1", ["m0"], chunk_by_id, "t1", "kb1")
    assert _stitch_env["panel"].size == crop.size


def _five_cands():
    return [_cand([f"m{i}a", f"m{i}b"]) for i in range(5)]


def _merge_reply(i):
    return '{"decision":"merge","member_ids":["m%da","m%db"]}' % (i, i)


@pytest.mark.asyncio
async def test_adjudicate_stops_calling_after_the_first_error(_adj_env):
    # RC-46 / inv-212: a dead endpoint cost one paid call per candidate per run; now the lane
    # stops at the first error and the rest are errors without a call.
    calls = _adj_env([_merge_reply(0), "**ERROR**: 502", _merge_reply(2)])
    with pytest.raises(ae.ResidualVlmLaneError) as err:
        await ae.adjudicate_abstain_candidates(candidates=_five_cands(), tenant_id="t1", kb_id="kb1", model_id="vl")
    assert calls["n"] == 2
    assert err.value.stats["error"] == 4 and err.value.stats["calls"] == 2 and err.value.stats["merge"] == 1
    assert err.value.merges == {frozenset({"m0a", "m0b"})}


@pytest.mark.asyncio
async def test_adjudicate_call_cap_overflow_is_an_error_never_a_silent_stamp(_adj_env, monkeypatch):
    # RC-46 + RC-47 / inv-212: the old positional max_calls counted overflow apart from errors,
    # so a capped run stamped and the skipped candidates were never asked.
    from common import constants

    monkeypatch.setattr(constants, "ARTIFACT_ENRICHMENT_VLM_CALL_CAP", 3)
    calls = _adj_env([_merge_reply(i) for i in range(5)])
    with pytest.raises(ae.ResidualVlmLaneError) as err:
        await ae.adjudicate_abstain_candidates(candidates=_five_cands(), tenant_id="t1", kb_id="kb1", model_id="vl")
    assert calls["n"] == 3
    stats = err.value.stats
    assert stats["calls"] == 3 and stats["error"] == 2 and stats["stopped_at_cap"] is True and "overflow" not in stats
    assert err.value.merges == {frozenset({f"m{i}a", f"m{i}b"}) for i in range(3)}


@pytest.mark.asyncio
async def test_adjudicate_call_cap_counts_only_store_misses(_adj_env, monkeypatch):
    # inv-212: a stored answer is free; only real adjudications count against the cap, and a
    # stored answer is still reused after the lane stopped.
    import rag.utils.redis_conn as redis_conn
    from common import constants

    monkeypatch.setattr(redis_conn, "REDIS_CONN", SimpleNamespace(REDIS=_FakeRedis()))
    cands = _five_cands()[:3]
    _adj_env([_merge_reply(0), _merge_reply(1), _merge_reply(2)])
    await ae.adjudicate_abstain_candidates(candidates=cands[:2], tenant_id="t1", kb_id="kb1", model_id="vl", doc_id="d1")

    monkeypatch.setattr(constants, "ARTIFACT_ENRICHMENT_VLM_CALL_CAP", 1)
    calls = _adj_env([_merge_reply(2)])
    calls["n"] = 0
    merges = await ae.adjudicate_abstain_candidates(candidates=cands, tenant_id="t1", kb_id="kb1", model_id="vl", doc_id="d1")
    assert calls["n"] == 1 and len(merges) == 3

    # The cap stops the lane after one call; the three stored answers after the stop are still reused.
    monkeypatch.setattr(constants, "ARTIFACT_ENRICHMENT_VLM_CALL_CAP", 1)
    calls = _adj_env([_merge_reply(3), _merge_reply(4)])
    calls["n"] = 0
    order = [_five_cands()[3], _five_cands()[4]] + cands
    with pytest.raises(ae.ResidualVlmLaneError) as err:
        await ae.adjudicate_abstain_candidates(candidates=order, tenant_id="t1", kb_id="kb1", model_id="vl", doc_id="d1")
    assert calls["n"] == 1
    assert err.value.stats["reused"] == 3 and err.value.stats["error"] == 1 and err.value.stats["stopped_at_cap"] is True


@pytest.mark.asyncio
async def test_adjudicate_call_cap_never_spends_on_a_candidate_without_a_call(_adj_env, monkeypatch):
    # Review (Codex, 2026-11-01): no_crop and the < 2-member abstain end before the model call and
    # are never stored; counted against the cap they would spend it again on every run and the
    # candidates behind them would never be asked.
    from common import constants

    monkeypatch.setattr(constants, "ARTIFACT_ENRICHMENT_VLM_CALL_CAP", 2)
    calls = _adj_env([_merge_reply(0), _merge_reply(1)])
    cands = [_cand(["x", "y"], crops=["MISSING", "MISSING"]), _cand(["z"]), _cand(["p", "q"], crops=["MISSING"])]
    cands += _five_cands()[:2]
    merges = await ae.adjudicate_abstain_candidates(candidates=cands, tenant_id="t1", kb_id="kb1", model_id="vl")
    assert calls["n"] == 2 and len(merges) == 2


@pytest.mark.asyncio
async def test_adjudicate_negative_call_cap_is_refused(_adj_env, monkeypatch):
    from common import constants

    monkeypatch.setattr(constants, "ARTIFACT_ENRICHMENT_VLM_CALL_CAP", -1)
    calls = _adj_env([_merge_reply(0)])
    with pytest.raises(ValueError):
        await ae.adjudicate_abstain_candidates(candidates=_five_cands(), tenant_id="t1", kb_id="kb1", model_id="vl")
    assert calls["n"] == 0


@pytest.mark.asyncio
async def test_adjudicate_passes_per_member_crops_as_images(_adj_env):
    calls = _adj_env(['{"decision":"merge","member_ids":["a","b"]}'])
    await ae.adjudicate_abstain_candidates(
        candidates=[_cand(["a", "b"])], tenant_id="t1", kb_id="kb1", model_id="qwen-vl")
    assert calls["images"][0] == ["data:image/jpeg;base64,x", "data:image/jpeg;base64,x"]  # one per member crop


# ---- P2-4b: eval decision snapshot (full per-candidate raw decision, not just merges) ----

@pytest.mark.asyncio
async def test_adjudicate_decisions_for_eval_keeps_split_and_abstain(_adj_env):
    _adj_env(['{"decision":"merge","member_ids":["a","b"]}', '{"decision":"split"}'])
    out = await ae.adjudicate_decisions_for_eval(
        candidates=[_cand(["a", "b"]), _cand(["c", "d"])], tenant_id="t1", kb_id="kb1", model_id="qwen-vl")
    assert [d["decision"] for d in out] == ["merge", "split"]  # split preserved, not collapsed
    assert out[0]["merged_ids"] == ["a", "b"] and out[1]["merged_ids"] is None


@pytest.mark.asyncio
async def test_adjudicate_decisions_for_eval_unresolvable_bundle_marks_lane_off(_adj_env):
    _adj_env(['{"decision":"merge","member_ids":["a","b"]}'], resolve_raises=True)
    out = await ae.adjudicate_decisions_for_eval(
        candidates=[_cand(["a", "b"]), _cand(["c", "d"])], tenant_id="t1", kb_id="kb1", model_id="qwen-vl")
    # "lane_off" is DISTINCT from a genuine abstain — the caller can tell the lane never ran.
    assert [d["decision"] for d in out] == ["lane_off", "lane_off"]


# ---- P3: heading-prefix re-embed — the pure work-list resolver ----

def _heading(cid, order, text):
    return _chunk(cid, order, text=text,
                  blocks=[{"layout": "section_header", "matched_by_tag": True, "text": text}])


def _body(cid, order, text):
    return _chunk(cid, order, text=text,
                  blocks=[{"layout": "text", "matched_by_tag": True, "text": text}])


def test_heading_prefix_applies_to_children_under_the_nearest_header():
    chunks = [_heading("h1", 1, "Introduction"), _body("b1", 2, "The study began in 1990.")]
    assert ae.plan_heading_prefixes(chunks) == [("b1", "Introduction")]


def test_heading_prefix_skips_the_heading_itself_and_front_matter():
    chunks = [_body("pre", 1, "Copyright notice."), _heading("h1", 2, "Methods"), _body("b1", 3, "We sampled ten sites.")]
    out = ae.plan_heading_prefixes(chunks)
    assert ("pre", "Methods") not in out and all(cid != "h1" for cid, _ in out)
    assert out == [("b1", "Methods")]  # only the child after the header


def test_heading_prefix_skips_child_already_starting_with_heading():
    chunks = [_heading("h1", 1, "Results"), _body("b1", 2, "Results show a clear trend.")]
    assert ae.plan_heading_prefixes(chunks) == []  # already carries the heading


def test_heading_prefix_nearest_subheading_wins():
    chunks = [_heading("h1", 1, "Chapter 1"), _body("b1", 2, "Intro para."),
              _heading("h2", 3, "Section 1.1"), _body("b2", 4, "Detail para.")]
    assert ae.plan_heading_prefixes(chunks) == [("b1", "Chapter 1"), ("b2", "Section 1.1")]


def test_heading_prefix_never_targets_an_unplaced_child():
    child = _body("u", 2, "Loose text.")
    del child["chunk_order_int"], child["chunk_sub_ord_int"]
    assert ae.plan_heading_prefixes([_heading("h1", 1, "Methods"), child]) == []


def test_heading_prefix_unplaced_heading_makes_scope_unknown_until_next_placed_heading():
    # An unplaced heading on page 2 may be the one in scope for page-2+ children; a placed
    # heading on a LATER page restores certainty. Page-1 children are unaffected.
    h1, b1 = _heading("h1", 1, "Chapter 1"), _body("b1", 2, "Page one text.")
    b2 = _body("b2", 3, "Page two text.")
    b2["page_num_int"] = ["2"]
    ghost = _heading("gh", 0, "Section 1.1")
    ghost["page_num_int"] = ["2"]
    del ghost["chunk_order_int"], ghost["chunk_sub_ord_int"]
    h3, b3 = _heading("h3", 4, "Chapter 2"), _body("b3", 5, "Page three text.")
    h3["page_num_int"] = b3["page_num_int"] = ["3"]
    out = ae.plan_heading_prefixes([h1, b1, b2, ghost, h3, b3])
    assert out == [("b1", "Chapter 1"), ("b3", "Chapter 2")]


def test_heading_prefix_skips_empty_child():
    chunks = [_heading("h1", 1, "Discussion"), _body("b1", 2, "")]
    assert ae.plan_heading_prefixes(chunks) == []


def test_heading_prefix_word_boundary_not_raw_prefix():
    # kimi P3a M1: a numbered/short heading must NOT false-skip a child that merely shares a prefix.
    # "2.10 ..." does not start with heading "2.1" AT A WORD BOUNDARY, so it must be prefixed.
    assert ae.plan_heading_prefixes([_heading("h", 1, "2.1"), _body("b", 2, "2.10 additional cases")]) == [("b", "2.1")]
    assert ae.plan_heading_prefixes([_heading("h", 1, "Part"), _body("b", 2, "Partitioning the data")]) == [("b", "Part")]
    # a genuine prefix at a boundary (space or punctuation) is still correctly skipped
    assert ae.plan_heading_prefixes([_heading("h", 1, "Results"), _body("b", 2, "Results: a clear trend")]) == []
    assert ae.plan_heading_prefixes([_heading("h", 1, "2.1"), _body("b", 2, "2.1 the first case")]) == []


def test_heading_prefix_uses_only_first_line_of_header():
    # kimi P3a M2: a header chunk that also captured body text prefixes only the heading line.
    chunks = [_heading("h1", 1, "Methods\nWe used a survey."), _body("b1", 2, "Details follow.")]
    assert ae.plan_heading_prefixes(chunks) == [("b1", "Methods")]


def test_heading_prefix_empty_header_keeps_prior_scope():
    # kimi P3a L1: an empty section_header is not a child and does not clear the current heading.
    chunks = [_heading("h1", 1, "Methods"), _heading("h2", 2, ""), _body("b1", 3, "Body text.")]
    assert ae.plan_heading_prefixes(chunks) == [("b1", "Methods")]


# ---- P3b: the re-embed writer (apply / roll back, content_with_weight untouched) ----

class _FakeReembedStore:
    def __init__(self, points):
        self.points = {p["id"]: dict(p) for p in points}
        self.writes = []

    async def get_point(self, cid):
        p = self.points.get(cid)
        return dict(p) if p is not None else None

    async def write_point(self, point):
        self.writes.append(point["id"])
        self.points[point["id"]] = dict(point)
        return []  # no errors


async def _recompute(embed_text, evidence=None):
    # Deterministic stand-in for tokenize+embedding: lexical = lowercased text, dense = [len].
    # ``evidence`` (the stored row, on rollback; invariant 184) does not change the stand-in.
    return {"content_ltks": embed_text.lower(), "content_sm_ltks": embed_text.lower(), "q_8_vec": [float(len(embed_text))]}


@pytest.mark.asyncio
async def test_reembed_applies_prefix_without_touching_content_with_weight():
    chunks = [_heading("h1", 1, "Methods"), _body("b1", 2, "We sampled sites.")]
    store = _FakeReembedStore([
        {"id": "b1", "doc_id": "d1", "content_with_weight": "We sampled sites.", "heading_prefix_kwd": ""},
    ])
    applied, rolled, skipped = await ae.reembed_heading_prefixes(
        ordered_chunks=chunks, doc_id="d1", enabled=True,
        get_point=store.get_point, write_point=store.write_point, recompute_embed=_recompute)
    assert (applied, rolled, skipped) == (1, 0, 0)
    p = store.points["b1"]
    assert p["content_with_weight"] == "We sampled sites."  # NEVER mutated
    assert p["content_ltks"] == "methods\nwe sampled sites."  # embed text carries the heading
    assert p["q_8_vec"] == [float(len("Methods\nWe sampled sites."))]
    assert p["heading_prefix_kwd"] == "Methods"


@pytest.mark.asyncio
async def test_reembed_rolls_back_stale_marker_from_content_with_weight_only():
    # No heading in scope now, but the child carries a stale marker → roll back to the bare OCR.
    chunks = [_body("b1", 1, "Orphan paragraph.")]
    chunks[0]["heading_prefix_kwd"] = "Old Heading"
    store = _FakeReembedStore([
        {"id": "b1", "doc_id": "d1", "content_with_weight": "Orphan paragraph.", "heading_prefix_kwd": "Old Heading"},
    ])
    applied, rolled, skipped = await ae.reembed_heading_prefixes(
        ordered_chunks=chunks, doc_id="d1", enabled=True,
        get_point=store.get_point, write_point=store.write_point, recompute_embed=_recompute)
    assert (applied, rolled, skipped) == (0, 1, 0)
    p = store.points["b1"]
    assert p["content_ltks"] == "orphan paragraph."  # reconstructed from content_with_weight alone
    assert p["heading_prefix_kwd"] == ""  # marker cleared


@pytest.mark.asyncio
async def test_reembed_toggle_off_rolls_back_even_with_heading_present():
    # THE kimi HIGH fix: heading IS present, but the feature is disabled (enabled=False) → the
    # previously-prefixed child must ROLL BACK, not stay prefixed forever.
    chunks = [_heading("h1", 1, "Methods"), _body("b1", 2, "We sampled sites.")]
    chunks[1]["heading_prefix_kwd"] = "Methods"
    store = _FakeReembedStore([
        {"id": "b1", "doc_id": "d1", "content_with_weight": "We sampled sites.", "heading_prefix_kwd": "Methods"},
    ])
    applied, rolled, skipped = await ae.reembed_heading_prefixes(
        ordered_chunks=chunks, doc_id="d1", enabled=False,
        get_point=store.get_point, write_point=store.write_point, recompute_embed=_recompute)
    assert (applied, rolled, skipped) == (0, 1, 0)
    p = store.points["b1"]
    assert p["content_ltks"] == "we sampled sites."  # bare OCR, prefix removed
    assert p["heading_prefix_kwd"] == ""


@pytest.mark.asyncio
async def test_reembed_is_idempotent_when_marker_matches():
    chunks = [_heading("h1", 1, "Methods"), _body("b1", 2, "We sampled sites.")]
    chunks[1]["heading_prefix_kwd"] = "Methods"  # already prefixed with this heading
    store = _FakeReembedStore([
        {"id": "b1", "doc_id": "d1", "content_with_weight": "We sampled sites.", "heading_prefix_kwd": "Methods"},
    ])
    applied, rolled, skipped = await ae.reembed_heading_prefixes(
        ordered_chunks=chunks, doc_id="d1", enabled=True,
        get_point=store.get_point, write_point=store.write_point, recompute_embed=_recompute)
    assert (applied, rolled, skipped) == (0, 0, 0)
    assert store.writes == []  # no write for an unchanged prefix


@pytest.mark.asyncio
async def test_reembed_skips_missing_or_cross_doc_point():
    chunks = [_heading("h1", 1, "Methods"), _body("b1", 2, "text"), _body("b2", 3, "more")]
    store = _FakeReembedStore([
        {"id": "b1", "doc_id": "OTHER", "content_with_weight": "text", "heading_prefix_kwd": ""},
        # b2 absent from the store entirely
    ])
    applied, rolled, skipped = await ae.reembed_heading_prefixes(
        ordered_chunks=chunks, doc_id="d1", enabled=True,
        get_point=store.get_point, write_point=store.write_point, recompute_embed=_recompute)
    assert (applied, rolled, skipped) == (0, 0, 2)  # cross-doc + missing both skipped
    assert store.writes == []


# ---- P2-3a: fold VLM merges into the deterministic set + VLM-scoped version SSoT ----

def test_build_groups_from_merges_shares_identity_with_discover():
    # A VLM-formed group MUST be downstream-indistinguishable: same artifact_group_id
    # as discover_artifact_groups over the same ordered members (identical hash inputs).
    a = _chunk("a", 1, text="the quick brown fox,")
    b = _chunk("b", 2, text="jumps over the lazy dog.")
    det, _ = ae.discover_artifact_groups([a, b], "doc1")
    assert len(det) == 1
    built = ae.build_groups_from_merges([frozenset({"a", "b"})], [a, b], "doc1")
    assert len(built) == 1
    assert built[0]["artifact_group_id"] == det[0]["artifact_group_id"]
    assert built[0]["member_ids"] == ["a", "b"] and built[0]["artifact_group_n"] == 2


def test_build_groups_orders_members_by_reading_order():
    a = _chunk("a", 1, text="alpha")
    b = _chunk("b", 2, text="beta")
    c = _chunk("c", 3, text="gamma")
    built = ae.build_groups_from_merges([frozenset({"c", "a"})], [a, b, c], "doc1")
    assert built[0]["member_ids"] == ["a", "c"]  # reading order, not frozenset iteration order


def test_build_groups_drops_merge_with_fewer_than_two_resolvable():
    a = _chunk("a", 1, text="alpha")
    # "zzz" is not in ordered_chunks -> only one resolvable member -> merge dropped
    assert ae.build_groups_from_merges([frozenset({"a", "zzz"})], [a], "doc1") == []


def test_build_groups_unions_overlapping_merges():
    # Two MERGE verdicts sharing a member (a tie-run surfaces {a,b} and {b,c}) coalesce into ONE
    # group whose gid equals the whole-set group's — never two groups sharing b.
    a, b, c = _chunk("a", 1, text="one"), _chunk("b", 2, text="two"), _chunk("c", 3, text="three")
    oc = [a, b, c]
    overlapped = ae.build_groups_from_merges({frozenset({"a", "b"}), frozenset({"b", "c"})}, oc, "doc1")
    whole = ae.build_groups_from_merges({frozenset({"a", "b", "c"})}, oc, "doc1")
    assert len(overlapped) == 1 and overlapped[0]["member_ids"] == ["a", "b", "c"]  # union, reading order
    assert overlapped[0]["artifact_group_id"] == whole[0]["artifact_group_id"]


def test_build_groups_no_member_in_two_groups():
    # Invariant relied on by §6 collapse / §5e GC: no chunk is placed in two groups.
    a, b, c = _chunk("a", 1), _chunk("b", 2), _chunk("c", 3)
    built = ae.build_groups_from_merges({frozenset({"a", "b"}), frozenset({"b", "c"})}, [a, b, c], "doc1")
    members = [m for g in built for m in g["member_ids"]]
    assert len(members) == len(set(members))


def test_build_groups_disjoint_merges_stay_separate():
    a, b, c, d = _chunk("a", 1), _chunk("b", 2), _chunk("c", 3), _chunk("d", 4)
    built = ae.build_groups_from_merges({frozenset({"a", "b"}), frozenset({"c", "d"})}, [a, b, c, d], "doc1")
    assert sorted(g["member_ids"] for g in built) == [["a", "b"], ["c", "d"]]


def test_merge_kind_variants():
    lab = _chunk("l", 1, text="x", label="Figure 1")
    plain = _chunk("p", 2, text="just text")
    tbl = _chunk("t", 3, text="x", doc_type="table")
    fig = _chunk("f", 4, text="x", doc_type="figure")
    by_id = {c["id"]: c for c in (lab, plain, tbl, fig)}
    assert ae._merge_kind(["l", "p"], by_id) == "caption_bind"  # a labelled member wins
    assert ae._merge_kind(["t", "f"], by_id) == "table"         # all-visual, table present
    assert ae._merge_kind(["f"], by_id) == "formula"            # all-visual, no table
    assert ae._merge_kind(["p"], by_id) == "paragraph"          # native text


def test_merge_vlm_groups_dedup_and_reorders_ordinals():
    a, b, c, d = _chunk("a", 1), _chunk("b", 2), _chunk("c", 3), _chunk("d", 4)
    oc = [a, b, c, d]
    det = ae.build_groups_from_merges([frozenset({"c", "d"})], oc, "doc1")  # first member at pos 2
    vlm = ae.build_groups_from_merges([frozenset({"a", "b"})], oc, "doc1")  # first member at pos 0
    combined = ae.merge_vlm_groups(det, vlm, oc)
    assert [g["member_ids"] for g in combined] == [["a", "b"], ["c", "d"]]  # first-member reading order
    assert [g["artifact_group_ord"] for g in combined] == [0, 1]


def test_merge_vlm_groups_dedup_on_gid_collision():
    a, b = _chunk("a", 1), _chunk("b", 2)
    oc = [a, b]
    g = ae.build_groups_from_merges([frozenset({"a", "b"})], oc, "doc1")
    combined = ae.merge_vlm_groups(g, list(g), oc)  # same gid appears in both inputs
    assert len(combined) == 1


def test_merge_vlm_groups_empty_vlm_is_identity():
    # No VLM merges -> the deterministic set is returned unchanged (P1 output preserved).
    a, b = _chunk("a", 1), _chunk("b", 2)
    oc = [a, b]
    det = ae.build_groups_from_merges([frozenset({"a", "b"})], oc, "doc1")
    combined = ae.merge_vlm_groups(det, [], oc)
    assert [g["artifact_group_id"] for g in combined] == [g["artifact_group_id"] for g in det]
    assert [g["artifact_group_ord"] for g in combined] == [0]


# ---- P2-3a: expected_artifact_enrichment_version / vlm-model resolution (SSoT) ----

def test_expected_version_plain_when_lane_off():
    from rag.utils import vision_rag as vr
    from common.constants import ARTIFACT_ENRICHMENT_ANALYSIS_VERSION as BASE
    # enrichment on but NO model -> plain analysis version (existing docs never re-enrich)
    assert vr.expected_artifact_enrichment_version({"artifact_enrichment_enabled": True}, {}) == BASE
    # model set but enrichment OFF -> plain (the residual lane is meaningless when disabled)
    assert vr.expected_artifact_enrichment_version({"artifact_enrichment_vlm_model": "qwen-vl"}, {}) == BASE


def test_expected_version_hashed_when_lane_on_and_fits_column():
    from rag.utils import vision_rag as vr
    from common.constants import ARTIFACT_ENRICHMENT_ANALYSIS_VERSION as BASE
    v = vr.expected_artifact_enrichment_version(
        {}, {"artifact_enrichment_enabled": True, "artifact_enrichment_vlm_model": "qwen-vl"})
    assert v.startswith(f"{BASE}.vlm") and v != BASE
    assert len(v) <= 32  # document.artifact_enrichment_version is CharField(max_length=32)


def test_expected_version_changes_with_the_dataset_model():
    from rag.utils import vision_rag as vr
    kb = {"artifact_enrichment_enabled": True}
    v1 = vr.expected_artifact_enrichment_version({}, {**kb, "artifact_enrichment_vlm_model": "qwen-vl"})
    v2 = vr.expected_artifact_enrichment_version({}, {**kb, "artifact_enrichment_vlm_model": "other-vl"})
    assert v1 != v2  # a dataset model change re-enriches its docs


def test_expected_version_ignores_a_stale_per_document_model():
    # invariant 153: the version follows the DATASET model, so a doc that ran on a stale
    # per-document copy is due again and re-enriches with the dataset's pick.
    from rag.utils import vision_rag as vr
    kb = {"artifact_enrichment_enabled": True, "artifact_enrichment_vlm_model": "hosted-vl"}
    v_clean = vr.expected_artifact_enrichment_version({}, kb)
    v_stale = vr.expected_artifact_enrichment_version({"artifact_enrichment_vlm_model": "retired-local-vl"}, kb)
    assert v_clean == v_stale


def test_expected_version_appends_heading_prefix_component():
    from rag.utils import vision_rag as vr
    from common.constants import ARTIFACT_ENRICHMENT_ANALYSIS_VERSION as BASE
    # heading-prefix on, enrichment/VLM off -> plain + .hp
    assert vr.expected_artifact_enrichment_version({}, {"artifact_heading_prefix_enabled": True}) == f"{BASE}.hp1"
    # heading-prefix + VLM both on -> both components, still within the 32-char column
    v = vr.expected_artifact_enrichment_version(
        {}, {"artifact_enrichment_enabled": True, "artifact_enrichment_vlm_model": "qwen-vl",
             "artifact_heading_prefix_enabled": True})
    assert v.startswith(f"{BASE}.vlm") and v.endswith(".hp1") and len(v) <= 32
    # off everywhere -> plain
    assert vr.expected_artifact_enrichment_version({}, {}) == BASE


def test_enrichment_ship_default_off_and_explicit_values_win(monkeypatch):
    from rag.utils import vision_rag as vr
    import common.constants as consts
    # Ship default is OFF today → absent everywhere ⇒ disabled (unchanged behaviour).
    assert consts.ARTIFACT_ENRICHMENT_DEFAULT_ON is False
    assert vr.is_artifact_enrichment_enabled_for_doc({}, {}) is False
    # P4 rollout: flip the ship default ON → a KB/doc that chose NOTHING now defaults enabled...
    monkeypatch.setattr(consts, "ARTIFACT_ENRICHMENT_DEFAULT_ON", True)
    assert vr.is_artifact_enrichment_enabled_for_doc({}, {}) is True
    # ...but an explicit opt-out (doc or KB) STILL wins over the default.
    assert vr.is_artifact_enrichment_enabled_for_doc({"artifact_enrichment_enabled": False}, {}) is False
    assert vr.is_artifact_enrichment_enabled_for_doc({}, {"artifact_enrichment_enabled": False}) is False
    # and an explicit opt-in works regardless of the default
    monkeypatch.setattr(consts, "ARTIFACT_ENRICHMENT_DEFAULT_ON", False)
    assert vr.is_artifact_enrichment_enabled_for_doc({}, {"artifact_enrichment_enabled": True}) is True


def test_heading_prefix_enable_doc_optout_wins():
    from rag.utils import vision_rag as vr
    assert vr.is_artifact_heading_prefix_enabled_for_doc({}, {"artifact_heading_prefix_enabled": True}) is True
    # a doc-level explicit opt-out beats the KB toggle (mirrors enrichment enable)
    assert vr.is_artifact_heading_prefix_enabled_for_doc(
        {"artifact_heading_prefix_enabled": False}, {"artifact_heading_prefix_enabled": True}) is False
    assert vr.is_artifact_heading_prefix_enabled_for_doc({}, {}) is False


def test_vlm_model_is_the_dataset_pick_and_never_tenant_default():
    # invariant 153 (2026-09-23): the dataset is authoritative — a stale per-document copy (a
    # retired local model) must not override the dataset's hosted pick.
    from rag.utils import vision_rag as vr
    assert vr.artifact_enrichment_vlm_model_for_doc(
        {"artifact_enrichment_vlm_model": "doc-vl"}, {"artifact_enrichment_vlm_model": "kb-vl"}) == "kb-vl"
    assert vr.artifact_enrichment_vlm_model_for_doc({}, {"artifact_enrichment_vlm_model": "kb-vl"}) == "kb-vl"
    assert vr.artifact_enrichment_vlm_model_for_doc({}, {}) == ""  # absent everywhere -> lane off
    assert vr.artifact_enrichment_vlm_model_for_doc(
        {"artifact_enrichment_vlm_model": "doc-vl"}, {}) == ""  # a doc value alone never turns the lane on
