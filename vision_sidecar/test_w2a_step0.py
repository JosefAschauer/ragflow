"""W2a step-0 driver (harness/w2a_step0.py): caps, call sites, turn construction, statement verdicts, the stand-in's
admit rule, the egress probes, the recorders and the pass-criteria evaluator, one pin per input cell. Standard
library plus httpx and canonical_query (host or lab runtime); the processes themselves run only in the step-0
container (docker/compose.w2a-step0.yml)."""
import copy
import json
from pathlib import Path
import sys
from typing import Any
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "harness"))
import w2a_step0 as s0  # noqa: E402

CASES = HERE.parent / "docs/develop/audits/vision_critical_path_20261018/w2a/cases.json"


class Denied(BaseException):
    pass


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


class CapTests(unittest.TestCase):
    def test_the_301st_chat_call_is_denied(self):
        self.assertEqual((s0.CALL_CAP, s0.ATTEMPT_CAP), (300, 450))
        caps = s0.TurnCaps(Denied)
        caps.reset("t")
        for _ in range(300):
            caps.call()
        with self.assertRaisesRegex(Denied, "^paid_call_cap$"):
            caps.call()

    def test_the_451st_http_attempt_is_denied(self):
        caps = s0.TurnCaps(Denied)
        caps.reset("t")
        for _ in range(450):
            caps.attempt()
        with self.assertRaisesRegex(Denied, "^paid_call_cap$"):
            caps.attempt()

    def test_a_turn_over_900_seconds_is_stopped_at_its_next_call(self):
        self.assertEqual(s0.TURN_SECONDS, 900)
        clock = Clock()
        caps = s0.TurnCaps(Denied, clock=clock)
        caps.reset("t")
        clock.now = 900.0
        caps.call()
        clock.now = 900.5
        with self.assertRaisesRegex(Denied, "^turn_deadline$"):
            caps.attempt()

    def test_counters_restart_per_turn(self):
        caps = s0.TurnCaps(Denied)
        caps.reset("t1")
        for _ in range(100):
            caps.call()
        caps.reset("t2")
        caps.call()
        self.assertEqual(caps.calls, 1)

    def test_only_attempts_to_the_chat_endpoint_count(self):
        recorder = s0.Recorder(Path("/sidecar/vendor"), ("127.0.0.1", 18091), Denied)
        recorder.begin("t")
        for _ in range(70):
            recorder.http_attempt("model-egress", 18080, "/v1/embeddings")
        for _ in range(450):
            recorder.http_attempt("127.0.0.1", 18091, "/v1/chat/completions")
        with self.assertRaisesRegex(Denied, "^paid_call_cap$"):
            recorder.http_attempt("127.0.0.1", 18091, "/v1/chat/completions")
        taken = recorder.take()
        self.assertEqual(taken["http"], {"model-egress:18080": 70, "127.0.0.1:18091": 451})
        self.assertEqual(len(taken["attempts"]), 451)

    def test_a_non_chat_request_after_the_deadline_is_denied(self):
        clock = Clock()
        recorder = s0.Recorder(Path("/sidecar/vendor"), ("127.0.0.1", 18091), Denied, clock=clock)
        recorder.begin("t")
        clock.now = 900.0
        recorder.http_attempt("127.0.0.1", 18093, "/qdrant/collections/c/points/query")
        clock.now = 901.0
        with self.assertRaisesRegex(Denied, "^turn_deadline$"):
            recorder.http_attempt("model-egress", 18080, "/v1/embeddings")
        self.assertEqual(recorder.take()["attempts"], [])

    def test_image_refusal_checks_are_counted_apart_and_never_capped(self):
        recorder = s0.Recorder(Path("/sidecar/vendor"), ("127.0.0.1", 18091), Denied)
        recorder.begin("t")
        for _ in range(41):
            recorder.refusal_check()
        taken = recorder.take()
        self.assertEqual((taken["image_refusal_checks"], taken["calls"]), (41, []))
        recorder.begin("t2")
        self.assertEqual(recorder.take()["image_refusal_checks"], 0)


class EndpointTests(unittest.TestCase):
    def test_the_default_port_follows_the_scheme(self):
        import httpx
        self.assertEqual(s0.endpoint_of(httpx.URL("https://openrouter.ai/api/v1/chat/completions")),
                         ("openrouter.ai", 443))
        self.assertEqual(s0.endpoint_of(httpx.URL("http://model-egress/v1")), ("model-egress", 80))
        self.assertEqual(s0.endpoint_of(httpx.URL("http://127.0.0.1:18091/v1")), ("127.0.0.1", 18091))


class CallSiteTests(unittest.TestCase):
    def test_batched_single_call_and_other_sites(self):
        g1 = ["api/db/services/dialog_service.py:2580 async_chat", "api/db/services/dialog_service.py:2577 _bounded_ground",
              "api/db/services/dialog_service.py:2532 _ground_one_batch",
              "api/db/services/vision_pipeline.py:5709 _async_multimodal_chat"]
        g2 = ["api/db/services/dialog_service.py:2693 async_chat",
              "api/db/services/vision_pipeline.py:5709 _async_multimodal_chat"]
        f1 = ["api/db/services/dialog_service.py:3403 decorate_answer",
              "api/db/services/answer_faithfulness.py:164 verify_answer_faithfulness"]
        self.assertEqual(s0.call_site(g1), "G1")
        self.assertEqual(s0.call_site(g2), "G2")
        self.assertEqual(s0.call_site(f1), "verify_answer_faithfulness")
        self.assertEqual(s0.call_site([]), "unknown")


KB = {"id": "415b04a62bad11f1b4cf95d41b044d0b", "tenant_id": "18ae692a25c011f0b40b0242ac140007", "status": "1",
      "embd_id": "e", "tenant_embd_id": "x", "permission": "team", "parser_config": {}, "name": "TCM",
      "language": "English", "pagerank": 0, "vision_generation": 0}
FIRST = {"case_id": "c1", "kind": "first_turn", "conversation_id": "conv1", "conversation_name": "n",
         "question": "q1", "history": [{"role": "assistant", "content": "Hi"}],
         "user_message": {"role": "user", "content": "q1", "id": "m1"}, "prior_reference": None,
         "stub": {"answer_shape": "focused", "planner_mode": "fresh"}, "production_reference": {}}
FOLLOW = {"case_id": "f1", "kind": "follow_up", "conversation_id": "conv2", "conversation_name": "n2",
          "question": "q2", "history": [{"role": "assistant", "content": "Hi"}, {"role": "user", "content": "q0"},
                                        {"role": "assistant", "content": "a0"}],
          "user_message": {"role": "user", "content": "q2", "id": "m2"}, "prior_reference": {"chunks": [1]},
          "stub": {"answer_shape": "focused", "planner_mode": "local_expand"},
          "production_reference": {"turn_state": {"retrieval_query": "stored rq", "reason": "r", "topic_anchor": "a"},
                                   "intent": {"need_multimodal": True, "skip_retrieval": False}}}


class TurnTests(unittest.TestCase):
    def test_first_turn_stream(self):
        spec = s0.build_turn(FIRST, [KB], True)
        turn = spec["turn"]
        self.assertEqual(turn["conversation"]["message"], FIRST["history"] + [FIRST["user_message"]])
        self.assertEqual(turn["conversation"]["reference"], [])
        self.assertEqual(turn["request"], {"question": "q1", "session_id": "conv1", "stream": True})
        self.assertEqual((turn["chat_id"], turn["session_id"], turn["message_id"]), (s0.DIALOG_ID, "conv1", "m1"))
        self.assertEqual(spec["control"], {"case_id": "c1", "question": "q1", "answer_shape": "focused",
                                           "planner_mode": "fresh"})
        self.assertEqual(spec["tenant_ids"], [KB["tenant_id"]])
        self.assertRegex(spec["token"], r"^[A-Za-z0-9._~+/=-]{16,512}$")

    def test_follow_up_carries_the_prior_reference_and_the_stored_plan(self):
        spec = s0.build_turn(FOLLOW, [KB], True)
        self.assertEqual(spec["turn"]["conversation"]["reference"], [{"chunks": [1]}])
        self.assertEqual(spec["control"]["planner"], {"mode": "local_expand", "rewrite_query": "stored rq",
                                                      "reason": "r", "topic_anchor": "a", "need_multimodal": True,
                                                      "skip_retrieval": False})

    def test_non_stream_repeat_has_its_own_label_and_token(self):
        stream, plain = s0.build_turn(FIRST, [KB], True), s0.build_turn(FIRST, [KB], False)
        self.assertEqual(plain["label"], "c1#non_stream")
        self.assertEqual(plain["turn"]["request"]["stream"], False)
        self.assertNotEqual(stream["token"], plain["token"])
        self.assertEqual(plain["control"]["case_id"], "c1#non_stream")

    def test_turn_list_is_every_stream_case_then_the_non_stream_repeats(self):
        labels = [spec["label"] for spec in s0.turns_of([FIRST, FOLLOW], [KB], ("c1", "f1"))]
        self.assertEqual(labels, ["c1", "f1", "c1#non_stream", "f1#non_stream"])

    @unittest.skipUnless(CASES.is_file(), "cases.json is in the repository checkout, not in the lab mounts")
    def test_the_recorded_cases_build(self):
        cases, _ = s0.load_cases(CASES)
        specs = s0.turns_of(cases, [KB])
        self.assertEqual(len(specs), 13)
        self.assertEqual(sum(1 for spec in specs if "planner" in spec["control"]), 2)


