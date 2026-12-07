package labdata

import (
	"os"
	"path/filepath"
	"reflect"
	"sort"
	"strconv"
	"strings"
	"testing"
	"time"

	"ragflow/internal/engine/qdrant"
	"ragflow/internal/entity"
)

// P-RC267 U10: the lab-data export names each dataset's vision collection
// from its knowledgebase.vision_generation, and the import carries the column
// and refuses a manifest whose vision collections are not the datasets' own.

// A second production dataset for the two-generation cells.
const (
	fixtureKB2  = "229fa2d4b2a511f181271de208d4ec14"
	fixtureDoc2 = "691a391cb32c11f181271de208d4ec14"
)

// fixtureVisionSettings are the vision settings the fixture parser_config and
// the fixture vision collection info yield.
func fixtureVisionSettings() map[string]string {
	return map[string]string{"vision_quantization": "none", "vision_sparse_mode": "sentence_transformers",
		"vision_sparse_model_id": "naver/splade-v3-distilbert", "vision_retrieval_id": "jinaai/jina-embeddings-v4@default@HuggingFace"}
}

func knowledgebaseRowAt(generation string) Row {
	kb := fixtureKnowledgebaseRow()
	kb["vision_generation"] = strPtr(generation)
	return kb
}

// setCollectionInfo gives a fake collection the params of a testdata info
// file.
func setCollectionInfo(t *testing.T, q *fakeQdrant, collection, src string) {
	t.Helper()
	var info map[string]any
	if err := readJSON(src, &info); err != nil {
		t.Fatal(err)
	}
	q.collections[collection].params = collectionParams(info)
}

// exportOnFakes runs the whole export of the fixture dataset at the given
// vision generation against production on fakes (SQLite, a fake Qdrant
// holding the stores only under that generation's names, a fake object
// store) and returns the finished export and the production Qdrant.
func exportOnFakes(t *testing.T, generation int64) (*Exporter, exportFixture, *fakeQdrant) {
	t.Helper()
	kb := knowledgebaseRowAt(strconv.FormatInt(generation, 10))
	prod, _ := prodSQLite(t, map[string][]Row{
		"knowledgebase": {kb}, "document": {fixtureDocumentRow()}, "file": fixtureFileRows(), "file2document": {fixtureFile2DocumentRow()},
		"tenant": {fixtureTenantRow()}, "user": {fixtureUserRow()}, "user_tenant": {fixtureUserTenantRow()},
		"tenant_model_provider": {fixtureProviderRow()}, "tenant_model_instance": {fixtureInstanceRow()},
		"tenant_model": {fixtureTenantModelRow()}, "system_settings": {fixtureSystemSettingRow()},
	})
	q, server := newFakeQdrant(t)
	points := fixtureStorePoints(t)
	sel := Selection{TenantID: fixtureTenant, Datasets: []Dataset{{ID: fixtureKB, DocIDs: []string{fixtureDoc}, VisualGraph: true}}}
	for _, store := range mustStores(t, sel, generationsAt(sel, generation)) {
		q.addPoints(t, store.Collection, points[store.Name]...)
	}
	setCollectionInfo(t, q, mustVisionCollection(t, fixtureTenant, fixtureKB, generation), "../testdata/vision_collection_info.json")
	setCollectionInfo(t, q, textCollection(fixtureTenant), "../testdata/text_collection_info.json")
	q.collections[docMetaCollection(fixtureTenant)].params = map[string]any{"vectors": map[string]any{"dense": map[string]any{"size": 1, "distance": "Cosine"}},
		"shard_number": 1, "replication_factor": 1, "write_consistency_factor": 1, "on_disk_payload": true}
	objects := newFakeObjects()
	doc := fixtureDocumentRow()
	for key, data := range map[string]string{"img1": "png-bytes", "img1.caption.v1": "caption-png", doc.Val("location"): "epub-bytes", doc.Val("thumbnail"): "thumb"} {
		_ = objects.Put(t.Context(), fixtureKB, key, []byte(data))
	}
	e := newExporter(ExportConfig{Dir: fastTempDir(t), TenantID: fixtureTenant, DatasetNames: []string{"Psychology"}, VisualGraphDatasets: []string{"Psychology"},
		Pause: time.Millisecond, ObjectWorkers: 4, QdrantImage: fixtureQdrantImage})
	if err := e.openLedgers(); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(e.closeLedgers)
	prod.ledger = e.ledgers["mysql"]
	e.mysql, e.qdrant, e.objects = prod, NewProdQdrant(server.URL, e.ledgers["qdrant"]), objects
	if err := e.run(t.Context()); err != nil {
		t.Fatalf("export at generation %d: %v", generation, err)
	}
	sum, err := e.finish()
	if err != nil {
		t.Fatal(err)
	}
	return e, exportFixture{dir: e.cfg.Dir, sum: sum}, q
}

