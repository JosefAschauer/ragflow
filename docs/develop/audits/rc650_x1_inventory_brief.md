# RC-650 X1 stage a: site inventory table (enumeration brief, lead 2026-12-13, session 13o)

Read-only enumeration. **No code.** Output: `docs/develop/audits/rc650_x1_site_inventory_20261213.md`. It is reviewed on
its own before the X1 code brief goes out (First-shot rule: an enumeration is its own deliverable). It becomes the
checked-in table that the X1 inventory pin P1.2 compares with the parsed call sites.

**Challenge the brief.** If a hard fact below does not match the code, say so under "Brief challenges" at the end of
the output. An empty section is a valid answer.

## Hard facts (lead, this session)

- Main checkout `/home/jo/rf/ragflow_go`, branch `spike/go-qdrant-rc1`, HEAD `9190d45342`. Production code is identical
  to `6fee37f7a8`, the commit the site table and the design were read at (`git diff --name-only 6fee37f7a8..HEAD` lists
  docs only). The table's line numbers therefore hold.
- Inputs (read these sections, not the whole files):
  - Design `rc650_fix_design_20261213.md`: §1.1 (selector decision, the injection table, "Sites that need an explicit
    two-store call", "Proof of coverage" item 1), §2.0 (corrections), the X1 page (`### X1`), and the "Change sites"
    paragraphs of X4, X5, X7, X8 and X9.
  - Site table `rc650_engine_site_table_20261213.md`: row ids A1-A59, B1-B10, C1-C30, D1-D37, E1-E14, §0 rules, the
    UNSURE and "Lead check" sections.
- Rules: CodeGraph first for symbols and callers (`codegraph callers|callees|node` in `/home/jo/rf/ragflow_go`); grep and
  Read for literal sweeps. Do not activate Serena (it rewrites `.serena/project.yml`). No edits outside the output file.
  No container, DB or Qdrant access is needed.

## Scope of the parse (design §1.1 "Proof of coverage" 1)

Production `.go` files (not `_test.go`) in:
`internal/ingestion/knowledge_compile/`, `internal/ingestion/task/`, `internal/service/document/`,
`internal/service/dataset/`, `internal/service/datasetartifact/`, `internal/service/nlp/datasetnav.go`,
`internal/service/user_delete.go`, `internal/service/wikisearch/`, `internal/agentic_rag/`,
`internal/ingestion/service/fork_document.go`. Include files with build tags (`//go:build !ee` stubs too); state the
tag in the row.

## What is a site

The pin is **syntactic** (go/parser + go/ast, no type checker: `golang.org/x/tools` is only an indirect dependency and the
unit runner has no network). So the table lists every syntactic occurrence, and classifies each:

1. Every call expression `X.<Verb>(...)` where `<Verb>` is one of `CreateChunkStore`, `InsertChunks`, `UpdateChunks`,
   `DeleteChunks`, `DropChunkStore`, `ChunkStoreExists`, `Search`, `GetChunk`, **whatever the type of `X`**.
2. Every call `engine.Get()` (any import alias of `ragflow/internal/engine`; give the alias).
3. Every call of a package-level helper in `internal/engine` that takes a `DocEngine` argument and calls a verb
   internally (at least `engine.WalkRows`, `engine.VisitChunkGroups`; list every such helper you find in
   `internal/engine/*.go` first, then their call sites in scope).
4. Every method value of a verb (`f := x.Search`, a verb passed as an argument) in scope.

## Row format (one row per occurrence)

| KEY | CLASS | RECEIVER | LINE | SITE-TABLE ROW | EVIDENCE |

- **KEY** is stable across line drift: `<path relative to internal/>|<enclosing func>|<Verb or engine.Get or helper>|<n>`,
  where `<enclosing func>` is `Func` or `Recv.Method` (pointer stripped; a closure counts as its enclosing named
  function) and `<n>` is the 1-based order of that verb inside that function. Example:
  `service/nlp/datasetnav.go|NavService.docEngine|engine.Get|1`.
- **CLASS** is exactly one of:
  - `compile`: after X1 the handle is the compile view (E2 wholesale, E5 compile handle, E8, E11 helper; the design's
    injection table).
  - `source`: the call must read or write the fork store / router side (B1 `loadActiveSourceChunks`; E11's
    `structureSourceOrder`, design §2.0; any other you find, with the reason).
  - `both`: a pass the site table marks "both" (C5, C10/C11, C12/C13, C19, C25) or that the design's two-store list
    names (X7, X8 pages).
  - `router-on-purpose`: stays on the router by decision (E9 wikisearch, E13 agentic_rag, `agent/tool` is out of
    scope; the nav tools; anything the design says keeps wiki rows out of fork retrieval).
  - `not-engine`: the receiver is not a `DocEngine` (for example a `NavService.Search`, a `wikisearch` service, a
    store wrapper's own `Search` that is itself the classified site one level down). Name the receiver's type.
  - `unsure`: only with a one-line reason; the lead settles it before the review.
- **RECEIVER**: the receiver expression as written (`s.docEngine`, `kcWiringDeps.Engine`, `e`).
- **LINE**: the line at HEAD (evidence only; the pin does not key on it).
- **SITE-TABLE ROW**: the A/B/C/D/E id the row corresponds to, or `NEW` when the site table has no row for it.
- **EVIDENCE**: one short clause: why this class (design line or site-table cell).

## Further sections of the output

1. **Helpers found** (item 3 above), with file:line.
2. **Per-unit owner**: which unit changes the handle of each `compile` / `source` / `both` row (X1 injection, X7, X8,
   X9 per the design's pages). A `both` or `source` row with no owning unit is a finding.
3. **Planned rows** that do not exist at HEAD but that a later unit adds inside the parsed scope, so each unit's brief
   extends the table in its own commit: from the X4 page (`loadForkSourceChunks` in `ingestion/task/fork_compile.go`,
   the `{doc_id}` read on the source handle: `source`) and the X5 page (`CompileForkDocument`, `DiscardForkCompile` and
   any other engine verb the page names: their class). Quote the design line for each.
4. **Site-table rows not found** at HEAD in the scope above (vanished or out of scope), each with the reason.
5. **Counts** per class, per file. Recount them from the rows; do not estimate.
6. **Brief challenges.**

## Done

The output file exists. Every occurrence in scope is a row with one class. The counts were recounted from the rows. You
report the path and the counts per class. You did not touch any other file.
