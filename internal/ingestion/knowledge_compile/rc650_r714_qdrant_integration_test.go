//go:build integration

package knowledge_compile

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"reflect"
	"slices"
	"strings"
	"testing"

	"gorm.io/gorm"

	"ragflow/internal/engine"
	"ragflow/internal/engine/types"
	"ragflow/internal/entity"
	kccommon "ragflow/internal/ingestion/component/knowledge_compiler/common"
	"ragflow/internal/service/nav"
	"ragflow/internal/service/nlp"
)

// RC-650 R714 on the lab's qdrant-go: the consumer of a fork-profile dataset, over the
// compile view (engine.CompileStore of the router), with the real navigation service.
// The dataset has no compile collection (C1-C5, an unbound document that was never
// compiled) or has one (S1-S4, a compiled document and a corrective status event). Each
// cell publishes through the SQL scheduler, claims, runs processClaim, and needs an empty
// queue: a batch that errors leaves its claim and cannot pass. The decoy is a source row
// of the document in the tenant collection; every point of that collection is byte-equal
// after (payload, vectors and count). The K control runs the same
// scenario with the router as the consumer's store (the shape before the view) and must
// meet the bounded engine's refusal.

const r714Refusal = "fork datasets are retrieved through POST /api/v1/retrieval"
const r714Decoy = "r714-source"

type r714Fix struct {
	env   *x1bEnv
	kb    string
	docDB *gorm.DB
	sched *mysqlScheduler
	c     *Consumer
	decoy r714Snapshot
}

// r714Snapshot is every point of a collection (id, payload and vectors) keyed by id, with
// the exact point count.
type r714Snapshot struct {
	count  int
	points map[string]any
}

func (e *x1bEnv) r714Snapshot(collection string) r714Snapshot {
	e.t.Helper()
	code, body := e.raw(http.MethodPost, "/collections/"+collection+"/points/count", map[string]any{"exact": true})
	if code/100 != 2 {
		e.t.Fatalf("count %s = %d %s", collection, code, body)
	}
	var counted struct {
		Result struct {
			Count int `json:"count"`
		} `json:"result"`
	}
	if err := json.Unmarshal(body, &counted); err != nil {
		e.t.Fatal(err)
	}
	code, body = e.raw(http.MethodPost, "/collections/"+collection+"/points/scroll",
		map[string]any{"limit": counted.Result.Count + 1, "with_payload": true, "with_vector": true})
	if code/100 != 2 {
		e.t.Fatalf("scroll %s = %d %s", collection, code, body)
	}
	var out struct {
		Result struct {
			Points []map[string]any `json:"points"`
			Next   any              `json:"next_page_offset"`
		} `json:"result"`
	}
	if err := json.Unmarshal(body, &out); err != nil {
		e.t.Fatal(err)
	}
	points := map[string]any{}
	for _, p := range out.Result.Points {
		points[fmt.Sprint(p["id"])] = p
	}
	if out.Result.Next != nil || len(points) != counted.Result.Count {
		e.t.Fatalf("scroll %s returned %d points (next %v), count says %d", collection, len(points), out.Result.Next, counted.Result.Count)
	}
	return r714Snapshot{count: counted.Result.Count, points: points}
}

// assertTenantUnchanged requires every point of the tenant collection byte-equal to the
// snapshot taken at setup.
func (f *r714Fix) assertTenantUnchanged(t *testing.T) {
	t.Helper()
	if after := f.env.r714Snapshot(f.env.base); !reflect.DeepEqual(f.decoy, after) {
		t.Errorf("the tenant collection changed: before %v, after %v", f.decoy, after)
	}
}

type r714Opts struct {
	status  string // the document's status; "" leaves no document row
	created bool   // the dataset's compile collection exists
	router  bool   // the consumer's store is the router, not the view
	reader  Reader // overrides the engine reader when set
}