// TestExportImportCarryTheVisionGeneration (U10 pins U1, U2, U8): the export
// of a dataset at generation 0 or 3 names that generation's collection in its
// stores, counts, collection info and vision-settings lookup; the import of
// it writes knowledgebase.vision_generation, the profile's vision settings and
// the collection under the same name.
func TestExportImportCarryTheVisionGeneration(t *testing.T) {
	for _, generation := range []int64{0, 3} {
		t.Run("g"+strconv.FormatInt(generation, 10), func(t *testing.T) {
			e, export, prodQdrant := exportOnFakes(t, generation)
			vision := mustVisionCollection(t, fixtureTenant, fixtureKB, generation)
			if generation == 3 && vision != "ragflow_"+fixtureTenant+"_"+fixtureKB+"_g3_vision" {
				t.Fatalf("g3 name %s", vision)
			}
			// Export: the vision store, its count, the collection info and the
			// vision settings all come from the generation's collection.
			var stores []string
			for _, s := range e.manifest.Stores {
				if s.Store.Name == "vision" {
					stores = append(stores, s.Store.Collection)
				}
			}
			if len(stores) != 1 || stores[0] != vision {
				t.Fatalf("vision stores %v, want [%s]", stores, vision)
			}
			for _, snapshot := range []Snapshot{e.manifest.Before, e.manifest.After} {
				if n, ok := snapshot.Counts["vision/"+fixtureKB]; !ok || n != 1 {
					t.Fatalf("vision count %v", snapshot.Counts)
				}
			}
			var visionKeys []string
			for name := range e.manifest.Collections {
				if qdrant.IsVisionCollection(name) {
					visionKeys = append(visionKeys, name)
				}
			}
			if len(visionKeys) != 1 || visionKeys[0] != vision {
				t.Fatalf("manifest vision collections %v, want [%s]", visionKeys, vision)
			}
			if got := e.manifest.VisionSettings[fixtureKB]; !reflect.DeepEqual(got, fixtureVisionSettings()) {
				t.Fatalf("vision settings %v", got)
			}
			for _, request := range prodQdrant.requests {
				if strings.Contains(request, "_vision") && !strings.Contains(request, "/collections/"+vision) {
					t.Fatalf("the export asked production Qdrant %s, the dataset is at generation %d", request, generation)
				}
			}
			// Import: the lab row, the profile and the collection carry it.
			lab := newLabFixtureOf(t, export)
			if err := lab.run(t, ModeImport); err != nil {
				t.Fatalf("import: %v", err)
			}
			var kb entity.Knowledgebase
			if err := lab.db.First(&kb, "id = ?", fixtureKB).Error; err != nil || kb.VisionGeneration != int32(generation) {
				t.Fatalf("lab knowledgebase vision_generation %d (%v), want %d", kb.VisionGeneration, err, generation)
			}
			var profile entity.ForkDatasetProfile
			if err := lab.db.First(&profile, "kb_id = ?", fixtureKB).Error; err != nil {
				t.Fatal(err)
			}
			for key, want := range fixtureVisionSettings() {
				if profile.VisionSettings[key] != want {
					t.Fatalf("profile vision_settings %v", profile.VisionSettings)
				}
			}
			var labVision []string
			for name, c := range lab.qdrant.collections {
				if qdrant.IsVisionCollection(name) {
					labVision = append(labVision, name)
					if len(c.points) != 1 {
						t.Fatalf("lab %s holds %d points", name, len(c.points))
					}
				}
			}
			if len(labVision) != 1 || labVision[0] != vision {
				t.Fatalf("lab vision collections %v, want [%s]", labVision, vision)
			}
		})
	}
}

