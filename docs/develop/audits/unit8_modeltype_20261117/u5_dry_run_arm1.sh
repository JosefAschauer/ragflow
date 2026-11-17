#!/usr/bin/env bash
# Unit 8 design §5 Arm 1: the unit 8 --migrate on a throwaway copy of the lab database (method of
# ../vision_critical_path_20261018/d16_migrate_dry_run.md). Prepared for U5; not run by the implementer.
#
#   u5_dry_run_arm1.sh <ragflow_server binary of the unit 8 build> <evidence dir (must not exist)>
#
# - The lab database is only read: one mysqldump --single-transaction as golab inside the lab MySQL container,
#   its password read there from the secret file and never printed. Nothing else touches the lab stack.
# - The copy loads into a throwaway MySQL at the lab image digest (GOLAB_MYSQL_IMAGE of
#   /home/jo/rf/config_go/images.go-stack.env) on its own --internal network without published ports, with the
#   lab server flags, a database ragflow_go and a user golab with the lab grants (ALL ON ragflow_go.*).
# - --migrate runs twice in ragflow-go-lab-app:local as the deploy runs it (read-only rootfs, uid 0:1000, the
#   binary at /ragflow-go/bin, this worktree's conf/ at /ragflow-go/conf) with a copy of service_conf.go-lab.yaml
#   whose mysql.host and mysql.password alone are changed. The copy, the dump and the raw logs live in a mode-700
#   temporary directory that the EXIT trap removes together with the container and the network.
# - The "dry-run/print mode" is this: the real --migrate on the copy; the step prints its cell and every
#   renumbered row, and the snapshots below print what changed. No flag of the binary is added.
# - Evidence: per state (pre, run1, run2) the row counts, SHOW CREATE TABLE of every table, the md5 of every
#   table's ordered rows, tenant_model without secrets, the decision reference columns, system_settings, the
#   origin facts the step reads; the filtered migrate logs; checks.txt with the Arm 1 expectations.
set -euo pipefail
BIN=${1:?usage: u5_dry_run_arm1.sh <ragflow_server> <evidence dir>}
EVID=${2:?usage: u5_dry_run_arm1.sh <ragflow_server> <evidence dir>}
REPO=$(cd "$(dirname "$0")/../../../.." && pwd)
LAB_MYSQL=ragflow-go-stack-mysql-go-1
CTR=u8-dryrun-mysql
NET=u8-dryrun-net
APP_IMAGE=ragflow-go-lab-app:local
LAB_CONF=/home/jo/rf/config_go/service_conf.go-lab.yaml
# shellcheck disable=SC1091
GOLAB_MYSQL_IMAGE=$(. /home/jo/rf/config_go/images.go-stack.env && echo "$GOLAB_MYSQL_IMAGE")

[ -x "$BIN" ] || { echo "refused: $BIN is not an executable" >&2; exit 2; }
[ ! -e "$EVID" ] || { echo "refused: $EVID exists" >&2; exit 2; }
for name in "$CTR" u8-dryrun-migrate-run1 u8-dryrun-migrate-run2; do
  ! docker container inspect "$name" > /dev/null 2>&1 || { echo "refused: container $name exists" >&2; exit 2; }
done
! docker network inspect "$NET" > /dev/null 2>&1 || { echo "refused: network $NET exists" >&2; exit 2; }
avail=$(free -g | awk '/^Mem:/{print $7}')
[ "$avail" -ge 13 ] || { echo "refused: ${avail} GiB available, want 13" >&2; exit 2; }

