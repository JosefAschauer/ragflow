package forkindex

import (
	"encoding/json"
	"net/http"
	"strings"
	"testing"

	"ragflow/internal/engine/qdrant"
)

// TestNewRefusesAnAttemptWithoutItsTenant pins the tenant the vision names
// come from: an attempt without TenantID, or with a tenant whose text
// collection is not Collection, is refused before any name is derived.
func TestNewRefusesAnAttemptWithoutItsTenant(t *testing.T) {
	for name, a := range map[string]Attempt{
		"no tenant":    {Collection: testCollection, KBID: "kb1", DocID: "doc1", TaskID: "t"},
		"other tenant": {TenantID: "tenant2", Collection: testCollection, KBID: "kb1", DocID: "doc1", TaskID: "t"},
	} {
		if _, err := New(a, "http://127.0.0.1:1", http.DefaultClient, nil, nil, nil, nil); err == nil {
			t.Fatalf("%s: attempt admitted", name)
		}
	}
	if _, err := New(Attempt{TenantID: testTenant, Collection: testCollection, KBID: "kb1", DocID: "doc1", TaskID: "t"},
		"http://127.0.0.1:1", http.DefaultClient, nil, nil, nil, nil); err != nil {
		t.Fatal(err)
	}
}

// TestVisionAttemptAdmitsTheGenerationZeroName pins the vision gate on the
// codec: the dataset's generation-0 name is admitted, its generation-1 name
// is not.
func TestVisionAttemptAdmitsTheGenerationZeroName(t *testing.T) {
	g1, err := qdrant.VisionName(testTenant, "kb1", 1)
	if err != nil {
		t.Fatal(err)
	}
	a := visionAttempt("none")
	a.VisionCollection = g1
	if _, err := New(a, "http://127.0.0.1:1", http.DefaultClient, nil, nil, nil, nil); err == nil {
		t.Fatal("a generation-1 vision collection admitted")
	}
	if _, err := New(visionAttempt("none"), "http://127.0.0.1:1", http.DefaultClient, nil, nil, nil, nil); err != nil {
		t.Fatalf("the generation-0 vision collection refused: %v", err)
	}
}

// generationNames are the dataset's vision collection names at the attempt's
// generation N (4), another generation M (7) and generation 0.
func generationNames(t *testing.T) (gN, gM, g0 string) {
	t.Helper()
	names := make([]string, 0, 3)
	for _, generation := range []int64{4, 7, 0} {
		name, err := qdrant.VisionName(testTenant, "kb1", generation)
		if err != nil {
			t.Fatal(err)
		}
		names = append(names, name)
	}
	return names[0], names[1], names[2]
}

// TestVisionAttemptAdmitsItsGenerationsName pins P12's gateway half (P-RC267
// U3): an attempt at N admits the dataset's gN vision collection and refuses
// gM and g0.
func TestVisionAttemptAdmitsItsGenerationsName(t *testing.T) {
	gN, gM, g0 := generationNames(t)
	for name, want := range map[string]bool{gN: true, gM: false, g0: false} {
		a := visionAttempt("none")
		a.VisionGeneration, a.VisionCollection = 4, name
		if _, err := New(a, "http://127.0.0.1:1", http.DefaultClient, nil, nil, nil, nil); (err == nil) != want {
			t.Fatalf("vision collection %s at generation 4: err = %v, want admitted %v", name, err, want)
		}
	}
}

// TestEnrichmentVisionReadIsItsGenerations pins P13's gateway half: a
// vision-off enrichment attempt at N reads the dataset's gN vision collection
// and not gM or g0.
func TestEnrichmentVisionReadIsItsGenerations(t *testing.T) {
	gN, gM, g0 := generationNames(t)
	a := enrichmentAttempt(false)
	a.VisionGeneration = 4
	h := newEnrichHarness(t, a)
	for name, want := range map[string]int{gN: http.StatusOK, gM: http.StatusForbidden, g0: http.StatusForbidden} {
		if code, _ := h.read(t, http.MethodGet, "/qdrant/collections/"+name+"/exists"); code != want {
			t.Fatalf("exists of %s = %d; want %d", name, code, want)
		}
	}
}

// TestVisualGraphVisionReadsAreItsGenerations pins P14's gateway half: a
// visual-graph attempt at N reads gN and the legacy collection, not gM or g0.
func TestVisualGraphVisionReadsAreItsGenerations(t *testing.T) {
	gN, gM, g0 := generationNames(t)
	g, err := New(Attempt{TenantID: testTenant, Collection: vgText, KBID: vgKB, TaskID: "build1", VisionGeneration: 4,
		VisualGraph: &VisualGraphAttempt{KB: vgKB, Token: "tok-1", Documents: []string{"doc1"}, Fence: (&fakeFence{}).hook}},
		"http://127.0.0.1:1", http.DefaultClient, &memState{rows: map[string]StateRow{}}, &memTasks{ids: map[string]*string{}}, nil, nil)
	if err != nil {
		t.Fatal(err)
	}
	for name, want := range map[string]bool{gN: true, qdrant.LegacyVisionName(testTenant): true, gM: false, g0: false} {
		if got := g.isVisualGraphVision(name); got != want {
			t.Fatalf("read of %s admitted %v; want %v", name, got, want)
		}
	}
}

// TestAttemptJSONCarriesTheVisionGeneration pins P19: the attempt's JSON (the
// golabforkindex config, decoded with DisallowUnknownFields) fills
// VisionGeneration from vision_generation, and an object without the key
// decodes to 0.
func TestAttemptJSONCarriesTheVisionGeneration(t *testing.T) {
	decode := func(raw string) Attempt {
		t.Helper()
		var a Attempt
		decoder := json.NewDecoder(strings.NewReader(raw))
		decoder.DisallowUnknownFields()
		if err := decoder.Decode(&a); err != nil {
			t.Fatalf("decode %s: %v", raw, err)
		}
		return a
	}
	if a := decode(`{"tenant_id":"t","kb_id":"kb1","vision_generation":4}`); a.VisionGeneration != 4 {
		t.Fatalf("vision_generation 4 decoded to %d", a.VisionGeneration)
	}
	if a := decode(`{"tenant_id":"t","kb_id":"kb1"}`); a.VisionGeneration != 0 {
		t.Fatalf("an attempt without vision_generation decoded to %d; want 0", a.VisionGeneration)
	}
}
