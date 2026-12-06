#!/bin/bash
S=/tmp/claude-1000/s/857855589244/scratchpad
G=/home/jo/rf/ragflow_go/docs/develop/audits/p_parsers_20261202/oracle_t1
docker run --rm --network ragflow-go-lab_qdrant-go-private --user 1000:1000 \
  -v $G:/gen:ro -v $S/t1w:/work -v /tmp/claude-1000/-home-jo-rf-ragflow-go/b53be991-fd56-429b-9c47-573cf0cd3725/scratchpad/t1sec/t1-password:/run/secrets/t1-password:ro -v $S/t1o:/in:ro \
  --entrypoint /usr/bin/python3 ragflow-go-lab-builder:local -B /gen/t1_lab.py "$@"
