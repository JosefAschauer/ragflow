"""Compare the public fixture result with recorded fork evidence; no writes."""
import base64
import hashlib
import io
import json
from pathlib import Path

from PIL import Image


base = Path(__file__).resolve().parent
result = json.loads((base / "result.json").read_bytes())
oracle = json.loads((base.parent / "canonical_resolution_20261002/trial-c-diagnostics.json").read_bytes())
request = json.loads((base / "request.json").read_bytes())
trusted = json.loads((base / "trusted.json").read_bytes())["expected"]
historical_time_fields = {"create_time", "create_timestamp_flt"}

assert result["source_sha256"] == oracle["source_pdf_sha256"] == trusted["SourceSHA256"]
assert result["scope"] == trusted["Scope"]
assert result["provenance"] == trusted["Provenance"]
assert result["request_id"] == trusted["RequestID"]
assert request["task"] == oracle["task"]
assert len(result["chunks"]) == len(oracle["trial_B"]["chunks_pre_sidecar"]) == 1
for actual, old in zip(result["chunks"], oracle["trial_B"]["chunks_pre_sidecar"]):
    assert set(actual) == set(old), "canonical field presence changed"
    assert {k: v for k, v in actual.items() if k not in historical_time_fields} == {
        k: v for k, v in old.items() if k not in historical_time_fields
    }, "canonical fields differ"
    assert historical_time_fields <= set(actual), "fork timestamps were dropped"

old_puts = {(row["bucket"], row["key"]): row for row in oracle["mutations"]
            if row["trial"] == "B" and row["operation"] == "object.put"}
assert len(result["objects"]) == 1
obj = result["objects"][0]
encoded = base64.b64decode(obj["bytes_b64"], validate=True)
encoded_sha = hashlib.sha256(encoded).hexdigest()
old_put = old_puts[(obj["bucket"], obj["key"])]
assert encoded_sha == obj["sha256"] == old_put["sha256"], "encoded object changed"
assert len(encoded) == obj["size"] == old_put["bytes"]
assert result["chunks"][0]["img_id"] == old_put["img_id"]
with Image.open(io.BytesIO(encoded)) as picture:
    picture.load()
    assert picture.format == "JPEG", "original image2id stores JPEG"
    assert picture.mode == "RGB" and picture.size == (382, 496)
    decoded_sha = hashlib.sha256(picture.tobytes()).hexdigest()

print(json.dumps({
    "canonical_fields_match": True,
    "canonical_field_presence_match": True,
    "complete_task_matches_recorded_fork": True,
    "historical_comparison_excludes_only": sorted(historical_time_fields),
    "actual_fork_timestamps_retained": True,
    "chunk_id": result["chunks"][0]["id"],
    "encoded_object_bytes": len(encoded),
    "encoded_object_sha256_matches_fork": encoded_sha,
    "image_format": "JPEG",
    "image_mode": "RGB",
    "image_size": [382, 496],
    "decoded_image_sha256": decoded_sha,
    "note": "Decoded JPEG pixels are not the pre-encoding crop pixels; compare encoded-object digests at the same stage.",
    "backend_persistence_verified": False,
    "full_vision_parity_verified": False,
}, indent=2))
