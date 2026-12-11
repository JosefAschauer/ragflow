//go:build integration

package knowledge_compile

import (
	"context"
	"net/url"
	"os"
	"regexp"
	"slices"
	"sort"
	"testing"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"

	"ragflow/internal/engine"
	"ragflow/internal/engine/types"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode"
	kccommon "ragflow/internal/ingestion/component/knowledge_compiler/common"
	"ragflow/internal/service/nav"
)

// The dataset-structure writer on the lab's qdrant-go (RC-644 fix unit,
// rc644_fix_design_20261211.md §3): engineWriter and processBatch driven through
// the forkQdrantRouter the engine package builds, over an upstream-kind
// dataset. The endpoint and run id come from the runner (U7IT_QDRANT_URL,
// U7IT_RUN, as docker/go-lab-qdrant-it.sh passes them); the endpoint must be a
// private container address (never localhost:6333, which is production's
// Qdrant). Every collection is chunks_ragflow_u7it<run>_<dataset>; each test
// refuses to start when its collection exists and drops it in its cleanup.

var rc644Run = regexp.MustCompile(`^[a-z0-9]{8,24}$`)

const rc644Dim = 4

type rc644Env struct {
	t      *testing.T
	eng    engine.DocEngine
	db     *gorm.DB
	tenant string
	base   string
	kb     string
}

// rc644Setup opens the router on qdrant-go with a database holding the
// dataset's knowledgebase row (the store's create check) and no fork profile
// (so the dataset is upstream kind), and creates the dataset's collection.
func rc644Setup(t *testing.T, kb string) *rc644Env {
	t.Helper()
	endpoint, run := os.Getenv("U7IT_QDRANT_URL"), os.Getenv("U7IT_RUN")
	if endpoint == "" && run == "" {
		t.Skip("U7IT_QDRANT_URL and U7IT_RUN are unset (the lab qdrant-go runner sets them)")
	}
	if !rc644Run.MatchString(run) {
		t.Fatalf("refusing run id %q", run)
	}
	if _, err := url.Parse(endpoint); err != nil {
		t.Fatalf("endpoint %q: %v", endpoint, err)
	}
	db, err := gorm.Open(sqlite.Open(":memory:"), &gorm.Config{})
	if err != nil {
		t.Fatal(err)
	}
	sqlDB, err := db.DB()
	if err != nil {
		t.Fatal(err)
	}
	sqlDB.SetMaxOpenConns(1)
	if err := db.AutoMigrate(&entity.Knowledgebase{}, &entity.ForkDatasetProfile{}); err != nil {
		t.Fatal(err)
	}
	tenant := "u7it" + run
	valid := string(entity.StatusValid)
	if err := db.Create(&entity.Knowledgebase{ID: kb, TenantID: tenant, Name: kb, EmbdID: "embed@x",
		Permission: string(entity.TenantPermissionMe), CreatedBy: tenant, ParserID: string(entity.ParserTypeNaive),
		ParserConfig: entity.JSONMap{}, Status: &valid}).Error; err != nil {
		t.Fatal(err)
	}
	t.Cleanup(forkmode.Set(true))
	eng, err := engine.NewQdrantEngineForIntegration(endpoint, func() *gorm.DB { return db })
	if err != nil {
		t.Fatal(err)
	}
	env := &rc644Env{t: t, eng: eng, db: db, tenant: tenant, base: "ragflow_" + tenant, kb: kb}
	ctx := context.Background()
	exists, err := eng.ChunkStoreExists(ctx, env.base, kb)
	if err != nil {
		t.Fatalf("store exists check: %v", err)
	}
	if exists {
		t.Fatalf("the store of %s/%s already exists", env.base, kb)
	}
	if err := eng.CreateChunkStore(ctx, env.base, kb, rc644Dim, "naive", "English"); err != nil {
		t.Fatalf("create store: %v", err)
	}
	t.Cleanup(func() {
		if err := eng.DropChunkStore(context.Background(), env.base, kb); err != nil {
			t.Errorf("drop store %s/%s: %v", env.base, kb, err)
		}
	})
	return env
}

func (e *rc644Env) writer() engineWriter {
	return engineWriter{
		eng:                 e.eng,
		commitService:       &recordingPageCommitter{},
		pageVersionRecorder: silentPageHistory{},
		resolveLanguage:     func(context.Context, string) (string, error) { return "English", nil },
	}
}

