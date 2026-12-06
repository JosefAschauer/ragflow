"""Index-mode boundary units (no fork imports, no network)."""
import copy
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import subprocess
import sys
import threading
import unittest

import canonical as c
import canonical_bootstrap as cb
import canonical_index as ci


# The task row's vision generation stamp (P-RC267 U4): N != 0, so a dropped or defaulted value cannot pass as 0.
VISION_GENERATION = 17


def request():
    chunk = dict(id="89ec5e71634ee480", doc_id="doc", kb_id="kb", content_with_weight="text")
    return dict(schema=ci.SCHEMA, request_id="idx-1", profile=ci.PROFILE,
                scope=dict(tenant_id="tenant", kb_id="kb", doc_id="doc", generation="1"),
                task=dict(id="task", tenant_id="tenant", kb_id="kb", doc_id="doc", parser_id="naive",
                          vision_generation=VISION_GENERATION),
                chunks=[chunk], collection="ragflow_tenant", source=None, object_keys=None, vision_model_config=None,
                chat_model_config=None,
                model_config=dict(llm_factory="HuggingFace", llm_name="jinaai/jina-embeddings-v4",
                                  model_type="embedding", api_base="http://model-egress:18080", max_tokens=4096),
                embedding_batch_size=16, doc_bulk_size=4, gateway_url="http://forkindex:18090",
                settings={"qdrant": dict(cb.QDRANT_TEXT_SPARSE)})


# Production's text sparse triple, spelled out (ragflow_test /ragflow/conf/service_conf.yaml:51-53).
PRODUCTION_TRIPLE = {"sparse_model": "token", "sparse_vocab_size": 4294967296, "text_index_tokenizer": "multilingual"}


def settings_refusals():
    """Every "settings" value both modes refuse (Gate SV-c): anything but exactly {"qdrant": production's triple}."""
    triple = PRODUCTION_TRIPLE
    other = [dict(triple, sparse_model=value) for value in ("", "builtin", "bm25", "Token", " token")]
    other += [dict(triple, sparse_vocab_size=value) for value in (2 ** 31, 2 ** 32 + 1, float(2 ** 32), "4294967296", True)]
    other += [dict(triple, text_index_tokenizer=value) for value in ("word", "prefix", "whitespace", "Multilingual", None)]
    other += [{k: v for k, v in triple.items() if k != key} for key in triple] + [dict(triple, extra=1), {}, None, []]
    return [({}, "envelope_fields"), (None, "envelope_fields"), ({"qdrant": dict(triple), "extra": 1}, "envelope_fields"),
            ({"QDRANT": dict(triple)}, "envelope_fields")] + [({"qdrant": value}, "qdrant_settings") for value in other]


def encode(value):
    return json.dumps(value).encode()


