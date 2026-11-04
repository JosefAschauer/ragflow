#!/usr/bin/env bash
# Gate D6 self-consistency recording (plan v3.1): reproduce an indexed run's plan
# and canonical calls with its exact scope, twice, in the ingestor's image and mounts,
# without network. Usage: record.sh <label> <source pdf on host> '<config overrides json>'
# SQL values travel base64-encoded: the mysql client escapes backslashes in batch output.
set -euo pipefail
S=/tmp/claude-1000/-home-jo-rf-ragflow-go/ec147f0b-133f-4446-8e4c-53167835751f/scratchpad
label=$1 source=$2 overrides=$3
read KB DOC < $S/d6-live/$label.ids
sql() { docker exec ragflow-go-stack-mysql-go-1 sh -c 'MYSQL_PWD="$(cat /run/secrets/mysql-password)" mysql -ugolab ragflow_go -N -e "$0"' "$1"; }
out=$S/d6-live/record-$label; mkdir -p $out; chmod 777 $out
python3 - "$out/record-in.json" "$overrides" <<PY
import base64, json, subprocess, sys
sys.path.insert(0, "/home/jo/rf/ragflow_go/docs/develop/audits/go_applier_20261003")
import d6_config
def sql(q):
    return subprocess.run(["bash", "-c", '''docker exec ragflow-go-stack-mysql-go-1 sh -c 'MYSQL_PWD="\$(cat /run/secrets/mysql-password)" mysql -ugolab ragflow_go -N -e "\$0"' "\$1"''', "_", q],
                          check=True, capture_output=True, text=True).stdout.rstrip("\n")
def sql64(q):
    return base64.b64decode(sql(q), validate=True).decode()
doc = json.loads(sql64("SELECT REPLACE(TO_BASE64(JSON_OBJECT('id', id, 'kb_id', kb_id, 'name', name, 'type', type, 'parser_id', parser_id, 'location', location, 'size', size, 'status', status, 'suffix', suffix)), CHAR(10), '') FROM document WHERE id='$DOC'"))
kb = json.loads(sql64("SELECT REPLACE(TO_BASE64(JSON_OBJECT('id', id, 'tenant_id', tenant_id, 'embd_id', embd_id, 'tenant_embd_id', tenant_embd_id, 'language', language, 'pagerank', pagerank)), CHAR(10), '') FROM knowledgebase WHERE id='$KB'"))
tenant = {"id": kb["tenant_id"]}
# The tenant's default models live on its owner user_tenant row since rc3 (dao.TenantDefaultModels: role owner, else
# user_id = tenant_id; status 1).
defaults = json.loads(sql64("SELECT REPLACE(TO_BASE64(JSON_OBJECT('tenant_id', tenant_id, 'llm_id', llm_id, 'tenant_llm_id', tenant_llm_id, 'img2txt_id', img2txt_id, 'asr_id', asr_id)), CHAR(10), '') FROM user_tenant WHERE tenant_id='%s' AND (role='owner' OR user_id=tenant_id) AND status='1' ORDER BY role='owner' DESC LIMIT 1" % kb["tenant_id"]) or "{}")
task, generation = sql("SELECT id, pipeline_log_id FROM ingestion_task WHERE document_id='$DOC'").split("\t")
config = json.loads(sql64("SELECT REPLACE(TO_BASE64(parser_config), CHAR(10), '') FROM fork_document_config WHERE doc_id='$DOC'"))
expected = d6_config.merged(json.loads(sys.argv[2]))
if config != expected:
    raise SystemExit("stored fork_document_config differs from the scenario's config: transport or fixture defect")
kbconfig = json.loads(sql64("SELECT REPLACE(TO_BASE64(COALESCE(parser_config, '{}')), CHAR(10), '') FROM fork_dataset_profile WHERE kb_id='$KB'"))
json.dump({"Doc": {k: v for k, v in doc.items() if v is not None}, "KB": {k: v for k, v in kb.items() if v is not None},
           "Tenant": tenant, "Defaults": {k: v for k, v in defaults.items() if v is not None}, "TaskID": task, "Generation": generation,
           "ParserConfig": config, "KbParserConfig": kbconfig, "Source": "/record/source.pdf"},
          open(sys.argv[1], "w"), ensure_ascii=False)
PY
cp "$source" $out/source.pdf
docker run --rm --network none --volumes-from ragflow-go-app-ingestor-1 --user 0:1000 --cap-drop ALL --security-opt no-new-privileges \
  --mount type=bind,src=/mnt/backup/ragflow-go-lab/build/bin/forkrun-record.test,dst=/record-bin/forkrun-record.test,readonly \
  --mount type=bind,src=$out,dst=/record \
  -e FORKRUN_SIDECAR_PYTHON=/lab-python/bin/python -e FORKRUN_SIDECAR_DIR=/sidecar \
  -e FORKRUN_RECORD_IN=/record/record-in.json -e FORKRUN_RECORD_OUT=/record \
  --entrypoint /record-bin/forkrun-record.test ragflow-go-lab-app:local -test.run '^TestManualRecordTheIndexedRun$' -test.v -test.timeout 4h
cmp $out/record-1.json $out/record-2.json && echo "recordings identical"