func (e *rc644Env) consumer(w Writer) *Consumer {
	e.t.Helper()
	previous := nav.GetNavService()
	nav.SetNavService(&recordingNavService{})
	e.t.Cleanup(func() { nav.SetNavService(previous) })
	return NewConsumer(
		NewFakeScheduler(),
		WithReader(&fakeReader{}),
		WithWriter(w),
		withWikiContributionStore(&memoryWikiContributionStore{items: map[string]wikiDocumentContribution{}}),
	)
}

func rc644Vector(seed float32) []float32 {
	return []float32{seed, 1, 0.5, 0.25}
}

// rows reads the dataset's rows matching filter (kb_id is added), by id.
func (e *rc644Env) rows(filter map[string]any, fields ...string) map[string]map[string]any {
	e.t.Helper()
	merged := map[string]any{"kb_id": e.kb}
	for k, v := range filter {
		merged[k] = v
	}
	if len(fields) == 0 {
		fields = []string{"id"}
	}
	res, err := e.eng.Search(context.Background(), &types.SearchRequest{
		IndexNames:   []string{e.base},
		KbIDs:        []string{e.kb},
		SelectFields: fields,
		Filter:       merged,
		Limit:        10000,
	})
	if err != nil {
		e.t.Fatalf("read rows %v: %v", filter, err)
	}
	out := map[string]map[string]any{}
	for _, c := range res.Chunks {
		if id, _ := c["id"].(string); id != "" {
			out[id] = c
		}
	}
	return out
}

func (e *rc644Env) markers() map[string]map[string]any {
	return e.rows(map[string]any{"knowledge_graph_kwd": "kg_build_meta"}, "id", "compile_kwd")
}

func (e *rc644Env) entities() map[string]map[string]any {
	return e.rows(map[string]any{"scope_kwd": "dataset", "knowledge_graph_kwd": []string{"entity", "relation"}},
		"id", "name_kwd", "compile_kwd", "source_doc_ids", "type_kwd", "from_entity_kwd", "to_entity_kwd")
}

func sortedStrings(v any) []string {
	out := firstStringSlice(v)
	out = append([]string(nil), out...)
	sort.Strings(out)
	return out
}

func entityBucket(name, kind string, docs ...string) StructureBucket {
	return StructureBucket{
		Name: name, Type: "concept", Description: name + " description",
		CompileKwd: kind, TemplateKind: kind, TemplateID: "tpl-" + kind,
		SourceDocIDs: docs, Vector: rc644Vector(1),
	}
}

// --- P0 / P0b: the retraction of a wiki dataset's document completes ---

func rc644WikiDataset(t *testing.T, kb string) *rc644Env {
	env := rc644Setup(t, kb)
	err := env.writer().WriteMerged(context.Background(), env.tenant, kb, []kccommon.Product{{
		Variant: kccommon.VariantWiki, Content: "# Alpha\n\nBody", Vector: rc644Vector(1),
		Meta: map[string]any{"kind": "page", "slug": "entity/alpha", "page_type": "entity", "source_doc_ids": []string{"d1"}},
	}})
	if err != nil {
		t.Fatalf("seed wiki row: %v", err)
	}
	if got := env.rows(map[string]any{"source_doc_ids": []string{"d1"}}); len(got) != 1 {
		t.Fatalf("seeded wiki rows = %v, want one", got)
	}
	return env
}

func TestRC644P0WikiDatasetDeleteBatchCompletes(t *testing.T) {
	env := rc644WikiDataset(t, "rc644p0")
	err := env.consumer(env.writer()).processBatch(context.Background(), env.tenant, env.kb, "",
		[]BacklogEntry{{DocID: "d1", EventType: string(EventTypeDeleted)}}, nil)
	if err != nil {
		t.Fatalf("processBatch (deleted d1) = %v, want nil", err)
	}
}

func TestRC644P0bWikiDatasetDisableBatchCompletes(t *testing.T) {
	env := rc644WikiDataset(t, "rc644p0b")
	err := env.consumer(env.writer()).processBatch(context.Background(), env.tenant, env.kb, "",
		[]BacklogEntry{{DocID: "d1", EventType: string(EventTypeDisabled)}}, nil)
	if err != nil {
		t.Fatalf("processBatch (disabled d1) = %v, want nil", err)
	}
}