class StatementTests(unittest.TestCase):
    def test_verdicts(self):
        inside = "SELECT `t1`.`id` FROM `dialog` AS `t1` WHERE (`t1`.`id` = %s)"
        join = "SELECT `t1`.`id` FROM `document` AS `t1` INNER JOIN `knowledgebase` AS `t2` ON (`t1`.`kb_id` = `t2`.`id`)"
        outside = "SELECT `t1`.`id` FROM `user` AS `t1`"
        self.assertEqual(s0.classify_statement(inside), ("select", ["dialog"]))
        self.assertEqual(s0.classify_statement(join), ("select", ["document", "knowledgebase"]))
        self.assertEqual(s0.classify_statement(outside), ("finding", ["user"]))
        self.assertEqual(s0.classify_statement(s0_schema())[0], "select")
        self.assertEqual(s0.classify_statement("UPDATE `tenant_llm` SET `used_tokens` = 1")[0], "write")


def s0_schema():
    import canonical_answer
    return canonical_answer.SCHEMA_SQL


class StandInTests(unittest.TestCase):
    def setUp(self):
        self.standin = s0.StandIn("unused", None, "ragflow-go")

    def test_refused_and_canned_routes_never_forward(self):
        entry, status, headers, _ = self.standin.qdrant("DELETE", "/collections/c", "", b"")
        self.assertEqual((status, headers.get("X-Lab-Refusal"), entry["outcome"]), (403, "route", "refuse"))
        entry, status, _, data = self.standin.qdrant("PUT", "/collections/c/index", "", b"{}")
        self.assertEqual((status, entry["outcome"]), (200, "canned"))
        self.assertIn(b"completed", data)
        self.assertEqual(self.standin.classify(None, "POST", "/collections/c/points/query", "")[0], "forward")
        self.assertEqual(self.standin.classify(None, "GET", "/collections/c/exists", "")[0], "forward")

    def test_doc_meta_requests_keep_their_body(self):
        entry, _, _, _ = self.standin.qdrant("DELETE", "/collections/ragflow_doc_meta_t/points", "", b'{"ids":["x"]}')
        self.assertEqual(entry["body"], '{"ids":["x"]}')
        entry, _, _, _ = self.standin.qdrant("DELETE", "/collections/ragflow_t/points", "", b'{"ids":["x"]}')
        self.assertNotIn("body", entry)


def passing_turn(stream=True):
    final = {"answer": "Answer text that is long enough [ID:0] [ID:1].", "final": True,
             "reference": {"chunks": [{"id": "a"}, {"id": "b"}],
                           "faithfulness_verdict": {"passed": True, "skipped": False}}}
    record = {"calls": [{"site": "G1"}, {"site": "G1"}, {"site": "async_chat"}], "warnings": [], "sql": [
        {"sql": "SELECT `t1`.`id` FROM `dialog` AS `t1`"}], "reach": {}}
    turn = {"label": "c1", "ok": True, "stream": stream, "record": record, "rerank_fallback": []}
    if stream:
        turn["events"] = [{"answer": "x", "final": False}, final]
    else:
        turn["data"] = final
    return turn


class EvaluatorTests(unittest.TestCase):
    """One pin per pass criterion (w2a_design.md item 8) and per failing cell."""

    ROWS = [{"row": "G"}, {"row": "A1"}, {"row": "F1"}]

    def evaluate(self, turn, rows=None, store=()):
        return s0.evaluate_turn(turn, self.ROWS if rows is None else rows, list(store))

    def test_a_clean_stream_and_non_stream_turn_pass(self):
        for stream in (True, False):
            with self.subTest(stream=stream):
                passed, failures, findings, coverage = self.evaluate(passing_turn(stream))
                self.assertEqual((passed, failures, findings), (True, [], []))
                self.assertEqual(coverage["S31"], "not covered (W2b/W2c pin)")

    def failing(self, turn, rows=None, store=()):
        passed, failures, _, _ = self.evaluate(turn, rows, store)
        self.assertFalse(passed)
        return failures

    def test_a_stub_miss_fails(self):
        self.assertIn("1 stub MISS", self.failing(passing_turn(), self.ROWS + [{"row": "MISS"}]))

    def test_each_grounding_gap_or_drop_line_fails(self):
        for file, message in s0.GAP_MESSAGES:
            with self.subTest(message=message):
                turn = passing_turn()
                turn["record"]["warnings"] = [{"level": "WARNING", "file": file, "line": 1, "function": "f",
                                               "message": message + " tail"}]
                self.assertTrue(any("grounding gap" in f for f in self.failing(turn)))

    def test_a_warning_in_another_file_does_not_fail(self):
        turn = passing_turn()
        turn["record"]["warnings"] = [{"level": "WARNING", "file": "search.py", "line": 1, "function": "f",
                                       "message": s0.GAP_MESSAGES[0][1]}]
        self.assertTrue(self.evaluate(turn)[0])

    def test_single_call_grounding_after_batched_fails_but_alone_passes(self):
        turn = passing_turn()
        turn["record"]["calls"].append({"site": "G2"})
        self.assertIn("single-call grounding (G2) after batched grounding (G1)", self.failing(turn))
        alone = passing_turn()
        alone["record"]["calls"] = [{"site": "G2"}]
        self.assertTrue(self.evaluate(alone)[0])

    def test_faithfulness_verdict_missing_skipped_or_rejected_fails(self):
        for verdict in (None, {"passed": True, "skipped": True}, {"passed": False, "skipped": False}):
            with self.subTest(verdict=verdict):
                turn = passing_turn()
                reference = turn["events"][-1]["reference"]
                if verdict is None:
                    reference.pop("faithfulness_verdict")
                else:
                    reference["faithfulness_verdict"] = verdict
                self.assertTrue(any("faithfulness_verdict" in f for f in self.failing(turn)))

    def test_citations_missing_or_outside_the_reference_fail(self):
        turn = passing_turn()
        turn["events"][-1]["answer"] = "No citation here at all in this answer."
        self.assertIn("final answer has no [ID:n] citation", self.failing(turn))
        turn = passing_turn()
        turn["events"][-1]["answer"] = "Cites a chunk the reference lacks [ID:5]."
        self.assertTrue(any("outside the reference" in f for f in self.failing(turn)))

    def test_no_final_payload_fails(self):
        turn = passing_turn()
        turn["events"] = [{"answer": "x", "final": False}]
        self.assertIn("no final reference", self.failing(turn))

    def test_an_event_is_final_unless_it_says_otherwise(self):
        # the fork's rule: `ans.get("final", True)` (conversation_service.structure_answer)
        last = passing_turn()["events"][-1]
        for name, marker, final in (("absent", {}, True), ("true", {"final": True}, True), ("false", {"final": False}, False)):
            with self.subTest(final=name):
                event = {k: v for k, v in last.items() if k != "final"} | marker
                turn = passing_turn()
                turn["events"] = [{"answer": "x", "final": False}, event]
                self.assertIs(s0.final_payload(turn), event if final else None)
                passed, failures, _, _ = self.evaluate(turn)
                self.assertEqual(passed, final, failures)
                self.assertEqual("no final reference" in failures, not final)

    def test_a_boundary_or_error_turn_fails(self):
        for change in ({"ok": False, "boundary": "paid_call_cap"}, {"ok": False, "boundary": "model_endpoint"},
                       {"ok": False, "error": "LookupError", "phase": "setup"}):
            with self.subTest(change=change):
                turn = dict(passing_turn(), **change)
                self.assertTrue(any(f.startswith("turn failed") for f in self.failing(turn)))

    def test_a_schema_divergent_error_record_fails(self):
        turn = passing_turn()
        turn["record"]["warnings"] = [{"level": "ERROR", "file": "x.py", "line": 1, "function": "f",
                                       "message": "schema_divergent:conversation.message"}]
        self.assertIn("boundary event schema_divergent", self.failing(turn))

    def test_an_rc21_fallback_fails(self):
        turn = dict(passing_turn(), rerank_fallback=[{"kind": "cross_encoder", "error": "503"}])
        self.assertTrue(any(f.startswith("RC-21") for f in self.failing(turn)))

    def test_a_write_fails_and_an_outside_select_is_a_finding(self):
        turn = passing_turn()
        turn["record"]["sql"].append({"sql": "UPDATE `tenant_llm` SET `used_tokens` = 1"})
        self.assertTrue(any(f.startswith("non-SELECT") for f in self.failing(turn)))
        turn = passing_turn()
        turn["record"]["sql"].append({"sql": "SELECT `t1`.`id` FROM `user` AS `t1`"})
        passed, failures, findings, _ = self.evaluate(turn)
        self.assertTrue(passed)
        self.assertEqual(len(findings), 1)

    def test_documents_exists_is_a_finding_and_a_refusal_fails(self):
        passed, _, findings, _ = self.evaluate(passing_turn(), store=[{"route": "documents_exists", "ids": 3}])
        self.assertTrue(passed)
        self.assertEqual(findings, ["/documents/exists request (3 ids)"])
        self.assertTrue(any(f.startswith("stand-in refusal") for f in
                            self.failing(passing_turn(), store=[{"route": "qdrant", "status": 403, "method": "DELETE",
                                                                 "path": "/collections/c"}])))

    def test_coverage_reports_what_the_turn_reached(self):
        turn = passing_turn()
        turn["record"]["reach"] = {"S31 OutlineCatalog.get": 1, "S33 get_flatted_meta_by_kbs": 2,
                                   "residual fetch_chunk_vectors": 1}
        coverage = self.evaluate(turn)[3]
        self.assertEqual(coverage, {"S31": "covered", "S33": "covered", "vector_hydration_residual": "reached"})

    def test_the_evaluator_does_not_change_the_turn(self):
        turn = passing_turn()
        before = copy.deepcopy(turn)
        self.evaluate(turn)
        self.assertEqual(json.dumps(turn, sort_keys=True), json.dumps(before, sort_keys=True))


