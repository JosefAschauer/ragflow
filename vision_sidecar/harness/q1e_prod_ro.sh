#!/usr/bin/env bash
# Gate Q1 slice Q1-e2 READ-ONLY production MySQL helper (plan docs/develop/audits/go_query_seam_20261008/
# q1e2_plan_v2.md "Shared runtimes and production idle", v2.1 N6/N8, v2.2 M2). Copied from the Gate SV helper and
# extended. Never changes production:
#   - one SELECT/SHOW/DESCRIBE statement; refused: ';', any backslash (mysql client commands such as \! and \.),
#     FOR UPDATE, FOR SHARE, LOCK IN SHARE MODE, GET_LOCK, INTO OUTFILE, INTO DUMPFILE;
#   - the session is opened with SET SESSION TRANSACTION READ ONLY (mysql --init-command), and the client runs with
#     --skip-system-command (rf-mysql-1's client is 8.4.5, which has it);
#   - every docker call runs under timeout; the password travels on stdin into the container, never on a command line
#     and never printed.
#
# Usage
#   q1e_prod_ro.sh '<statement>'     prints the mysql --batch output (header line, then rows)
#   q1e_prod_ro.sh idle              the production idle check (v2.2 M2), production-wide, no age cut:
#                                      active = rows with progress >= 0 AND progress < 1 (any update_time), except
#                                      the known-stale rows below (a NULL update_time never matches one: active)
#                                      stale_known = known-stale rows still unfinished (recorded)
#                                      null_update_time = rows with update_time IS NULL (recorded)
#                                    prints one JSON line; exit 0 only when active == 0, exit 3 when production is busy
set -u
# Known-stale production tasks (operator ruling 2026-10-12): 9 graphrag and 2 visual_graph dataset-level tasks
# abandoned part-way, last updated 2026-07-20 .. 2026-08-01. Each is matched on (id, update_time), so a task that
# resumes (its update_time moves) counts as active again. Any other unfinished task makes production busy.
STALE="('57f9aeba840a11f1acb45b5b98348cda',1784532040444),('5dd6fa56841211f1bcfc2580a5a7e954',1784535400798),('eaa9b3f4840f11f1bcf647b27d87b763',1784535434169),('76fb950e840e11f198de4b1c091a2ef1',1784535485250),('b6eb3d18841d11f185cdeb2f400458c9',1784539858299),('6d888c92845511f18a6e359bd8856553',1784563895932),('01a01614846211f180e347cb6f43d29b',1784618039880),('364c244884d511f1b6a155308817def2',1784620075228),('85dc2c1a84da11f190c2558c0e11ac82',1784620981711),('5bfda9788b1f11f1929b1f94b3ee52c8',1785310222880),('fefd8e2c8d9511f1a2b67dc5da5b98f6',1785607798002)"
T_CONF=${Q1E_PROD_RO_CONF_TIMEOUT:-20}
T_SQL=${Q1E_PROD_RO_SQL_TIMEOUT:-60}

refuse() { echo "refused: $1" >&2; exit 2; }

check() {
  local q="$1" low
  case "$q" in *';'*) refuse "one statement, no ';'";; esac
  case "$q" in *'\'*) refuse "no backslash (mysql client commands)";; esac
  case "$q" in *'/*'*|*'#'*|*'--'*) refuse "no SQL comments (they would split the keywords checked below)";; esac
  low=$(printf '%s' "$q" | tr 'A-Z' 'a-z' | tr '\n\t' '  ' | sed -E 's/[[:space:]]+/ /g; s/^ //')
  case "$low" in select\ *|show\ *|describe\ *) ;; *) refuse "not a read-only statement";; esac
  case "$low" in *"for update"*|*"for share"*|*"lock in share mode"*|*"get_lock"*) refuse "locking clause";; esac
  case "$low" in *"into outfile"*|*"into dumpfile"*) refuse "file write";; esac
}

run() {
  check "$1"
  timeout "$T_CONF" docker exec ragflow_test sh -c "sed -n '/^mysql/,/^\$/p' /ragflow/conf/service_conf.yaml | grep password | sed -E \"s/.*password: *'?([^']*)'?.*/\\1/\"" |
    timeout "$T_SQL" docker exec -i rf-mysql-1 sh -c 'read -r MYSQL_PWD; export MYSQL_PWD; exec mysql -uroot rag_flow --batch --skip-system-command --init-command="SET SESSION TRANSACTION READ ONLY" -e "$1"' sh "$1"
}

if [ "${1:-}" = idle ]; then
  out=$(run "SELECT COALESCE(SUM(progress >= 0 AND progress < 1 AND (update_time IS NULL OR (id, update_time) NOT IN ($STALE))), 0) AS active, COALESCE(SUM(progress >= 0 AND progress < 1 AND (id, update_time) IN ($STALE)), 0) AS stale_known, SUM(update_time IS NULL) AS null_update_time, SUM(progress IS NULL) AS null_progress, COUNT(*) AS total, @@session.transaction_read_only AS ro FROM task") || {
    echo '{"check":"prod_idle","error":"query failed"}'; exit 4; }
  row=$(printf '%s\n' "$out" | tail -n 1)
  set -- $row
  active=${1:-x}; stale=${2:-x}; nullu=${3:-x}; nullp=${4:-x}; total=${5:-x}; ro=${6:-x}
  [ "$active" = NULL ] && active=0
  [ "$nullu" = NULL ] && nullu=0
  [ "$nullp" = NULL ] && nullp=0
  printf '{"check":"prod_idle","at":"%s","active":%s,"stale_known":%s,"null_update_time":%s,"null_progress":%s,"total":%s,"session_read_only":%s}\n' \
    "$(date -u +%FT%TZ)" "$active" "$stale" "$nullu" "$nullp" "$total" "$ro"
  case "$active" in ''|*[!0-9]*) exit 4;; esac
  [ "$ro" = 1 ] || exit 4
  [ "$active" = 0 ] || exit 3
  exit 0
fi

[ $# -eq 1 ] || { echo "usage: q1e_prod_ro.sh '<SELECT ...>' | idle" >&2; exit 2; }
run "$1"