TMP=$(mktemp -d); chmod 700 "$TMP"
created_ctr=0 created_net=0
cleanup() {
  local rc=$?
  set +e
  docker rm -f u8-dryrun-migrate-run1 u8-dryrun-migrate-run2 > /dev/null 2>&1
  [ "$created_ctr" = 1 ] && docker rm -f "$CTR" > /dev/null 2>&1
  [ "$created_net" = 1 ] && docker network rm "$NET" > /dev/null 2>&1
  rm -rf "$TMP"
  echo "dry run: removed container $created_ctr, network $created_net, temporary files"
  exit "$rc"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

mkdir -p "$EVID"
{
  echo "binary: $BIN"
  echo "binary sha256: $(sha256sum "$BIN" | cut -d' ' -f1)"
  echo "worktree: $REPO at $(git -C "$REPO" rev-parse HEAD)"
  echo "mysql image: $GOLAB_MYSQL_IMAGE"
  echo "app image: $(docker image inspect -f '{{.Id}}' "$APP_IMAGE")"
  echo "started: $(date -u +%FT%TZ)"
} > "$EVID/setup.txt"

# 1. The dump: the lab database is only read.
docker exec "$LAB_MYSQL" sh -c 'MYSQL_PWD=$(cat /run/secrets/mysql-password) exec mysqldump -ugolab \
  --single-transaction --quick --no-tablespaces --set-gtid-purged=OFF ragflow_go' > "$TMP/dump.sql"
echo "dump: $(wc -c < "$TMP/dump.sql") bytes, finished $(date -u +%FT%TZ)" >> "$EVID/setup.txt"

# 2. The throwaway server.
od -An -tx1 -N16 /dev/urandom | tr -d ' \n' > "$TMP/root-pw"
od -An -tx1 -N16 /dev/urandom | tr -d ' \n' > "$TMP/golab-pw"
chmod 644 "$TMP/root-pw" "$TMP/golab-pw"
docker network create --internal "$NET" > /dev/null; created_net=1
docker run -d --name "$CTR" --network "$NET" --network-alias mysql-it \
  --mount type=bind,src="$TMP/root-pw",dst=/run/secrets/root-pw,readonly \
  --mount type=bind,src="$TMP/golab-pw",dst=/run/secrets/golab-pw,readonly \
  -e MYSQL_ROOT_PASSWORD_FILE=/run/secrets/root-pw \
  "$GOLAB_MYSQL_IMAGE" --max-connections=100 --innodb-buffer-pool-size=512M --innodb-io-capacity=100 \
  --innodb-io-capacity-max=200 --character-set-server=utf8mb4 --collation-server=utf8mb4_unicode_ci > /dev/null
created_ctr=1
root_sql() { docker exec -i "$CTR" sh -c 'MYSQL_PWD=$(cat /run/secrets/root-pw) exec mysql -uroot -h127.0.0.1 --batch "$@"' _ "$@"; }
for _ in $(seq 1 90); do
  root_sql -N -e "SELECT 1" > /dev/null 2>&1 && break
  sleep 2
done
root_sql -N -e "SELECT 1" > /dev/null || { echo "throwaway MySQL did not come up" >&2; exit 1; }
{
  echo "CREATE DATABASE ragflow_go CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;"
  echo "CREATE USER 'golab'@'%' IDENTIFIED BY '$(cat "$TMP/golab-pw")';"
  echo "GRANT ALL PRIVILEGES ON ragflow_go.* TO 'golab'@'%';"
} | root_sql
root_sql ragflow_go < "$TMP/dump.sql"

# 3. The config copy: mysql.host and mysql.password changed, nothing else.
awk -v pw="$(cat "$TMP/golab-pw")" '
  /^[^ #]/ { section = $0 }
  section == "mysql:" && /^  host:/ { print "  host: mysql-it"; next }
  section == "mysql:" && /^  password:/ { print "  password: '\''" pw "'\''"; next }
  { print }' "$LAB_CONF" > "$TMP/service_conf.yaml"
chmod 644 "$TMP/service_conf.yaml"
diff <(grep -v -e '^  host:' -e '^  password:' "$LAB_CONF") <(grep -v -e '^  host:' -e '^  password:' "$TMP/service_conf.yaml") > /dev/null \
  || { echo "refused: the config copy differs beyond host/password lines" >&2; exit 2; }
[ "$(grep -c '^  host: mysql-it$' "$TMP/service_conf.yaml")" = 1 ] || { echo "refused: mysql.host not replaced once" >&2; exit 2; }

# 4. Snapshots. q runs SQL as golab on the copy.
q() { docker exec -i "$CTR" sh -c 'MYSQL_PWD=$(cat /run/secrets/golab-pw) exec mysql -ugolab -h127.0.0.1 --batch ragflow_go "$@"' _ "$@"; }
has_column() { [ "$(q -N -e "SELECT COUNT(*) FROM information_schema.columns WHERE table_schema='ragflow_go' AND table_name='$1' AND column_name='$2'")" = 1 ]; }
snap() {
  local T="$EVID/$1"; mkdir -p "$T"
  local tables; tables=$(q -N -e "SELECT table_name FROM information_schema.tables WHERE table_schema='ragflow_go' ORDER BY 1")
  : > "$T/counts.tsv"; : > "$T/schema.sql"; : > "$T/table_md5.tsv"
  for t in $tables; do
    echo -e "$t\t$(q -N -e "SELECT COUNT(*) FROM \`$t\`")" >> "$T/counts.tsv"
    q -N -e "SHOW CREATE TABLE \`$t\`" | cut -f2 | sed 's/\\n/\n/g; s/ AUTO_INCREMENT=[0-9]*//' >> "$T/schema.sql"
    echo -e "$t\t$(q -N -e "SELECT * FROM \`$t\` ORDER BY 1" | md5sum | cut -d' ' -f1)" >> "$T/table_md5.tsv"
  done
  q -e "SELECT id, provider_id, instance_id, model_name, model_type, status, create_time, update_time FROM tenant_model ORDER BY id" > "$T/tenant_model.tsv"
  : > "$T/decision_refs.tsv"
  for t in user_tenant dialog tenant; do
    if has_column "$t" tenant_decision_id; then
      q -N -e "SELECT '$t', id, tenant_decision_id FROM \`$t\` WHERE tenant_decision_id IS NOT NULL AND tenant_decision_id <> '' ORDER BY id" >> "$T/decision_refs.tsv"
    else
      echo -e "$t\t(no tenant_decision_id column)" >> "$T/decision_refs.tsv"
    fi
  done
  q -e "SELECT name, value, update_time FROM system_settings ORDER BY name" > "$T/system_settings.tsv"
  {
    echo -e "S1 fork_settings.backfill\t$(q -N -e "SELECT COALESCE(MAX(value), '(absent)') FROM system_settings WHERE name='fork_settings.backfill'")"
    echo -e "S2 dialog.decision_id\t$(has_column dialog decision_id && echo present || echo absent)"
    echo -e "S3 model_type.layout\t$(q -N -e "SELECT COALESCE(MAX(value), '(absent)') FROM system_settings WHERE name='model_type.layout'")"
    echo -e "bit-128 rows\t$(q -N -e "SELECT COUNT(*) FROM tenant_model WHERE model_type & 128")"
    echo -e "bit-256/512 rows\t$(q -N -e "SELECT COUNT(*) FROM tenant_model WHERE model_type & 768")"
    echo -e "E1 fork_dataset_profile rows\t$(q -N -e "SELECT COUNT(*) FROM fork_dataset_profile" 2>/dev/null || echo '(no table)')"
    echo -e "E2 parser_config naming tenant_vision_retrieval_id\t$(q -N -e "SELECT COUNT(*) FROM knowledgebase WHERE parser_config LIKE '%tenant_vision_retrieval_id%'")"
    echo -e "E3 tenant.tenant_vision_retrieval_id\t$(has_column tenant tenant_vision_retrieval_id && echo present || echo absent)"
  } > "$T/origin.tsv"
}

# 5. The migrate runs.
migrate() {
  local tag=$1 rc=0
  docker run --rm --name "u8-dryrun-migrate-$tag" --network "$NET" --read-only \
    --tmpfs /tmp:rw,size=256m --tmpfs /ragflow-go/logs:rw,size=64m,mode=1777 \
    --user 0:1000 --cap-drop ALL --security-opt no-new-privileges --memory 4g --pids-limit 256 \
    --mount type=bind,src="$(readlink -f "$BIN")",dst=/ragflow-go/bin/ragflow_server,readonly \
    --mount type=bind,src="$TMP/service_conf.yaml",dst=/ragflow-go/lab-conf/service_conf.yaml,readonly \
    --mount type=bind,src="$REPO/conf",dst=/ragflow-go/conf,readonly \
    "$APP_IMAGE" --migrate -f /ragflow-go/lab-conf/service_conf.yaml > "$TMP/migrate_$tag.raw" 2>&1 || rc=$?
  # The configuration dump is dropped as in D15/D16 (log lines only); lines holding the copy's password never
  # reach the evidence. Should the filter match nothing, the password-free raw output is kept instead.
  grep -F -v -e "$(cat "$TMP/golab-pw")" "$TMP/migrate_$tag.raw" > "$TMP/migrate_$tag.nopw" || true
  grep -E $'\t(info|warn|error|fatal|panic)\t' "$TMP/migrate_$tag.nopw" > "$EVID/migrate_$tag.txt" \
    || cp "$TMP/migrate_$tag.nopw" "$EVID/migrate_$tag.txt"
  echo "exit code: rc=$rc" >> "$EVID/migrate_$tag.txt"
  return 0
}

snap pre
migrate run1
snap run1
migrate run2
snap run2

# 6. Diffs of the whole run, kept as evidence.
for pair in pre:run1 run1:run2; do
  a=${pair%:*} b=${pair#*:}
  for f in schema.sql counts.tsv table_md5.tsv system_settings.tsv tenant_model.tsv decision_refs.tsv origin.tsv; do
    diff "$EVID/$a/$f" "$EVID/$b/$f" > "$EVID/diff_${a}_${b}_${f%.*}.txt" || true
  done
done

# 7. Arm 1 expectations of the step (design §5): cell D, tenant_model unchanged, the marker row added, the second
# run a no-op for the step. INFO lines are whole-run deltas: a base that carries a migration the lab database has
# not had yet changes them for reasons outside unit 8; read their diff files. The row list in
# pre/tenant_model.tsv is the human check (L38-f).
check() { if eval "$2"; then echo "PASS  $1"; else echo "FAIL  $1"; fi; }
info() { if eval "$2"; then echo "INFO  yes: $1"; else echo "INFO  NO:  $1 (see the diff files)"; fi; }
marker_row() { grep -P '^model_type\.layout\t' "$1" | cut -f1,2; }
{
  check "run1 exit 0" "grep -q '^exit code: rc=0$' '$EVID/migrate_run1.txt'"
  check "run2 exit 0" "grep -q '^exit code: rc=0$' '$EVID/migrate_run2.txt'"
  check "run1 logs cell D" "grep -q 'model_type layout step.*\"cell\": \"D\"' '$EVID/migrate_run1.txt'"
  check "run2 logs cell A" "grep -q 'model_type layout step.*\"cell\": \"A\"' '$EVID/migrate_run2.txt'"
  check "no row renumbered" "! grep -q 'renumbered a decision model' '$EVID/migrate_run1.txt' '$EVID/migrate_run2.txt'"
  check "tenant_model identical pre/run1/run2" "cmp -s '$EVID/pre/tenant_model.tsv' '$EVID/run1/tenant_model.tsv' && cmp -s '$EVID/run1/tenant_model.tsv' '$EVID/run2/tenant_model.tsv'"
  check "no marker before run1" "[ -z \"\$(marker_row '$EVID/pre/system_settings.tsv')\" ]"
  check "run1 wrote the marker row" "[ \"\$(marker_row '$EVID/run1/system_settings.tsv')\" = \"$(printf 'model_type.layout\tvision128-decision512')\" ]"
  check "run2 left the marker row (update_time too)" "[ \"\$(grep -P '^model_type\\.layout\\t' '$EVID/run1/system_settings.tsv')\" = \"\$(grep -P '^model_type\\.layout\\t' '$EVID/run2/system_settings.tsv')\" ]"
  info "schema identical pre/run1" "[ ! -s '$EVID/diff_pre_run1_schema.txt' ]"
  info "only system_settings changed pre/run1" "[ \"\$(grep -c '^>' '$EVID/diff_pre_run1_table_md5.txt')\" = 1 ] && grep -q '^> system_settings' '$EVID/diff_pre_run1_table_md5.txt'"
  info "system_settings delta pre/run1 is the marker row only" "[ \"\$(diff <(cut -f1,2 '$EVID/pre/system_settings.tsv') <(cut -f1,2 '$EVID/run1/system_settings.tsv') | grep '^[<>]')\" = \"$(printf '> model_type.layout\tvision128-decision512')\" ]"
  info "run2 changed nothing at all" "[ ! -s '$EVID/diff_run1_run2_table_md5.txt' ] && [ ! -s '$EVID/diff_run1_run2_schema.txt' ]"
} | tee "$EVID/checks.txt"
echo "finished: $(date -u +%FT%TZ)" >> "$EVID/setup.txt"
