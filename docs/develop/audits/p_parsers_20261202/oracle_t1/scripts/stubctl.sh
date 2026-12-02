#!/bin/bash
# stubctl.sh PUT|DELETE <run> [json spec]   control API of the lab chat stub
docker run --rm --network ragflow-go-lab_chat-stub --entrypoint /usr/bin/python3 ragflow-go-lab-builder:local -c '
import json, sys, urllib.request
method, run, spec = sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else None
req = urllib.request.Request("http://chat-stub:18090/_run/" + run, data=spec.encode() if spec else None, method=method)
req.add_header("Content-Type", "application/json")
print(urllib.request.urlopen(req, timeout=60).read().decode())' "$@"
