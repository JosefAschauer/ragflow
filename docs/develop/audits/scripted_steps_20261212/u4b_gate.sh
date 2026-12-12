#!/usr/bin/env bash
# Scripted-steps trial: the fixed command list of RC-649 U4b / RC-672 (rc672_u4b_design_20261212.md r1). Adapted
# from u4_gate.sh: the MySQL tier is replaced by a Qdrant tier on the lab's qdrant-go (the rc644 harness), and
# mutants are routed by prefix. Each subcommand stops at its first failed step and prints
# `STOP step=<name>: <reason>` plus the log path; on success it prints `ok` lines only.
#
#   u4b_gate.sh go        gofmt on touched Go files, the knowledge_compile unit tier, then the unit pins with -v
#   u4b_gate.sh qdrant    the knowledge_compile integration tier, -run limited to the Qdrant pins (U4b B-pins and the
#                         RC-644 regression pins) on qdrant-go; every pin must print `--- PASS` (a SKIP fails)
#   u4b_gate.sh mutants   every $MUT/*.patch: apply, run the tier its prefix names, restore; table KILLED / SURVIVED /
#                         INVALID. Prefix go- = unit pins, qd- = Qdrant pins, gq- = both tiers
#
# Env: WT (worktree), BASE (U4b diff base), EV (evidence dir), MUT (mutant patch dir).
# qdrant-go is reached only at its private address on ragflow-go-lab_qdrant-go-private (never localhost:6333, which
# is production's Qdrant). Collections are chunks_ragflow_u7it<run>_*; an EXIT trap deletes leftovers of this run only.
set -uo pipefail
WT=${WT:-/home/jo/rf/ragflow_go-rc649}
BASE=${BASE:-3d9366de73}
EV=${EV:-/home/jo/rf/ragflow-go-lab/build-wp17/rc672u4b-evidence}
MUT=${MUT:-$EV/mutants}
RUN=/home/jo/rf/ragflow_go/docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u3/wp17run.sh
PKG=./internal/ingestion/knowledge_compile/
GO_PINS=( # unit tier (no tag): fakeWriter recording, fakeEngine
  TestRC672U1ReplacedClassification
  TestRC672U2StripStructureSkipsWikiRows
  TestRC672U3StripStructureUnsupportedEngine
  TestRC672U4WikiOnlyBystanderKeepsNav
)
QD_PINS=( # integration tier on qdrant-go, real engineWriter
  TestRC672B1ReparseStripsDroppedSources
  TestRC672B2ReparseDropsKindMarker
  TestRC672B3StaleCompletionRetracts
  TestRC672B4UnchangedWikiPageKept
  TestRC672B5WikiOnlyTemplateRetractsStructure
  TestRC672B6StripStructureTouchesOnlyStructure
  TestRC672B7RetryAfterFailedMergeConverges
  TestRC672B8CompletionThenDeleteIsPlainRetraction
  TestRC672B9WikiOnlyTrailingCompletionKeepsStructure
  TestRC672B10ReplacedAndDeletedShareRow
  TestRC672B11StripPagesPastOneBatch
  # RC-644 regression guards (unchanged files)
  TestRC644P0WikiDatasetDeleteBatchCompletes
  TestRC644P0bWikiDatasetDisableBatchCompletes
  TestRC644P1RemergeUnionsStoredSources
  TestRC644P2MixedBatchReadsBack
  TestRC644P3RekeyedBucketDropsStaleID
  TestRC644P5StripUpdatesSources
  TestRC644P6StripDeletesEmptiedRow
  TestRC644P7GhostCleanupKeepsUntrackedRow
  TestRC644P16LastEntityStrippedDropsMarker
  TestRC644P16bRetryAfterStripDropsMarker
  TestRC644P16cKindWithEntityKeepsMarker
  TestRC644P16dFailedMarkerScanFailsTheBatch
  TestRC644P17ExistingLoadPerKindWithAlias
  TestRC644P11eStructureRowsCarryOnlyContentLexicalFields
)
mkdir -p "$EV" "$MUT"
# CHECK_NAMES=0 skips the anchored-name presence check. Lead dry runs of the gate only; never in a gate run.
CHECK_NAMES=${CHECK_NAMES:-1}
stop() { echo "STOP step=$1: $2"; exit 1; }

