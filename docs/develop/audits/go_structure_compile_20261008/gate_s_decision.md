# Structure compile — operator decision: refused for now (2026-10-08)

Operator (2026-10-08): "we do 1. but the goal remains to take over 100% of my forks feature - so we need to
deal with all refusals later, they are temporary". Choice 1 of three (keep refused / port via sidecar /
upstream Go plus invariants).

## Evidence (`structure_compile_map.md`, re-checked by the main session)
- Production never ran it: 0 compiled points (`compile_kwd` non-empty) in all 11 Qdrant collections (exact
  counts, main collection 572,929 points); 0 compile tasks (task types: `''` 9,172, `artifact_enrichment`
  2,647, `graphrag` 43, `visual_graph` 11); the only KB carrying the key, `647799168ca411f183980f225967c07d`
  ("ViDoRe tabfquad"), holds `compilation_template_group_id: []` (a no-op in the fork, admitted by the lab).
- A port needs the widest gateway opening so far (search, KNN, get, update, filter delete on the live
  collection, 10k-row scans); `tree` templates use the fork's RAPTOR (unreproducible, F-R-1/F-R-2).
- Upstream Go's compiler is a close port but does not produce the fork's rows (ids, `content_with_weight`
  key order, self-loops, dedup scope, tree algorithm, builtin catalogue, no synthesis, no dataset scope on
  Qdrant, availability toggle; map §4.2).

## What stays as is
Plan mode refuses a non-empty `compilation_template_group_id` (`canonical_plan.py:383-387`) and Go fails the
document naming `structure_compile`; `[]` is admitted. No code changed. Upstream Go's compile routes stay
registered; nothing writes fork-shaped compiled rows in the lab.

## Temporary
On the ledger's deferred-refusal list. Restart from `structure_compile_map.md` §7 (gaps, options, fork-defect
candidates: synthesis rows persisted under the wrong kind, dataset rebuild without embeddings, dataset-scope
rows surviving document delete, 10k scan caps, silent extraction failures, empty-synthesis plan rows).
