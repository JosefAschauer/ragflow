"""Index-mode boundary units (no fork imports, no network)."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import unittest

import canonical as c
import canonical_index as ci


def request():
    chunk = dict(id="89ec5e71634ee480", doc_id="doc", kb_id="kb", content_with_weight="text")
    return dict(schema=ci.SCHEMA, request_id="idx-1", profile=ci.PROFILE,
                scope=dict(tenant_id="tenant", kb_id="kb", doc_id="doc", generation="1"),
                task=dict(id="task", tenant_id="tenant", kb_id="kb", doc_id="doc", parser_id="naive"),
                chunks=[chunk], collection="ragflow_tenant", source=None, object_keys=None, vision_model_config=None,
                model_config=dict(llm_factory="HuggingFace", llm_name="jinaai/jina-embeddings-v4",
                                  model_type="embedding", api_base="http://model-egress:18080", max_tokens=4096),
                embedding_batch_size=16, doc_bulk_size=4, gateway_url="http://forkindex:18090")


def encode(value):
    return json.dumps(value).encode()


class IndexBoundaryTests(unittest.TestCase):
    def test_valid_request(self):
        parsed, binary = ci.read_index_request(encode(request()))
        self.assertIsNone(binary)
        self.assertEqual(parsed["collection"], "ragflow_tenant")
        self.assertEqual(ci.endpoints(parsed), [("forkindex", 18090), ("model-egress", 18080)])

    def test_rejections(self):
        mutations = {
            "collection": lambda r: r.update(collection="ragflow_other"),
            "collection ": lambda r: r.update(collection="ragflow_tenant_vision"),
            "chunk_scope": lambda r: r["chunks"][0].update(doc_id="foreign"),
            "delimiter_child": lambda r: r["chunks"][0].update(mom_with_weight="p"),
            "task_scope": lambda r: r["task"].update(kb_id="foreign"),
            "model_config": lambda r: r["model_config"].update(api_key="inline-secret"),
            "embedding_batch_size": lambda r: r.update(embedding_batch_size=0),
            "gateway_url": lambda r: r.update(gateway_url="https://forkindex/x"),
            "envelope_fields": lambda r: r.update(extra=True),
            "schema_profile": lambda r: r.update(schema="fork-canonical.v2"),
        }
        for code, mutate in mutations.items():
            req = copy.deepcopy(request())
            mutate(req)
            with self.subTest(code=code), self.assertRaisesRegex(c.BoundaryError, code.strip()):
                ci.read_index_request(encode(req))

    def test_model_endpoint_must_be_plain_http_host(self):
        req = request()
        req["model_config"]["api_base"] = "file:///etc/passwd"
        with self.assertRaisesRegex(c.BoundaryError, "model_endpoint"):
            ci.endpoints(ci.read_index_request(encode(req))[0])

    def test_embedding_events_record_without_changing_results(self):
        class Model:
            def encode(self, texts):
                if len(texts) > 2:
                    raise RuntimeError("oom")
                return [[1.0]] * len(texts), 7
        model = Model()
        events = ci.EmbeddingEvents(model)
        self.assertEqual(model.encode(["a", "b"]), ([[1.0], [1.0]], 7))
        with self.assertRaises(RuntimeError):
            model.encode(["a", "b", "c"])
        self.assertEqual(events.events, [{"texts": 2, "outcome": "ok"}, {"texts": 3, "outcome": "RuntimeError"}])

    def test_result_shape(self):
        out = json.loads(ci.serialize_index_result(request(), {"token_count": 5, "vector_size": 2048, "chunk_count": 1,
                                                               "embedding_events": []}, []))
        self.assertEqual(out["accounting"], {"token_count": 5, "chunk_count": 1, "duration": 0})
        self.assertNotIn("executed", out)
        with self.assertRaises(c.BoundaryError):
            ci.serialize_index_result(request(), {"token_count": -1, "vector_size": 1, "chunk_count": 1,
                                                  "embedding_events": []}, [])

    def test_endpoint_allowlist_admits_only_resolved_trusted_endpoints(self):
        script = """
import socket, sys
sys.path.insert(0, sys.argv[1])
import canonical, canonical_bootstrap as b
listener = socket.socket(); listener.bind(("127.0.0.1", 0)); listener.listen(4)
other = socket.socket(); other.bind(("127.0.0.1", 0)); other.listen(4)
port, other_port = listener.getsockname()[1], other.getsockname()[1]
sys.addaudithook(b.audit)
assert b.allow_endpoint("localhost", port)
socket.create_connection(("localhost", port), timeout=2).close()
for target in (("127.0.0.1", other_port), ("localhost", other_port)):
    try:
        socket.create_connection(target, timeout=2)
    except canonical.SideEffectDenied:
        pass
    else:
        raise AssertionError("connection outside the allowlist: %r" % (target,))
try:
    socket.getaddrinfo("example.com", 80)
except canonical.SideEffectDenied:
    pass
else:
    raise AssertionError("resolution outside the allowlist")
"""
        process = subprocess.run([sys.executable, "-B", "-c", script, str(Path(c.__file__).parent)],
                                 capture_output=True, timeout=20)
        self.assertEqual(process.returncode, 0, process.stderr.decode())


if __name__ == "__main__":
    unittest.main()