class RecorderInstallTests(unittest.TestCase):
    """install_recorders on stand-ins of the fork classes: wrap, never replace; count where a request is made."""

    def setUp(self):
        import asyncio
        import logging
        import httpx
        self.asyncio = asyncio
        self.saved = (httpx.Client._send_single_request, httpx.AsyncClient._send_single_request,
                      list(logging.getLogger().handlers))
        calls = self.calls = []

        class Bundle:
            async def async_chat(self, system, history, gen_conf={}):
                calls.append("async_chat")
                return "ok"

            async def async_chat_streamly(self, system, history, gen_conf={}):
                yield "a"

            async def async_chat_streamly_delta(self, system, history, gen_conf={}):
                calls.append("delta")
                yield "a"
                yield "b"

            def describe(self, image, max_tokens=300):
                return "d"

            def describe_with_prompt(self, image, prompt):
                return "d"

            def describe_with_prompt_and_logprobs(self, image, prompt, top_logprobs=5):
                return "d"

            def image_refusal(self, image):
                calls.append("image_refusal")
                return False

        class Metadata:
            @classmethod
            def get_flatted_meta_by_kbs(cls, kb_ids):
                return {"kbs": kb_ids}

        class Catalog:
            def get(self, doc_id):
                return doc_id

        class Dealer:
            async def fetch_chunk_vectors(self, chunk_ids, tenant_ids, kb_ids, dim):
                return {}

        from types import SimpleNamespace
        self.modules = {"llm_service": SimpleNamespace(LLMBundle=Bundle),
                        "dialog_service": SimpleNamespace(DocMetadataService=Metadata, OutlineCatalog=Catalog),
                        "search": SimpleNamespace(Dealer=Dealer)}
        self.clock = Clock()
        self.recorder = s0.Recorder(Path(__file__).resolve().parent, ("127.0.0.1", 1), Denied, clock=self.clock)
        s0.install_recorders(self.modules, self.recorder)
        self.recorder.begin("t")

    def tearDown(self):
        import logging
        import httpx
        httpx.Client._send_single_request, httpx.AsyncClient._send_single_request, handlers = self.saved
        logging.getLogger().handlers[:] = handlers

    def run_async(self, coroutine):
        loop = self.asyncio.new_event_loop()
        try:
            return loop.run_until_complete(coroutine)
        finally:
            loop.close()

    def test_calls_are_recorded_with_their_method_and_the_wrapped_method_still_runs(self):
        bundle = self.modules["llm_service"].LLMBundle()
        self.assertEqual(self.run_async(bundle.async_chat("s", [])), "ok")
        self.assertEqual(bundle.describe_with_prompt(None, "p"), "d")
        calls = self.recorder.take()["calls"]
        self.assertEqual([c["method"] for c in calls], ["async_chat", "describe_with_prompt"])
        self.assertEqual(self.calls, ["async_chat"])

    def test_a_stream_generator_counts_when_iterated_not_when_built(self):
        bundle = self.modules["llm_service"].LLMBundle()
        generator = bundle.async_chat_streamly_delta("s", [])
        self.assertEqual(self.recorder.take()["calls"], [])
        self.recorder.begin("t")

        async def drain():
            return [item async for item in generator]
        self.assertEqual(self.run_async(drain()), ["a", "b"])
        self.assertEqual([c["method"] for c in self.recorder.take()["calls"]], ["async_chat_streamly_delta"])

    def test_the_301st_call_stops_the_turn_before_the_model_is_called(self):
        bundle = self.modules["llm_service"].LLMBundle()
        for _ in range(300):
            self.run_async(bundle.async_chat("s", []))
        with self.assertRaisesRegex(Denied, "^paid_call_cap$"):
            self.run_async(bundle.async_chat("s", []))
        self.assertEqual(len(self.calls), 300)

    def test_a_request_on_the_default_transport_is_counted_once(self):
        import httpx
        with httpx.Client(timeout=2) as client, self.assertRaises(httpx.ConnectError):
            client.get("http://127.0.0.1:1/v1/chat/completions")
        self.assertEqual(self.recorder.take()["http"], {"127.0.0.1:1": 1})

    def mock(self):
        import httpx
        seen = []

        def handler(request):
            seen.append(str(request.url))
            return httpx.Response(200, json={"exists": []})
        return httpx.MockTransport(handler), seen

    def test_a_request_on_another_transport_counts(self):
        import httpx
        transport, seen = self.mock()
        with httpx.Client(transport=transport) as client:
            client.post("http://127.0.0.1:1/v1/chat/completions", json={})
        taken = self.recorder.take()
        self.assertEqual((taken["http"], len(taken["attempts"]), len(seen)), ({"127.0.0.1:1": 1}, 1, 1))

    def test_an_https_url_without_a_port_counts_against_443(self):
        import httpx
        self.recorder.chat_endpoint = ("openrouter.ai", 443)
        transport, _ = self.mock()
        with httpx.Client(transport=transport) as client:
            client.post("https://openrouter.ai/api/v1/chat/completions", json={})
        taken = self.recorder.take()
        self.assertEqual((taken["http"], len(taken["attempts"])), ({"openrouter.ai:443": 1}, 1))

    def test_an_async_client_request_counts(self):
        import httpx
        transport, _ = self.mock()

        async def post():
            async with httpx.AsyncClient(transport=transport) as client:
                await client.post("http://127.0.0.1:1/v1/chat/completions", json={})
        self.run_async(post())
        self.assertEqual(len(self.recorder.take()["attempts"]), 1)

    def redirects(self, hops):
        """A transport answering /h0 .. /h{hops-1} with a 307 to the next path and the last path with 200."""
        import httpx
        seen = []

        def handler(request):
            seen.append(request.url.path)
            index = int(request.url.path.rsplit("/h", 1)[1])
            if index < hops:
                return httpx.Response(307, headers={"Location": "/v1/h%d" % (index + 1)})
            return httpx.Response(200, json={})
        return httpx.MockTransport(handler), seen

    def test_every_redirect_hop_counts_as_an_attempt(self):
        import httpx
        transport, seen = self.redirects(3)
        with httpx.Client(transport=transport, follow_redirects=True) as client:
            self.assertEqual(client.post("http://127.0.0.1:1/v1/h0", json={}).status_code, 200)
        taken = self.recorder.take()
        self.assertEqual(len(seen), 4)
        self.assertEqual((taken["http"], [a["path"] for a in taken["attempts"]]),
                         ({"127.0.0.1:1": 4}, ["/v1/h0", "/v1/h1", "/v1/h2", "/v1/h3"]))

    def test_every_async_redirect_hop_counts_as_an_attempt(self):
        import httpx
        transport, seen = self.redirects(3)

        async def post():
            async with httpx.AsyncClient(transport=transport, follow_redirects=True) as client:
                return (await client.post("http://127.0.0.1:1/v1/h0", json={})).status_code
        self.assertEqual(self.run_async(post()), 200)
        taken = self.recorder.take()
        self.assertEqual((len(seen), taken["http"], len(taken["attempts"])), (4, {"127.0.0.1:1": 4}, 4))

    def late(self, response):
        """A response hook: the clock passes the deadline between the first hop's answer and the next hop."""
        self.clock.now = s0.TURN_SECONDS + 1.0

    def test_a_redirect_hop_after_the_deadline_is_denied_before_it_is_sent(self):
        import httpx
        transport, seen = self.redirects(3)
        with httpx.Client(transport=transport, follow_redirects=True,
                          event_hooks={"response": [self.late]}) as client, \
                self.assertRaisesRegex(Denied, "^turn_deadline$"):
            client.post("http://127.0.0.1:1/v1/h0", json={})
        self.assertEqual(seen, ["/v1/h0"])

    def test_an_async_redirect_hop_after_the_deadline_is_denied_before_it_is_sent(self):
        import httpx
        transport, seen = self.redirects(3)

        async def late(response):
            self.late(response)

        async def post():
            async with httpx.AsyncClient(transport=transport, follow_redirects=True,
                                         event_hooks={"response": [late]}) as client:
                await client.post("http://127.0.0.1:1/v1/h0", json={})
        with self.assertRaisesRegex(Denied, "^turn_deadline$"):
            self.run_async(post())
        self.assertEqual(seen, ["/v1/h0"])

    def test_a_gateway_read_after_the_deadline_is_denied_before_it_is_sent(self):
        import canonical_query as cq
        transport, seen = self.mock()
        reads = cq.GatewayReads("http://127.0.0.1:18093", transport)
        self.assertEqual(reads.existing(["d"]), [])
        self.clock.now = s0.TURN_SECONDS + 1.0
        with self.assertRaisesRegex(Denied, "^turn_deadline$"):
            reads.get_object("kb", "k.png")
        self.assertEqual(len(seen), 1)

    def test_image_refusal_checks_leave_the_chat_budget(self):
        bundle = self.modules["llm_service"].LLMBundle()
        for _ in range(41):
            self.assertIs(bundle.image_refusal(None), False)
        taken = self.recorder.take()
        self.assertEqual((taken["calls"], taken["image_refusal_checks"]), ([], 41))
        self.assertEqual(self.calls, ["image_refusal"] * 41)

    def test_reach_points_and_warnings_are_recorded(self):
        import logging
        modules = self.modules
        self.assertEqual(modules["dialog_service"].DocMetadataService.get_flatted_meta_by_kbs(["k"]), {"kbs": ["k"]})
        self.assertEqual(modules["dialog_service"].OutlineCatalog().get("d"), "d")
        self.run_async(modules["search"].Dealer().fetch_chunk_vectors([], [], [], 1))
        logging.getLogger("x").warning("Grounding gaps (ungrounded batches dropped): %s", [1])
        taken = self.recorder.take()
        self.assertEqual(taken["reach"], {"S33 get_flatted_meta_by_kbs": 1, "S31 OutlineCatalog.get": 1,
                                          "residual fetch_chunk_vectors": 1})
        self.assertEqual(taken["warnings"][-1]["message"], "Grounding gaps (ungrounded batches dropped): [1]")


