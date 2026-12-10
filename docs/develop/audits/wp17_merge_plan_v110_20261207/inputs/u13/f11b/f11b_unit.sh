#!/usr/bin/env bash
# F11b: run ONE carried live qdrant test against the lab qdrant-go, under
# wp17 internal/engine/qdrant/CONFORMANCE.md §Execution gate (plan: plan.md).
#   f11b_unit.sh skipcheck            the binary with no opt-in env, --network none: all four skip
#   f11b_unit.sh <unit> <prefix>      unit = vision | text | docengine | count
# One unit per invocation; stops at the first failed check. Writes evidence to
# res/<unit>_<prefix>/ (all .txt). Never deletes anything except, after a run,
# a leftover that is exactly one of the unit's own expected collection names.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
BIN=/home/jo/rf/ragflow-go-lab/build-wp17/tmp/f11b_qdrant_static.test
BIN_SHA=b7923432b8d55a07c3969a45848d37a881d9a23dc3312863381c5dda7078a618
RUNNER=curlimages/curl@sha256:d9b4541e214bcd85196d6e92e2753ac6d0ea699f0af5741f8c6cccbfcf00ef4b
NET=ragflow-go-lab_qdrant-go-private
QIMG=sha256:92c4050629efe895f87dafd2830f1cd4d0532bc9967b777cab979ebda71612b3
QIP=172.20.0.2
LAB_MEMBERS="qdrant-go ragflow-go-app-api-1 ragflow-go-app-ingestor-1 ragflow-go-stack-kvrocks-go-1 ragflow-go-stack-minio-go-1 ragflow-go-stack-mysql-go-1 ragflow-go-stack-nats-go-1 ragflow-go-web-web-1"
PROD="qdrant ragflow_test rf-mysql-1 rf-redis-1 rf-minio-1 rf-chat-gui"
die() { echo "F11B STOP: $*" >&2; exit 1; }
[ "$(sha256sum "$BIN" | cut -d' ' -f1)" = "$BIN_SHA" ] || die "binary sha mismatch"

if [ "${1:-}" = skipcheck ]; then
  timeout 120 docker run --rm --name f11b_skipcheck --network none --read-only --tmpfs /tmp --user 1000:1000 \
    --cap-drop ALL --security-opt no-new-privileges --memory 512m --pids-limit 64 \
    --mount type=bind,src="$BIN",dst=/runner/qdrantcontract.test,readonly --entrypoint /runner/qdrantcontract.test "$RUNNER" \
    -test.run '^(TestVisionStoreQdrant119|TestTextSimilarityVectorDeleteQdrant119|TestDocEngineQdrantLive|TestCountVisionPointsOnLabQdrant)$' \
    -test.v -test.count=1 2>&1 | tee "$HERE/res/skipcheck.txt"
  exit "${PIPESTATUS[0]}"
fi

unit=${1:?unit}; P=${2:?prefix}
[[ "$P" =~ ^ragflow_conformance_([a-z0-9]{12,24})$ ]] || die "prefix $P"
case "$unit" in
  vision)    TEST=TestVisionStoreQdrant119;              EXPECT="${P}_vision" ;;
  text)      TEST=TestTextSimilarityVectorDeleteQdrant119; EXPECT="${P}_text" ;;
  docengine) TEST=TestDocEngineQdrantLive;               EXPECT="${P}_text ragflow_doc_meta_${P}tenant" ;;
  count)     h() { printf '%s' "$P/$1" | sha256sum | cut -c1-32; }
             TEST=TestCountVisionPointsOnLabQdrant;      EXPECT="ragflow_$(h tenant)_$(h kb)_g4_vision ragflow_$(h tenant)_vision" ;;
  *) die "unit $unit" ;;
