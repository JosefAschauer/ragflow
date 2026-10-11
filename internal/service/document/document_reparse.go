package document

import (
	"context"
	"errors"
	"fmt"

	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkrun"
)

// PrepareForkReparse prepares a batch re-parse with delete (Ingest, and
// ChunkService.Parse) before anything changes (rebase invariant L32): it takes
// one guard over every fork-profile document of docs, on the request's context
// so the leases outlive the admission's deadline, then admits them all under it
// within one absolute deadline (forkrun.AdmitBudget), grouped by dataset.
//
// The caller holds the guard until its loop returns (defer Release) and runs
// the loop under forkrun.WithGuard, passing the admission to each clear
// (StartParseOptions.Admission). A refusal (wrapping forkrun.ErrNotAdmitted)
// names every refused document; it and any other error release the guard and
// change nothing. A request without a fork-profile document gets the no-op
// guard and a nil admission.
func (s *DocumentService) PrepareForkReparse(ctx context.Context, docs []*entity.Document, kbs map[string]*entity.Knowledgebase) (*forkrun.Guard, *forkrun.Admission, error) {
	return s.PrepareForkReparseWith(ctx, docs, kbs, nil)
}

// PrepareForkReparseWith is PrepareForkReparse with overlay: the keys the
// request writes into each document's fork row before its clear (the ingest
// request's enable_vision_rag), which the admission judges over the stored
// config (forkrun.AdmitDocumentsWith).
func (s *DocumentService) PrepareForkReparseWith(ctx context.Context, docs []*entity.Document, kbs map[string]*entity.Knowledgebase,
	overlay map[string]any) (*forkrun.Guard, *forkrun.Admission, error) {
	ids := make([]string, 0, len(docs))
	for _, doc := range docs {
		ids = append(ids, doc.ID)
	}
	guard, err := forkrun.GuardDocumentsByID(ctx, ids)
	if err != nil {
		return nil, nil, err
	}
	admission, err := admitGuarded(ctx, guard, docs, kbs, overlay)
	if err != nil {
		guard.Release()
		return nil, nil, err
	}
	return guard, admission, nil
}

// admitGuarded admits the documents guard holds, one forkrun.AdmitDocuments
// call per dataset, all under one deadline; refusals of every dataset are
// collected into one error.
func admitGuarded(ctx context.Context, guard *forkrun.Guard, docs []*entity.Document, kbs map[string]*entity.Knowledgebase,
	overlay map[string]any) (*forkrun.Admission, error) {
	var datasets []string
	groups := map[string][]*entity.Document{}
	seen := map[string]bool{}
	for _, doc := range docs {
		if seen[doc.ID] || !guard.Holds(doc.ID) {
			continue
		}
		seen[doc.ID] = true
		if _, ok := groups[doc.KbID]; !ok {
			datasets = append(datasets, doc.KbID)
		}
		groups[doc.KbID] = append(groups[doc.KbID], doc)
	}
	if len(datasets) == 0 {
		return nil, nil
	}
	actx, cancel := context.WithTimeout(ctx, forkrun.AdmitBudget)
	defer cancel()
	var admission *forkrun.Admission
	var refusals []*forkrun.RefusalError
	for _, kbID := range datasets {
		kb := kbs[kbID]
		if kb == nil {
			return nil, fmt.Errorf("fork profile: dataset %s of the re-parse is not loaded", kbID)
		}
		tenant, err := dao.NewTenantDAO().GetByID(actx, dao.DB, kb.TenantID)
		if err != nil || tenant == nil {
			return nil, fmt.Errorf("fork profile: tenant of dataset %s: %v", kbID, err)
		}
		admitted, err := forkrun.AdmitDocumentsWith(actx, kb, tenant, groups[kbID], overlay)
		var refusal *forkrun.RefusalError
		switch {
		case errors.As(err, &refusal):
			refusals = append(refusals, refusal)
		case err != nil:
			return nil, err
		default:
			admission = admission.Merge(admitted)
		}
	}
	if err := forkrun.JoinRefusals(refusals); err != nil {
		return nil, err
	}
	// No change may start after the deadline.
	if err := actx.Err(); err != nil {
		return nil, fmt.Errorf("fork profile: re-parse admission: %w", err)
	}
	return admission, nil
}
