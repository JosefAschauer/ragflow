# RC-650 X2b cell table, review round 1 (Terra)

Reviewer: codex gpt-6.1-terra, reasoning effort high (profile: default; Codex app 0.177.4, `-s read-only`, exit 0,
tree untouched). The brief set this model, which overrides the agent's regular-tier default (gpt-6.2-sol). Each finding
below was checked against the code by the invoking agent (Claude), who also added the N+1 note.
Document: `docs/develop/audits/rc650_x2b_cell_table.md`. Code read at worktree `/home/jo/rf/ragflow_go-rc650x7`
(HEAD f879595af8). This is a design review: no tests or mutants were run, and mutant outcomes are reasoned from the
code paths.

## Impact checked

- `GetWikiAlteration`, `codegraph callers`: one production caller, `GetArtifactAlteration`
  (`internal/handler/dataset_artifact.go:390`, which filters the four id lists by source permission), and 12 tests in
  `service_wiki_alteration_test.go`. This matches the table.
- `ReadCompileBinding`, `codegraph callers`: `CompileForkDocument` (`internal/ingestion/task/fork_compile_run.go:86`)
  and the tests `TestRC650X2P1_ReadCells`, `TestRC650X2P6_DBErrors` and `TestRC650X2P5_ReadOnMySQL`. This matches the table.
- `wikiTemplateEligible`, `codegraph callers`: only `GetWikiAlteration` (`service.go:1524`).
  `valueHasWikiTemplate`: itself and `wikiTemplateEligible`. `templateKind`: `valueHasWikiTemplate` and
  `groupHasWikiTemplate`.
- Other binding consumers: `compileDirtyWikiDocument` → `loadWikiCompilerParams` (`knowledge_compiler_wiring.go:222`,
  dirty-wiki resolver `:350-366`) still reads `parser_config` or the canvas. X6 plans to change it, so X2b does not
  need to. In the frontend, `web/src/utils/api.ts:218` defines the route, but no component was found that consumes the
  alteration fields.
- No write path is reached. C1 is read-only.

## Findings

### F1: C1 kind rule differs from the one X5 compiles with
- UNIT: C1 (template-kind selection)
- VERDICT: MAJOR
- REASON: C1 uses `templateKind`, which prefers `config.kind` and falls back to `Kind`. X5 compiles through the
  production TemplateResolver, which returns `t.Kind`, and the component chooses the variant with
  `KindToVariant(spec.Kind)`. Take a valid template with `Kind="tree"` and `config.kind="wiki"`. C1 calls it
  eligible, but X5 compiles a tree, so the document shows as newly uploaded and never becomes involved. With the
  values reversed, the document is compiled as wiki and reported as Removed. The dirty-wiki resolver is a third rule:
  it prefers `config.kind` and also accepts `wiki_page`. The divergence already exists on the upstream path, which
  uses `templateKind`. C1 is where the fork path chooses its rule.
- EVIDENCE: `service.go:1662-1667`; `knowledge_compiler_wiring.go:818-829` (`Kind: t.Kind`); `component.go:162`
  (`KindToVariant(spec.Kind)`); `knowledge_compiler_wiring.go:356-362`.
- SCOPE: In the C1 row, state which kind rule the fork path uses. To follow the binding, that should be the rule X5
  compiles by. Add one pin with conflicting `Kind` and `config.kind`. Not verified: whether any template writer can
  store values that disagree. Writing that down would settle the severity.

### F2: P2b.5 asserts the opposite of the binding read
- UNIT: P2b.5
- VERDICT: MAJOR
- REASON: The input is "a document fork row without groups" and the expected result is the profile binding. But a
  document row that exists wins even when it is empty. The profile is used only when the row is absent. X2 already
  pins "empty document row: unbound although the profile binds". As written, P2b.5 would fail against the merged
  reader, or it would push the implementer to add a fallback.
- EVIDENCE: `forkprofile/compile_binding.go:46-53`; `forkprofile/compile_binding_test.go:101-102`; table line for
  P2b.5.
- SCOPE: Split P2b.5 into two pins. (a) No fork row, and the profile binds a wiki group: eligible. Mutant: read only
  the document row. (b) A fork row exists with no groups (or only invalid groups), and the profile binds a wiki
  group: not eligible. Mutant: fall back to the profile whenever the document binding is empty.

### F3: Facts leave out a template filter, and half of P2b.6 is an equivalent mutant
- UNIT: Facts (ReadCompileBinding), P2b.6
- VERDICT: MAJOR
- REASON: `groupQuery` filters a group by tenant and status. `templatesQuery` filters templates by group and status
  only, with no tenant filter. So in C1's union load (`id IN ? AND tenant_id = ? AND status = valid`):
  - The status filter is redundant at read time: the binding has already dropped invalid templates. An
    invalid-template fixture cannot kill "drop the status filter".
  - The tenant filter is not redundant. A template of another tenant inside a valid group of this tenant comes back
    from the binding. X5 would fail to compile it, because `GetTemplate` filters by tenant, so C1's tenant filter is
    the correct rule and that cell does kill its mutant.

  The union load is needed in any case for the kind check, because the binding returns templates of every kind.
