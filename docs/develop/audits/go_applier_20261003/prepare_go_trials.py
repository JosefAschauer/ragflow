"""Prepare Go-caller trial directories (public fixtures, no credentials).

Usage: python prepare_go_trials.py <compiled manual helper>
Prints "<label> <dir>" per trial; run run-go-python.sh <dir> on each.
"""
import copy
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import entrypoint_pin as pin

AUDIT = Path(__file__).resolve().parents[1] / "canonical_transport_20261002"
trusted = json.loads((AUDIT / "trusted.json").read_bytes())
fixture = json.loads((AUDIT / "request.json").read_bytes())
fixture["schema"] = "fork-canonical.v2"
docling = pin.request("docling_outline", {"chunk_token_num": 0, "children_delimiter": ""}, layout="Docling")
for label, request in (("fixture", fixture), ("docling", docling)):
    trial = tempfile.mkdtemp(prefix="ragflow-go-canonical-roundtrip.", dir="/tmp")
    os.chmod(trial, 0o770)
    shutil.copy(sys.argv[1], os.path.join(trial, "helper"))
    config = copy.deepcopy(trusted)
    config["expected"].update(RequestID=request["request_id"], Scope=request["scope"],
                              SourceSHA256=request["source"]["sha256"])
    Path(trial, "request.json").write_text(json.dumps(request))
    Path(trial, "trusted.json").write_text(json.dumps(config))
    print(label, trial)
