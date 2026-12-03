"""Gate T chat stub (harness/chat_stub.py): hashing, strict misses, failure rules, run scoping, script mode, streaming,
body recording. Standard library only, except the stream pins, which decode with the lab runtime's openai SDK."""
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "harness"))
TMP = tempfile.mkdtemp()
os.environ["CHAT_STUB_FIXTURES"] = TMP
os.environ["CHAT_STUB_TRANSCRIPTS"] = TMP + "/t"
import chat_stub  # noqa: E402
from http.server import ThreadingHTTPServer  # noqa: E402

SYSTEM = "You are a robust Table-of-Contents (TOC) extractor."
LEVELS = "You are given a JSON array of TOC(table of contents) items."


def body(system, user, model="m"):
    return {"model": model, "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}], "temperature": 0.0, "top_p": 0.9}


BATCH = body(SYSTEM, 'INPUT\n{"3": "Chapter One Intro"}\n{"4": "plain text"}')
LEVELS_BODY = body(LEVELS, "['Chapter One Intro']")
STREAM_BATCH = dict(BATCH, stream=True)


def adjudication(members, crop="AAAA", multimodal=True):
    """The fork's residual-VLM request shape: the locator JSON as the text part, one data URI per member crop."""
    locator = json.dumps({"member_ids": members, "reason": "formula_split"})
    content = ([{"type": "text", "text": locator}] + [{"type": "image_url", "image_url": {"url": "data:image/png;base64," + crop + m}}
                                                       for m in members]) if multimodal else locator
    return {"model": "vlm-model", "messages": [{"role": "system", "content": "Decide whether the crops are one artifact."},
                                               {"role": "user", "content": content}], "temperature": 0.1}


class StubTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        shape = {"entries": [{"level": "1", "title": "Chapter One Intro"}]}
        Path(TMP, "toc_prod_o1_shape.json").write_text(json.dumps(shape))
        sh = chat_stub.Shape(shape["entries"])
        entries = {chat_stub.request_hash(BATCH): {"kind": "batch", "first_chunk": 3, "answer": chat_stub.answer_for(BATCH, sh)},
                   chat_stub.request_hash(LEVELS_BODY): {"kind": "levels", "first_chunk": None, "answer": chat_stub.answer_for(LEVELS_BODY, sh)},
                   chat_stub.request_hash(STREAM_BATCH): {"kind": "batch", "first_chunk": 3, "answer": chat_stub.answer_for(BATCH, sh)}}
        Path(TMP, "t.fixtures.json").write_text(json.dumps({"entries": entries}))
        chat_stub.STATE["shape"] = chat_stub.load_shape()
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), chat_stub.Handler)
        cls.server.daemon_threads = True
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = "http://127.0.0.1:%d" % cls.server.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def call(self, method, path, payload=None):
        data = json.dumps(payload).encode() if payload is not None else None
        try:
            with urllib.request.urlopen(urllib.request.Request(self.base + path, data=data, method=method), timeout=10) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read())

    def chat(self, b):
        return self.call("POST", "/v1/chat/completions", b)

    def run_of(self, label, spec=None):
        self.assertEqual(self.call("PUT", "/_run/" + label, spec or {})[0], 200)
        return label

    def end(self, label):
        status, summary = self.call("DELETE", "/_run/" + label)
        self.assertEqual(status, 200)
        return summary

    def test_hash_ignores_key_order_and_whitespace_but_not_content(self):
        reordered = dict(reversed(list(BATCH.items())))
        self.assertEqual(chat_stub.request_hash(BATCH), chat_stub.request_hash(reordered))
        for changed in (dict(BATCH, model="other"), dict(BATCH, temperature=0.1), dict(BATCH, top_p=1.0), dict(BATCH, tools=[])):
            self.assertNotEqual(chat_stub.request_hash(BATCH), chat_stub.request_hash(changed))

    def raw(self, b):
        """(status, headers, bytes) of one chat request, the body unparsed."""
        request = urllib.request.Request(self.base + "/v1/chat/completions", data=json.dumps(b).encode(), method="POST")
        try:
            with urllib.request.urlopen(request, timeout=10) as r:
                return r.status, r.headers, r.read()
        except urllib.error.HTTPError as error:
            return error.code, error.headers, error.read()

    def test_hit_serves_the_scripted_answer(self):
        # S10: without `stream` the reply is the JSON reply, byte for byte.
        run = self.run_of("hit", {"fixtures": ["t"]})
        status, headers, data = self.raw(BATCH)
        summary = self.end(run)
        self.assertEqual(status, 200)
        answer = chat_stub.answer_for(BATCH, chat_stub.STATE["shape"])
        self.assertEqual(json.loads(answer), [{"title": "Chapter One Intro", "chunk_id": "3"}, {"title": "-1", "chunk_id": "4"}])
        expected = json.dumps({"id": "stub-" + chat_stub.request_hash(BATCH)[:12], "object": "chat.completion", "created": 0, "model": "m",
                               "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": answer}}],
                               "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}}).encode()
        self.assertEqual((data, headers["Content-Type"], headers["Content-Length"]), (expected, "application/json", str(len(expected))))
        self.assertEqual((summary["hits"], summary["misses"]), (1, 0))

    def test_a_request_without_a_fixture_is_a_recorded_miss_and_fails(self):
        run = self.run_of("miss", {"fixtures": ["t"]})
        status, _ = self.chat(body(SYSTEM, 'INPUT\n{"9": "never rendered"}'))
        summary = self.end(run)
        self.assertEqual(status, 500)
        self.assertEqual((summary["hits"], summary["misses"]), (0, 1))
        lines = [json.loads(line) for line in Path(TMP, "t", "miss.jsonl").read_text().splitlines()]
        self.assertEqual([line["hit"] for line in lines], [False])

    def test_a_request_outside_a_run_is_refused(self):
        self.assertEqual(self.chat(BATCH)[0], 500)

    def test_failure_rules_name_a_batch_or_the_levels_call(self):
        run = self.run_of("rules", {"fixtures": ["t"], "fail": [{"kind": "batch", "first_chunk": 3, "action": "http500"},
                                                                 {"kind": "levels", "action": "error_text"}]})
        self.assertEqual(self.chat(BATCH)[0], 500)
        status, reply = self.chat(LEVELS_BODY)
        summary = self.end(run)
        self.assertEqual(status, 200)
        self.assertTrue(reply["choices"][0]["message"]["content"].startswith("**ERROR**"))
        self.assertEqual((summary["hits"], summary["misses"], summary["statuses"]), (2, 0, {"200": 1, "500": 1}))

    def test_a_rule_for_another_batch_leaves_this_one_alone(self):
        run = self.run_of("other", {"fixtures": ["t"], "fail": [{"kind": "batch", "first_chunk": 4, "action": "http500"}]})
        self.assertEqual(self.chat(BATCH)[0], 200)
        self.end(run)

    def test_record_mode_answers_and_harvests_the_full_body(self):
        run = self.run_of("rec", {"mode": "record"})
        self.assertEqual(self.chat(BATCH)[0], 200)
        self.end(run)
        harvest = json.loads(Path(TMP, "t", "rec.harvest.json").read_text())
        self.assertEqual(harvest[chat_stub.request_hash(BATCH)]["body"], BATCH)

    def answer(self, reply):
        return json.loads(reply["choices"][0]["message"]["content"])

    def test_adjudication_is_answered_by_its_member_ids_not_by_the_body(self):
        # S1-S3: keyed by the locator's member ids, before the hash lookup (the crops differ between calls).
        run = self.run_of("adj", {"fixtures": ["t"], "adjudications": [{"member_ids": ["a", "b"], "decision": "merge"},
                                                                       {"member_ids": ["c", "d"], "decision": "split"}]})
        first = self.chat(adjudication(["a", "b"]))
        other = self.chat(adjudication(["c", "d"]))
        recropped = self.chat(adjudication(["a", "b"], crop="BBBB"))
        toc = self.chat(BATCH)
        summary = self.end(run)
        self.assertEqual([first[0], other[0], recropped[0], toc[0]], [200] * 4)
        self.assertEqual(self.answer(first[1]), {"decision": "merge", "member_ids": ["a", "b"]})
        self.assertEqual(self.answer(other[1]), {"decision": "split", "member_ids": ["c", "d"]})
        self.assertEqual(self.answer(recropped[1]), {"decision": "merge", "member_ids": ["a", "b"]})
        self.assertNotEqual(chat_stub.request_hash(adjudication(["a", "b"])), chat_stub.request_hash(adjudication(["a", "b"], crop="BBBB")))
        self.assertEqual((summary["hits"], summary["misses"], summary["kinds"]), (4, 0, {"adjudication": 3, "batch": 1}))
        lines = [json.loads(line) for line in Path(TMP, "t", "adj.jsonl").read_text().splitlines()]
        self.assertEqual([(l["kind"], l.get("member_ids"), l["hit"]) for l in lines],
                         [("adjudication", ["a", "b"], True), ("adjudication", ["c", "d"], True), ("adjudication", ["a", "b"], True),
                          ("batch", None, True)])

    def test_a_keyed_answer_wins_over_the_unkeyed_one_and_plain_text_locators_count(self):
        run = self.run_of("adj_default", {"adjudications": [{"decision": "abstain"}, {"member_ids": ["a", "b"], "decision": "merge"}]})
        keyed = self.chat(adjudication(["a", "b"], multimodal=False))
        default = self.chat(adjudication(["e", "f"]))
        self.end(run)
        self.assertEqual(self.answer(keyed[1]), {"decision": "merge", "member_ids": ["a", "b"]})
        self.assertEqual(self.answer(default[1]), {"decision": "abstain", "member_ids": ["e", "f"]})

    def test_an_unanswered_adjudication_is_a_recorded_miss(self):
        # S4
        run = self.run_of("adj_miss", {"adjudications": [{"member_ids": ["a", "b"], "decision": "merge"}]})
        status, _ = self.chat(adjudication(["c", "d"]))
        summary = self.end(run)
        self.assertEqual((status, summary["hits"], summary["misses"]), (500, 0, 1))
        line = json.loads(Path(TMP, "t", "adj_miss.jsonl").read_text())
        self.assertEqual((line["kind"], line["member_ids"], line["hit"]), ("adjudication", ["c", "d"], False))

    def test_failure_rules_name_one_candidate_or_every_adjudication(self):
        # S5: the stop-on-error case is the `**ERROR**` text of one candidate; the other is still answered.
        run = self.run_of("adj_fail", {"adjudications": [{"decision": "merge"}],
                                       "fail": [{"kind": "adjudication", "member_ids": ["c", "d"], "action": "error_text"}]})
        ok = self.chat(adjudication(["a", "b"]))
        failed = self.chat(adjudication(["c", "d"]))
        self.end(run)
        self.assertEqual(self.answer(ok[1])["decision"], "merge")
        self.assertEqual(failed[0], 200)
        self.assertTrue(failed[1]["choices"][0]["message"]["content"].startswith("**ERROR**"))
        run = self.run_of("adj_500", {"adjudications": [{"decision": "merge"}], "fail": [{"kind": "adjudication", "action": "http500"}]})
        statuses = [self.chat(adjudication(m))[0] for m in (["a", "b"], ["c", "d"])]
        toc = self.chat(BATCH)[0]
        summary = self.end(run)
        # The rule is the adjudication kind's: the TOC batch of the same run keeps its fixture answer.
        self.assertEqual((statuses, toc, summary["statuses"]), ([500, 500], 200, {"200": 1, "500": 2}))

    def test_a_malformed_adjudication_answer_is_refused_at_begin(self):
        for answers in ([{"decision": "maybe"}], [{"decision": "merge", "member_ids": "a"}], [{"decision": "merge", "ids": []}], {"decision": "merge"}):
            with self.subTest(answers=answers):
                self.assertEqual(self.call("PUT", "/_run/bad", {"adjudications": answers})[0], 400)
        self.assertEqual(self.call("GET", "/_run")[1]["active"], None)

    def test_only_one_run_at_a_time(self):
        run = self.run_of("one")
        self.assertEqual(self.call("PUT", "/_run/two", {})[0], 409)
        self.end(run)

    def lines(self, label, suffix=".jsonl"):
        return [json.loads(line) for line in Path(TMP, "t", label + suffix).read_text().splitlines()]

    def content(self, reply):
        return reply["choices"][0]["message"]["content"]

    def script(self, label, replies, default=None, **spec):
        return self.run_of(label, dict(spec, mode="script", replies=replies, default=default))

    def test_script_answers_by_the_first_matching_reply(self):
        # S1, S2
        run = self.script("s1", [{"contains": "alpha", "text": "first"}, {"contains": "beta", "text": "second"}])
        one = self.chat(body("sys", "ask about alpha"))
        both = self.chat(body("sys", "beta and alpha"))
        self.end(run)
        self.assertEqual([(one[0], self.content(one[1])), (both[0], self.content(both[1]))], [(200, "first"), (200, "first")])
        self.assertEqual([(l["reply"], l["hit"], l["kind"]) for l in self.lines("s1")], [(0, True, "batch"), (0, True, "batch")])

    def test_script_falls_back_to_the_default_else_misses(self):
        # S3, S4
        run = self.script("s3", [{"contains": "alpha", "text": "first"}], default="fallback")
        status, reply = self.chat(body("sys", "nothing"))
        self.end(run)
        self.assertEqual((status, self.content(reply), self.lines("s3")[0]["reply"]), (200, "fallback", "default"))
        run = self.script("s4", [{"contains": "alpha", "text": "first"}])
        status, _ = self.chat(body("sys", "nothing"))
        summary = self.end(run)
        self.assertEqual((status, summary["hits"], summary["misses"]), (500, 0, 1))
        self.assertEqual([(l["hit"], l["reply"], l["status"]) for l in self.lines("s4")], [(False, None, 500)])

    def test_script_matches_list_content_text_parts(self):
        # S5
        run = self.script("s5", [{"contains": "the chart", "text": "described"}])
        multimodal = [{"type": "text", "text": "describe the chart"}, {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}}]
        status, reply = self.chat(body("sys", multimodal))
        self.end(run)
        self.assertEqual((status, self.content(reply)), (200, "described"))

    def test_script_reads_list_content_system_prompts_and_skips_non_dict_messages(self):
        # A list-content system prompt or a non-dict message entry once raised in kind_of/user_text and dropped the
        # connection without a transcript line.
        run = self.script("s5c", [{"contains": "SYS-PART", "text": "seen"}])
        listed = {"model": "m", "messages": [{"role": "system", "content": [{"type": "text", "text": "SYS-PART"}]}, "stray",
                                             {"role": "user", "content": "q"}]}
        status, reply = self.chat(listed)
        summary = self.end(run)
        self.assertEqual((status, self.content(reply), summary["requests"]), (200, "seen", 1))

    def test_script_matches_the_system_prompt_and_earlier_turns(self):
        # S5b: the probe's chunk text is in the system prompt, not in the last user message.
        run = self.script("s5b", [{"contains": "CHUNK-TEXT", "text": "grounded"}, {"contains": "earlier turn", "text": "history"}])
        system = self.chat(body("Answer from: CHUNK-TEXT", "the question"))
        history = {"model": "m", "messages": [{"role": "user", "content": "an earlier turn"}, {"role": "assistant", "content": "ok"},
                                              {"role": "user", "content": "the follow-up"}]}
        earlier = self.chat(history)
        self.end(run)
        self.assertEqual([(system[0], self.content(system[1])), (earlier[0], self.content(earlier[1]))], [(200, "grounded"), (200, "history")])

    def test_script_all_of_match(self):
        # P-PARSERS T2 U6: a list `contains` answers only when every text occurs; a string keeps its meaning.
        run = self.script("s1b", [{"contains": ["KEYWORDS", "chunk one"], "text": "kw-1"},
                                  {"contains": ["QUESTIONS", "chunk one"], "text": "q-1"},
                                  {"contains": "chunk two", "text": "two"}])
        keywords = self.chat(body("KEYWORDS prompt", "chunk one text"))
        questions = self.chat(body("QUESTIONS prompt", "chunk one text"))
        neither = self.chat(body("SUMMARY prompt", "chunk one text"))
        plain = self.chat(body("KEYWORDS prompt", "chunk two text"))
        summary = self.end(run)
        self.assertEqual([(keywords[0], self.content(keywords[1])), (questions[0], self.content(questions[1])), neither[0],
                          (plain[0], self.content(plain[1]))], [(200, "kw-1"), (200, "q-1"), 500, (200, "two")])
        self.assertEqual([l["reply"] for l in self.lines("s1b")], [0, 1, None, 2])
        self.assertEqual((summary["hits"], summary["misses"]), (3, 1))

    def test_a_malformed_script_is_refused_at_begin(self):
        # S6; U6: a list `contains` must be non-empty and hold only non-empty texts.
        for spec in ({"replies": {"contains": "a", "text": "b"}}, {"replies": [{"contains": "", "text": "b"}]},
                     {"replies": [{"contains": "a", "text": 1}]}, {"replies": [], "default": 1},
                     {"replies": [{"contains": [], "text": "b"}]}, {"replies": [{"contains": ["a", ""], "text": "b"}]},
                     {"replies": [{"contains": ["a", 1], "text": "b"}]}, {"replies": [{"contains": [["a"]], "text": "b"}]}):
            with self.subTest(spec=spec):
                status, reply = self.call("PUT", "/_run/bad", dict(spec, mode="script"))
                self.assertEqual((status, reply), (400, {"error": "replies"}))
        self.assertEqual(self.call("GET", "/_run")[1]["active"], None)

    def test_script_mode_answers_adjudications_from_adjudications(self):
        # S6b: an adjudication request is answered by `adjudications` before any reply sees it.
        run = self.script("s6b", [{"contains": "member_ids", "text": "not this"}], default="nor this",
                          adjudications=[{"decision": "split"}])
        status, reply = self.chat(adjudication(["a", "b"]))
        self.end(run)
        self.assertEqual((status, self.answer(reply)), (200, {"decision": "split", "member_ids": ["a", "b"]}))
        self.assertEqual([(l["kind"], l["reply"]) for l in self.lines("s6b")], [("adjudication", None)])

    def events(self, data):
        """The data of every event, decoded by the openai SDK's SSEDecoder (the fork answer worker's client)."""
        try:
            from openai._streaming import SSEDecoder
        except ImportError:
            self.skipTest("needs the openai SDK of the lab runtime")
        return [event.data for event in SSEDecoder().iter_bytes(iter([data]))]

    def streamed(self, b):
        """(chunks, last event) of a streamed 200 reply."""
        status, headers, data = self.raw(b)
        self.assertEqual((status, headers["Content-Type"], headers["Content-Length"], headers["Connection"]), (200, "text/event-stream", None, "close"))
        events = self.events(data)
        return [json.loads(event) for event in events[:-1]], events[-1]

    def text_of(self, chunks):
        return "".join(c["choices"][0]["delta"].get("content", "") for c in chunks if c["choices"])

    def test_stream_with_usage(self):
        # S7: Go's request shape (stream_options.include_usage).
        text = "one two three four five six seven eight nine ten eleven"
        run = self.script("s7", [{"contains": "q", "text": text}])
        b = dict(body("sys", "q"), stream=True, stream_options={"include_usage": True})
        chunks, last = self.streamed(b)
        self.end(run)
        self.assertEqual(last, "[DONE]")
        self.assertEqual(self.text_of(chunks), text)
        self.assertGreater(sum(1 for c in chunks if c["choices"] and "content" in c["choices"][0]["delta"]), 1)
        self.assertEqual([c["choices"][0]["finish_reason"] for c in chunks if c["choices"] and c["choices"][0]["finish_reason"]], ["stop"])
        self.assertEqual([c["usage"] for c in chunks if not c["choices"]], [{"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}])
        self.assertEqual(chunks[-1]["choices"], [])
        self.assertEqual(chunks[0]["choices"][0]["delta"], {"role": "assistant"})
        self.assertEqual({k: chunks[1][k] for k in ("id", "object", "created", "model")},
                         {"id": "stub-" + chat_stub.request_hash(b)[:12], "object": "chat.completion.chunk", "created": 0, "model": "m"})
        self.assertEqual(chunks[1]["choices"][0]["index"], 0)
        self.assertEqual([(l["stream"], l["status"]) for l in self.lines("s7")], [(True, 200)])

    def test_stream_without_stream_options_sends_no_usage(self):
        # S7b: the fork answer worker's request shape.
        run = self.script("s7b", [{"contains": "q", "text": "an answer"}])
        chunks, last = self.streamed(dict(body("sys", "q"), stream=True))
        self.end(run)
        self.assertEqual((last, self.text_of(chunks)), ("[DONE]", "an answer"))
        self.assertTrue(all(c["choices"] for c in chunks))
        self.assertEqual(chunks[-1]["choices"][0]["finish_reason"], "stop")

    def test_stream_keeps_every_character(self):
        # S7c
        texts = {"spaces": "  lead  and\n\nnew lines\t tab  trail \n", "word": "unbroken", "empty": ""}
        run = self.script("s7c", [{"contains": "spaces", "text": texts["spaces"]}, {"contains": "word", "text": texts["word"]}], default="")
        for name, text in texts.items():
            with self.subTest(text=name):
                chunks, last = self.streamed(dict(body("sys", name), stream=True))
                self.assertEqual((last, self.text_of(chunks)), ("[DONE]", text))
                self.assertEqual(chunks[-1]["choices"][0]["finish_reason"], "stop")
                pieces = [c["choices"][0]["delta"]["content"] for c in chunks if "content" in c["choices"][0]["delta"]]
                if name != "spaces":
                    self.assertEqual(len(pieces), {"word": 1, "empty": 0}[name])
        self.end(run)

    def test_stream_false_is_the_json_reply(self):
        # S7d
        run = self.script("s7d", [{"contains": "q", "text": "plain"}])
        status, headers, data = self.raw(dict(body("sys", "q"), stream=False))
        self.end(run)
        self.assertEqual((status, headers["Content-Type"], self.content(json.loads(data))), (200, "application/json", "plain"))
        self.assertEqual(self.lines("s7d")[0]["stream"], False)

    def test_reasoning_channel_splits_a_think_reply(self):
        # S7e (RC-352): with the option, `<think>R</think>A` is a reasoning model's reply; without it, inline.
        text = "<think>Stub reasoning line.</think>| a | b |"
        for option, want_reasoning, want_content in ((True, "Stub reasoning line.", "| a | b |"), (False, "", text)):
            with self.subTest(reasoning_channel=option):
                run = self.script("s7e-%s" % option, [{"contains": "q", "text": text}], reasoning_channel=option)
                chunks, last = self.streamed(dict(body("sys", "q"), stream=True))
                status, _, data = self.raw(dict(body("sys", "q"), stream=False))
                self.end(run)
                deltas = [c["choices"][0]["delta"] for c in chunks if c["choices"]]
                reasoning = "".join(d.get("reasoning_content", "") for d in deltas)
                self.assertEqual((last, reasoning, self.text_of(chunks)), ("[DONE]", want_reasoning, want_content))
                kinds = [k for d in deltas for k in d if k in ("reasoning_content", "content")]
                self.assertEqual(kinds, sorted(kinds, key=lambda k: k != "reasoning_content"))
                message = json.loads(data)["choices"][0]["message"]
                self.assertEqual((status, message["content"], message.get("reasoning_content", "")), (200, want_content, want_reasoning))
        status, reply = self.call("PUT", "/_run/s7e-bad", {"mode": "script", "default": "x", "reasoning_channel": "yes"})
        self.assertEqual((status, reply), (400, {"error": "reasoning_channel"}))

    def test_stream_serves_a_strict_fixture_hit(self):
        # S8
        run = self.run_of("s8", {"fixtures": ["t"]})
        chunks, last = self.streamed(STREAM_BATCH)
        summary = self.end(run)
        self.assertEqual((last, self.text_of(chunks)), ("[DONE]", chat_stub.answer_for(BATCH, chat_stub.STATE["shape"])))
        self.assertEqual((summary["hits"], summary["misses"]), (1, 0))

    def json_error(self, b):
        status, headers, data = self.raw(b)
        self.assertEqual((status, headers["Content-Type"]), (500, "application/json"))
        self.assertIn("error", json.loads(data))

    def test_stream_errors_stay_json(self):
        # S9 (a miss), S9b (an http500 rule)
        run = self.script("s9", [{"contains": "q", "text": "never"}])
        self.json_error(dict(body("sys", "nothing"), stream=True))
        self.end(run)
        run = self.script("s9b", [{"contains": "q", "text": "never"}], fail=[{"kind": "batch", "action": "http500"}])
        self.json_error(dict(body("sys", "q"), stream=True))
        self.end(run)
        self.assertEqual([(l["stream"], l["action"]) for l in self.lines("s9") + self.lines("s9b")], [(False, None), (False, "http500")])

    def test_stream_streams_an_error_text_rule(self):
        # S9c
        run = self.script("s9c", [{"contains": "q", "text": "never"}], fail=[{"kind": "batch", "action": "error_text"}])
        chunks, last = self.streamed(dict(body("sys", "q"), stream=True))
        self.end(run)
        self.assertEqual((last, self.text_of(chunks)), ("[DONE]", chat_stub.ERROR_TEXT))

    def test_every_run_records_the_full_bodies(self):
        # S11: hit and miss alike, in order.
        run = self.run_of("s11", {"fixtures": ["t"]})
        miss = body(SYSTEM, 'INPUT\n{"9": "näher"}')
        self.chat(BATCH)
        self.chat(miss)
        summary = self.end(run)
        self.assertEqual(summary["bodies"], "s11.bodies.jsonl")
        self.assertEqual(self.lines("s11", ".bodies.jsonl"), [{"seq": 1, "body": BATCH}, {"seq": 2, "body": miss}])

    def test_a_batch_rule_fails_every_script_request(self):
        # S12
        run = self.script("s12", [{"contains": "alpha", "text": "first"}], default="fallback", fail=[{"kind": "batch", "action": "http500"}])
        statuses = [self.chat(body("sys", user))[0] for user in ("alpha", "other")]
        self.end(run)
        self.assertEqual(statuses, [500, 500])
        self.assertEqual([(l["action"], l["status"], l["hit"]) for l in self.lines("s12")], [("http500", 500, True)] * 2)

    def test_a_reply_rule_fails_only_that_reply(self):
        # S12b
        run = self.script("s12b", [{"contains": "alpha", "text": "first"}, {"contains": "beta", "text": "second"}],
                          fail=[{"kind": "batch", "reply": 1, "action": "http500"}])
        ok = self.chat(body("sys", "alpha"))
        failed = self.chat(body("sys", "beta"))
        self.end(run)
        self.assertEqual((ok[0], self.content(ok[1]), failed[0]), (200, "first", 500))
        self.assertEqual([(l["reply"], l["action"]) for l in self.lines("s12b")], [(0, None), (1, "http500")])

    def test_a_long_unbroken_text_streams_in_lines_under_go_scanner_cap(self):
        # r1 F1: one whitespace-free token, escaped to 6 (CJK) or 12 (non-BMP) bytes per character, is cut by size so
        # no `data:` line reaches Go's 1 MiB bufio.Scanner cap; the pieces still concatenate to the text.
        text = "\u6c49" * 150000 + "\U0001f600" * 50000
        run = self.script("r1f1", [{"contains": "q", "text": text}])
        status, _, data = self.raw(dict(body("sys", "q"), stream=True))
        self.end(run)
        self.assertEqual(status, 200)
        lines = [line for line in data.split(b"\n") if line.startswith(b"data:")]
        self.assertLess(max(len(line) for line in lines), 1024 * 1024)
        events = self.events(data)
        chunks = [json.loads(event) for event in events[:-1]]
        self.assertEqual((events[-1], self.text_of(chunks)), ("[DONE]", text))

    def test_a_body_line_is_one_strict_utf8_line(self):
        # r1 F2, F3: a lone surrogate and U+2028/U+0085/U+2029 are escaped in the body line only (not in the hash input).
        run = self.script("r1f2", [], default="x")
        odd = body("sys", "a\ud800b\u2028c\x85d\u2029e")
        self.chat(odd)
        self.chat(BATCH)
        self.end(run)
        text = Path(TMP, "t", "r1f2.bodies.jsonl").read_text(encoding="utf-8")
        self.assertEqual([json.loads(line) for line in text.splitlines()], [{"seq": 1, "body": odd}, {"seq": 2, "body": BATCH}])
        self.assertEqual(self.lines("r1f2")[0]["hash"], chat_stub.request_hash(odd))

    def test_a_bool_reply_rule_is_refused_at_begin(self):
        # r1 F4: JSON false/true would equal replies 0/1.
        for value in (False, True, "other", 1.0):
            with self.subTest(reply=value):
                status, reply = self.call("PUT", "/_run/r1f4", {"mode": "script", "replies": [{"contains": "a", "text": "b"}],
                                                                "fail": [{"kind": "batch", "reply": value, "action": "http500"}]})
                if status == 200:
                    self.end("r1f4")
                self.assertEqual((status, reply), (400, {"error": "fail"}))

    def test_a_rule_reply_matches_by_type(self):
        # r1 F4: the comparison itself does not let a bool rule match an index.
        run = chat_stub.Run("r1f4unit", "script", [{"kind": "batch", "reply": False, "action": "http500"},
                                                   {"kind": "batch", "reply": 1, "action": "error_text"}], None)
        run.log.close()
        run.bodies.close()
        self.assertEqual([run.action_for("batch", None, None, reply) for reply in (0, 1)], [None, "error_text"])


if __name__ == "__main__":
    unittest.main()
