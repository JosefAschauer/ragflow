#!/usr/bin/env bash
# Scripted-steps trial item 2: the fixed command list of RC-649 U3c as one script. Each subcommand stops at its
# first failed step and prints `STOP step=<name>: <reason>` plus the log path; on success it prints `ok` lines only.
# The implementer reads the summary and opens a log only after a STOP.
#
#   u3c_gate.sh go        Go unit tier of the two packages, then the anchored pins with -v
#   u3c_gate.sh web       jest (named files, anchored T22 titles), oxfmt, oxlint, tsc errors in touched files
#   u3c_gate.sh bundle    vite build of the committed HEAD in a scratch copy, served on a scratch port, Playwright load
#   u3c_gate.sh fmt       npx oxfmt (write) on the touched web files, with the deps link; run it after an oxfmt STOP
#   u3c_gate.sh mutants   every $MUT/*.patch: apply, run its tier, restore; table KILLED / SURVIVED / INVALID
#
# Env: WT (worktree), BASE (U3c diff base), EV (evidence dir), MUT (mutant patch dir).
set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
WT=${WT:-/home/jo/rf/ragflow_go-rc649}
BASE=${BASE:-227dfcfb12}
EV=${EV:-/home/jo/rf/ragflow-go-lab/build-wp17/u3c-evidence}
MUT=${MUT:-$EV/mutants}
RUN=/home/jo/rf/ragflow_go/docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u3/wp17run.sh
DEPS=/home/jo/rf/ragflow-go-lab/web/deps-e0aeecf4/node_modules
LOCK_MD5=e0aeecf45901584e9e7d41f0099618bf
PORT=${PORT:-18649}
GO_PKGS=(./internal/service/dataset/ ./internal/ingestion/knowledge_compile/)
GO_PINS=(
  TestRC649T21FailedStatusKeepsBacklogThenIdleForEmptyKind
  TestGetDatasetCompilationStatus_NoRowIsIdle
  TestGetDatasetCompilationStatus_FullOutput
  TestGetDatasetCompilationStatus_Unauthorized
  TestGetDatasetCompilationStatus_EmptyID
  TestRetryDatasetCompilationGateAndRearm
  TestCompilationQueueCountsPreserveDuplicatesAndRouting
  TestRC649T5CapGoesTerminal
  TestRC649F1TerminalMessageCutsOnRuneBoundary
  TestRC649F1SetErrorCutsOnRuneBoundary
)
JEST_FILES=( # every suite that imports use-dataset-generate
  src/hooks/__tests__/use-dataset-generate-status.test.tsx
  src/pages/dataset/compilation/nav-tree-left-panel.test.tsx
  src/components/structure-graph/__tests__/timeline-kind.test.tsx
  src/pages/dataset/compilation/wiki-history/__tests__/llm-wiki-view-reselect.test.tsx
  src/pages/dataset/compilation/wiki-history/__tests__/llm-wiki-view-seat.test.tsx
)
JEST_TITLES=(
  "T22 failed with an error maps to Failed"
  "T22 failed without an error maps to Failed"
  "T22 running with an error maps to Running"
  "T22 pending with an error maps to Running"
  "T22 failed polls at the slow interval"
  "T22 pending and running poll at the normal interval"
  "T22 the trace query polls a failed dataset at the slow interval"
  "T22 completed maps to Completed"
)
mkdir -p "$EV" "$MUT"
# CHECK_NAMES=0 skips the anchored-name presence check. Lead dry runs of the gate only; never in a gate run.
CHECK_NAMES=${CHECK_NAMES:-1}
stop() { echo "STOP step=$1: $2"; exit 1; }