func r714Setup(t *testing.T, kb string, o r714Opts) *r714Fix {
	t.Helper()
	env := x1bSetup(t)
	env.dataset(kb)
	if o.created {
		env.store(kb)
	}
	if err := env.db.Create(&entity.ForkDatasetProfile{KbID: kb, Profile: entity.ForkProfileV1, ParserConfig: entity.JSONMap{}}).Error; err != nil {
		t.Fatal(err)
	}
	env.plantS(kb, map[string]any{"id": r714Decoy, "doc_id": "d", "available_int": 1, "content_with_weight": "a source chunk of the document"})

	// One database, as in a deployment: the router reads the dataset's profile from it, and
	// the writer reads its knowledgebase row (the dataset's language) and the documents.
	docDB := env.db
	if err := docDB.AutoMigrate(&entity.Document{}, &entity.PipelineOperationLog{}, &entity.IngestionTaskLog{}); err != nil {
		t.Fatal(err)
	}
	if o.status != "" {
		status := o.status
		if err := docDB.Create(&entity.Document{ID: "d", KbID: kb, UserID: "u", ParserID: "naive", ParserConfig: entity.JSONMap{},
			CreatedBy: "u", Suffix: ".txt", Status: &status}).Error; err != nil {
			t.Fatal(err)
		}
	}

	t.Cleanup(engine.InstallForIntegration(env.router))
	previous := nav.GetNavService()
	nav.SetNavService(nlp.NewNavService(nil))
	t.Cleanup(func() { nav.SetNavService(previous) })

	store := env.view
	if o.router {
		store = env.router
	}
	sched := newSQLTestScheduler(t)
	seedKnowledgebases(t, sched.db, kb)
	opts := []Option{WithStorage(store, docDB), WithDeduperFactory(func(context.Context, string) (Deduper, error) { return NewNoopDeduper(), nil })}
	if o.reader != nil {
		opts = append(opts, WithReader(o.reader))
	}
	env.decoy(r714Decoy) // the source row must be there before the action
	return &r714Fix{env: env, kb: kb, docDB: docDB, sched: sched, c: NewConsumer(sched, opts...), decoy: env.r714Snapshot(env.base)}
}

func (f *r714Fix) publish(t *testing.T, event EventType, variants []string) {
	t.Helper()
	if err := f.sched.Publish(t.Context(), f.env.tenant, f.kb, "d", string(event), variants, nil); err != nil {
		t.Fatalf("publish %s: %v", event, err)
	}
}

func (f *r714Fix) claim(t *testing.T) ClaimResult {
	t.Helper()
	cr, ok, err := f.sched.Claim(t.Context(), f.kb)
	if err != nil || !ok || len(cr.Entries) != 1 {
		t.Fatalf("Claim = %+v ok %v err %v; want one entry", cr, ok, err)
	}
	return cr
}

// run publishes one event, claims it, processes the claim and requires it acknowledged.
func (f *r714Fix) run(t *testing.T, event EventType, variants []string) {
	t.Helper()
	f.publish(t, event, variants)
	f.c.processClaim(t.Context(), f.claim(t))
	assertSQLQueueCounts(t, f.sched, f.kb, 0, 0)
}

func (f *r714Fix) compileCode() int {
	code, _ := f.env.raw(http.MethodGet, "/collections/"+f.env.compile(f.kb), nil)
	return code
}

func (f *r714Fix) requireNoCompileCollection(t *testing.T, when string) {
	t.Helper()
	if code := f.compileCode(); code != http.StatusNotFound {
		t.Fatalf("compile collection answers %d %s, want 404 (no batch wrote a row)", code, when)
	}
}

// hasRows reports whether the document's structure rows are in the compile collection, read
// through the view.
func (f *r714Fix) hasRows(t *testing.T) bool {
	t.Helper()
	res, err := f.env.view.Search(t.Context(), &types.SearchRequest{
		IndexNames:   []string{f.env.base},
		KbIDs:        []string{f.kb},
		SelectFields: []string{"id", "source_doc_ids"},
		Filter:       map[string]any{"kb_id": f.kb, "scope_kwd": "dataset", "knowledge_graph_kwd": []string{"entity", "relation"}},
		Limit:        10000,
	})
	if err != nil {
		t.Fatalf("read structure rows through the view: %v", err)
	}
	for _, row := range res.Chunks {
		if slices.Contains(sortedStrings(row["source_doc_ids"]), "d") {
			return true
		}
	}
	return false
}

func r714EmptyCell(t *testing.T, kb, status string, event EventType, variants []string) {
	t.Helper()
	f := r714Setup(t, kb, r714Opts{status: status})
	f.requireNoCompileCollection(t, "before")
	f.run(t, event, variants)
	f.requireNoCompileCollection(t, "after")
	f.assertTenantUnchanged(t)
}

func TestRC650R714C1_CompletedWikiOfAnEnabledDocumentOnAnEmptyDataset(t *testing.T) {
	r714EmptyCell(t, "r714c1", "1", EventTypeCompleted, []string{"wiki"})
}

func TestRC650R714C2_CompletedWikiOfADisabledDocumentOnAnEmptyDataset(t *testing.T) {
	r714EmptyCell(t, "r714c2", "0", EventTypeCompleted, []string{"wiki"})
}

func TestRC650R714C3_EnabledEventOnAnEmptyDataset(t *testing.T) {
	r714EmptyCell(t, "r714c3", "1", EventTypeEnabled, nil)
}

func TestRC650R714C4_DisabledEventOnAnEmptyDataset(t *testing.T) {
	r714EmptyCell(t, "r714c4", "0", EventTypeDisabled, nil)
}

func TestRC650R714C5_DeletedEventOfAGoneDocumentOnAnEmptyDataset(t *testing.T) {
	r714EmptyCell(t, "r714c5", "", EventTypeDeleted, []string{"wiki"})
}