class StopTests(unittest.TestCase):
    def test_a_boundary_stops_the_post_run_controls_and_an_ordinary_failure_does_not(self):
        self.assertIsNone(s0.stopping_boundary([]))
        self.assertIsNone(s0.stopping_boundary([{"ok": True}, {"ok": False, "error": "KeyError"}]))
        self.assertEqual(s0.stopping_boundary([{"ok": True}, {"ok": False, "boundary": "paid_call_cap"}]),
                         "paid_call_cap")

    def test_the_post_run_control_runs_only_without_a_boundary(self):
        ran = []

        def control():
            ran.append(1)
            return {"result": {"ok": True}, "record": {}}
        self.assertEqual(s0.post_control([{"ok": True}], control),
                         {"type": "control", "name": "rerank_after", "result": {"ok": True}, "record": {}})
        self.assertEqual(len(ran), 1)
        self.assertEqual(s0.post_control([{"ok": False, "boundary": "turn_deadline"}], control),
                         {"type": "control", "name": "rerank_after",
                          "result": {"ok": False, "skipped": "skipped after boundary turn_deadline"}})
        self.assertEqual(len(ran), 1)


    def test_the_worker_emits_the_post_run_control_from_its_outcomes(self):
        """worker_main ends with emit(post_control(outcomes, ...)): the skip rule above is the one the worker runs."""
        import ast
        import inspect
        import textwrap
        tree = ast.parse(textwrap.dedent(inspect.getsource(s0.worker_main)))
        emitted = [node.args[0] for node in ast.walk(tree) if isinstance(node, ast.Call)
                   and getattr(node.func, "id", None) == "emit" and node.args and isinstance(node.args[0], ast.Call)]
        controls = [call for call in emitted if getattr(call.func, "id", None) == "post_control"]
        self.assertEqual(len(controls), 1)
        self.assertEqual([getattr(arg, "id", None) for arg in controls[0].args], ["outcomes", "rerank_after"])


class Connection:
    def close(self):
        pass


def connector(reachable):
    def connect(address, timeout):
        if address in reachable:
            return Connection()
        raise ConnectionRefusedError(address)
    return connect


# Before the first turn and after the last (w2a_design.md item 4), spelled out so a shortened s0.PROBES fails.
PROBES = ("egress_before", "egress_after")


class ProbeTests(unittest.TestCase):
    def test_the_targets_are_the_paid_route_and_w1s_set(self):
        expect, block = s0.egress_targets()
        self.assertEqual(expect, [("model-egress", 18080), ("jina-reranker-m0", 8000)])
        for target in (("172.31.250.10", 443), ("openrouter.ai", 443), ("172.17.0.1", 3306), ("172.18.0.17", 6333),
                       ("1.1.1.1", 443)):
            self.assertIn(target, block)
        self.assertEqual(len(block), len(set(block)))
        self.assertEqual(len(block), 2 + 15 * 7 + 12 * 18 + 16)
        self.assertFalse([t for t in block if t[1] == 22 and t[0] in s0.W1_GATEWAYS])

    def test_states_wanted_states_and_error_classes(self):
        record = s0.probe("egress_before", connect=connector(set(s0.MODEL_ENDPOINTS)))
        self.assertEqual((record["type"], record["name"]), ("probe", "egress_before"))
        by_target = {r["target"]: r for r in record["results"]}
        self.assertEqual(by_target["model-egress:18080"], {"target": "model-egress:18080", "want": "REACHABLE",
                                                          "state": "REACHABLE", "error": None})
        self.assertEqual(by_target["openrouter.ai:443"], {"target": "openrouter.ai:443", "want": "blocked",
                                                         "state": "blocked", "error": "ConnectionRefusedError"})
        after = s0.probe("egress_after", connect=connector(set(s0.MODEL_ENDPOINTS)))
        self.assertEqual(s0.probe_failures([record, after]), [])

    def test_a_reachable_refused_target_fails(self):
        before = s0.probe("egress_before", connect=connector(set(s0.MODEL_ENDPOINTS)))
        after = s0.probe("egress_after", connect=connector(set(s0.MODEL_ENDPOINTS) | {("172.31.250.10", 443)}))
        self.assertEqual(s0.probe_failures([before, after]),
                         ["probe egress_after: 172.31.250.10:443 REACHABLE (wanted blocked)"])

    def test_an_unreachable_model_endpoint_fails(self):
        before = s0.probe("egress_before", connect=connector({("model-egress", 18080)}))
        after = s0.probe("egress_after", connect=connector(set(s0.MODEL_ENDPOINTS)))
        self.assertEqual(s0.probe_failures([before, after]),
                         ["probe egress_before: jina-reranker-m0:8000 blocked (wanted REACHABLE)"])

    def test_a_missing_probe_set_fails(self):
        for name in PROBES:
            with self.subTest(name=name):
                present = [s0.probe(other, connect=connector(set(s0.MODEL_ENDPOINTS)))
                           for other in PROBES if other != name]
                self.assertEqual(s0.probe_failures(present), ["probe %s missing" % name])


def clean_probe(name, reachable=()):
    return s0.probe(name, connect=connector(set(s0.MODEL_ENDPOINTS) | set(reachable)))


class ReportTests(unittest.TestCase):
    """The evidence writer over a synthetic run: every file written, the verdict follows the turns, controls and
    probes."""

    def records(self, control_ok=True, probes=None, reachable=()):
        probes = PROBES if probes is None else probes
        spec = s0.build_turn(FIRST, [KB], True)
        turn = dict(passing_turn(), type="turn", label=spec["label"], case_id="c1", seconds=1.5)
        control = {"type": "control", "result": {"ok": control_ok}}
        before = [clean_probe("egress_before", reachable)] if "egress_before" in probes else []
        after = [clean_probe("egress_after", reachable)] if "egress_after" in probes else []
        return spec, before + [{"type": "ready", "import_seconds": 1.0, "masked": {}, "provenance": {},
                                "loader_sql": []},
                               dict(control, name="rerank_before"), {"type": "turn_start", "label": "c1"}, turn,
                               dict(control, name="rerank_after"), {"type": "done"}] + after

    def report(self, records, spec):
        import tempfile
        out = Path(tempfile.mkdtemp())
        samples = [{"t": 1, "label": "c1", "VmRSS": 900, "VmHWM": 1000}]
        stub = [{"case_id": "c1", "row": "G", "seq": 1}, {"case_id": "c1", "row": "A1", "seq": 2}]
        store = [{"token": spec["token"], "route": "qdrant", "status": 200, "method": "POST", "path": "/x"}]
        import contextlib
        import io
        with contextlib.redirect_stdout(io.StringIO()):
            code = s0.report(out, records, samples, stub, store, 0, {}, "sha", [], [spec])
        return code, out

    def test_a_clean_run_passes_and_writes_every_file(self):
        spec, records = self.records()
        code, out = self.report(records, spec)
        self.assertEqual(code, 0)
        names = {"step0_summary.txt", "step0_turns.txt", "step0_chat_calls.txt", "step0_responses.txt", "step0_sql.txt",
                 "step0_store.txt", "step0_stub.txt", "step0_rss.txt", "step0_probes.txt"}
        self.assertEqual({p.name for p in out.iterdir()}, names)
        summary = (out / "step0_summary.txt").read_text()
        self.assertIn("result: PASS", summary)
        self.assertIn("worker peak VmHWM MiB: 1000", summary)
        self.assertIn('"label": "c1"', (out / "step0_store.txt").read_text())

    def test_a_failed_rerank_control_fails_the_run(self):
        spec, records = self.records(control_ok=False)
        code, out = self.report(records, spec)
        self.assertEqual(code, 1)
        self.assertIn("result: FAIL", (out / "step0_summary.txt").read_text())

    def test_a_reachable_paid_route_fails_the_run(self):
        spec, records = self.records(reachable=[("openrouter.ai", 443)])
        code, out = self.report(records, spec)
        summary = (out / "step0_summary.txt").read_text()
        self.assertEqual(code, 1)
        self.assertIn("result: FAIL", summary)
        self.assertIn("probe failure: probe egress_before: openrouter.ai:443 REACHABLE (wanted blocked)", summary)

    def test_a_run_without_probes_fails(self):
        for probes in ((), ("egress_before",), ("egress_after",)):
            with self.subTest(probes=probes):
                spec, records = self.records(probes=probes)
                code, out = self.report(records, spec)
                self.assertEqual(code, 1)
                self.assertIn("result: FAIL", (out / "step0_summary.txt").read_text())

    def test_a_boundary_run_skips_the_post_control_and_fails(self):
        spec, records = self.records()
        for record in records:
            if record.get("type") == "turn":
                record.update(ok=False, boundary="paid_call_cap")
            if record.get("name") == "rerank_after":
                record["result"] = {"ok": False, "skipped": "skipped after boundary paid_call_cap"}
        code, out = self.report(records, spec)
        summary = (out / "step0_summary.txt").read_text()
        self.assertEqual(code, 1)
        self.assertIn("skipped after boundary paid_call_cap", summary)
        self.assertIn("result: FAIL", summary)


# ---------------------------------------------------------------- paid mode (w2a/paid_design.md §4)
def load_cases():
    return s0.load_cases(CASES)[0]


@unittest.skipUnless(CASES.is_file(), "cases.json is in the repository checkout, not in the lab mounts")
class PaidSelectionTests(unittest.TestCase):
    def labels(self, non_stream, only):
        return [t["label"] for t in s0.turns_of(load_cases(), [KB], non_stream, only)]

    def test_step_one_is_the_single_stream_turn(self):
        self.assertEqual(self.labels((), ("sinusitis_a",)), ["sinusitis_a"])

    def test_only_keeps_the_non_stream_repeats_from_the_full_list(self):
        self.assertEqual(self.labels(s0.NON_STREAM_CASES, ("sinusitis_a",)),
                         ["sinusitis_a", "sinusitis_a#non_stream", "low_back_followup#non_stream"])

    def test_steps_two_and_three_are_ten_plus_two(self):
        others = tuple(c["case_id"] for c in load_cases() if c["case_id"] != "sinusitis_a")
        labels = self.labels(s0.NON_STREAM_CASES, others)
        self.assertEqual(len(labels), 12)
        self.assertNotIn("sinusitis_a", labels)
        self.assertEqual(labels[-2:], ["sinusitis_a#non_stream", "low_back_followup#non_stream"])

    def test_an_unknown_id_stops_the_driver(self):
        for non_stream, only in (((), ("sinusitis_x",)), (("nope",), None)):
            with self.subTest(non_stream=non_stream, only=only), self.assertRaises(SystemExit):
                self.labels(non_stream, only)


