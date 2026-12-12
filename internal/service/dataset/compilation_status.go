package dataset

import (
	"context"
	"errors"
	"strings"
	"time"

	"gorm.io/gorm"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/knowledge_compile"
	"ragflow/internal/permission"
	permissionresponse "ragflow/internal/permission/response"
)

// CompilationStatus is the dataset-level knowledge-compile lifecycle state
// surfaced by GET /datasets/:id/compilation/status.
//
// State is one of idle/pending/running/completed/failed. failed is terminal:
// the dataset spent its claim attempt budget and keeps its backlog until a
// re-arming publish or the retry endpoint. Error is a diagnostic, not a state:
// on pending/running it is the last batch error kept across retries, on failed
// it is the terminal message. A kind filter with no entries of that kind
// reads idle with no error, whatever the row state.
type CompilationStatus struct {
	Kind            string     `json:"kind"`                        // normalized requested compile kind
	State           string     `json:"state"`                       // idle | pending | running | completed | failed
	Error           string     `json:"error,omitempty"`             // most recent batch diagnostic (empty when none)
	Progress        float64    `json:"progress"`                    // current claimed batch progress
	CurrentPhase    string     `json:"current_phase,omitempty"`     // current compiler phase
	ProgressMsg     string     `json:"progress_msg,omitempty"`      // bounded phase log for the UI
	Inflight        int        `json:"inflight"`                    // entries currently claimed (in-flight batch)
	Backlog         int        `json:"backlog"`                     // entries still waiting to be claimed
	LastCompletedAt *time.Time `json:"last_completed_at,omitempty"` // last backlog drain
	UpdatedAt       time.Time  `json:"updated_at"`                  // last scheduling-row activity
}

// GetDatasetCompilationStatus returns the scheduling-row lifecycle state for a
// dataset after verifying the caller can read it. When no row exists the
// dataset has never had any compile work, so the state is idle.
func (d *DatasetService) GetDatasetCompilationStatus(ctx context.Context, datasetID, kind string) (CompilationStatus, common.ErrorCode, error) {
	if datasetID == "" {
		return CompilationStatus{}, common.CodeDataError, errors.New("dataset_id is required")
	}
	if err := permission.NewDatabaseChecker(dao.DB).CheckResource(ctx, permission.ResourceRef{Kind: permission.ResourceKindDataset, ID: datasetID}, permission.OperationRead); err != nil {
		code, permissionErr := permissionresponse.Normalize(err)
		return CompilationStatus{}, code, permissionErr
	}
	requestedKind := strings.ToLower(strings.TrimSpace(kind))
	normalizedKind := normalizeCompilationKind(requestedKind)
	if requestedKind != "" && normalizedKind == "" {
		return CompilationStatus{}, common.CodeDataError, errors.New("unsupported compilation kind")
	}
	st := CompilationStatus{Kind: requestedKind, State: entity.DatasetStateIdle}
	db := dao.GetDB()
	if db == nil {
		return st, common.CodeSuccess, nil
	}
	err := db.WithContext(ctx).Transaction(func(tx *gorm.DB) error {
		var row entity.KnowledgeCompileDataset
		if err := tx.Where("dataset_id = ?", datasetID).First(&row).Error; err != nil {
			if errors.Is(err, gorm.ErrRecordNotFound) {
				return nil // never compiled -> idle
			}
			return err
		}
		st.State = row.State
		if st.State == "" {
			st.State = entity.DatasetStateIdle
		}
		st.Error = row.ErrorMsg
		st.Progress = row.Progress
		st.CurrentPhase = row.CurrentPhase
		st.ProgressMsg = row.ProgressMsg
		var err error
		st.Inflight, err = countCompilationStatusEntries(ctx, tx, (entity.KnowledgeCompileInflight{}).TableName(), datasetID, normalizedKind)
		if err != nil {
			return err
		}
		st.Backlog, err = countCompilationStatusEntries(ctx, tx, (entity.KnowledgeCompileBacklog{}).TableName(), datasetID, normalizedKind)
		if err != nil {
			return err
		}
		if requestedKind != "" && st.Inflight == 0 && st.Backlog == 0 {
			st.State = entity.DatasetStateIdle
			st.Error = ""
			st.Progress = 0
			st.CurrentPhase = ""
			st.ProgressMsg = ""
		}
		st.LastCompletedAt = row.LastCompletedAt
		st.UpdatedAt = row.UpdatedAt
		return nil
	})
	if err != nil {
		return CompilationStatus{}, common.CodeServerError, err
	}
	return st, common.CodeSuccess, nil
}