// Control: C3's scenario with the router as the consumer's store reaches the bounded
// engine and fails on its refusal; the failed batch is left unacknowledged.
func TestRC650R714K_RouterAsConsumerStoreIsRefused(t *testing.T) {
	t.Run("processBatch", func(t *testing.T) {
		f := r714Setup(t, "r714ka", r714Opts{status: "1", router: true})
		entries := []BacklogEntry{{DocID: "d", EventType: string(EventTypeEnabled)}}
		err := f.c.processBatch(t.Context(), f.env.tenant, f.kb, "", entries, nil)
		if err == nil {
			t.Fatal("processBatch returned nil on the router: C3 does not bite")
		}
		if !strings.Contains(err.Error(), r714Refusal) {
			t.Fatalf("error = %v, want the bounded engine's refusal %q", err, r714Refusal)
		}
	})
	t.Run("claim_is_not_acknowledged", func(t *testing.T) {
		f := r714Setup(t, "r714kb", r714Opts{status: "1", router: true})
		f.publish(t, EventTypeEnabled, nil)
		f.c.processClaim(t.Context(), f.claim(t))
		var inflight int64
		if err := f.sched.db.Model(&entity.KnowledgeCompileInflight{}).Where("dataset_id = ?", f.kb).Count(&inflight).Error; err != nil {
			t.Fatal(err)
		}
		var backlog int64
		if err := f.sched.db.Model(&entity.KnowledgeCompileBacklog{}).Where("dataset_id = ?", f.kb).Count(&backlog).Error; err != nil {
			t.Fatal(err)
		}
		if inflight+backlog == 0 {
			t.Fatal("the claim was acknowledged on the router: C3 does not bite")
		}
	})
}

// --- 2.4: a compiled fork document and a corrective status event ---

func r714StructureReader() Reader {
	return &fakeReader{products: []kccommon.Product{{
		DocID: "d", Variant: kccommon.VariantStructure, Kind: "graph", TemplateID: "tpl-graph",
		Content: "Alpha description", Vector: rc644Vector(1),
		Meta: map[string]any{"kind": "entity", "name": "Alpha", "entity_type": "concept"},
	}}}
}

// r714Compiled returns a dataset whose document d is compiled: a doc_completed batch at
// status 1 has merged its structure rows.
func r714Compiled(t *testing.T, kb string) *r714Fix {
	t.Helper()
	f := r714Setup(t, kb, r714Opts{status: "1", created: true, reader: r714StructureReader()})
	f.run(t, EventTypeCompleted, []string{"structure"})
	if !f.hasRows(t) {
		t.Fatal("seed: d's structure rows are absent after doc_completed at status 1")
	}
	f.assertTenantUnchanged(t)
	return f
}

func (f *r714Fix) setStatus(t *testing.T, status string) {
	t.Helper()
	if err := f.docDB.Model(&entity.Document{}).Where("id = ?", "d").Update("status", status).Error; err != nil {
		t.Fatal(err)
	}
}

func TestRC650R714S1_EnabledEventMergesTheStructureRows(t *testing.T) {
	f := r714Setup(t, "r714s1", r714Opts{status: "1", created: true, reader: r714StructureReader()})
	if f.hasRows(t) {
		t.Fatal("fixture: d's structure rows are present before the event")
	}
	f.run(t, EventTypeEnabled, nil)
	if !f.hasRows(t) {
		t.Fatal("d's structure rows are absent after doc_enabled at status 1")
	}
	f.assertTenantUnchanged(t)
}

func TestRC650R714S2_DisabledEventRetractsTheStructureRows(t *testing.T) {
	f := r714Compiled(t, "r714s2")
	f.setStatus(t, "0")
	f.run(t, EventTypeDisabled, nil)
	if f.hasRows(t) {
		t.Fatal("d's structure rows are present after doc_disabled at status 0")
	}
	f.assertTenantUnchanged(t)
}

// S3 and S4: the event of a toggle that was reverted names the opposite status; the stored
// status decides.
func TestRC650R714S3_EnabledEventAfterARevertRetractsByTheStoredStatus(t *testing.T) {
	f := r714Compiled(t, "r714s3")
	f.setStatus(t, "0")
	f.run(t, EventTypeEnabled, nil)
	if f.hasRows(t) {
		t.Fatal("d's structure rows are present after doc_enabled at stored status 0; the stored status wins")
	}
	f.assertTenantUnchanged(t)
}

func TestRC650R714S4_DisabledEventAfterARevertMergesByTheStoredStatus(t *testing.T) {
	f := r714Setup(t, "r714s4", r714Opts{status: "1", created: true, reader: r714StructureReader()})
	if f.hasRows(t) {
		t.Fatal("fixture: d's structure rows are present before the event")
	}
	f.run(t, EventTypeDisabled, nil)
	if !f.hasRows(t) {
		t.Fatal("d's structure rows are absent after doc_disabled at stored status 1; the stored status wins")
	}
	f.assertTenantUnchanged(t)
}
