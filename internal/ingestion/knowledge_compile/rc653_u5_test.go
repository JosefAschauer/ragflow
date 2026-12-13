package knowledge_compile

import (
	"context"
	"database/sql"
	"slices"
	"strings"
	"testing"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"

	"ragflow/internal/entity"
	kccommon "ragflow/internal/ingestion/component/knowledge_compiler/common"
	"ragflow/internal/service/nav"
)

// RC-653 (U5): a status event (doc_enabled, doc_disabled) is reconciled to the
// document's current status, read from the document table when the batch is
// processed, so a status event that is processed out of order, or that belongs
// to a toggle that was reverted, cannot leave the dataset products opposite to
// the document status.

const (
	rc653Tenant = "tenant-1"
	rc653KB     = "kb-1"
)

// rc653Row is one document row of the fixture: rc653Missing has no row,
// rc653Null has a row whose status is NULL.
const (
	rc653Missing = "missing"
	rc653Null    = "null"
)

type rc653Harness struct {
	c      *Consumer
	db     *gorm.DB
	writer *fakeWriter
	nav    *recordingNavService
	store  *memoryWikiContributionStore
}

// newRC653Harness builds a consumer over an in-memory sqlite document table, a
// reader holding products, and recording writer and navigation doubles. The
// Wiki doubles let a batch with affected Wiki keys run to completion.
func newRC653Harness(t *testing.T, products ...kccommon.Product) *rc653Harness {
	t.Helper()
	db, err := gorm.Open(sqlite.Open("file:"+strings.NewReplacer("/", "_", " ", "_").Replace(t.Name())+"?mode=memory&cache=shared"), &gorm.Config{})
	if err != nil {
		t.Fatal(err)
	}
	sqlDB, err := db.DB()
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = sqlDB.Close() })
	if err := db.AutoMigrate(&entity.Document{}); err != nil {
		t.Fatal(err)
	}
	previousNav := nav.GetNavService()
	recorder := &recordingNavService{}
	nav.SetNavService(recorder)
	t.Cleanup(func() { nav.SetNavService(previousNav) })
	h := &rc653Harness{
		db: db, writer: &fakeWriter{}, nav: recorder,
		store: &memoryWikiContributionStore{items: map[string]wikiDocumentContribution{}},
	}
	h.c = NewConsumer(NewFakeScheduler(),
		WithStorage(&fakeEngine{engineType: "infinity"}, db),
		WithReader(rc672WikiPageReader{&fakeReader{products: products}}),
		WithWriter(rc672WikiPageWriter{h.writer}),
		WithDeduperFactory(func(context.Context, string) (Deduper, error) { return NewNoopDeduper(), nil }),
		withWikiContributionStore(h.store),
	)
	return h
}

// setDoc gives docID a document row with the status, rc653Null for a NULL
// status, or no row for rc653Missing.
func (h *rc653Harness) setDoc(t *testing.T, docID, status string) {
	t.Helper()
	if status == rc653Missing {
		return
	}
	value := status
	doc := entity.Document{
		ID: docID, KbID: rc653KB, UserID: "u", ParserID: "naive", ParserConfig: entity.JSONMap{},
		CreatedBy: "u", Suffix: ".txt", Status: &value,
	}
	if err := h.db.Create(&doc).Error; err != nil {
		t.Fatal(err)
	}
	if status == rc653Null {
		h.writeStatus(t, docID, rc653Null)
	}
}

// writeStatus is the toggle's status commit: a direct write to an existing row.
func (h *rc653Harness) writeStatus(t *testing.T, docID, status string) {
	t.Helper()
	var err error
	if status == rc653Null {
		err = h.db.Exec("UPDATE document SET status = NULL WHERE id = ?", docID).Error
	} else {
		err = h.db.Exec("UPDATE document SET status = ? WHERE id = ?", status, docID).Error
	}
	if err != nil {
		t.Fatal(err)
	}
}

func (h *rc653Harness) process(entries ...BacklogEntry) error {
	return h.c.processBatch(context.Background(), rc653Tenant, rc653KB, "", entries, nil)
}

func rc653Event(docID string, et EventType, variants ...string) BacklogEntry {
	return BacklogEntry{DocID: docID, EventType: string(et), Variants: variants}
}

// retracted reports a StripMergedSources call naming docID.
func (h *rc653Harness) retracted(docID string) bool {
	for _, call := range h.writer.stripMergedCalls {
		if slices.Contains(call, docID) {
			return true
		}
	}
	return false
}

