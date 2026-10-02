"""Pin: a document opting out of vision under a vision-enabled dataset is LOUD.

A document's `parser_config` is deep-copied from the dataset at upload and never
updated, so an explicit `enable_vision_rag: false` is BOTH a legitimate
per-document opt-out and what a stale snapshot looks like. The two cannot be told
apart here, so the one unacceptable outcome is silence: a dataset reporting vision
as enabled while a document indexes text-only, producing no vision units and no
error. Measured live: 25 of 25 documents in one dataset, plus one in an
established corpus.
"""

import warnings

# `task_executor` pulls optional OCR/model runtimes at import time, which emit
# environment-specific warnings (TensorFlow missing for ParametricUMAP, CUDA
# provider unavailable) that pytest turns into errors. Same preamble as
# test_task_executor.py in this directory; assertions below still fail normally.
warnings.filterwarnings("ignore")

from rag.svr.task_executor import _effective_vision_parser_config  # noqa: E402

def test_a_document_opting_out_under_a_vision_dataset_is_logged(caplog):
    """The remaining mismatch must be LOUD. A per-document opt-out is legitimate
    and indistinguishable from a stale snapshot, so the one unacceptable outcome
    is a dataset reporting vision as on while a document indexes text-only in
    silence."""
    task = {
        "kb_id": "kb-1",
        "doc_id": "doc-1",
        "parser_config": {"enable_vision_rag": False},
        "kb_parser_config": {"enable_vision_rag": True, "vision_retrieval_id": "jina@HF"},
    }
    with caplog.at_level("WARNING"):
        effective = _effective_vision_parser_config(task)
    assert effective["enable_vision_rag"] is False, "the opt-out must still win"
    assert any("opts out" in r.getMessage() for r in caplog.records), "the silent skip was not reported"


def test_no_warning_when_the_dataset_does_not_enable_vision(caplog):
    task = {
        "kb_id": "kb-1",
        "doc_id": "doc-1",
        "parser_config": {"enable_vision_rag": False},
        "kb_parser_config": {"enable_vision_rag": False},
    }
    with caplog.at_level("WARNING"):
        assert _effective_vision_parser_config(task)["enable_vision_rag"] is False
    assert not [r for r in caplog.records if "opts out" in r.getMessage()], "warned about a dataset that does not enable vision"
