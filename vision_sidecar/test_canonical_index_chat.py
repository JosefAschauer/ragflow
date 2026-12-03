"""Index mode's chat model: the config boundary, the key secret and the LLM cache adapters.

The unit tier uses stubs (no fork imports, loopback only). The LAB_RUNTIME tier
runs the real vendored functions in a fresh process: the cache key derivation and
the chat model resolution are pinned against what the fork computes.
"""
import json
import logging
import os
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import canonical as c
import canonical_bootstrap as bootstrap
import canonical_index as ci
from test_canonical_index import encode, request
from test_canonical_index_vision import HERE, LAB_RUNTIME, FakeGateway, run_index, vision_request

REF = "gpt-x@default@OpenAI-API-Compatible"
# Swallowed cache errors are logged; the suite counts them instead of printing them.
logging.getLogger("ragflow.llm_cache").setLevel(logging.CRITICAL)


def chat_config(**changes):
    config = dict(ref=REF, llm_factory="OpenAI-API-Compatible", llm_name="gpt-x", model_type="chat",
                  api_base="http://chat-stub:8080", max_tokens=16384, runtime_model_name="gpt-x", profile=None,
                  is_tools=False, mode="stub")
    config.update(changes)
    return config


def toc_request(**changes):
    req = request()
    req["task"].update(llm_id=REF, parser_config=dict(toc_extraction=True), kb_parser_config={})
    req["chat_model_config"] = chat_config(**changes)
    return req


class ChatRequestTests(unittest.TestCase):
    def test_valid_toc_request(self):
        parsed, binary = ci.read_index_request(encode(toc_request()))
        self.assertIsNone(binary)
        self.assertEqual(parsed["chat_model_config"]["ref"], REF)
        self.assertEqual(ci.endpoints(parsed), [("forkindex", 18090), ("model-egress", 18080), ("chat-stub", 8080)])

    def test_optional_keys_may_be_absent(self):
        req = toc_request()
        for key in ci.CHAT_MODEL_OPTIONAL:
            del req["chat_model_config"][key]
        ci.read_index_request(encode(req))

    def test_go_golden_toc_request_is_admitted(self):
        # The TOC index request Go's runner sends, pinned byte for byte on the Go side
        # (TestTOCIndexRequestIsWhatTheSidecarReads): this reader must admit it.
        blob = (Path(HERE) / "testdata" / "go_toc_index_request.json").read_bytes()
        parsed, binary = ci.read_index_request(blob)
        self.assertIsNone(binary)
        chat = parsed["chat_model_config"]
        self.assertEqual(parsed["task"]["llm_id"], chat["ref"])
        self.assertTrue(ci.toc_requested(parsed["task"]))
        self.assertEqual(chat["model_type"], "chat")
        self.assertEqual(chat["mode"], "stub")
        self.assertEqual(set(chat) - ci.CHAT_MODEL_FIELDS - ci.CHAT_MODEL_OPTIONAL, set())
        self.assertEqual(ci.endpoints(parsed)[-1], ("chat-stub", 8080))

    def test_go_golden_requests_without_toc_carry_null(self):
        blob = (Path(HERE) / "testdata" / "go_vision_index_request.json").read_bytes()
        self.assertIsNone(json.loads(blob)["chat_model_config"])
        ci.read_index_request(blob)

    def test_the_field_is_required(self):
        req = toc_request()
        del req["chat_model_config"]
        with self.assertRaisesRegex(c.BoundaryError, "^envelope_fields$"):
            ci.read_index_request(encode(req))

    def test_rejections(self):
        mutations = {
            "chat_model_credential": [lambda r: r["chat_model_config"].update(api_key="k")],
            "chat_model_payload": [lambda r: r["chat_model_config"].update(api_key_payload="k")],
            "chat_model_id": [lambda r: r["chat_model_config"].update(id=7)],
            "chat_model_mode": [lambda r: r["chat_model_config"].update(mode="live"),
                                lambda r: r["chat_model_config"].update(mode="Stub"),
                                lambda r: r["chat_model_config"].update(mode=None),
                                lambda r: r["chat_model_config"].update(mode=["stub"])],
            "chat_model_type": [lambda r: r["chat_model_config"].update(model_type="embedding"),
                                lambda r: r["chat_model_config"].update(model_type="vision_retrieval")],
            "chat_model_ref": [lambda r: r["task"].update(llm_id="other@default@OpenAI-API-Compatible"),
                               lambda r: r["task"].pop("llm_id")],
            "chat_model_config": [lambda r: r["chat_model_config"].update(extra=1),
                                  lambda r: r["chat_model_config"].pop("llm_name"),
                                  lambda r: r["chat_model_config"].pop("api_base"),
                                  lambda r: r["chat_model_config"].pop("mode"),
                                  lambda r: r["chat_model_config"].update(max_tokens="1"),
                                  lambda r: r["chat_model_config"].update(max_tokens=True),
                                  lambda r: r["chat_model_config"].update(max_tokens=-1),
                                  lambda r: r["chat_model_config"].update(llm_name=""),
                                  lambda r: r["chat_model_config"].update(llm_factory=3),
                                  lambda r: r["chat_model_config"].update(ref=""),
                                  lambda r: r["chat_model_config"].update(ref="r" * 513),
                                  lambda r: r["chat_model_config"].update(is_tools="yes"),
                                  lambda r: r["chat_model_config"].update(profile=5),
                                  lambda r: r["chat_model_config"].update(runtime_model_name=["x"]),
                                  lambda r: r.update(chat_model_config=[])],
            "model_endpoint": [lambda r: r["chat_model_config"].update(api_base="file:///etc/passwd"),
                               lambda r: r["chat_model_config"].update(api_base="ftp://host/x"),
                               lambda r: r["chat_model_config"].update(api_base="chat-stub:8080"),
                               lambda r: r["chat_model_config"].update(api_base="http://bad host/x")],
        }
        for code, cases in mutations.items():
            for number, mutate in enumerate(cases):
                req = toc_request()
                mutate(req)
                with self.subTest(code=code, case=number), self.assertRaisesRegex(c.BoundaryError, f"^{code}$"):
                    ci.read_index_request(encode(req))

    def test_strings_the_fork_admits_are_admitted(self):
        # Python's own rule (and Go's validChatField): profile and runtime_model_name are any string of
        # at most 512 characters, the empty string included; names are non-empty strings of any content.
        for changes in (dict(profile=""), dict(runtime_model_name=""), dict(runtime_model_name=" rt "),
                        dict(profile="é" * 512), dict(llm_name=" gpt-x "), dict(llm_factory=" Factory ")):
            with self.subTest(changes=changes):
                ci.read_index_request(encode(toc_request(**changes)))

    def test_named_reasons_come_before_the_generic_field_check(self):
        req = toc_request()
        req["chat_model_config"].update(api_key="k", id=3, extra=1)
        with self.assertRaisesRegex(c.BoundaryError, "^chat_model_credential$"):
            ci.read_index_request(encode(req))

    def test_toc_is_decided_again_from_the_task(self):
        # The fork's predicate (task_handler.py:1003) on the task: a chat model exactly for TOC ranges.
        for parser_id, config in (("naive", dict(toc_extraction=True)), ("NAIVE", dict(toc_extraction=1))):
            req = toc_request()
            req["task"].update(parser_id=parser_id, parser_config=config)
            ci.read_index_request(encode(req))
        no_toc = (("naive", {}), ("naive", dict(toc_extraction=False)), ("general", dict(toc_extraction=True)),
                  ("naive", dict(toc_extraction=0)))
        for parser_id, config in no_toc:
            with self.subTest(parser_id=parser_id, config=config):
                req = toc_request()
                req["task"].update(parser_id=parser_id, parser_config=config)
                with self.assertRaisesRegex(c.BoundaryError, "^toc_inputs$"):
                    ci.read_index_request(encode(req))
                req = request()
                req["task"].update(parser_id="naive", parser_config=dict(toc_extraction=True))
                with self.assertRaisesRegex(c.BoundaryError, "^toc_inputs$"):
                    ci.read_index_request(encode(req))
        # And no chat model without TOC is the ordinary request.
        ci.read_index_request(encode(request()))

    def test_toc_works_together_with_vision(self):
        req = vision_request()
        req["task"].update(llm_id=REF)
        req["task"]["parser_config"].update(toc_extraction=True)
        req["chat_model_config"] = chat_config()
        parsed, binary = ci.read_index_request(encode(req))
        self.assertIsNotNone(binary)
        self.assertEqual(ci.endpoints(parsed)[-1], ("chat-stub", 8080))