// --- engine wrappers: the real router with one injected failure, or a recorder ---

// failOnceEngine is the router with exactly one injected Search failure: the
// first request match selects.
type failOnceEngine struct {
	engine.DocEngine
	match func(*types.SearchRequest) bool
	fired bool
}

func (e *failOnceEngine) Search(ctx context.Context, req *types.SearchRequest) (*types.SearchResult, error) {
	if !e.fired && e.match(req) {
		e.fired = true
		return nil, errInjected
	}
	return e.DocEngine.Search(ctx, req)
}

var errInjected = errorString("injected engine error")

type errorString string

func (e errorString) Error() string { return string(e) }

// isMarkerScan selects DeleteStructureForDocs' marker scan: every
// kg_build_meta row of the dataset, no kind named (the history read before the
// marker delete names its kind).
func isMarkerScan(req *types.SearchRequest) bool {
	_, hasKind := req.Filter["compile_kwd"]
	return req.Filter["knowledge_graph_kwd"] == "kg_build_meta" && !hasKind
}

// isGhostScan selects DeleteStructureForDocs' ghost scan.
func isGhostScan(req *types.SearchRequest) bool {
	_, hasKind := req.Filter["compile_kwd"]
	roles, _ := req.Filter["knowledge_graph_kwd"].([]string)
	return len(roles) == 2 && !hasKind && slices.Contains(req.SelectFields, "source_doc_ids")
}

// recordingEngine is the router; it keeps every row the writer inserts.
type recordingEngine struct {
	engine.DocEngine
	inserted []map[string]interface{}
}

func (e *recordingEngine) InsertChunks(ctx context.Context, chunks []map[string]interface{}, baseName, datasetID, language string) ([]string, error) {
	e.inserted = append(e.inserted, chunks...)
	return e.DocEngine.InsertChunks(ctx, chunks, baseName, datasetID, language)
}

func (e *rc644Env) writerOn(eng engine.DocEngine) engineWriter {
	w := e.writer()
	w.eng = eng
	return w
}

func (e *rc644Env) writeStructure(w engineWriter, buckets ...StructureBucket) {
	e.t.Helper()
	if err := w.WriteMergedStructure(context.Background(), e.tenant, e.kb, buckets); err != nil {
		e.t.Fatalf("WriteMergedStructure: %v", err)
	}
}

func (e *rc644Env) bucketID(b StructureBucket) string {
	return datasetLevelStructureID(e.tenant, e.kb, structureTemplateIdentity(b.TemplateID, b.TemplateKind),
		b.Name, b.Type, b.CompileKwd, b.RelationType)
}

func (e *rc644Env) deleteBatch(c *Consumer, docID string) error {
	return c.processBatch(context.Background(), e.tenant, e.kb, "",
		[]BacklogEntry{{DocID: docID, EventType: string(EventTypeDeleted)}}, nil)
}

// --- G1: the structure write (O1, O2, O3) ---

// P1 (O1): a re-merged bucket unions the sources of the stored row.
func TestRC644P1RemergeUnionsStoredSources(t *testing.T) {
	env := rc644Setup(t, "rc644p1")
	env.writeStructure(env.writer(), entityBucket("Alpha", "timeline", "d1"))
	again := entityBucket("Alpha", "timeline", "d2")
	env.writeStructure(env.writer(), again)
	row := env.entities()[env.bucketID(again)]
	if got := sortedStrings(row["source_doc_ids"]); !slices.Equal(got, []string{"d1", "d2"}) {
		t.Fatalf("source_doc_ids after the re-merge = %v, want [d1 d2]", got)
	}
}

