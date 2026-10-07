# Gate T slice A1 regression: text self-consistency on the re-vendored fork (2026-10-07)
Lab server and recording binary at dd947e1c7 (vendored head 2d3c63ea4, LLD 20.1.8, --help for api/ingestor/admin), api/ingestor/admin recreated. Same driver as Gate V acceptance 2 (`../go_vision_points_20261007/acceptance2-text-readback.md`). Result: s1, O1 Docling and O2 Docling SELF-CONSISTENT with the same counts as before the re-vendor (s1 1/24; O1 44/12027; O2 58/11850).

```
== s1 17:11:55 rerun-with-delete ab3b97724fb54aa1bcbcef07760b5945
17:13:47 status COMPLETED
-- document (status progress chunk_num token_num process_duration)
recordings: 1 and 1 chunks; same ids True; non-volatile fields that differ []; objects 1 and 1, equal True
  stable chunks (identical minus volatile in both recordings): 1 of 1 and 1
  stable objects (same key, size, sha in both recordings): 1 of 1 and 1; of those stored identically: 1
SELF-CONSISTENT
== o1-docling 17:16:02 rerun-with-delete ed914b5f3b2347bab65db61001925849
17:18:35 status COMPLETED
-- document (status progress chunk_num token_num process_duration)
recordings: 44 and 44 chunks; same ids True; non-volatile fields that differ []; objects 45 and 45, equal True
  stable chunks (identical minus volatile in both recordings): 44 of 44 and 44
  stable objects (same key, size, sha in both recordings): 45 of 45 and 45; of those stored identically: 45
SELF-CONSISTENT
== o2-docling 17:22:04 rerun-with-delete d523fbccf0bb4f28a67085c285c19856
17:28:18 status COMPLETED
-- document (status progress chunk_num token_num process_duration)
recordings: 58 and 58 chunks; same ids True; non-volatile fields that differ []; objects 58 and 58, equal True
  stable chunks (identical minus volatile in both recordings): 58 of 58 and 58
  stable objects (same key, size, sha in both recordings): 58 of 58 and 58; of those stored identically: 58
SELF-CONSISTENT
```
