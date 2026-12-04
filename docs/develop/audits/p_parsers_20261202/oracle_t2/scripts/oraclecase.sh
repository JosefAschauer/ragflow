#!/bin/bash
# oraclecase.sh <label> <case json> [compare-only]: the fork oracle on the lab run's ids (seeded from the lab rows), the
# full lab export (Qdrant + MinIO, read-only), F-FIX on both sides (the lab with the fork's self-check), F-O3a for a
# metadata case, update_time's format apart, and the compare. "compare-only" reuses an existing oracle output
# (a bite check: the lab run changed, the oracle did not; pass the original case's oracle label as ORACLE=<label>).
set -u
. "$(dirname "$0")/env.sh"
L=$1; CASE=$2; MODE=${3:-full}; O=${ORACLE:-$L}
KB=$(python3 -c "import json;print(json.load(open('$S/t2w/t2-state.json'))['datasets']['$L'])")
DOC=$(python3 -c "import json;print(json.load(open('$S/t2w/t2-state.json'))['documents']['$L'])")
META=$(python3 -c "import json;c=json.load(open('$CASE'))['parser_config'];print(1 if c.get('enable_metadata') else 0)")
if [ "$MODE" = full ]; then
  IN=$S/$L-in; rm -rf $IN $S/$L-oracle; mkdir -p $IN; cp $S/t2o/t2-long.pdf $IN/source.pdf
  q "SELECT parser_config FROM fork_document_config WHERE doc_id='$DOC'" > $IN/doc_config.json
  q "SELECT parser_config FROM fork_dataset_profile WHERE kb_id='$KB'" > $IN/kb_config.json
  python3 - "$IN" "$T" "$KB" "$DOC" "$CASE" <<'PY'
import json, sys
indir, T, kb, doc, case = sys.argv[1:]
c = json.load(open(case))
json.dump({"tenant_id": T, "user_id": T, "kb_id": kb, "doc_id": doc, "stub": c["stub"], "models_chat2": c["models_chat2"]},
          open(indir + "/case.json", "w"))
PY
  python3 $S/t2scripts/mkoracle_t2.py $IN $L || exit 1
  running=$(q "SELECT COUNT(*) FROM ingestion_task WHERE status='RUNNING'"); echo "preflight running=$running"
  [ "$running" = 0 ] || { echo refused; exit 3; }
  (cd /home/jo/rf/ragflow_go && timeout 2400 bash vision_sidecar/harness/oracle.sh $IN $S/$L-oracle > $S/$L-oracle.log 2>&1); echo "oracle rc=$?"
  grep -E "TASK|CHAT STUB \{" $S/$L-oracle.log | cut -c1-600
fi
rm -rf $S/$L-lab $S/$L-cmp; mkdir -p $S/$L-lab $S/$L-cmp; chmod 777 $S/$L-lab $S/$L-cmp
# The credential files are the host user's, mode 600, and /lab-python is not executable for uid 1000: root with every
# capability dropped except DAC_READ_SEARCH (read-only permission bypass) reads them.
docker run --rm --network ragflow-go-lab_qdrant-go-private --user 0:1000 --cap-drop ALL --cap-add DAC_READ_SEARCH \
  -v "$RT/python:/lab-python:ro" -v "$RT/site-packages:/lab-python/lib/python3.13/site-packages:ro" -v "$SC:/sidecar:ro" \
  -v /home/jo/rf/config_go/secrets/infra/minio-user:/run/secrets/minio-user:ro \
  -v /home/jo/rf/config_go/secrets/infra/minio-password:/run/secrets/minio-password:ro \
  -v "$S/$O-oracle:/rec:ro" -v "$S/$L-lab:/out" --security-opt no-new-privileges --tmpfs /tmp -e PYTHONDONTWRITEBYTECODE=1 \
  --entrypoint /lab-python/bin/python ragflow-go-lab-app:local -B /sidecar/harness/lab_export.py --recording /rec/export --out /out \
  --tenant-id $T --kb-id $KB --doc-id $DOC --location t2.pdf --qdrant-url http://qdrant-go:6333 --minio-host minio-go:9000 \
  --minio-user-file /run/secrets/minio-user --minio-password-file /run/secrets/minio-password --bucket ragflow-go \
  > $S/$L-labexport.log 2>&1; echo "labexport rc=$?"; tail -3 $S/$L-labexport.log
fit(){ labpy -v "$S/$O-oracle:/a:ro" -v "$S/$L-lab:/b:ro" -- /sidecar/harness/oracle_fitness.py "$@"; }
fit fix /a/export; echo "F-FIX fork rc=$?"
fit fix /b/export --self-check /a/export; echo "F-FIX lab rc=$?"
IGN=create_time,create_timestamp_flt
if [ "$META" = 1 ]; then
  fit o3a /a/export; echo "F-O3a fork rc=$?"; fit o3a /b/export; echo "F-O3a lab rc=$?"
  IGN=$IGN,meta_fields.update_time
  python3 - "$S/$O-oracle/export" "$S/$L-lab/export" "$T" <<'PY'
import json, re, sys
for side in sys.argv[1:3]:
    pts = json.load(open(side + "/vision_points.json"))["points"].get("ragflow_doc_meta_" + sys.argv[3], {})
    for row in pts.values():
        u = row["payload"].get("meta_fields", {}).get("update_time")
        print("update_time", side.split("/")[-2], repr(u), "format ok" if isinstance(u, str) and re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d", u) else "FORMAT BAD")
PY
fi
labpy -v "$S/$O-oracle:/a:ro" -v "$S/$L-lab:/b:ro" -v "$S/$L-cmp:/r" -- /sidecar/harness/oracle_compare.py /a/export /b/export \
  --ignore-payload $IGN --report /r/compare.json > $S/$L-cmp.log 2>&1; echo "compare rc=$? (ignored: $IGN)"
python3 - "$S/$L-cmp/compare.json" <<'PY'
import json, sys
r = json.load(open(sys.argv[1])); t = r["text_points"]
print("compare", {"points": (t["points_a"], t["points_b"]), "only_a": t["only_a"], "only_b": t["only_b"],
      "payload_mismatch": t["payload_mismatch_count"], "vectors": (t["vectors"]["checked"], len(t["vectors"]["mismatch"])),
      "collections_ok": r["collections"]["ok"], "objects": (r["objects"]["a"], r["objects"]["b"])})
for key in ("vision_points",):
    print(key, json.dumps(r.get(key))[:800])
print("first payload mismatches", json.dumps(t.get("payload_mismatch", t.get("payload")))[:1500])
PY