// visionGenerationCases are the knowledgebase.vision_generation shapes: the
// refused ones name the error, the accepted ones the generation. 1<<32 wraps
// to 0 if narrowed to int32 before the range check.
var visionGenerationCases = []struct {
	name   string
	change func(Row)
	want   int64
	err    string
}{
	{"missing", func(r Row) { delete(r, "vision_generation") }, 0, "column vision_generation missing"},
	{"NULL", func(r Row) { r["vision_generation"] = nil }, 0, "column vision_generation is NULL"},
	{"empty", func(r Row) { r["vision_generation"] = strPtr("") }, 0, `column vision_generation "" is not an integer`},
	{"not a number", func(r Row) { r["vision_generation"] = strPtr("abc") }, 0, `column vision_generation "abc" is not an integer`},
	{"-1", func(r Row) { r["vision_generation"] = strPtr("-1") }, 0, "column vision_generation -1 outside 0..2147483647"},
	{"MaxInt32+1", func(r Row) { r["vision_generation"] = strPtr("2147483648") }, 0, "column vision_generation 2147483648 outside 0..2147483647"},
	{"1<<32", func(r Row) { r["vision_generation"] = strPtr("4294967296") }, 0, "column vision_generation 4294967296 outside 0..2147483647"},
	{"0", func(r Row) { r["vision_generation"] = strPtr("0") }, 0, ""},
	{"3", func(r Row) { r["vision_generation"] = strPtr("3") }, 3, ""},
	{"MaxInt32", func(r Row) { r["vision_generation"] = strPtr("2147483647") }, qdrant.MaxVisionGeneration, ""},
}

// TestMapKnowledgebaseReadsTheVisionGeneration (U10 pins U5, U6, U10 import
// half; E5): the import copies vision_generation into the lab row and refuses
// every shape that is not a generation; the column map text names it.
func TestMapKnowledgebaseReadsTheVisionGeneration(t *testing.T) {
	for _, c := range visionGenerationCases {
		r := fixtureKnowledgebaseRow()
		c.change(r)
		kb, err := mapKnowledgebase(r, KBCounts{}, nil)
		if c.err != "" {
			if err == nil || !strings.Contains(err.Error(), "knowledgebase: "+c.err) {
				t.Errorf("%s: mapped %+v, err %v; want %q", c.name, kb, err, c.err)
			}
			continue
		}
		if err != nil || int64(kb.VisionGeneration) != c.want {
			t.Errorf("%s: vision_generation %v, err %v; want %d", c.name, kb, err, c.want)
		}
	}
	if text := ColumnMaps["knowledgebase"]; !strings.Contains(text, "vision_generation copied") {
		t.Fatalf("the knowledgebase column map does not name vision_generation: %q", text)
	}
}

// TestSnapshotReadsTheVisionGenerationStrictly (U10 pins U3, U10 export
// half): the export's snapshot names the vision collection from the row's
// generation and refuses a row whose generation is missing or not one.
func TestSnapshotReadsTheVisionGenerationStrictly(t *testing.T) {
	for _, c := range visionGenerationCases {
		kb := fixtureKnowledgebaseRow()
		c.change(kb)
		// Production Qdrant holds the stores under the accepted generation's
		// names (generation 0 for a refused row, so a refusal is the parse).
		f := newSnapshotFixtureAt(t, kb, false, c.want)
		s, err := f.e.snapshot(t.Context())
		if c.err != "" {
			if err == nil || !strings.Contains(err.Error(), "dataset "+fixtureKB+": "+c.err) {
				t.Errorf("%s: snapshot %+v, err %v; want %q", c.name, s, err, c.err)
			}
			continue
		}
		if err != nil || s.Counts["vision/"+fixtureKB] != 1 {
			t.Errorf("%s: snapshot %+v, err %v", c.name, s, err)
		}
	}
}

// TestSnapshotRefusesAVisionGenerationBump (U10 pin U4): production bumps the
// dataset's generation between the before and after snapshots (the new
// collection exists, so the after snapshot counts it): the after snapshot
// names the new collection from its own read, and the comparison refuses.
func TestSnapshotRefusesAVisionGenerationBump(t *testing.T) {
	f := newSnapshotFixture(t, knowledgebaseRowAt("3"), false)
	before, err := f.e.snapshot(t.Context())
	if err != nil {
		t.Fatal(err)
	}
	if err := checkCachedRows(f.e.tables, before); err != nil {
		t.Fatal(err)
	}
	g4 := mustVisionCollection(t, fixtureTenant, fixtureKB, 4)
	f.qdrant.addPoints(t, g4, fixtureStorePoints(t)["vision"]...)
	f.exec(`UPDATE knowledgebase SET vision_generation = '4'`)
	requests := len(f.qdrant.requests)
	after, err := f.e.snapshot(t.Context())
	if err != nil {
		t.Fatalf("after: %v", err)
	}
	counted := false
	for _, request := range f.qdrant.requests[requests:] {
		counted = counted || request == "POST /collections/"+g4+"/points/count"
	}
	if !counted {
		t.Fatalf("the after snapshot did not count %s: %v", g4, f.qdrant.requests[requests:])
	}
	if err := compareSnapshots(before, after); err == nil || !strings.Contains(err.Error(), "columns changed: vision_generation") {
		t.Fatalf("a vision generation bump passed: %v", err)
	}
}

