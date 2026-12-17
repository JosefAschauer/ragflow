//go:build integration

package knowledge_compile

import (
	"context"
	"slices"
	"testing"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"

	"ragflow/internal/entity"
	kccommon "ragflow/internal/ingestion/component/knowledge_compiler/common"
	"ragflow/internal/service/nav"
)

// S8 (RC-653): two opposite status toggles whose events were published in the
// opposite order to the order their status writes committed. The consumer
// claims both events from the SQL scheduler and merges through the real
// writer on qdrant-go; the dataset's structure rows must match the document's
// final status, not the last event. The status "1" cell starts with no rows of
// d, so it proves a merge; the status "0" cell first merges d through a
// doc_completed batch at status "1" and checks its rows are present, so it
// proves a retraction. Every batch must be acknowledged (an empty queue), so a
// failed batch cannot pass as either.

func rc653QdrantCell(t *testing.T, kb, finalStatus string, events ...EventType) (present bool) {
	t.Helper()
	env := rc644Setup(t, kb)
	docDB, err := gorm.Open(sqlite.Open(":memory:"), &gorm.Config{})
	if err != nil {
		t.Fatal(err)
	}
	pool, err := docDB.DB()
	if err != nil {
		t.Fatal(err)
	}
	pool.SetMaxOpenConns(1)
	t.Cleanup(func() { _ = pool.Close() })
	if err := docDB.AutoMigrate(&entity.Document{}, &entity.PipelineOperationLog{}, &entity.IngestionTaskLog{}); err != nil {
		t.Fatal(err)
	}
	status := "1"
	if err := docDB.Create(&entity.Document{
		ID: "d", KbID: kb, UserID: "u", ParserID: "naive", ParserConfig: entity.JSONMap{},
		CreatedBy: "u", Suffix: ".txt", Status: &status,
	}).Error; err != nil {
		t.Fatal(err)
	}

	previousNav := nav.GetNavService()
	nav.SetNavService(&recordingNavService{})
	t.Cleanup(func() { nav.SetNavService(previousNav) })

	product := kccommon.Product{
		DocID: "d", Variant: kccommon.VariantStructure, Kind: "graph", TemplateID: "tpl-graph",
		Content: "Alpha description", Vector: rc644Vector(1),
		Meta: map[string]any{"kind": "entity", "name": "Alpha", "entity_type": "concept"},
	}
	sched := newSQLTestScheduler(t)
	seedKnowledgebases(t, sched.db, kb)
	c := NewConsumer(sched,
		WithStorage(env.eng, docDB),
		WithReader(&fakeReader{products: []kccommon.Product{product}}),
		WithWriter(env.writer()),
		WithDeduperFactory(func(context.Context, string) (Deduper, error) { return NewNoopDeduper(), nil }),
		withWikiContributionStore(&memoryWikiContributionStore{items: map[string]wikiDocumentContribution{}}),
	)
	hasRows := func() bool {
		for _, row := range env.entities() {
			if slices.Contains(sortedStrings(row["source_doc_ids"]), "d") {
				return true
			}
		}
		return false
	}
	run := func(phase string, ets ...EventType) bool {
		t.Helper()
		for _, et := range ets {
			if err := sched.Publish(t.Context(), env.tenant, kb, "d", string(et), []string{"structure"}, nil); err != nil {
				t.Fatalf("%s: publish %s: %v", phase, et, err)
			}
		}
		cr, ok, err := sched.Claim(t.Context(), kb)
		if err != nil || !ok || len(cr.Entries) != len(ets) {
			t.Fatalf("%s: Claim = %+v ok %v err %v", phase, cr, ok, err)
		}
		c.processClaim(t.Context(), cr)
		assertSQLQueueCounts(t, sched, kb, 0, 0)
		return hasRows()
	}
	if finalStatus == "0" {
		if !run("seed", EventTypeCompleted) {
			t.Fatal("seed: d's structure rows are absent after doc_completed at status 1")
		}
		if err := docDB.Model(&entity.Document{}).Where("id = ?", "d").Update("status", finalStatus).Error; err != nil {
			t.Fatal(err)
		}
	} else if hasRows() {
		t.Fatal("fixture: d's structure rows are present before the toggles")
	}
	return run("toggle", events...)
}

func TestRC653S8_StatusEventsReconcileOnQdrant(t *testing.T) {
	t.Run("final_status_1_events_enabled_then_disabled", func(t *testing.T) {
		if !rc653QdrantCell(t, "rc653s8a", "1", EventTypeEnabled, EventTypeDisabled) {
			t.Fatal("d's structure rows are absent; want them present (status 1, the last event doc_disabled)")
		}
	})
	t.Run("final_status_0_events_disabled_then_enabled", func(t *testing.T) {
		if rc653QdrantCell(t, "rc653s8b", "0", EventTypeDisabled, EventTypeEnabled) {
			t.Fatal("d's structure rows are present; want them absent (status 0, the last event doc_enabled)")
		}
	})
}
