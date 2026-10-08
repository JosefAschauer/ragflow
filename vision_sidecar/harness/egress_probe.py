"""L14 / L28 egress probe: TCP connect only (no bytes), run inside a container on the ingestor's networks.
Usage: egress_probe.py --expect host:port ... --block host:port ... Prints REACHABLE / blocked per target and
exits 1 when an expected target is blocked or a blocked one is reachable."""
import argparse
import socket
import sys

parser = argparse.ArgumentParser()
parser.add_argument("--expect", action="append", default=[])
parser.add_argument("--block", action="append", default=[])
args = parser.parse_args()
bad = 0
for target in args.expect + args.block:
    host, port = target.rsplit(":", 1)
    try:
        socket.create_connection((host, int(port)), timeout=2).close()
        state = "REACHABLE"
    except OSError:
        state = "blocked"
    want = "REACHABLE" if target in args.expect else "blocked"
    if state != want:
        bad += 1
    print(state, target, "" if state == want else "UNEXPECTED")
print("unexpected:", bad)
sys.exit(1 if bad else 0)
