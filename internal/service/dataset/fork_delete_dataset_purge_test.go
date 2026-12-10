package dataset

import (
	"context"
	"errors"
	"testing"

	"gorm.io/gorm"

	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/storage"
)

// deletePurgeCall is one PurgeDocument call as the purger saw it.
type deletePurgeCall struct {
	tenantID, kbID, docID string
	ctxErr                error
	docRows               int64
}

// recordingDeletePurger records each purge with its arguments, the state of
// its context and whether the document row still existed; it answers err.
type recordingDeletePurger struct {
	db    *gorm.DB
	err   error
	calls []deletePurgeCall
}

func (p *recordingDeletePurger) PurgeDocument(ctx context.Context, tenantID, kbID, docID string) error {
	var rows int64
	p.db.Model(&entity.Document{}).Where("id = ?", docID).Count(&rows)
	p.calls = append(p.calls, deletePurgeCall{tenantID: tenantID, kbID: kbID, docID: docID, ctxErr: ctx.Err(), docRows: rows})
	return p.err
}

// deletePurgeFixture seeds kb-1 of tenant-1 with doc-1 (and the fork profile
// when fork), installs free run leases and purger, and returns the dataset.
func deletePurgeFixture(t *testing.T, fork bool, purger *recordingDeletePurger) (*gorm.DB, *entity.Knowledgebase) {
	t.Helper()
	db := setupServiceTestDB(t)
	pushServiceDB(t, db)
	purger.db = db
	insertDatasetUpdateKB(t, "kb-1", "tenant-1", "Dataset")
	if err := db.Create(&entity.Document{ID: "doc-1", KbID: "kb-1", ParserID: "general", ParserConfig: entity.JSONMap{},
		Type: "pdf", CreatedBy: "tenant-1", Suffix: "pdf"}).Error; err != nil {
		t.Fatal(err)
	}
	if fork {
		if err := db.Create(&entity.ForkDatasetProfile{KbID: "kb-1", Profile: entity.ForkProfileV1}).Error; err != nil {
			t.Fatal(err)
		}
	}
	factory := storage.GetStorageFactory()
	previous := factory.GetStorage()
	factory.SetStorage(storage.NewMemoryStorage())
	t.Cleanup(func() { factory.SetStorage(previous) })
	previousLocks, previousPurgers := forkrun.RunLocks, forkrun.Purgers
	forkrun.RunLocks = func(string, string) (forkrun.Lock, error) { return freeRunLock{}, nil }
	forkrun.Purgers = func() (forkrun.Purger, error) { return purger, nil }
	t.Cleanup(func() { forkrun.RunLocks, forkrun.Purgers = previousLocks, previousPurgers })
	useDatasetVGKeys(t, db, true)
	kb, err := dao.NewKnowledgebaseDAO().GetByID(t.Context(), db, "kb-1")
	if err != nil {
		t.Fatal(err)
	}
	return db, kb
}

func deletePurgeRows(t *testing.T, db *gorm.DB) (docs, kbs int64) {
	t.Helper()
	if err := db.Model(&entity.Document{}).Where("kb_id = ?", "kb-1").Count(&docs).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Model(&entity.Knowledgebase{}).Where("id = ?", "kb-1").Count(&kbs).Error; err != nil {
		t.Fatal(err)
	}
	return docs, kbs
}

// TestDeleteDatasetPurgesForkDocumentsBeforeTheRows pins WP17 Must-keep 6's
// dataset-delete purge (crud.go, forkGuard.Purge under GuardForkDocuments,
// L24): deleting a fork-profile dataset purges each fork document's output
// through forkrun.Purgers, with the dataset's tenant and id, on the guard's
// live context (before the guard is released) and while the document row
// still exists; the delete then removes the rows. A failing purge fails the
// delete and keeps the document and dataset rows. A dataset without the fork
// profile purges nothing (control). U0 found no existing pin that fails when
// the Purge call is dropped.
func TestDeleteDatasetPurgesForkDocumentsBeforeTheRows(t *testing.T) {
	t.Run("fork profile", func(t *testing.T) {
		purger := &recordingDeletePurger{}
		db, kb := deletePurgeFixture(t, true, purger)
		if _, err := testDatasetUpdateService(t).deleteDataset(t.Context(), kb); err != nil {
			t.Fatalf("deleteDataset: %v", err)
		}
		want := deletePurgeCall{tenantID: "tenant-1", kbID: "kb-1", docID: "doc-1", docRows: 1}
		if len(purger.calls) != 1 || purger.calls[0] != want {
			t.Fatalf("purges %+v; want one %+v (dataset tenant and id, live guard context, before the rows go)", purger.calls, want)
		}
		if docs, kbs := deletePurgeRows(t, db); docs != 0 || kbs != 0 {
			t.Fatalf("rows after the delete: documents %d, dataset %d; want 0, 0", docs, kbs)
		}
	})
	t.Run("failing purge keeps the rows", func(t *testing.T) {
		injected := errors.New("injected purge failure")
		purger := &recordingDeletePurger{err: injected}
		db, kb := deletePurgeFixture(t, true, purger)
		if _, err := testDatasetUpdateService(t).deleteDataset(t.Context(), kb); !errors.Is(err, injected) {
			t.Fatalf("deleteDataset = %v; want the purge failure", err)
		}
		if docs, kbs := deletePurgeRows(t, db); len(purger.calls) != 1 || docs != 1 || kbs != 1 {
			t.Fatalf("purges %d, documents %d, dataset %d; want 1 purge and both rows kept", len(purger.calls), docs, kbs)
		}
	})
	t.Run("no fork profile", func(t *testing.T) {
		purger := &recordingDeletePurger{}
		db, kb := deletePurgeFixture(t, false, purger)
		if _, err := testDatasetUpdateService(t).deleteDataset(t.Context(), kb); err != nil {
			t.Fatalf("deleteDataset: %v", err)
		}
		if docs, kbs := deletePurgeRows(t, db); len(purger.calls) != 0 || docs != 0 || kbs != 0 {
			t.Fatalf("purges %+v, documents %d, dataset %d; want none purged and the rows gone", purger.calls, docs, kbs)
		}
	})
}