class ChatEndpointTests(unittest.TestCase):
    def test_chat_endpoint_schemes_and_default_ports(self):
        cases = {"http://chat-stub:8080": ("chat-stub", 8080), "http://chat-stub": ("chat-stub", 80),
                 "https://api.cloud.example/v1": ("api.cloud.example", 443),
                 "https://api.cloud.example:8443/v1": ("api.cloud.example", 8443)}
        for base, expected in cases.items():
            with self.subTest(base=base):
                req, _ = ci.read_index_request(encode(toc_request(api_base=base)))
                self.assertEqual(ci.endpoints(req)[-1], expected)

    def test_chat_endpoint_joins_only_when_present(self):
        req, _ = ci.read_index_request(encode(request()))
        self.assertEqual(ci.endpoints(req), [("forkindex", 18090), ("model-egress", 18080)])
        self.assertNotIn(("chat-stub", 8080), ci.endpoints(req))

    def test_the_same_endpoint_is_listed_once(self):
        req = toc_request(api_base="http://model-egress:18080")
        parsed, _ = ci.read_index_request(encode(req))
        self.assertEqual(ci.endpoints(parsed), [("forkindex", 18090), ("model-egress", 18080)])

    def test_embedding_and_vision_endpoints_stay_http_only(self):
        # _model_endpoint is shared; only the chat model may be https (finding 21).
        req = request()
        req["model_config"]["api_base"] = "https://embed.example/v1"
        with self.assertRaisesRegex(c.BoundaryError, "^model_endpoint$"):
            ci.endpoints(ci.read_index_request(encode(req))[0])
        vision = vision_request()
        vision["vision_model_config"]["api_base"] = "https://vision.example"
        with self.assertRaisesRegex(c.BoundaryError, "^model_endpoint$"):
            ci.read_index_request(encode(vision))
        self.assertEqual(ci._model_endpoint(dict(api_base="http://h")), ("h", 80))
        with self.assertRaises(c.BoundaryError):
            ci._model_endpoint(dict(api_base="https://h"))