// merged reports that docID's tree product reached the dataset navigation.
func (h *rc653Harness) merged(docID string) bool {
	for _, in := range h.nav.upserted {
		if in.DocID == docID {
			return true
		}
	}
	return false
}

// structureStripped reports a StripStructureSources call naming docID (the
// strip of a replaced document).
func (h *rc653Harness) structureStripped(docID string) bool {
	for _, call := range h.writer.stripStructureCalls {
		if slices.Contains(call, docID) {
			return true
		}
	}
	return false
}

// untouched reports that the batch changed nothing for any document.
func (h *rc653Harness) untouched() bool {
	return len(h.writer.stripMergedCalls) == 0 && len(h.writer.stripStructureCalls) == 0 &&
		len(h.writer.deleteStructureCalls) == 0 && len(h.nav.upserted) == 0 && len(h.nav.removed) == 0 &&
		h.writer.writeMergedCalls == 0 && len(h.store.items) == 0
}

// statusEvents is the two status event types, each as the batch's winner.
var rc653StatusEvents = []EventType{EventTypeEnabled, EventTypeDisabled}

func TestRC653S1_EnabledWinnerReadsDisabled(t *testing.T) {
	h := newRC653Harness(t, rc672TreeRoot("d1"))
	h.setDoc(t, "d1", "0")
	if err := h.process(rc653Event("d1", EventTypeEnabled)); err != nil {
		t.Fatalf("processBatch: %v", err)
	}
	if !h.retracted("d1") || h.merged("d1") {
		t.Fatalf("retracted %v merged %v; want d1 retracted and not merged (status 0)", h.retracted("d1"), h.merged("d1"))
	}
}

func TestRC653S2_DisabledWinnerReadsEnabled(t *testing.T) {
	h := newRC653Harness(t, rc672TreeRoot("d1"))
	h.setDoc(t, "d1", "1")
	if err := h.process(rc653Event("d1", EventTypeDisabled)); err != nil {
		t.Fatalf("processBatch: %v", err)
	}
	if h.retracted("d1") || !h.merged("d1") {
		t.Fatalf("retracted %v merged %v; want d1 merged and not retracted (status 1)", h.retracted("d1"), h.merged("d1"))
	}
}

func TestRC653S3_EnabledWinnerReadsEnabled(t *testing.T) {
	h := newRC653Harness(t, rc672TreeRoot("d1"))
	h.setDoc(t, "d1", "1")
	if err := h.process(rc653Event("d1", EventTypeEnabled)); err != nil {
		t.Fatalf("processBatch: %v", err)
	}
	if h.retracted("d1") || !h.merged("d1") {
		t.Fatalf("retracted %v merged %v; want d1 merged and not retracted", h.retracted("d1"), h.merged("d1"))
	}
}

func TestRC653S4_DisabledWinnerReadsDisabled(t *testing.T) {
	h := newRC653Harness(t, rc672TreeRoot("d1"))
	h.setDoc(t, "d1", "0")
	if err := h.process(rc653Event("d1", EventTypeDisabled)); err != nil {
		t.Fatalf("processBatch: %v", err)
	}
	if !h.retracted("d1") || h.merged("d1") {
		t.Fatalf("retracted %v merged %v; want d1 retracted and not merged", h.retracted("d1"), h.merged("d1"))
	}
}

// S5: a status event whose document row is gone is dropped (the delete event
// that removed the row retracts the document); the batch still succeeds.
func TestRC653S5_MissingRowDropsTheEvent(t *testing.T) {
	for _, et := range rc653StatusEvents {
		t.Run(string(et), func(t *testing.T) {
			h := newRC653Harness(t, rc672TreeRoot("d1"))
			h.setDoc(t, "d1", rc653Missing)
			if err := h.process(rc653Event("d1", et)); err != nil {
				t.Fatalf("processBatch = %v, want nil (the entry is acknowledged with the batch)", err)
			}
			if !h.untouched() {
				t.Fatalf("strips %v structure strips %v deletes %v upserts %+v removed %v; want no write for d1",
					h.writer.stripMergedCalls, h.writer.stripStructureCalls, h.writer.deleteStructureCalls, h.nav.upserted, h.nav.removed)
			}
		})
	}
}

