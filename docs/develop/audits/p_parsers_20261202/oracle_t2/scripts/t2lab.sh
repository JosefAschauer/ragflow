#!/bin/bash
# t2lab.sh <t2_lab.py args>: the lab-side API client on the lab network (state in $S/t2w, fixture in $S/t2o)
. "$(dirname "$0")/env.sh"
docker run --rm --network ragflow-go-lab_qdrant-go-private --user 1000:1000 \
  -v $G:/gen:ro -v $S/t2w:/work -v $S/t2sec/t1-password:/run/secrets/t1-password:ro -v $S/t2o:/in:ro \
  --entrypoint /usr/bin/python3 ragflow-go-lab-builder:local -B /gen/t2_lab.py "$@"
