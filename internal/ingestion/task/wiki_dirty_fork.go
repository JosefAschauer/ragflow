package task

// The dirty recompile of a fork-profile document (RC-650 X6).
//
// The worker (W) compiles without the document's run lease (L), so a run, a
// purge or a guarded request can change the inputs between W's reads and its
// write. W therefore reads its inputs into a snapshot S before any decision,
// compiles from S, and writes in a window under L that first re-reads the
// inputs and refuses the write when their digest differs from S's. The MAP
// state the compile read is compared the same way. Both refusals re-pend the
// row; the next claim builds a new S.

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"slices"
	"strings"
	"time"

	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/forkprofile"
	knowledgecompiler "ragflow/internal/ingestion/component/knowledge_compiler"
	kc "ragflow/internal/ingestion/component/knowledge_compiler/common"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/ingestion/knowledge_compile"

	appcommon "ragflow/internal/common"

	"gorm.io/gorm"
)

// holdDirtyRunLease takes the document's run lease; tests replace it.
var holdDirtyRunLease = forkrun.HoldRunLease

// wikiDirtyWriteWindow bounds the write window under the run lease. It stays
// below the lease's TTL.
var wikiDirtyWriteWindow = 2 * time.Minute

var errDirtyRunLeaseHeld = errors.New("wiki dirty compile: the document's run lease is held")
var errDirtyInputsChanged = errors.New("wiki dirty compile: the inputs changed before the write")

// forkDirtyInputs is what W's compile and decisions depend on besides the
// document row: the binding, the dataset's embedding model and language, and
// the source rows exactly as passed to the compiler.
type forkDirtyInputs struct {
	templateIDs []string // wiki templates of the binding, in the binding's order
	llmID       string
	embedding   string
	language    string
	sources     []map[string]any
}

// forkDirtySnapshot is S: the document row, the inputs and their digest.
type forkDirtySnapshot struct {
	doc    *entity.Document
	inputs forkDirtyInputs
	digest string
}

// forkDirtyDigest is the canonical encoding the digest hashes. The field order
// is part of the digest.
type forkDirtyDigest struct {
	KbID      string      `json:"kb_id"`
	Status    string      `json:"status"`
	Templates []string    `json:"templates"`
	LLMID     string      `json:"llm_id"`
	Embedding string      `json:"embedding"`
	Sources   [][2]string `json:"sources"`
}

func dirtyHash(payload []byte) string {
	if len(payload) == 0 {
		return ""
	}
	sum := sha256.Sum256(payload)
	return hex.EncodeToString(sum[:])
}

func forkDirtyDigestOf(doc *entity.Document, in forkDirtyInputs) (string, error) {
	status := ""
	if doc.Status != nil {
		status = *doc.Status
	}
	templates := slices.Clone(in.templateIDs)
	slices.Sort(templates)
	sources := make([][2]string, 0, len(in.sources))
	for _, row := range in.sources {
		sources = append(sources, [2]string{anyString(row["id"]), anyString(row["content_with_weight"])})
	}
	encoded, err := json.Marshal(forkDirtyDigest{KbID: doc.KbID, Status: status, Templates: templates, LLMID: in.llmID,
		Embedding: in.embedding, Sources: sources})
	if err != nil {
		return "", err
	}
	return dirtyHash(encoded), nil
}

