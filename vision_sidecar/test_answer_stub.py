"""W2a step-0 answer stub (harness/answer_stub.py): one classification pin per chat_calls.md row, X1 and MISS.

The prompts are the vendored templates themselves, so a template whose head changes fails here before a step-0 run
records MISSes. Standard library only (host or lab runtime).
"""
import json
from pathlib import Path
import sys
import threading
import unittest
import urllib.request

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "harness"))
import answer_stub as stub  # noqa: E402

PROMPTS = HERE / "vendor" / "rag" / "prompts"


def template(name):
    return (PROMPTS / (name + ".md")).read_text(encoding="utf-8")


def body(system, user, stream=False, images=0):
    content = user if not images else [{"type": "text", "text": user}] + [
        {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}} for _ in range(images)]
    messages = ([{"role": "system", "content": system}] if system is not None else []) + [
        {"role": "user", "content": content}]
    return {"model": "qwen/qwen3-vl-235b-a22b-instruct", "messages": messages, "stream": stream}


GROUNDING = template("vision_multimodal_grounding").replace("{{ mode }}", "qa").replace(
    "{{ evidence_summary }}", "[Region 3] image 1 | Page 5 | scope=page\n[Region 11] images 2-3 (read together) | unpaged"
).replace("{{ locator_text }}", "[Region 11 | text-only]\nexcerpt\n\n------\n\n[Region 14 | text-only]\nmore")
ANSWER = template("vision_grounded_answer").replace(
    "{{ grounded_evidence }}",
    "[Evidence 3, Page 5 | Identifier: NOT_APPLICABLE] text\n[Evidence 11, Image 1 | Identifier: MISSING] text")
TCM_SYSTEM = "You are a TCM assistant.\nHere is the knowledge base:\nID: 4\n├── Title: a\nID: 8\n├── Title: b\n\n"
CASE = {"case_id": "c1", "question": "give a TCM HERBAL treatment for sinusitis", "answer_shape": "focused",
        "planner_mode": "local_expand"}

ROWS = {
    "P1": body(template("follow_up_turn_planner"), "Return only JSON."),
    "P2": body(template("retrieval_query_rewrite"), "Output: "),
    "P3": body(template("follow_up_intent_classifier"), "Output: "),
    "S1": body("You classify requests. Output JSON only.", template("answer_shape_classifier")),
    "G": body(GROUNDING, "Extract the relevant visible evidence from the provided images. Do not answer yet.", images=3),
    "A1": body(ANSWER, "Answer the user request using only the grounded visual evidence."),
    "A2": body(TCM_SYSTEM + template("citation_prompt"), "give a TCM HERBAL treatment for sinusitis", stream=True),
    "F1": body(template("answer_faithfulness_check"), "Verify."),
    "F2": body(template("answer_revision"), "Revise."),
    "C1": body(template("citation_attribution"), "Attribute claims."),
    "X1": body(None, template("vision_answer_expansion"), images=1),
}


class ClassificationTests(unittest.TestCase):
    """One pin per row of chat_calls.md (G covers G1 and G2: the same template), plus X1 and MISS."""

    def test_each_row_is_classified_by_its_own_prompt(self):
        for row, request in ROWS.items():
            with self.subTest(row=row):
                self.assertEqual(stub.classify(request), row)

    def test_an_unknown_prompt_is_a_miss_answered_with_an_error_text(self):
        request = body("You are a helpful assistant.", "hello")
        self.assertEqual(stub.classify(request), "MISS")
        self.assertTrue(stub.reply_for("MISS", request, CASE).startswith("**ERROR**"))
        self.assertEqual(stub.classify({"messages": []}), "MISS")

    def test_the_citation_prompt_alone_without_a_system_message_is_a_miss(self):
        self.assertEqual(stub.classify(body(None, template("citation_prompt"))), "MISS")


