#!/usr/bin/env bash
# Gate Q1 slice Q1-e2a lab oracle window: enter | leave | status (plan docs/develop/audits/go_query_seam_20261008/
# q1e2_plan_v2*.md "Window"; the final leave list L1-L10 of q1e2_plan_v2_2.md's addendum). The journaled steps live in
# q1e_lab_window.py (standard library, host python3); state in /home/jo/rf/ragflow-go-lab/q1e-window/state.json.
#   q1e_lab_window.sh enter [--run <id>]   q1e_lab_window.sh leave   q1e_lab_window.sh status
exec python3 -B "$(dirname "$(readlink -f "$0")")/q1e_lab_window.py" "$@"