esac
OUT="$HERE/res/${unit}_${P#ragflow_conformance_}"
[ ! -e "$OUT" ] || die "$OUT exists: prefix already used"
mkdir -p "$OUT"
CTR="f11b_${unit}_${P#ragflow_conformance_}"
qcurl() { timeout 30 docker run --rm --network "$NET" --read-only --cap-drop ALL "$RUNNER" -sS -m 20 "$@"; }
names() { qcurl "http://$QIP:6333/collections" | python3 -I -c 'import json,sys; d=json.load(sys.stdin); assert d["status"]=="ok"; print("\n".join(sorted(c["name"] for c in d["result"]["collections"])))'; }
prod_snap() { for c in $PROD; do timeout 10 docker inspect -f '{{.Name}} {{.Id}} {{.State.StartedAt}} {{.State.Status}}' "$c"; done; }

# --- preflight (substitutes for the stale gomigration runtime stage; see res/preflight_tool_drift.txt)
{
  echo "unit=$unit test=$TEST prefix=$P expect=[$EXPECT] at $(date -u +%FT%TZ)"
  echo "binary sha256 $BIN_SHA; runner $RUNNER"
  timeout 10 docker inspect -f 'name={{.Name}} image={{.Image}} cfgimage={{.Config.Image}} status={{.State.Status}} started={{.State.StartedAt}} restarts={{.RestartCount}} mem={{.HostConfig.Memory}} nanocpus={{.HostConfig.NanoCpus}} pids={{.HostConfig.PidsLimit}} portbindings={{json .HostConfig.PortBindings}} ports={{json .NetworkSettings.Ports}} nets={{range $k,$v := .NetworkSettings.Networks}}{{$k}}:{{$v.IPAddress}} {{end}}' qdrant-go
  timeout 10 docker inspect -f '{{range .Mounts}}mount {{.Type}} {{.Source}} -> {{.Destination}} rw={{.RW}}{{println}}{{end}}' qdrant-go
  timeout 10 docker network inspect -f 'internal={{.Internal}} members={{range .Containers}}{{.Name}} {{end}}' "$NET"
  df -BG --output=target,avail /home/jo/rf/ragflow-go-lab/qdrant /
} > "$OUT/preflight.txt"
pf=$(cat "$OUT/preflight.txt")
grep -q "name=/qdrant-go image=$QIMG " <<<"$pf" || die "qdrant-go image/name"
grep -q 'status=running' <<<"$pf" || die "qdrant-go not running"
grep -q 'portbindings={} ' <<<"$pf" || grep -q 'portbindings=null ' <<<"$pf" || die "qdrant-go has port bindings"
grep -q "nets=$NET:$QIP $" <<<"$pf" || die "qdrant-go networks"
grep -q 'mem=12884901888 nanocpus=2000000000 pids=256' <<<"$pf" || die "qdrant-go limits"
grep -q 'internal=true' <<<"$pf" || die "$NET not internal"
members=$(grep -o 'members=.*' <<<"$pf" | cut -d= -f2 | tr ' ' '\n' | sed '/^$/d' | sort | tr '\n' ' ')
[ "$members" = "$(tr ' ' '\n' <<<"$LAB_MEMBERS" | sort | tr '\n' ' ')" ] || die "unexpected $NET members: $members"
for c in $PROD; do grep -qw -- "$c" <<<"$members" && die "production container $c on $NET"; done
# reserves: data >= 100 GiB, root >= 30 GiB
read -r dfree rfree < <(df -BG --output=avail /home/jo/rf/ragflow-go-lab/qdrant / | tail -2 | tr -d 'G ' | tr '\n' ' ')
[ "$dfree" -ge 100 ] && [ "$rfree" -ge 30 ] || die "disk reserves data=${dfree}G root=${rfree}G"