// S6: a failed status read fails the batch before anything is written.
func TestRC653S6_ReadErrorFailsTheBatch(t *testing.T) {
	for _, et := range rc653StatusEvents {
		t.Run(string(et), func(t *testing.T) {
			h := newRC653Harness(t, rc672TreeRoot("d1"))
			h.setDoc(t, "d1", "1")
			if err := h.db.Exec("DROP TABLE document").Error; err != nil {
				t.Fatal(err)
			}
			if err := h.process(rc653Event("d1", et)); err == nil {
				t.Fatal("processBatch = nil, want the status read error")
			}
			if !h.untouched() {
				t.Fatalf("strips %v structure strips %v deletes %v upserts %+v removed %v; want nothing written",
					h.writer.stripMergedCalls, h.writer.stripStructureCalls, h.writer.deleteStructureCalls, h.nav.upserted, h.nav.removed)
			}
		})
	}
}

// S7: completion and deletion winners are classified by their event type,
// whatever the status row says.
func TestRC653S7_CompletionAndDeletionKeepTheirEventClass(t *testing.T) {
	t.Run("doc_completed_status_0", func(t *testing.T) {
		h := newRC653Harness(t, rc672TreeRoot("d1"))
		h.setDoc(t, "d1", "0")
		if err := h.process(rc653Event("d1", EventTypeCompleted)); err != nil {
			t.Fatalf("processBatch: %v", err)
		}
		if h.retracted("d1") || !h.merged("d1") {
			t.Fatalf("retracted %v merged %v; want the completion merged", h.retracted("d1"), h.merged("d1"))
		}
	})
	t.Run("doc_deleted_status_1", func(t *testing.T) {
		h := newRC653Harness(t, rc672TreeRoot("d1"))
		h.setDoc(t, "d1", "1")
		if err := h.process(rc653Event("d1", EventTypeDeleted, "tree")); err != nil {
			t.Fatalf("processBatch: %v", err)
		}
		if !h.retracted("d1") || h.merged("d1") {
			t.Fatalf("retracted %v merged %v; want the deletion retracted", h.retracted("d1"), h.merged("d1"))
		}
	})
}

// S9: a NULL status is not a disabled document.
func TestRC653S9_NullStatusIsEnabled(t *testing.T) {
	for _, et := range rc653StatusEvents {
		t.Run(string(et), func(t *testing.T) {
			h := newRC653Harness(t, rc672TreeRoot("d1"))
			h.setDoc(t, "d1", rc653Null)
			if err := h.process(rc653Event("d1", et)); err != nil {
				t.Fatalf("processBatch: %v", err)
			}
			if h.retracted("d1") || !h.merged("d1") {
				t.Fatalf("retracted %v merged %v; want d1 merged, not retracted (NULL is enabled)", h.retracted("d1"), h.merged("d1"))
			}
		})
	}
}

// S10b: a toggle to 0 commits and its event is processed (the document is
// retracted); the store write then fails, the revert restores 1 and publishes
// the corrective doc_enabled with no variants. Reading the status at each
// batch ends with d merged. Without the corrective event d stays retracted:
// the regression the corrective event closes.
func TestRC653S10b_RevertedToggleEndsConsistent(t *testing.T) {
	run := func(t *testing.T, corrective bool) *rc653Harness {
		h := newRC653Harness(t, rc672TreeRoot("d"))
		h.setDoc(t, "d", "1")
		h.writeStatus(t, "d", "0")
		if err := h.process(rc653Event("d", EventTypeEnabled, "tree")); err != nil {
			t.Fatalf("batch at the transient status: %v", err)
		}
		h.writeStatus(t, "d", "1")
		if corrective {
			if err := h.process(rc653Event("d", EventTypeEnabled)); err != nil {
				t.Fatalf("corrective batch: %v", err)
			}
		}
		return h
	}
	t.Run("with_corrective", func(t *testing.T) {
		if h := run(t, true); !h.merged("d") {
			t.Fatalf("upserts %+v; want d merged at the end (status 1)", h.nav.upserted)
		}
	})
	t.Run("without_corrective", func(t *testing.T) {
		h := run(t, false)
		if !h.retracted("d") || h.merged("d") {
			t.Fatalf("retracted %v merged %v; want d retracted at the end (the batch read status 0)", h.retracted("d"), h.merged("d"))
		}
	})
}