// TestExportKeepsEachDatasetsGeneration (U10 pin U11, export half): two
// datasets at generations 0 and 3; the snapshot counts and the stores, the
// collection infos and the vision settings use each dataset's own generation.
// The g3 dataset is binary-quantized and its collection carries the
// quantization, so a settings lookup in the other dataset's collection
// refuses.
func TestExportKeepsEachDatasetsGeneration(t *testing.T) {
	kb2 := knowledgebaseRowAt("3")
	kb2["id"], kb2["name"] = strPtr(fixtureKB2), strPtr("Music")
	kb2["parser_config"] = strPtr(strings.Replace(*kb2["parser_config"], `"vision_quantization":"none"`, `"vision_quantization":"binary"`, 1))
	doc2 := fixtureDocumentRow()
	doc2["id"], doc2["kb_id"], doc2["location"] = strPtr(fixtureDoc2), strPtr(fixtureKB2), strPtr("music.pdf")
	prod, _ := prodSQLite(t, map[string][]Row{"knowledgebase": {fixtureKnowledgebaseRow(), kb2}, "document": {fixtureDocumentRow(), doc2}})
	q, server := newFakeQdrant(t)
	points := fixtureStorePoints(t)
	sel := Selection{TenantID: fixtureTenant, Datasets: []Dataset{{ID: fixtureKB, DocIDs: []string{fixtureDoc}}}}
	for _, store := range mustStores(t, sel, generationsAt(sel, 0)) {
		q.addPoints(t, store.Collection, points[store.Name]...)
	}
	g0, g3 := mustVisionCollection(t, fixtureTenant, fixtureKB, 0), mustVisionCollection(t, fixtureTenant, fixtureKB2, 3)
	q.addPoints(t, g3, fixturePoint(t, `{"id":"3f442c7e-27e2-5f6c-b123-b6821a20b887","payload":{"kb_id":"`+fixtureKB2+`","doc_id":"`+fixtureDoc2+
		`","img_id":"`+fixtureKB2+`-img2"},"vector":{"vision_dense":[[0.5,0.25]],"vision_late":[[1,0]],"sparse":{"indices":[1],"values":[0.5]}}}`))
	for _, name := range []string{g0, g3} {
		setCollectionInfo(t, q, name, "../testdata/vision_collection_info.json")
	}
	vectors := q.collections[g3].params["vectors"].(map[string]any)
	for _, name := range []string{"vision_dense", "vision_late"} {
		vectors[name].(map[string]any)["quantization_config"] = map[string]any{"binary": map[string]any{"always_ram": true}}
	}
	dir := fastTempDir(t)
	if err := os.MkdirAll(filepath.Join(dir, "qdrant"), 0o755); err != nil {
		t.Fatal(err)
	}
	qledger, err := OpenLedger(filepath.Join(dir, "qdrant.jsonl"))
	if err != nil {
		t.Fatal(err)
	}
	defer qledger.Close()
	e := newExporter(ExportConfig{Dir: dir, TenantID: fixtureTenant, DatasetNames: []string{"Psychology", "Music"}, Pause: time.Millisecond})
	e.mysql, e.qdrant = prod, NewProdQdrant(server.URL, qledger)
	if err := e.selectScope(t.Context()); err != nil {
		t.Fatal(err)
	}
	before, err := e.snapshot(t.Context())
	if err != nil {
		t.Fatalf("snapshot: %v", err)
	}
	if before.Counts["vision/"+fixtureKB] != 1 || before.Counts["vision/"+fixtureKB2] != 1 {
		t.Fatalf("vision counts %v", before.Counts)
	}
	if err := e.exportStores(t.Context()); err != nil {
		t.Fatalf("export stores: %v", err)
	}
	visionStores := map[string]string{}
	for _, s := range e.manifest.Stores {
		if s.Store.Name == "vision" {
			visionStores[s.Store.DatasetID] = s.Store.Collection
		}
	}
	if want := map[string]string{fixtureKB: g0, fixtureKB2: g3}; !reflect.DeepEqual(visionStores, want) {
		t.Fatalf("vision stores %v, want %v", visionStores, want)
	}
	var visionKeys []string
	for name := range e.manifest.Collections {
		if qdrant.IsVisionCollection(name) {
			visionKeys = append(visionKeys, name)
		}
	}
	if want := sortedKeys(map[string]bool{g0: true, g3: true}); !reflect.DeepEqual(sortedStrings(visionKeys), want) {
		t.Fatalf("manifest vision collections %v, want %v", visionKeys, want)
	}
	binary := fixtureVisionSettings()
	binary["vision_quantization"] = "binary"
	for id, want := range map[string]map[string]string{fixtureKB: fixtureVisionSettings(), fixtureKB2: binary} {
		if got := e.manifest.VisionSettings[id]; !reflect.DeepEqual(got, want) {
			t.Fatalf("dataset %s vision settings %v, want %v", id, got, want)
		}
	}
}

