#!/bin/bash
# labexport.sh <oracle out dir> <lab out dir> <tenant> <kb> <doc>: points-only lab export (read-only, no secrets)
RT=/home/jo/rf/ragflow_go/.runtime/vision; SC=/home/jo/rf/ragflow_go/vision_sidecar
G=/home/jo/rf/ragflow_go-p-parsers/docs/develop/audits/p_parsers_20261202/oracle_t1
mkdir -p $2 && chmod 777 $2
docker run --rm --network ragflow-go-lab_qdrant-go-private --user 0:1000 \
  -v "$RT/python:/lab-python:ro" -v "$RT/site-packages:/lab-python/lib/python3.13/site-packages:ro" \
  -v "$SC:/sidecar:ro" -v "$G:/gen:ro" -v "$1:/rec:ro" -v "$2:/out" \
  --cap-drop ALL --security-opt no-new-privileges --tmpfs /tmp -e PYTHONDONTWRITEBYTECODE=1 \
  --entrypoint /lab-python/bin/python ragflow-go-lab-app:local -B /gen/lab_export_points.py --recording /rec/export --out /out \
  --tenant-id $3 --kb-id $4 --doc-id $5 --location t1-figures.pdf --qdrant-url http://qdrant-go:6333
