"""P-PARSERS T1 oracle, lab side: lab_export.py without the object store (read-only, lab Qdrant only).

The lab MinIO credentials could not be read in this session, so the lab export carries this document's text points
and vectors but no objects; oracle_compare then reports the objects as missing on the lab side, and only the point
and vector comparison is evidence. Arguments as lab_export.py, minus the MinIO ones.

    python lab_export_points.py --recording <oracle export> --out <dir> --tenant-id .. --kb-id .. --doc-id .. \
        --location <source key> --qdrant-url http://qdrant-go:6333
"""
import argparse
import json
import sys

sys.path.insert(0, "/sidecar/harness")
import oracle_export  # noqa: E402


class NoObjects:
    def list_objects(self, physical, recursive=True):
        return []


def main():
    parser = argparse.ArgumentParser()
    for name in ("recording", "out", "tenant-id", "kb-id", "doc-id", "location", "qdrant-url"):
        parser.add_argument("--" + name, required=True)
    args = parser.parse_args()
    from pathlib import Path
    from qdrant_client import QdrantClient

    oracle = json.loads((Path(args.recording) / "recording.json").read_text())
    scope = {"tenant_id": args.tenant_id, "kb_id": args.kb_id, "doc_id": args.doc_id}
    client = QdrantClient(url=args.qdrant_url, prefer_grpc=False, timeout=120, check_compatibility=False)
    out, objects, collections, text_rows, other_rows = oracle_export.write_export(
        args.out, scope, client, NoObjects(), "ragflow-go", {}, (args.kb_id, args.location), doc_filter=True)
    ranges = [{"task_id": item["task_id"], "from_page": item["from_page"], "to_page": item["to_page"], "chunks": [],
               "canonical_objects": [], "vision_objects": []} for item in oracle["ranges"]]
    recording = {"schema": oracle_export.SCHEMA, "scope": scope, "source": oracle["source"], "lab": True, "objects": "not read"}
    manifest = oracle_export.finish_manifest(out, scope, objects, collections, text_rows, other_rows, ranges, recording)
    print(json.dumps(manifest["counts"], indent=1))


if __name__ == "__main__":
    main()
