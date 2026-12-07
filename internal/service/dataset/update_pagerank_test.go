package dataset

import (
	"context"
	"errors"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/engine/types"
	"ragflow/internal/service"
)

// pagerankEngine is a page-rank capable engine whose chunk update answers err
// and counts its calls.
type pagerankEngine struct {
	fakeChatDocEngine
	err   error
	calls int
}

func (*pagerankEngine) SupportsPageRank() bool { return true }

func (e *pagerankEngine) UpdateChunks(context.Context, map[string]interface{}, map[string]interface{}, string, string) error {
	e.calls++
	return e.err
}

// The upstream UpdateDataset's PageRank step (P-RC267 U8 d4, d5, PLAN D6 and
// neon r3 F4): a missing text index is tolerated and the saved value stays;
// any other store error answers 500 and the saved value stays too. Neither
// writes the old value back: the write-back is the fork route's alone.
func TestUpdateDatasetPagerankStoreAnswers(t *testing.T) {
	for _, tc := range []struct {
		name     string
		storeErr error
		code     common.ErrorCode
	}{
		{"d4: a missing text index is tolerated", types.ErrIndexNotFound, common.CodeSuccess},
		{"d5: another store error answers 500", errors.New("store unavailable"), common.CodeServerError},
	} {
		t.Run(tc.name, func(t *testing.T) {
			db := setupDatasetUpdateTestDB(t)
			pushServiceDB(t, db)
			insertDatasetUpdateKB(t, "kb-1", "tenant-1", "Original")
			svc := testDatasetUpdateService(t)
			eng := &pagerankEngine{err: tc.storeErr}
			svc.docEngine = eng
			ctx := withDatasetTestContext(t.Context(), "tenant-1", "tenant-1")

			changed := int64(7)
			_, code, err := svc.UpdateDataset(ctx, "kb-1", service.UpdateDatasetRequest{Pagerank: &changed})
			if code != tc.code {
				t.Fatalf("code = %d err = %v, want %d", code, err, tc.code)
			}
			if tc.code == common.CodeSuccess && err != nil {
				t.Fatalf("err = %v, want none", err)
			}
			if tc.code != common.CodeSuccess && (err == nil || err.Error() != tc.storeErr.Error()) {
				t.Fatalf("err = %v, want the store error", err)
			}
			if eng.calls != 1 {
				t.Fatalf("store calls = %d, want 1", eng.calls)
			}
			persisted, getErr := dao.NewKnowledgebaseDAO().GetByID(ctx, db, "kb-1")
			if getErr != nil {
				t.Fatalf("get kb: %v", getErr)
			}
			if persisted.Pagerank != changed {
				t.Fatalf("pagerank = %d, want the saved %d (no write-back on the upstream route)", persisted.Pagerank, changed)
			}
		})
	}
}