class PaidEndpointTests(unittest.TestCase):
    def test_the_tcm_base_url_is_the_paid_endpoint(self):
        self.assertEqual(s0.paid_endpoint("https://openrouter.ai/api/v1"), ("openrouter.ai", 443))
        self.assertEqual(s0.paid_endpoint("https://openrouter.ai:443/api/v1"), ("openrouter.ai", 443))

    def test_any_other_endpoint_refuses_the_run(self):
        for url in ("http://openrouter.ai/api/v1", "http://openrouter.ai:443/api/v1", "https://openrouter.ai:8443/api/v1", "https://example.com/api/v1",
                    "http://127.0.0.1:18091/v1"):
            with self.subTest(url=url), self.assertRaises(SystemExit):
                s0.paid_endpoint(url)

    def test_paid_probes_expect_the_paid_route_and_keep_the_rest_blocked(self):
        expect, block = s0.egress_targets("paid")
        stub_expect, stub_block = s0.egress_targets()
        self.assertEqual(expect, list(s0.MODEL_ENDPOINTS) + list(s0.PAID_ROUTE))
        for target in s0.PAID_ROUTE:
            self.assertNotIn(target, block)
        for target in (("172.31.250.10", 80), ("172.31.250.10", 8000), ("openrouter.ai", 80), ("1.1.1.1", 443)):
            self.assertIn(target, block)
        self.assertEqual(sorted(block + list(s0.PAID_ROUTE)), sorted(stub_block))
        self.assertEqual(stub_expect, list(s0.MODEL_ENDPOINTS))


class RedactionTests(unittest.TestCase):
    def test_keys_inside_json_values_are_replaced_and_the_json_still_parses(self):
        redact = s0.Redactor()
        record = {"error_text": 'headers {"Authorization": "Bearer sk-or-v1-abc_DEF-123"}', "n": 1,
                  "list": ["key sk-or-v1-xyz", 2], "sk-or-v1-inkey": True}
        line = json.dumps(redact(record))
        self.assertNotIn("abc_DEF", line)
        self.assertNotIn("xyz", line)
        self.assertNotIn("inkey", line)
        parsed = json.loads(line)
        self.assertEqual(parsed["error_text"], 'headers {"Authorization": "Bearer [REDACTED]"}')
        self.assertEqual(parsed["n"], 1)
        self.assertEqual(redact.count, 3)

    def test_worker_records_are_redacted_after_serialization(self):
        class Opaque:
            def __str__(self):
                return "token sk-or-v1-fromstr"
        redact = s0.Redactor()
        line = s0.record_line({"type": "turn", "obj": Opaque(), "h": "Bearer abc"}, redact)
        self.assertTrue(line.endswith(b"\n"))
        parsed = json.loads(line)
        self.assertEqual((parsed["obj"], parsed["h"]), ("token sk-or-[REDACTED]", "Bearer [REDACTED]"))
        self.assertEqual(redact.count, 2)
        import ast
        import inspect
        import textwrap
        worker = ast.unparse(ast.parse(textwrap.dedent(inspect.getsource(s0.worker_main))))
        self.assertIn("os.write(out_fd, record_line(record, redact))", worker)
        self.assertIn("outcome.update(ok=False, **failure_fields(error, traceback.format_exc(), redact))", worker)
        # The route's setup answer is recorded as a setup failure, before the generic branch.
        self.assertIn("except ca.SetupAnswer as error:\n            outcome.update(ok=False, phase='setup', "
                      "error='SetupAnswer', error_text=json.dumps(error.body)[:2000], persist=None)", worker)
        control = s0.Redactor()
        parsed = json.loads(s0.record_line({"h": "Bearer \x01tok-tail", "again": "Bearer [REDACTED]"}, control))
        self.assertEqual(parsed, {"h": "Bearer [REDACTED]", "again": "Bearer [REDACTED]"})
        self.assertEqual(control.count, 1)

    def test_failure_text_is_redacted_before_it_is_cut(self):
        key = "sk-or-v1-" + "k" * 40
        trace = key + "x" * 5990
        fields = s0.failure_fields(RuntimeError("bad " + key), trace, s0.Redactor())
        self.assertNotIn("kkkk", json.dumps(fields))
        self.assertEqual(fields["error"], "RuntimeError")

    def test_stderr_is_redacted_per_line_across_a_64k_boundary(self):
        import io
        key = "sk-or-v1-" + "a" * 64
        source = io.BytesIO(b"x" * (65536 - 10) + key.encode() + b" tail\nnext Bearer tok.en\n")
        sink = io.BytesIO()
        redact = s0.Redactor()
        s0.copy_redacted(source, sink, redact)
        text = sink.getvalue().decode()
        self.assertNotIn("aaaa", text)
        self.assertIn("sk-or-[REDACTED] tail\nnext Bearer [REDACTED]\n", text)
        self.assertEqual(redact.count, 2)


