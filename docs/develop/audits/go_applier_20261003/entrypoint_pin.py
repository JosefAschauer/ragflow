"""Rebase pins L9 and L10: the fork worker's default chunking path, and Docling outlines.

The live fork worker (TE_RUN_MODE "0") applies the dataset Element-grouping
config before parsing; the original executor path does not. One public outline
PDF is parsed twice in the isolated vision image (network none, read-only):

- grouping active (kb chunk_token_num 0) with a per-document child delimiter:
  must succeed with no parent/child rows, because grouping clears the delimiter;
- grouping off with the same delimiter: must fail closed with delimiter_child.

If the sidecar entry regresses to a path that skips grouping, the first case
fails with delimiter_child. Run from the repository root with the host venv
(reportlab): python docs/develop/audits/go_applier_20261003/entrypoint_pin.py
"""
import base64
import copy
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys

from reportlab.pdfgen import canvas

LAB = Path(__file__).resolve().parents[4]
IMAGE = "sha256:765e899aad6a0a7af7eab5afe25a2eaaf7539ef9064a7c7db1619fb9dd856ed9"
BASE = json.loads((LAB / "docs/develop/audits/canonical_transport_20261002/request.json").read_bytes())


def outline_pdf():
    buf = io.BytesIO()
    pdf = canvas.Canvas(buf, pagesize=(300, 300), invariant=1)
    for i, (title, body) in enumerate([("Introduction", "Outline fixture first section text."),
                                       ("Method", "Second section explains the method in a sentence."),
                                       ("Results", "Third section reports results for the fixture.")]):
        pdf.setFont("Helvetica-Bold", 14)
        pdf.drawString(30, 250, title)
        pdf.setFont("Helvetica", 11)
        pdf.drawString(30, 220, body)
        pdf.bookmarkPage(f"p{i}")
        pdf.addOutlineEntry(title, f"p{i}", level=0)
        pdf.showPage()
    pdf.save()
    return buf.getvalue()


def request(doc_id, kb_parser_config, layout="DeepDOC"):
    pdf = outline_pdf()
    r = copy.deepcopy(BASE)
    r["schema"] = "fork-canonical.v2"
    r["request_id"] = "pin-" + doc_id
    r["scope"] = dict(r["scope"], doc_id=doc_id, generation="pin")
    r["source"] = dict(name="outline-fixture.pdf", sha256=hashlib.sha256(pdf).hexdigest(),
                       bytes_b64=base64.b64encode(pdf).decode())
    r["task"].update(id="pin-" + doc_id, doc_id=doc_id, name="outline-fixture.pdf", size=len(pdf), to_page=3)
    r["task"]["parser_config"] = dict(r["task"]["parser_config"], children_delimiter="\\n", layout_recognize=layout)
    r["task"]["kb_parser_config"] = kb_parser_config
    return r


def run(req):
    mounts = [("vision_sidecar", "/sidecar"), (".runtime/vision/python", "/lab-python"),
              (".runtime/vision/site-packages", "/lab-python/lib/python3.13/site-packages"),
              (".runtime/vision/assets", "/lab-assets"), (".runtime/vision/rag-res", "/lab-assets/rag/res"),
              (".runtime/vision/nltk-data", "/lab-assets/ragflow_deps/nltk_data"),
              ("vision_sidecar/vendor/conf", "/lab-assets/conf"),
              ("vision_sidecar/vendor/rag/prompts", "/lab-assets/rag/prompts"),
              (".runtime/vision/hf-cache", "/lab-hf")]
    command = ["docker", "run", "--rm", "-i", "--network", "none", "--read-only", "--user", "0:1000",
               "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--cpus", "8", "--memory", "12g",
               "--memory-swap", "12g", "--pids-limit", "256", "--tmpfs", "/tmp:rw,size=536870912,mode=1777"]
    for src, dst in mounts:
        command += ["--mount", f"type=bind,src={LAB / src},dst={dst},readonly"]
    command += ["-w", "/sidecar", "--entrypoint", "/usr/bin/timeout", IMAGE, "210",
                "/lab-python/bin/python", "-B", "/sidecar/canonical.py"]
    return subprocess.run(command, input=json.dumps(req).encode(), capture_output=True, timeout=300)


def main():
    grouped = run(request("pin_grouping", {"chunk_token_num": 0, "children_delimiter": ""}))
    assert grouped.returncode == 0, grouped.stderr.decode()[-300:]
    result = json.loads(grouped.stdout)
    assert result["chunks"], "grouping parse returned no chunks"
    assert not any(k in chunk for chunk in result["chunks"] for k in ("mom", "mom_with_weight"))
    plain = run(request("pin_delimiter", {}))
    assert plain.returncode == 1 and plain.stderr == b"canonical: delimiter_child\n", plain.stderr.decode()[-300:]
    # L10: Docling (lab weights pinned to production revisions) reads the PDF
    # outline; the fork's outline write returns as the document_metadata delta.
    docling = run(request("pin_docling", {"chunk_token_num": 0, "children_delimiter": ""}, layout="Docling"))
    assert docling.returncode == 0, docling.stderr.decode()[-300:]
    parsed = json.loads(docling.stdout)
    expected = [{"ord": i, "title": t, "depth": 0, "page": i + 1} for i, t in enumerate(("Introduction", "Method", "Results"))]
    assert parsed.get("document_metadata") == {"outline": expected}, parsed.get("document_metadata")
    assert any(e["program"] == "/usr/bin/tesseract" for e in parsed.get("executed", [])), parsed.get("executed")
    print(json.dumps({"grouping": {"chunks": len(result["chunks"]), "document_metadata": result.get("document_metadata")},
                      "delimiter": plain.stderr.decode().strip(),
                      "docling": {"chunks": len(parsed["chunks"]), "document_metadata": parsed["document_metadata"],
                                  "executed": parsed.get("executed")}}))
    print("PIN L9 L10 PASS")


if __name__ == "__main__":
    sys.exit(main())
