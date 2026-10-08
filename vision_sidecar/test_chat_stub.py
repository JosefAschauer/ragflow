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

    def test_only_one_run_at_a_time(self):
        run = self.run_of("one")
        self.assertEqual(self.call("PUT", "/_run/two", {})[0], 409)
        self.end(run)


if __name__ == "__main__":
    unittest.main()
