#!/usr/bin/env bash
# Gate Q1 slice Q1-e2b production proof (plan q1e2_plan_v2.md "Phases and the full dry run" step 1 and 9;
# q1e_plan_v2_1.md N6/N11/N12; q1e_plan_v2_2.md V4). Read-only: MySQL through q1e_prod_ro.sh (READ ONLY session,
# statement guard), Qdrant exact point counts on 127.0.0.1:6333 (POST .../points/count, a read), Redis EXISTS/TYPE of
# the secret key through redis-cli with the password on its stdin; every docker call under timeout.
#   q1e_prod_proof.sh before --rundir DIR    writes DIR/proof_before.json
#   q1e_prod_proof.sh after --rundir DIR     writes DIR/proof_after.json; exit 1 unless it equals proof_before.json
set -u
exec python3 -B "$(dirname "$0")/q1e_driver.py" proof "$@"