class TextSparseSettingsTests(unittest.TestCase):
    """One constant and one validator for the triple, used by index mode and query mode (Gate SV-c)."""

    def test_the_constant_is_productions_triple(self):
        self.assertEqual(cb.QDRANT_TEXT_SPARSE, PRODUCTION_TRIPLE)
        self.assertEqual({k: type(v) for k, v in cb.QDRANT_TEXT_SPARSE.items()},
                         {"sparse_model": str, "sparse_vocab_size": int, "text_index_tokenizer": str})

    def test_go_sends_the_triple_in_the_index_request(self):
        # The Go runner's request (fork_sidecar.qdrant_text_sparse defaults, written by forkrun's golden tests).
        for name in ("go_toc_index_request.json", "go_vision_index_request.json"):
            golden = json.loads((Path(__file__).resolve().parent / "testdata" / name).read_text(encoding="utf-8"))
            self.assertEqual(golden["settings"], {"qdrant": PRODUCTION_TRIPLE}, name)

    def test_go_index_requests_carry_the_runs_generation(self):
        # P-RC267 U4 (Q2): Go records both index requests at vision generation 17 (forkrun wireGeneration); the reader
        # admits each and reads the task's stamp.
        for name in ("go_toc_index_request.json", "go_vision_index_request.json"):
            blob = (Path(__file__).resolve().parent / "testdata" / name).read_bytes()
            self.assertEqual(ci.read_index_request(blob)[0]["task"]["vision_generation"], 17, name)

    def test_index_mode_admits_only_the_triple(self):
        parsed, _ = ci.read_index_request(encode(request()))
        self.assertEqual(parsed["settings"], {"qdrant": PRODUCTION_TRIPLE})
        for value, code in settings_refusals():
            req = request()
            req["settings"] = value
            with self.subTest(settings=value), self.assertRaisesRegex(c.BoundaryError, "^%s$" % code):
                ci.read_index_request(encode(req))
        req = request()
        del req["settings"]
        with self.assertRaisesRegex(c.BoundaryError, "^envelope_fields$"):
            ci.read_index_request(encode(req))

    def test_query_mode_admits_only_the_triple(self):
        import canonical_query as cq
        frame = {"type": "start", "gateway_url": "http://127.0.0.1:9384", "allow": [["127.0.0.1", 9384]]}
        self.assertEqual(cq.read_start(dict(frame, settings={"qdrant": dict(PRODUCTION_TRIPLE)}))["qdrant"], PRODUCTION_TRIPLE)
        for value, code in settings_refusals():
            with self.subTest(settings=value), self.assertRaisesRegex(c.BoundaryError, "^%s$" % code):
                cq.read_start(dict(frame, settings=value))

    def test_both_modes_call_the_one_validator(self):
        import canonical_query as cq
        calls = []
        original = cb.read_settings

        def recording(value):
            calls.append(value)
            return original(value)
        cb.read_settings = recording
        try:
            ci.read_index_request(encode(request()))
            cq.read_start({"type": "start", "gateway_url": "http://127.0.0.1:9384", "allow": [["127.0.0.1", 9384]],
                           "settings": {"qdrant": dict(PRODUCTION_TRIPLE)}})
        finally:
            cb.read_settings = original
        self.assertEqual(calls, [{"qdrant": PRODUCTION_TRIPLE}] * 2)
        source = "\n".join((Path(__file__).resolve().parent / name).read_text(encoding="utf-8")
                           for name in ("canonical_index.py", "canonical_query.py"))
        self.assertNotIn("sparse_vocab_size", source)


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

    def test_the_tasks_vision_generation_is_required(self):
        # P-RC267 U4 (Q3): the stamp the fork's writers name the vision collection from; absent or bad is refused by
        # name before any side effect (the open task set admits any other extra key).
        self.assertEqual(ci.read_index_request(encode(request()))[0]["task"]["vision_generation"], VISION_GENERATION)
        for name, value in (("absent", None), ("null", "null"), ("a bool", True), ("a string", "17"), ("a float", 17.0),
                            ("negative", -1), ("above the column", 2 ** 31)):
            req = request()
            if value is None:
                del req["task"]["vision_generation"]
            else:
                req["task"]["vision_generation"] = None if value == "null" else value
            with self.subTest(name), self.assertRaisesRegex(c.BoundaryError, "^task_vision_generation$"):
                ci.read_index_request(encode(req))
        for value in (0, 2 ** 31 - 1):
            req = request()
            req["task"]["vision_generation"] = value
            self.assertEqual(ci.read_index_request(encode(req))[0]["task"]["vision_generation"], value)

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

    def test_endpoint_allowlist_admits_a_name_httpx_resolves_as_bytes(self):
        script = """
import asyncio, socket, sys, threading, http.server
sys.path.insert(0, sys.argv[1])
import httpx, canonical, canonical_bootstrap as b
class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.send_header("Content-Length", "2"); self.end_headers(); self.wfile.write(b"ok")
    def log_message(self, *args): pass
server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
threading.Thread(target=server.serve_forever, daemon=True).start()
port = server.server_address[1]
seen = []
def spy(event, args):
    if event == "socket.getaddrinfo":
        seen.append(args[0])
sys.addaudithook(spy)
sys.addaudithook(b.audit)
assert b.allow_endpoint("localhost", port)
async def get(url):
    async with httpx.AsyncClient(timeout=5) as client:
        return (await client.get(url)).text
assert asyncio.run(get("http://localhost:%d/" % port)) == "ok"
assert any(isinstance(host, bytes) for host in seen), seen
for url in ("http://localhost.:%d/" % port, "http://localhost:%d/" % (port + 1), "http://example.com/"):
    try:
        asyncio.run(get(url))
    except canonical.SideEffectDenied:
        pass
    else:
        raise AssertionError("bytes host outside the allowlist was admitted: " + url)
b.audit("socket.connect", (None, (b"127.0.0.1", port)))
for denied in ((b"127.0.0.1", port + 1), (b"\\xff", port)):
    try:
        b.audit("socket.connect", (None, denied))
    except canonical.SideEffectDenied:
        pass
    else:
        raise AssertionError("bytes connect target outside the allowlist: %r" % (denied,))
assert b._host(b"\\xff") is None and b._host(b"a") == "a" and b._host(3) is None
"""
        process = subprocess.run([sys.executable, "-B", "-c", script, str(Path(c.__file__).parent)],
                                 capture_output=True, timeout=30)
        self.assertEqual(process.returncode, 0, process.stderr.decode())


    def test_audit_hook_decides_datagram_and_name_lookup_events(self):
        script = """
import socket, sys
sys.path.insert(0, sys.argv[1])
import canonical, canonical_bootstrap as b
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
def denied(event, *args):
    try:
        b.audit(event, args)
    except canonical.SideEffectDenied:
        return True
    return False
for event in ("socket.sendto", "socket.sendmsg"):
    assert denied(event, s, ("127.0.0.1", 9)), event
    assert denied(event, s, None), event
    assert denied(event, s, "/tmp/x"), event
for event in ("socket.gethostbyname", "socket.gethostbyaddr"):
    assert denied(event, "localhost"), event
assert denied("socket.getnameinfo", ("127.0.0.1", 80))
b._RESOLVE_ALLOW.add(("trusted.example", 443))
b._CONNECT_ALLOW.add(("127.0.0.1", 9))
for event in ("socket.sendto", "socket.sendmsg"):
    assert not denied(event, s, ("127.0.0.1", 9)), event
    assert not denied(event, s, (b"127.0.0.1", 9)), event
    assert not denied(event, s, ("127.0.0.1", 9, 0, 0)), event
    assert denied(event, s, ("127.0.0.1", 10)), event
    assert denied(event, s, ("127.0.0.2", 9)), event
    assert denied(event, s, (b"\\xff", 9)), event
    assert denied(event, s, None), event
assert not denied("socket.gethostbyname", "trusted.example")
assert not denied("socket.gethostbyname", b"trusted.example")
assert denied("socket.gethostbyname", "other.example")
assert denied("socket.gethostbyname", "trusted.example.")
assert denied("socket.gethostbyname", b"\\xff")
assert denied("socket.gethostbyaddr", "trusted.example")
assert denied("socket.gethostbyaddr", "127.0.0.1")
assert denied("socket.getnameinfo", ("127.0.0.1", 9))
"""
        process = subprocess.run([sys.executable, "-B", "-c", script, str(Path(c.__file__).parent)],
                                 capture_output=True, timeout=30)
        self.assertEqual(process.returncode, 0, process.stderr.decode())


