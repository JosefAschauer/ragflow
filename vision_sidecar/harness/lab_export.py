"""Gate V acceptance 3: dump the LAB's stores for one document into the oracle's export format (read-only).

Runs in a container on the lab network (Qdrant qdrant-go:6333, MinIO minio-go:9000), after the Go replay
(or a live lab run) stored the range. It only lists, scrolls and reads. Needs the lab MinIO credentials as
files (the lab's own secrets, mounted read-only) and the oracle recording to classify objects:

    python lab_export.py --recording <oracle export dir> --out <dir> --tenant-id .. --kb-id .. --doc-id .. \
        --location <source object key> --qdrant-url http://qdrant-go:6333 --minio-host minio-go:9000 \
        --minio-user-file F --minio-password-file F --bucket ragflow-go

Object phases (canonical / vision) are taken from the oracle recording by (bucket, key): the lab must store
the same keys, which is the check. A lab object the oracle never stored is phase "unlogged".
Writes <out>/export/ (manifest.json, recording.json, text_points.json, vision_points.json, vectors.npz, objects/).
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import oracle_export  # noqa: E402


def main():
    parser = argparse.ArgumentParser()
    for name in ("recording", "out", "tenant-id", "kb-id", "doc-id", "location", "qdrant-url", "minio-host",
                 "minio-user-file", "minio-password-file", "bucket"):
        parser.add_argument("--" + name, required=True)
    args = parser.parse_args()
    from minio import Minio
    from qdrant_client import QdrantClient

    oracle = json.loads((Path(args.recording) / "recording.json").read_text())
    phases = {}
    for item in oracle["ranges"]:
        for kind in ("canonical", "vision"):
            for o in item[kind + "_objects"]:
                phases[(o["bucket"], o["key"])] = kind
    scope = {"tenant_id": args.tenant_id, "kb_id": args.kb_id, "doc_id": args.doc_id}
    client = QdrantClient(url=args.qdrant_url, prefer_grpc=False, timeout=120, check_compatibility=False)
    conn = Minio(args.minio_host, access_key=Path(args.minio_user_file).read_text().strip(),
                 secret_key=Path(args.minio_password_file).read_text().strip(), secure=False)
    out, objects, collections, text_rows, other_rows = oracle_export.write_export(
        args.out, scope, client, conn, args.bucket, phases, (args.kb_id, args.location), doc_filter=True)
    ranges = [{"task_id": item["task_id"], "from_page": item["from_page"], "to_page": item["to_page"], "chunks": [],
               "canonical_objects": [o for o in objects if o["phase"] == "canonical"],
               "vision_objects": [o for o in objects if o["phase"] == "vision"]} for item in oracle["ranges"]]
    recording = {"schema": oracle_export.SCHEMA, "scope": scope, "source": oracle["source"], "lab": True}
    manifest = oracle_export.finish_manifest(out, scope, objects, collections, text_rows, other_rows, ranges, recording)
    print(json.dumps(manifest["counts"], indent=1))


if __name__ == "__main__":
    main()
