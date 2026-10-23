"""Record the wire requests the fork's real QdrantConnection sends for the
doc-meta readers (W2c audit evidence). Runs in the lab image, --network none.
The fork client is built by canonical_index.qdrant_connection, as the answer
worker builds it; calls use the exact arguments DocMetadataService passes."""
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

sys.path[:0] = ["/sidecar", "/sidecar/vendor"]

TA = "a1" * 16
KB1 = "c0ffee01" * 4
KB2 = "c0ffee02" * 4
D1 = "d0c00001" * 4
D2 = "d0c00002" * 4
COLL = "ragflow_doc_meta_" + TA
LOG = []
SCROLLS = {"n": 0}


def point(doc, kb, pid):
    return {"id": pid, "version": 1, "score": None,
            "payload": {"id": doc, "kb_id": kb, "meta_fields": {"author": "x"}},
            "vector": None, "shard_key": None, "order_value": None}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _answer(self, result):
        out = json.dumps({"result": result, "status": "ok", "time": 0}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def _rec(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n) if n else b""
        LOG.append({"method": self.command, "path": self.path, "body": body.decode() if body else None})
        return body

    def do_GET(self):
        self._rec()
        if self.path.endswith("/exists"):
            return self._answer({"exists": True})
        self._answer({})

    def do_POST(self):
        self._rec()
        if self.path.endswith("/points/scroll"):
            SCROLLS["n"] += 1
            if SCROLLS["n"] % 2 == 1:
                return self._answer({"points": [point(D1, KB1, "11111111-1111-5111-8111-111111111111")],
                                     "next_page_offset": "22222222-2222-5222-8222-222222222222"})
            return self._answer({"points": [point(D2, KB2, "22222222-2222-5222-8222-222222222222")],
                                 "next_page_offset": None})
        if self.path.endswith("/points"):
            p = point(D1, KB1, "d0c00001-d0c0-0001-d0c0-0001d0c00001")
            p["vector"] = {"dense": [0.0]}
            return self._answer([p])
        self._answer({})


srv = HTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
url = "http://127.0.0.1:%d" % srv.server_address[1]

import canonical_bootstrap  # noqa: E402

canonical_bootstrap.write_inert_config()  # as the workers do: ORM classes, no connection

import canonical_index as ci  # noqa: E402
from common.doc_store.doc_store_base import OrderByExpr  # noqa: E402

conn = ci.qdrant_connection(url)
out = {}


def mark(name, fn):
    start = len(LOG)
    try:
        result = fn()
        status = "ok"
    except Exception as error:  # recorded, not hidden
        result, status = repr(error), "raised"
    out[name] = {"status": status, "requests": LOG[start:], "result": str(result)[:400]}


# S26: get_document_metadata_or_raise -> docStoreConn.get(doc_id, index_name, [])
mark("S26_get", lambda: conn.get(D1, COLL, []))


def flatted():
    order = OrderByExpr()
    order.asc("id")
    return conn.search(select_fields=["*"], highlight_fields=[], condition={"kb_id": [KB1, KB2]},
                       match_expressions=[], order_by=order, offset=0, limit=1000,
                       index_names=COLL, knowledgebase_ids=[KB1, KB2])


# S27: get_flatted_meta_by_kbs page 1
mark("S27_get_flatted_meta_by_kbs", flatted)


def search_metadata():
    order = OrderByExpr()
    order.asc("id")
    return conn.search(select_fields=["*"], highlight_fields=[], condition={"kb_id": KB1, "id": [D1, D2]},
                       match_expressions=[], order_by=order, offset=0, limit=1000,
                       index_names=COLL, knowledgebase_ids=[KB1])


# _search_metadata via get_metadata_for_documents (reference-metadata enrichment)
mark("SM_get_metadata_for_documents", search_metadata)

mark("index_exist", lambda: conn.index_exist(COLL, ""))

json.dump(out, sys.stdout, indent=1)