class ChatKeyTests(unittest.TestCase):
    def secrets(self, embedding=None, chat=None):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        paths = {}
        for name, value in (("model-api-key", embedding), ("chat-model-api-key", chat)):
            path = Path(directory.name) / name
            if value is not None:
                path.write_text(value + "\n")
            paths[name] = str(path)
        return paths

    def test_chat_key_is_its_own_secret(self):
        paths = self.secrets(embedding="embed-key", chat="chat-key")
        with patch.object(ci, "MODEL_KEY_FILE", paths["model-api-key"]), patch.object(ci, "CHAT_KEY_FILE", paths["chat-model-api-key"]):
            self.assertEqual(ci.model_key(), "embed-key")
            self.assertEqual(ci.chat_model_key("cloud"), "chat-key")
            req, _ = ci.read_index_request(encode(toc_request(mode="cloud", api_base="https://api.cloud.example/v1")))
            resolved = ci.chat_model_lookup(req)("tenant", "chat", REF)
            self.assertEqual(resolved["api_key"], "chat-key")
            # The embedding/vision lookups keep the embedding key and never see the chat key.
            vision = vision_request()
            by_name, _ = ci.vision_model_lookup(vision)
            self.assertEqual(by_name("tenant", "vision_retrieval", vision["vision_model_config"]["ref"])["api_key"], "embed-key")

    def test_stub_mode_never_reads_the_chat_key_and_sends_the_placeholder(self):
        # A real key mounted next to a stub request must never travel to the stub (plain http).
        paths = self.secrets(chat="real-key-must-not-leave")

        def forbidden(path, code):
            self.fail("stub mode read a secret: " + path)
        with patch.object(ci, "CHAT_KEY_FILE", paths["chat-model-api-key"]), patch.object(ci, "_secret", forbidden):
            self.assertEqual(ci.chat_model_key("stub"), ci.CHAT_KEY_PLACEHOLDER)
            req, _ = ci.read_index_request(encode(toc_request()))
            resolved = ci.chat_model_lookup(req)("tenant", "chat", REF)
        self.assertEqual(resolved["api_key"], ci.CHAT_KEY_PLACEHOLDER)
        self.assertNotIn("real-key-must-not-leave", json.dumps(resolved))
        self.assertNotIn("mode", resolved)

    def test_cloud_mode_without_a_key_is_refused_before_any_work(self):
        # The request is refused at the boundary (read_index_request), not when the TOC step resolves the model.
        base = "https://api.cloud.example/v1"
        for label, chat in (("absent", None), ("empty", ""), ("blank", "  ")):
            paths = self.secrets(chat=chat)
            with self.subTest(key=label), patch.object(ci, "CHAT_KEY_FILE", paths["chat-model-api-key"]), \
                    self.assertRaisesRegex(c.BoundaryError, "^chat_model_key$"):
                ci.read_index_request(encode(toc_request(mode="cloud", api_base=base)))
        paths = self.secrets(chat="chat-key")
        with patch.object(ci, "CHAT_KEY_FILE", paths["chat-model-api-key"]):
            ci.read_index_request(encode(toc_request(mode="cloud", api_base=base)))
        with self.assertRaisesRegex(c.BoundaryError, "^chat_model_mode$"):
            ci.chat_model_key("live")

    def test_cloud_mode_never_sends_the_placeholder(self):
        paths = self.secrets(chat=None)
        with patch.object(ci, "CHAT_KEY_FILE", paths["chat-model-api-key"]), self.assertRaisesRegex(c.BoundaryError, "^chat_model_key$"):
            ci.chat_model_key("cloud")

    def test_no_mount_means_an_empty_embedding_key_and_the_chat_placeholder(self):
        # The OpenAI-compatible chat client refuses an empty key (Missing credentials), the stub
        # takes none: the placeholder is what a keyless lab sends. Embedding/vision keep "".
        paths = self.secrets()
        with patch.object(ci, "MODEL_KEY_FILE", paths["model-api-key"]), patch.object(ci, "CHAT_KEY_FILE", paths["chat-model-api-key"]):
            self.assertEqual(ci.chat_model_key("stub"), ci.CHAT_KEY_PLACEHOLDER)
            self.assertNotEqual(ci.CHAT_KEY_PLACEHOLDER, "")
            self.assertEqual(ci.model_key(), "")

    def test_a_mounted_empty_chat_key_is_refused(self):
        paths = self.secrets(chat="")
        with patch.object(ci, "CHAT_KEY_FILE", paths["chat-model-api-key"]), self.assertRaisesRegex(c.BoundaryError, "^chat_model_key$"):
            ci.chat_model_key("cloud")

    def test_each_key_reads_only_its_own_file(self):
        paths = self.secrets(embedding="embed-key", chat=None)
        with patch.object(ci, "MODEL_KEY_FILE", paths["model-api-key"]), patch.object(ci, "CHAT_KEY_FILE", paths["chat-model-api-key"]):
            self.assertEqual(ci.chat_model_key("stub"), ci.CHAT_KEY_PLACEHOLDER, "the chat key must not fall back to the embedding key")
            with self.assertRaisesRegex(c.BoundaryError, "^chat_model_key$"):
                ci.chat_model_key("cloud")
        paths = self.secrets(embedding=None, chat="chat-key")
        with patch.object(ci, "MODEL_KEY_FILE", paths["model-api-key"]), patch.object(ci, "CHAT_KEY_FILE", paths["chat-model-api-key"]):
            self.assertEqual(ci.model_key(), "", "the embedding key must not fall back to the chat key")

    def test_unreadable_chat_key_is_a_named_failure(self):
        paths = self.secrets(chat="x")
        os.chmod(paths["chat-model-api-key"], 0)
        if os.access(paths["chat-model-api-key"], os.R_OK):
            self.skipTest("running with permission to read mode-0 files")
        with patch.object(ci, "CHAT_KEY_FILE", paths["chat-model-api-key"]), self.assertRaisesRegex(c.BoundaryError, "^chat_model_key$"):
            ci.chat_model_key("cloud")

    def test_audit_hook_admits_the_chat_key_file_and_nothing_else_in_secrets(self):
        bootstrap.audit("open", ("/run/secrets/chat-model-api-key", "r", 0))
        bootstrap.audit("open", ("/run/secrets/model-api-key", "r", 0))
        for other in ("/run/secrets/other", "/run/secrets/chat-model-api-key.bak", "/run/secrets/../secrets/other",
                      "/run/secrets"):
            with self.subTest(path=other), self.assertRaisesRegex(c.SideEffectDenied, "^file_read_denied$"):
                bootstrap.audit("open", (other, "r", 0))
        # Writing the secret is denied outright.
        with self.assertRaisesRegex(c.SideEffectDenied, "^file_write_denied$"):
            bootstrap.audit("open", ("/run/secrets/chat-model-api-key", "w", 0))


