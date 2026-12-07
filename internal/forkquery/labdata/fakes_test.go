package labdata

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"sync"
	"testing"

	"gorm.io/gorm"
)

// fakeQdrant is an in-memory Qdrant REST server: collections, payload
// indexes, upsert, count and scroll with the filter forms the package sends.
type fakeQdrant struct {
	mu          sync.Mutex
	collections map[string]*fakeCollection
	requests    []string
	// scrolls holds every scroll request body.
	scrolls []map[string]any
	// failUpsertAt fails the n-th upsert request (1-based) once.
	failUpsertAt int
	upserts      int
	// corrupt, when set, changes each stored point (a lossy server).
	corrupt func(p *Point)
}

type fakeCollection struct {
	params map[string]any
	schema map[string]any
	points map[string]Point
}

func newFakeQdrant(t *testing.T) (*fakeQdrant, *httptest.Server) {
	f := &fakeQdrant{collections: map[string]*fakeCollection{}}
	server := httptest.NewServer(http.HandlerFunc(f.serve))
	t.Cleanup(server.Close)
	return f, server
}

func (f *fakeQdrant) addPoints(t *testing.T, collection string, points ...Point) {
	t.Helper()
	f.mu.Lock()
	defer f.mu.Unlock()
	c := f.collections[collection]
	if c == nil {
		c = &fakeCollection{params: map[string]any{}, schema: map[string]any{}, points: map[string]Point{}}
		f.collections[collection] = c
	}
	for _, p := range points {
		c.points[p.ID] = p
	}
}

func reply(w http.ResponseWriter, status int, result any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	data, _ := json.Marshal(map[string]any{"result": result, "status": "ok"})
	w.Write(data)
}

func (f *fakeQdrant) serve(w http.ResponseWriter, r *http.Request) {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.requests = append(f.requests, r.Method+" "+r.URL.Path)
	parts := strings.Split(strings.TrimPrefix(r.URL.Path, "/collections/"), "/")
	name := parts[0]
	var body map[string]any
	if data, _ := io.ReadAll(r.Body); len(data) > 0 {
		value, err := decodeNumbers(data)
		if err != nil {
			reply(w, http.StatusBadRequest, err.Error())
			return
		}
		body, _ = value.(map[string]any)
	}
	c := f.collections[name]
	route := r.Method + " " + strings.Join(parts[1:], "/")
	if c == nil && route != "PUT " {
		reply(w, http.StatusNotFound, nil)
		return
	}
	switch route {
	case "GET ":
		reply(w, http.StatusOK, map[string]any{"points_count": len(c.points), "config": map[string]any{"params": c.params}, "payload_schema": c.schema})
	case "PUT ":
		if c != nil {
			reply(w, http.StatusConflict, nil)
			return
		}
		params := map[string]any{}
		for _, key := range []string{"vectors", "sparse_vectors", "on_disk_payload", "shard_number", "replication_factor", "write_consistency_factor"} {
			if v, ok := body[key]; ok {
				params[key] = v
			}
		}
		f.collections[name] = &fakeCollection{params: params, schema: map[string]any{}, points: map[string]Point{}}
		reply(w, http.StatusOK, true)
	case "DELETE ":
		delete(f.collections, name)
		reply(w, http.StatusOK, true)
	case "PUT index":
		field, _ := body["field_name"].(string)
		switch schema := body["field_schema"].(type) {
		case string:
			c.schema[field] = map[string]any{"data_type": schema, "points": json.Number("0")}
		case map[string]any:
			c.schema[field] = map[string]any{"data_type": schema["type"], "params": schema, "points": json.Number("0")}
		}
		reply(w, http.StatusOK, true)
	case "PUT points":
		f.upserts++
		if f.upserts == f.failUpsertAt {
			reply(w, http.StatusInternalServerError, "injected failure")
			return
		}
		raw, _ := body["points"].([]any)
		for _, item := range raw {
			p, err := parsePoint(item)
			if err != nil {
				reply(w, http.StatusBadRequest, err.Error())
				return
			}
			if f.corrupt != nil {
				f.corrupt(&p)
			}
			c.points[p.ID] = p
		}
		reply(w, http.StatusOK, map[string]any{"status": "completed"})
	case "POST points/count":
		reply(w, http.StatusOK, map[string]any{"count": len(f.selected(c, body))})
	case "POST points/scroll":
		f.scrolls = append(f.scrolls, body)
		ids := f.selected(c, body)
		limit, _ := body["limit"].(json.Number).Int64()
		start := 0
		if offset, ok := body["offset"]; ok && offset != nil {
			start = sort.SearchStrings(ids, fmt.Sprint(offset))
		}
		end := min(start+int(limit), len(ids))
		points := make([]json.RawMessage, 0, end-start)
		for _, id := range ids[start:end] {
			points = append(points, c.points[id].upsertJSON())
		}
		var next any
		if end < len(ids) {
			next = ids[end]
		}
		reply(w, http.StatusOK, map[string]any{"points": points, "next_page_offset": next})
	default:
		reply(w, http.StatusBadRequest, "unsupported "+route)
	}
}

