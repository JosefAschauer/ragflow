# lib.sh (source it) — helpers for the P5 U2 exclusive large re-parse queue (lab only).
# SQL: the operator's root form under timeout 20. API: the WP9 token helpers (token from the identity file, passed on
# stdin, never printed or saved). Every docker call runs under timeout.
EV=/home/jo/rf/ragflow_go/docs/develop/audits/vision_critical_path_20261018/p5_u2_exclusive_runs
S=$EV/scripts
B=http://127.0.0.1:9380/api/v1
C=ragflow-go-app-ingestor-1
A=ragflow-go-app-api-1
TCM=415b04a62bad11f1b4cf95d41b044d0b
PSY=119fa2d4b2a511f181271de208d4ec14
# SQL "query": tab-separated rows, no header; the password warning is dropped. Exit status of mysql is kept.
SQL() { timeout 20 docker exec ragflow-go-stack-mysql-go-1 sh -c 'mysql -uroot -p"$(cat $MYSQL_ROOT_PASSWORD_FILE)" ragflow_go -N -e "$1"' sh "$1" 2> >(grep -v 'Using a password on the command line' >&2); }
_tok() { local T; T=$(cat /home/jo/rf/config_go/secrets/identity/tcm-copy-api-token); case "$T" in Bearer*) printf '%s\n' "$T";; *) printf 'Bearer %s\n' "$T";; esac; }
# AJ METHOD PATH BODY: JSON call with the API token (body as a string)
AJ() { { _tok; printf '%s' "$3"; } | timeout 600 docker exec -i $A sh -c "read -r T; curl -sS -m 580 -X $1 -H \"Authorization: \$T\" -H 'Content-Type: application/json' --data-binary @- '$B$2'"; }
AG() { _tok | timeout 120 docker exec -i $A sh -c "read -r T; curl -sS -m 100 -H \"Authorization: \$T\" '$B$1'"; }
cgroup_dir() { local id; id=$(timeout 20 docker inspect -f '{{.Id}}' $C) || return 1; echo /sys/fs/cgroup/system.slice/docker-$id.scope; }
oom_kill() { awk '$1=="oom_kill"{print $2}' "$1/memory.events"; }
# cgroup_cmdlines CG: one line per process of the ingestor cgroup, its cmdline with spaces (read from the host: no
# process of ours is in that cgroup, so nothing matches itself)
cgroup_cmdlines() { local p; for p in $(cat "$1/cgroup.procs"); do tr '\0' ' ' < /proc/$p/cmdline 2>/dev/null; echo; done; }
# preflight CG: prints "act=N typed=N children=N abstain=N" and returns 0 only when all four are 0
preflight() {
  local act typed kids ab cl
  act=$(SQL "select count(*) from ingestion_task where status in ('CREATED','SCHEDULED','RUNNING','STOPPING')") || act=ERR
  typed=$(SQL "select count(*) from task where task_type<>'' and task_type<>'visual_graph_due' and progress>=0 and progress<1") || typed=ERR
  cl=$(cgroup_cmdlines "$1") || cl=ERR
  kids=$(printf '%s\n' "$cl" | grep -c '/sidecar/canonical\.py')
  ab=$(printf '%s\n' "$cl" | grep -c -- '--fork-abstain')
  echo "act=$act typed=$typed children=$kids abstain=$ab"
  [ "$act" = 0 ] && [ "$typed" = 0 ] && [ "$kids" = 0 ] && [ "$ab" = 0 ] && [ "$cl" != ERR ]
}