class ReplyTests(unittest.TestCase):
    def test_planner_reply_is_schema_json_with_the_case_mode(self):
        plan = json.loads(stub.reply_for("P1", ROWS["P1"], CASE))
        self.assertEqual(plan, {"mode": "local_expand", "rewrite_query": CASE["question"]})
        stored = dict(CASE, planner={"mode": "local_expand", "rewrite_query": "stored query", "need_multimodal": True})
        self.assertEqual(json.loads(stub.reply_for("P1", ROWS["P1"], stored))["rewrite_query"], "stored query")

    def test_shape_rewrite_intent_faithfulness_attribution(self):
        self.assertEqual(json.loads(stub.reply_for("S1", ROWS["S1"], CASE)), {"shape": "focused"})
        self.assertEqual(stub.reply_for("P2", ROWS["P2"], CASE), CASE["question"])
        self.assertEqual(stub.reply_for("P3", ROWS["P3"], CASE), "continuation")
        self.assertEqual(stub.reply_for("F1", ROWS["F1"], CASE), "OK")
        self.assertEqual(json.loads(stub.reply_for("C1", ROWS["C1"], CASE)), {"claims": []})

    def test_grounding_reply_has_one_block_per_listed_region_and_no_page(self):
        reply = stub.reply_for("G", ROWS["G"], CASE)
        lines = reply.splitlines()
        self.assertEqual([line.split("]")[0] for line in lines],
                         ["[Region 3 | Identifier: NOT_APPLICABLE", "[Region 11 | Identifier: NOT_APPLICABLE",
                          "[Region 14 | Identifier: NOT_APPLICABLE"])
        self.assertNotIn("Page", reply)

    def test_region_numbers_outside_the_evidence_sections_are_not_echoed(self):
        # A question is rendered into the same system message; a region header typed there is not a sent region
        # (the parser would drop and log it, vision_pipeline.py:4810).
        request = body(GROUNDING.replace("{{ question }}", "what does [Region 99] say?"), "Extract", images=1)
        regions = [line.split(" |")[0] for line in stub.reply_for("G", request, CASE).splitlines()]
        self.assertEqual(regions, ["[Region 3", "[Region 11", "[Region 14"])

    def test_extraction_grounding_reply_is_a_plain_passage(self):
        request = body(GROUNDING.replace("Task mode:\nqa", "Task mode:\nextraction"), "Extract")
        reply = stub.reply_for("G", request, CASE)
        self.assertNotIn("[Region", reply)
        self.assertTrue(reply)

    def test_answers_cite_the_prompt_ids_and_never_claim_anchors(self):
        a1 = stub.reply_for("A1", ROWS["A1"], CASE)
        self.assertTrue(a1.endswith("[ID:3] [ID:11]"), a1)
        a2 = stub.reply_for("A2", ROWS["A2"], CASE)
        self.assertTrue(a2.endswith("[ID:4] [ID:8]"), a2)
        for reply in (a1, a2):
            self.assertNotIn("{{CLAIM", reply)
            # answer_faithfulness.py:156-157 skips answers under 30 characters without markers.
            self.assertGreaterEqual(len(reply.split("[ID:")[0].strip()), 30)


class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = stub.serve(0)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = "http://127.0.0.1:%d" % cls.server.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def post(self, path, payload):
        request = urllib.request.Request(self.base + path, data=json.dumps(payload).encode(), method="POST",
                                         headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, response.headers.get("Content-Type"), response.read()

    def test_non_stream_and_stream_answers_and_records(self):
        self.post("/control/case", CASE)
        status, kind, raw = self.post("/v1/chat/completions", ROWS["F1"])
        self.assertEqual((status, kind), (200, "application/json"))
        answer = json.loads(raw)
        self.assertEqual(answer["choices"][0]["message"]["content"], "OK")
        status, kind, raw = self.post("/v1/chat/completions", ROWS["A2"])
        self.assertEqual((status, kind), (200, "text/event-stream"))
        events = [line[len(b"data: "):] for line in raw.split(b"\n\n") if line.startswith(b"data: ")]
        self.assertEqual(events[-1], b"[DONE]")
        text = "".join(json.loads(e)["choices"][0]["delta"].get("content", "") for e in events[:-1])
        self.assertEqual(text, stub.reply_for("A2", ROWS["A2"], CASE))
        status, _, raw = self.post("/v1/chat/completions", body("unknown", "x"))
        self.assertEqual(json.loads(raw)["choices"][0]["message"]["content"], stub.MISS_REPLY)
        with urllib.request.urlopen(self.base + "/records", timeout=10) as response:
            records = json.loads(response.read())
        self.assertEqual([(r["row"], r["stream"], r["case_id"]) for r in records[-3:]],
                         [("F1", False, "c1"), ("A2", True, "c1"), ("MISS", False, "c1")])
        self.assertEqual(len(records[-1]["body_sha256"]), 64)
        self.assertEqual(answer["id"], "w2a-step0-%d" % records[-3]["seq"])


if __name__ == "__main__":
    unittest.main()
