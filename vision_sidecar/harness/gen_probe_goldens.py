"""Probe mode goldens (WP9 U3, PROBE.md): what the fork's own functions answer.

  python -B harness/gen_probe_goldens.py compute   -> testdata/probe_compute_goldens.json
  python -B harness/gen_probe_goldens.py retrieve  -> testdata/probe_retrieve_goldens.json

`compute`: the pure frames' cases (harness/probe_harness.py GROUND_CASES, SCORE_CASES, the fixture maps of
testdata/probe_maps) answered by the vendored functions in this process.

`retrieve`: the jobs' retrievals (probe_harness.retrieve_cases) answered by the fork's own `_retrieve`
(coverage_api / evaluation_api, cut from the vendored source) inside a probe worker child (`reference` launcher
flag) over the fake read gateway with the golden generator's model stubs; plus that worker's `symbol_maps` answer,
which records the map files (and their digests) the `tcm` expansion read.

Lab runtime only (/lab-python, /lab-assets, the operator maps at /config/symbol_maps). test_canonical_probe.py runs
the probe worker on the same cases, requires the same answers, and reruns this generator and diffs.
"""
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
SIDECAR = HERE.parent
sys.path.insert(0, str(SIDECAR))

from harness import probe_harness as ph  # noqa: E402


def compute():
    from canonical_bootstrap import write_inert_config
    from lab_imports import activate
    write_inert_config()
    activate(resource_base="/lab-assets")
    return ph.compute_reference()


def retrieve():
    from harness import q1_fake_gateway as fg
    from test_canonical_query import start_frame
    gateway = fg.FakeGateway()
    worker = ph.ProbeProcess(gateway, "reference")
    try:
        ready = worker.recv_after(start_frame(gateway.port))
        if ready.get("type") != "ready":
            raise SystemExit("reference worker did not start: %r" % ready)
        cases = []
        for name, rid, kbs, legs, question in ph.retrieve_cases():
            frame = ph.retrieve_frame(gateway.port, rid, kbs, legs, question, vision=ph.is_vision(name))
            answer = worker.ask(frame, token=ph.TOKEN, **ph.case_world(name))
            if not answer.get("ok"):
                raise SystemExit("reference %s: %r" % (name, answer))
            cases.append({"name": name, "request_id": rid, "legs": legs, "chunks": answer["ranks"]["chunks"],
                          "store_reads": ph.store_reads(gateway.recorded())})
        maps = worker.ask({"type": "symbol_maps", "request_id": "maps-1"}, token=ph.TOKEN)
        if not maps.get("ok"):
            raise SystemExit("reference symbol_maps: %r" % maps)
    finally:
        code, stderr = worker.close()
        gateway.close()
    if code != 0:
        raise SystemExit("reference worker exit %s: %s" % (code, stderr[-2000:]))
    return {"cases": cases, "symbol_maps": maps["maps"]}


if __name__ == "__main__":
    os.chdir(SIDECAR)
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    if mode not in ("compute", "retrieve"):
        raise SystemExit("usage: gen_probe_goldens.py compute|retrieve")
    sys.stdout.write(ph.dumps(compute() if mode == "compute" else retrieve()))