go_mounts() { mkdir -p "$WT/.cache" "$WT/internal/binding/cpp/cmake-build-release"; [ -e "$WT/deps/cl100k_base.tiktoken" ] || touch "$WT/deps/cl100k_base.tiktoken"; }
# build.sh also runs the deepdoc native suites after the named package; under the integration tag they fail in the
# throwaway runner for unrelated reasons. The verdict reads only the knowledge_compile block (<log>.kc).
kc_block() { awk '{print} /^(ok|FAIL)[[:space:]]+ragflow\/internal\/ingestion\/knowledge_compile([[:space:]]|$)/{exit}' "$1" > "$1.kc"; }
pins_check() { # <log> <names...>: 0 only if the kc block ends in ok, has no FAIL line, and every name has a PASS line
  local log=$1 missing=(); shift
  kc_block "$log"
  local kc="$log.kc" pkg="missing"
  grep -qE '^ok[[:space:]]+ragflow/internal/ingestion/knowledge_compile([[:space:]]|$)' "$kc" && pkg=ok
  grep -qE '^FAIL[[:space:]]+ragflow/internal/ingestion/knowledge_compile([[:space:]]|$)' "$kc" && pkg=FAIL
  [ "$CHECK_NAMES" = 1 ] && for n in "$@"; do grep -q -- "^--- PASS: $n " "$kc" || missing+=("$n"); done
  if grep -q -- '--- FAIL: ' "$kc" || [ ${#missing[@]} -gt 0 ] || [ "$pkg" != ok ]; then
    echo "package=$pkg missing=${missing[*]:-none} fail=$(grep -c -- '--- FAIL: ' "$kc") skip=$(grep -c -- '^--- SKIP: ' "$kc")"; return 1
  fi
}
go_pins_run() { # $1 = log
  local re; re="^($(IFS='|'; echo "${GO_PINS[*]}"))\$"
  WT=$WT bash "$RUN" test -v -run "$re" "$PKG" > "$1" 2>&1
  pins_check "$1" "${GO_PINS[@]}"
}

QNET=ragflow-go-lab_qdrant-go-private
QCURL_IMG=${U7IT_CURL_IMAGE:-curlimages/curl:8.10.1}
qcurl() { docker run --rm --network "$QNET" --read-only --cap-drop ALL "$QCURL_IMG" -sS -m 20 "$@"; }
QSWEEP=() # run prefixes to sweep at exit
qsweep() {
  local rc=$? p c left
  set +e
  for p in "${QSWEEP[@]}"; do
    left=$(qcurl "$QEP/collections" | grep -o "\"name\":\"${p}[A-Za-z0-9_-]*\"" | cut -d'"' -f4)
    for c in $left; do [[ "$c" == "$p"* ]] && { echo "lab qdrant: deleting leftover $c"; qcurl -X DELETE "$QEP/collections/$c" > /dev/null; }; done
  done
  exit "$rc"
}
qd_init() {
  [ "$(docker network inspect -f '{{.Internal}}' "$QNET" 2>/dev/null)" = true ] || stop qdrant-net "$QNET is not an internal network"
  local ip; ip=$(docker inspect -f "{{(index .NetworkSettings.Networks \"$QNET\").IPAddress}}" qdrant-go 2>/dev/null)
  [[ "$ip" =~ ^(10|172|192)\.[0-9.]+$ ]] || stop qdrant-net "qdrant-go has no private address on $QNET ($ip)"
  QEP="http://$ip:6333"
  trap qsweep EXIT
}
# qd_newrun runs in the parent shell (never inside $(...)), so the EXIT trap sees every run prefix it must sweep.
qd_newrun() { QRUN="r$(date -u +%m%d%H%M%S)$$$RANDOM"; QRUN=${QRUN:0:24}; QSWEEP+=("chunks_ragflow_u7it${QRUN}_"); }
qd_pins_run() { # $1 = log; Qdrant pins only, run id $QRUN (call qd_newrun first, in the parent shell)
  local re; re="^($(IFS='|'; echo "${QD_PINS[*]}"))\$"
  GO_LAB_TEST_NETWORK=$QNET BUILDER_EXTRA="-e RAGFLOW_GO_TAGS=integration -e U7IT_QDRANT_URL=$QEP -e U7IT_RUN=$QRUN" \
    WT=$WT bash "$RUN" test -v -run "$re" "$PKG" > "$1" 2>&1
  pins_check "$1" "${QD_PINS[@]}"
}

case "${1:-}" in
go)
  mapfile -t touched < <(git -C "$WT" diff --name-only "$BASE" -- '*.go'; git -C "$WT" ls-files --others --exclude-standard -- '*.go')
  if [ ${#touched[@]} -gt 0 ]; then
    bad=$(cd "$WT" && gofmt -l "${touched[@]}" 2>&1)
    [ -z "$bad" ] || stop gofmt "not gofmt-clean: $bad (fix: gofmt -w <file>, then rerun go)"
    echo "ok   step=gofmt ${#touched[@]} files"
  else
    [ "$CHECK_NAMES" = 0 ] || stop touched "no touched Go files since $BASE"
  fi
  go_mounts
  WT=$WT bash "$RUN" test "$PKG" > "$EV/go_unit.log" 2>&1
  CHECK_NAMES=0 pins_check "$EV/go_unit.log" > /dev/null || stop go-unit "$(CHECK_NAMES=0 pins_check "$EV/go_unit.log"); log $EV/go_unit.log"
  echo "ok   step=go-unit (knowledge_compile ok)"
  why=$(go_pins_run "$EV/go_pins.log") || stop go-pins "$why; log $EV/go_pins.log"
  echo "ok   step=go-pins ${#GO_PINS[@]}/${#GO_PINS[@]} PASS (log $EV/go_pins.log)"
  ;;
qdrant)
  go_mounts; qd_init; qd_newrun
  why=$(qd_pins_run "$EV/qdrant.log") || stop qdrant "$why; log $EV/qdrant.log"
  echo "ok   step=qdrant ${#QD_PINS[@]}/${#QD_PINS[@]} Qdrant pins PASS, $(grep -c -- '^--- SKIP: ' "$EV/qdrant.log.kc") SKIP (log $EV/qdrant.log)"
  ;;
mutants)
  [ -z "$(git -C "$WT" status --porcelain --untracked-files=no)" ] || stop mutants-clean "commit first: mutants apply to a clean HEAD"
  shopt -s nullglob; patches=("$MUT"/*.patch)
  [ ${#patches[@]} -gt 0 ] || stop mutants "no patches in $MUT (go-<id>, qd-<id> or gq-<id>.patch)"
  go_mounts; qd_init; bad=0; : > "$EV/mutants.tsv"
  for p in "${patches[@]}"; do
    id=$(basename "$p" .patch); log="$EV/mutant_$id.log"; rc=0; failed=0
    git -C "$WT" apply "$p" || { echo -e "$id\tINVALID (does not apply)" | tee -a "$EV/mutants.tsv"; bad=1; continue; }
    case "$id" in
      go-*) go_pins_run "$log" > /dev/null; rc=$?; failed=$(grep -c -- '--- FAIL: ' "$log.kc") ;;
      qd-*) qd_newrun; qd_pins_run "$log" > /dev/null; rc=$?; failed=$(grep -c -- '--- FAIL: ' "$log.kc") ;;
      gq-*) go_pins_run "$log.go" > /dev/null; r1=$?; qd_newrun; qd_pins_run "$log.qd" > /dev/null; r2=$?
            cat "$log.go.kc" "$log.qd.kc" > "$log"; rc=$((r1 | r2)); failed=$(grep -c -- '--- FAIL: ' "$log") ;;
      *) echo -e "$id\tINVALID (prefix is not go-, qd- or gq-)" | tee -a "$EV/mutants.tsv"; bad=1 ;;
    esac
    git -C "$WT" checkout -q -- . && [ -z "$(git -C "$WT" status --porcelain --untracked-files=no)" ] || stop mutant-restore "worktree not clean after $id"
    case "$id" in go-*|qd-*|gq-*) ;; *) continue ;; esac
    if [ $rc -ne 0 ] && [ "$failed" -gt 0 ]; then v="KILLED ($failed failing: $(grep -o -- '--- FAIL: [A-Za-z0-9_]*' "$log"* 2>/dev/null | sed 's/.*--- FAIL: //' | sort -u | tr '\n' ' '))"; elif [ $rc -ne 0 ]; then v="INVALID (no failing test: build error?)"; bad=1; else v="SURVIVED"; bad=1; fi
    echo -e "$id\t$v" | tee -a "$EV/mutants.tsv"
  done
  [ $bad -eq 0 ] || stop mutants "a mutant survived or is invalid; table $EV/mutants.tsv"
  echo "ok   step=mutants ${#patches[@]}/${#patches[@]} killed"
  ;;
*) echo "usage: u4b_gate.sh go|qdrant|mutants" >&2; exit 2 ;;
esac
