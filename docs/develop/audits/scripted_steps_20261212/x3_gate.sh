#!/usr/bin/env bash
# Scripted-steps trial: the fixed command list of RC-650 X3 (rc650_fix_design_20261213.md, X3 page;
# rc650_x3_implementer_brief.md). Sidecar only: the structure_compile refusal is deleted. Each subcommand stops at its
# first failed step and prints `STOP step=<name>: <reason>` plus the log path; on success it prints `ok` lines only.
#
#   x3_gate.sh host      README "Offline boundary checks" in the worktree: host pytest on the two named files, pyright
#                        with the lab config, vendor_tool verify (vendored files byte-identical)
#   x3_gate.sh lab       the lab-runtime unittest modules test_canonical_plan and test_canonical_admit, one process
#                        each, in the lab app image with the WORKTREE's vision_sidecar mounted at /sidecar (never the
#                        main checkout's); each must end in OK and print its Ran line; with CHECK_NAMES=1 the X3 pins
#                        (test methods named test_rc650_x3_*) must each appear as ok
#   x3_gate.sh mutants   every $MUT/*.patch: apply, run `lab`'s two modules, restore; table KILLED / SURVIVED / INVALID
#
# Env: WT (worktree), EV (evidence dir), MUT (mutant patch dir). The worktree is not bind-mounted into any app
# container, so editing it never touches a running ingestion task.
set -uo pipefail
WT=${WT:-/home/jo/rf/ragflow_go-rc650x3}
EV=${EV:-/home/jo/rf/ragflow-go-lab/build-wp17/rc650x3-evidence}
MUT=${MUT:-$EV/mutants}
MODULES=(test_canonical_plan test_canonical_admit)
CHECK_NAMES=${CHECK_NAMES:-1}
mkdir -p "$EV" "$MUT"
stop() { echo "STOP step=$1: $2"; exit 1; }
[ "$(cd "$WT" && pwd -P)" != /home/jo/rf/ragflow_go ] || stop worktree "WT is the main checkout (live-mounted); use the X3 worktree"

lab_module() { # <module> <log>: 0 only if the run ends in OK
  ( cd "$WT" && timeout -k 10 900 docker run --rm --init --network none --volumes-from ragflow-go-app-ingestor-1 --user 0:1000 \
    -v "$WT/vision_sidecar:/sidecar:ro" \
    -v /home/jo/rf/config_go/symbol_maps:/config/symbol_maps:ro \
    -v "$WT/internal/forkquery/labdata:/internal/forkquery/labdata:ro" \
    -v "$WT/internal/forkquery/testdata:/internal/forkquery/testdata:ro" \
    -v "$WT/internal/ingestion/forkindex/testdata:/internal/ingestion/forkindex/testdata:ro" \
    -v "$WT/internal/pyvalue/testdata:/internal/pyvalue/testdata:ro" \
    -v "$WT/internal/forkeval/abstain/testdata:/internal/forkeval/abstain/testdata:ro" \
    -v "$WT/internal/deepdoc/parser/pdf/layout:/internal/deepdoc/parser/pdf/layout:ro" \
    --cap-drop ALL --security-opt no-new-privileges --tmpfs /tmp -w /sidecar -e PYTHONDONTWRITEBYTECODE=1 \
    --entrypoint /lab-python/bin/python ragflow-go-lab-app:local -B -m unittest -v "$1" ) > "$2" 2>&1
  grep -qE '^Ran [0-9]+ test' "$2" && tail -n 3 "$2" | grep -qE '^OK( |$)'
}
lab_all() { # <log prefix>: runs every module; prints the failing module names
  local m bad=()
  for m in "${MODULES[@]}"; do lab_module "$m" "$1_$m.log" || bad+=("$m"); done
  echo "${bad[*]}"
}

