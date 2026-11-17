# U0: readers of the GROUP member stamp (design fact 6)

2026-11-17. Code reading in the vendored tree at `510135be4`; no lab retrieval was run (the unit's brief bars the lab
containers). Question: does any reader change ranking or membership when a member carries an
`artifact_group_id` whose GROUP point is missing or stale (the partial state a restarted enrichment run leaves)?

## Readers found

Literal sweep of `artifact_group_id` / `artifact_group_ord` over `api`, `rag`, `agent`, `common` and `memory`
(tests excluded), plus the Go tree. Go reads the field only in the enrichment gateway
(`internal/ingestion/forkindex/enrichment.go`), which admits writes and reads nothing at query time.

| Reader | What it does with the stamp | Ranking or membership? |
|---|---|---|
| `search.py` `_exclude_group_points` (`:1166`), applied at `:581`, `:2728`, `:3000` | store-side `must_not exists artifact_group_kind`: GROUP points never enter a candidate list. Keys on the GROUP-only field, not on the member stamp | no |
| `search.py` `_drop_group_candidates` (`:1218`), at `:2575-2576`, `:2846` | drops GROUP points that leak past the store filter (`_is_group_point`: `vision_scope == group` or `artifact_group_kind`). A member has neither | no |
| `search.py` `_candidate_key` (`:221`), callers `:384`, `:645`, `:799` | the group branch runs only for `vision_scope == group`, i.e. a GROUP point, which the two filters above already removed. A member is keyed by page or region as without groups | no |
| `search.py` `_hydrate_non_text_candidate` (`:1087-1116`) | GROUP branch, same `vision_scope` condition; never reached by a member | no |
| `search.py` `annotate_group_displays` (`:1251-1325`), called at `:2947`, `:3150` | looks the member's group up and attaches the display panel for the citation hover. A missing group is logged and leaves the member as it is (`:1311`, `:1319`) | no (display only) |
| `search.py` `retrieval_by_children` (`:3170`) | keys on `mom_id`, never on the group stamp; a member keeps its stamp through it (`:3140`) | no |
| `prompts/generator.py:447` | passes the stamp through to the citation payload | no |
| `vision_pipeline.py:2641-2650` `_group_panel_image_id` | GROUP points only (`_chunk_visual_scope == group`) | no |
| `vision_pipeline.py:3242-3245`, `:3446-3451`, `:3823` | grounding image specs; the GROUP panel emitter stamps the gid on its own spec, other specs carry none | no |
| `vision_pipeline.py:4149-4152` | dedupe key of the `[Region N]` headers in the grounding prompt includes the chunk's `artifact_group_id` | no; see note |

The comment at `search.py:264-266` ("§6 collapse can swap a member for its parent") and the "pre-collapse" comment at
`:2606` describe the superseded RFC §6 fold. No code folds a member into its GROUP: invariant 157 replaced it, and
the code paths above are the only ones that read the fields.

## Note on `vision_pipeline.py:4152`

The grounding prompt lists one `[Region N]` header per key `(doc_id, page, scope, image_id, artifact_group_id)`. Two
returned chunks that share the first four elements and differ only in their stamp (one stamped, one not, or two
different gids) get two headers instead of one. A stale stamp therefore can only keep a header that a clean state
would have deduplicated; it never removes a chunk, never changes the ranked list and never changes which chunks are
returned. It is a grounding-prompt detail, not a collapse by member stamp.

## Verdict

Fact 6 holds for ranking and membership: GROUP points are not retrieval units, and the member stamp drives the
citation hover (and the region-header dedupe above). §8 (restart, no resume, no cleanup) stands.

Open: the live check the design names (one lab retrieval on a document with groups) was not run in this unit; it
belongs to the U5 window.
