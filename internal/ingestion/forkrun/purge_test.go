package forkrun

import (
	"context"
	"errors"
	"fmt"
	"sort"
	"strings"
	"testing"

	"ragflow/internal/engine"
	"ragflow/internal/engine/types"
	"ragflow/internal/entity"
	"ragflow/internal/storage"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"
)

type purgeEngine struct {
	engine.DocEngine
	chunks   []map[string]any
	deleted  []map[string]any
	metadata []map[string]any
}

func (e *purgeEngine) ChunkStoreExists(context.Context, string, string) (bool, error) {
	return true, nil
}
func (e *purgeEngine) MetadataStoreExists(context.Context, string) (bool, error) { return true, nil }
func (e *purgeEngine) Search(_ context.Context, req *types.SearchRequest) (*types.SearchResult, error) {
	if req.Filter["doc_id"] != "doc-1" || len(req.KbIDs) != 1 || req.KbIDs[0] != "kb1" {
		return nil, fmt.Errorf("unexpected search %+v", req)
	}
	return &types.SearchResult{Chunks: e.chunks, Total: int64(len(e.chunks))}, nil
}
func (e *purgeEngine) DeleteChunks(_ context.Context, condition map[string]any, _, _ string) (int64, error) {
	e.deleted = append(e.deleted, condition)
	return 1, nil
}
func (e *purgeEngine) DeleteMetadata(_ context.Context, condition map[string]any, _ string) (int64, error) {
	e.metadata = append(e.metadata, condition)
	return 1, nil
}

type purgeStorage struct {
	storage.Storage
	removed []string
	err     error
}

func (s *purgeStorage) Remove(_ context.Context, bucket, key string, _ ...string) error {
	if s.err != nil {
		return s.err
	}
	s.removed = append(s.removed, bucket+"/"+key)
	return nil
}

func purgeDB(t *testing.T) *gorm.DB {
	t.Helper()
	db, err := gorm.Open(sqlite.Open("file:"+strings.ReplaceAll(t.Name(), "/", "_")+"?mode=memory&cache=shared"), &gorm.Config{})
	if err != nil {
		t.Fatal(err)
	}
	if err := db.AutoMigrate(&entity.Task{}, &entity.ForkObjectInventory{}); err != nil {
		t.Fatal(err)
	}
	for _, row := range []any{
		&entity.Task{ID: "range-1", DocID: "doc-1"},
		&entity.Task{ID: "other", DocID: "doc-2"},
		&entity.ForkObjectInventory{DocID: "doc-1", Bucket: "kb1", Key: "inv-only", KbID: "kb1", TaskID: "range-1"},
		&entity.ForkObjectInventory{DocID: "doc-2", Bucket: "kb1", Key: "other-doc", KbID: "kb1", TaskID: "other"},
	} {
		if err := db.Create(row).Error; err != nil {
			t.Fatal(err)
		}
	}
	return db
}

// TestPurgeDocumentFollowsTheFork pins L23: objects are the inventory plus the
// document's image references in this dataset's bucket; text rows, metadata
// and the ledger go, and only the document's own rows.
func TestPurgeDocumentFollowsTheFork(t *testing.T) {
	db := purgeDB(t)
	eng := &purgeEngine{chunks: []map[string]any{
		{"img_id": "kb1-chunk-a", "display_img_id": "kb1-chunk-a.display.v1"},
		{"img_id": "other-bucket-x"},
		{"img_id": ""},
	}}
	store := &purgeStorage{}
	if err := (EnginePurger{DB: db, Engine: eng, Objects: store}).PurgeDocument(context.Background(), "t1", "kb1", "doc-1"); err != nil {
		t.Fatal(err)
	}
	sort.Strings(store.removed)
	want := []string{"kb1/chunk-a", "kb1/chunk-a.display.v1", "kb1/inv-only"}
	if fmt.Sprint(store.removed) != fmt.Sprint(want) {
		t.Fatalf("removed = %v, want %v", store.removed, want)
	}
	if len(eng.deleted) != 1 || eng.deleted[0]["doc_id"] != "doc-1" || len(eng.metadata) != 1 || eng.metadata[0]["id"] != "doc-1" {
		t.Fatalf("engine deletes = %v, metadata = %v", eng.deleted, eng.metadata)
	}
	var tasks, inventory int64
	db.Model(&entity.Task{}).Count(&tasks)
	db.Model(&entity.ForkObjectInventory{}).Count(&inventory)
	if tasks != 1 || inventory != 1 {
		t.Fatalf("rows left: tasks %d, inventory %d; want only doc-2's", tasks, inventory)
	}
}

// TestPurgeDocumentKeepsLedgerWhenAStepFails pins the barrier: the ledger rows
// are deleted only after every other step succeeded, so the purge is retried.
func TestPurgeDocumentKeepsLedgerWhenAStepFails(t *testing.T) {
	db := purgeDB(t)
	store := &purgeStorage{err: errors.New("object store down")}
	if err := (EnginePurger{DB: db, Engine: &purgeEngine{}, Objects: store}).PurgeDocument(context.Background(), "t1", "kb1", "doc-1"); err == nil {
		t.Fatal("a failed object removal must fail the purge")
	}
	var tasks int64
	db.Model(&entity.Task{}).Where("doc_id = ?", "doc-1").Count(&tasks)
	if tasks != 1 {
		t.Fatalf("ledger rows = %d after a failed purge, want 1", tasks)
	}
}
