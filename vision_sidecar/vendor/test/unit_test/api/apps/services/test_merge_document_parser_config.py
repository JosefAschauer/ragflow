from api.apps.services.document_api_service import merge_document_parser_config


def test_merge_document_parser_config_preserves_unrelated_stored_knobs():
    existing = {
        "llm_id": "model-id",
        "enable_vision_rag": True,
        "nested": {"preserved": 1, "changed": "old"},
    }

    merged = merge_document_parser_config(
        existing,
        {
            "ocr_override": {"scan_policy": "never"},
            "nested": {"changed": "new"},
        },
    )

    assert merged == {
        "llm_id": "model-id",
        "enable_vision_rag": True,
        "ocr_override": {"scan_policy": "never"},
        "nested": {"preserved": 1, "changed": "new"},
    }
    assert existing["nested"]["changed"] == "old"