class ConnectedSendmsgTests(unittest.TestCase):
    """socket.sendmsg with address None (asyncio's selector transport writing queued buffers): admitted only when the
    socket's current peer is connect-admitted (w2a/paid/sendmsg_fix_design.md, W2a step 1 run 1)."""

    def run_script(self, script, timeout=60):
        process = subprocess.run([sys.executable, "-B", "-c", script, str(Path(c.__file__).parent)],
                                 capture_output=True, timeout=timeout)
        self.assertEqual(process.returncode, 0, process.stderr.decode()[-3000:])
        out = process.stdout.decode()
        if out.startswith("skip"):
            self.skipTest(out.strip())
        return out

    def test_the_peer_decides(self):
        self.run_script("""
import socket, sys
sys.path.insert(0, sys.argv[1])
import canonical, canonical_bootstrap as b
def denied(sock):
    try:
        b.audit("socket.sendmsg", (sock, None))
    except canonical.SideEffectDenied:
        return True
    return False
listener = socket.create_server(("127.0.0.1", 0))
port = listener.getsockname()[1]
tcp = socket.create_connection(("127.0.0.1", port))
assert denied(tcp)                                   # connected, peer not admitted
b._CONNECT_ALLOW.add(("127.0.0.1", port))
assert not denied(tcp)                               # connected, peer admitted
assert denied(socket.socket())                       # unconnected TCP
udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
assert denied(udp)                                   # unconnected UDP
udp.connect(("127.0.0.1", port))
assert not denied(udp)                               # connected UDP to an admitted peer
left, right = socket.socketpair()
assert denied(left)                                  # AF_UNIX peer is not an (IP, port)
assert denied(object())                              # not a socket
class Lying(socket.socket):
    def getpeername(self):
        return ("127.0.0.1", port)
assert denied(Lying())                               # a Python override is never consulted
closed = socket.create_connection(("127.0.0.1", port))
closed.close()
assert denied(closed)                                # closed socket
b._CONNECT_ALLOW.discard(("127.0.0.1", port))
assert denied(tcp) and denied(udp)                   # the same sockets once the peer is no longer admitted
""")

    def test_a_reset_connection_is_denied(self):
        self.run_script("""
import socket, struct, sys, time
sys.path.insert(0, sys.argv[1])
import canonical, canonical_bootstrap as b
listener = socket.create_server(("127.0.0.1", 0))
port = listener.getsockname()[1]
b._CONNECT_ALLOW.add(("127.0.0.1", port))
client = socket.create_connection(("127.0.0.1", port))
accepted, _ = listener.accept()
accepted.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
accepted.close()
time.sleep(0.2)
try:
    client.recv(1)
except ConnectionResetError:
    pass
try:
    b.audit("socket.sendmsg", (client, None))
except canonical.SideEffectDenied:
    print("denied")
else:
    raise AssertionError("a reset socket was admitted")
""")

    def test_an_ipv6_peer(self):
        out = self.run_script("""
import socket, sys
sys.path.insert(0, sys.argv[1])
import canonical, canonical_bootstrap as b
try:
    listener = socket.create_server(("::1", 0), family=socket.AF_INET6)
except OSError:
    print("skip: no ::1")
    raise SystemExit(0)
port = listener.getsockname()[1]
client = socket.create_connection(("::1", port))
b._CONNECT_ALLOW.add(("::1", port))
b.audit("socket.sendmsg", (client, None))
b._CONNECT_ALLOW.discard(("::1", port))
try:
    b.audit("socket.sendmsg", (client, None))
except canonical.SideEffectDenied:
    print("ok")
else:
    raise AssertionError("a non-admitted IPv6 peer was admitted")
""")
        self.assertEqual(out.strip(), "ok")

    def test_asyncio_writes_queued_buffers_to_an_admitted_peer_under_the_hook(self):
        """The path that failed in step 1: the transport's write callback sends the rest with sendmsg(None)."""
        out = self.run_script("""
import asyncio, socket, sys, threading, time
from asyncio import selector_events
sys.path.insert(0, sys.argv[1])
import canonical, canonical_bootstrap as b
if not getattr(selector_events, "_HAS_SENDMSG", False):
    print("skip: no sendmsg write path")
    raise SystemExit(0)
TOTAL = 8 * 1024 * 1024
received = []
def serve(listener, delay):
    conn, _ = listener.accept()
    time.sleep(delay)                                # let the client's send buffer fill: the rest is queued
    got = 0
    while got < TOTAL:
        data = conn.recv(1 << 20)
        if not data:
            break
        got += len(data)
    received.append(got)
    conn.close()
listener = socket.create_server(("127.0.0.1", 0))
listener.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
port = listener.getsockname()[1]
server = threading.Thread(target=serve, args=(listener, 0.5), daemon=True)
server.start()
events = []
loop = asyncio.new_event_loop()
def spy(event, args):
    if event == "socket.sendmsg":
        events.append(args[1])
sys.addaudithook(spy)
sys.addaudithook(b.audit)
b._RESOLVE_ALLOW.add(("127.0.0.1", port))
b._CONNECT_ALLOW.add(("127.0.0.1", port))
async def send():
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(b"x" * (TOTAL // 2))
    writer.writelines([b"y" * (TOTAL // 4), b"z" * (TOTAL // 4)])
    ready = writer.transport._write_ready
    await writer.drain()
    writer.close()
    await writer.wait_closed()
    return getattr(ready, "__name__", "")
name = loop.run_until_complete(send())
server.join(timeout=30)
assert received == [TOTAL], received
assert None in events, events[:5]
print("write_ready", name, "sendmsg_none", events.count(None))
""")
        self.assertIn("write_ready _write_sendmsg", out)

    def test_a_peer_outside_the_allowlist_still_cannot_connect(self):
        self.run_script("""
import asyncio, socket, sys
sys.path.insert(0, sys.argv[1])
import canonical, canonical_bootstrap as b
listener = socket.create_server(("127.0.0.1", 0))
port = listener.getsockname()[1]
loop = asyncio.new_event_loop()
sys.addaudithook(b.audit)
b._RESOLVE_ALLOW.add(("127.0.0.1", port))
async def go():
    await asyncio.open_connection("127.0.0.1", port)
try:
    loop.run_until_complete(go())
except canonical.SideEffectDenied:
    print("denied")
else:
    raise AssertionError("connect to a non-admitted peer succeeded")
""")

    def test_the_openai_client_sends_a_large_body_under_the_hook(self):
        """The real client stack (openai -> httpx -> anyio -> asyncio) with a request body larger than the socket
        buffers, under the hook, to a loopback server that reads late: the free reproduction of step 1's trigger."""
        out = self.run_script("""
import json, socket, sys, threading, time
from http.server import BaseHTTPRequestHandler, HTTPServer
sys.path.insert(0, sys.argv[1])
import canonical, canonical_bootstrap as b
from asyncio import selector_events
if not getattr(selector_events, "_HAS_SENDMSG", False):
    print("skip: no sendmsg write path")
    raise SystemExit(0)
try:
    import asyncio, httpx, openai
except ImportError:
    print("skip: no openai")
    raise SystemExit(0)
REPLY = json.dumps({"id": "gen-local", "object": "chat.completion", "created": 1, "model": "m",
                    "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "OK"}}],
                    "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}).encode()
class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *args):
        pass
    def do_POST(self):
        time.sleep(0.5)                              # read late: the client's send buffer fills, the rest is queued
        self.rfile.read(int(self.headers["Content-Length"]))
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(REPLY)))
        self.end_headers()
        self.wfile.write(REPLY)
class Server(HTTPServer):
    def server_bind(self):
        self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
        super().server_bind()
server = Server(("127.0.0.1", 0), Handler)
port = server.server_address[1]
threading.Thread(target=server.serve_forever, daemon=True).start()
client = openai.AsyncOpenAI(api_key="k", base_url="http://127.0.0.1:%d/v1" % port, max_retries=0)
loop = asyncio.new_event_loop()
async def ask(size):
    return await client.chat.completions.create(model="m", messages=[{"role": "user", "content": "q" * size}])
loop.run_until_complete(ask(10))                     # lazy imports and pools before the hook (it denies reads)
events = []
def spy(event, args):
    if event == "socket.sendmsg":
        events.append(args[1])
sys.addaudithook(spy)
sys.addaudithook(b.audit)
b._RESOLVE_ALLOW.add(("127.0.0.1", port))
b._CONNECT_ALLOW.add(("127.0.0.1", port))
result = loop.run_until_complete(ask(6 * 1024 * 1024))
assert result.id == "gen-local", result
assert None in events, events[:5]
print("ok", events.count(None))
""", timeout=120)
        self.assertTrue(out.startswith("ok"), out)


