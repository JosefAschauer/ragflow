# Review 4529811e2 slot lock (astra pass + verification)
Reviewer: codex gpt-6-astra (profile: default); raw output /tmp/ragflow-go-codex-review.out. Codex verdict SHIP, no findings.

## Findings (after verification)
F1 Low VERIFIED - ErrSharedSchemaMutation text (gateway.go:456-458 in patch) says "re-run the range; a collection that
still needs the step is then held exclusive", but collectionReady (sidecar.go:~380) checks only exists + migration phase +
vision recorded, never payload_schema. A ready collection whose content_with_weight text index differs (e.g. QDRANT
text_index_tokenizer changed) or lacks text_lexical_generation_kwd is held shared again on every re-run and refused again:
permanent failure of every index call of that tenant while index_slots > 1. Named failure, not silent corruption.
Live lab check: TCM-type collections' payload_schema matches what the fork sends (multilingual/lowercase/on_disk; marker keyword), so not triggered today.
Fix: either add the payload-index check (text index + marker for text, none for vision) to collectionReady, or correct the message
to say re-run needs index_slots 1 / an exclusive caller.

## Verified clean
- Q1 a: exclusive takes intent + slots 0..7; shared(n>1) takes intent around slot try; shared(1) = slot 0 which exclusive also takes.
- Q1 b: intent in trySlot not renewed, TTL 5 min bound; Release compare-and-delete (redis.go:1114); lost SetNX reply leaks TTL-bounded (pre-existing).
- Q1 c: lockSet cancels held with errLeaseLost; same tolerance as holdSplit (vg_lease.go:173-177): Renew false tolerated until ttl-renewEvery (pre-existing).
- Q1 d: order run -> vision -> tenant; shared holders never wait while holding a tenant key; Enrich/VG/settings take no vision lease.
- Q2: gateway.Shared set from holdTenant result before serving; checkSettingsGeneration after holdTenant on every path.
- Q3: schema routes PUT/PATCH collection, PUT vectors refused before body; vision vectors PUT refused (visionCheck nil); /state non-GET refused; sameIndex exact vs live payload_schema shape (checked on lab qdrant-go 172.20.0.2).

## Residual (not findings)
- Mixed slot config across processes (a 1-slot or old-binary process holding slot 0 non-shared beside 3-slot shared holders) - design F3, deploy note.