// selected answers the ids matching the request filter, sorted.
func (f *fakeQdrant) selected(c *fakeCollection, body map[string]any) []string {
	filter, _ := body["filter"].(map[string]any)
	var ids []string
	for id, p := range c.points {
		payload, _ := p.payloadMap()
		if matchesFilter(payload, filter) {
			ids = append(ids, id)
		}
	}
	sort.Strings(ids)
	return ids
}

func matchesFilter(payload map[string]any, filter map[string]any) bool {
	if filter == nil {
		return true
	}
	must, _ := filter["must"].([]any)
	for _, cond := range must {
		if !matchesCondition(payload, cond.(map[string]any)) {
			return false
		}
	}
	mustNot, _ := filter["must_not"].([]any)
	for _, cond := range mustNot {
		if matchesCondition(payload, cond.(map[string]any)) {
			return false
		}
	}
	return true
}

func matchesCondition(payload map[string]any, cond map[string]any) bool {
	if empty, ok := cond["is_empty"].(map[string]any); ok {
		value, present := payload[empty["key"].(string)]
		list, isList := value.([]any)
		return !present || value == nil || (isList && len(list) == 0)
	}
	values := []any{payload[cond["key"].(string)]}
	if list, ok := values[0].([]any); ok {
		values = list
	}
	match := cond["match"].(map[string]any)
	wanted := []any{match["value"]}
	if anyOf, ok := match["any"].([]any); ok {
		wanted = anyOf
	}
	for _, v := range values {
		for _, w := range wanted {
			if v != nil && fmt.Sprint(v) == fmt.Sprint(w) {
				return true
			}
		}
	}
	return false
}

// fakeObjects is an in-memory ObjectTarget keyed "<bucket>/<key>".
type fakeObjects struct {
	mu      sync.Mutex
	objects map[string][]byte
}

func newFakeObjects() *fakeObjects { return &fakeObjects{objects: map[string][]byte{}} }

func (o *fakeObjects) Stat(_ context.Context, bucket, key string) (int64, bool, error) {
	o.mu.Lock()
	defer o.mu.Unlock()
	data, ok := o.objects[bucket+"/"+key]
	return int64(len(data)), ok, nil
}

func (o *fakeObjects) Get(_ context.Context, bucket, key string) ([]byte, error) {
	o.mu.Lock()
	defer o.mu.Unlock()
	data, ok := o.objects[bucket+"/"+key]
	if !ok {
		return nil, fmt.Errorf("no object %s/%s", bucket, key)
	}
	return data, nil
}

func (o *fakeObjects) CopyTo(ctx context.Context, bucket, key string, w io.Writer) (int64, error) {
	data, err := o.Get(ctx, bucket, key)
	if err != nil {
		return 0, err
	}
	n, err := w.Write(data)
	return int64(n), err
}

func (o *fakeObjects) Put(_ context.Context, bucket, key string, data []byte) error {
	o.mu.Lock()
	defer o.mu.Unlock()
	o.objects[bucket+"/"+key] = append([]byte{}, data...)
	return nil
}

func (o *fakeObjects) Remove(_ context.Context, bucket, key string) error {
	o.mu.Lock()
	defer o.mu.Unlock()
	delete(o.objects, bucket+"/"+key)
	return nil
}

func (o *fakeObjects) ListKeys(_ context.Context, bucket string) ([]string, error) {
	o.mu.Lock()
	defer o.mu.Unlock()
	var keys []string
	for k := range o.objects {
		if rest, ok := strings.CutPrefix(k, bucket+"/"); ok {
			keys = append(keys, rest)
		}
	}
	return keys, nil
}

func (o *fakeObjects) count() int {
	o.mu.Lock()
	defer o.mu.Unlock()
	return len(o.objects)
}

// Export fixture: one dataset (Psychology) with one parsed document, its text
// chunks, a visual-graph row, vision points, a doc-meta point, an image, the
// source and the thumbnail, written the way Export writes them.

const fixtureQdrantImage = "sha256:92c40506fixture"