case "${1:-}" in
host)
  # pyrightconfig.lab.json reads ../.runtime/vision/site-packages, which only the main checkout has; a real .runtime/
  # directory is gitignored (/.runtime/), so the link inside it never shows as untracked.
  [ -e "$WT/.runtime/vision/site-packages" ] || { mkdir -p "$WT/.runtime/vision" && ln -s /home/jo/rf/ragflow_go/.runtime/vision/site-packages "$WT/.runtime/vision/site-packages"; } || stop runtime-link "cannot link .runtime/vision/site-packages"
  ( cd "$WT" && /home/jo/.venv/bin/python -B -m pytest -q -o cache_dir=/tmp/go-canonical-pytest-cache-x3 \
      vision_sidecar/test_canonical.py vision_sidecar/test_vendor.py ) > "$EV/host_pytest.log" 2>&1 \
    || stop host-pytest "log $EV/host_pytest.log"
  echo "ok   step=host-pytest $(tail -n 1 "$EV/host_pytest.log")"
  ( cd "$WT" && pyright --project vision_sidecar/pyrightconfig.lab.json ) > "$EV/pyright.log" 2>&1 || stop pyright "log $EV/pyright.log"
  echo "ok   step=pyright $(tail -n 1 "$EV/pyright.log")"
  ( cd "$WT" && python3 -B vision_sidecar/vendor_tool.py verify ) > "$EV/vendor_verify.log" 2>&1 || stop vendor-verify "log $EV/vendor_verify.log"
  echo "ok   step=vendor-verify"
  ;;
lab)
  docker inspect -f '{{.State.Running}}' ragflow-go-app-ingestor-1 2>/dev/null | grep -q true || stop lab-image "ragflow-go-app-ingestor-1 is not running (its mounts provide /lab-python)"
  bad=$(lab_all "$EV/lab")
  [ -z "$bad" ] || stop lab "failing modules: $bad; logs $EV/lab_<module>.log"
  if [ "$CHECK_NAMES" = 1 ]; then
    n=$(cat "$EV"/lab_test_canonical_*.log | grep -cE '^test_rc650_x3_[A-Za-z0-9_]* .* \.\.\. ok$')
    [ "$n" -gt 0 ] || stop lab-pins "no test_rc650_x3_* test reported ok"
    echo "ok   step=lab ${#MODULES[@]} modules OK, $n X3 pins ok ($(grep -hE '^Ran ' "$EV"/lab_test_canonical_*.log | tr '\n' ' '))"
  else
    echo "ok   step=lab ${#MODULES[@]} modules OK ($(grep -hE '^Ran ' "$EV"/lab_test_canonical_*.log | tr '\n' ' '))"
  fi
  ;;
mutants)
  [ -z "$(git -C "$WT" status --porcelain --untracked-files=no)" ] || stop mutants-clean "commit first: mutants apply to a clean HEAD"
  shopt -s nullglob; patches=("$MUT"/*.patch)
  [ ${#patches[@]} -gt 0 ] || stop mutants "no patches in $MUT"
  bad=0; : > "$EV/mutants.tsv"
  for p in "${patches[@]}"; do
    id=$(basename "$p" .patch)
    git -C "$WT" apply "$p" || { echo -e "$id\tINVALID (does not apply)" | tee -a "$EV/mutants.tsv"; bad=1; continue; }
    failing=$(lab_all "$EV/mutant_$id")
    git -C "$WT" checkout -q -- . && [ -z "$(git -C "$WT" status --porcelain --untracked-files=no)" ] || stop mutant-restore "worktree not clean after $id"
    if [ -n "$failing" ]; then
      fails=$(cat "$EV"/mutant_"$id"_*.log | grep -E '^(FAIL|ERROR): ' | sed -E 's/^(FAIL|ERROR): ([A-Za-z0-9_]+).*/\2/' | sort -u | tr '\n' ' ')
      if [ -n "$fails" ]; then v="KILLED (modules: $failing; tests: $fails)"; else v="INVALID (module failed without a test failure: import error?)"; bad=1; fi
    else v="SURVIVED"; bad=1; fi
    echo -e "$id\t$v" | tee -a "$EV/mutants.tsv"
  done
  [ $bad -eq 0 ] || stop mutants "a mutant survived or is invalid; table $EV/mutants.tsv"
  echo "ok   step=mutants ${#patches[@]}/${#patches[@]} killed"
  ;;
*) echo "usage: x3_gate.sh host|lab|mutants" >&2; exit 2 ;;
esac
