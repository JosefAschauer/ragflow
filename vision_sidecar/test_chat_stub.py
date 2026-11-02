"""Gate T chat stub (harness/chat_stub.py): hashing, strict misses, failure rules, run scoping. Standard library only."""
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
                   chat_stub.request_hash(LEVELS_BODY): {"kind": "levels", "first_chunk": None, "answer": chat_stub.answer_for(LEVELS_BODY, sh)}}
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

    def test_hit_serves_the_scripted_answer(self):
        run = self.run_of("hit", {"fixtures": ["t"]})
        status, reply = self.chat(BATCH)
        summary = self.end(run)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(reply["choices"][0]["message"]["content"]), [{"title": "Chapter One Intro", "chunk_id": "3"}, {"title": "-1", "chunk_id": "4"}])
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


if __name__ == "__main__":
    unittest.main()