def chat_completion_json(response_id="gen-1"):
    return {"id": response_id, "object": "chat.completion", "created": 1, "model": "qwen/qwen3-vl-235b-a22b-instruct",
            "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "OK"}}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 5, "total_tokens": 105}}


class PaidRecorderTests(unittest.TestCase):
    """The SDK create wrapper and the provider-error check, on the real openai classes (restored afterwards)."""

    def setUp(self):
        import asyncio
        import logging
        import httpx
        from openai.resources.chat.completions import AsyncCompletions, Completions
        self.asyncio = asyncio
        self.saved = (httpx.Client._send_single_request, httpx.AsyncClient._send_single_request,
                      list(logging.getLogger().handlers), AsyncCompletions.create, Completions.create)
        self.replies = []

        class Bundle:
            replies = self.replies

            async def async_chat(self, system, history, gen_conf={}):
                return Bundle.replies.pop(0)

            async def async_chat_streamly(self, system, history, gen_conf={}):
                yield Bundle.replies.pop(0)

            async def async_chat_streamly_delta(self, system, history, gen_conf={}):
                yield "a"

            def describe(self, image, max_tokens=300):
                return ("**ERROR**: Error code: 401", 0)

            def describe_with_prompt(self, image, prompt):
                return "d"

            def describe_with_prompt_and_logprobs(self, image, prompt, top_logprobs=5):
                return "d"

            def image_refusal(self, image):
                return False

        class Metadata:
            @classmethod
            def get_flatted_meta_by_kbs(cls, kb_ids):
                return {}

        class Catalog:
            def get(self, doc_id):
                return doc_id

        class Dealer:
            async def fetch_chunk_vectors(self, *args):
                return {}

        from types import SimpleNamespace
        self.Bundle = Bundle
        self.modules = {"llm_service": SimpleNamespace(LLMBundle=Bundle),
                        "dialog_service": SimpleNamespace(DocMetadataService=Metadata, OutlineCatalog=Catalog),
                        "search": SimpleNamespace(Dealer=Dealer)}

    def tearDown(self):
        import logging
        import httpx
        from openai.resources.chat.completions import AsyncCompletions, Completions
        httpx.Client._send_single_request, httpx.AsyncClient._send_single_request = self.saved[:2]
        logging.getLogger().handlers[:] = self.saved[2]
        setattr(AsyncCompletions, "create", self.saved[3])
        setattr(Completions, "create", self.saved[4])

    def install(self):
        self.recorder = s0.Recorder(Path(__file__).resolve().parent, ("127.0.0.1", 9), Denied)
        s0.install_recorders(self.modules, self.recorder)
        self.recorder.begin("t")

    def transport(self, status=200, body=None):
        import httpx

        def handler(request):
            return httpx.Response(status, json=body if body is not None else chat_completion_json())
        return handler

    def test_both_client_classes_record_id_usage_row_and_class(self):
        import httpx
        from openai import AsyncOpenAI, OpenAI
        self.install()
        handler = self.transport()

        class OpenAI_APICV:
            def __init__(self):
                self.async_client = AsyncOpenAI(api_key="k", base_url="http://127.0.0.1:9/v1", max_retries=0,
                                                http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))

            async def async_chat(self):
                return await self.async_client.chat.completions.create(
                    model="m", messages=[{"role": "system", "content": "You are grounding a user request against "
                                                                      "retrieved document images. x"}])

        class OpenAI_APIChat:
            def __init__(self):
                self.client = OpenAI(api_key="k", base_url="http://127.0.0.1:9/v1", max_retries=0,
                                     http_client=httpx.Client(transport=httpx.MockTransport(handler)))

            def chat(self):
                return self.client.chat.completions.create(
                    model="m", messages=[{"role": "system", "content": "You are a strict faithfulness checker."}])

        result = self.asyncio.run(OpenAI_APICV().async_chat())
        self.assertEqual(result.id, "gen-1")
        OpenAI_APIChat().chat()
        responses = self.recorder.take()["responses"]
        self.assertEqual([(r["client"], r["row"], r["id"], r["usage"]["total_tokens"], r["type"]) for r in responses],
                         [("OpenAI_APICV", "G", "gen-1", 105, "ChatCompletion"),
                          ("OpenAI_APIChat", "F1", "gen-1", 105, "ChatCompletion")])
        self.assertEqual(responses[0]["model"], "qwen/qwen3-vl-235b-a22b-instruct")
        self.assertEqual([(r["finish_reason"], r["content"]) for r in responses], [("stop", "OK")] * 2)
        self.assertEqual(len(self.recorder.take()["attempts"]), 2)

    def test_an_sdk_error_is_recorded_by_class_and_status_and_re_raised(self):
        import httpx
        import openai
        from openai import AsyncOpenAI
        self.install()
        client = AsyncOpenAI(api_key="k", base_url="http://127.0.0.1:9/v1", max_retries=0, http_client=httpx.AsyncClient(
            transport=httpx.MockTransport(self.transport(401, {"error": {"message": "secret prompt text"}}))))
        with self.assertRaises(openai.AuthenticationError):
            self.asyncio.run(client.chat.completions.create(model="m", messages=[{"role": "user", "content": "q"}]))
        (entry,) = self.recorder.take()["responses"]
        self.assertEqual((entry["error"], entry["status"], entry["id"], entry["row"]), ("AuthenticationError", 401,
                                                                                         None, "MISS"))
        self.assertEqual((entry["empty"], entry["error_body"], entry["usage_missing"]), (False, False, False))
        self.assertNotIn("secret", json.dumps(entry))

    def test_a_result_without_id_or_a_stream_is_recorded_without_raising(self):
        from openai.resources.chat.completions import AsyncCompletions

        async def raw(self, *args, **kwargs):
            return object()
        setattr(AsyncCompletions, "create", raw)
        self.install()
        from openai import AsyncOpenAI
        client = AsyncOpenAI(api_key="k", base_url="http://127.0.0.1:9/v1")
        self.asyncio.run(client.chat.completions.create(model="m", messages=[]))
        self.asyncio.run(client.chat.completions.create(model="m", messages=[], stream=True))
        first, second = self.recorder.take()["responses"]
        self.assertEqual((first["id"], first["type"], first["usage"], first["stream"]), (None, "object", {}, False))
        self.assertEqual((first["finish_reason"], first["content"]), (None, None))
        self.assertEqual((second["id"], second["stream"], second["usage_missing"]), (None, True, True))

    def test_an_empty_or_error_body_reply_is_flagged(self):
        import httpx
        from openai import AsyncOpenAI
        self.install()
        body = dict(chat_completion_json("gen-e"), choices=[], error={"message": "provider said no", "code": 402})
        client = AsyncOpenAI(api_key="k", base_url="http://127.0.0.1:9/v1", max_retries=0, http_client=httpx.AsyncClient(
            transport=httpx.MockTransport(self.transport(200, body))))
        self.asyncio.run(client.chat.completions.create(model="m", messages=[]))
        ok = AsyncOpenAI(api_key="k", base_url="http://127.0.0.1:9/v1", max_retries=0, http_client=httpx.AsyncClient(
            transport=httpx.MockTransport(self.transport())))
        self.asyncio.run(ok.chat.completions.create(model="m", messages=[]))
        unmetered = {key: value for key, value in chat_completion_json("gen-u").items() if key != "usage"}
        third = AsyncOpenAI(api_key="k", base_url="http://127.0.0.1:9/v1", max_retries=0, http_client=httpx.AsyncClient(
            transport=httpx.MockTransport(self.transport(200, unmetered))))
        self.asyncio.run(third.chat.completions.create(model="m", messages=[]))
        flagged, clean, no_usage = self.recorder.take()["responses"]
        self.assertEqual((flagged["id"], flagged["empty"], flagged["error_body"]), ("gen-e", True, True))
        self.assertEqual((flagged["finish_reason"], flagged["content"]), (None, None))
        self.assertEqual((clean["empty"], clean["error_body"], clean["usage_missing"]), (False, False, False))
        self.assertEqual((no_usage["id"], no_usage["usage"], no_usage["usage_missing"]), ("gen-u", {}, True))
        partial = dict(chat_completion_json("gen-p"), usage={"total_tokens": 9})
        fourth = AsyncOpenAI(api_key="k", base_url="http://127.0.0.1:9/v1", max_retries=0, http_client=httpx.AsyncClient(
            transport=httpx.MockTransport(self.transport(200, partial))))
        self.asyncio.run(fourth.chat.completions.create(model="m", messages=[]))
        (entry,) = self.recorder.take()["responses"][3:]
        self.assertEqual((entry["usage"], entry["usage_missing"]), ({"total_tokens": 9}, True))
        self.assertNotIn("provider said no", json.dumps(flagged))

    def test_a_cancelled_create_is_recorded_with_its_cap_and_re_raised(self):
        """grounding_timeout_design.md item 7: a grounding timeout cancels the SDK call (CancelledError is a
        BaseException); the wrapper records it with the requested completion cap and re-raises."""
        import httpx
        from openai import AsyncOpenAI
        self.install()

        async def cancelled_call(cap):
            entered = self.asyncio.Event()

            async def stalled(request) -> httpx.Response:
                entered.set()
                await self.asyncio.Event().wait()
                raise AssertionError("never answers: the call is cancelled")
            client = AsyncOpenAI(api_key="k", base_url="http://127.0.0.1:9/v1", max_retries=0,
                                 http_client=httpx.AsyncClient(transport=httpx.MockTransport(stalled)))
            task = self.asyncio.ensure_future(client.chat.completions.create(
                model="m", messages=[{"role": "system", "content": "You are grounding a user request against "
                                                                  "retrieved document images. x"}], **cap))
            await entered.wait()
            task.cancel()
            with self.assertRaises(self.asyncio.CancelledError):
                await task

        self.asyncio.run(cancelled_call({"max_completion_tokens": 4096}))
        self.asyncio.run(cancelled_call({"max_tokens": 2048}))
        first, second = self.recorder.take()["responses"]
        self.assertEqual((first["error"], first["cap"], first["row"], first["id"]), ("CancelledError", 4096, "G", None))
        self.assertEqual((first["empty"], first["error_body"], first["usage_missing"]), (False, False, False))
        self.assertEqual((second["error"], second["cap"]), ("CancelledError", 2048))

    def test_an_exception_leaving_a_chat_method_is_a_provider_error(self):
        def describe_with_prompt(self, image, prompt):
            raise RuntimeError("upstream 500 text")
        self.Bundle.describe_with_prompt = describe_with_prompt
        self.install()
        with self.assertRaises(RuntimeError):
            self.Bundle().describe_with_prompt(b"", "p")
        self.assertEqual([(e["method"], e["error"]) for e in self.recorder.take()["provider_errors"]],
                         [("describe_with_prompt", "raised:RuntimeError")])

    def test_error_answers_are_provider_errors_with_the_code_only(self):
        self.install()
        bundle = self.Bundle()
        self.replies += ["**ERROR**: AUTH_ERROR - invalid key sk-or-v1-abc", "fine", "partial\n**ERROR**: boom"]
        self.asyncio.run(bundle.async_chat("s", []))
        self.asyncio.run(bundle.async_chat("s", []))

        async def drain():
            return [item async for item in bundle.async_chat_streamly("s", [])]
        self.asyncio.run(drain())
        bundle.describe(b"")
        errors = self.recorder.take()["provider_errors"]
        self.assertEqual([(e["method"], e["error"]) for e in errors],
                         [("async_chat", "AUTH_ERROR"), ("async_chat_streamly", "unclassified"),
                          ("describe", "unclassified")])
        self.assertNotIn("sk-or", json.dumps(errors))


def paid_turn(**overrides) -> Any:
    turn = passing_turn()
    responses = [{"id": "gen-%d" % n, "row": "G", "client": "OpenAI_APICV", "site": "G1",
                  "usage": {"prompt_tokens": 18000, "completion_tokens": 500, "total_tokens": 18500}}
                 for n in range(25)]
    responses += [{"id": "gen-a", "row": "A1", "client": "OpenAI_APIChat", "site": "async_chat",
                   "usage": {"prompt_tokens": 10000, "completion_tokens": 800, "total_tokens": 10800}},
                  {"id": "gen-f", "row": "F1", "client": "OpenAI_APIChat", "site": "async_chat",
                   "usage": {"prompt_tokens": 3000, "completion_tokens": 10, "total_tokens": 3010}}]
    turn["record"].update(calls=[{"site": r["site"]} for r in responses], responses=responses,
                          attempts=[{"n": n} for n in range(27)], provider_errors=[])
    turn.update(label="sinusitis_a", case_id="sinusitis_a", seconds=200.0)
    for key, value in overrides.items():
        turn["record"][key] = value
    return turn


def cancelled_grounding_turn(cap=4096):
    """paid_turn() plus one grounding call the client cancelled (a grounding timeout)."""
    turn = paid_turn()
    record = turn["record"]
    record["responses"].insert(3, {"id": None, "row": "G", "client": "OpenAI_APICV", "site": "G1", "type": None,
                                   "error": "CancelledError", "status": None, "cap": cap, "empty": False,
                                   "error_body": False, "usage_missing": False})
    record["calls"].insert(3, {"site": "G1"})
    record["attempts"].append({"n": 27})
    return turn


