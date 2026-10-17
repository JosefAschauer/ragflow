"""Gate Q1 slice Q1-e Qdrant record/replay proxy (plan q1e_plan_v2.md "Proxies", v2.1 "`ro` admit rule", v2.2 V2/V3).

One program, two deployments:
  ro   a host process for production, forwarding to 127.0.0.1:6333 (the production harness's only Qdrant route);
  lab  a container on ragflow-go-lab_qdrant-go-private, forwarding to qdrant-go:6333 behind the Go gateway.
Both deployments apply the same admit rule; the lab one only ever sees the gateway's reads.

Admit rule (by exact method and path, whatever the body or query string; collection names [A-Za-z0-9_-]+)
  admitted reads   GET /, GET /collections, GET /collections/<n>, GET /collections/<n>/exists,
                   POST /collections/<n>/points/query, POST /collections/<n>/points/scroll,
                   POST /collections/<n>/points (retrieve by id)
  canned locally   PUT /collections/<n>/index (the Go gateway's own answer bytes), PUT /collections/<n> (create);
                   never forwarded, stored in the window with source "canned"
  everything else  refused (HTTP 403, X-Q1e-Failure: refused, counter `refused`), never forwarded

R9 exact transform (cfg "exact": true; POST .../points/query only): the untouched body is keyed and stored; a copy
gets params.exact=true at the top level (keeping the quantization rescore) and on every prefetch at every depth
(a prefetch is a list or a single object); the copy is forwarded and stored as "transformed".

PB-3 exclusion (cfg "pb3": true; record mode with exact; only on a proxy started with --pb3-selection, which the
production `ro` deployment of P3 is and the lab one never is): before the exact transform, the copy gets
{"has_id": [the whole selection]} in the own filter.must_not of every dense node of a text-collection body
(q1e_prodbug.pb3_exclusion). It is added after keying, so production's key stays the untouched body's; the entry
carries a `pb3_exclusion` audit note (fq21_remedy_b_h_design.md §2.2).

Per call, every forward is logged to stderr with elapsed_ms and attempt (the occurrence of the same key within the
window); calls above --slow-ms (default 10000, production's Qdrant client timeout) are flagged in the window summary.

Usage
  q1e_qdrant_proxy.py serve --listen 127.0.0.1:16333 --upstream http://127.0.0.1:6333 --control 16399 \
      --stores <dir> [--initial '{"qdrant": {"mode": "pass"}}'] [--pb3-selection <file> --pb3-sha256 <hex>]
  q1e_qdrant_proxy.py ctl --control 16399 state | mode '<json>' | begin <case> | end <case>
The endpoint class is "qdrant"; the mode JSON is {"qdrant": cfg} (see q1e_common.py).
"""
import argparse
import copy
import json
import os
import re
import signal
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import q1e_common as qc  # noqa: E402
import q1e_prodbug as pb  # noqa: E402

NAME = r"[A-Za-z0-9_-]+"
ADMITTED = (
    ("GET", re.compile(r"^/$")),
    ("GET", re.compile(r"^/collections$")),
    ("GET", re.compile(r"^/collections/%s$" % NAME)),
    ("GET", re.compile(r"^/collections/%s/exists$" % NAME)),
    ("POST", re.compile(r"^/collections/%s/points/query$" % NAME)),
    ("POST", re.compile(r"^/collections/%s/points/scroll$" % NAME)),
    ("POST", re.compile(r"^/collections/%s/points$" % NAME)),
)
# The Go gateway's answer to the fork's _ensure_text_indexes PUT (internal/forkquery/gateway.go answerIndex).
INDEX_ANSWER = b'{"result":{"operation_id":0,"status":"completed"},"status":"ok","time":0}'
CREATE_ANSWER = b'{"result":true,"status":"ok","time":0}'
CANNED = (
    ("PUT", re.compile(r"^/collections/%s/index$" % NAME), INDEX_ANSWER),
    ("PUT", re.compile(r"^/collections/%s$" % NAME), CREATE_ANSWER),
)
QUERY_PATH = re.compile(r"^/collections/%s/points/query$" % NAME)


def classify(endpoint, method, path, query):
    for verb, pattern in ADMITTED:
        if method == verb and pattern.match(path):
            return ("forward", "qdrant")
    for verb, pattern, answer in CANNED:
        if method == verb and pattern.match(path):
            return ("canned", "qdrant", 200, "application/json", answer)
    return ("refuse", "%s %s is not an admitted read" % (method, path))