// P2 (O2): entity, relation and the vector-less marker in one write all read
// back, with the entity's name_kwd and the relation's endpoints.
func TestRC644P2MixedBatchReadsBack(t *testing.T) {
	env := rc644Setup(t, "rc644p2")
	alpha := entityBucket("Alpha", "graph", "d1")
	rel := StructureBucket{Name: "Alpha", Description: "alpha feeds beta", FromEntity: "Alpha", ToEntity: "Beta",
		RelationType: "feeds", CompileKwd: "graph", TemplateKind: "graph", TemplateID: "tpl-graph",
		SourceDocIDs: []string{"d1"}, Vector: rc644Vector(2)}
	env.writeStructure(env.writer(), alpha, rel)
	rows := env.entities()
	ent, relRow := rows[env.bucketID(alpha)], rows[env.bucketID(rel)]
	markers := env.markers()
	if structureString(ent["name_kwd"]) != "alpha" || structureString(ent["type_kwd"]) != "entity" ||
		structureString(relRow["from_entity_kwd"]) != "Alpha" || structureString(relRow["to_entity_kwd"]) != "Beta" ||
		len(markers) != 1 {
		t.Fatalf("read back entity %v, relation %v, markers %v; want alpha/entity, Alpha->Beta and one marker", ent, relRow, markers)
	}
}

// P3 (O3): a bucket re-keyed under a new id leaves no stale row behind.
func TestRC644P3RekeyedBucketDropsStaleID(t *testing.T) {
	env := rc644Setup(t, "rc644p3")
	first := StructureBucket{Name: "Alpha", Type: "old", Description: "alpha feeds beta", FromEntity: "Alpha", ToEntity: "Beta",
		RelationType: "feeds", CompileKwd: "graph", TemplateKind: "graph", TemplateID: "tpl-graph",
		SourceDocIDs: []string{"d1"}, Vector: rc644Vector(2)}
	env.writeStructure(env.writer(), first)
	second := first
	second.Type = "new"
	if env.bucketID(first) == env.bucketID(second) {
		t.Fatal("fixture: the two writes share an id; no re-key")
	}
	env.writeStructure(env.writer(), second)
	rows := env.entities()
	if _, stale := rows[env.bucketID(first)]; stale || rows[env.bucketID(second)] == nil {
		t.Fatalf("rows after the re-key = %v; want only %s", rows, env.bucketID(second))
	}
}

// --- the strip (S1+S2, S3) ---

// P5 (S1+S2): a row that keeps a source loses only the deleted one.
func TestRC644P5StripUpdatesSources(t *testing.T) {
	env := rc644Setup(t, "rc644p5")
	b := entityBucket("Alpha", "timeline", "d1", "d2")
	env.writeStructure(env.writer(), b)
	if err := env.writer().StripMergedSources(context.Background(), env.tenant, env.kb, []string{"d1"}); err != nil {
		t.Fatalf("StripMergedSources: %v", err)
	}
	if got := sortedStrings(env.entities()[env.bucketID(b)]["source_doc_ids"]); !slices.Equal(got, []string{"d2"}) {
		t.Fatalf("source_doc_ids after the strip = %v, want [d2]", got)
	}
}

// P6 (S3): a row whose only source is deleted is gone.
func TestRC644P6StripDeletesEmptiedRow(t *testing.T) {
	env := rc644Setup(t, "rc644p6")
	b := entityBucket("Alpha", "timeline", "d1")
	env.writeStructure(env.writer(), b)
	if err := env.writer().StripMergedSources(context.Background(), env.tenant, env.kb, []string{"d1"}); err != nil {
		t.Fatalf("StripMergedSources: %v", err)
	}
	if row, ok := env.entities()[env.bucketID(b)]; ok {
		t.Fatalf("row after the strip = %v, want gone", row)
	}
}

// --- G2: the ghost cleanup (O4+O5) and the marker (RC-648) ---

// P7 (O4+O5): the ghost cleanup removes a tracked ghost the strip did not
// remove and keeps a row without source tracking.
func TestRC644P7GhostCleanupKeepsUntrackedRow(t *testing.T) {
	env := rc644Setup(t, "rc644p7")
	ghost := entityBucket("Ghost", "timeline", "d1")
	untracked := entityBucket("Untracked", "timeline")
	env.writeStructure(env.writer(), ghost, untracked)
	if err := env.writer().DeleteStructureForDocs(context.Background(), env.tenant, env.kb, []string{"d1"}); err != nil {
		t.Fatalf("DeleteStructureForDocs: %v", err)
	}
	rows := env.entities()
	if _, ghostLeft := rows[env.bucketID(ghost)]; ghostLeft || rows[env.bucketID(untracked)] == nil {
		t.Fatalf("rows after the cleanup = %v; want the untracked row only", rows)
	}
}

