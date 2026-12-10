#!/usr/bin/env bash
# F11b: run ONE carried live qdrant test against the lab qdrant-go, under
# wp17 internal/engine/qdrant/CONFORMANCE.md §Execution gate (plan: plan.md, sol r1 fixes folded).
#   f11b_unit.sh skipcheck            the binary with no opt-in env, --network none: all four skip
#   f11b_unit.sh preflight            the docker/df/MySQL checks only; no Qdrant contact, no prefix used
#   f11b_unit.sh <unit> <prefix>      unit = vision | text | docengine | count
# One unit per invocation; stops at the first failed check. Evidence goes to
# res/<unit>_<prefix id>/ (all .txt). This script deletes no collection: a
# leftover is reported and inspected by hand (CONFORMANCE.md:47-49).
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
BIN=/home/jo/rf/ragflow-go-lab/build-wp17/tmp/f11b_qdrant_static.test
BIN_SHA=b7923432b8d55a07c3969a45848d37a881d9a23dc3312863381c5dda7078a618
RUNNER=curlimages/curl@sha256:d9b4541e214bcd85196d6e92e2753ac6d0ea699f0af5741f8c6cccbfcf00ef4b
NET=ragflow-go-lab_qdrant-go-private
QIMG=sha256:92c4050629efe895f87dafd2830f1cd4d0532bc9967b777cab979ebda71612b3
QCFG=qdrant/qdrant@sha256:057ee3a8da769fe7310dd3537b4dc7583bf87a95ce8ac43c0af5a46bc580d1fc
QIP=172.20.0.2
DATA=/home/jo/rf/ragflow-go-lab/qdrant
QMOUNTS="bind|$DATA|/qdrant/storage|true
bind|/home/jo/rf/config_go/qdrant-go.yaml|/qdrant/config/production.yaml|false"
LAB_MEMBERS="qdrant-go ragflow-go-app-api-1 ragflow-go-app-ingestor-1 ragflow-go-stack-kvrocks-go-1 ragflow-go-stack-minio-go-1 ragflow-go-stack-mysql-go-1 ragflow-go-stack-nats-go-1 ragflow-go-web-web-1"
PROD="qdrant ragflow_test rf-mysql-1 rf-redis-1 rf-minio-1 rf-chat-gui"
GIB=$((1024 * 1024 * 1024))
CID=""; FINISHED=""
die() { echo "F11B STOP: $*" >&2; FINISHED=stop; exit 1; }
on_exit() {
  local rc=$?
  if [ -n "$CID" ] && [ -s "$CID" ]; then docker rm -f "$(cat "$CID")" > /dev/null 2>&1 || echo "F11B: rm of runner $(cat "$CID") failed" >&2; fi
  [ -n "$CID" ] && rm -f "$CID"
  [ -z "$FINISHED" ] && [ "$rc" != 0 ] && echo "F11B STOP: unexpected exit rc=$rc (no verdict; check Qdrant collections by hand)" >&2
  return 0
}
trap on_exit EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
[ "$(sha256sum "$BIN" | cut -d' ' -f1)" = "$BIN_SHA" ] || die "binary sha mismatch"

if [ "${1:-}" = skipcheck ]; then
  CID=$(mktemp -u -t f11b_cid.XXXXXX)
  set +e
  timeout 120 docker run --rm --cidfile "$CID" --network none --read-only --tmpfs /tmp --user 1000:1000 \
    --cap-drop ALL --security-opt no-new-privileges --memory 512m --pids-limit 64 \
    --mount type=bind,src="$BIN",dst=/runner/qdrantcontract.test,readonly --entrypoint /runner/qdrantcontract.test "$RUNNER" \
    -test.run '^(TestVisionStoreQdrant119|TestTextSimilarityVectorDeleteQdrant119|TestDocEngineQdrantLive|TestCountVisionPointsOnLabQdrant)$' \
    -test.v -test.count=1 > "$HERE/res/skipcheck.txt" 2>&1
  rc=$?
  set -e
  echo "rc=$rc" >> "$HERE/res/skipcheck.txt"
  skips=$(grep -c '^--- SKIP: ' "$HERE/res/skipcheck.txt" || true)
  [ "$rc" = 0 ] && [ "$skips" = 4 ] && grep -qx PASS "$HERE/res/skipcheck.txt" || die "skipcheck rc=$rc skips=$skips"
  FINISHED=ok; echo "F11B SKIPCHECK PASS: 4 skips"; exit 0