// CompilationRetry is the result of POST /datasets/:id/compilation/retry.
type CompilationRetry struct {
	// Rearmed is true when the dataset was failed and is pending again; false
	// means it was not failed and nothing changed.
	Rearmed bool `json:"rearmed"`
}

// RetryDatasetCompilation re-arms a failed dataset compile: failed becomes
// pending, the attempt budget restarts and workers are woken. A dataset in any
// other state is a success with no change. The gate is the dataset update
// grant of the neighbouring dataset write route
// (document.applyParserConfigRoute): a valid dataset row, then
// OperationUpdate, with not-found and denied both hidden.
func (d *DatasetService) RetryDatasetCompilation(ctx context.Context, datasetID string) (CompilationRetry, common.ErrorCode, error) {
	if datasetID == "" {
		return CompilationRetry{}, common.CodeDataError, errors.New("dataset_id is required")
	}
	var kb entity.Knowledgebase
	if err := dao.DB.WithContext(ctx).Where("id = ? AND status = ?", datasetID, string(entity.StatusValid)).Take(&kb).Error; err != nil {
		if dao.IsNotFoundErr(err) {
			code, normalized := permissionresponse.NormalizeHidden(permission.ErrResourceNotFound)
			return CompilationRetry{}, code, normalized
		}
		return CompilationRetry{}, common.CodeServerError, err
	}
	checker := permission.NewDatabaseChecker(dao.DB.WithContext(ctx))
	ref := permission.ResourceRef{Kind: permission.ResourceKindDataset, ID: datasetID}
	if err := checker.CheckResource(ctx, ref, permission.OperationUpdate); err != nil {
		code, normalized := permissionresponse.NormalizeHidden(err)
		return CompilationRetry{}, code, normalized
	}
	rearmed, err := knowledge_compile.RetryFailed(ctx, datasetID)
	if err != nil {
		return CompilationRetry{}, common.CodeServerError, err
	}
	return CompilationRetry{Rearmed: rearmed}, common.CodeSuccess, nil
}

func countCompilationStatusEntries(ctx context.Context, db *gorm.DB, table, datasetID, kind string) (int, error) {
	if kind == "" {
		return dao.CountKnowledgeCompileEntries(ctx, db, table, datasetID)
	}
	entries, err := dao.ListKnowledgeCompileEntries(ctx, db, table, datasetID)
	if err != nil {
		return 0, err
	}
	count := 0
	for _, entry := range entries {
		if compilationStatusEntryMatches(entry, kind) {
			count++
		}
	}
	return count, nil
}

func compilationStatusEntryMatches(entry entity.KnowledgeCompileEntry, kind string) bool {
	for _, taskType := range entry.TaskTypes {
		if normalizeCompilationKind(taskType) == kind {
			return true
		}
	}
	if len(entry.TaskTypes) > 0 {
		return false
	}
	if len(entry.Variants) == 0 {
		// Legacy entries without routing metadata can affect every product kind.
		return true
	}
	for _, variant := range entry.Variants {
		if normalizeCompilationKind(variant) == kind {
			return true
		}
		if strings.EqualFold(strings.TrimSpace(variant), "structure") &&
			(kind == "Graph" || kind == "PageIndex" || (kind != "" && labStructureCompilationKinds[strings.ToLower(kind)] == kind)) {
			return true
		}
	}
	return false
}

func normalizeCompilationKind(kind string) string {
	switch strings.ToLower(strings.TrimSpace(kind)) {
	case "wiki", "artifact":
		return "Wiki"
	case "tree", "raptor":
		return "Tree"
	case "graph", "knowledge_graph", "knowledgegraph":
		return "Graph"
	case "mindmap", "mind_map":
		return "Mindmap"
	case "pageindex", "page_index", "skill":
		return "PageIndex"
	default:
		return labStructureCompilationKinds[strings.ToLower(strings.TrimSpace(kind))]
	}
}
