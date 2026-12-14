package dataset

import (
	"context"
	"errors"
	"slices"
	"strings"
	"testing"

	"ragflow/internal/engine"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode/forkmodetest"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/storage"

	"gorm.io/gorm"
)

// x8Router stands for the lab router: every call it gets is logged with the
// "R " tag into the event list the knowledgebase row's delete also writes.
type x8Router struct {
	fakeChatDocEngine
	events *[]string
	typ    string
}

func (e x8Router) GetType() string { return e.typ }
func (e x8Router) DeleteChunks(_ context.Context, _ map[string]interface{}, index, kbID string) (int64, error) {
	*e.events = append(*e.events, "R DeleteChunks "+index+" "+kbID)
	return 0, nil
}
func (e x8Router) DropChunkStore(_ context.Context, index, kbID string) error {
	*e.events = append(*e.events, "R DropChunkStore "+index+" "+kbID)
	return nil
}
func (e x8Router) WipeVisualGraph(_ context.Context, index, kbID string) error {
	*e.events = append(*e.events, "R WipeVisualGraph "+index+" "+kbID)
	return nil
}

// x8View stands for the compile-store view: a handle distinct from the router,
// its calls logged with the "V " tag.
type x8View struct {
	fakeChatDocEngine
	events  *[]string
	dropErr error
}

func (e x8View) GetType() string { return "qdrant" }
func (e x8View) DropChunkStore(_ context.Context, index, kbID string) error {
	*e.events = append(*e.events, "V DropChunkStore "+index+" "+kbID)
	return e.dropErr
}

// x8Delete deletes kb-1 (one document) on an x8Router of the given engine
// type, with compileStoreOf answering the x8View for that router and counting
// its calls. It returns the event list, the view's call count and the error.
func x8Delete(t *testing.T, fork bool, engineType string, viewErr error) ([]string, int, *gorm.DB, error) {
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
	if err := db.Create(&entity.Document{ID: "doc-1", KbID: "kb-1", ParserID: "naive", ParserConfig: entity.JSONMap{},
		Type: "pdf", CreatedBy: "tenant-1", Suffix: "pdf"}).Error; err != nil {
		t.Fatal(err)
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
	if err := db.Callback().Delete().Before("gorm:delete").Register("test:x8_record_kb_delete", func(tx *gorm.DB) {
		switch tx.Statement.Table {
		case "knowledgebase":
			events = append(events, "delete knowledgebase row")
		case "fork_dataset_profile":
			events = append(events, "delete profile row")
		}
	}); err != nil {
		t.Fatal(err)
	}
	router := x8Router{events: &events, typ: engineType}
	view := x8View{events: &events, dropErr: viewErr}
	calls := 0
	previousOf := compileStoreOf
	compileStoreOf = func(e engine.DocEngine) engine.DocEngine {
		calls++
		if _, ok := e.(x8Router); ok {
			return view
		}
		return e
	}
	t.Cleanup(func() { compileStoreOf = previousOf })
	service := testDatasetUpdateService(t)
	service.docEngine = router
	var kb entity.Knowledgebase
	if err := db.Where("id = ?", "kb-1").Take(&kb).Error; err != nil {
		t.Fatal(err)
	}
	_, err := service.deleteDataset(t.Context(), &kb)
	return events, calls, db, err
}

var x8Kinds = map[string]bool{"fork dataset": true, "upstream dataset": false}

// X8P83: a failed compile-store drop before the row transaction stops the
// delete with the knowledgebase and document rows in place; the router is not
// asked to drop anything.
func TestRC650X8P83_PreCommitDropFailureKeepsTheRows(t *testing.T) {
	for name, fork := range x8Kinds {
		t.Run(name, func(t *testing.T) {
			viewErr := errors.New("view drop failed")
			events, _, db, err := x8Delete(t, fork, "qdrant", viewErr)
			if !errors.Is(err, viewErr) {
				t.Fatalf("err = %v; want the view's drop failure wrapped", err)
			}
			var kbs, docs int64
			db.Model(&entity.Knowledgebase{}).Where("id = ?", "kb-1").Count(&kbs)
			db.Model(&entity.Document{}).Where("kb_id = ?", "kb-1").Count(&docs)
			if kbs != 1 || docs != 1 {
				t.Errorf("rows after the failed drop: knowledgebase %d, documents %d; want 1, 1", kbs, docs)
			}
			if slices.Contains(events, "R DropChunkStore ragflow_tenant-1 kb-1") {
				t.Errorf("events %v; the router must not drop", events)
			}
			if slices.Contains(events, "delete knowledgebase row") {
				t.Errorf("events %v; the row went after a failed drop", events)
			}
		})
	}
}

// X8P87: a dataset of either kind has its compile store dropped on the view
// before the knowledgebase row goes and again after it, and never on the
// router.
func TestRC650X8P87_CompileStoreDroppedBeforeAndAfterTheRow(t *testing.T) {
	for name, fork := range x8Kinds {
		t.Run(name, func(t *testing.T) {
			events, calls, _, err := x8Delete(t, fork, "qdrant", nil)
			if err != nil {
				t.Fatal(err)
			}
			if calls == 0 {
				t.Fatalf("events %v; compileStoreOf never called", events)
			}
			var drops []int
			for i, e := range events {
				if e == "V DropChunkStore ragflow_tenant-1 kb-1" {
					drops = append(drops, i)
				}
				if e == "R DropChunkStore ragflow_tenant-1 kb-1" {
					t.Errorf("events %v; the router dropped", events)
				}
			}
			row := slices.Index(events, "delete knowledgebase row")
			if len(drops) != 2 || row < 0 || drops[0] > row || drops[1] < row {
				t.Fatalf("events %v; want a view drop, the row delete, a view drop", events)
			}
		})
	}
}

// X8P89d: another engine type touches no compile store: the view is never
// asked for and nothing is dropped.
func TestRC650X8P89d_NonQdrantEngineDropsNothing(t *testing.T) {
	for name, fork := range x8Kinds {
		t.Run(name, func(t *testing.T) {
			events, calls, _, err := x8Delete(t, fork, "elasticsearch", nil)
			if err != nil {
				t.Fatal(err)
			}
			if calls != 0 {
				t.Errorf("compileStoreOf called %d times; want 0", calls)
			}
			for _, e := range events {
				if strings.HasSuffix(e, "DropChunkStore ragflow_tenant-1 kb-1") {
					t.Errorf("events %v; want no drop", events)
				}
			}
		})
	}
}
