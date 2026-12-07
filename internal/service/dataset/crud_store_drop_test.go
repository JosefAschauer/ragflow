package dataset

import (
	"context"
	"errors"
	"slices"
	"testing"

	"ragflow/internal/entity"
	"ragflow/internal/forkmode/forkmodetest"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/storage"

	"gorm.io/gorm"
)

// storeDropEngine is a qdrant engine that records each engine call in one
// event list with the knowledgebase row's delete.
type storeDropEngine struct {
	fakeChatDocEngine
	events  *[]string
	dropErr error
	// store models the dataset's collection: afterDrop runs after each drop
	// (a concurrent writer), and dropErrFrom fails drops from that one on
	// (1-based; 0 never).
	store       *dropStore
	dropErrFrom int
}

type dropStore struct {
	exists    bool
	drops     int
	afterDrop func(s *dropStore)
}

func (e storeDropEngine) GetType() string { return "qdrant" }

func (e storeDropEngine) DeleteChunks(_ context.Context, _ map[string]interface{}, index, kbID string) (int64, error) {
	*e.events = append(*e.events, "DeleteChunks "+index+" "+kbID)
	return 0, nil
}

func (e storeDropEngine) DropChunkStore(_ context.Context, index, kbID string) error {
	*e.events = append(*e.events, "DropChunkStore "+index+" "+kbID)
	if e.store == nil {
		return e.dropErr
	}
	e.store.drops++
	if e.dropErrFrom > 0 && e.store.drops >= e.dropErrFrom {
		return errors.New("drop failed")
	}
	e.store.exists = false
	if e.store.afterDrop != nil {
		e.store.afterDrop(e.store)
	}
	return nil
}

func (e storeDropEngine) WipeVisualGraph(_ context.Context, index, kbID string) error {
	*e.events = append(*e.events, "WipeVisualGraph "+index+" "+kbID)
	return nil
}

// deleteWithStoreDrop deletes kb-1 (fork profile when fork, one document when
// withDocument) on a recording qdrant engine and returns the event list.
func deleteWithStoreDrop(t *testing.T, fork, withDocument bool, dropErr error, configure ...func(*storeDropEngine)) ([]string, *gorm.DB, error) {
	t.Helper()
	forkmodetest.On(t)
	db := setupServiceTestDB(t)
	pushServiceDB(t, db)
	insertDatasetUpdateKB(t, "kb-1", "tenant-1", "Dataset")
	if fork {
		if err := db.Create(&entity.ForkDatasetProfile{KbID: "kb-1", Profile: entity.ForkProfileV1}).Error; err != nil {
			t.Fatal(err)
		}
		useDatasetVGKeys(t, db, true)
	}
	if withDocument {
		if err := db.Create(&entity.Document{ID: "doc-1", KbID: "kb-1", ParserID: "naive", ParserConfig: entity.JSONMap{},
			Type: "pdf", CreatedBy: "tenant-1", Suffix: "pdf"}).Error; err != nil {
			t.Fatal(err)
		}
	}
	factory := storage.GetStorageFactory()
	previous := factory.GetStorage()
	factory.SetStorage(storage.NewMemoryStorage())
	t.Cleanup(func() { factory.SetStorage(previous) })
	previousLocks, previousPurgers := forkrun.RunLocks, forkrun.Purgers
	forkrun.RunLocks = func(string, string) (forkrun.Lock, error) { return freeRunLock{}, nil }
	forkrun.Purgers = func() (forkrun.Purger, error) { return noopForkPurger{}, nil }
	t.Cleanup(func() { forkrun.RunLocks, forkrun.Purgers = previousLocks, previousPurgers })
	var events []string
	if err := db.Callback().Delete().Before("gorm:delete").Register("test:record_kb_delete", func(tx *gorm.DB) {
		switch tx.Statement.Table {
		case "knowledgebase":
			events = append(events, "delete knowledgebase row")
		case "fork_dataset_profile":
			events = append(events, "delete profile row")
		}
	}); err != nil {
		t.Fatal(err)
	}
	service := testDatasetUpdateService(t)
	engine := storeDropEngine{events: &events, dropErr: dropErr}
	for _, c := range configure {
		c(&engine)
	}
	service.docEngine = engine
	var kb entity.Knowledgebase
	if err := db.Where("id = ?", "kb-1").Take(&kb).Error; err != nil {
		t.Fatal(err)
	}
	_, err := service.deleteDataset(t.Context(), &kb)
	return events, db, err
}

