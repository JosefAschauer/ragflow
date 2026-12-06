#
#  Copyright 2024 The InfiniFlow Authors. All Rights Reserved.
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
import asyncio
import inspect
import logging
import queue
import re
import threading
from contextlib import aclosing
from functools import partial
from typing import Generator

from langfuse import propagate_attributes

from api.db.db_models import LLM
from api.db.services.common_service import CommonService
from api.db.services.tenant_llm_service import LLM4Tenant, TenantLLMService
from common.liveness import report_liveness, reports_liveness
from common.llm_call_kind import llm_call_kind
from common.token_utils import langfuse_run_attrs, num_tokens_from_string, record_run_token_usage, truncate
from rag.llm.chat_model import stop_on_repetition_supported


LLM_SETTING_DEFAULTS = {
    "temperature": 0.1,
    "top_p": 0.3,
}
# Invariant 195: a penalty has no default. Switched off or unset, it is omitted and the provider applies none;
# a substituted 0.7/0.4 taxed the repeated citation markers of cited answers (RC-26).
LLM_SETTING_OPTIONAL_KEYS = ("frequency_penalty", "presence_penalty")


def _enabled_value(llm_setting, key):
    """The stored value of `key` when its switch is on and the value is set; None otherwise."""
    if not llm_setting.get(f"{key}_enabled", True):
        return None
    return llm_setting.get(key)


def resolve_llm_setting(llm_setting):
    """Apply generation defaults and remove UI-only enable flags."""
    llm_setting = llm_setting or {}
    resolved = {}
    for key, default_value in LLM_SETTING_DEFAULTS.items():
        value = _enabled_value(llm_setting, key)
        resolved[key] = default_value if value is None else value
    for key in LLM_SETTING_OPTIONAL_KEYS:
        value = _enabled_value(llm_setting, key)
        if value is not None:
            resolved[key] = value

    for key, value in llm_setting.items():
        if key not in resolved and key not in LLM_SETTING_OPTIONAL_KEYS and not key.endswith("_enabled"):
            resolved[key] = value
    return resolved


class LLMService(CommonService):
    model = LLM