func sortedStrings(in []string) []string {
	out := append([]string(nil), in...)
	sort.Strings(out)
	return out
}

// TestCheckVisionCollectionsKeepsEachDatasetsGeneration (U10 pin U11, import
// half): two datasets at generations 0 and 3, each with its own store and
// collection, pass the import's vision check; the dataset later in check
// order (fixtureKB2 sorts after fixtureKB) is refused when its store names
// another generation (a) or its row another tenant (e).
func TestCheckVisionCollectionsKeepsEachDatasetsGeneration(t *testing.T) {
	const otherTenant = "28ae692a25c011f0b40b0242ac140007"
	g0, g3 := mustVisionCollection(t, fixtureTenant, fixtureKB, 0), mustVisionCollection(t, fixtureTenant, fixtureKB2, 3)
	kb2g0 := mustVisionCollection(t, fixtureTenant, fixtureKB2, 0)
	check := func(kb2Store, kb2Tenant string) error {
		im := &Importer{manifest: Manifest{
			Stores: []StoreResult{
				{Store: Store{Name: "text", Collection: textCollection(fixtureTenant), DatasetID: fixtureKB}},
				{Store: Store{Name: "vision", Collection: g0, DatasetID: fixtureKB}},
				{Store: Store{Name: "vision", Collection: kb2Store, DatasetID: fixtureKB2}},
			},
			Collections: map[string]string{textCollection(fixtureTenant): "t", g0: "a", g3: "b"},
		}}
		kbs := map[string]*entity.Knowledgebase{
			fixtureKB:  {ID: fixtureKB, TenantID: fixtureTenant, VisionGeneration: 0},
			fixtureKB2: {ID: fixtureKB2, TenantID: kb2Tenant, VisionGeneration: 3},
		}
		return im.checkVisionCollections(fixtureTenant, kbs)
	}
	if fixtureKB2 <= fixtureKB {
		t.Fatal("fixtureKB2 must sort after fixtureKB")
	}
	if err := check(g3, fixtureTenant); err != nil {
		t.Fatalf("each dataset at its own generation refused: %v", err)
	}
	want := "import: manifest vision collection " + kb2g0 + " does not match dataset " + fixtureKB2 + " generation 3"
	if err := check(kb2g0, fixtureTenant); err == nil || err.Error() != want {
		t.Fatalf("the second dataset's store at another generation: %v; want %q", err, want)
	}
	want = "import: dataset " + fixtureKB2 + " has tenant_id " + otherTenant + ", the export's tenant is " + fixtureTenant
	if err := check(g3, otherTenant); err == nil || err.Error() != want {
		t.Fatalf("the second dataset of another tenant: %v; want %q", err, want)
	}
}

