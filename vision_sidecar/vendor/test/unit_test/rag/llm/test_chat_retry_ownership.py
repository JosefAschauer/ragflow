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
"""Pin one retry owner for OpenAI-compatible and LiteLLM chat adapters."""

from rag.llm.chat_model import Base, LLMErrorCode, LiteLLMBase


def test_openai_sdk_retries_are_disabled_below_ragflow_retry_loop():
    model = Base("test-key", "test-model", "http://127.0.0.1:9999/v1", max_retries=3)

    assert model.client.max_retries == 0
    assert model.async_client.max_retries == 0
    assert LLMErrorCode.ERROR_TIMEOUT in model._retryable_errors
    assert LLMErrorCode.ERROR_CONNECTION in model._retryable_errors


def test_litellm_internal_retries_are_disabled_below_ragflow_retry_loop():
    model = LiteLLMBase("test-key", "test-model", provider="OpenAI", max_retries=3)

    args = model._construct_completion_args([], stream=False, tools=False)

    assert args["num_retries"] == 0
    assert LLMErrorCode.ERROR_TIMEOUT in model._retryable_errors
    assert LLMErrorCode.ERROR_CONNECTION in model._retryable_errors


def test_retry_backoff_is_bounded_exponential(monkeypatch):
    monkeypatch.setattr("rag.llm.chat_model.random.uniform", lambda lower, upper: 1.0)
    base = Base("test-key", "test-model", "http://127.0.0.1:9999/v1", retry_interval=2)
    litellm = LiteLLMBase("test-key", "test-model", provider="OpenAI", retry_interval=2)

    assert base._get_delay(0) == 2
    assert base._get_delay(4) == 32
    assert base._get_delay(10) == 60
    assert litellm._get_delay(10) == 60
