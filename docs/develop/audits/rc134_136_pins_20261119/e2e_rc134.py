"""RC-134 live check through the Go API (127.0.0.1:13000), every model call answered by the chat stub (nothing paid).

Usage: python3 -I e2e_rc134.py <outdir>
Chat 966f337e (rc144-e3-stub-throwaway, TCM): the stub answers with a `- **bold**` item glued to its intro line and a
heading glued to a cited bold item (fork 20f1a44f6's pin shapes). The case passes when the delivered answer has the
blank line before the first item and after the heading, non-stream and stream.
"""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, "/home/jo/rf/ragflow_go/docs/develop/audits/rc144_lab_port_20261118/e2e")
import e2e_rc144 as base  # noqa: E402

CHAT = "966f337eca2d4e2f89ae273e8808daea"
QUESTION = "What does the spleen govern?"
GLUED = ("The spleen governs the following functions: - **Transformation** of food and fluids [ID:0]\n"
         "- **Containment** of the blood in the vessels [ID:1]\n\n"
         "### Clinical Notes - **Spleen Qi deficiency** shows as poor appetite [ID:0].")
EXPECT = ["functions:\n\n- **Transformation**", "### Clinical Notes\n\n- **Spleen Qi deficiency**"]
GLUE = ["functions: - **Transformation**", "### Clinical Notes - **Spleen"]


def main():
    outdir = Path(sys.argv[1])
    outdir.mkdir(parents=True, exist_ok=True)
    summary = {"chat": CHAT, "stub_text": GLUED, "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
               "cases": {}}
    for stream in (False, True):
        label = "rc134-live-%s" % ("stream" if stream else "plain")
        begin = base.stub("begin", label, json.dumps({"mode": "script", "default": GLUED}))
        status, raw = base.turn(CHAT, QUESTION, stream)
        end = base.stub("end", label)
        (outdir / (label + ".txt")).write_text(raw)
        answer, tail = base.final_answer(raw, stream)
        answer = answer or ""
        summary["cases"][label] = {"status": status, "expect_found": [e in answer for e in EXPECT],
                                   "glue_left": [g in answer for g in GLUE], "answer": answer[:1500],
                                   "stub_requests": base.stub_requests(label), "stub_begin": begin[:200],
                                   "stub_end": end[:400]}
        print(label, status, "expect", summary["cases"][label]["expect_found"], "glue",
              summary["cases"][label]["glue_left"], flush=True)
    summary["ended"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    (outdir / "summary.json").write_text(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