def _with_exact(params):
    out = dict(params) if isinstance(params, dict) else {}
    out["exact"] = True
    return out


def _walk_prefetch(node):
    if isinstance(node, list):
        for item in node:
            _walk_prefetch(item)
    elif isinstance(node, dict):
        node["params"] = _with_exact(node.get("params"))
        _walk_prefetch(node.get("prefetch"))


def exact_body(body):
    """The R9 copy of a parsed points/query body; the argument is left untouched."""
    out = copy.deepcopy(body)
    out["params"] = _with_exact(out.get("params"))
    _walk_prefetch(out.get("prefetch"))
    return out


def transform(method, path, raw, cfg=None, selection=None):
    """(bytes to forward under exact mode, PB-3 audit note) or (None, None) to forward the untouched bytes. With
    cfg["pb3"] the whole selection is excluded first (q1e_prodbug.pb3_exclusion), then the exact copy is made."""
    if method != "POST" or not QUERY_PATH.match(path) or not raw:
        return None, None
    body, note = json.loads(raw.decode("utf-8")), None
    if (cfg or {}).get("pb3"):
        if selection is None:
            raise qc.Failure("refused", "pb3 without a loaded selection", status=403)
        body, nodes = pb.pb3_exclusion(path, body, selection["ids"])
        note = {"selection_sha256": selection["doc"]["sha256"], "nodes": nodes, "ids": len(selection["ids"])}
    return json.dumps(exact_body(body), separators=(",", ":"), ensure_ascii=False).encode("utf-8"), note


def build_core(stores, upstream, initial=None, slow_ms=10000, log=None, pb3_selection=None):
    """`pb3_selection`: a q1e_prodbug.pb3_selection_load result; only with it can a mode carry pb3."""
    return qc.Core("q1e-qdrant-proxy", stores, ("qdrant",), classify, {"": upstream}, initial=initial,
                   transform=lambda m, p, r, cfg: transform(m, p, r, cfg, pb3_selection), slow_ms=slow_ms, log=log,
                   pb3_loaded=pb3_selection is not None)


def main(argv=None):
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve")
    s.add_argument("--listen", required=True, help="host:port of the data listener")
    s.add_argument("--upstream", required=True, help="Qdrant base URL")
    s.add_argument("--control", type=int, required=True, help="control port on 127.0.0.1")
    s.add_argument("--stores", required=True)
    s.add_argument("--initial", default=None, help="initial mode JSON, default off")
    s.add_argument("--slow-ms", type=int, default=10000)
    s.add_argument("--pb3-selection", default=None, help="PB-3 selection file (production ro proxy of P3 only)")
    s.add_argument("--pb3-sha256", default=None, help="the selection file's sha256 (required with --pb3-selection)")
    c = sub.add_parser("ctl")
    c.add_argument("--control", type=int, required=True)
    c.add_argument("verb")
    c.add_argument("arg", nargs="?")
    args = parser.parse_args(argv)
    if args.cmd == "ctl":
        return qc.ctl(args.control, args.verb, args.arg)
    os.umask(0o002)
    host, port = args.listen.rsplit(":", 1)
    selection = None
    if args.pb3_selection or args.pb3_sha256:
        if not (args.pb3_selection and args.pb3_sha256):
            parser.error("--pb3-selection and --pb3-sha256 go together")
        try:
            selection = pb.pb3_selection_load(args.pb3_selection, args.pb3_sha256)
        except pb.SelectionError as err:
            sys.stderr.write(json.dumps({"refused": str(err)}) + "\n")
            return 2
    core = build_core(args.stores, args.upstream, json.loads(args.initial) if args.initial else None, args.slow_ms,
                      pb3_selection=selection)
    qc.serve(core, [("", host, int(port))], args.control)
    sys.stderr.write(json.dumps({"serving": args.listen, "upstream": args.upstream, "control": args.control,
                                 "pb3_selection": pb.pb3_selection_record(selection, args.pb3_selection)
                                 if selection else None,
                                 "config": core.config}) + "\n")
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *a: stop.set())
    signal.signal(signal.SIGINT, lambda *a: stop.set())
    stop.wait()
    return 0


if __name__ == "__main__":
    sys.exit(main())
