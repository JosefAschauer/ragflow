#!/bin/bash
# t3lab.sh <script> <args...>: run oracle_t1/t1_lab.py (/gen) or t3_smoke/t3_smoke_lab.py (/t3) from the MAIN checkout on
# the internal lab network, as 1000:1000. The fixture directory is /in; state goes to $T3_WORK (/work).
#   t3lab.sh /gen/t1_lab.py bootstrap | dataset t3smoke | upload t3smoke /in/t1-figures.pdf t1-figures.pdf | ...
#   t3lab.sh /t3/t3_smoke_lab.py bootstrap-cloud | teardown-cloud
set -eu
A=/home/jo/rf/ragflow_go/docs/develop/audits/p_parsers_20261202
: "${T3_WORK:?set T3_WORK to a scratch directory}"
: "${T1_PASSWORD_FILE:?set T1_PASSWORD_FILE to the oracle user password file}"
docker run --rm --network ragflow-go-lab_qdrant-go-private --user 1000:1000 \
  -v "$A/oracle_t1:/gen:ro" -v "$A/t3_smoke:/t3:ro" -v "$A/oracle_t1:/in:ro" -v "$T3_WORK:/work" \
  -v "$T1_PASSWORD_FILE:/run/secrets/t1-password:ro" \
  --entrypoint /usr/bin/python3 ragflow-go-lab-builder:local -B "$@"
