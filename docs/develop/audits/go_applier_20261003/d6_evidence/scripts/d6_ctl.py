"""Scenario helper (scratchpad only): parse <label> <doc> | rerun-delete <label> <doc>.
Imports the audit driver for its login/call helpers; prints no secrets."""
import sys
sys.path.insert(0, "/audit")
import d6_lab as L

cmd, label, doc = sys.argv[1], sys.argv[2], sys.argv[3]
_, dataset_id = L.labelled(label)
token = L.login()
if cmd == "parse":
    status, body, _ = L.call("POST", f"/datasets/{dataset_id}/documents/parse", {"document_ids": [doc]}, token)
elif cmd == "rerun-delete":
    # Go: internal/router/router.go:303 -> DocumentHandler.Ingest (handler/document.go:1439);
    # body type document.IngestDocumentRequest (service/document/document.go:222), run "1" = TaskStatusRunning.
    status, body, _ = L.call("POST", "/documents/ingest", {"doc_ids": [doc], "run": 1, "delete": True, "apply_kb": False}, token)
else:
    sys.exit("unknown command " + cmd)
print(cmd, status, body.get("code"), str(body.get("message", ""))[:160])
sys.exit(0 if status // 100 == 2 and body.get("code", 0) == 0 else 1)
