from rag.llm.cv_model import _cv_chat_create_kwargs


def test_official_openai_cv_sends_max_completion_tokens():
    kwargs = _cv_chat_create_kwargs(
        "gpt-4o",
        {"max_completion_tokens": 2048, "temperature": 0.0},
        None,
        legacy_max_tokens=False,
    )
    assert kwargs["max_completion_tokens"] == 2048
    assert "max_tokens" not in kwargs
    assert kwargs["temperature"] == 0.0


def test_vllm_cv_sends_max_tokens():
    kwargs = _cv_chat_create_kwargs(
        "qwen/qwen3-vl-235b-a22b-instruct",
        {"max_completion_tokens": 2048, "temperature": 0.0},
        {"timeout": 90.0},
        legacy_max_tokens=True,
    )
    assert kwargs["max_tokens"] == 2048
    assert "max_completion_tokens" not in kwargs
    assert kwargs["timeout"] == 90.0


def test_cv_create_kwargs_omit_cap_when_unlimited():
    kwargs = _cv_chat_create_kwargs("gpt-4o", {"temperature": 0.0}, None, legacy_max_tokens=False)
    assert "max_tokens" not in kwargs
    assert "max_completion_tokens" not in kwargs