class ChatResolverTests(unittest.TestCase):
    def setUp(self):
        self.req, _ = ci.read_index_request(encode(toc_request(profile="p", is_tools=True)))
        self.resolve = ci.chat_model_lookup(self.req)

    def test_the_resolved_config_is_what_the_bundle_constructor_reads(self):
        with patch.object(ci, "CHAT_KEY_FILE", "/nonexistent/chat-key"):
            config = self.resolve("tenant", "chat", REF)
        self.assertEqual(config, dict(llm_factory="OpenAI-API-Compatible", llm_name="gpt-x", model_type="chat",
                                      api_base="http://chat-stub:8080", max_tokens=16384, runtime_model_name="gpt-x",
                                      profile="p", is_tools=True, api_key=ci.CHAT_KEY_PLACEHOLDER))
        self.assertNotIn("id", config)
        self.assertNotIn("ref", config)
        self.assertNotIn("api_key_payload", config)

    def test_the_logical_type_may_be_the_enum(self):
        with patch.object(ci, "CHAT_KEY_FILE", "/nonexistent/chat-key"):
            self.assertEqual(self.resolve("tenant", SimpleNamespace(value="chat"), REF)["model_type"], "chat")

    def test_every_other_lookup_is_denied_by_name(self):
        cases = [(("other-tenant", "chat", REF), "tenant_scope"), (("tenant", "embedding", REF), "chat_model_type"),
                 (("tenant", "image2text", REF), "chat_model_type"), (("tenant", "chat", "other@default@Factory"), "chat_model_ref"),
                 (("tenant", "chat", "7"), "chat_model_ref")]
        for args, code in cases:
            with self.subTest(args=args), self.assertRaisesRegex(c.SideEffectDenied, f"^{code}$"):
                self.resolve(*args)

    def test_install_patches_task_handler_names_only_when_called(self):
        namespace = SimpleNamespace(resolve_model_config="original", LLMBundle="bundle")
        ci.install_chat_resolver(self.req, namespace)
        self.assertEqual(namespace.LLMBundle, "bundle")
        self.assertNotEqual(namespace.resolve_model_config, "original")
        with patch.object(ci, "CHAT_KEY_FILE", "/nonexistent/chat-key"):
            self.assertEqual(namespace.resolve_model_config("tenant", "chat", REF)["llm_name"], "gpt-x")
        with self.assertRaisesRegex(c.SideEffectDenied, "^chat_model_type$"):
            namespace.resolve_model_config("tenant", "embedding", "m@d@F")


def _vendored_is_error_answer():
    """The fork's own _is_llm_error_answer (rag/graphrag/utils.py), cut by ast from the manifest-verified vendor."""
    import ast
    source = (Path(HERE) / "vendor" / "rag" / "graphrag" / "utils.py").read_text(encoding="utf-8")
    node = next(n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef) and n.name == "_is_llm_error_answer")
    namespace = {}
    exec(compile(ast.Module(body=[node], type_ignores=[]), "rag/graphrag/utils.py", "exec"), namespace)
    return namespace["_is_llm_error_answer"]


IS_ERROR_ANSWER = _vendored_is_error_answer()


class FakeCacheGateway:
    """The gateway's cache route as the adapters see it: records every call and answers like Go."""

    def __init__(self):
        self.calls, self.store, self.fail = [], {}, None
        self.put_answer = {"stored": True}

    def llm_cache(self, method, parts):
        self.calls.append((method, parts))
        if self.fail is not None:
            raise self.fail
        key = b"".join(parts[:4])
        if method == "GET":
            value = self.store.get(key, b"").decode()
            return {"hit": value != "", "value": value}
        self.store[key] = parts[4]
        return self.put_answer


