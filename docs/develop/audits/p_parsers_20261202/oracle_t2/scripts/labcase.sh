#!/bin/bash
# labcase.sh <label> <case json>: one lab run of a cases.py case (its parser config on the dataset profile before the
# upload, so the document inherits it; checked), the parse under its own stub run, the stub summary.
set -u
. "$(dirname "$0")/env.sh"
L=$1; CASE=$2
running=$(q "SELECT COUNT(*) FROM ingestion_task WHERE status='RUNNING'")
echo "preflight running=$running open-task=$(q "SELECT task_type, COUNT(*) FROM task WHERE progress<1 GROUP BY task_type" | tr '\n\t' ' :')"
[ "$running" = 0 ] || { echo refused; exit 3; }
$S/t2scripts/t2lab.sh dataset $L > $S/t2w/$L.dataset.out || { cat $S/t2w/$L.dataset.out; exit 1; }
KB=$(python3 -c "import json;print(json.load(open('$S/t2w/t2-state.json'))['datasets']['$L'])")
# The case's parser config merged into the profile (MySQL string literal: backslash and quote escaped).
SQL=$(python3 - "$CASE" "$KB" <<'PY'
import json, sys
c = json.dumps(json.load(open(sys.argv[1]))["parser_config"], ensure_ascii=False)
c = c.replace("\\", "\\\\").replace("'", "\\'")
print("UPDATE fork_dataset_profile SET parser_config = JSON_MERGE_PATCH(parser_config, '%s') WHERE kb_id='%s'" % (c, sys.argv[2]))
PY
)
q "$SQL" || exit 1
$S/t2scripts/t2lab.sh upload $L /in/t2-long.pdf t2.pdf || exit 1
DOC=$(python3 -c "import json;print(json.load(open('$S/t2w/t2-state.json'))['documents']['$L'])")
q "SELECT parser_config FROM fork_document_config WHERE doc_id='$DOC'" > $S/t2w/$L.doc_config.json
python3 - "$CASE" "$S/t2w/$L.doc_config.json" <<'PY' || exit 1
import json, sys
want = json.load(open(sys.argv[1]))["parser_config"]; got = json.load(open(sys.argv[2]))
bad = {k: (v, got.get(k)) for k, v in want.items() if got.get(k) != v}
print("doc config holds the case config" if not bad else "doc config differs: %r" % bad)
sys.exit(1 if bad else 0)
PY
echo "case $L kb=$KB doc=$DOC defaults=$(q "SELECT llm_id, IFNULL(tenant_llm_id,'-'), img2txt_id, IFNULL(tenant_img2txt_id,'-') FROM user_tenant WHERE tenant_id='$T' AND role='owner'" | tr '\t' ' ')"
RUN=t2-$L-lab
SPEC=$(python3 -c "import json;print(json.dumps(json.load(open('$CASE'))['stub']))")
trap "$S/t2scripts/stubctl.sh DELETE $RUN > $S/t2w/$RUN.end.json 2>&1" EXIT
$S/t2scripts/stubctl.sh PUT $RUN "$SPEC" > /dev/null || exit 1
$S/t2scripts/t2lab.sh parse-wait $L $DOC | tee $S/t2w/$L.parse.out
$S/t2scripts/stubctl.sh DELETE $RUN > $S/t2w/$RUN.end.json 2>&1; trap - EXIT
python3 -c "import json;d=json.load(open('$S/t2w/$RUN.end.json'));print('lab stub', {k:d.get(k) for k in ('requests','hits','misses','statuses','multiset_sha256')})"