// rc644LastEntity is P16's state: one timeline entity whose only source is d1,
// and the timeline marker.
func rc644LastEntity(t *testing.T, kb string) *rc644Env {
	env := rc644Setup(t, kb)
	env.writeStructure(env.writer(), entityBucket("Alpha", "timeline", "d1"))
	if got := env.markers(); len(got) != 1 {
		t.Fatalf("fixture markers = %v, want one", got)
	}
	return env
}

// P16 (RC-648, normal path): the strip removes the last entity of a kind; the
// batch then removes that kind's marker.
func TestRC644P16LastEntityStrippedDropsMarker(t *testing.T) {
	env := rc644LastEntity(t, "rc644p16")
	if err := env.deleteBatch(env.consumer(env.writer()), "d1"); err != nil {
		t.Fatalf("processBatch: %v", err)
	}
	if got := env.markers(); len(got) != 0 {
		t.Fatalf("markers after the delete = %v, want none", got)
	}
}

// P16b (RC-648, retry): the first run fails after the strip applied; the retry
// has nothing left to strip and still removes the marker.
func TestRC644P16bRetryAfterStripDropsMarker(t *testing.T) {
	env := rc644LastEntity(t, "rc644p16b")
	eng := &failOnceEngine{DocEngine: env.eng, match: isGhostScan}
	c := env.consumer(env.writerOn(eng))
	if err := env.deleteBatch(c, "d1"); err == nil || !eng.fired {
		t.Fatalf("first run = %v (injected %v), want the injected error", err, eng.fired)
	}
	if len(env.entities()) != 0 || len(env.markers()) != 1 {
		t.Fatalf("fixture: after the failed run entities %v, markers %v; want the strip applied, the marker kept", env.entities(), env.markers())
	}
	if err := env.deleteBatch(c, "d1"); err != nil {
		t.Fatalf("retry: %v", err)
	}
	if got := env.markers(); len(got) != 0 {
		t.Fatalf("markers after the retry = %v, want none", got)
	}
}

// P16c (RC-648, keep): a kind that still has an entity keeps its marker.
func TestRC644P16cKindWithEntityKeepsMarker(t *testing.T) {
	env := rc644Setup(t, "rc644p16c")
	env.writeStructure(env.writer(), entityBucket("Alpha", "timeline", "d1"), entityBucket("Beta", "timeline", "d2"))
	if err := env.deleteBatch(env.consumer(env.writer()), "d1"); err != nil {
		t.Fatalf("processBatch: %v", err)
	}
	if got := env.markers(); len(got) != 1 {
		t.Fatalf("markers after the delete = %v, want the timeline marker kept", got)
	}
}

// P16d (RC-648, failed marker read): the marker scan fails once; the batch
// fails, and the retry removes the marker and records its removal.
func TestRC644P16dFailedMarkerScanFailsTheBatch(t *testing.T) {
	stub := installArtifactHistory(t, 3)
	previousHead := artifactHeadVersion
	artifactHeadVersion = func(context.Context, string) (int64, error) { return 3, nil }
	t.Cleanup(func() { artifactHeadVersion = previousHead })
	env := rc644LastEntity(t, "rc644p16d")
	markerIDs := slices.Sorted(func(yield func(string) bool) {
		for id := range env.markers() {
			if !yield(id) {
				return
			}
		}
	})
	eng := &failOnceEngine{DocEngine: env.eng, match: isMarkerScan}
	c := env.consumer(env.writerOn(eng))
	firstErr := env.deleteBatch(c, "d1")
	retryErr := env.deleteBatch(c, "d1")
	if firstErr == nil || !eng.fired || retryErr != nil || len(env.markers()) != 0 || !slices.Contains(stub.removals[3], markerIDs[0]) {
		t.Fatalf("first run %v (injected %v), retry %v, markers left %v, removals %v; want the batch failed, then the marker gone and recorded (%v)",
			firstErr, eng.fired, retryErr, env.markers(), stub.removals[3], markerIDs)
	}
}

// --- compile_kwd per kind (P17) ---

// loadRecordingEngine is the router; it keeps the ids each existing-row load
// of WriteMergedStructure (mergeExistingStructureBuckets) returned.
type loadRecordingEngine struct {
	engine.DocEngine
	loads [][]string
}

