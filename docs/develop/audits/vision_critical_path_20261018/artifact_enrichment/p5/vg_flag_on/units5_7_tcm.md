# Units 5-7 evidence: TCM build (2026-11-06 UTC; operator chose option (a), no TCM parse)

- Monitor (`monitor.tsv`, `ingestor_capture.txt`): started 17:00:57, every 30 s, bounded at 20 h (to about
  2026-11-07 13:00). Read-only.
- **Side effect found and reverted:** the VG-off PUT (built from the dataset GET, one key changed in the body) also
  rewrote TCM's profile `enable_children` false → true and `children_delimiter` "" → "\n". The update path flattens
  `parent_child` (stored `use_parent_child: true`) into those keys whenever the request carries `parent_child`. That is
  the fork's own `update_dataset` behaviour (register RC-119). No parse ran in between (ingestion tasks unchanged).
  - 17:25 SQL `json_set` restored the two keys on `fork_dataset_profile` (guarded on the changed values; 1 row).
  - 17:25:28 VG-on PUT sent without `parent_child` and `enable_children`, so nothing was flattened. Code 0.
  - Result: TCM's profile is byte-identical (jq -S) to the pre-test profile, `visual_graph_enabled` true included.
- 17:25:28 marker `visual_graph_due` revision 69da9b67…; 17:25:44 build armed (snapshot 1793985944115), lease
  `forkvg_415b…` held by the build owner (monitor 17:25:48).
- Pending: build end, §4 acceptance (hold time from the monitor, 0 image encodes from `jina-hf-runtime`, `vg1` counts
  by family against 314,126 = relation 241,866 + entity 72,260 and production's 317,399, TCM retrieval smoke, log scan),
  cleanup (unit 8).