// readForkDirtyInputs reads the binding, the dataset and the source rows.
func readForkDirtyInputs(ctx context.Context, request knowledge_compile.WikiDirtyRequest) (forkDirtyInputs, error) {
	var in forkDirtyInputs
	binding, err := forkprofile.ReadCompileBinding(ctx, kcWiringDeps.DB, request.TenantID, request.DatasetID, request.DocumentID)
	if err != nil {
		return in, fmt.Errorf("Wiki dirty compile: read the fork binding: %w", err)
	}
	in.llmID = binding.LLMID
	if len(binding.TemplateIDs) > 0 {
		wiki, err := wikiTemplateIDs(ctx, binding.TemplateIDs)
		if err != nil {
			return in, err
		}
		for _, id := range binding.TemplateIDs {
			if slices.Contains(wiki, id) {
				in.templateIDs = append(in.templateIDs, id)
			}
		}
	}
	dataset, err := dao.NewKnowledgebaseDAO().GetByID(ctx, kcWiringDeps.DB, request.DatasetID)
	if err != nil {
		return in, fmt.Errorf("Wiki dirty compile: load dataset: %w", err)
	}
	in.embedding = knowledgeCompilerEmbeddingModelForDataset(dataset)
	if dataset != nil && dataset.Language != nil {
		in.language = strings.TrimSpace(*dataset.Language)
	}
	in.sources, err = loadForkSourceChunks(ctx, kcWiringDeps.SourceEngine, request.TenantID, request.DatasetID, request.DocumentID)
	if err != nil {
		return in, err
	}
	return in, nil
}

// dirtyLeaseError maps the lease's refusal to the sentinel.
func dirtyLeaseError(err error) error {
	if errors.Is(err, forkrun.ErrLeaseUnavailable) {
		return errDirtyRunLeaseHeld
	}
	return fmt.Errorf("Wiki dirty compile: take the run lease: %w", err)
}

func dirtyLeaseOwner(request knowledge_compile.WikiDirtyRequest) string {
	return "wikidirty:" + request.Owner
}

// dirtyLeasePrecheck tries the lease and releases it at once: when a run holds
// it, no LLM call is spent on a write that would be refused. It is a cost
// check; the window's lease is the correctness check.
func dirtyLeasePrecheck(ctx context.Context, request knowledge_compile.WikiDirtyRequest) error {
	_, release, err := holdDirtyRunLease(ctx, request.DocumentID, dirtyLeaseOwner(request))
	if err != nil {
		return dirtyLeaseError(err)
	}
	release()
	return nil
}

// forkDirtyProducts is what the compile returned for the document.
type forkDirtyProducts struct {
	rows     []map[string]any
	affected []string
	removed  []string
	states   []kc.WikiMapActiveState
}

// compileDirtyForkWikiDocument is compileDirtyWikiDocument for a document of a
// fork-profile dataset. doc is the row the caller read first.
func compileDirtyForkWikiDocument(ctx context.Context, request knowledge_compile.WikiDirtyRequest, doc *entity.Document) error {
	if err := dirtyLeasePrecheck(ctx, request); err != nil {
		return err
	}
	inputs, err := readForkDirtyInputs(ctx, request)
	if err != nil {
		return err
	}
	digest, err := forkDirtyDigestOf(doc, inputs)
	if err != nil {
		return err
	}
	snapshot := &forkDirtySnapshot{doc: doc, inputs: inputs, digest: digest}
	disabled := doc.Status != nil && *doc.Status == "0"
	if doc.KbID != request.DatasetID || disabled || len(inputs.templateIDs) == 0 || len(inputs.sources) == 0 {
		return writeForkDirtyWindow(ctx, request, snapshot, nil)
	}
	cctx := knowledgecompiler.WithDatasetEmbeddingModel(ctx, inputs.embedding)
	products := &forkDirtyProducts{}
	for _, templateID := range inputs.templateIDs {
		params := map[string]any{"compilation_template_id": templateID}
		if inputs.llmID != "" {
			params["llm_id"] = inputs.llmID
		}
		compileInputs := map[string]any{
			"chunks":           inputs.sources,
			"tenant_id":        request.TenantID,
			"dataset_id":       request.DatasetID,
			"kb_id":            request.DatasetID,
			"doc_id":           request.DocumentID,
			"wiki_incremental": true,
		}
		if inputs.language != "" {
			compileInputs["lang"] = inputs.language
		}
		output, err := dirtyWikiCompile(cctx, params, compileInputs)
		if err != nil {
			return fmt.Errorf("Wiki dirty compile document %s: %w", request.DocumentID, err)
		}
		products.rows = append(products.rows, wikiCompiledRows(output)...)
		products.affected = append(products.affected, stringValues(output["wiki_affected_slugs"])...)
		products.removed = append(products.removed, stringValues(output["wiki_removed_slugs"])...)
		states, err := wikiActiveStates(output)
		if err != nil {
			return fmt.Errorf("Wiki dirty compile document %s: %w", request.DocumentID, err)
		}
		if len(states) != 1 {
			return fmt.Errorf("Wiki dirty compile document %s: template %s returned no complete active plan", request.DocumentID, templateID)
		}
		products.states = append(products.states, states...)
	}
	return writeForkDirtyWindow(cctx, request, snapshot, products)
}