// F5a: an upstream dataset's store is dropped before the row transaction,
// with documents and without any.
func TestDeleteDatasetDropsTheUpstreamStore(t *testing.T) {
	for name, withDocument := range map[string]bool{"documents": true, "no documents": false} {
		t.Run(name, func(t *testing.T) {
			events, _, err := deleteWithStoreDrop(t, false, withDocument, nil)
			if err != nil {
				t.Fatal(err)
			}
			drop := slices.Index(events, "DropChunkStore ragflow_tenant-1 kb-1")
			row := slices.Index(events, "delete knowledgebase row")
			if drop < 0 || row < 0 || drop > row {
				t.Errorf("events %v; want the store dropped before the row delete", events)
			}
		})
	}
}

// F5b: a fork dataset's store is not dropped (its points live in the tenant
// collection and go by document).
func TestDeleteDatasetKeepsForkDatasetsOffTheStoreDrop(t *testing.T) {
	events, _, err := deleteWithStoreDrop(t, true, true, nil)
	if err != nil {
		t.Fatal(err)
	}
	for _, event := range events {
		if event == "DropChunkStore ragflow_tenant-1 kb-1" {
			t.Fatalf("fork dataset store dropped: %v", events)
		}
	}
	// R7: every engine call before the profile row's delete: the router
	// reads that row at call time.
	profile := slices.Index(events, "delete profile row")
	if profile < 0 {
		t.Fatalf("events %v; want the profile row deleted", events)
	}
	for _, call := range []string{"DeleteChunks ragflow_tenant-1 kb-1", "WipeVisualGraph ragflow_tenant-1 kb-1"} {
		if at := slices.Index(events, call); at < 0 || at > profile {
			t.Errorf("events %v; want %q before the profile row's delete", events, call)
		}
	}
}

// F5c: a failed drop stops the delete before any row is removed.
func TestDeleteDatasetStopsOnAFailedStoreDrop(t *testing.T) {
	dropErr := errors.New("drop failed")
	events, db, err := deleteWithStoreDrop(t, false, true, dropErr)
	if !errors.Is(err, dropErr) {
		t.Fatalf("err = %v; want the drop failure", err)
	}
	if slices.Contains(events, "delete knowledgebase row") {
		t.Errorf("row deleted after a failed drop: %v", events)
	}
	var kbs, docs int64
	db.Model(&entity.Knowledgebase{}).Where("id = ?", "kb-1").Count(&kbs)
	db.Model(&entity.Document{}).Where("kb_id = ?", "kb-1").Count(&docs)
	if kbs != 1 || docs != 1 {
		t.Errorf("rows after a failed drop: knowledgebase %d, documents %d; want 1, 1", kbs, docs)
	}
}

// Review r1 finding 2: a write in flight that recreates and fills the
// upstream collection after the first drop, while the knowledgebase row still
// exists, is undone by the drop after the commit; after it no write can
// recreate the collection (AdmitCreate needs the row).
func TestDeleteDatasetDropsTheUpstreamStoreAgainAfterTheCommit(t *testing.T) {
	store := &dropStore{exists: true, afterDrop: func(s *dropStore) {
		if s.drops == 1 {
			s.exists = true // a concurrent AddChunk recreated and filled it
		}
	}}
	events, _, err := deleteWithStoreDrop(t, false, true, nil, func(e *storeDropEngine) { e.store = store })
	if err != nil {
		t.Fatal(err)
	}
	row := slices.Index(events, "delete knowledgebase row")
	last := -1
	for i, e := range events {
		if e == "DropChunkStore ragflow_tenant-1 kb-1" {
			last = i
		}
	}
	if store.exists || store.drops != 2 || row < 0 || last < row {
		t.Fatalf("collection exists %v after %d drops; events %v; want a drop after the row delete", store.exists, store.drops, events)
	}
}

// A failed drop after the commit is logged; the delete stands.
func TestDeleteDatasetPostCommitDropFailureIsLogged(t *testing.T) {
	store := &dropStore{exists: true}
	_, db, err := deleteWithStoreDrop(t, false, false, nil, func(e *storeDropEngine) { e.store = store; e.dropErrFrom = 2 })
	if err != nil {
		t.Fatalf("delete = %v; want it to stand", err)
	}
	var n int64
	db.Model(&entity.Knowledgebase{}).Where("id = ?", "kb-1").Count(&n)
	if n != 0 || store.drops != 2 {
		t.Fatalf("knowledgebase rows %d, drops %d; want 0 and 2", n, store.drops)
	}
}
