"""Gate T lifecycle driver (lab API, from a container on the lab network; imports docs/.../d6_lab.py from /audit).
    lab_doc_ctl.py rerun|delete|toggle0|toggle1 <label> <doc_id>
rerun = POST /documents/ingest {run:1, delete:true} (the Gate D6 rerun-with-delete); toggle = batch-update-status."""
import sys

sys.path.insert(0, "/audit")
import d6_lab as L  # noqa: E402

cmd, label, doc = sys.argv[1:4]
_, dataset = L.labelled(label)
token = L.login()
if cmd == "rerun":
    status, body, _ = L.call("POST", "/documents/ingest", {"doc_ids": [doc], "run": 1, "delete": True, "apply_kb": False}, token)
elif cmd == "delete":
    status, body, _ = L.call("DELETE", f"/datasets/{dataset}/documents", {"ids": [doc]}, token)
elif cmd in ("toggle0", "toggle1"):
    status, body, _ = L.call("POST", f"/datasets/{dataset}/documents/batch-update-status", {"doc_ids": [doc], "status": cmd[-1]}, token)
else:
    sys.exit("unknown command " + cmd)
print(cmd, status, body.get("code"), str(body.get("message", ""))[:160], str(body.get("data", ""))[:160])
sys.exit(0 if status // 100 == 2 and body.get("code", 0) == 0 else 1)
