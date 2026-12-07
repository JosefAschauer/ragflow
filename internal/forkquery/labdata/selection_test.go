package labdata

import (
	"encoding/json"
	"strings"
	"testing"
)

func filterJSON(t *testing.T, f map[string]any) string {
	t.Helper()
	data, err := json.Marshal(f)
	if err != nil {
		t.Fatal(err)
	}
	return string(data)
}

func TestSelectionFilters(t *testing.T) {
	docs := []string{"d1", "d2"}
	if got := filterJSON(t, TextFilter("kb", docs)); got != `{"must":[{"key":"kb_id","match":{"value":"kb"}},{"key":"doc_id","match":{"any":["d1","d2"]}}]}` {
		t.Errorf("text filter %s", got)
	}
	if got := filterJSON(t, VisualGraphFilter("kb", docs)); got != `{"must":[{"key":"kb_id","match":{"value":"kb"}},{"key":"source_id","match":{"any":["d1","d2"]}}],"must_not":[{"is_empty":{"key":"visual_graph_kwd"}}]}` {
		t.Errorf("visual graph filter %s", got)
	}
	if got := filterJSON(t, VisionFilter(docs)); got != `{"must":[{"key":"doc_id","match":{"any":["d1","d2"]}}]}` {
		t.Errorf("vision filter %s", got)
	}
	if got := filterJSON(t, DocMetaFilter("kb", docs)); got != `{"must":[{"key":"kb_id","match":{"value":"kb"}},{"key":"id","match":{"any":["d1","d2"]}}]}` {
		t.Errorf("doc meta filter %s", got)
	}
}

func TestSelectionStoresCopyTheVisualGraphOnlyWhereEnabled(t *testing.T) {
	sel := Selection{TenantID: "t", Datasets: []Dataset{
		{ID: "psy", Name: "Psychology", DocIDs: []string{"p1"}},
		{ID: "tcm", Name: "TCM", DocIDs: []string{"c1", "c2"}, VisualGraph: true},
		{ID: "mus", Name: "music", DocIDs: []string{"m1"}},
	}}
	// Each vision store names its own dataset's generation (U10 pin U11).
	generations := map[string]int64{"psy": 0, "tcm": 3, "mus": 0}
	var names []string
	for _, s := range mustStores(t, sel, generations) {
		names = append(names, s.Name+"/"+s.DatasetID+"@"+s.Collection)
	}
	want := strings.Join([]string{
		"text/psy@ragflow_t", "vision/psy@ragflow_t_psy_vision", "doc_meta/psy@ragflow_doc_meta_t",
		"text/tcm@ragflow_t", "visual_graph/tcm@ragflow_t", "vision/tcm@ragflow_t_tcm_g3_vision", "doc_meta/tcm@ragflow_doc_meta_t",
		"text/mus@ragflow_t", "vision/mus@ragflow_t_mus_vision", "doc_meta/mus@ragflow_doc_meta_t",
	}, " ")
	if got := strings.Join(names, " "); got != want {
		t.Fatalf("stores\n got %s\nwant %s", got, want)
	}
	for _, s := range mustStores(t, sel, generations) {
		if s.Name == "vision" && s.PageSize != 64 || s.Name != "vision" && s.PageSize != 256 {
			t.Errorf("%s page size %d", s.Name, s.PageSize)
		}
		if s.Name == "visual_graph" && !strings.Contains(filterJSON(t, s.Filter), `"source_id"`) {
			t.Errorf("visual graph store selects by %s", filterJSON(t, s.Filter))
		}
	}
	if got := sel.AllDocIDs(); strings.Join(got, ",") != "c1,c2,m1,p1" {
		t.Errorf("doc ids %v", got)
	}
}