// writeForkDirtyWindow writes the document's products under the run lease. A
// nil products is the full delete. Under the lease, with a context that ends
// when the lease is lost or the window's deadline passes, it re-reads the
// document and the inputs, compares them with S, compares the MAP states the
// compile read, and only then runs the reconciliation and its publication.
func writeForkDirtyWindow(ctx context.Context, request knowledge_compile.WikiDirtyRequest, snapshot *forkDirtySnapshot, products *forkDirtyProducts) error {
	leaseCtx, release, err := holdDirtyRunLease(ctx, request.DocumentID, dirtyLeaseOwner(request))
	if err != nil {
		return dirtyLeaseError(err)
	}
	wctx, cancel := context.WithTimeout(leaseCtx, wikiDirtyWriteWindow)
	defer release()
	defer cancel()

	doc, err := dao.NewDocumentDAO().GetByID(wctx, kcWiringDeps.DB, request.DocumentID)
	if err != nil {
		if errors.Is(err, gorm.ErrRecordNotFound) {
			return nil
		}
		return fmt.Errorf("Wiki dirty compile: load document: %w", err)
	}
	if doc.KbID != request.DatasetID {
		// A document moved out of the dataset has no products here, whatever
		// else changed.
		return replaceDirtyWikiProducts(wctx, request, nil, nil, nil, nil, true)
	}
	inputs, err := readForkDirtyInputs(wctx, request)
	if err != nil {
		return err
	}
	digest, err := forkDirtyDigestOf(doc, inputs)
	if err != nil {
		return err
	}
	if digest != snapshot.digest {
		return errDirtyInputsChanged
	}
	if products == nil {
		return replaceDirtyWikiProducts(wctx, request, nil, nil, nil, nil, true)
	}
	if err := compareDirtyMapBase(wctx, products.states); err != nil {
		return err
	}
	return replaceDirtyWikiProducts(wctx, request, products.rows, appcommon.DeduplicateTrimmed(products.affected),
		appcommon.DeduplicateTrimmed(products.removed), products.states, false)
}

// compareDirtyMapBase refuses the write when the MAP state stored under a
// state's key is no longer the payload the compile read: a run wrote it in
// between, whole or partly.
func compareDirtyMapBase(ctx context.Context, states []kc.WikiMapActiveState) error {
	if len(states) == 0 {
		return nil
	}
	store, ok := knowledge_compile.NewWikiMapVersionStoreWithVectorSizeResolver(
		kcWiringDeps.DB,
		kcWiringDeps.Engine,
		wikiMapVectorSizeResolver(states[0].TenantID, states[0].DatasetID),
	).(kc.WikiMapActiveStateStore)
	if !ok {
		return fmt.Errorf("Wiki dirty compile: active MAP store is unavailable")
	}
	for _, state := range states {
		stored, err := store.GetWikiMapActiveState(ctx, state.TenantID, state.DatasetID, state.Key)
		if err != nil {
			return fmt.Errorf("Wiki dirty compile: read the active MAP state: %w", err)
		}
		if dirtyHash(stored) != state.BaseSHA256 {
			return errDirtyInputsChanged
		}
	}
	return nil
}
