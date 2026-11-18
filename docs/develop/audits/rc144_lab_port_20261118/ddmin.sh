#!/usr/bin/env bash
# Minimal subset of overlay.txt (fork files at 488e7379c) that makes the golden test pass on the rc144 worktree.
S=/tmp/claude-1000/-home-jo-rf-ragflow-go/a0abbfb1-5d2e-49e6-9c2f-77e0be7c4f8c/scratchpad
WT=/home/jo/rf/ragflow_go-rc144
FORK=/home/jo/rf/ragflow_p1
C=488e7379c
T=test/unit_test/api/db/services/test_dialog_service_final_answer.py
passes() {
  rm -rf "$S/sc_dd"; mkdir -p "$S/sc_dd"; cp -a "$WT/vision_sidecar" "$S/sc_dd/"
  local V=$S/sc_dd/vision_sidecar/vendor
  git -C $FORK show $C:test/unit_test/api/db/services/inv231_stub_turn_golden.json > $V/test/unit_test/api/db/services/inv231_stub_turn_golden.json
  git -C $FORK show $C:test/unit_test/_db_isolation.py > $V/test/unit_test/_db_isolation.py
  for f in "$@"; do mkdir -p "$(dirname "$V/$f")"; git -C $FORK show $C:$f > "$V/$f"; done
  LAB_RUNTIME=/home/jo/rf/ragflow_go/.runtime/vision timeout 900 "$WT/vision_sidecar/harness/forktest.sh" "$S/sc_dd/vision_sidecar" $T > "$S/dd_run.txt" 2>&1
}
mapfile -t cur < "$S/overlay.txt"
n=2
while [ ${#cur[@]} -ge 1 ]; do
  size=$(( (${#cur[@]} + n - 1) / n ))
  removed=0
  for ((i=0; i<${#cur[@]}; i+=size)); do
    rest=("${cur[@]:0:i}" "${cur[@]:i+size}")
    if passes "${rest[@]}"; then
      echo "drop ${#cur[@]} -> ${#rest[@]}"
      cur=("${rest[@]}"); removed=1; n=$(( n > 2 ? n - 1 : 2 )); break
    fi
  done
  if [ $removed = 0 ]; then
    [ $size -le 1 ] && break
    n=$(( n * 2 > ${#cur[@]} ? ${#cur[@]} : n * 2 ))
  fi
done
printf '%s\n' "${cur[@]}" > "$S/dd_min.txt"
echo "minimal: ${#cur[@]}"; cat "$S/dd_min.txt"