class CacheAdapterTests(unittest.TestCase):
    def setUp(self):
        self.gateway = FakeCacheGateway()
        self.cache = ci.LLMCacheAdapters(self.gateway, IS_ERROR_ANSWER)

    def test_get_miss_set_get_hit(self):
        conf = {"temperature": 0.0, "top_p": 0.9}
        self.assertIsNone(self.cache.get("gpt-x", "system", "user", conf))
        self.assertIsNone(self.cache.set("gpt-x", "system", "the answer", "user", conf))
        self.assertEqual(self.cache.get("gpt-x", "system", "user", conf), "the answer")
        self.assertEqual(self.cache.errors, 0)

    def test_the_inputs_not_a_key_cross_the_boundary(self):
        conf = {"top_p": 0.9, "temperature": 0.0}
        self.cache.get("gpt-x", "sys", "usr", conf)
        self.cache.set("gpt-x", "sys", "ans", "usr", conf)
        (_, get_parts), (_, set_parts) = self.gateway.calls
        # llm_name, system, user, str(gen_conf) in the fork's key order; set adds the value last.
        self.assertEqual(get_parts, [b"gpt-x", b"sys", b"usr", str(conf).encode()])
        self.assertEqual(set_parts, get_parts + [b"ans"])
        self.assertEqual(str(conf), "{'top_p': 0.9, 'temperature': 0.0}", "the dict-ordered repr is what Go hashes")

    def test_arguments_are_str_converted_like_the_fork(self):
        self.cache.get(7, ["a"], ("b",), None)
        self.assertEqual(self.gateway.calls[0][1], [b"7", b"['a']", b"('b',)", b"None"])

    def test_utf8_inputs_travel_as_utf8_bytes(self):
        self.cache.set("m", "你好 é 😀", "答案", "章节", {})
        self.assertEqual(self.gateway.calls[0][1], ["m".encode(), "你好 é 😀".encode(), "章节".encode(), b"{}", "答案".encode()])

    def test_empty_stored_value_is_a_miss(self):
        class EmptyHit(FakeCacheGateway):
            def llm_cache(self, method, parts):
                return {"hit": True, "value": ""}
        self.assertIsNone(ci.LLMCacheAdapters(EmptyHit(), IS_ERROR_ANSWER).get("m", "s", "u", {}))

    def test_lone_surrogates_raise_before_the_gateway_is_reached(self):
        bad = "x\ud800y"
        for position in range(4):
            args = ["m", "s", "u", {}]
            args[position] = bad
            with self.subTest(op="get", position=position), self.assertRaises(UnicodeEncodeError):
                self.cache.get(*args)
            name, system, user, conf = args
            with self.subTest(op="set", position=position), self.assertRaises(UnicodeEncodeError):
                self.cache.set(name, system, "answer", user, conf)
        with self.assertRaises(UnicodeEncodeError):
            self.cache.set("m", "s", bad, "u", {})
        self.assertEqual(self.gateway.calls, [])
        # A dict's repr escapes a surrogate to ASCII, so it is no encode error, in the fork either.
        self.cache.get("m", "s", "u", {"k": bad})
        self.assertEqual(self.gateway.calls[0][1][3], str({"k": bad}).encode())
        self.assertEqual(self.cache.errors, 0, "an encode error is the fork's, not a cache error")

    def test_a_value_that_is_not_text_fails_like_the_fork(self):
        with self.assertRaises(AttributeError):
            self.cache.set("m", "s", None, "u", {})
        self.assertEqual(self.gateway.calls, [])

    def test_transport_and_gateway_errors_are_swallowed_and_counted(self):
        errors = [ci.GatewayError(409), ci.GatewayError(500), ci.GatewayError(403), ConnectionError("refused"),
                  TimeoutError("slow"), ValueError("not json"), KeyError("hit")]
        for number, error in enumerate(errors, 1):
            self.gateway.fail = error
            with self.subTest(error=error):
                self.assertIsNone(self.cache.get("m", "s", "u", {}))
                self.assertIsNone(self.cache.set("m", "s", "v", "u", {}))
                self.assertEqual(self.cache.errors, 2 * number)

    def test_malformed_answers_are_errors_not_hits(self):
        for answer in ({"hit": True, "value": 5}, {"hit": True}, {}, [], None):
            class Bad(FakeCacheGateway):
                def llm_cache(self, method, parts, answer=answer):
                    return answer
            cache = ci.LLMCacheAdapters(Bad(), IS_ERROR_ANSWER)
            with self.subTest(answer=answer):
                self.assertIsNone(cache.get("m", "s", "u", {}))
                self.assertEqual(cache.errors, 1)

    def test_errors_are_logged_by_type_only(self):
        self.gateway.fail = ci.GatewayError(409)
        with self.assertLogs("ragflow.llm_cache", "WARNING") as logs:
            self.cache.get("secret-model", "secret system", "secret user", {})
        self.assertEqual(len(logs.output), 1)
        self.assertIn("GatewayError", logs.output[0])
        self.assertNotIn("secret", logs.output[0])

    def test_a_write_the_gateway_did_not_store_is_counted(self):
        # Go answers {"stored": true} for a write it made. Anything else is an answer that stayed uncached
        # and must show in cache_errors, not pass silently.
        for answer in ({"stored": False}, {}, {"stored": "true"}, {"stored": 1}, {"stored": None}, [], None, "stored"):
            self.gateway.put_answer = answer
            cache = ci.LLMCacheAdapters(self.gateway, IS_ERROR_ANSWER)
            with self.subTest(answer=answer):
                self.assertIsNone(cache.set("m", "s", "v", "u", {}))
                self.assertEqual(cache.errors, 1)
        self.gateway.put_answer = {"stored": True}
        cache = ci.LLMCacheAdapters(self.gateway, IS_ERROR_ANSWER)
        cache.set("m", "s", "v", "u", {})
        self.assertEqual(cache.errors, 0)

    def test_an_error_answer_is_neither_served_nor_written(self):
        # Fork F-T-3 (rag/graphrag/utils.py:201-232): a stored error answer is a miss, an error answer is never
        # written; the check is the vendored _is_llm_error_answer.
        self.gateway.store[b"msu{}"] = b"  **ERROR** quota exceeded"
        self.assertIsNone(self.cache.get("m", "s", "u", {}))
        self.assertEqual([method for method, _ in self.gateway.calls], ["GET"])
        self.assertIsNone(self.cache.set("m", "s", "**ERROR** x", "u", {}))
        self.assertEqual([method for method, _ in self.gateway.calls], ["GET"], "no PUT for an error answer")
        self.assertEqual(self.cache.errors, 0)
        self.cache.set("m", "s", "an answer about **ERROR** handling", "u", {})
        self.assertEqual(self.cache.get("m", "s", "u", {}), "an answer about **ERROR** handling")

    def test_set_returns_none_and_never_raises_for_the_gateway(self):
        self.gateway.fail = ci.GatewayError(409)
        self.assertIsNone(self.cache.set("m", "s", "v", "u", {}))

    def test_install_replaces_the_function_boundary_only_with_a_chat_model(self):
        utils = SimpleNamespace(get_llm_cache="orig-get", set_llm_cache="orig-set", REDIS_CONN="redis",
                                _is_llm_error_answer=IS_ERROR_ANSWER)
        req, _ = ci.read_index_request(encode(request()))
        self.assertIsNone(ci.install_chat_adapters(req, self.gateway, utils))
        self.assertEqual((utils.get_llm_cache, utils.set_llm_cache, utils.REDIS_CONN), ("orig-get", "orig-set", "redis"))
        req, _ = ci.read_index_request(encode(toc_request()))
        cache = ci.install_chat_adapters(req, self.gateway, utils)
        self.assertEqual(utils.get_llm_cache, cache.get)
        self.assertEqual(utils.set_llm_cache, cache.set)
        self.assertEqual(utils.REDIS_CONN, "redis", "REDIS_CONN is never touched")

    def test_result_reports_the_cache_error_count(self):
        req, _ = ci.read_index_request(encode(toc_request()))
        base = {"token_count": 5, "vector_size": 2048, "chunk_count": 1, "embedding_events": []}
        out = json.loads(ci.serialize_index_result(req, dict(base), []))
        self.assertEqual(out["cache_errors"], 0)
        out = json.loads(ci.serialize_index_result(req, dict(base, cache_errors=3), []))
        self.assertEqual(out["cache_errors"], 3)
        for bad in (-1, 1.5, "0", True, None):
            with self.subTest(bad=bad), self.assertRaisesRegex(c.BoundaryError, "^cache_errors$"):
                ci.serialize_index_result(req, dict(base, cache_errors=bad), [])
        plain, _ = ci.read_index_request(encode(request()))
        self.assertNotIn("cache_errors", json.loads(ci.serialize_index_result(plain, dict(base), [])))