// assertUntouched asserts that a refused import wrote nothing: no journal, no
// collection, no object and no SQL row.
func (l *labFixture) assertUntouched(t *testing.T) {
	t.Helper()
	if _, err := os.Stat(filepath.Join(l.state, journalName)); !os.IsNotExist(err) {
		t.Fatalf("the refused import left a journal: %v", err)
	}
	if len(l.qdrant.collections) != 0 || l.qdrant.upserts != 0 || l.objects.count() != 0 {
		t.Fatalf("the refused import wrote %d collections, %d upserts, %d objects", len(l.qdrant.collections), l.qdrant.upserts, l.objects.count())
	}
	for _, model := range []any{&entity.User{}, &entity.Tenant{}, &entity.UserTenant{}, &entity.TenantModelProvider{}, &entity.TenantModelInstance{},
		&entity.TenantModel{}, &entity.Knowledgebase{}, &entity.ForkDatasetProfile{}, &entity.ForkDocumentConfig{}, &entity.ForkObjectInventory{},
		&entity.Document{}, &entity.File{}, &entity.File2Document{}, &entity.SystemSettings{}, &entity.IngestionTask{}, &entity.IngestionTaskLog{},
		&entity.PipelineOperationLog{}} {
		var n int64
		if err := l.db.Model(model).Count(&n).Error; err != nil || n != 0 {
			t.Fatalf("the refused import wrote %d %T rows (%v)", n, model, err)
		}
	}
}

// TestImportRefusesVisionCollectionsNotTheDatasets (U10 pins U7, U7b, U7c,
// U12): a manifest whose vision stores or collections are not the imported
// datasets' own is refused before any write. Each case breaks one condition;
// the controls import.
func TestImportRefusesVisionCollectionsNotTheDatasets(t *testing.T) {
	const otherTenant = "28ae692a25c011f0b40b0242ac140007"
	g0, g3 := mustVisionCollection(t, fixtureTenant, fixtureKB, 0), mustVisionCollection(t, fixtureTenant, fixtureKB, 3)
	atG3 := func(tables map[string][]Row) { tables["knowledgebase"][0]["vision_generation"] = strPtr("3") }
	visionStore := func(m *Manifest) int {
		for i, s := range m.Stores {
			if s.Store.Name == "vision" {
				return i
			}
		}
		t.Fatal("no vision store")
		return -1
	}
	for _, c := range []struct {
		name   string
		edit   func(map[string][]Row)
		mutate func(*Manifest)
		want   string
	}{
		{"control g0", nil, nil, ""},
		{"control g3", atG3, nil, ""},
		// U7: Collections holds the g3 name, so only the store check refuses.
		{"U7 store named g0, row at g3", atG3, func(m *Manifest) { m.Stores[visionStore(m)].Store.Collection = g0 },
			"manifest vision collection " + g0 + " does not match dataset " + fixtureKB + " generation 3"},
		{"U7b a vision collection of no dataset", nil, func(m *Manifest) {
			m.Collections[mustVisionCollection(t, fixtureTenant, fixtureKB2, 0)] = "qdrant/other.info.json"
		}, "manifest collection " + mustVisionCollection(t, fixtureTenant, fixtureKB2, 0) + " is no selected dataset's vision collection"},
		{"U7c no vision store", nil, func(m *Manifest) {
			i := visionStore(m)
			m.Stores = append(m.Stores[:i], m.Stores[i+1:]...)
		}, "dataset " + fixtureKB + " has 0 vision stores in the manifest, expected 1"},
		{"U12c the vision collection not in Collections", atG3, func(m *Manifest) { delete(m.Collections, g3) },
			"dataset " + fixtureKB + " vision collection " + g3 + " is not in the manifest's collections"},
		{"U12d a vision store of an unselected dataset", nil, func(m *Manifest) {
			extra := m.Stores[visionStore(m)]
			extra.Store.DatasetID = fixtureKB2
			m.Stores = append(m.Stores, extra)
		}, "manifest vision store " + g0 + " names dataset " + fixtureKB2 + ", which is not imported"},
		{"U12 two vision stores of the dataset", nil, func(m *Manifest) { m.Stores = append(m.Stores, m.Stores[visionStore(m)]) },
			"dataset " + fixtureKB + " has 2 vision stores in the manifest, expected 1"},
		{"U12e a dataset of another tenant", func(tables map[string][]Row) { tables["knowledgebase"][0]["tenant_id"] = strPtr(otherTenant) }, nil,
			"dataset " + fixtureKB + " has tenant_id " + otherTenant + ", the export's tenant is " + fixtureTenant},
	} {
		t.Run(c.name, func(t *testing.T) {
			lab := newLabFixtureOf(t, buildExportTables(t, nil, c.mutate, c.edit))
			err := lab.run(t, ModeImport)
			if c.want == "" {
				if err != nil {
					t.Fatalf("control import: %v", err)
				}
				return
			}
			if err == nil || !strings.Contains(err.Error(), c.want) {
				t.Fatalf("import: %v; want %q", err, c.want)
			}
			lab.assertUntouched(t)
		})
	}
}