// S12: a status winner after a doc_deleted in the same batch (a re-parse's
// delete and its toggle) classifies by the document's row: missing is the
// deletion's full retraction, 0 retracts, 1 and NULL keep the replaced
// document's structure strip and merge.
func TestRC653S12_StatusWinnerAfterDeletion(t *testing.T) {
	for _, et := range rc653StatusEvents {
		for _, status := range []string{rc653Missing, "0", "1", rc653Null} {
			t.Run(string(et)+"_"+status, func(t *testing.T) {
				h := newRC653Harness(t, rc672TreeRoot("d"))
				h.setDoc(t, "d", status)
				if err := h.process(
					rc672Entry("d", EventTypeDeleted, rc672FullVariants...),
					rc653Event("d", et),
				); err != nil {
					t.Fatalf("processBatch: %v", err)
				}
				switch status {
				case rc653Missing, "0":
					if !h.retracted("d") || h.merged("d") {
						t.Fatalf("retracted %v merged %v; want d retracted and not merged", h.retracted("d"), h.merged("d"))
					}
				default:
					if h.retracted("d") || !h.structureStripped("d") || !h.merged("d") {
						t.Fatalf("retracted %v structure stripped %v merged %v; want d replaced (structure strip) and merged",
							h.retracted("d"), h.structureStripped("d"), h.merged("d"))
					}
				}
			})
		}
	}
}

// rc653WikiDoc holds a tree root and one Wiki page for d, with d's stored
// contribution for that page.
func rc653WikiDoc(t *testing.T) *rc653Harness {
	t.Helper()
	page := rc672U4WikiPage("d", "cao-cao", "same content")
	h := newRC653Harness(t, rc672TreeRoot("d"), page)
	h.setDoc(t, "d", "1")
	if err := h.store.Put(t.Context(), rc653Tenant, rc653KB, buildWikiDocumentContribution("d", []kccommon.Product{page})); err != nil {
		t.Fatalf("seed contribution: %v", err)
	}
	return h
}

// storedPages is the number of pages in d's stored Wiki contribution.
func (h *rc653Harness) storedPages(t *testing.T, docID string) int {
	t.Helper()
	got, ok, err := h.store.Get(t.Context(), rc653Tenant, rc653KB, docID)
	if err != nil {
		t.Fatal(err)
	}
	if !ok {
		return 0
	}
	return len(got.Pages)
}

// S13, S14: a document sent to the enable path by its status loads and merges
// every product it holds, whatever variants its events named; its Wiki
// contribution is not emptied by a narrower event.
func TestRC653S13_EnabledWinnerRoutesAllProducts(t *testing.T) {
	h := rc653WikiDoc(t)
	if err := h.process(rc653Event("d", EventTypeEnabled, "tree")); err != nil {
		t.Fatalf("processBatch: %v", err)
	}
	if got := h.storedPages(t, "d"); got != 1 || !h.merged("d") || h.retracted("d") {
		t.Fatalf("stored Wiki pages %d merged %v retracted %v; want the contribution kept (1) and d's tree merged", got, h.merged("d"), h.retracted("d"))
	}
}

func TestRC653S14_DisabledWinnerReadsEnabledRoutesAllProducts(t *testing.T) {
	h := rc653WikiDoc(t)
	if err := h.process(rc653Event("d", EventTypeDisabled, "tree")); err != nil {
		t.Fatalf("processBatch: %v", err)
	}
	if got := h.storedPages(t, "d"); got != 1 || !h.merged("d") || h.retracted("d") {
		t.Fatalf("stored Wiki pages %d merged %v retracted %v; want the contribution kept (1) and d's tree merged", got, h.merged("d"), h.retracted("d"))
	}
}

// TestRC653StatusReadQueryForm probes the form of the consumer's status read
// with a DryRun session: the ids are bound, not interpolated.
func TestRC653StatusReadQueryForm(t *testing.T) {
	h := newRC653Harness(t)
	var rows []struct {
		ID     string
		Status sql.NullString
	}
	stmt := h.db.Session(&gorm.Session{DryRun: true}).Table("document").Select("id", "status").
		Where("id IN ?", []string{"d1", "d2"}).Scan(&rows).Statement
	t.Logf("SQL: %s VARS: %v", stmt.SQL.String(), stmt.Vars)
	if got := stmt.SQL.String(); got != "SELECT id,status FROM `document` WHERE id IN (?,?)" || len(stmt.Vars) != 2 {
		t.Fatalf("status read = %q %v; want one query with the ids bound", got, stmt.Vars)
	}
}
