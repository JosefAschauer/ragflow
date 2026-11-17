#!/usr/bin/env bash
# Unit 4 MySQL mutants (lab MySQL through docker/go-lab-mysql-it.sh, one throwaway database per invocation):
#   m50:  the record read of the release without FOR UPDATE   -> TestEnrichmentReleaseLocksTheRecordOnMySQL
#   mord: the finish locks the record it failed on first        -> TestEnrichmentOppositeOrderFinishesOnMySQL
# First run the pins unmutated (both must PASS), then each mutant (each must be KILLED).
set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../../../../.." && pwd)
F=internal/ingestion/forkrun
export GOMUT_RUNNER="$REPO/docker/go-lab-mysql-it.sh"
GOMUT_FLAGS="" "$HERE/gomut.sh" m50 $F/enrichment_run.go m50 ./internal/ingestion/forkrun/ 'TestEnrichmentReleaseLocksTheRecordOnMySQL'
GOMUT_FLAGS="" "$HERE/gomut.sh" mord $F/enrichment_run.go mord ./internal/ingestion/forkrun/ 'TestEnrichmentOppositeOrderFinishesOnMySQL'
