package chunk

import (
	"errors"
	"reflect"
	"testing"

	"ragflow/internal/dao"
	"ragflow/internal/service"
)

type x6Mark struct {
	tenant, dataset, doc string
	ids                  []string
	version              int64
}

// RC-650 X6 P6.13 (RC-735): a remove whose delete removed rows marks the
// document dirty even when the stats step then fails; the mark carries source
// version 0 on that branch and the history version on the happy path.
func TestRC650X6P13_RemoveMarksAfterTheDelete(t *testing.T) {
	run := func(t *testing.T, statsErr error) (int64, error, []x6Mark) {
		t.Helper()
		db := setupChunkTestDB(t)
		pushChunkTestDB(t, db)
		insertChunkTestUserTenant(t, "user-1", "tenant-1")
		insertChunkTestKB(t, "kb-1", "tenant-1")
		insertChunkTestDoc(t, "doc-1", "kb-1")
		var marks []x6Mark
		svc := &ChunkService{
			docEngine: &parseTestDocEngine{deleteChunksCount: 2},
			kbDAO:     dao.NewKnowledgebaseDAO(),
			decrementChunkStatsFunc: func(string, string, int64, int64, float64) error {
				return statsErr
			},
			markWikiDirtyFunc: func(tenant, dataset, doc string, ids []string, version int64) {
				marks = append(marks, x6Mark{tenant, dataset, doc, ids, version})
			},
		}
		count, err := svc.RemoveChunks(chunkTestContext(t, "user-1", "tenant-1"), &service.RemoveChunksRequest{
			DatasetID: "kb-1", DocID: "doc-1", ChunkIDs: []string{"chunk-1", "chunk-2"},
		})
		return count, err, marks
	}
	want := x6Mark{"tenant-1", "kb-1", "doc-1", []string{"chunk-1", "chunk-2"}, 0}
	t.Run("stats error", func(t *testing.T) {
		count, err, marks := run(t, errors.New("stats update failed"))
		if err == nil || count != 2 {
			t.Fatalf("count=%d err=%v, want 2 and the stats error", count, err)
		}
		if len(marks) != 1 || !reflect.DeepEqual(marks[0], want) {
			t.Fatalf("marks = %+v, want one %+v", marks, want)
		}
	})
	t.Run("happy path", func(t *testing.T) {
		count, err, marks := run(t, nil)
		if err != nil || count != 2 {
			t.Fatalf("count=%d err=%v", count, err)
		}
		if len(marks) != 1 || !reflect.DeepEqual(marks[0], want) {
			t.Fatalf("marks = %+v, want one %+v", marks, want)
		}
	})
}