fi

mode=${1:?mode}
qcurl() { timeout 30 docker run --rm --network "$NET" --read-only --cap-drop ALL "$RUNNER" -sS -m 20 "$@"; }
names() { qcurl "http://$QIP:6333/collections" | python3 -I -c 'import json,sys; d=json.load(sys.stdin); assert d["status"]=="ok"; print("\n".join(sorted(c["name"] for c in d["result"]["collections"])))'; }
prod_snap() {  # all six lines or failure (sol r2 R2-1)
  local c line
  for c in $PROD; do
    line=$(timeout 10 docker inspect -f '{{.Name}} {{.Id}} {{.Image}} {{.State.StartedAt}} {{.State.Status}}' "$c") || return 1
    [ -n "$line" ] || return 1
    echo "$line"
  done
}
running_tasks() { timeout 30 docker exec -i ragflow-go-stack-mysql-go-1 sh -c 'MYSQL_PWD=$(cat /run/secrets/mysql-password) mysql -ugolab ragflow_go -N -e "select count(*) from ingestion_task where status in (\"RUNNING\",\"STOPPING\")"'; }

# --- preflight: daemon, df and lab MySQL only (substitutes for the stale gomigration runtime stage)
preflight() {  # $1 = output file
  local out=$1 pf members dev_data dev_root avail_data avail_root c n
  prod_snap > "${out%.txt}_prod.txt" || die "production baseline unreadable"
  {
    timeout 10 docker inspect -f 'name={{.Name}} image={{.Image}} cfgimage={{.Config.Image}} project={{index .Config.Labels "com.docker.compose.project"}} service={{index .Config.Labels "com.docker.compose.service"}} status={{.State.Status}} started={{.State.StartedAt}} restarts={{.RestartCount}} mem={{.HostConfig.Memory}} memswap={{.HostConfig.MemorySwap}} nanocpus={{.HostConfig.NanoCpus}} pids={{.HostConfig.PidsLimit}} log={{.HostConfig.LogConfig.Type}}:{{json .HostConfig.LogConfig.Config}} portbindings={{json .HostConfig.PortBindings}} ports={{json .NetworkSettings.Ports}} nets={{range $k,$v := .NetworkSettings.Networks}}{{$k}}:{{$v.IPAddress}} {{end}}' qdrant-go
    timeout 10 docker inspect -f '{{range .Mounts}}{{.Type}}|{{.Source}}|{{.Destination}}|{{.RW}}{{println}}{{end}}' qdrant-go | sed '/^$/d' | sort | sed 's/^/mount /'
    timeout 10 docker network inspect -f 'internal={{.Internal}} members={{range .Containers}}{{.Name}} {{end}}' "$NET"
    n=$(running_tasks) || die "ingestion task query failed"
    echo "running_ingestion_tasks=$n"
    stat -c 'dev %n %d' "$DATA" /
    df -B1 --output=target,avail "$DATA" /
  } > "$out" || die "preflight read failed"
  pf=$(cat "$out")
  for want in "name=/qdrant-go image=$QIMG cfgimage=$QCFG project=ragflow-go-lab service=qdrant-go status=running " \
              " mem=12884901888 memswap=12884901888 nanocpus=2000000000 pids=256 " \
              ' log=json-file:{"max-file":"3","max-size":"10m"} ' " nets=$NET:$QIP " 'internal=true ' 'running_ingestion_tasks=0'; do
    grep -qF -- "$want" <<<"$pf" || die "preflight mismatch: want [$want]"
  done
  grep -qE ' portbindings=(\{\}|null) ' <<<"$pf" || die "qdrant-go has port bindings"
  grep -qE ' ports=(\{\}|null|\{"6333/tcp":null,"6334/tcp":null\}) ' <<<"$pf" || die "qdrant-go publishes ports"
  [ "$(grep '^nets=\| nets=' <<<"$pf" | grep -o 'nets=.*' | wc -w)" = 1 ] || die "qdrant-go on more than one network"
  [ "$(grep '^mount ' <<<"$pf" | cut -c7-)" = "$(sort <<<"$QMOUNTS")" ] || die "qdrant-go mounts differ"
  members=$(grep -o 'members=.*' <<<"$pf" | cut -d= -f2 | tr ' ' '\n' | sed '/^$/d' | sort | tr '\n' ' ')
  [ "$members" = "$(tr ' ' '\n' <<<"$LAB_MEMBERS" | sort | tr '\n' ' ')" ] || die "unexpected $NET members: $members"
  for c in $PROD; do tr ' ' '\n' <<<"$members" | grep -qxF -- "$c" && die "production container $c on $NET"; done
  dev_data=$(stat -c %d "$DATA"); dev_root=$(stat -c %d /)
  avail_data=$(df -B1 --output=avail "$DATA" | tail -1 | tr -d ' '); avail_root=$(df -B1 --output=avail / | tail -1 | tr -d ' ')
  if [ "$dev_data" = "$dev_root" ]; then  # one pool: the two reserves add up
    [ "$avail_data" -ge $((130 * GIB)) ] || die "shared data/root pool has $avail_data bytes, want >= 130 GiB"
  else
    [ "$avail_data" -ge $((100 * GIB)) ] && [ "$avail_root" -ge $((30 * GIB)) ] || die "reserves data=$avail_data root=$avail_root"
  fi
}