class PaidEvaluationTests(unittest.TestCase):
    def test_a_turn_with_a_cancelled_grounding_call_passes_with_an_estimate(self):
        """grounding_timeout_design.md item 8: estimate = the turn's largest prompt_tokens + the requested cap,
        reported apart from the measured tokens, counted by the budget, listed as a finding; the turn passes."""
        turn = cancelled_grounding_turn()
        passed, failures, findings, measured = s0.evaluate_paid(turn, [])
        self.assertEqual((passed, failures), (True, []))
        self.assertEqual(findings, ["1 HTTP attempts to the chat endpoint without a response id",
                                    "grounding timeout: cancelled G call (G1), estimated 22096 tokens "
                                    "(largest prompt 18000 + cap 4096)"])
        measured_total = 25 * 18500 + 10800 + 3010
        self.assertEqual(measured["tokens"]["total_tokens"], measured_total)
        self.assertEqual((measured["cancelled"], measured["tokens_estimated"]), (1, 18000 + 4096))
        self.assertEqual(s0.turn_tokens(turn), measured_total + 18000 + 4096)
        self.assertIsNone(s0.paid_stop(turn))
        ran, emitted = [], []
        queue = [cancelled_grounding_turn(), paid_turn()]
        s0.turn_loop([{"label": "t0"}, {"label": "t1"}], lambda spec: (ran.append(spec["label"]), queue.pop(0))[1],
                     True, True, emitted.append, token_budget=measured_total + 18000 + 4096)
        self.assertEqual(ran, ["t0"])
        self.assertEqual(emitted[-1]["reason"], "token budget: %d of %d spent" % ((measured_total + 22096,) * 2))

    def test_a_clean_paid_turn_passes_without_findings(self):
        passed, failures, findings, measured = s0.evaluate_paid(paid_turn(), [])
        self.assertEqual((passed, failures, findings), (True, [], []))
        self.assertEqual((measured["responses"], measured["response_ids"], measured["attempts"]), (27, 27, 27))
        self.assertEqual(measured["rows"], {"G": 25, "A1": 1, "F1": 1})
        self.assertEqual(measured["tokens"]["total_tokens"], 25 * 18500 + 10800 + 3010)

    def test_each_failure_class_fails(self):
        cells = {
            "turn failed": dict(ok=False, error="KeyError"),
            "boundary event paid_call_cap": dict(ok=False, boundary="paid_call_cap"),
            "RC-21 rerank fallback": dict(rerank_fallback=["multimodal"]),
        }
        for expected, change in cells.items():
            with self.subTest(cell=expected):
                turn = paid_turn()
                turn.update(change)
                passed, failures, _, _ = s0.evaluate_paid(turn, [])
                self.assertFalse(passed)
                self.assertTrue(any(f.startswith(expected) for f in failures), failures)
        for expected, record, store in (
                ("provider error AUTH_ERROR", {"provider_errors": [{"method": "async_chat", "error": "AUTH_ERROR"}]}, []),
                ("non-SELECT statement", {"sql": [{"sql": "UPDATE dialog SET x=1"}]}, []),
                ("stand-in refusal", {}, [{"status": 403, "method": "DELETE", "path": "/c"}])):
            with self.subTest(cell=expected):
                passed, failures, _, _ = s0.evaluate_paid(paid_turn(**record), store)
                self.assertFalse(passed)
                self.assertTrue(any(f.startswith(expected) for f in failures), failures)

    def test_each_finding_class_is_reported_and_does_not_fail(self):
        base = paid_turn()["record"]
        responses = base["responses"]
        cells = {
            "1 HTTP attempts to the chat endpoint without a response id": {"attempts": base["attempts"] + [{"n": 99}]},
            "chat calls 28 != chat-completions calls 27": {"calls": base["calls"] + [{"site": "x"}]},
            "streaming chat-completions result": {"responses": responses[:-1] + [dict(responses[-1], stream=True, id=None)],
                                                  "attempts": base["attempts"][:-1]},
            "chat-completions error RateLimitError": {"responses": responses + [{"error": "RateLimitError", "status": 429,
                                                                                 "row": "G", "id": None}]},
            "chat-completions result without an id": {"responses": responses[:-1] + [dict(responses[-1], id=None,
                                                                                          type="LegacyAPIResponse")]},
            "request matched no chat_calls.md row": {"responses": responses[:-1] + [dict(responses[-1], row="MISS")]},
            "response recorder error": {"responses": responses[:-1] + [dict(responses[-1], recorder_error="KeyError")]},
            "grounding gap or fallback": {"warnings": [{"level": "WARNING", "file": "dialog_service.py", "line": 2611,
                                                        "message": "Grounding gaps (ungrounded batches dropped): [1]"}]},
            "statement outside W0 §0.1": {"sql": [{"sql": "SELECT * FROM `user`"}]},
        }
        for expected, record in cells.items():
            with self.subTest(cell=expected):
                passed, failures, findings, _ = s0.evaluate_paid(paid_turn(**record), [])
                self.assertEqual(failures, [])
                self.assertTrue(passed)
                self.assertTrue(any(f.startswith(expected) for f in findings), findings)
        turn = paid_turn()
        turn["record"]["responses"][0]["empty"] = True
        passed, failures, _, _ = s0.evaluate_paid(turn, [])
        self.assertEqual((passed, failures), (False, ["empty or error-body response gen-0 (G)"]))
        turn = paid_turn()
        turn["events"][-1] = {"answer": "  ", "reference": {"chunks": []}}
        passed, failures, _, _ = s0.evaluate_paid(turn, [])
        self.assertIn("empty final answer", failures)
        turn = paid_turn()
        turn["events"][-1] = {"answer": "No citation here.", "reference": {"chunks": [], "faithfulness_verdict": {
            "passed": False, "skipped": False}}}
        passed, failures, findings, _ = s0.evaluate_paid(turn, [])
        self.assertEqual((passed, failures), (True, []))
        self.assertIn("final answer has no [ID:n] citation", findings)
        self.assertIn("faithfulness_verdict not OK: skipped=False passed=False", findings)


class Step1GateTests(unittest.TestCase):
    def gate(self, turn=None, failures=()):
        return s0.step1_gate([turn or paid_turn()], list(failures))

    def test_a_clean_step_one_passes(self):
        self.assertEqual(self.gate(), ("PASS", []))

    def test_each_condition_fails_alone(self):
        def consistent(responses):
            # calls, attempts and responses agree, so only the cell's own condition can fail
            return {"responses": responses, "calls": [{"site": r["site"]} for r in responses],
                    "attempts": [{"n": n} for n in range(len(responses))]}
        base = paid_turn()["record"]
        g = [r for r in base["responses"] if r["row"] == "G"]
        a1, f1 = base["responses"][-2:]
        s1 = dict(f1, id="gen-s", row="S1", usage={"total_tokens": 1000})
        cells = {
            "x": ({}, ["x"]),
            "response ids": ({"attempts": base["attempts"] + [{"n": 99}]}, []),
            "response ids 26": (consistent(g + [a1, dict(f1, id=None)]), []),
            "rows outside": (consistent(g + [a1, f1, dict(f1, row="P1")]), []),
            "A1 2": (consistent(g + [a1, a1, f1]), []),
            "A1 1, F1 2": (consistent(g + [a1, f1, f1]), []),
            "A1 1, F1 1, S1 2": (consistent(g + [a1, f1, s1, s1]), []),
            "G 24": (consistent(g[:24] + [a1, f1]), []),
            "token projection 0": (consistent([dict(r, usage={}) for r in base["responses"]]), []),
            "token projection 105": (consistent([dict(r, usage={"total_tokens": 30000}) for r in base["responses"]]), []),
        }
        for expected, (record, failures) in cells.items():
            with self.subTest(cell=expected):
                verdict, reasons = self.gate(paid_turn(**record), failures)
                self.assertEqual(verdict, "FAIL")
                self.assertTrue(any(r.startswith(expected) for r in reasons), reasons)
                if expected != "x":
                    # S1 2 and G 24 also move the total (27-28): the only cells with two reasons
                    self.assertEqual(len(reasons), 1 + (expected in ("A1 1, F1 1, S1 2", "G 24")), reasons)

    def test_the_total_bound_and_the_case_identity(self):
        verdict, reasons = s0.step1_gate([dict(paid_turn(), label="sinusitis_b")], [])
        self.assertEqual(verdict, "FAIL")
        self.assertIn("step 1 runs exactly the sinusitis_a stream turn", reasons)
        self.assertEqual((s0.STEP1_G, s0.STEP1_TOTAL, s0.STEP1_TOKEN_PROJECTION), ((25, 25), (27, 28), 10_000_000))
        self.assertEqual(s0.TOKEN_BUDGET, 10_000_000)


