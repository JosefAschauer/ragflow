import pytest
from pydantic import ValidationError

from api.utils.validation_utils import (
    CreateDatasetReq,
    GraphragConfig,
    ParserConfig,
    UpdateDatasetReq,
)


def test_create_dataset_accepts_supported_nondefault_chunk_methods():
    for chunk_method in ("resume", "audio", "knowledge_graph"):
        req = CreateDatasetReq(name=f"dataset_{chunk_method}", chunk_method=chunk_method)
        assert req.chunk_method == chunk_method


def test_update_dataset_allows_pipeline_mode_fields_without_persisting_chunk_method():
    req = UpdateDatasetReq(
        dataset_id="18ae692a25c011f0b40b0242ac140007",
        name="pipeline_dataset",
        parse_type=2,
        pipeline_id="1234567890abcdef1234567890abcdef",
    )
    dumped = req.model_dump(by_alias=True, exclude_unset=True)

    assert dumped["parse_type"] == 2
    assert dumped["pipeline_id"] == "1234567890abcdef1234567890abcdef"
    assert "parser_id" not in dumped


def test_graphrag_config_accepts_bounded_system_prompt_prefix():
    config = GraphragConfig(
        entity_extract_max_gleanings=0,
        entity_extract_max_completion_tokens=2048,
        entity_extract_max_prompt_tokens=24576,
        entity_extract_max_requests_per_minute=50000,
        entity_extract_max_concurrent_requests=3,
        entity_extract_context_window_tokens=16384,
        entity_extract_system_prompt_prefix="  /no_think  ",
        entity_extract_request_timeout_seconds=300,
        entity_extract_stream=True,
        entity_extract_prompt_profile="compact",
        entity_extract_pre_admission_split_mode="dense",
        entity_extract_dense_source_token_budget=1024,
        entity_extract_description_consolidation_mode="deterministic",
    )

    assert config.entity_extract_system_prompt_prefix == "/no_think"
    assert config.entity_extract_max_gleanings == 0
    assert config.entity_extract_max_completion_tokens == 2048
    assert config.entity_extract_max_requests_per_minute == 50000
    assert config.entity_extract_max_concurrent_requests == 3
    assert config.entity_extract_max_parallel_documents == 0
    assert config.entity_extract_context_window_tokens == 16384
    assert config.entity_extract_stream is True
    assert config.entity_extract_prompt_profile == "compact"
    assert config.entity_extract_pre_admission_split_mode == "dense"
    assert config.entity_extract_dense_source_token_budget == 1024
    assert config.entity_extract_description_consolidation_mode == "deterministic"

    with pytest.raises(ValidationError):
        GraphragConfig(entity_extract_system_prompt_prefix="x" * 4097)

    with pytest.raises(ValidationError):
        GraphragConfig(entity_extract_max_concurrent_requests=-1)

    with pytest.raises(ValidationError):
        GraphragConfig(entity_extract_prompt_profile="experimental")

    with pytest.raises(ValidationError):
        GraphragConfig(entity_extract_dense_source_token_budget=127)


def test_graphrag_token_limits_accept_explicit_auto_without_hidden_maxima():
    auto = GraphragConfig(
        entity_extract_max_completion_tokens=0,
        entity_extract_max_prompt_tokens=0,
        entity_extract_max_parallel_documents=12,
    )
    manual = GraphragConfig(
        entity_extract_max_completion_tokens=40000,
        entity_extract_max_prompt_tokens=270000,
    )

    assert auto.entity_extract_max_completion_tokens == 0
    assert auto.entity_extract_max_prompt_tokens == 0
    assert auto.entity_extract_max_parallel_documents == 12
    assert manual.entity_extract_max_completion_tokens == 40000
    assert manual.entity_extract_max_prompt_tokens == 270000

    with pytest.raises(ValidationError):
        GraphragConfig(entity_extract_max_completion_tokens=31)
    with pytest.raises(ValidationError):
        GraphragConfig(entity_extract_max_prompt_tokens=1023)


def test_dataset_update_rejects_get_only_graphrag_diagnostics():
    with pytest.raises(ValidationError):
        UpdateDatasetReq(
            dataset_id="18ae692a25c011f0b40b0242ac140007",
            graphrag_effective_limits={"available": True},
        )


def test_parser_config_accepts_dataset_ocr_and_document_override_contract():
    config = ParserConfig(
        layout_recognize="Docling",
        ocr={
            "mode": "auto",
            "languages": [],
            "scan_policy": "auto",
        },
        ocr_override={
            "mode": "explicit",
            "languages": ["ru"],
            "scan_policy": "force",
        },
    )

    assert config.ocr.mode == "auto"
    assert config.ocr_override is not None
    assert config.ocr_override.languages == ["ru"]
    assert config.ocr_override.scan_policy == "force"

    with pytest.raises(ValidationError, match="exactly one OCR language"):
        ParserConfig(
            ocr={
                "mode": "explicit",
                "languages": [],
                "scan_policy": "auto",
            }
        )

    with pytest.raises(ValidationError):
        ParserConfig(
            ocr={
                "mode": "explicit",
                "languages": ["xx"],
                "scan_policy": "auto",
            }
        )


def test_sdk_parser_config_preserves_frontend_and_ingestion_options():
    options = {
        "llm_id": "selected-model", "tenant_llm_id": 42,
        "metadata": {"enabled": True, "fields": []}, "enable_metadata": True,
        "built_in_metadata": ["title"], "toc_extraction": True,
        "image_context_size": 0, "table_context_size": 2048,
        "image_table_context_window": 12, "overlapped_percent": 20,
        "mineru_parse_method": "ocr", "mineru_formula_enable": True,
        "mineru_table_enable": False, "mineru_lang": "ru",
        "vision_adaptive_scope": False,
        # Artifact-group enrichment gate (RFC §9, slice 3b-1): accepted under
        # extra=forbid, round-trips, and (via exclude_if) is absent from the
        # defaults dump — so an unset gate never persists an explicit false.
        "artifact_enrichment_enabled": True,
    }
    from api.utils.validation_utils import CreateDatasetReq
    request = CreateDatasetReq(name="SDK parity", language="Russian", parser_config=options)
    parsed = request.model_dump(exclude_unset=True)
    assert parsed["language"] == "Russian"
    assert parsed["parser_config"] == options
    defaults = ParserConfig().model_dump()
    assert all(key not in defaults for key in options)
    with pytest.raises(ValidationError):
        ParserConfig(unknown_fork_setting=True)
