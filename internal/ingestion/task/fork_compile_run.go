package task

// The post-run compile of a bound fork document (RC-650 X5): prod's compile
// step after a document's parse, run on the compile store of the dataset, with
// an attempt record that lets the caller discard exactly what one attempt wrote.

import (
	"context"
	"errors"
	"fmt"
	"strings"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/engine"
	"ragflow/internal/entity"
	"ragflow/internal/forkprofile"
	knowledgecompiler "ragflow/internal/ingestion/component/knowledge_compiler"
	kccommon "ragflow/internal/ingestion/component/knowledge_compiler/common"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/ingestion/knowledge_compile"

	"gorm.io/gorm"
)

// forkCompileVectorSize resolves the vector size of the dataset's chunk store:
// the one resolver every size of the compile uses, so a test replaces it once.
var forkCompileVectorSize = wikiMapVectorSizeResolver

// ForkCompileInput is one fork document's compile: Source is the handle the
// document's rows are read on (the router) and Compile the handle the compiled
// rows are written on (the compile store view).
type ForkCompileInput struct {
	DB      *gorm.DB
	Source  engine.DocEngine
	Compile engine.DocEngine
	Tenant  *entity.Tenant
	KB      *entity.Knowledgebase
	Doc     *entity.Document
}

// ForkCompileRecord is what one attempt attempted to write. NewIDs lists every
// compiled id that was not in the attempt's snapshot and every MAP key that had
// no row, each added before its write; StaleIDs lists the snapshot ids the
// attempt did not rewrite and is set only after every write succeeded. The
// caller owns the record and reads it after a failure or a panic.
type ForkCompileRecord struct {
	TenantID, KbID string
	NewIDs         []string
	StaleIDs       []string
}

// ForkCompileResult is the compile's outcome. CompileErr is a failure the run
// survives (the document settles without compile variants); the error
// CompileForkDocument returns is only a stop of the run itself.
type ForkCompileResult struct {
	Variants   []string
	TaskTypes  []string
	CompileErr error
}