class IndexFlowChatTests(unittest.TestCase):
    """index() with the stub fork: the chat adapters are installed for a request with a chat model
    (before the text insert, at the function boundary) and their error count reaches the result."""

    def run_toc(self, req, gateway_error=None, calls=1):
        utils = SimpleNamespace(get_llm_cache="orig-get", set_llm_cache="orig-set", REDIS_CONN="redis",
                                _is_llm_error_answer=IS_ERROR_ANSWER)
        seen = {}

        def hook(log):
            seen["installed"] = (utils.get_llm_cache, utils.set_llm_cache)
            for _ in range(calls):
                utils.get_llm_cache("gpt-x", "s", "u", {})

        def llm_cache(self, method, parts):
            raise gateway_error

        modules = {"rag.graphrag": SimpleNamespace(utils=utils), "rag.graphrag.utils": utils}
        with patch.dict(sys.modules, modules), patch.object(FakeGateway, "llm_cache", llm_cache, create=True):
            log, _, outcome, error, parsed = run_index(req, None, insert_hook=hook)
        return utils, seen, outcome, error, parsed

    def test_adapters_are_installed_before_the_insert_and_errors_reach_the_result(self):
        utils, seen, outcome, error, parsed = self.run_toc(toc_request(), ConnectionError("down"), calls=3)
        self.assertIsNone(error)
        self.assertEqual(outcome["cache_errors"], 3)
        self.assertNotEqual(seen["installed"], ("orig-get", "orig-set"))
        self.assertEqual(utils.REDIS_CONN, "redis")
        result = json.loads(ci.serialize_index_result(parsed, outcome, []))
        self.assertEqual(result["cache_errors"], 3)

    def test_no_errors_is_a_zero_count(self):
        utils, seen, outcome, error, parsed = self.run_toc(toc_request(), ConnectionError("down"), calls=0)
        self.assertIsNone(error)
        self.assertEqual(outcome["cache_errors"], 0)

    def test_a_request_without_a_chat_model_installs_nothing(self):
        utils, seen, outcome, error, parsed = self.run_toc(request(), ConnectionError("down"), calls=0)
        self.assertIsNone(error)
        self.assertEqual(seen["installed"], ("orig-get", "orig-set"))
        self.assertNotIn("cache_errors", outcome)


class RouteHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def respond(self):
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length)
        self.server.seen.append((self.command, self.path, dict(self.headers), body))
        status, payload = self.server.script(self.command, body)
        data = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_PUT = respond


class CacheTransportTests(unittest.TestCase):
    """The real Gateway.llm_cache over loopback HTTP: the framing, the verbs, and what a non-200 does."""

    def serve(self, script):
        server = HTTPServer(("127.0.0.1", 0), RouteHandler)
        server.seen, server.script = [], script
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(lambda: (server.shutdown(), server.server_close()))
        return server, ci.Gateway("http://127.0.0.1:%d" % server.server_address[1])

    def test_frame_layout(self):
        self.assertEqual(ci.cache_frame([b"ab", b"", "é".encode()]), b"\x00\x00\x00\x02ab" + b"\x00\x00\x00\x00" + b"\x00\x00\x00\x02\xc3\xa9")

    def test_get_and_put_send_the_framed_inputs_in_the_body(self):
        server, gateway = self.serve(lambda method, body: (200, {"hit": False, "value": ""} if method == "GET" else {"stored": True}))
        cache = ci.LLMCacheAdapters(gateway, IS_ERROR_ANSWER)
        self.assertIsNone(cache.get("m", "sys é", "usr", {"a": 1}))
        cache.set("m", "sys é", "answer", "usr", {"a": 1})
        (method1, path1, _, body1), (method2, path2, headers2, body2) = server.seen
        self.assertEqual((method1, path1, method2, path2), ("GET", "/llm_cache", "PUT", "/llm_cache"))
        self.assertNotIn("?", path1 + path2, "the inputs are never in the URL")
        self.assertEqual(body1, ci.cache_frame([b"m", "sys é".encode(), b"usr", b"{'a': 1}"]))
        self.assertEqual(body2, ci.cache_frame([b"m", "sys é".encode(), b"usr", b"{'a': 1}", b"answer"]))
        self.assertEqual(headers2.get("Content-Type"), "application/octet-stream")
        self.assertEqual(cache.errors, 0)

    def test_hit_is_returned(self):
        _, gateway = self.serve(lambda method, body: (200, {"hit": True, "value": "cached ✓"}))
        self.assertEqual(ci.LLMCacheAdapters(gateway, IS_ERROR_ANSWER).get("m", "s", "u", {}), "cached ✓")

    def test_non_200_answers_and_bad_bodies_are_counted_not_raised(self):
        for status, payload in ((409, b"stopping"), (500, b"boom"), (403, b"no"), (413, b"big"), (200, b"not json"), (204, b"")):
            _, gateway = self.serve(lambda method, body, status=status, payload=payload: (status, payload))
            cache = ci.LLMCacheAdapters(gateway, IS_ERROR_ANSWER)
            with self.subTest(status=status):
                self.assertIsNone(cache.get("m", "s", "u", {}))
                self.assertIsNone(cache.set("m", "s", "v", "u", {}))
                self.assertEqual(cache.errors, 2)

    def test_a_non_200_status_is_an_error_even_with_a_hit_shaped_body(self):
        _, gateway = self.serve(lambda method, body: (409, {"hit": True, "value": "stale"}))
        cache = ci.LLMCacheAdapters(gateway, IS_ERROR_ANSWER)
        self.assertIsNone(cache.get("m", "s", "u", {}))
        self.assertEqual(cache.errors, 1)

    def test_a_200_that_did_not_store_is_counted(self):
        _, gateway = self.serve(lambda method, body: (200, {"stored": False}))
        cache = ci.LLMCacheAdapters(gateway, IS_ERROR_ANSWER)
        cache.set("m", "s", "v", "u", {})
        self.assertEqual(cache.errors, 1)

    def test_connection_failure_is_counted(self):
        listener = HTTPServer(("127.0.0.1", 0), RouteHandler)
        port = listener.server_address[1]
        listener.server_close()
        cache = ci.LLMCacheAdapters(ci.Gateway("http://127.0.0.1:%d" % port), IS_ERROR_ANSWER)
        self.assertIsNone(cache.get("m", "s", "u", {}))
        self.assertEqual(cache.errors, 1)


