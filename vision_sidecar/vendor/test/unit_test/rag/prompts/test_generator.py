import importlib.util
import sys
import types
from pathlib import Path


def _load_generator_module():
    path = Path(__file__).resolve().parents[4] / 'rag/prompts/generator.py'
    spec = importlib.util.spec_from_file_location('ragflow_p1_generator', path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class _Doc:
    def __init__(self, doc_id):
        self.id = doc_id


def _install_prompt_doc_stubs(monkeypatch):
    fake_doc_mod = types.ModuleType('api.db.services.document_service')

    class DocumentService:
        @staticmethod
        def get_by_ids(ids):
            return [_Doc(doc_id) for doc_id in ids]

    fake_doc_mod.DocumentService = DocumentService
    monkeypatch.setitem(sys.modules, 'api.db.services.document_service', fake_doc_mod)

    fake_meta_mod = types.ModuleType('api.db.services.doc_metadata_service')

    class DocMetadataService:
        @staticmethod
        def get_document_metadata(_doc_id):
            return {}

    fake_meta_mod.DocMetadataService = DocMetadataService
    monkeypatch.setitem(sys.modules, 'api.db.services.doc_metadata_service', fake_meta_mod)


def test_kb_prompt_dedupes_duplicates_and_caps_doc_chunks(monkeypatch):
    generator = _load_generator_module()
    _install_prompt_doc_stubs(monkeypatch)

    chunks = []
    for idx in range(6):
        chunks.append(
            {
                'chunk_id': f'c{idx}',
                'doc_id': 'doc-1',
                'docnm_kwd': 'Doc 1',
                'position_int': [(1, 0, 0, 0, 0)],
                'content_with_weight': f'Repeated paragraph {idx % 2}',
            }
        )

    knowledges = generator.kb_prompt({'chunks': chunks}, max_tokens=20000)

    assert len(knowledges) == 2
    assert any('Repeated paragraph 0' in item for item in knowledges)
    assert any('Repeated paragraph 1' in item for item in knowledges)


def test_kb_prompt_keeps_distinct_regions_from_same_page(monkeypatch):
    generator = _load_generator_module()
    _install_prompt_doc_stubs(monkeypatch)

    chunks = [
        {
            'chunk_id': 'c0',
            'doc_id': 'doc-1',
            'docnm_kwd': 'Doc 1',
            'page_num': 5,
            'position_int': [(5, 0, 0, 0, 0)],
            'image_id': 'img-region-1',
            'vision_hit': True,
            'vision_scope': 'region',
            'source_branch': 'vision+text',
            'content_with_weight': 'Region one mentions Bagdad and the example setup.',
        },
        {
            'chunk_id': 'c1',
            'doc_id': 'doc-1',
            'docnm_kwd': 'Doc 1',
            'page_num': 5,
            'position_int': [(5, 10, 10, 20, 20)],
            'image_id': 'img-region-2',
            'vision_hit': True,
            'vision_scope': 'region',
            'source_branch': 'vision+text',
            'content_with_weight': 'Region two contains the calculation details.',
        },
    ]

    knowledges = generator.kb_prompt({'chunks': chunks}, max_tokens=20000)

    assert len(knowledges) == 2
    assert all('Page: 5' in item for item in knowledges)
    assert all('Scope: region' in item for item in knowledges)
    assert all('Evidence: vision+text' in item for item in knowledges)
    # Grounding facts travel as structured kb_prompt nodes (Page/Scope/Region/
    # Evidence); the chunk CONTENT carries no prompt scaffolding — shipping it
    # inside `content` leaked it into the UI and the DB and double-wrapped on
    # every reload. Both regions keep their own text.
    assert not any('[Visual grounding]' in item for item in knowledges)
    assert any('Region one mentions Bagdad' in item for item in knowledges)
    assert any('Region two contains the calculation details' in item for item in knowledges)


def test_kb_prompt_expands_budget_for_vision_backed_results(monkeypatch):
    generator = _load_generator_module()
    _install_prompt_doc_stubs(monkeypatch)

    chunks = []
    for idx, page_num in enumerate((5, 6, 7, 8), start=1):
        chunks.append(
            {
                'chunk_id': f'c{idx}',
                'doc_id': 'doc-1',
                'docnm_kwd': 'Doc 1',
                'page_num': page_num,
                'position_int': [(page_num, 0, 0, 0, 0)],
                'image_id': f'img-page-{page_num}',
                'vision_hit': True,
                'vision_scope': 'page',
                'source_branch': 'vision+text',
                'content_with_weight': f'Vision-ranked evidence from page {page_num}.',
            }
        )

    knowledges = generator.kb_prompt({'chunks': chunks}, max_tokens=20000)

    assert len(knowledges) == 4
    assert any('Page: 8' in item for item in knowledges)


def test_kb_prompt_handles_list_page_numbers(monkeypatch):
    generator = _load_generator_module()
    _install_prompt_doc_stubs(monkeypatch)

    chunks = [
        {
            'chunk_id': 'c0',
            'doc_id': 'doc-1',
            'docnm_kwd': 'Doc 1',
            'page_num': [5],
            'position_int': [(5, 0, 0, 0, 0)],
            'image_id': 'img-region-1',
            'vision_hit': True,
            'vision_scope': 'region',
            'source_branch': 'vision+text',
            'content_with_weight': 'Region one mentions Bagdad and the example setup.',
        },
        {
            'chunk_id': 'c1',
            'doc_id': 'doc-1',
            'docnm_kwd': 'Doc 1',
            'page_num': [5],
            'position_int': [(5, 10, 10, 20, 20)],
            'image_id': 'img-region-2',
            'vision_hit': True,
            'vision_scope': 'region',
            'source_branch': 'vision+text',
            'content_with_weight': 'Region two contains the calculation details.',
        },
    ]

    knowledges = generator.kb_prompt({'chunks': chunks}, max_tokens=20000)

    assert len(knowledges) == 2
    assert all('Page: 5' in item for item in knowledges)


def test_kb_prompt_marks_visual_evidence_as_authoritative(monkeypatch):
    generator = _load_generator_module()
    _install_prompt_doc_stubs(monkeypatch)

    chunks = [
        {
            'chunk_id': 'c0',
            'doc_id': 'doc-1',
            'docnm_kwd': 'Doc 1',
            'page_num': 5,
            'image_id': 'img-page-5',
            'vision_hit': True,
            'vision_scope': 'page',
            'source_branch': 'vision+text',
            'content_with_weight': 'OCR text may flatten or miss symbols.',
            'vision_expansion': 'Visual reading keeps the exact symbols and figure wording.',
        }
    ]

    knowledges = generator.kb_prompt({'chunks': chunks}, max_tokens=20000)

    assert len(knowledges) == 1
    assert 'authoritative for exact symbols, signs, formulas, labels, and figure-specific wording' in knowledges[0]
    assert 'supporting context; OCR may normalize or miss symbols' in knowledges[0]


def test_kb_prompt_can_return_selected_chunks(monkeypatch):
    generator = _load_generator_module()
    _install_prompt_doc_stubs(monkeypatch)

    chunks = [
        {
            'chunk_id': 'c0',
            'doc_id': 'doc-1',
            'docnm_kwd': 'Doc 1',
            'page_num': 5,
            'position_int': [(5, 0, 0, 0, 0)],
            'image_id': 'img-page-5',
            'vision_hit': True,
            'vision_scope': 'page',
            'source_branch': 'vision+text',
            'content_with_weight': 'Evidence from page 5.',
        },
        {
            'chunk_id': 'c1',
            'doc_id': 'doc-1',
            'docnm_kwd': 'Doc 1',
            'page_num': 6,
            'position_int': [(6, 0, 0, 0, 0)],
            'image_id': 'img-page-6',
            'vision_hit': True,
            'vision_scope': 'page',
            'source_branch': 'vision+text',
            'content_with_weight': 'Evidence from page 6.',
        },
    ]

    knowledges, prompt_chunks = generator.kb_prompt({'chunks': chunks}, max_tokens=20000, return_chunks=True)

    assert len(knowledges) == 2
    assert [chunk['page_num'] for chunk in prompt_chunks] == [5, 6]


def test_retrieval_query_rewrite_drops_assistant_turns_to_avoid_hallucination_loop(monkeypatch):
    import asyncio

    # Stub the heavy deferred imports inside retrieval_query_rewrite so the
    # test does not pull in the xgboost / OCR import chain through llm_service.
    fake_llm_service = types.ModuleType("api.db.services.llm_service")
    fake_llm_service.LLMBundle = object
    monkeypatch.setitem(sys.modules, "api.db.services.llm_service", fake_llm_service)

    fake_tenant_llm = types.ModuleType("api.db.services.tenant_llm_service")

    class _TenantLLMService:
        @staticmethod
        def llm_id2llm_type(_llm_id):
            return "chat"

    fake_tenant_llm.TenantLLMService = _TenantLLMService
    monkeypatch.setitem(sys.modules, "api.db.services.tenant_llm_service", fake_tenant_llm)

    fake_tenant_model = types.ModuleType("api.db.joint_services.tenant_model_service")
    fake_tenant_model.get_model_config_by_type_and_name = lambda *_a, **_kw: {}
    monkeypatch.setitem(sys.modules, "api.db.joint_services.tenant_model_service", fake_tenant_model)

    generator = _load_generator_module()

    captured = {}

    class _CaptureChat:
        async def async_chat(self, prompt, _history):
            captured["prompt"] = prompt
            return "USER LATEST REWRITE"

    messages = [
        {"role": "user", "content": "are there acupuncture points for nausea?"},
        # The assistant's prior answer hallucinated an entity. The rewriter
        # must NOT see this name, so it cannot leak into the next-turn query.
        {"role": "assistant", "content": "Yes, Huatuohui and its deputy points."},
        {"role": "user", "content": "where exactly are these points?"},
    ]

    asyncio.run(generator.retrieval_query_rewrite(messages=messages, chat_mdl=_CaptureChat()))

    rendered = captured["prompt"]
    assert "Huatuohui" not in rendered, "assistant-turn entities must not leak into the rewrite prompt"
    assert "USER:" in rendered
    assert "ASSISTANT:" not in rendered
    assert "where exactly are these points?" in rendered
    assert "are there acupuncture points for nausea?" in rendered


def test_kb_prompt_includes_grounded_bbox_as_structured_node(monkeypatch):
    generator = _load_generator_module()
    _install_prompt_doc_stubs(monkeypatch)

    chunks = [
        {
            'chunk_id': 'c0',
            'doc_id': 'doc-1',
            'docnm_kwd': 'Doc 1',
            'page_num': 5,
            'image_id': 'img-page-5',
            'vision_hit': True,
            'vision_scope': 'page',
            'source_branch': 'vision+text',
            'grounded_bbox': [12, 34, 156, 278],
            'content_with_weight': 'Evidence from page 5.',
        }
    ]

    knowledges = generator.kb_prompt({'chunks': chunks}, max_tokens=20000)

    assert len(knowledges) == 1
    # The bbox says WHICH region of the page the evidence is: it must survive,
    # now as a structured node rather than smuggled into the content text.
    assert 'Region: bbox=12,34,156,278' in knowledges[0]
    assert '[Visual grounding]' not in knowledges[0]


def test_kb_prompt_exposes_artifact_label_without_mutating_content(monkeypatch):
    generator = _load_generator_module()
    _install_prompt_doc_stubs(monkeypatch)
    chunks = [
        {
            'chunk_id': 'table-1',
            'doc_id': 'doc-1',
            'docnm_kwd': 'Materia Medica.pdf',
            'artifact_label': 'Magnoliae Flos (xin yi hua)',
            'content_with_weight': '<table><tr><td>Disperses wind</td></tr></table>',
        }
    ]

    prompt = generator.kb_prompt({'chunks': chunks}, max_tokens=20000)

    assert 'Artifact: Magnoliae Flos (xin yi hua)' in prompt[0]
    assert chunks[0]['content_with_weight'] == '<table><tr><td>Disperses wind</td></tr></table>'


def test_chunks_format_is_idempotent_and_ships_clean_text(monkeypatch):
    """The WIRE payload (UI/API/DB) carries the chunk's own retrieval text plus
    structured grounding fields — never the prompt scaffolding.

    Before this contract, `_chunk_prompt_content` read the very key it wrote, so
    re-formatting an already-formatted chunk wrapped it again: every session
    reload (chat_api.get_session) and every carried-forward follow-up chunk grew
    another '[Visual grounding] …' prefix, and the UI showed prompt internals.
    """
    generator = _load_generator_module()

    reference = {
        'chunks': [
            {
                'chunk_id': 'c0',
                'doc_id': 'doc-1',
                'docnm_kwd': 'Doc 1',
                'position_int': [(210, 0, 0, 0, 0)],
                'image_id': 'img-1',
                'display_img_id': 'display-img-1',
                'display_position_int': [(210, 4, 40, 8, 20), (210, 0, 50, 20, 40)],
                'artifact_label': 'Table 5.4',
                'artifact_relation': 'preceding_section_header',
                'artifact_relation_ver': 1,
                'artifact_boundary_json': '[{"rule":"exclusive_peer_heading_boundary"}]',
                'vision_hit': True,
                'vision_scope': 'region',
                'source_pdf_sha256': 'a' * 64,
                'source_region_provenance': {'kind': 'ocr', 'visible_glyphs': 0, 'source_images': 1, 'version': 1},
                'grounded_bbox': [1, 2, 3, 4],
                'source_branch': 'vision',
                'vision_expansion': 'Table 5.4 differentiates pain types.',
                'content_with_weight': '<table><tbody><tr><td>Qi</td><td>moving</td></tr></tbody></table>',
                'artifact_group_id': 'g1',
                'group_display_image_id': 'panel-img',
                'group_display_kind': 'section',
                'group_display_highlight': {'left': 0.0, 'top': 0.25, 'width': 1.0, 'height': 0.5},
            }
        ]
    }

    once = generator.chunks_format(reference)
    twice = generator.chunks_format({'chunks': once})
    assert once == twice, 'chunks_format must be idempotent'

    wire = once[0]
    # invariant 157: the member stays the cited unit (own id + crop); the group panel rides along for the hover
    assert wire['id'] == 'c0' and wire['image_id'] == 'img-1'
    assert wire['group_display_image_id'] == 'panel-img'
    assert wire['group_display_highlight'] == {'left': 0.0, 'top': 0.25, 'width': 1.0, 'height': 0.5}
    assert wire['group_display_kind'] == 'section' and wire['artifact_group_id'] == 'g1'
    assert wire['content'] == reference['chunks'][0]['content_with_weight']
    assert '[Visual grounding]' not in wire['content']
    assert '[Retrieved text/OCR evidence' not in wire['content']
    # grounding facts are still available to the UI, as data
    assert wire['page_num'] == 210
    assert wire['vision_scope'] == 'region'
    assert wire['source_pdf_sha256'] == 'a' * 64
    assert wire['source_region_provenance'] == reference['chunks'][0]['source_region_provenance']
    assert wire['grounded_bbox'] == [1, 2, 3, 4]
    assert wire['image_id'] == 'img-1'
    assert wire['display_image_id'] == 'display-img-1'
    assert wire['display_positions'] == [(210, 4, 40, 8, 20), (210, 0, 50, 20, 40)]
    assert wire['artifact_label'] == 'Table 5.4'
    assert wire['artifact_relation'] == 'preceding_section_header'
    assert wire['artifact_relation_ver'] == 1
    assert wire['artifact_boundary_json'] == '[{"rule":"exclusive_peer_heading_boundary"}]'

    # And the PROMPT representation is applied exactly once, even when the
    # already-formatted wire chunk is fed back in (follow-up carry-forward).
    prompt_from_raw = generator._chunk_prompt_content(reference['chunks'][0])
    prompt_from_wire = generator._chunk_prompt_content(wire)
    assert prompt_from_raw.count('[Retrieved text/OCR evidence') == 1
    assert prompt_from_wire.count('[Retrieved text/OCR evidence') == 1


def test_page_hit_citation_shows_the_cited_chunks_text_and_the_prompt_keeps_the_page():
    """A fused page hit carries the whole page text (a neighbour's spill-over paragraph first); the
    citation must show the text of the chunk its id names, idempotently, while the prompt keeps the page."""
    generator = _load_generator_module()
    chunk = {
        'chunk_id': 'cited', 'doc_id': 'doc-1', 'img_id': 'kb-page47', 'vision_scope': 'page',
        'source_branch': 'vision+text', 'position_int': [(47, 0, 0, 0, 0)],
        'content_with_weight': 'Spill-over from page 46.\nOwn paragraph.',
        'cited_content_with_weight': 'Own paragraph.',
    }
    once = generator.chunks_format({'chunks': [chunk]})
    assert once[0]['content'] == 'Own paragraph.'
    assert once[0]['image_id'] == 'kb-page47'
    assert generator.chunks_format({'chunks': once}) == once
    assert generator._chunk_prompt_content(chunk) == chunk['content_with_weight']


def test_scanned_prose_keeps_crop_without_becoming_a_figure():
    generator = _load_generator_module()
    for scope in ("region", "page"):
        chunk = {
            "chunk_id": "scan-prose", "img_id": "kb-crop",
            "content_with_weight": "Н. К. МЕТНЕР", "vision_scope": scope,
            "modality": "vision", "position_int": [[42, 10, 200, 20, 300]],
        }
        wire = generator.chunks_format({"chunks": [chunk]})[0]
        assert wire["image_id"] == "kb-crop"
        assert wire["content"] == "Н. К. МЕТНЕР"
        assert wire["positions"] == chunk["position_int"]
        assert not generator.chunk_is_visual_artifact(wire)
        assert generator.chunks_format({"chunks": [wire]}) == [wire]
    chunk.pop("vision_scope")
    chunk.pop("modality")
    assert generator.chunks_format({"chunks": [chunk]})[0]["image_id"] == ""


def test_every_explicit_vision_marker_preserves_crop_on_wire_and_reload():
    generator = _load_generator_module()
    for marker in ({"vision_scope": " REGION "}, {"vision_scope": "page"},
                   {"modality": "VISION"}, {"source_branch": "vision"},
                   {"source_branch": "vision+text"}, {"source_branch": "page_sparse"},
                   {"vision_hit": True}):
        chunk = {"chunk_id": "c", "img_id": "crop", "content_with_weight": "Paired OCR",
                 "source_chunk_ids_kwd": ["source"], "vision_region_chunk_id_kwd": "region", **marker}
        wire = generator.chunks_format({"chunks": [chunk]})[0]
        assert wire["image_id"] == "crop"
        assert wire["source_chunk_ids_kwd"] == ["source"]
        assert wire["vision_region_chunk_id_kwd"] == "region"
        assert generator.chunks_format({"chunks": [wire]}) == [wire]


def test_dedupe_keeps_distinct_tables_sharing_html_boilerplate(monkeypatch):
    """Two different tables whose first 512 chars are the same HTML/caption
    boilerplate are not duplicates — the prefix key used to collapse them."""
    generator = _load_generator_module()

    boilerplate = '<table><caption><div class="caption">' + 'Table 5.4 Differentiation of pain ' * 12 + '</div></caption><tbody>'
    chunks = [
        {
            'chunk_id': 'c0',
            'doc_id': 'doc-1',
            'page_num': 210,
            'content_with_weight': boilerplate + '<tr><td>Location</td><td>moving</td></tr></tbody></table>',
        },
        {
            'chunk_id': 'c1',
            'doc_id': 'doc-1',
            'page_num': 211,
            'content_with_weight': boilerplate + '<tr><td>Pulse</td><td>choppy</td></tr></tbody></table>',
        },
    ]
    deduped = generator._dedupe_prompt_chunks(chunks, max_chunks_per_doc=4)
    assert len(deduped) == 2
