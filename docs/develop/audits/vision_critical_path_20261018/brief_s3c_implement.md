# Brief: implement S3c (gateway grammar S29/S30, A5 404, A6 gate) — handover step 3 (written 2026-10-24)

Spec: `s3c_design.md` **r1** §2 (decisions) and §3 (pin table P1-P36). Review: `review_s3c_design_r1.md` (ACCEPT WITH
CHANGES, all ten findings applied in r1). Do not re-decide anything settled there; report contradictions instead.

## Hard facts (verified 2026-10-24)

- Main checkout `/home/jo/rf/ragflow_go`, branch `spike/go-qdrant-rc1`. Work in a NEW worktree
  `/home/jo/rf/ragflow_go-s3c` (create it yourself, not `isolation: worktree`; run `codegraph init` on it, about 20 s).
- The lab api runs the W2d binary; every fork chat turn that reaches the section step fails `gateway_refusal`.
  Nothing is deployed by this step. `vision_sidecar/` is bind-mounted live into the lab: this slice changes only
  `vision_sidecar/QUERY.md` there (docs), and even that only with no ingestion task RUNNING.
- Tests run only through `bash build.sh --test ./internal/forkquery/...` (and `./internal/service/...` for slice L),
  with `GO_LAB_BUILD=build-rc2` (the rc2 `build.sh` wipes the native cache on a version mismatch). Never raw `go test`.
- Recorded request bodies: `s3b/classify/{tcm,music}_store.jsonl` (fields `seq`, `label`, `body`, `req_sha256`;
  responses were NOT kept, so responses in pins are synthetic from the fake Qdrant in `gateway_test.go`).
- Classifier: `s3b/classify.sh` + `s3b/zz_s3b_classify_test.go` (overlay via `BUILDER_EXTRA`; bind-mounting a new
  file into read-only `/src` fails).
- Shared grammar for query mode (`route.go:615`, `Documents: docIDs`) and answer mode (`chat_fork.go:180`,
  `Documents: nil`). No mode flag (design §2.1).

## Slices (separate commits; review each, cap 2 rounds)

1. **Grammar** (`internal/forkquery/shapes.go`): value clauses in `parseFilter`/`leafSpec`, `sectionPagesLeaf` (S29),
   `continuationLeaf` (S30), dispatch, value refusal in `checkVisualGraphFilter`. Pins P1-P24.
2. **Gateway** (`gateway.go`): A6 gate drop (P25-P28), A5 object order and counters (P29-P33). Flips
   `gateway_test.go:1670`, `:1672`, `:1860-1863`; `:1673` stays. Stale texts: `vision_sidecar/QUERY.md:132-136`,
   `registry.go:5-8`, `registry.go:52-55`.
3. **Slice L** (`internal/service/chat_fork_stream.go`): retire with nil guard, Warn for non-final turns (P34-P36).
4. **Lab data** (separate; backups first): the `labdata` import's derived page-image refs (design §2.4), then the TCM
   object step re-run; the 8 present-in-production keys must land. Not part of slices 1-3.

## Rules

- Impact first: CodeGraph `callers`/`impact` for every changed symbol (list in design §1); Serena
  `find_referencing_symbols` for method values. Report an "Impact checked" section.
- Mutation-test every pin with the mutant named in §3; P3, P7, P16, P24, P27 have none by design (say so).
- Re-run the classifier: every A1/A1c/A2 row admits; the S33 control classifies S21, S21, S29.
- Reviews: `codex-code-reviewer`, TIER complex for slices 1-2, regular for 3.
- **A4 stays an open refusal** (operator decision 2026-10-24, design §2.5): it is admitted in the lab change that
  re-vendors the RC-28 fix, not here.
- After merge: deploy with the W2d procedure (`w2d/s33_evidence.md` §Deploy), settle F5 (design §2.7), re-run S33
  plus one `stream: true` turn. A paid TCM turn needs the operator's OK.