@unittest.skipUnless(LAB_RUNTIME, "needs the vendored fork in the lab runtime")
class LabRuntimeChatTests(unittest.TestCase):
    def test_adapter_inputs_hash_to_the_vendored_keys_and_gen_json_uses_the_cache(self):
        script = """
import hashlib, xxhash
from rag.graphrag import utils
from rag.prompts import generator
chat_req = json.loads(ARGS[2])
req, _ = ci.read_index_request(json.dumps(chat_req).encode())
fixture = json.loads(open("/sidecar/testdata/llm_cache_keys.json", encoding="utf-8").read())

# 1. The vendored functions' own keys (through a recording REDIS_CONN) equal xxh64 over the
#    adapters' parts, which is what Go derives; and the fixture Go is pinned against is current.
recorded = []
class Redis:
    def get(self, k):
        recorded.append(k); return None
    def set(self, k, v, ttl):
        recorded.append(k)
utils.REDIS_CONN = Redis()
class Gw:
    def __init__(self):
        self.calls = []
    def llm_cache(self, method, parts):
        self.calls.append((method, parts)); return {"hit": False, "value": ""}
vendored = {}
for case in fixture:
    conf = case["gen_conf"]
    del recorded[:]
    utils.get_llm_cache(case["llm_name"], case["system"], case["user"], conf)
    vendored[case["name"]] = recorded[0]
    assert recorded[0] == case["key"], ("fixture is stale", case["name"], recorded[0], case["key"])
gw = Gw()
cache = ci.LLMCacheAdapters(gw, utils._is_llm_error_answer)
for case in fixture:
    cache.get(case["llm_name"], case["system"], case["user"], case["gen_conf"])
    method, parts = gw.calls[-1]
    assert xxhash.xxh64(b"".join(parts)).hexdigest() == vendored[case["name"]], case["name"]

# 2. gen_json imports both names at call time (generator.py:1460): the installed adapters serve it,
#    a repeat is a hit with no model call, and REDIS_CONN is untouched.
class Store:
    def __init__(self):
        self.values, self.calls = {}, []
    def llm_cache(self, method, parts):
        self.calls.append(method)
        key = b"".join(parts[:4])
        if method == "GET":
            value = self.values.get(key, "")
            return {"hit": bool(value), "value": value}
        self.values[key] = parts[4].decode(); return {"stored": True}
store = Store()
class Redis2:
    def __getattr__(self, name):
        raise AssertionError("REDIS_CONN used: " + name)
utils.REDIS_CONN = Redis2()
installed = ci.install_chat_adapters(req, store, utils)
assert utils.get_llm_cache == installed.get
class Model:
    llm_name = "gpt-x"
    max_length = 4096
    def __init__(self):
        self.calls = 0
    async def async_chat(self, system, history, gen_conf=None):
        self.calls += 1
        return '```json\\n{"answer": "caf\\u00e9"}\\n```'
model = Model()
conf = {"temperature": 0.0, "top_p": 0.9}
first = asyncio.run(generator.gen_json("sys", "usr", model, conf))
second = asyncio.run(generator.gen_json("sys", "usr", model, conf))
assert first == second == {"answer": "caf\\u00e9"}, (first, second)
assert model.calls == 1, model.calls
assert store.calls == ["GET", "PUT", "GET"], store.calls
assert installed.errors == 0
# A failing gateway degrades to the fork's Redis-down behaviour: no cache, no exception.
class Down:
    def llm_cache(self, method, parts):
        raise ConnectionError("down")
down = ci.LLMCacheAdapters(Down(), utils._is_llm_error_answer)
utils.get_llm_cache, utils.set_llm_cache = down.get, down.set
model.calls = 0
assert asyncio.run(generator.gen_json("sys", "usr", model, conf)) == {"answer": "caf\\u00e9"}
assert model.calls == 1 and down.errors == 2, (model.calls, down.errors)
"""
        process = subprocess.run([sys.executable, "-B", "-c", LAB_PREAMBLE_NO_REQUEST + script, HERE, json.dumps(toc_request())],
                                 capture_output=True, timeout=600)
        self.assertEqual(process.returncode, 0, process.stderr.decode()[-3000:])

    def test_the_chat_bundle_is_built_from_the_request_at_task_handlers_names(self):
        # finding 51: _build_toc resolves through resolve_model_config and builds LLMBundle in
        # task_handler's namespace; with the resolver answered from the request, the bundle's
        # llm_name (the cache key's model binding) is the request's bare name.
        script = """
import importlib
from api.db.services.tenant_llm_service import TenantLLMService
from common.constants import LLMType
task_handler = importlib.import_module("rag.svr.task_executor_refactor.task_handler")
req, _ = ci.read_index_request(json.dumps(json.loads(ARGS[2])).encode())
class Gw:
    def __getattr__(self, name):
        def call(*a, **k):
            raise AssertionError("unexpected gateway call " + name)
        return call
ci.install_adapters(req, Gw())
ci.install_chat_resolver(req, task_handler)
config = task_handler.resolve_model_config(req["task"]["tenant_id"], LLMType.CHAT, req["task"]["llm_id"])
bundle = task_handler.LLMBundle(req["task"]["tenant_id"], config, lang="English")
assert bundle.llm_name == "gpt-x", bundle.llm_name
assert bundle.max_length == 16384 and bundle.is_tools is False
assert "id" not in bundle.model_config and "api_key_payload" not in bundle.model_config
assert bundle.mdl.model_name == "gpt-x" if hasattr(bundle.mdl, "model_name") else True
# every other lookup through task_handler's namespace is denied
for args in (("tenant", LLMType.EMBEDDING, req["task"]["llm_id"]), ("other", LLMType.CHAT, req["task"]["llm_id"]),
             ("tenant", LLMType.CHAT, "other@default@F")):
    try:
        task_handler.resolve_model_config(*args); raise SystemExit("served " + repr(args))
    except c.SideEffectDenied:
        pass
"""
        process = subprocess.run([sys.executable, "-B", "-c", LAB_PREAMBLE_NO_REQUEST + script, HERE, json.dumps(toc_request())],
                                 capture_output=True, timeout=600)
        self.assertEqual(process.returncode, 0, process.stderr.decode()[-3000:])

    def test_chat_resolution_oracle_fixture_is_current(self):
        # The cases Go's resolver is pinned against are what the vendored resolver returns now.
        process = subprocess.run([sys.executable, "-B", str(Path(HERE) / "harness" / "gen_chat_resolution.py")],
                                 capture_output=True, timeout=600)
        self.assertEqual(process.returncode, 0, process.stderr.decode()[-3000:])
        self.assertEqual(json.loads(process.stdout), json.loads((Path(HERE) / "testdata" / "chat_resolution_cases.json").read_bytes()))

    def test_image2text_resolution_oracle_fixture_is_current(self):
        # The enrichment lane's cases (get_model_config_by_id(tenant, IMAGE2TEXT, id)), with P-PARSERS T2 U11's
        # joined-tenant cases, are what the vendored resolver returns now.
        process = subprocess.run([sys.executable, "-B", str(Path(HERE) / "harness" / "gen_chat_resolution.py"), "image2text"],
                                 capture_output=True, timeout=600)
        self.assertEqual(process.returncode, 0, process.stderr.decode()[-3000:])
        self.assertEqual(json.loads(process.stdout),
                         json.loads((Path(HERE) / "testdata" / "image2text_resolution_cases.json").read_bytes()))

    def test_image_default_resolution_oracle_fixture_is_current(self):
        # T1 design 4.3: the cases Go's ImageDefaultConfig is pinned against are what the vendored
        # get_tenant_default_model_by_type(tenant, VISION) returns now.
        process = subprocess.run([sys.executable, "-B", str(Path(HERE) / "harness" / "gen_chat_resolution.py"), "image_default"],
                                 capture_output=True, timeout=600)
        self.assertEqual(process.returncode, 0, process.stderr.decode()[-3000:])
        self.assertEqual(json.loads(process.stdout),
                         json.loads((Path(HERE) / "testdata" / "image_default_resolution_cases.json").read_bytes()))

    def test_without_a_chat_model_the_vendored_cache_functions_stay_and_cannot_reach_redis(self):
        script = """
from rag.graphrag import utils
original = (utils.get_llm_cache, utils.set_llm_cache)
req, _ = ci.read_index_request(json.dumps(json.loads(ARGS[2])).encode())
assert ci.install_chat_adapters(req, None, utils) is None
assert (utils.get_llm_cache, utils.set_llm_cache) == original
try:
    utils.get_llm_cache("m", "s", "u", {})
except BaseException as error:
    # The fork's Redis wrapper swallows Exception only; a SideEffectDenied would pass through.
    print(type(error).__name__)
else:
    print("returned")
"""
        process = subprocess.run([sys.executable, "-B", "-c", LAB_PREAMBLE_NO_REQUEST + script, HERE, json.dumps(request())],
                                 capture_output=True, timeout=600)
        self.assertEqual(process.returncode, 0, process.stderr.decode()[-3000:])
        # The vendored REDIS_CONN is never connected here (no host in the inert config; a socket would be
        # denied by the audit hook): the call either returns the fork's miss or is denied, never serves.
        self.assertIn(process.stdout.decode().strip().splitlines()[-1], ("returned", "SideEffectDenied"))


LAB_PREAMBLE_NO_REQUEST = """
import asyncio, json, sys
ARGS = list(sys.argv)  # the fork loader resets sys.argv
sys.path.insert(0, ARGS[1])
import canonical as c, canonical_bootstrap as b, canonical_index as ci
b.isolate("index")
modules = b.load_index_modules()
"""


if __name__ == "__main__":
    unittest.main()