func TestImageRefs(t *testing.T) {
	point := func(payload string) Point {
		value, err := decodeNumbers([]byte(payload))
		if err != nil {
			t.Fatal(err)
		}
		return Point{ID: "p", Payload: canonicalJSON(value)}
	}
	refs, err := ImageRefs(point(`{"doc_id":"d","kb_id":"kb","img_id":"kb-e2e2a73d","display_img_id":"kb-disp1"}`), "kb")
	if err != nil || len(refs) != 2 || refs[0].Key != "e2e2a73d" || refs[1].Key != "disp1" || refs[0].DocID != "d" || refs[0].Kind != "image" {
		t.Fatalf("refs %+v %v", refs, err)
	}
	refs, err = ImageRefs(point(`{"doc_id":"d","kb_id":"kb","img_id":""}`), "kb")
	if err != nil || len(refs) != 0 {
		t.Fatalf("empty img_id: %+v %v", refs, err)
	}
	refs, err = ImageRefs(point(`{"id":"r","source_id":["d"],"visual_graph_kwd":"vg1","kb_id":"kb"}`), "kb")
	if err != nil || len(refs) != 0 {
		t.Fatalf("visual graph row: %+v %v", refs, err)
	}
	if _, err := ImageRefs(point(`{"doc_id":"d","kb_id":"kb","img_id":"other-e2e2a73d"}`), "kb"); err == nil {
		t.Fatal("an image in another bucket was accepted")
	}
	if _, err := ImageRefs(point(`{"kb_id":"kb","img_id":"kb-e2e2a73d"}`), "kb"); err == nil {
		t.Fatal("an image on a point without doc_id was accepted")
	}
	if _, ok := ThumbnailRef("kb", "d", "data:image/png;base64,xx"); ok {
		t.Fatal("inline thumbnail treated as an object")
	}
	if ref, ok := ThumbnailRef("kb", "d", "thumbnail_d.png"); !ok || ref.Kind != "thumbnail" || ref.Bucket != "kb" {
		t.Fatalf("thumbnail ref %+v %v", ref, ok)
	}
	if ref := SourceRef("kb", "d", "a/b.pdf"); ref.Kind != "source" || ref.Key != "a/b.pdf" {
		t.Fatalf("source ref %+v", ref)
	}
}

func TestPhysicalObjectMapping(t *testing.T) {
	if b, k := physicalObject("ragflow", "", "kb1", "img"); b != "ragflow" || k != "kb1/img" {
		t.Errorf("single bucket: %s %s", b, k)
	}
	if b, k := physicalObject("ragflow-go", "p", "kb1", "a/b.pdf"); b != "ragflow-go" || k != "p/kb1/a/b.pdf" {
		t.Errorf("prefixed: %s %s", b, k)
	}
	if b, k := physicalObject("", "", "kb1", "img"); b != "kb1" || k != "img" {
		t.Errorf("per-dataset buckets: %s %s", b, k)
	}
}

// mustStores is sel.Stores(generations) for a selection whose datasets have
// ids; generations maps each dataset id to its vision generation.
func mustStores(t testing.TB, sel Selection, generations map[string]int64) []Store {
	t.Helper()
	stores, err := sel.Stores(generations)
	if err != nil {
		t.Fatal(err)
	}
	return stores
}

// generationsAt puts every dataset of the selection at one generation.
func generationsAt(sel Selection, generation int64) map[string]int64 {
	out := map[string]int64{}
	for _, d := range sel.Datasets {
		out[d.ID] = generation
	}
	return out
}

// mustVisionCollection is visionCollection for a dataset with an id at the
// given vision generation.
func mustVisionCollection(t testing.TB, tenantID, kbID string, generation int64) string {
	t.Helper()
	name, err := visionCollection(tenantID, kbID, generation)
	if err != nil {
		t.Fatal(err)
	}
	return name
}

// TestSelectionStoresRefuseADatasetWithoutAnID pins the codec's refusal of an
// empty dataset id: Stores returns the error, never a vision store whose
// collection is not the dataset's.
func TestSelectionStoresRefuseADatasetWithoutAnID(t *testing.T) {
	sel := Selection{TenantID: "t", Datasets: []Dataset{{ID: "psy", Name: "Psychology"}, {ID: "", Name: "Nameless"}}}
	if stores, err := sel.Stores(generationsAt(sel, 0)); err == nil || stores != nil || !strings.Contains(err.Error(), `"Nameless"`) ||
		!strings.Contains(err.Error(), "dataset id") {
		t.Fatalf("stores %v, err %v; want the dataset's codec error", stores, err)
	}
}

// TestSelectionStoresRefuseADatasetWithoutAGeneration (U10 pin U9): a
// dataset absent from the generation map is an error, never generation 0.
func TestSelectionStoresRefuseADatasetWithoutAGeneration(t *testing.T) {
	sel := Selection{TenantID: "t", Datasets: []Dataset{{ID: "psy", Name: "Psychology"}, {ID: "tcm", Name: "TCM"}}}
	stores, err := sel.Stores(map[string]int64{"psy": 0})
	if err == nil || stores != nil || !strings.Contains(err.Error(), "no vision generation for dataset tcm") {
		t.Fatalf("stores %v, err %v; want the missing generation refused", stores, err)
	}
}