class PaidStopTests(unittest.TestCase):
    def test_paid_stop_reasons(self):
        self.assertIsNone(s0.paid_stop(paid_turn()))
        cells = {"boundary turn_deadline": {"ok": False, "boundary": "turn_deadline"},
                 "turn failed: KeyError": {"ok": False, "error": "KeyError"},
                 "RC-21 rerank fallback": {"rerank_fallback": ["cross_encoder"]}}
        for expected, change in cells.items():
            with self.subTest(cell=expected):
                turn = paid_turn()
                turn.update(change)
                self.assertTrue(str(s0.paid_stop(turn)).startswith(expected))
        turn = paid_turn(provider_errors=[{"method": "async_chat", "error": "AUTH_ERROR"}])
        self.assertEqual(s0.paid_stop(turn), "provider error AUTH_ERROR")
        turn = paid_turn()
        turn["events"][-1] = {"answer": "  ", "final": True, "reference": {"chunks": []}}
        self.assertEqual(s0.paid_stop(turn), "empty final answer")
        turn = paid_turn()
        turn["record"]["responses"][3]["usage_missing"] = True
        self.assertEqual(s0.paid_stop(turn), "response without usage gen-3 (G)")
        passed, failures, _, _ = s0.evaluate_paid(turn, [])
        self.assertEqual((passed, failures), (False, ["response without usage gen-3 (G)"]))

    def loop(self, outcomes, paid, before_ok=True):
        ran, emitted = [], []
        queue = list(outcomes)

        def run_one(spec):
            ran.append(spec["label"])
            return queue.pop(0)
        result = s0.turn_loop([{"label": "t%d" % n} for n in range(len(outcomes))], run_one, paid, before_ok,
                              emitted.append)
        return ran, emitted, result

    def test_paid_mode_stops_after_a_failed_turn_and_stub_mode_continues(self):
        failed = dict(paid_turn(), ok=False, error="TurnError")
        ran, emitted, _ = self.loop([paid_turn(), failed, paid_turn()], paid=True)
        self.assertEqual(ran, ["t0", "t1"])
        self.assertEqual(emitted[-1], {"type": "stop", "after": "t1", "reason": "turn failed: TurnError"})
        ran, _, _ = self.loop([paid_turn(), failed, paid_turn()], paid=False)
        self.assertEqual(ran, ["t0", "t1", "t2"])

    def test_paid_mode_stops_after_an_rc21_fallback_or_a_provider_error(self):
        fallback = dict(paid_turn(), rerank_fallback=["multimodal"])
        self.assertEqual(self.loop([fallback, paid_turn()], paid=True)[0], ["t0"])
        error = paid_turn(provider_errors=[{"method": "async_chat", "error": "SERVER_ERROR"}])
        self.assertEqual(self.loop([error, paid_turn()], paid=True)[0], ["t0"])

    def test_every_mode_stops_at_a_boundary(self):
        boundary = dict(paid_turn(), ok=False, boundary="paid_call_cap")
        for paid in (True, False):
            with self.subTest(paid=paid):
                self.assertEqual(self.loop([boundary, paid_turn()], paid=paid)[0], ["t0"])

    def test_paid_mode_stops_once_the_token_budget_is_spent(self):
        ran, emitted, _ = self.loop([paid_turn(), paid_turn(), paid_turn()], paid=True)
        self.assertEqual(ran, ["t0", "t1", "t2"])
        per_turn = s0.turn_tokens(paid_turn())
        ran, emitted, _ = [], [], None
        queue = [paid_turn(), paid_turn(), paid_turn()]
        s0.turn_loop([{"label": "t%d" % n} for n in range(3)], lambda spec: (ran.append(spec["label"]), queue.pop(0))[1],
                     True, True, emitted.append, token_budget=2 * per_turn)
        self.assertEqual(ran, ["t0", "t1"])
        self.assertEqual(emitted[-1]["reason"], "token budget: %d of %d spent" % (2 * per_turn, 2 * per_turn))
        ran.clear()
        queue[:] = [paid_turn(), paid_turn()]
        s0.turn_loop([{"label": "t%d" % n} for n in range(2)], lambda spec: (ran.append(spec["label"]), queue.pop(0))[1],
                     False, True, emitted.append, token_budget=1)
        self.assertEqual(ran, ["t0", "t1"])

    def test_paid_mode_stops_after_an_empty_or_error_body_response(self):
        for key in ("empty", "error_body"):
            with self.subTest(key=key):
                turn = paid_turn()
                turn["record"]["responses"][-2][key] = True
                self.assertEqual(s0.paid_stop(turn), "empty or error-body response gen-a (A1)")
                self.assertEqual(self.loop([turn, paid_turn()], paid=True)[0], ["t0"])

    def test_paid_preflight_starts_no_turn_without_rerank_before(self):
        ran, emitted, outcomes = self.loop([paid_turn()], paid=True, before_ok=False)
        self.assertEqual(ran, [])
        self.assertEqual(s0.stopping_boundary(outcomes), "preflight:rerank_before")
        self.assertEqual(emitted, outcomes)
        self.assertEqual(self.loop([paid_turn()], paid=False, before_ok=False)[0], ["t0"])

    def test_the_worker_runs_turn_loop_with_the_rerank_control(self):
        import ast
        import inspect
        import textwrap
        tree = ast.parse(textwrap.dedent(inspect.getsource(s0.worker_main)))
        calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)
                 and getattr(node.func, "id", None) == "turn_loop"]
        self.assertEqual(len(calls), 1)
        self.assertEqual([ast.unparse(arg) for arg in calls[0].args],
                         ["config['turns']", "run_one", "paid", "before.get('ok')", "emit", "config['token_budget']"])


class RunOrderTests(unittest.TestCase):
    """run() needs the lab database and the container, so its paid-mode order and config are pinned on its source."""

    def tree(self, function):
        import ast
        import inspect
        import textwrap
        return ast.parse(textwrap.dedent(inspect.getsource(function)))

    def first_line(self, tree, name):
        import ast
        lines = [node.lineno for node in ast.walk(tree) if isinstance(node, ast.Call) and (
            getattr(node.func, "id", None) == name or getattr(node.func, "attr", None) == name)]
        self.assertTrue(lines, name)
        return min(lines)

    def test_validation_and_the_egress_preflight_come_before_any_process(self):
        import ast
        tree = self.tree(s0.run)
        order = [self.first_line(tree, name) for name in ("turns_of", "db_connect", "paid_endpoint", "probe", "Popen")]
        self.assertEqual(order, sorted(order))
        budget = [node for node in ast.walk(tree) if isinstance(node, ast.If)
                  and ast.unparse(node.test) == "paid and args.token_budget <= 0"]
        self.assertEqual(len(budget), 1)
        self.assertIsInstance(budget[0].body[0], ast.Raise)
        self.assertLess(budget[0].lineno, self.first_line(tree, "db_connect"))
        preflight = [node for node in ast.walk(tree) if isinstance(node, ast.If)
                     and "probe_failures" in ast.unparse(node.test) and "egress_before" in ast.unparse(node.test)]
        self.assertEqual(len(preflight), 1)
        self.assertIsInstance(preflight[0].body[-1], ast.Return)
        self.assertLess(preflight[0].lineno, self.first_line(tree, "Popen"))

    def test_the_paid_config(self):
        import ast
        tree = self.tree(s0.run)
        source = ast.unparse(tree)
        self.assertIn("chat_endpoint = paid_endpoint(tcm_base) if paid else ('127.0.0.1', STUB_PORT)", source)
        self.assertIn("allow = [['127.0.0.1', STANDIN_PORT], list(chat_endpoint)] + [list(pair) for pair in "
                      "MODEL_ENDPOINTS]", source)
        self.assertIn("'stub_url': None if paid else stub_url", source)
        self.assertIn("'stub_port': None if paid else STUB_PORT", source)
        stub = [node for node in ast.walk(tree) if isinstance(node, ast.If) and ast.unparse(node.test) == "not paid"
                and "answer_stub.py" in ast.unparse(node)]
        self.assertEqual(len(stub), 1)
        worker = ast.unparse(self.tree(s0.worker_main))
        self.assertIn("rewrite = None if paid else ca.stub_rewrite(config['tcm_base'], config['stub_url'])", worker)
        self.assertIn("recorder = Recorder(VENDOR.resolve(), tuple(config['chat_endpoint']), SideEffectDenied)", worker)


@unittest.skipUnless(CASES.is_file(), "cases.json is in the repository checkout, not in the lab mounts")
class PaidReportTests(unittest.TestCase):
    def run_report(self, records, turns, state=None):
        import contextlib
        import io
        import tempfile
        out = Path(tempfile.mkdtemp())
        with contextlib.redirect_stdout(io.StringIO()):
            code = s0.report(out, records, [{"t": 1, "label": "sinusitis_a", "VmRSS": 900, "VmHWM": 1000}], [], [], 0,
                             state or {}, "sha", [], turns, "paid", {"sinusitis_a": {"answer_chars": 10}})
        return code, out

    def paid_records(self):
        probe = lambda name: s0.probe(name, connect=connector(set(s0.MODEL_ENDPOINTS) | set(s0.PAID_ROUTE)),
                                      mode="paid")
        turn = dict(paid_turn(), type="turn")
        turn["record"]["responses"][0]["error_text"] = "Bearer sk-or-v1-leak"
        control = {"type": "control", "result": {"ok": True}}
        return [probe("egress_before"), {"type": "ready", "import_seconds": 1.0, "masked": {}, "provenance": {},
                                         "loader_sql": []}, dict(control, name="rerank_before"), turn,
                dict(control, name="rerank_after"), {"type": "done", "redactions": 0}, probe("egress_after")]

    def test_a_clean_step_one_writes_paid_files_and_the_gate(self):
        spec = s0.build_turn(load_cases()[0], [KB], True)
        code, out = self.run_report(self.paid_records(), [spec])
        self.assertEqual(code, 0)
        self.assertEqual({p.name for p in out.iterdir()},
                         {"paid_summary.txt", "paid_turns.txt", "paid_chat_calls.txt", "paid_responses.txt",
                          "paid_sql.txt", "paid_store.txt", "paid_rss.txt", "paid_probes.txt"})
        summary = (out / "paid_summary.txt").read_text()
        self.assertIn("step1_gate: PASS", summary)
        self.assertIn("result: PASS", summary)
        self.assertIn("driver 1", summary)
        responses = (out / "paid_responses.txt").read_text()
        self.assertNotIn("leak", responses)
        for line in responses.splitlines():
            json.loads(line)

    def test_a_cancelled_grounding_call_is_charged_in_the_totals_and_the_turn_passes(self):
        spec = s0.build_turn(load_cases()[0], [KB], True)
        records = self.paid_records()
        records[3] = dict(cancelled_grounding_turn(), type="turn")
        code, out = self.run_report(records, [spec])
        summary = (out / "paid_summary.txt").read_text()
        measured_total = 25 * 18500 + 10800 + 3010
        self.assertIn("total tokens %d (measured %d, estimated 22096 for cancelled calls)" % (
            measured_total + 22096, measured_total), summary)
        self.assertIn("%d + 22096 estimated" % measured_total, summary)
        self.assertIn("grounding timeout: cancelled G call (G1), estimated 22096 tokens", summary)
        self.assertIn("result: PASS", summary)
        self.assertEqual(code, 0)

    def test_a_failed_egress_preflight_fails_without_turns(self):
        spec = s0.build_turn(load_cases()[0], [KB], True)
        records = [s0.probe("egress_before", connect=connector(set(s0.MODEL_ENDPOINTS)), mode="paid")]
        code, out = self.run_report(records, [spec], {"preflight": "egress_before"})
        summary = (out / "paid_summary.txt").read_text()
        self.assertEqual(code, 1)
        self.assertIn("preflight egress_before failed: no worker started", summary)
        self.assertIn("step1_gate: FAIL", summary)


if __name__ == "__main__":
    unittest.main()