// CompileForkDocument compiles the document's templates over its source rows
// and writes the compiled rows and the wiki MAP states on in.Compile. Stale
// rows of an earlier generation stay: the record names them for the caller's
// delete after the task settles.
func CompileForkDocument(ctx context.Context, in ForkCompileInput, rec *ForkCompileRecord) (ForkCompileResult, error) {
	var res ForkCompileResult
	tenantID, kbID, docID := in.Tenant.ID, in.KB.ID, in.Doc.ID
	// fail routes a step error: a stop of the run (the context ended, or the
	// lease was lost) returns, anything else is a compile failure.
	fail := func(step string, err error) (ForkCompileResult, error) {
		err = fmt.Errorf("fork compile %s of document %s: %w", step, docID, err)
		if ctx.Err() != nil {
			return res, errors.Join(ctx.Err(), err)
		}
		if forkrun.LeaseLost(ctx, err) {
			return res, err
		}
		res.CompileErr = err
		return res, nil
	}

	if in.DB == nil {
		return fail("binding", errors.New("no database"))
	}
	binding, err := forkprofile.ReadCompileBinding(ctx, in.DB, tenantID, kbID, docID)
	if err != nil {
		return fail("binding", err)
	}
	if !binding.Bound() {
		return res, nil
	}
	sources, err := loadForkSourceChunks(ctx, in.Source, tenantID, kbID, docID)
	if err != nil {
		return fail("sources", err)
	}
	if len(sources) == 0 {
		return res, nil
	}
	baseName := "ragflow_" + tenantID
	sizeResolver := forkCompileVectorSize(tenantID, kbID)
	size, err := sizeResolver(ctx)
	if err != nil {
		return fail("vector size", err)
	}
	if err := in.Compile.CreateChunkStore(ctx, baseName, kbID, size, "", ""); err != nil {
		return fail("store create", err)
	}
	oldIDs, oldVariants, oldTaskTypes, err := loadCompiledState(ctx, in.Compile, tenantID, kbID, docID)
	if err != nil {
		return fail("snapshot", err)
	}

	ctx = knowledgecompiler.WithDatasetEmbeddingModel(ctx, knowledgeCompilerEmbeddingModelForDataset(in.KB))
	language := ""
	if in.KB.Language != nil {
		language = strings.TrimSpace(*in.KB.Language)
	}
	compiled := make([]map[string]any, 0)
	activeStates := make([]kccommon.WikiMapActiveState, 0)
	for _, templateID := range binding.TemplateIDs {
		params := map[string]any{"compilation_template_id": templateID}
		if binding.LLMID != "" {
			params["llm_id"] = binding.LLMID
		}
		component, err := knowledgecompiler.NewKnowledgeCompilerComponent("Compiler", params)
		if err != nil {
			return fail("compiler "+templateID, err)
		}
		inputs := map[string]any{
			"chunks":     sources,
			"tenant_id":  tenantID,
			"dataset_id": kbID,
			"kb_id":      kbID,
			"doc_id":     docID,
		}
		if language != "" {
			inputs["lang"] = language
		}
		output, err := component.Invoke(ctx, in.DB, inputs)
		if err != nil {
			return fail("compiler "+templateID, err)
		}
		compiled = append(compiled, compiledOutputRows(output)...)
		states, err := wikiActiveStates(output)
		if err != nil {
			return fail("compiler "+templateID, err)
		}
		activeStates = append(activeStates, states...)
	}

	markCompiledProductsHidden(compiled)
	docStatus := in.Doc.Status
	if persisted, err := dao.NewDocumentDAO().GetByID(ctx, in.DB, docID); err == nil && persisted != nil {
		docStatus = persisted.Status
	} else if err != nil {
		common.Warn(fmt.Sprintf("failed to reload document %s status before availability stamp: %v", docID, err))
	}
	applyDocumentAvailability(compiled, docStatus)
	// The record names every id before its write, so a failed or partial write
	// and a panic leave the caller what to remove.
	rec.TenantID, rec.KbID = tenantID, kbID
	snapshot := make(map[string]struct{}, len(oldIDs))
	for _, id := range oldIDs {
		snapshot[id] = struct{}{}
	}
	for _, row := range compiled {
		if id := strings.TrimSpace(anyString(row["id"])); id != "" {
			if _, old := snapshot[id]; !old {
				rec.NewIDs = append(rec.NewIDs, id)
			}
		}
	}
	if len(compiled) > 0 {
		if _, err := in.Compile.InsertChunks(ctx, compiled, baseName, kbID, ""); err != nil {
			return fail("insert", err)
		}
	}

	if len(activeStates) > 0 {
		store, ok := knowledge_compile.NewWikiMapVersionStoreWithVectorSizeResolver(in.DB, in.Compile, sizeResolver).(kccommon.WikiMapActiveStateStore)
		if !ok {
			return fail("MAP store", errors.New("active MAP store is unavailable"))
		}
		for _, state := range activeStates {
			existing, err := store.GetWikiMapActiveState(ctx, state.TenantID, state.DatasetID, state.Key)
			if err != nil {
				return fail("MAP get", err)
			}
			if len(existing) == 0 {
				rec.NewIDs = append(rec.NewIDs, state.Key)
			}
			if err := store.PutWikiMapActiveState(ctx, state); err != nil {
				return fail("MAP put", err)
			}
		}
	}
	// Last: a failure above must leave no stale set for the caller to delete
	// while the attempt's replacements are discarded.
	rec.StaleIDs = staleCompiledIDs(oldIDs, compiled)

	res.Variants = mergeCompiledVariants(oldVariants, compiledVariants(compiled))
	res.TaskTypes = mergeTaskTypes(oldTaskTypes, compiledTaskTypes(compiled))
	return res, nil
}

// compiledOutputRows keeps the compiled rows of a component output: the output
// repeats the source rows it was given.
func compiledOutputRows(output map[string]any) []map[string]any {
	rows := make([]map[string]any, 0)
	items, _ := output["chunks"].([]any)
	for _, item := range items {
		if row, ok := item.(map[string]any); ok && strings.TrimSpace(asCompiledKwd(row)) != "" {
			rows = append(rows, row)
		}
	}
	return rows
}

// DeleteForkCompileIDs deletes rows of the dataset's compile store by id, in
// pages of 1000, stopping at the first error.
func DeleteForkCompileIDs(ctx context.Context, eng engine.DocEngine, tenantID, kbID string, ids []string) error {
	const pageSize = 1000
	for start := 0; start < len(ids); start += pageSize {
		end := min(start+pageSize, len(ids))
		if _, err := eng.DeleteChunks(ctx, map[string]any{"id": ids[start:end], "kb_id": kbID}, "ragflow_"+tenantID, kbID); err != nil {
			return fmt.Errorf("delete compiled rows %d-%d of dataset %s: %w", start, end, kbID, err)
		}
	}
	return nil
}