func fixturePoint(t *testing.T, text string) Point {
	t.Helper()
	raw, err := decodeNumbers([]byte(text))
	if err != nil {
		t.Fatal(err)
	}
	p, err := parsePoint(raw)
	if err != nil {
		t.Fatal(err)
	}
	return p
}

func fixtureStorePoints(t *testing.T) map[string][]Point {
	kb, doc := fixtureKB, fixtureDoc
	return map[string][]Point{
		"text": {
			fixturePoint(t, `{"id":"0f442c7e-27e2-5f6c-b123-b6821a20b887","payload":{"kb_id":"`+kb+`","doc_id":"`+doc+`","img_id":"`+kb+`-img1","content_with_weight":"Dies führt","available_int":1},"vector":{"dense":[0.5,-0.25],"sparse":{"indices":[7,3],"values":[0.5,1.5]},"text_lexical":{"indices":[900000000],"values":[0.125]}}}`),
			fixturePoint(t, `{"id":"1f442c7e-27e2-5f6c-b123-b6821a20b887","payload":{"kb_id":"`+kb+`","doc_id":"`+doc+`","img_id":"","create_timestamp_flt":1789723180.341015},"vector":{"dense":[0.125,0.0625],"sparse":{"indices":[1],"values":[2]},"text_lexical":{"indices":[2],"values":[1]}}}`),
		},
		"visual_graph": {
			fixturePoint(t, `{"id":"0000344a-a28e-50e8-b345-bba85e602d1d","payload":{"kb_id":"`+kb+`","source_id":["`+doc+`"],"visual_graph_kwd":"vg1","knowledge_graph_kwd":"relation","weight_int":4,"available_int":0},"vector":{"dense":[0.5,0.5],"sparse":{"indices":[],"values":[]},"text_lexical":{"indices":[4],"values":[1]}}}`),
		},
		"vision": {
			fixturePoint(t, `{"id":"2f442c7e-27e2-5f6c-b123-b6821a20b887","payload":{"kb_id":"`+kb+`","doc_id":"`+doc+`","img_id":"`+kb+`-img1","display_img_id":"`+kb+`-img1.caption.v1"},"vector":{"vision_dense":[[0.5,0.25],[0.125,0.0625]],"vision_late":[[1,0],[0,1],[0.5,0.5]],"sparse":{"indices":[9,1],"values":[0.25,0.75]}}}`),
		},
		"doc_meta": {
			fixturePoint(t, `{"id":"`+doc[:8]+`-`+doc[8:12]+`-`+doc[12:16]+`-`+doc[16:20]+`-`+doc[20:]+`","payload":{"id":"`+doc+`","kb_id":"`+kb+`","meta_fields":"{}"},"vector":{"dense":[1]}}`),
		},
	}
}

type exportFixture struct {
	dir, sum string
}

// buildExport writes an export directory; mutate may change the manifest
// before it is written (and before files are hashed, for ledgers).
func buildExport(t *testing.T, ledgerExtra []Entry, mutate func(*Manifest)) exportFixture {
	t.Helper()
	return buildExportTables(t, ledgerExtra, mutate, nil)
}