func (e *loadRecordingEngine) Search(ctx context.Context, req *types.SearchRequest) (*types.SearchResult, error) {
	res, err := e.DocEngine.Search(ctx, req)
	if err == nil && slices.Contains(req.SelectFields, "compilation_template_kind_kwd") && slices.Contains(req.SelectFields, "content_with_weight") {
		var ids []string
		for _, c := range res.Chunks {
			ids = append(ids, structureString(c["id"]))
		}
		sort.Strings(ids)
		e.loads = append(e.loads, ids)
	}
	return res, err
}

// P17: each kind's existing-row load finds its own rows and only those, and a
// row stamped with a raw alias compile_kwd ("mindmap", an alias
// compilationKindFilter expands for mind_map) is found by its kind's load. The
// second pass writes one kind per call, so each load is one kind's.
func TestRC644P17ExistingLoadPerKindWithAlias(t *testing.T) {
	env := rc644Setup(t, "rc644p17")
	kinds := []string{"graph", "mind_map", "timeline", "session_graph"}
	var first []StructureBucket
	for _, k := range kinds {
		first = append(first, entityBucket("Hub", k, "d-"+k))
	}
	env.writeStructure(env.writer(), first...)
	// The alias row cannot come from the writer, which stamps the canonical kind.
	payload := `{"name":"Hub","type":"concept","description":"Hub description"}`
	if _, err := env.eng.InsertChunks(context.Background(), []map[string]interface{}{{
		"id": "rc644_alias_row", "doc_id": env.kb, "kb_id": env.kb, "available_int": 1,
		"compile_kwd": "mindmap", "scope_kwd": "dataset", "type_kwd": "entity", "name_kwd": "hub",
		"entity_type_kwd": "concept", "compilation_template_ids": []string{"tpl-mind_map"},
		"content_with_weight": payload, "source_doc_ids": []string{"d-alias"},
	}}, env.base, env.kb, ""); err != nil {
		t.Fatalf("seed alias row: %v", err)
	}
	for i, k := range kinds {
		b := entityBucket("Hub", k, "dn-"+k)
		rec := &loadRecordingEngine{DocEngine: env.eng}
		env.writeStructure(env.writerOn(rec), b)
		wantLoad := []string{env.bucketID(first[i])}
		if k == "mind_map" {
			wantLoad = append(wantLoad, "rc644_alias_row")
		}
		sort.Strings(wantLoad)
		if len(rec.loads) != 1 || !slices.Equal(rec.loads[0], wantLoad) {
			t.Errorf("kind %s: existing-row loads = %v, want one load of %v", k, rec.loads, wantLoad)
		}
	}
}

// --- the producer rule behind fields_cover_rows (P11e, writer half) ---

// P11e: every structure row the writer emits (entity, relation, marker) carries
// no lexical field outside content_ltks/content_sm_ltks, the claim the
// structure keyword fallback makes with fields_cover_rows.
func TestRC644P11eStructureRowsCarryOnlyContentLexicalFields(t *testing.T) {
	env := rc644Setup(t, "rc644p11e")
	rec := &recordingEngine{DocEngine: env.eng}
	rel := StructureBucket{Name: "Alpha", Description: "alpha feeds beta", FromEntity: "Alpha", ToEntity: "Beta",
		RelationType: "feeds", CompileKwd: "graph", TemplateKind: "graph", TemplateID: "tpl-graph",
		SourceDocIDs: []string{"d1"}, Vector: rc644Vector(2)}
	env.writeStructure(env.writerOn(rec), entityBucket("Alpha", "graph", "d1"), rel)
	roles := map[string]bool{}
	var offending []string
	for _, row := range rec.inserted {
		roles[structureString(row["type_kwd"])] = true
		for _, field := range []string{"title_tks", "title_sm_tks", "important_kwd", "important_tks", "question_tks"} {
			if _, ok := row[field]; ok {
				offending = append(offending, structureString(row["type_kwd"])+"."+field)
			}
		}
	}
	if len(offending) > 0 || !roles["entity"] || !roles["relation"] || !roles["kg_build_meta"] {
		t.Fatalf("rows %v carry %v; want entity, relation and marker rows with no lexical field outside content_ltks/content_sm_ltks",
			roles, offending)
	}
}