class LLMBundle(LLM4Tenant):
    def __init__(self, tenant_id: str, model_config: dict, lang="Chinese", **kwargs):
        super().__init__(tenant_id, model_config, lang, **kwargs)

    def _start_langfuse_observation(self, **kwargs):
        # Correlating attributes (session_id/user_id) let Langfuse group all of a
        # turn's generations. They may come from this bundle (chat/dialog path) or,
        # for agent runs whose bundles are created without them, from the per-run
        # context installed by Canvas.run.
        attrs = {}
        if self.langfuse_session_id:
            attrs["session_id"] = self.langfuse_session_id
        run_attrs = langfuse_run_attrs.get()
        if run_attrs:
            for k in ("session_id", "user_id"):
                if run_attrs.get(k) and k not in attrs:
                    attrs[k] = run_attrs[k]
        if attrs:
            with propagate_attributes(**attrs):
                return self.langfuse.start_observation(**kwargs)
        return self.langfuse.start_observation(**kwargs)

    @staticmethod
    def _end_generation_on_error(generation, error: BaseException) -> None:
        """End a generation for a call that raised, was cancelled or was closed (invariant 189).

        Best effort: the caller re-raises `error`, so a telemetry failure here must not replace it (a
        cancellation would otherwise become an ordinary exception). `end()` runs even if `update()` fails."""
        if not generation:
            return
        try:
            generation.update(output={"error": str(error) or type(error).__name__})
        except Exception:
            logging.exception("Langfuse generation update failed while recording an error")
        try:
            generation.end()
        except Exception:
            logging.exception("Langfuse generation end failed while recording an error")

    def _reset_last_usage(self) -> None:
        """Clear the model's per-call usage so a failed call that returns before
        updating it cannot leak the previous call's usage into this run."""
        if hasattr(self.mdl, "last_usage"):
            self.mdl.last_usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}

    def _report_usage(self, total_tokens: int) -> dict:
        """Record a chat call's usage to the active agent run and return the
        prompt/completion/total split for Langfuse.

        ``total_tokens`` is the authoritative total from the call. The prompt/completion
        split is taken from the provider response (``mdl.last_usage``) only when it is
        consistent with ``total_tokens`` (i.e. produced by this same call); otherwise the
        split is reported as 0 while the total still aggregates correctly.
        """
        split = getattr(self.mdl, "last_usage", None) or {}
        prompt = int(split.get("prompt_tokens", 0) or 0)
        completion = int(split.get("completion_tokens", 0) or 0)
        if not total_tokens:
            total_tokens = int(split.get("total_tokens", 0) or 0)
        if (prompt + completion) != total_tokens:
            # Stale or inconsistent split — keep the total, drop the unreliable split.
            prompt, completion = 0, 0
        # Invariant 231 (Commit I): the call kind the caller's scope set ("other" outside every scope).
        kind = llm_call_kind.get()
        logging.debug("LLM chat usage kind=%s prompt=%d completion=%d total=%d", kind, prompt, completion, total_tokens)
        record_run_token_usage(prompt, completion, total_tokens, kind=kind)
        return {"input": prompt, "output": completion, "total": total_tokens}

    def close(self):
        """Release resources held by this LLMBundle instance."""
        super().close()

    def clone(self):
        kwargs = {
            "trace_context": dict(self.trace_context or {}),
            "langfuse_session_id": self.langfuse_session_id,
            "verbose_tool_use": self.verbose_tool_use,
        }
        for attr, key in (("max_retries", "max_retries"), ("base_delay", "retry_interval"), ("max_rounds", "max_rounds")):
            value = getattr(self.mdl, attr, None)
            if value is not None:
                kwargs[key] = value
        return LLMBundle(self.tenant_id, dict(self.model_config), lang=getattr(self, "lang", "Chinese"), **kwargs)

    def __enter__(self):
        """Enter context manager."""
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """Exit context manager and release resources."""
        self.close()
        return False

    def bind_tools(self, toolcall_session, tools):
        if not self.is_tools:
            logging.warning("Model does not support tool call, but you have assigned one or more tools to it!")
            return
        self.mdl.bind_tools(toolcall_session, tools)

    def encode(self, texts: list):
        if self.langfuse:
            generation = self._start_langfuse_observation(trace_context=self.trace_context, as_type="generation", name="encode", model=self.model_config["llm_name"], input={"texts": texts})

        safe_texts = []
        for idx, text in enumerate(texts):
            # Embedding APIs (OpenAI-compatible, Zhipu, etc.) reject empty or
            # whitespace-only inputs with errors like "Input at index N cannot
            # be empty or whitespace only". Upstream parsers can produce such
            # chunks — e.g. when OCR/vision on an embedded DOCX image returns
            # nothing, or a table has only empty cells — so coerce to a safe
            # placeholder here, at the single boundary every embedding path
            # funnels through.
            if text is None or not str(text).strip():
                marker = "None" if text is None else "whitespace-only"
                logging.warning(
                    # codeql[py/clear-text-logging-sensitive-data] False positive:
                    # model_config["llm_name"] is the model identifier (e.g.
                    # "gpt-4"), not an API key or credential. CodeQL flags
                    # it as a sensitive data source only because it lives
                    # in the same dict as api_key.
                    "LLMBundle.encode: empty input at index %d (%s) coerced to placeholder 'None' for model %s",
                    idx,
                    marker,
                    self.model_config["llm_name"],
                )
                safe_texts.append("None")
                continue
            token_size = num_tokens_from_string(text)
            if token_size > self.max_length * 0.95:
                target_len = int(self.max_length * 0.95)
                logging.debug(
                    "LLMBundle.encode truncating input: index=%d model=%s original_tokens=%d target_tokens=%d",
                    idx,
                    self.model_config["llm_name"],
                    token_size,
                    target_len,
                )
                safe_texts.append(truncate(text, target_len))
            else:
                safe_texts.append(text)

        embeddings, used_tokens = self.mdl.encode(safe_texts)
        if self.model_config["llm_factory"] == "Builtin":
            logging.debug("LLMBundle.encode query: {}, emd len: {}, used_tokens: {}. Builtin model don't need to update token usage".format(texts, len(embeddings), used_tokens))
        else:
            logging.info("LLMBundle.encode used_tokens: %d", used_tokens)

        if self.langfuse:
            generation.update(usage_details={"total_tokens": used_tokens})
            generation.end()

        return embeddings, used_tokens

    def encode_queries(self, query: str):
        if self.langfuse:
            generation = self._start_langfuse_observation(trace_context=self.trace_context, as_type="generation", name="encode_queries", model=self.model_config["llm_name"], input={"query": query})

        if query is None or not str(query).strip():
            marker = "None" if query is None else "whitespace-only"
            logging.warning(
                # codeql[py/clear-text-logging-sensitive-data] False positive:
                # llm_name is a model identifier, not a credential. See the
                # matching suppression on the encode() warning above.
                "LLMBundle.encode_queries: empty query (%s) coerced to placeholder 'None' for model %s",
                marker,
                self.model_config["llm_name"],
            )
            query = "None"
        emd, used_tokens = self.mdl.encode_queries(query)
        if self.model_config["llm_factory"] == "Builtin":
            logging.info("LLMBundle.encode_queries query: {}, emd len: {}, used_tokens: {}. Builtin model don't need to update token usage".format(query, len(emd), used_tokens))
        else:
            logging.info("LLMBundle.encode_queries used_tokens: %d", used_tokens)

        if self.langfuse:
            generation.update(usage_details={"total_tokens": used_tokens})
            generation.end()

        return emd, used_tokens

    def encode_visual_pages(self, images: list):
        embeddings, used_tokens = self.mdl.encode_visual_pages(images)
        # Legacy tenant_llm rows carry an int id for usage accounting;
        # provider-instance configs don't (upstream dropped per-row counters).
        if used_tokens and self.model_config.get("id") and self.model_config["llm_factory"] != "Builtin":
            TenantLLMService.increase_usage_by_id(self.model_config["id"], used_tokens)
        return embeddings, used_tokens

    def encode_visual_query(self, query: str):
        embedding, used_tokens = self.mdl.encode_visual_query(query)
        if used_tokens and self.model_config.get("id") and self.model_config["llm_factory"] != "Builtin":
            TenantLLMService.increase_usage_by_id(self.model_config["id"], used_tokens)
        return embedding, used_tokens

    def pool_multivector(self, multivector):
        return self.mdl.pool_multivector(multivector)

    def pool_multivector_rows(self, multivector, max_rows=32):
        return self.mdl.pool_multivector_rows(multivector, max_rows=max_rows)

    def pool_multivector_toolkit(self, multivector, *, strategy="auto", max_rows=32, model_name=""):
        if hasattr(self.mdl, "pool_multivector_toolkit"):
            return self.mdl.pool_multivector_toolkit(
                multivector,
                strategy=strategy,
                max_rows=max_rows,
                model_name=model_name,
            )
        return self.mdl.pool_multivector_rows(multivector, max_rows=max_rows)

    def patch_layout(self, image_width, image_height, num_tokens):
        """Invariant 206: the vision model's exact page patch layout, or None."""
        layout = getattr(self.mdl, "patch_layout", None)
        return layout(image_width, image_height, num_tokens) if layout else None

    def check_available(self):
        if hasattr(self.mdl, "check_available"):
            return self.mdl.check_available()
        return True, ""

    def supports_sparse(self) -> bool:
        return hasattr(self.mdl, "supports_sparse") and self.mdl.supports_sparse()

    def encode_sparse(self, texts: list):
        if not self.supports_sparse():
            return [], 0
        return self.mdl.encode_sparse(texts)

    def encode_sparse_queries(self, query: str):
        if not self.supports_sparse():
            return None, 0
        return self.mdl.encode_sparse_queries(query)

    def similarity(self, query: str, texts: list):
        if self.langfuse:
            generation = self._start_langfuse_observation(
                trace_context=self.trace_context, as_type="generation", name="similarity", model=self.model_config["llm_name"], input={"query": query, "texts": texts}
            )

        sim, used_tokens = self.mdl.similarity(query, texts)
        logging.info("LLMBundle.similarity used_tokens: %d", used_tokens)

        if self.langfuse:
            generation.update(usage_details={"total_tokens": used_tokens})
            generation.end()

        return sim, used_tokens

    def supports_multimodal(self) -> bool:
        supports = getattr(self.mdl, "supports_multimodal", None)
        if not callable(supports):
            return False
        try:
            return bool(supports())
        except Exception:
            logging.exception("LLMBundle.supports_multimodal failed for %s", self.model_config.get("llm_name"))
            return False

    def score_multimodal(self, query: str, candidates: list):
        if self.langfuse:
            generation = self.langfuse.start_observation(
                trace_context=self.trace_context,
                as_type="generation",
                name="score_multimodal",
                model=self.model_config["llm_name"],
                input={"query": query, "candidate_count": len(candidates or [])},
            )

        score_fn = getattr(self.mdl, "score_multimodal", None)
        if callable(score_fn):
            sim, used_tokens = score_fn(query, candidates)
        else:
            texts = [str((candidate or {}).get("text", "") or "") for candidate in candidates or []]
            sim, used_tokens = self.mdl.similarity(query, texts)
        if self.model_config.get("id") and not TenantLLMService.increase_usage_by_id(self.model_config["id"], used_tokens):
            logging.error("LLMBundle.score_multimodal can't update token usage for %s/RERANK used_tokens: %s", self.tenant_id, used_tokens)

        if self.langfuse:
            generation.update(usage_details={"total_tokens": used_tokens})
            generation.end()

        return sim, used_tokens

    def score_visual_query_images(self, query: str, images: list):
        if self.langfuse:
            generation = self.langfuse.start_generation(
                trace_context=self.trace_context,
                name="vision_similarity",
                model=self.model_config["llm_name"],
                input={"query": query, "image_count": len(images)},
            )

        sim, used_tokens = self.mdl.similarity(query, images)
        if self.model_config.get("id") and not TenantLLMService.increase_usage_by_id(self.model_config["id"], used_tokens):
            logging.error(
                "LLMBundle.score_visual_query_images can't update token usage for %s/VISION_RERANK used_tokens: %s",
                self.tenant_id,
                used_tokens,
            )

        if self.langfuse:
            generation.update(usage_details={"total_tokens": used_tokens})
            generation.end()

        return sim, used_tokens

    def describe(self, image, max_tokens=300):
        if self.langfuse:
            generation = self._start_langfuse_observation(trace_context=self.trace_context, as_type="generation", name="describe", metadata={"model": self.model_config["llm_name"]})

        txt, used_tokens = self.mdl.describe(image)
        logging.info("LLMBundle.describe used_tokens: %d", used_tokens)

        if self.langfuse:
            generation.update(output={"output": txt}, usage_details={"total_tokens": used_tokens})
            generation.end()

        return txt

    def describe_with_prompt(self, image, prompt):
        if self.langfuse:
            generation = self._start_langfuse_observation(
                trace_context=self.trace_context, as_type="generation", name="describe_with_prompt", metadata={"model": self.model_config["llm_name"], "prompt": prompt}
            )

        try:
            txt, used_tokens = self.mdl.describe_with_prompt(image, prompt)
        finally:
            # RC-255: one describe call is one unit of silent work (expand_vision_hits makes them one after another in
            # thread_pool_exec workers, which copy the producer's context); it reports on return and on raise.
            report_liveness()
        logging.info("LLMBundle.describe_with_prompt used_tokens: %d", used_tokens)

        if self.langfuse:
            generation.update(output={"output": txt}, usage_details={"total_tokens": used_tokens})
            generation.end()

        return txt

    def describe_with_prompt_and_logprobs(self, image, prompt, top_logprobs=5):
        if not hasattr(self.mdl, "describe_with_prompt_and_logprobs"):
            txt = self.describe_with_prompt(image, prompt)
            return txt, None
        txt, used_tokens, logprobs_content = self.mdl.describe_with_prompt_and_logprobs(
            image, prompt, top_logprobs=top_logprobs
        )
        if self.model_config.get("id") and not TenantLLMService.increase_usage_by_id(self.model_config["id"], used_tokens):
            logging.error("LLMBundle.describe can't update token usage for %s", self.tenant_id)
        return txt, logprobs_content

    def image_refusal(self, image):
        refusal = getattr(self.mdl, "image_refusal", None)
        if not callable(refusal):
            return None
        return refusal(image)

    def transcription(self, audio):
        if self.langfuse:
            generation = self._start_langfuse_observation(trace_context=self.trace_context, as_type="generation", name="transcription", metadata={"model": self.model_config["llm_name"]})

        txt, used_tokens = self.mdl.transcription(audio)
        logging.info("LLMBundle.transcription used_tokens: %d", used_tokens)

        if self.langfuse:
            generation.update(output={"output": txt}, usage_details={"total_tokens": used_tokens})
            generation.end()

        return txt

    def stream_transcription(self, audio):
        mdl = self.mdl
        supports_stream = hasattr(mdl, "stream_transcription") and callable(getattr(mdl, "stream_transcription"))
        if supports_stream:
            if self.langfuse:
                generation = self._start_langfuse_observation(
                    as_type="generation",
                    trace_context=self.trace_context,
                    name="stream_transcription",
                    metadata={"model": self.model_config["llm_name"]},
                )
            final_text = ""
            used_tokens = 0

            try:
                for evt in mdl.stream_transcription(audio):
                    if evt.get("event") == "final":
                        final_text = evt.get("text", "")

                    yield evt

            except Exception as e:
                err = {"event": "error", "text": str(e)}
                yield err
                final_text = final_text or ""
            finally:
                if final_text:
                    used_tokens = num_tokens_from_string(final_text)
                    logging.info("LLMBundle.stream_transcription used_tokens: %d", used_tokens)

                if self.langfuse:
                    generation.update(
                        output={"output": final_text},
                        usage_details={"total_tokens": used_tokens},
                    )
                    generation.end()

            return

        if self.langfuse:
            generation = self._start_langfuse_observation(
                as_type="generation",
                trace_context=self.trace_context,
                name="stream_transcription",
                metadata={"model": self.model_config["llm_name"]},
            )

        full_text, used_tokens = mdl.transcription(audio)
        logging.info("LLMBundle.stream_transcription used_tokens: %d", used_tokens)

        if self.langfuse:
            generation.update(
                output={"output": full_text},
                usage_details={"total_tokens": used_tokens},
            )
            generation.end()

        yield {
            "event": "final",
            "text": full_text,
            "streaming": False,
        }

    def tts(self, text: str) -> Generator[bytes, None, None]:
        if self.langfuse:
            generation = self._start_langfuse_observation(trace_context=self.trace_context, as_type="generation", name="tts", input={"text": text})

        # RC-254: a spoken answer is one provider call per sentence in one worker thread (`_tts_async`, which copies
        # the producer's context); audio received is progress, and each call reports when it ends.
        try:
            for chunk in self.mdl.tts(text):
                if isinstance(chunk, int):
                    # codeql[py/clear-text-logging-sensitive-data] False positive:
                    # llm_name is a model identifier (e.g. "tts-1"), not a
                    # credential. The token count is non-sensitive.
                    logging.info("LLMBundle.tts used_tokens: {}, model_name: {}".format(chunk, self.model_config["llm_name"]))
                    return
                report_liveness()
                yield chunk
        finally:
            report_liveness()

        if self.langfuse:
            generation.end()

    def _remove_reasoning_content(self, txt: str) -> str:
        if txt is None:
            return None
        if txt.startswith("**ERROR**"):
            # Fork (Go-lab register, 2026-10-20): an error reply is passed on whole; a "</think>" inside the
            # provider's error text would otherwise cut the prefix callers recognise errors by.
            return txt
        first_think_start = txt.find("<think>")
        if first_think_start == -1:
            return txt

        last_think_end = txt.rfind("</think>")
        if last_think_end == -1:
            return txt

        if last_think_end < first_think_start:
            return txt

        return txt[last_think_end + len("</think>") :]

    @staticmethod
    def _clean_param(chat_partial, **kwargs):
        func = chat_partial.func
        sig = inspect.signature(func)
        support_var_args = False
        allowed_params = set()

        for param in sig.parameters.values():
            if param.kind == inspect.Parameter.VAR_KEYWORD:
                support_var_args = True
            elif param.kind in (inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.KEYWORD_ONLY):
                allowed_params.add(param.name)
        if support_var_args:
            return kwargs
        else:
            return {k: v for k, v in kwargs.items() if k in allowed_params}

    def _run_coroutine_sync(self, coro):
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(coro)

        result_queue: queue.Queue = queue.Queue()

        def runner():
            try:
                result_queue.put((True, asyncio.run(coro)))
            except Exception as e:
                result_queue.put((False, e))

        thread = threading.Thread(target=runner, daemon=True)
        thread.start()
        thread.join()

        success, value = result_queue.get_nowait()
        if success:
            return value
        raise value

    def _sync_from_async_stream(self, async_gen_fn, *args, **kwargs):
        result_queue: queue.Queue = queue.Queue()

        def runner():
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)

            async def consume():
                try:
                    async for item in async_gen_fn(*args, **kwargs):
                        result_queue.put(item)
                except Exception as e:
                    result_queue.put(e)
                finally:
                    result_queue.put(StopIteration)

            loop.run_until_complete(consume())
            loop.close()

        threading.Thread(target=runner, daemon=True).start()

        while True:
            item = result_queue.get()
            if item is StopIteration:
                break
            if isinstance(item, Exception):
                raise item
            yield item

    def _bridge_sync_stream(self, gen):
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue = asyncio.Queue()

        def worker():
            try:
                for item in gen:
                    loop.call_soon_threadsafe(queue.put_nowait, item)
            except Exception as e:
                loop.call_soon_threadsafe(queue.put_nowait, e)
            finally:
                loop.call_soon_threadsafe(queue.put_nowait, StopAsyncIteration)

        threading.Thread(target=worker, daemon=True).start()
        return queue

    # Invariant 199: one non-stream call (a grounding request, a non-stream answer, a verifier call) is a unit of
    # silent work for a streaming chat producer. A provider stream read inside it reports per chunk, and tool rounds
    # per reply and tool batch (RC-243, invariant 258; rag/llm/chat_model.py).
    @reports_liveness
    async def async_chat(self, system: str, history: list, gen_conf: dict = {}, **kwargs):
        stop_on_repetition = kwargs.pop("stop_on_repetition", False)
        if self.is_tools and getattr(self.mdl, "is_tools", False) and hasattr(self.mdl, "async_chat_with_tools"):
            base_fn = self.mdl.async_chat_with_tools
        elif hasattr(self.mdl, "async_chat"):
            base_fn = self.mdl.async_chat
            # RC-144 U4: passed on only where the model can stop inside the attempt; elsewhere today's path runs.
            if stop_on_repetition and stop_on_repetition_supported(self.mdl, "chat"):
                kwargs["stop_on_repetition"] = True
        else:
            raise RuntimeError(f"Model {self.mdl} does not implement async_chat or async_chat_with_tools")

        generation = None
        if self.langfuse:
            generation = self._start_langfuse_observation(
                trace_context=self.trace_context, as_type="generation", name="chat", model=self.model_config["llm_name"], input={"system": system, "history": history}
            )

        chat_partial = partial(base_fn, system, history, gen_conf)
        use_kwargs = self._clean_param(chat_partial, **kwargs)

        self._reset_last_usage()
        try:
            txt, used_tokens = await chat_partial(**use_kwargs)
        # BaseException: a cancelled call (the grounding request timeout) must end its
        # generation too (invariant 189).
        except BaseException as e:
            self._end_generation_on_error(generation, e)
            raise

        txt = self._remove_reasoning_content(txt)
        if not self.verbose_tool_use:
            txt = re.sub(r"<tool_call>.*?</tool_call>", "", txt, flags=re.DOTALL)

        if used_tokens:
            logging.info("LLMBundle.async_chat used_tokens: %d", used_tokens)

        usage_details = self._report_usage(used_tokens)

        if generation:
            generation.update(output={"output": txt}, usage_details=usage_details)
            generation.end()

        return txt

    async def async_chat_streamly(self, system: str, history: list, gen_conf: dict = {}, **kwargs):
        total_tokens = 0
        ans = ""
        _bundle_is_tools = self.is_tools
        _mdl_is_tools = getattr(self.mdl, "is_tools", False)
        _has_with_tools = hasattr(self.mdl, "async_chat_streamly_with_tools")
        if _bundle_is_tools and _mdl_is_tools and _has_with_tools:
            stream_fn = getattr(self.mdl, "async_chat_streamly_with_tools", None)
        elif hasattr(self.mdl, "async_chat_streamly"):
            stream_fn = getattr(self.mdl, "async_chat_streamly", None)
        else:
            raise RuntimeError(f"Model {self.mdl} does not implement async_chat or async_chat_with_tools")

        generation = None
        if self.langfuse:
            generation = self._start_langfuse_observation(
                trace_context=self.trace_context, as_type="generation", name="chat_streamly", model=self.model_config["llm_name"], input={"system": system, "history": history}
            )

        if stream_fn:
            chat_partial = partial(stream_fn, system, history, gen_conf)
            use_kwargs = self._clean_param(chat_partial, **kwargs)
            self._reset_last_usage()
            try:
                # Invariant 245: the model stream is closed when this generator stops (the sentinel break, a consumer's
                # close), inside the try so a close-time error still ends the generation (invariant 189).
                async with aclosing(chat_partial(**use_kwargs)) as model_stream:
                    async for txt in model_stream:
                        if isinstance(txt, int):
                            total_tokens = txt
                            break

                        if txt.endswith("</think>") and ans.endswith("</think>"):
                            ans = ans[: -len("</think>")]

                        if not self.verbose_tool_use:
                            txt = re.sub(r"<tool_call>.*?</tool_call>", "", txt, flags=re.DOTALL)

                        ans += txt
                        report_liveness()  # invariant 199: a stream the relay does not see still shows progress
                        yield ans
            # BaseException: a cancelled or closed stream (GeneratorExit at the yield) must
            # end its generation too (invariant 189).
            except BaseException as e:
                self._end_generation_on_error(generation, e)
                raise
            if total_tokens:
                logging.info("LLMBundle.async_chat_streamly used_tokens: %d", total_tokens)
            # The streaming backend returns the authoritative total through
            # the integer sentinel, but may not populate mdl.last_usage.
            # Preserve that total so CountingChatModel can attribute it to
            # the current phase instead of reporting zero tokens.
            split = getattr(self.mdl, "last_usage", None) or {}
            prompt_tokens = int(split.get("prompt_tokens", 0) or 0)
            completion_tokens = int(split.get("completion_tokens", 0) or 0)
            self.mdl.last_usage = {
                "prompt_tokens": prompt_tokens if prompt_tokens + completion_tokens == total_tokens else 0,
                "completion_tokens": completion_tokens if prompt_tokens + completion_tokens == total_tokens else 0,
                "total_tokens": total_tokens,
            }
            usage_details = self._report_usage(total_tokens)
            if generation:
                generation.update(output={"output": ans}, usage_details=usage_details)
                generation.end()
            return

    async def async_chat_streamly_delta(self, system: str, history: list, gen_conf: dict = {}, **kwargs):
        total_tokens = 0
        ans = ""
        stop_on_repetition = kwargs.pop("stop_on_repetition", False)
        if self.is_tools and getattr(self.mdl, "is_tools", False) and hasattr(self.mdl, "async_chat_streamly_with_tools"):
            stream_fn = getattr(self.mdl, "async_chat_streamly_with_tools", None)
        elif hasattr(self.mdl, "async_chat_streamly"):
            stream_fn = getattr(self.mdl, "async_chat_streamly", None)
            # RC-144 U4: passed on only where the model can stop inside the attempt; elsewhere today's path runs.
            if stop_on_repetition and stop_on_repetition_supported(self.mdl, "stream"):
                kwargs["stop_on_repetition"] = True
        else:
            raise RuntimeError(f"Model {self.mdl} does not implement async_chat or async_chat_with_tools")

        generation = None
        if self.langfuse:
            generation = self._start_langfuse_observation(
                trace_context=self.trace_context, as_type="generation", name="chat_streamly", model=self.model_config["llm_name"], input={"system": system, "history": history}
            )

        if stream_fn:
            chat_partial = partial(stream_fn, system, history, gen_conf)
            use_kwargs = self._clean_param(chat_partial, **kwargs)
            self._reset_last_usage()
            try:
                # Invariant 245: as in async_chat_streamly.
                async with aclosing(chat_partial(**use_kwargs)) as model_stream:
                    async for txt in model_stream:
                        if isinstance(txt, int):
                            total_tokens = txt
                            break

                        if txt.endswith("</think>") and ans.endswith("</think>"):
                            ans = ans[: -len("</think>")]

                        if not self.verbose_tool_use:
                            txt = re.sub(r"<tool_call>.*?</tool_call>", "", txt, flags=re.DOTALL)

                        ans += txt
                        report_liveness()  # invariant 199: a stream the relay does not see still shows progress
                        yield txt
            # BaseException: a cancelled or closed stream (GeneratorExit at the yield) must
            # end its generation too (invariant 189).
            except BaseException as e:
                self._end_generation_on_error(generation, e)
                raise
            if total_tokens:
                logging.info("LLMBundle.async_chat_streamly_delta used_tokens: %d", total_tokens)
            # Streaming providers may expose only the integer total sentinel;
            # make it available to the phase accounting proxy.
            split = getattr(self.mdl, "last_usage", None) or {}
            prompt_tokens = int(split.get("prompt_tokens", 0) or 0)
            completion_tokens = int(split.get("completion_tokens", 0) or 0)
            self.mdl.last_usage = {
                "prompt_tokens": prompt_tokens if prompt_tokens + completion_tokens == total_tokens else 0,
                "completion_tokens": completion_tokens if prompt_tokens + completion_tokens == total_tokens else 0,
                "total_tokens": total_tokens,
            }
            usage_details = self._report_usage(total_tokens)
            if generation:
                generation.update(output={"output": ans}, usage_details=usage_details)
                generation.end()
            return