// buildExportTables is buildExport with the exported SQL rows edited first.
func buildExportTables(t *testing.T, ledgerExtra []Entry, mutate func(*Manifest), edit func(map[string][]Row)) exportFixture {
	t.Helper()
	dir := fastTempDir(t)
	for _, sub := range []string{"ledger", "sql", "qdrant", "objects"} {
		if err := os.MkdirAll(filepath.Join(dir, sub), 0o755); err != nil {
			t.Fatal(err)
		}
	}
	sel := Selection{TenantID: fixtureTenant, Datasets: []Dataset{{ID: fixtureKB, Name: "Psychology", DocIDs: []string{fixtureDoc}, VisualGraph: true}}}
	m := Manifest{Format: ManifestFormat, Selection: sel, QdrantImage: fixtureQdrantImage, Tables: map[string]int{}, Collections: map[string]string{},
		Digests: map[string]string{}, ChunkCounts: map[string]int64{}, Ledgers: map[string]int{}, Files: map[string]string{},
		VisionSettings: map[string]map[string]string{fixtureKB: {"vision_quantization": "none", "vision_sparse_mode": "sentence_transformers",
			"vision_sparse_model_id": "naver/splade-v3-distilbert", "vision_retrieval_id": "jinaai/jina-embeddings-v4@default@HuggingFace"}}}
	tables := map[string][]Row{
		"knowledgebase": {fixtureKnowledgebaseRow()}, "document": {fixtureDocumentRow()}, "tenant": {fixtureTenantRow()},
		"user": {fixtureUserRow()}, "user_tenant": {fixtureUserTenantRow()}, "tenant_model_provider": {fixtureProviderRow()},
		"tenant_model_instance": {fixtureInstanceRow()}, "tenant_model": {fixtureTenantModelRow()}, "system_settings": {fixtureSystemSettingRow()},
		"file": fixtureFileRows(), "file2document": {fixtureFile2DocumentRow()},
	}
	if edit != nil {
		edit(tables)
	}
	// The snapshots and the vision collection follow the exported (edited)
	// knowledgebase row and its vision_generation.
	doc, kb := fixtureDocumentRow(), tables["knowledgebase"][0]
	generations, err := visionGenerations(tables["knowledgebase"])
	if err != nil {
		t.Fatal(err)
	}
	sourceDigest := NewDigester()
	for _, p := range fixtureStorePoints(t)["visual_graph"] {
		reduced, err := sourcePoint(p)
		if err != nil {
			t.Fatal(err)
		}
		_ = sourceDigest.Add(reduced)
	}
	snapshot := func() Snapshot {
		return Snapshot{
			Documents: map[string]DocState{fixtureDoc: {Run: doc.Val("run"), Progress: doc.Val("progress"), ChunkNum: doc.Val("chunk_num"), UpdateTime: doc.Val("update_time")}},
			Datasets:  map[string]DatasetState{fixtureKB: datasetState(kb)},
			Tasks:     fixtureTaskStates(),
			Sources:   map[string]string{"visual_graph/" + fixtureKB: sourceDigest.Sum()},
		}
	}
	m.Before, m.After = snapshot(), snapshot()
	for table, rows := range tables {
		if err := writeJSON(filepath.Join(dir, "sql", table+".json"), rows); err != nil {
			t.Fatal(err)
		}
		m.Tables[table] = len(rows)
	}
	textInfo, visionInfo := "../testdata/text_collection_info.json", "../testdata/vision_collection_info.json"
	docMetaInfo := map[string]any{"config": map[string]any{"params": map[string]any{"vectors": map[string]any{"dense": map[string]any{"size": 1, "distance": "Cosine"}},
		"shard_number": 1, "replication_factor": 1, "write_consistency_factor": 1, "on_disk_payload": true}}, "payload_schema": map[string]any{}}
	copyInfo := func(collection string, src string) {
		var info map[string]any
		if err := readJSON(src, &info); err != nil {
			t.Fatal(err)
		}
		file := filepath.Join("qdrant", collection+".info.json")
		if err := writeJSON(filepath.Join(dir, file), info); err != nil {
			t.Fatal(err)
		}
		m.Collections[collection] = file
	}
	copyInfo(textCollection(fixtureTenant), textInfo)
	copyInfo(mustVisionCollection(t, fixtureTenant, fixtureKB, generations[fixtureKB]), visionInfo)
	metaFile := filepath.Join("qdrant", docMetaCollection(fixtureTenant)+".info.json")
	if err := writeJSON(filepath.Join(dir, metaFile), docMetaInfo); err != nil {
		t.Fatal(err)
	}
	m.Collections[docMetaCollection(fixtureTenant)] = metaFile

	points := fixtureStorePoints(t)
	digests := map[string]*Digester{}
	for _, store := range mustStores(t, sel, generations) {
		stored := points[store.Name]
		file := filepath.Join("qdrant", store.Name+"-"+store.DatasetID, "batch-00001.bin")
		if err := os.MkdirAll(filepath.Join(dir, filepath.Dir(file)), 0o755); err != nil {
			t.Fatal(err)
		}
		if err := WriteBatch(filepath.Join(dir, file), stored); err != nil {
			t.Fatal(err)
		}
		d := NewDigester()
		if digests[store.Collection] == nil {
			digests[store.Collection] = NewDigester()
		}
		for _, p := range stored {
			_ = d.Add(p)
			if err := digests[store.Collection].Add(p); err != nil {
				t.Fatal(err)
			}
		}
		result := StoreResult{Store: store, Count: int64(len(stored)), Files: []string{file}, Digest: d.Sum()}
		if store.Name == "visual_graph" {
			result.Sources = m.Before.Sources["visual_graph/"+fixtureKB]
		}
		m.Stores = append(m.Stores, result)
	}
	for collection, d := range digests {
		m.Digests[collection] = d.Sum()
	}
	m.ChunkCounts[fixtureDoc] = int64(len(points["text"]))
	for _, obj := range []struct {
		ref  ObjectRef
		data string
	}{
		{ObjectRef{Bucket: fixtureKB, Key: "img1", DocID: fixtureDoc, Kind: "image"}, "png-bytes"},
		{ObjectRef{Bucket: fixtureKB, Key: "img1.caption.v1", DocID: fixtureDoc, Kind: "image"}, "caption-png"},
		{SourceRef(fixtureKB, fixtureDoc, "Fromm, Erich/Das Unbewusste (1197)/Das Unbewusste.epub"), "epub-bytes"},
		{ObjectRef{Bucket: fixtureKB, Key: "thumbnail_" + fixtureDoc + ".png", DocID: fixtureDoc, Kind: "thumbnail"}, "thumb"},
	} {
		file := filepath.Join("objects", objectFileName(obj.ref.Bucket, obj.ref.Key))
		if err := os.WriteFile(filepath.Join(dir, file), []byte(obj.data), 0o644); err != nil {
			t.Fatal(err)
		}
		sum := sha256.Sum256([]byte(obj.data))
		m.Objects = append(m.Objects, ObjectRecord{ObjectRef: obj.ref, Size: int64(len(obj.data)), SHA256: hex.EncodeToString(sum[:]), File: file})
	}
	ledgerEntries := map[string][]Entry{
		"mysql":  {{Client: "mysql", Op: "session", Target: readOnlySession}, {Client: "mysql", Op: "select", Target: mustRender(t, selectTenant, fixtureTenant)}},
		"qdrant": {{Client: "qdrant", Op: "POST", Target: "/collections/ragflow_x/points/scroll"}},
		"minio":  {{Client: "minio", Op: "GET", Target: "/ragflow/kb/img1"}},
	}
	for _, e := range ledgerExtra {
		ledgerEntries[e.Client] = append(ledgerEntries[e.Client], e)
	}
	for client, entries := range ledgerEntries {
		l, err := OpenLedger(filepath.Join(dir, "ledger", client+".jsonl"))
		if err != nil {
			t.Fatal(err)
		}
		for _, e := range entries {
			if err := l.Record(e); err != nil {
				t.Fatal(err)
			}
		}
		l.Close()
		m.Ledgers[client] = len(entries)
	}
	if mutate != nil {
		mutate(&m)
	}
	err = filepathWalkFiles(dir, func(rel, path string) error {
		sum, err := fileSHA256(path)
		m.Files[rel] = sum
		return err
	})
	if err != nil {
		t.Fatal(err)
	}
	data, err := json.MarshalIndent(m, "", " ")
	if err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(dir, "manifest.json"), data, 0o644); err != nil {
		t.Fatal(err)
	}
	sum := sha256.Sum256(data)
	return exportFixture{dir: dir, sum: hex.EncodeToString(sum[:])}
}