class CreditLedgerTests(unittest.TestCase):
    """credit_task_chunks for one attempt: the fork's per-phase difference semantics
    (document_service.py:1230-1253) with the scope and phase refusals around it."""

    def ledger(self):
        return ci.CreditLedger(request())

    def credit(self, ledger, *args, **kwargs):
        return ledger.credit("task", "doc", "kb", *args, **kwargs)

    def test_returns_the_difference_to_the_phase_total(self):
        ledger = self.ledger()
        self.assertEqual((1, 0), self.credit(ledger, "toc", 1, 0))
        # A repeated credit of the same work is nothing new (a redelivered TOC counts once).
        self.assertEqual((0, 0), self.credit(ledger, "toc", 1, 0))
        # The call sets the phase total; it never adds to it, and it may lower it.
        self.assertEqual((2, 5), self.credit(ledger, "toc", 3, 5))
        self.assertEqual((-2, -5), self.credit(ledger, "toc", 1, 0))
        self.assertEqual({"toc": {"chunk_num": 1, "token_num": 0}}, ledger.report())

    def test_nothing_is_reported_until_something_is_credited(self):
        ledger = self.ledger()
        self.assertEqual({}, ledger.totals)
        self.assertEqual((0, 0), self.credit(ledger, "toc", 0, 0))
        self.assertEqual({"toc": {"chunk_num": 0, "token_num": 0}}, ledger.report())

    def test_attempts_do_not_share_credit(self):
        first, second = self.ledger(), self.ledger()
        self.credit(first, "toc", 1, 0)
        self.assertEqual((1, 0), self.credit(second, "toc", 1, 0))

    def test_refuses_phases_the_path_does_not_use(self):
        for phase in ("chunking", "raptor", "", "TOC", "toc ", None, 1):
            with self.subTest(phase=phase), self.assertRaisesRegex(c.SideEffectDenied, "^credit_phase$"):
                self.credit(self.ledger(), phase, 1, 0)

    def test_refuses_foreign_ids(self):
        ledger = self.ledger()
        for ids in (("other", "doc", "kb"), ("task", "other", "kb"), ("task", "doc", "other")):
            with self.subTest(ids=ids), self.assertRaises(c.SideEffectDenied):
                ledger.credit(*ids, "toc", 1, 0)
        self.assertEqual({}, ledger.totals)

    def test_refuses_malformed_values(self):
        for args in ((True, 0), (1, False), (-1, 0), (0, -1), (1.0, 0), ("1", 0), (None, 0), (1, 0, -1), (1, 0, float("inf")),
                     (1, 0, True), (1, 0, "1")):
            with self.subTest(args=args), self.assertRaisesRegex(c.SideEffectDenied, "^credit_value$"):
                self.credit(self.ledger(), "toc", *args)

    def test_result_carries_the_totals_and_rejects_anything_else(self):
        outcome = {"token_count": 5, "vector_size": 2048, "chunk_count": 1, "embedding_events": []}
        good = {"toc": {"chunk_num": 1, "token_num": 0}}
        out = json.loads(ci.serialize_index_result(request(), dict(outcome, credit=good), []))
        self.assertEqual(good, out["credit"])
        self.assertNotIn("credit", json.loads(ci.serialize_index_result(request(), outcome, [])))
        for name, credit in {"empty": {}, "phase": {"raptor": good["toc"]}, "extra field": {"toc": dict(good["toc"], duration=0)},
                             "missing field": {"toc": {"chunk_num": 1}}, "negative": {"toc": {"chunk_num": -1, "token_num": 0}},
                             "boolean": {"toc": {"chunk_num": True, "token_num": 0}}, "not a dict": {"toc": [1, 0]},
                             "list": [good]}.items():
            with self.subTest(name), self.assertRaisesRegex(c.BoundaryError, "^credit$"):
                ci.serialize_index_result(request(), dict(outcome, credit=credit), [])


