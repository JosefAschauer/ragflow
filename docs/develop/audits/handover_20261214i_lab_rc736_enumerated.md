# Handover 2026-12-14i (lab session): RC-736 enumerated and reviewed; the design is next

This replaces 14h. Ledger 14i has the facts. Next free register number: **RC-739**. The 12c rules still apply:
- scripted steps;
- `daily_budget.py` at the start, at fan-outs and at breaks;
- Sonnet for coding agents;
- Terra/Sol for round 1 and Neon for round 2.

## State

| Unit | State | Next |
|---|---|---|
| RC-736 (B; B2 can lift it to A) | Enumeration done and Terra r1 folded (`audits/rc736_enumeration_20261214.md`, `aa1fd3c048`, folds in the 14i commit). Three broken reads: B1 the chunk list, B2 the image lookup, B3 the dataset graph | **Design** (`audits/rc736_design.md`), then a Sol/Terra review, then a Sonnet implementer in `/home/jo/rf/ragflow_go-rc736` (no `isolation: worktree`; run `codegraph init` after creating it) |
| RC-738 (C) | Registered: wiki reads on the router (commit view, wiki_query) | Trigger only |
| RC-737 (A provisional) | Unchanged from 14h | Check the suspicion first |
| RC-732/734, X10, X8 follow-up | Unchanged | — |

## Design questions for RC-736 (from the enumeration and the advisor)

1. **Named entry, not a looser shape.** The order and match refusal is the Q1 backstop, and a keyword list has
   the same shape as a doc-scoped retrieval. Options:
   - a bounded `ListDocumentChunks`-style method that the router exposes for fork datasets only;
   - an explicit list intent on the request.
   Either way, `DocEngine.Search` keeps refusing.
2. **Plain list (no keywords).** It mirrors prod's scroll branch:
   - doc scope;
   - `must_not` on `compile_kwd`, `artifact_group_kind` and `mom_kwd`, which is also a lab parity gap for upstream
     datasets: check before changing it;
   - optional `id` list, `id_prefix` (lab only) and `available_int`;
   - an in-memory stable sort: `chunk_order_int`↑, `page_num_int`↑, `top_int`↑, `create_timestamp_flt`↓, with None
     last when ascending and first when descending;
   - an exact total.
3. **Keywords.** At prod parity this needs the Python `text_lexical` query, so the worker (`internal/forkquery`)
   is involved. Decide between a forkquery list operation and an explicit, coded refusal of keyword search on fork
   chunk lists for now. The second loses a prod feature, so it needs a class entry with a trigger. Ask the advisor
   or Fable before deciding.
4. **The `?id=` single-chunk path.** Prod answers "Chunk not found" for compile, GROUP and parent rows and for a
   row of another document. Check what Go `List` does with `ChunkIDs` and `?id=` today.
5. **B2 image lookup.** It needs `img_id` (+`doc_id`) on the bounded engine through a named lookup, or a fork
   branch that reads through the same seam. Check whether fork answer citations load images through these routes;
   if they do, RC-736 becomes class A.
6. **B3 dataset graph.** It needs a `knowledge_graph_kwd` read on a fork dataset. Check what prod returns, and
   whether fork datasets ever hold graph rows.
7. **Before designing,** list every reader of the new bounded methods with Serena `find_referencing_symbols` plus
   CodeGraph.

## Notes

- `.serena/project.yml` md5 is `26876eb1f0c84ef9a0595b7e492d5eee`. The operator's `AGENTS.md` change stays unstaged.
- Reading lab API tokens from MySQL was denied by the auto-mode classifier. Do not work around it. A live probe
  needs the operator, or a test.
- `qdrant-go` is at `172.20.0.2:6333` (container IP only).
- These merged worktrees can be removed (as in 14h): `-rc650x1`, `-rc650x1b`, `-rc650x2`, `-rc650x2b`,
  `-rc650x3` … `-rc650x9`, `-rc731xsw`.