go_mounts() { mkdir -p "$WT/.cache" "$WT/internal/binding/cpp/cmake-build-release"; [ -e "$WT/deps/cl100k_base.tiktoken" ] || touch "$WT/deps/cl100k_base.tiktoken"; }
go_pins_run() { # $1 = log; exit status 0 only if every pin has a PASS line and no FAIL line
  local log=$1 re
  re="^($(IFS='|'; echo "${GO_PINS[*]}"))\$"
  WT=$WT bash "$RUN" test -v -run "$re" "${GO_PKGS[@]}" > "$log" 2>&1
  local rc=$? missing=()
  [ "$CHECK_NAMES" = 1 ] && for n in "${GO_PINS[@]}"; do grep -q -- "^--- PASS: $n " "$log" || missing+=("$n"); done
  if grep -q -- '^--- FAIL: ' "$log" || [ ${#missing[@]} -gt 0 ] || [ $rc -ne 0 ]; then
    echo "rc=$rc missing=${missing[*]:-none} fail=$(grep -c -- '^--- FAIL: ' "$log")"; return 1
  fi
}
web_link() { cd "$WT/web" || stop web "no $WT/web"; [ "$(md5sum < package-lock.json | cut -d' ' -f1)" = "$LOCK_MD5" ] || stop web-lock "package-lock.json md5 is not $LOCK_MD5; pick the matching deps-* install"; [ -e node_modules ] || ln -s "$DEPS" node_modules; trap 'rm -f "$WT/web/node_modules"' EXIT; }
jest_run() { # $1 = log
  local log=$1 missing=()
  npx jest "${JEST_FILES[@]}" --verbose > "$log" 2>&1
  local rc=$?
  [ "$CHECK_NAMES" = 1 ] && for t in "${JEST_TITLES[@]}"; do grep -qF -- "✓ $t" "$log" || missing+=("$t"); done
  if [ $rc -ne 0 ] || [ ${#missing[@]} -gt 0 ]; then echo "rc=$rc missing=[${missing[*]:-none}] failed=$(grep -c '✕' "$log")"; return 1; fi
}

case "${1:-}" in
go)
  go_mounts
  WT=$WT bash "$RUN" test "${GO_PKGS[@]}" > "$EV/go_unit.log" 2>&1
  rc=$?; oks=$(grep -cE '^ok[[:space:]]+ragflow/internal/(service/dataset|ingestion/knowledge_compile)' "$EV/go_unit.log")
  [ $rc -eq 0 ] && [ "$oks" -eq 2 ] || stop go-unit "rc=$rc ok-lines=$oks/2; log $EV/go_unit.log"
  echo "ok   step=go-unit (2 packages ok)"
  why=$(go_pins_run "$EV/go_pins.log") || stop go-pins "$why; log $EV/go_pins.log"
  echo "ok   step=go-pins ${#GO_PINS[@]}/${#GO_PINS[@]} PASS (log $EV/go_pins.log)"
  ;;
web)
  web_link
  why=$(jest_run "$EV/jest.log") || stop jest "$why; log $EV/jest.log"
  echo "ok   step=jest ${#JEST_TITLES[@]} anchored T22 titles PASS"
  mapfile -t touched < <(git -C "$WT" diff --name-only "$BASE" -- web/ | grep -E '\.(ts|tsx)$' | sed 's#^web/##')
  [ ${#touched[@]} -gt 0 ] || stop touched "no touched web ts/tsx files since $BASE"
  npx oxfmt --check "${touched[@]}" > "$EV/oxfmt.log" 2>&1 || stop oxfmt "log $EV/oxfmt.log (fix: u3c_gate.sh fmt, then rerun web)"
  echo "ok   step=oxfmt ${#touched[@]} files"
  npx oxlint "${touched[@]}" > "$EV/oxlint.log" 2>&1 || stop oxlint "log $EV/oxlint.log"
  echo "ok   step=oxlint"
  npx tsc --noEmit -p . > "$EV/tsc.log" 2>&1
  hits=0; for f in "${touched[@]}"; do c=$(grep -c "^$f(" "$EV/tsc.log"); hits=$((hits + c)); done
  [ $hits -eq 0 ] || stop tsc "$hits tsc error(s) in touched files; log $EV/tsc.log"
  echo "ok   step=tsc 0 errors in touched files ($(grep -c 'error TS' "$EV/tsc.log") repo-wide, pre-existing baseline 61)"
  ;;
bundle)
  [ -z "$(git -C "$WT" status --porcelain --untracked-files=no)" ] || stop bundle-clean "commit first: the bundle is built from HEAD"
  head=$(git -C "$WT" rev-parse --short=9 HEAD)
  work=/home/jo/rf/ragflow-go-lab/build-wp17/u3c-work
  rm -rf "$work" && mkdir -p "$work" || stop bundle-work "cannot reset $work"
  git -C "$WT" archive HEAD web internal docs | tar -x -C "$work" || stop bundle-archive "git archive failed"
  ln -s "$DEPS" "$work/web/node_modules"
  ( cd "$work/web" && npx vite build --mode production > "$EV/vite.log" 2>&1 ) || stop vite "log $EV/vite.log"
  [ -f "$work/web/dist/index.html" ] || stop vite "no dist/index.html; log $EV/vite.log"
  echo "ok   step=vite HEAD $head"
  ! (exec 3<>"/dev/tcp/127.0.0.1/$PORT") 2>/dev/null || stop port "port $PORT is in use; set PORT"
  python3 -m http.server "$PORT" --bind 127.0.0.1 -d "$work/web/dist" > "$EV/http.log" 2>&1 &
  srv=$!; trap 'kill $srv 2>/dev/null' EXIT
  for _ in $(seq 1 50); do (exec 3<>"/dev/tcp/127.0.0.1/$PORT") 2>/dev/null && break; sleep 0.2; done
  timeout -k 5 120 /usr/bin/python3 -B "$HERE/load_bundle.py" "http://127.0.0.1:$PORT/" "$EV/load.json" > "$EV/load.log" 2>&1 \
    || stop bundle-load "$(tail -1 "$EV/load.log"); json $EV/load.json"
  echo "ok   step=bundle-load $(tail -1 "$EV/load.log") HEAD $head"
  ;;
mutants)
  [ -z "$(git -C "$WT" status --porcelain --untracked-files=no)" ] || stop mutants-clean "commit first: mutants apply to a clean HEAD"
  shopt -s nullglob; patches=("$MUT"/*.patch)
  [ ${#patches[@]} -gt 0 ] || stop mutants "no patches in $MUT (go-<id>.patch for Go, web-<id>.patch for web)"
  go_mounts; bad=0; : > "$EV/mutants.tsv"
  for p in "${patches[@]}"; do
    id=$(basename "$p" .patch); log="$EV/mutant_$id.log"
    git -C "$WT" apply "$p" || { echo -e "$id\tINVALID (does not apply)" | tee -a "$EV/mutants.tsv"; bad=1; continue; }
    case "$id" in
      go-*) go_pins_run "$log" > /dev/null; rc=$?; failed=$(grep -c -- '^--- FAIL: ' "$log") ;;
      web-*) ( web_link; jest_run "$log" > /dev/null ); rc=$?; failed=$(grep -c '✕' "$log") ;;
      *) rc=0; failed=0 ;;
    esac
    git -C "$WT" checkout -q -- . && [ -z "$(git -C "$WT" status --porcelain --untracked-files=no)" ] || stop mutant-restore "worktree not clean after $id"
    if [ $rc -ne 0 ] && [ "$failed" -gt 0 ]; then v="KILLED ($failed failing)"; elif [ $rc -ne 0 ]; then v="INVALID (no failing test: build error?)"; bad=1; else v="SURVIVED"; bad=1; fi
    echo -e "$id\t$v" | tee -a "$EV/mutants.tsv"
  done
  [ $bad -eq 0 ] || stop mutants "a mutant survived or is invalid; table $EV/mutants.tsv"
  echo "ok   step=mutants ${#patches[@]}/${#patches[@]} killed"
  ;;
fmt)
  web_link
  mapfile -t touched < <(git -C "$WT" diff --name-only "$BASE" -- web/ | grep -E '\.(ts|tsx)$' | sed 's#^web/##')
  [ ${#touched[@]} -gt 0 ] || stop touched "no touched web ts/tsx files since $BASE"
  npx oxfmt "${touched[@]}" > "$EV/oxfmt_write.log" 2>&1 || stop fmt "log $EV/oxfmt_write.log"
  echo "ok   step=fmt ${#touched[@]} files formatted"
  ;;
*) echo "usage: u3c_gate.sh go|web|bundle|fmt|mutants" >&2; exit 2 ;;
esac