class CheckpointHandler(BaseHTTPRequestHandler):
    seen = []
    status = 200
    reply = b'{"chunk_ids":"a b"}'

    def do_GET(self):
        CheckpointHandler.seen.append(self.path)
        self.send_response(CheckpointHandler.status)
        self.send_header("Content-Length", str(len(CheckpointHandler.reply)))
        self.end_headers()
        self.wfile.write(CheckpointHandler.reply)

    def log_message(self, *args):
        pass


class GatewayCheckpointReadTests(unittest.TestCase):
    def setUp(self):
        CheckpointHandler.seen, CheckpointHandler.status, CheckpointHandler.reply = [], 200, b'{"chunk_ids":"a b"}'
        self.server = HTTPServer(("127.0.0.1", 0), CheckpointHandler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.gateway = ci.Gateway("http://127.0.0.1:%d" % self.server.server_port)

    def test_reads_the_attempts_ids_by_task_id(self):
        self.assertEqual("a b", self.gateway.chunk_ids("task"))
        self.assertEqual(["/task/chunk_ids?task_id=task"], CheckpointHandler.seen)

    def test_null_is_none_and_the_id_is_quoted(self):
        CheckpointHandler.reply = b'{"chunk_ids":null}'
        self.assertIsNone(self.gateway.chunk_ids("t&x=1"))
        self.assertEqual(["/task/chunk_ids?task_id=t%26x%3D1"], CheckpointHandler.seen)

    def test_refusals_and_odd_replies_fail_closed(self):
        CheckpointHandler.status = 403
        with self.assertRaisesRegex(c.SideEffectDenied, "gateway_refused"):
            self.gateway.chunk_ids("task")
        CheckpointHandler.status, CheckpointHandler.reply = 200, b'{"chunk_ids":["a"]}'
        with self.assertRaisesRegex(c.SideEffectDenied, "gateway_refused"):
            self.gateway.chunk_ids("task")


class ExtrasChunkKeysTests(unittest.TestCase):
    """P-PARSERS T2 W9 (the index reader's half): a chunk carrying the LLM extras' keys reaches index mode as it is;
    read_index_request holds no chunk key allow-list."""

    def test_the_extras_keys_pass_the_index_reader(self):
        req = request()
        extras = {"important_kwd": ["kw-a", "kw-b"], "important_tks": "kw a kw b", "question_kwd": ["Q-1?"],
                  "question_tks": "q 1"}
        req["chunks"][0].update(extras)
        parsed, _ = ci.read_index_request(encode(req))
        self.assertEqual({k: parsed["chunks"][0][k] for k in extras}, extras)


class TocEffectiveIdTests(unittest.TestCase):
    """P-PARSERS T2 U9: the TOC's chat slot is the document's effective chat id, as the fork's TOC step reads the task's
    llm_id after task_handler.py:995-996 overwrote it; a slot for another id is chat_model_ref before any work, and
    index mode's context holds the effective id while the request's task keeps the tenant's."""

    def request(self, doc_llm_id, ref):
        parser_config = {"toc_extraction": True, "layout_recognize": "DeepDOC"}
        if doc_llm_id is not None:
            parser_config["llm_id"] = doc_llm_id
        chat = dict(ref=ref, llm_factory="OpenAI-API-Compatible", llm_name="m", model_type="chat",
                    api_base="http://127.0.0.1:9/v1", max_tokens=8192, mode="stub")
        return {"chat_model_config": chat, "task": {"parser_id": "naive", "parser_config": parser_config, "llm_id": "tenant@d@P"}}

    def test_the_slot_is_the_effective_id(self):
        ci._read_chat_config(self.request("doc@d@P", "doc@d@P"))
        ci._read_chat_config(self.request(None, "tenant@d@P"))
        ci._read_chat_config(self.request("", "tenant@d@P"))
        for doc, ref in (("doc@d@P", "tenant@d@P"), (None, "doc@d@P")):
            with self.subTest(doc=doc, ref=ref), self.assertRaisesRegex(c.BoundaryError, "^chat_model_ref$"):
                ci._read_chat_config(self.request(doc, ref))

    def test_the_effective_id_of_a_task(self):
        self.assertEqual(ci.effective_llm_id(self.request("doc@d@P", "doc@d@P")["task"]), "doc@d@P")
        self.assertEqual(ci.effective_llm_id(self.request(None, "tenant@d@P")["task"]), "tenant@d@P")
        self.assertEqual(ci.effective_llm_id(self.request("", "tenant@d@P")["task"]), "tenant@d@P")


@unittest.skipUnless(Path(sys.prefix).resolve() == Path("/lab-python") and Path("/lab-assets").is_dir(),
                     "the goldens are the lab interpreter's (CPython 3.13.11); the host's urlsplit differs")
class ModelEndpointGoldenTests(unittest.TestCase):
    """P-PARSERS T2 U10 (pins EP2, EP7): the endpoint goldens Go's ModelEndpoint is pinned against are what
    _model_endpoint and urlsplit answer on this interpreter now. Lab runtime only (the host's Python differs)."""

    def regenerate(self, which):
        here = Path(__file__).resolve().parent
        process = subprocess.run([sys.executable, "-B", str(here / "harness" / "gen_model_endpoint.py"), which],
                                 capture_output=True, timeout=600)
        self.assertEqual(process.returncode, 0, process.stderr.decode()[-3000:])
        return json.loads(process.stdout)

    def test_endpoint_cases_are_current(self):
        stored = json.loads((Path(__file__).resolve().parent / "testdata" / "model_endpoint_cases.json").read_bytes())
        self.assertEqual(self.regenerate("cases"), stored)

    def test_nfkc_code_points_are_current(self):
        stored = json.loads((Path(__file__).resolve().parent / "testdata" / "model_endpoint_nfkc.json").read_bytes())
        self.assertEqual(self.regenerate("nfkc"), stored)


if __name__ == "__main__":
    unittest.main()
