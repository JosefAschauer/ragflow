"""Build w2a/cases.json from production conversation rows (read-only SELECT through docker exec rf-mysql-1)."""
import base64
import hashlib
import json
import subprocess
import sys

OUT = sys.argv[1]
DIALOG = "7e44d1a33d9411f1b9f73b0066ccd637"
LOG_WINDOW = "production ragflow_server.log.1 + ragflow_server.log, 2026-09-03 13:05 .. 2026-10-19"
# (case id, conversation id, index of the user message in conversation.message, log evidence)
CASES = [
    ("sinusitis_a", "8c4fda38a7a311f1864619c290afe00e", 1, "2026-09-03 14:27:11 Vision branch topk=30"),
    ("sinusitis_b", "4cbfeca8a87711f18076fd5022329b21", 1, "2026-09-04 15:42:58 Vision branch topk=30"),
    ("lung_qi_herbs", "c46259aeb4f111f18c18d508c88e5f95", 1, "2026-09-20 12:50:07 Vision branch topk=30"),
    ("herpes_table", "7549a2cc76a911f19fad6b79da8c2f8c", 1, "outside the log window"),
    ("stomach_meridian_chart", "b507affa833611f1abff7b3c009a1727", 1, "outside the log window"),
    ("insomnia_acupoints", "a196569a833311f1abff7b3c009a1727", 1, "outside the log window"),
    ("governor_vessel", "b736adce827a11f19ada3f9d7572a920", 1, "outside the log window"),
    ("citri_semen", "28cd4f30804411f1938ab37c05818c4a", 1, "outside the log window"),
    ("qi_blood_stagnation", "ef604bf47ea811f1b78c570596f84029", 1, "outside the log window"),
    ("nieren_meridian_de", "ead301a67e7811f1addc2dc2a0818704", 1, "outside the log window"),
    ("low_back_followup", "0a26cb0e90a411f19853a5e23f601cce", 3, "outside the log window"),
]

ids = ",".join("'%s'" % c[1] for c in CASES)
sql = ("select id, dialog_id, create_time, to_base64(name), to_base64(message), to_base64(reference) "
       "from conversation where id in (%s)" % ids)
raw = subprocess.run(
    ["timeout", "60", "docker", "exec", "rf-mysql-1", "sh", "-c",
     'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" mysql -uroot rag_flow -N -B -e "$0"', sql],
    check=True, capture_output=True, text=True).stdout
rows = {}
for line in raw.splitlines():
    cid, dialog, ctime, name, msg, ref = line.split("\t")
    dec = lambda s: base64.b64decode(s.replace("\\n", "")).decode("utf-8") if s != "NULL" else None
    rows[cid] = {"dialog_id": dialog, "create_time": int(ctime), "name": dec(name),
                 "message": json.loads(dec(msg)), "reference": json.loads(dec(ref) or "[]"),
                 "row_sha256": hashlib.sha256(line.encode()).hexdigest()}

def by_query(refs, text):
    """The last reference whose turn_state names this user message (a regeneration appends a new entry; an earlier
    attempt stays in the list)."""
    hits = [r for r in refs if (r.get("turn_state") or {}).get("user_query") == text]
    return hits[-1] if hits else None


out = {"source": "production rag_flow.conversation, read-only SELECT 2026-10-19", "dialog_id": DIALOG,
       "log_window": LOG_WINDOW,
       "selection_rule": "non-reasoning production turns of dialog 7e44d1a3 (Vision branch topk=30 where the log "
                         "covers the turn; reasoning turns log topk=20 and are excluded)",
       "cases": []}
for case_id, cid, idx, evidence in CASES:
    row = rows[cid]
    assert row["dialog_id"] == DIALOG, cid
    msgs = row["message"]
    user = msgs[idx]
    assert user["role"] == "user", (cid, idx)
    answer = msgs[idx + 1] if idx + 1 < len(msgs) else None
    assert answer and answer["role"] == "assistant" and answer.get("content"), (cid, "no stored answer")
    # conversation.reference gains one entry per completion, regenerations included (conversation_service.py:291-295
    # appends; the web route drops empty entries, chat_api.py:1667), and a turn's prior is reference[-1] at its start.
    # The stored (last) answer's reference is therefore the last non-empty entry, and the follow-up's prior the one
    # before it.
    refs = [r for r in row["reference"] if r]
    case = {"case_id": case_id, "conversation_id": cid, "conversation_name": row["name"],
            "create_time_ms": row["create_time"], "kind": "follow_up" if idx > 1 else "first_turn",
            "question": user["content"], "history": msgs[:idx], "user_message": user,
            "production_answer": answer, "production_reference": by_query(refs, user["content"]),
            "prior_reference": by_query(refs, msgs[idx - 2]["content"]) if idx > 1 else None,
            "reference_entries": [(r.get("turn_state") or {}).get("user_query", "")[:40] for r in refs],
            "log_evidence": evidence, "row_sha256": row["row_sha256"]}
    # Stub inputs (w2a_design.md step 0 item 7): no case's turn logged `Answer-shape classification … shape=` (the
    # in-window turns were grepped 2026-10-19; the rest are outside the log), so the design default applies; the
    # planner mode is the one production stored in the turn's reference intent.
    case["stub"] = {"answer_shape": "focused", "answer_shape_source": "default (no shape line logged)",
                    "planner_mode": (case["production_reference"].get("intent") or {}).get("mode"),
                    "planner_mode_source": "production_reference.intent.mode"}
    out["cases"].append(case)
    print(case_id, case["kind"], len(case["history"]), "ref" if case["production_reference"] else "noref",
          "prior" if case["prior_reference"] else "-", len(refs), len(msgs), repr(user["content"][:50]))
with open(OUT, "w", encoding="utf-8") as f:
    json.dump(out, f, ensure_ascii=False, indent=1)
print("wrote", OUT, hashlib.sha256(open(OUT, "rb").read()).hexdigest())
