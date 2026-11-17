"""Unit 7b: the HuggingFace jina runtime /embed contract, Go side and fork side.

testdata/hf_runtime_embed_golden.json is read by the Go driver test (internal/entity/models/
huggingface_runtime_test.go) and here: the vendored should_use_remote_huggingface_runtime answers every predicate
cell, and HuggingFaceRetrievalRuntimeClient sends every case's request (compared as decoded JSON) with its
Authorization header and returns its vectors and token count. requests.post is replaced; nothing leaves the
process. Needs the lab interpreter (numpy, PIL, requests): run in the lab-image unittest suite."""
import json
from pathlib import Path
import sys
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
GOLDEN = HERE / "testdata" / "hf_runtime_embed_golden.json"
LAB_RUNTIME = Path(sys.prefix).resolve() == Path("/lab-python") and Path("/lab-assets").is_dir()
BASE_URL = "http://rt:18080"


class _Response:
    def __init__(self, payload):
        self._payload = payload
        self.status_code = 200

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


@unittest.skipUnless(LAB_RUNTIME, "the vendored fork imports only in the lab runtime")
class HFRuntimeEmbedGoldenTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from canonical_bootstrap import write_inert_config
        from lab_imports import activate
        write_inert_config()
        activate(resource_base="/lab-assets")
        from rag.llm import huggingface_retrieval_runtime
        cls.runtime = huggingface_retrieval_runtime
        cls.golden = json.loads(GOLDEN.read_text(encoding="utf-8"))

    def test_predicate_cells(self):
        cells = self.golden["predicate"]
        self.assertEqual(len(cells), 6)
        for cell in cells:
            with self.subTest(pins=cell["pins"]):
                got = self.runtime.should_use_remote_huggingface_runtime(
                    cell["profile"], model_name=cell["model"], base_url=cell["base_url"])
                self.assertIs(got, cell["use"])

    def test_cases(self):
        cases = self.golden["cases"]
        self.assertEqual(len(cases), 6)
        for case in cases:
            with self.subTest(case=case["name"]):
                client = self.runtime.HuggingFaceRetrievalRuntimeClient(
                    key=case["key"], model_name=case.get("model", self.golden["model"]), base_url=BASE_URL)
                with mock.patch.object(self.runtime.requests, "post", return_value=_Response(case["response"])) as post:
                    if case["query"]:
                        self.assertEqual(len(case["texts"]), 1)
                        vector, tokens = client.encode_text_query(case["texts"][0])
                        vectors = [vector]
                    else:
                        vectors, tokens = client.encode_texts(case["texts"], mode="passage")
                self.assertEqual(post.call_count, 1)
                args, kwargs = post.call_args
                self.assertEqual(args, (BASE_URL + "/embed",))
                self.assertEqual(json.loads(json.dumps(kwargs["json"])), case["request"])
                self.assertEqual(kwargs["headers"].get("Authorization"), case["authorization"])
                want = case["response"]["data"]
                self.assertEqual(len(vectors), len(want))
                for got, expected in zip(vectors, want):
                    self.assertEqual(len(got), self.golden["dimension"])
                    self.assertEqual([float(x) for x in got], expected)
                self.assertEqual(tokens, case["tokens"])


if __name__ == "__main__":
    unittest.main()
