"""Gate Q1 slice Q1-e model record/replay server (plan q1e_plan_v2.md "Topology", v2.1 N1, v2.2 R1/V2).

The same program runs as the container `q1e-model` (lab side, networks ragflow-go-lab_q1e + ragflow-go-lab_q1e-egress
only) and as the host process `q1e-model-host` (production harness side, 127.0.0.1), on the same on-disk stores; one
writer at a time (the phases are sequential).

Two data listeners, one per upstream, because both upstreams serve `/score` (jina-hf-runtime's vision score and
jina-reranker-m0's vLLM score) and the path alone cannot tell them apart:
  embed   upstream jina-hf-runtime (container: http://q1e-embed-egress:18080; host: none, replay only)
          POST /embed -> class embedding; POST /pooling -> class visual; POST /score -> class rerank
  rerank  upstream jina-reranker-m0 (container: http://q1e-rerank-egress:18080; host: http://127.0.0.1:8002)
          POST /score, /v1/score, /rerank, /v1/rerank -> class rerank
Every other method or path is refused (HTTP 403, counter `refused`). The listener name is part of the key.

Modes per class (embedding, visual, rerank): off | pass | record | replay | record-on-miss, with the keying, window
and failure rules of q1e_common.py. Per call, elapsed_ms and attempt are logged to stderr.

Usage
  q1e_model_server.py serve --embed 0.0.0.0:18101 --embed-upstream http://q1e-embed-egress:18080 \
      --rerank 0.0.0.0:18102 --rerank-upstream http://q1e-rerank-egress:18080 --control 18199 --stores /stores
  q1e_model_server.py ctl --control 18199 state | mode '<json>' | begin <case> | end <case>
  mode JSON example (P2): {"embedding": {"mode": "replay", "read": "M"}, "visual": {"mode": "replay", "read": "M"},
                           "rerank": {"mode": "record-on-miss", "read": "M", "write": "R"}}
"""
import argparse
import json
import os
import signal
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import q1e_common as qc  # noqa: E402

CLASSES = ("embedding", "visual", "rerank")
ROUTES = {
    "embed": {("POST", "/embed"): "embedding", ("POST", "/pooling"): "visual", ("POST", "/score"): "rerank"},
    "rerank": {("POST", "/score"): "rerank", ("POST", "/v1/score"): "rerank", ("POST", "/rerank"): "rerank",
               ("POST", "/v1/rerank"): "rerank"},
}


def classify(endpoint, method, path, query):
    klass = ROUTES.get(endpoint, {}).get((method, path))
    if klass is None:
        return ("refuse", "%s %s on %s is not a model route" % (method, path, endpoint))
    return ("forward", klass)


def build_core(stores, embed_upstream, rerank_upstream, initial=None, log=None):
    return qc.Core("q1e-model", stores, CLASSES, classify, {"embed": embed_upstream, "rerank": rerank_upstream},
                   initial=initial, slow_ms=10 ** 9, log=log)


def _none(value):
    return None if value in (None, "", "none") else value


def main(argv=None):
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve")
    s.add_argument("--embed", required=True, help="host:port of the embed listener")
    s.add_argument("--embed-upstream", default="none")
    s.add_argument("--rerank", required=True, help="host:port of the rerank listener")
    s.add_argument("--rerank-upstream", default="none")
    s.add_argument("--control", type=int, required=True, help="control port on 127.0.0.1")
    s.add_argument("--stores", required=True)
    s.add_argument("--initial", default=None, help="initial mode JSON, default off")
    c = sub.add_parser("ctl")
    c.add_argument("--control", type=int, required=True)
    c.add_argument("verb")
    c.add_argument("arg", nargs="?")
    args = parser.parse_args(argv)
    if args.cmd == "ctl":
        return qc.ctl(args.control, args.verb, args.arg)
    os.umask(0o002)
    core = build_core(args.stores, _none(args.embed_upstream), _none(args.rerank_upstream),
                      json.loads(args.initial) if args.initial else None)
    listeners = []
    for endpoint, addr in (("embed", args.embed), ("rerank", args.rerank)):
        host, port = addr.rsplit(":", 1)
        listeners.append((endpoint, host, int(port)))
    qc.serve(core, listeners, args.control)
    sys.stderr.write(json.dumps({"serving": [args.embed, args.rerank], "upstreams": core.upstreams,
                                 "control": args.control, "config": core.config}) + "\n")
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *a: stop.set())
    signal.signal(signal.SIGINT, lambda *a: stop.set())
    stop.wait()
    return 0


if __name__ == "__main__":
    sys.exit(main())
