#!/usr/bin/env bash
# Runs each unit-tier mutant overlay against its pin(s), one container at a time.
set -u
D=${1:?usage: run_unit_mutants.sh <overlay dir from make_mutants.py> [mutant ...]}; shift
REPO=$(cd "$(dirname "$0")/../../../../.." && pwd)
declare -A RUN=(
 [M01]='^TestModelTypeLayoutKnownMarkerIsANoop$'
 [M02]='^TestModelTypeLayoutUnknownMarkerRefuses$'
 [M03]='^TestModelTypeLayoutWithoutRowsMarks$'
 [M04]='^TestModelTypeLayoutRowsWithoutBit128Mark$'
 [M05]='^TestModelTypeLayoutTextColumnWithoutBit128Marks$'
 [M05b]='^TestModelTypeLayoutTextColumnWithBit128Refuses$'
 [M06]='^TestModelTypeLayoutLabDatabaseKeepsVisionRows$'
 [M07]='^TestModelTypeLayoutDecisionReferenceOnVisionRowRefuses$'
 [M08]='^TestModelTypeLayoutDecisionReferenceOnVisionRowRefuses$'
 [M09]='^TestModelTypeLayoutDecisionReferenceOnDecisionRowMarks$'
 [M10a]='^TestModelTypeLayoutUpstreamDatabaseRenumbers$'
 [M10b]='^TestModelTypeLayoutUpstreamDatabaseRenumbers$'
 [M11]='^TestModelTypeLayoutLabBitsInUpstreamDatabaseRefuse$'
 [M11b]='^TestModelTypeLayoutLabBitsInUpstreamDatabaseRefuse$'
 [M12a]='^TestModelTypeLayoutUndeterminedOriginRefuses$'
 [M12b]='^TestModelTypeLayoutUndeterminedOriginRefuses$'
 [M14]='^TestModelTypeLayoutRenumberIsAtomic$'
 [M15]='^TestModelTypeLayoutRunsOnce$'
 [M16]='^TestModelTypeLayoutLabMarkerByNameOnly$'
 [M18]='^TestModelTypeLayoutLabDatabaseWithoutDecisionColumnsMarks$'
 [M19]='^TestModelTypeLayoutUpstreamSchemaBeforeTheDefaultMoveRenumbers$'
 [M20]='^TestModelTypeLayoutDecisionReferenceOnVisionRowRefuses$'
 [M22a]='^TestModelTypeLayoutLabTablesInUpstreamDatabaseRefuse$'
 [M22b]='^TestModelTypeLayoutLabTablesInUpstreamDatabaseRefuse$'
 [M23a]='^TestModelTypeLayoutVisionReferenceOnDecisionRowRefuses$'
 [M23b]='^TestModelTypeLayoutVisionReferenceOnDecisionRowRefuses$'
 [M23c]='^TestModelTypeLayoutVisionReferenceOnDecisionRowRefuses$'
 [M24a]='^TestModelTypeLayoutVisionReferenceElsewhereRenumbers$'
 [M24b]='^TestModelTypeLayoutVisionReferenceElsewhereRenumbers$'
 [M25]='^TestModelTypeLayoutForkSchemaInUpstreamDatabaseRefuses$'
 [M26]='^TestModelTypeLayoutLabDatabaseWithForkTablesMarks$'
 [M27]='^TestModelTypeLayoutProbesOnlyThroughTheCatalog$'
 [M28]='^TestModelTypeLayoutProbesColumnsByExactName$'
 [M29]='^TestModelTypeLayout(FailedProbeFailsTheStep|ReadOnAClosedPoolFails)$'
 [M31]='^TestModelTypeLayoutMarkerEndsTheRead$'
 [M32]='^TestModelTypeLayoutVisionReferenceElsewhereRenumbers$'
)
: > "$D/results.txt"
LIST=${*:-$(printf '%s\n' "${!RUN[@]}" | sort)}
for m in $LIST; do
  avail=$(free -g | awk '/^Mem:/{print $7}')
  for _ in $(seq 1 60); do [ "$avail" -ge 13 ] && break; sleep 30; avail=$(free -g | awk '/^Mem:/{print $7}'); done
  if [ "$avail" -lt 13 ]; then echo "$m SKIPPED available=${avail}G" >> "$D/results.txt"; continue; fi
  log="$D/logs/$m.log"; mkdir -p "$D/logs"
  BUILDER_EXTRA="--name u8mut_$m --mount type=bind,src=$D/$m/model_type_layout_migration.go,dst=/src/internal/dao/model_type_layout_migration.go,readonly" \
  GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-u2adm LAB_RUNTIME_VISION=/home/jo/rf/ragflow_go/.runtime/vision \
    timeout 1200 bash "$REPO/docker/go-lab-test.sh" -count=1 -run "${RUN[$m]}" ./internal/dao/ > "$log" 2>&1
  if grep -q "build failed\|setup failed\|\[build failed\]" "$log"; then v=BUILD-FAIL
  elif grep -q "^FAIL	ragflow/internal/dao	" "$log"; then v="KILLED by $(grep -o -- '--- FAIL: [^ ]*' "$log" | sed 's/--- FAIL: //' | tr '\n' ' ')"
  elif grep -q "^ok  	ragflow/internal/dao	" "$log"; then
    if grep -q "no tests to run" "$log"; then v="NO-TESTS"; else v=SURVIVED; fi
  else v=UNKNOWN; fi
  echo "$m ${RUN[$m]} -> $v" >> "$D/results.txt"
done
echo DONE >> "$D/results.txt"