- EVIDENCE: `forkprofile/compile_binding.go:123-133`; `dao/compilation_template.go:107-115`.
- SCOPE: In the Facts, note that templates are not tenant-filtered. Split P2b.6 into two pins. Foreign-tenant
  template in a local valid group: not eligible, mutant "drop the tenant filter". Invalid template: either remove
  this pin from the C1 mutant list (the X2 read cells already pin it) or keep it as a control with no C1 mutant.
  Invalid and foreign groups are already X2 pins (`compile_binding_test.go:164-177`).

### F4: P2b.8's fixture fails before the binding read is reached
- UNIT: P2b.8
- VERDICT: MAJOR
- REASON: With a closed DB, the document-list query (`service.go:1483`) fails before any profile or binding read. The
  pin would pass even if C1 swallowed binding errors, so the named mutant ("swallow the error") survives.
- EVIDENCE: `service.go:1481-1486`; the C1 failure state `BINDING-READ-FAILED`.
- SCOPE: Use a targeted failing hook, one per C1 read site: the profile read, the binding read (the fork-row,
  group or template query) and the union template load. Assert the error each one returns.

### F5: Missing cells
- UNIT: P2b pin set
- VERDICT: MAJOR
- REASON: Several input shapes have no pin:
  - **Already-involved eligible document.** It must appear in both the involved and eligible lists and in neither
    difference. The Facts name this exact defect: every compiled fork document counts as Removed. P2b.1 only covers
    the newly-uploaded side.
  - **Involved document that becomes unbound or ineligible.** It must appear in Removed.
  - **Document bound to a wiki template and a non-wiki template, in both orders.** This kills a mutant that checks
    only the first template id.
  - **Fork mode off with a profile row present.** `Of` returns nil, so the upstream path runs. This kills a mutant
    that reads the profile through the DAO and skips the mode check. P2b.9 does not cover it.
  - **Mixed dataset.** No separate cell is needed. Ingestion routes by dataset profile, so every document of a
    profile dataset takes the fork path, and C1's dataset-wide choice matches. P2b.7 already covers an upstream key on
    a fork document.
- EVIDENCE: `service.go:1533-1543`; `forkprofile/forkprofile.go:46-51`; `ingestion/service/ingestion_service.go:1549`
  (Codex-cited, not re-read by Claude).
- SCOPE: Pin rows only.

### F6: Facts overstate today's behaviour
- UNIT: Facts (existing eligibility)
- VERDICT: MINOR
- REASON: "For a fork document the read finds nothing and the document is never eligible" is too broad.
  `valueHasWikiTemplate` searches `parser_config` recursively and also reads the singular
  `compilation_template_group_id`. If a fork document's `parser_config` column carries that key or a wiki template id,
  it is eligible today. C1 is still right to ignore the column on the fork path.
- EVIDENCE: `service.go:1591-1633` (the singular group key at `:1605`).
- SCOPE: Narrow the wording of the Facts. No change to C1.

### F7: C1 still runs several queries per document
- UNIT: C1 (query shape)
- VERDICT: MINOR (performance on a read route, not correctness)
- REASON: C1 says to read `Of` once. But `ReadCompileBinding` reads `Of` again for every document, then the fork row,
  then two queries per group. That is about 3 + 2·groups queries per document. The existing code removed exactly this
  N+1 pattern (`TestGetWikiAlteration_BatchCanvasLoadEliminatesNPlus1`).
- EVIDENCE: `forkprofile/compile_binding.go:39-62`, `:79-90`.
- SCOPE: Either accept it, recorded in the table, or add a batched binding read. That would be a new forkprofile
  function, so it is outside the table's "no new exported API" line, and it is the lead's decision.

## Verified clean

- The cited lines are right: `GetWikiAlteration` :1450, the loop :1515-1531, `wikiTemplateEligible` :1554-1567,
  `templateKind` :1662-1667, `ReadCompileBinding` :38-71.
- The `Of` semantics are right: fork mode off returns nil, else the DAO's Get.
- The routing choice in C1 is right: a profile dataset takes the fork path, otherwise today's path.
- The involved set comes from merged wiki pages' `source_doc_ids`. Codex notes that the table does not show end-to-end
  id parity with X5; that is outside this table's scope.

## Verdict

APPROVE WITH CHANGES. Codex's own verdict was REJECT. Every finding is a correction to the table, not a redesign:
C1's routing is sound, and F1 to F5 are table edits (the kind rule, splitting pins, error-site fixtures, missing
cells). Reviewing model: codex gpt-6.1-terra (high), with findings verified by Claude Opus 5.5.
