from api.apps.restful_apis.document_api import _normalize_legacy_raptor_config


def test_document_raptor_normalization_preserves_unrelated_extensions():
    request_data = {
        "parser_config": {
            "raptor": {
                "threshold": 0.42,
                "ext": {
                    "tree_builder": "psi",
                    "psi_bucket_size": 777,
                    "psi_exact_max_leaves": 1234,
                },
            },
        },
    }

    _normalize_legacy_raptor_config(request_data)

    raptor = request_data["parser_config"]["raptor"]
    assert raptor["clustering_threshold"] == 0.42
    assert "threshold" not in raptor
    assert raptor["tree_builder"] == "psi"
    assert raptor["ext"] == {
        "psi_bucket_size": 777,
        "psi_exact_max_leaves": 1234,
    }


def test_document_raptor_normalization_keeps_canonical_precedence_and_lifts_scope():
    request_data = {
        "parser_config": {
            "raptor": {
                "scope": "file",
                "tree_builder": "raptor",
                "ext": {
                    "scope": "dataset",
                    "tree_builder": "psi",
                    "psi_bucket_size": 777,
                },
            },
        },
    }

    _normalize_legacy_raptor_config(request_data)

    raptor = request_data["parser_config"]["raptor"]
    assert raptor["scope"] == "file"
    assert raptor["tree_builder"] == "raptor"
    assert raptor["ext"] == {"psi_bucket_size": 777}


def test_document_raptor_normalization_lifts_legacy_scope():
    request_data = {"parser_config": {"raptor": {"ext": {"scope": "dataset"}}}}

    _normalize_legacy_raptor_config(request_data)

    raptor = request_data["parser_config"]["raptor"]
    assert raptor["scope"] == "dataset"
    assert raptor["ext"] == {}
