# P2/P2b post-merge live parse, 2026-11-04

Merge `44fd65cf2` (`lab/p2-epub-images` into main), deployed 19:01 UTC. Script: `p2b_live.sh` (setup, parse, check,
smoke, cleanup). Dataset: a throwaway in tenant `ingest-check`, TCM chunking (`chunk_token_num` 512, delimiter a newline,
no child delimiter, `image_context_size` 0), `enable_vision_rag` and `vision_adaptive_scope` on, no LLM stage, no
enrichment. Book: Accupressure's Potent Points (41,034,946 bytes, copied from the lab TCM dataset's object).

## Result (run 2, the valid one)

| Check | Observed |
|---|---|
| Parse | COMPLETED 19:08:56 → 19:13:56 UTC (5 min) |
| Index step text (`ingestion_task_log`) | `Page(1~100000000): indexed 895 chunks`, no region-skip text (0 skipped) |
| Text points | 895 = the reach run's 895 (`p2_rc49_reach/post_fix.jsonl`) |
| Image chunks | 419 of 419 with empty text (shape A), = reach `captions.empty` 419 |
| Vision points | 419, all `vision_scope: region` |
| Stored objects | 420 under the dataset prefix; every text-point `img_id` has its object |
| Duplicate text bodies (> 40 chars) | 3, all real repetitions in the book ("You do not have to use all of these points…"); no image twin |
| Smoke 1 (paragraph before a captionless image; the picker chose a table row) | code 0, 10 hits |
| Smoke 2 (`acupressure points for headache relief`) | code 0, 10 hits; page of 60: 20 vision then 40 text, text top hit on topic |
| Smoke 3 (the formerly crowded paragraph "You do not have to use all of these points…") | text hits are the three distinct book passages, no fallback-text twin |
| Log scan api/ingestor/admin since 19:00 UTC (raw `docker logs`, RTK bypassed) | 0 `byte drift`/`traceback`/`panic`/`images not stored`/`region images skipped`, 0 error lines |
| Cleanup | dataset deleted, 0 text points, vision collection 404, MinIO prefix empty, token deleted |

The `/retrieval` list puts the vision block before the text block, with rank-derived similarities (0.0107 … 0.0025).
That is the known vision-KB rank artifact (`reference_vision_kb_retrieval_similarity_degenerate`), not a P2b change.

## Run 1 (invalid, deleted)

The script first sent the delimiter as the two characters `\n` (hex `5C6E`) instead of a newline (`0A`, as TCM stores
it). The fork's `naive_merge` splits on each character of a non-wrapped delimiter, so every letter `n` was removed from
the text ("You do ot have to use all of these poi ts"; 962 chunks). Fixed in the script, the dataset was deleted and the
book re-parsed. Register candidate (fork): a literal `\n` in the delimiter field silently deletes a letter from the text.

## Tooling notes

- rc3 resolves an API token through `api_token.user_id` (`resolveAPITokenIdentity`, `internal/service/user.go`).
  A token row without it is refused with 401. `p2b_live.sh` binds it to the tenant owner; `acceptance/a1_accept.sh`
  predates rc3 and would fail its setup the same way.
