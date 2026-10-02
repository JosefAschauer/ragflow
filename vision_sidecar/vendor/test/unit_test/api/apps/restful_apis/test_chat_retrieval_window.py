"""PINNING (2026-09-23, R5): chat now passes the dialog's rerank_candidates_count to retrieval,
which rejects a candidate window smaller than the page (`top_n`). The chat API must refuse that
combination when the chat is SAVED (create / update / patch), so a chat never fails at answer
time. Effective values fall back to the stored chat, then to the model defaults.
"""
from api.apps.restful_apis import chat_api


def test_window_below_top_n_is_rejected():
    err = chat_api._validate_retrieval_window({"top_n": 80, "rerank_candidates_count": 64})
    assert err and "rerank_candidates_count" in err and "80" in err


def test_window_at_or_above_top_n_is_accepted():
    assert chat_api._validate_retrieval_window({"top_n": 64, "rerank_candidates_count": 64}) is None
    assert chat_api._validate_retrieval_window({"top_n": 8, "rerank_candidates_count": 100}) is None


def test_partial_update_uses_the_stored_chat_values():
    stored = {"top_n": 50, "rerank_candidates_count": 64}
    assert chat_api._validate_retrieval_window({"rerank_candidates_count": 40}, stored)
    assert chat_api._validate_retrieval_window({"top_n": 70}, stored)
    assert chat_api._validate_retrieval_window({"top_n": 60}, stored) is None


def test_rerank_window_larger_than_the_candidate_pool_is_rejected():
    req = {"top_n": 8, "rerank_candidates_count": 64, "llm_setting": {"rerank_window": 100}}
    assert "rerank_window" in chat_api._validate_retrieval_window(req)
    req["llm_setting"]["rerank_window"] = 64
    assert chat_api._validate_retrieval_window(req) is None
    # stored setting is checked against a newly lowered pool
    stored = {"top_n": 8, "rerank_candidates_count": 128, "llm_setting": {"rerank_window": 100}}
    assert chat_api._validate_retrieval_window({"rerank_candidates_count": 64}, stored)


def test_defaults_are_coherent():
    # create with no explicit values: default top_n (6) vs the model default window (64).
    assert chat_api._validate_retrieval_window({}) is None


def test_every_save_path_validates_the_window():
    import inspect

    for handler in (chat_api.create, chat_api.update_chat, chat_api.patch_chat):
        assert "_validate_retrieval_window(" in inspect.getsource(handler), handler.__name__