if [ "$mode" = preflight ]; then
  out="$HERE/res/preflight_dry_$(date -u +%Y%m%dT%H%M%SZ).txt"
  preflight "$out"; FINISHED=ok; echo "F11B PREFLIGHT PASS: $out"; exit 0
fi

unit=$mode; P=${2:?prefix}
[[ "$P" =~ ^ragflow_conformance_([a-z0-9]{12,24})$ ]] || die "prefix $P"
case "$unit" in
  vision)    TEST=TestVisionStoreQdrant119;                EXPECT="${P}_vision" ;;
  text)      TEST=TestTextSimilarityVectorDeleteQdrant119; EXPECT="${P}_text" ;;
  docengine) TEST=TestDocEngineQdrantLive;                 EXPECT="${P}_text ragflow_doc_meta_${P}tenant" ;;
  count)     h() { printf '%s' "$P/$1" | sha256sum | cut -c1-32; }
             TEST=TestCountVisionPointsOnLabQdrant;        EXPECT="ragflow_$(h tenant)_$(h kb)_g4_vision ragflow_$(h tenant)_vision" ;;
  *) die "unit $unit" ;;
esac
ID=${P#ragflow_conformance_}
OUT="$HERE/res/${unit}_$(sed -E "s/([0-9]{8})([0-9]+)$/-\1-\2/" <<<"$ID")"  # split the digit run: .gitignore:64 drops 10+ hex runs
[ ! -e "$OUT" ] || die "$OUT exists: prefix already used"
TMPPF=$(mktemp -t f11b_pf.XXXXXX)
preflight "$TMPPF"
mkdir -p "$OUT"; mv "$TMPPF" "$OUT/preflight.txt"; mv "${TMPPF}_prod.txt" "$OUT/prod_before.txt"
echo "unit=$unit test=$TEST prefix=$P expect=[$EXPECT] at $(date -u +%FT%TZ); binary $BIN_SHA; runner $RUNNER" > "$OUT/unit.txt"

# --- reachability: qdrant-go by name answers 1.19.x; every production path must fail to connect.
# Accepted failures: curl rc 7 (refused/unreachable) or 28 with time_connect 0 (connect timed out),
# and rc 6 (unresolvable) for the name probe only. Anything else (docker rc 125, outer timeout 124, a connect) stops.
prodip=$(timeout 10 docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}} {{end}}' qdrant | xargs)
[ -n "$prodip" ] || die "production qdrant IP unresolved"
probe() {  # $1 target, $2 allowed rc list
  local w rc
  set +e
  w=$(timeout 30 docker run --rm --network "$NET" --read-only --cap-drop ALL "$RUNNER" -sS -o /dev/null --connect-timeout 5 -m 8 \
      -w '%{time_connect}' "http://$1:6333/healthz" 2>/dev/null)
  rc=$?
  set -e
  echo "probe $1:6333 rc=$rc time_connect=$w"
  case " $2 " in *" $rc "*) ;; *) return 1 ;; esac
  [ "$rc" != 28 ] || [ "$w" = 0.000000 ] || return 1
}
{
  echo "production qdrant ip(s): $prodip"
  echo "qdrant-go by name: $(qcurl http://qdrant-go:6333/ | grep -o '"version":"[^"]*"')"
} > "$OUT/reach.txt"
grep -q '"version":"1\.19\.' "$OUT/reach.txt" || die "qdrant-go version"
for t in $prodip 172.18.0.1 172.20.0.1; do probe "$t" "7 28" >> "$OUT/reach.txt" || die "production path $t not proven blocked (reach.txt)"; done
probe qdrant "6 7 28" >> "$OUT/reach.txt" || die "name qdrant not proven blocked (reach.txt)"

names > "$OUT/collections_before.txt" || die "collection list unreadable before the run"
grep -qF -- "$ID" "$OUT/collections_before.txt" && die "a collection already carries the prefix id"
for e in $EXPECT; do grep -qxF -- "$e" "$OUT/collections_before.txt" && die "$e exists before the run"; done

# --- run: one test, anchored; the runner is removed by its container id
CID=$(mktemp -u -t f11b_cid.XXXXXX)
set +e
timeout 200 docker run --rm --cidfile "$CID" --name "f11b_${unit}_${ID}" --network "$NET" --read-only --tmpfs /tmp --user 1000:1000 \
  --cap-drop ALL --security-opt no-new-privileges --memory 512m --pids-limit 64 \
  --mount type=bind,src="$BIN",dst=/runner/qdrantcontract.test,readonly \
  -e QDRANT_CONFORMANCE_ENDPOINT=http://qdrant-go:6333 -e QDRANT_CONFORMANCE_PREFIX="$P" \
  --entrypoint /runner/qdrantcontract.test "$RUNNER" \
  -test.run "^${TEST}\$" -test.v -test.count=1 -test.timeout=150s > "$OUT/test.txt" 2>&1
rc=$?
set -e
echo "rc=$rc" >> "$OUT/test.txt"
rm -f "$CID"; CID=""  # --rm already removed the runner (sol r2 R2-2)

# --- post: full collection-list diff, production unchanged; nothing is deleted here
names > "$OUT/collections_after.txt" || die "collection list unreadable AFTER the run: check $EXPECT by hand"
set +e; diff "$OUT/collections_before.txt" "$OUT/collections_after.txt" > "$OUT/collections_diff.txt"; drc=$?; set -e
[ "$drc" -le 1 ] || die "diff failed rc=$drc"
prod_snap > "$OUT/prod_after.txt" || die "production snapshot unreadable after the run"
left=$(grep '^>' "$OUT/collections_diff.txt" | cut -c3- || true)
gone=$(grep '^<' "$OUT/collections_diff.txt" | cut -c3- || true)
for c in $left; do
  if tr ' ' '\n' <<<"$EXPECT" | grep -qxF -- "$c"; then echo "LEFTOVER own name $c: inspect by hand" >> "$OUT/leftover.txt"
  else echo "UNEXPECTED new collection $c" >> "$OUT/leftover.txt"; fi
done
cmp -s "$OUT/prod_before.txt" "$OUT/prod_after.txt" || die "production containers changed (see prod_*.txt)"
[ -z "$gone" ] || die "collections disappeared: $gone"
[ -z "$left" ] || die "collections were left (see leftover.txt); no cleanup attempted"
runs=$(grep -c "^=== RUN   ${TEST}\$" "$OUT/test.txt" || true)
[ "$rc" = 0 ] && [ "$runs" = 1 ] && grep -q "^--- PASS: ${TEST} " "$OUT/test.txt" && grep -qx PASS "$OUT/test.txt" \
  && ! grep -q -- '--- FAIL\|--- SKIP' "$OUT/test.txt" || die "test gate (rc=$rc runs=$runs), see test.txt"
FINISHED=ok
echo "F11B UNIT PASS: $unit $TEST $P" | tee "$OUT/verdict.txt"
