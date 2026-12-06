#!/bin/bash
# cmp.sh <oracle out> <lab out> <report dir> [extra args]
RT=/home/jo/rf/ragflow_go/.runtime/vision; SC=/home/jo/rf/ragflow_go/vision_sidecar
mkdir -p $3 && chmod 777 $3
a=$1; b=$2; r=$3; shift 3
docker run --rm --network none --user 0:1000 -v "$RT/python:/lab-python:ro" -v "$RT/site-packages:/lab-python/lib/python3.13/site-packages:ro" \
  -v "$SC:/sidecar:ro" -v "$a:/a:ro" -v "$b:/b:ro" -v "$r:/r" --cap-drop ALL --security-opt no-new-privileges --tmpfs /tmp \
  --entrypoint /lab-python/bin/python ragflow-go-lab-app:local -B /sidecar/harness/oracle_compare.py /a/export /b/export \
  --ignore-payload create_time,create_timestamp_flt --report /r/compare.json "$@"