func filepathWalkFiles(dir string, fn func(rel, path string) error) error {
	return filepath.WalkDir(dir, func(path string, d os.DirEntry, err error) error {
		if err != nil || d.IsDir() {
			return err
		}
		rel, _ := filepath.Rel(dir, path)
		return fn(filepath.ToSlash(rel), path)
	})
}

// labFixture is the fixture export and an in-memory lab (SQL, Qdrant, MinIO).
type labFixture struct {
	export  exportFixture
	state   string
	db      *gorm.DB
	qdrant  *fakeQdrant
	server  *httptest.Server
	objects *fakeObjects
}

func newLabFixture(t *testing.T) *labFixture {
	t.Helper()
	return newLabFixtureOf(t, buildExport(t, nil, nil))
}

// newLabFixtureOf is an empty in-memory lab for the given export.
func newLabFixtureOf(t *testing.T, export exportFixture) *labFixture {
	t.Helper()
	q, server := newFakeQdrant(t)
	return &labFixture{export: export, state: fastTempDir(t), db: labSQLite(t), qdrant: q, server: server, objects: newFakeObjects()}
}

func (l *labFixture) importer(t *testing.T, mode ImportMode) *Importer {
	t.Helper()
	im, err := newImporter(ImportConfig{Dir: l.export.dir, StateDir: l.state, Confirm: l.export.sum, Mode: mode, QdrantImage: fixtureQdrantImage,
		Defaults: TenantDefaults{LLMID: "lab-chat-stub@chat-stub@OpenAI-API-Compatible"}})
	if err != nil {
		t.Fatal(err)
	}
	im.db = l.db
	im.qdrant = NewQdrant(l.server.URL, http.DefaultTransport)
	im.objects = l.objects
	return im
}

func (l *labFixture) run(t *testing.T, mode ImportMode) error {
	t.Helper()
	return l.importer(t, mode).run(t.Context())
}