# --- reachability: qdrant-go by name answers 1.19.x; production paths must fail
prodip=$(timeout 10 docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}} {{end}}' qdrant)
{
  echo "qdrant-go by name: $(qcurl http://qdrant-go:6333/ | grep -o '"version":"[^"]*"')"
  for target in $prodip 172.18.0.1 172.20.0.1 qdrant; do
    if qcurl -m 5 -o /dev/null "http://$target:6333/healthz" 2>/dev/null; then echo "REACHABLE $target:6333"; else echo "blocked $target:6333"; fi
  done
  echo "production qdrant ip(s): $prodip"
} > "$OUT/reach.txt"
grep -q '"version":"1\.19\.' "$OUT/reach.txt" || die "qdrant-go version"
! grep -q REACHABLE "$OUT/reach.txt" || die "a production path is reachable"

prod_snap > "$OUT/prod_before.txt"
names > "$OUT/collections_before.txt"
grep -q "${P#ragflow_conformance_}" "$OUT/collections_before.txt" && die "a collection already carries the prefix id"
for e in $EXPECT; do grep -qx -- "$e" "$OUT/collections_before.txt" && die "$e exists before the run"; done

# --- run: one test, anchored; container named so a hung run can be removed
set +e
timeout 200 docker run --rm --name "$CTR" --network "$NET" --read-only --tmpfs /tmp --user 1000:1000 \
  --cap-drop ALL --security-opt no-new-privileges --memory 512m --pids-limit 64 \
  --mount type=bind,src="$BIN",dst=/runner/qdrantcontract.test,readonly \
  -e QDRANT_CONFORMANCE_ENDPOINT=http://qdrant-go:6333 -e QDRANT_CONFORMANCE_PREFIX="$P" \
  --entrypoint /runner/qdrantcontract.test "$RUNNER" \
  -test.run "^${TEST}\$" -test.v -test.count=1 -test.timeout=150s > "$OUT/test.txt" 2>&1
rc=$?
docker rm -f "$CTR" > /dev/null 2>&1
set -e
echo "rc=$rc" >> "$OUT/test.txt"

# --- post: full collection-list diff, production unchanged
names > "$OUT/collections_after.txt"
diff "$OUT/collections_before.txt" "$OUT/collections_after.txt" > "$OUT/collections_diff.txt" || true
prod_snap > "$OUT/prod_after.txt"
left=$(grep '^>' "$OUT/collections_diff.txt" | cut -c3- || true)
gone=$(grep '^<' "$OUT/collections_diff.txt" | cut -c3- || true)
for c in $left; do
  if grep -qwx -- "$c" < <(tr ' ' '\n' <<<"$EXPECT"); then
    echo "leftover own collection $c: deleting" | tee -a "$OUT/cleanup.txt"
    qcurl -X DELETE "http://$QIP:6333/collections/$c" >> "$OUT/cleanup.txt" 2>&1 || echo "cleanup FAILED $c" | tee -a "$OUT/cleanup.txt"
  else
    echo "UNEXPECTED new collection $c: not touched" | tee -a "$OUT/cleanup.txt"
  fi
done
[ -n "$left" ] && { names > "$OUT/collections_after_cleanup.txt"; diff "$OUT/collections_before.txt" "$OUT/collections_after_cleanup.txt" >> "$OUT/cleanup.txt" || true; }
diff "$OUT/prod_before.txt" "$OUT/prod_after.txt" > /dev/null || die "production containers changed (see prod_*.txt)"
[ -z "$gone" ] || die "collections disappeared: $gone"
[ -z "$left" ] || die "collections were left (see cleanup.txt)"
runs=$(grep -c "^=== RUN   ${TEST}\$" "$OUT/test.txt" || true)
[ "$rc" = 0 ] && [ "$runs" = 1 ] && grep -q "^--- PASS: ${TEST} " "$OUT/test.txt" && grep -qx PASS "$OUT/test.txt" \
  && ! grep -q -- '--- FAIL\|--- SKIP' "$OUT/test.txt" || die "test gate (rc=$rc runs=$runs), see test.txt"
echo "F11B UNIT PASS: $unit $TEST $P" | tee "$OUT/verdict.txt"
