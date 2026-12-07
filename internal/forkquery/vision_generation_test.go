package forkquery

import (
	"errors"
	"net/http"
	"reflect"
	"testing"
	"time"

	"ragflow/internal/engine/qdrant"
)

// The P-RC267 U5 registry cells (u5_design.md §4 P5-P7). The names are spelled
// here, not built with the codec, so a codec change cannot move both sides.

// visionShapeRequests are the request shapes the gateway admits on a vision
// collection (u5_design.md §1 S4): the existence probe, the vision search
// (S19 MaxSim with prefetch, S20 sparse), the group scroll (S22) and the by-id read (S25). Each body
// filters on KBV, a delegated dataset.
func visionShapeRequests(t *testing.T) map[string]struct {
	method, suffix string
	body           []byte
} {
	t.Helper()
	search := recorded(t, "V1", "_vision/points/query", 0)
	sparse := recorded(t, "V1", "_vision/points/query", 2)
	group := recorded(t, "V1", "_vision/points/scroll", 0)
	byID := recordedSuffix(t, "VG", "_vision/points", 0)
	return map[string]struct {
		method, suffix string
		body           []byte
	}{
		"exists":        {http.MethodGet, "/exists", nil},
		"vision search": {http.MethodPost, "/points/query", search.bytes()},
		"sparse search": {http.MethodPost, "/points/query", sparse.bytes()},
		"group scroll":  {http.MethodPost, "/points/scroll", group.bytes()},
		"by-id read":    {http.MethodPost, "/points", byID.bytes()},
	}
}

// P5: a delegation whose datasets are at 17 (KBV) and 0 (KB1) admits each
// dataset's collection at its own generation (gN for N >= 1, the unsuffixed
// name at 0) and the legacy collection, and refuses every other generation's
// name of either dataset, on every vision request shape.
func TestDelegationAdmitsEachDatasetsGenerationOnly(t *testing.T) {
	admitted := []string{
		"ragflow_" + TA + "_" + KBV + "_g17_vision",
		"ragflow_" + TA + "_" + KB1 + "_vision",
		"ragflow_" + TA + "_vision",
	}
	refused := []string{
		"ragflow_" + TA + "_" + KBV + "_vision",
		"ragflow_" + TA + "_" + KBV + "_g16_vision",
		"ragflow_" + TA + "_" + KBV + "_g18_vision",
		"ragflow_" + TA + "_" + KB1 + "_g1_vision",
	}
	for shape, request := range visionShapeRequests(t) {
		t.Run(shape, func(t *testing.T) {
			v := newEnv(t)
			v.noVisualGraph = true
			token := v.register(TA, []Dataset{{ID: KBV, TenantID: TA, VisionGeneration: 17},
				{ID: KB1, TenantID: TA, VisionGeneration: 0}}, nil, true)
			for _, name := range admitted {
				got := v.send(token, request.method, "/qdrant/collections/"+name+request.suffix, request.body)
				if got.status != http.StatusOK || got.refusal != "" {
					t.Errorf("%s: %d %q (%s), want admitted", name, got.status, got.refusal, got.body)
				}
			}
			for _, name := range refused {
				got := v.send(token, request.method, "/qdrant/collections/"+name+request.suffix, request.body)
				if got.status != http.StatusForbidden || got.refusal != RefusalCollection {
					t.Errorf("%s: %d %q, want refused %q", name, got.status, got.refusal, RefusalCollection)
				}
			}
			if forwarded := v.qdrant.forwarded(); len(forwarded) != len(admitted) {
				t.Errorf("forwarded %d requests, want %d (one per admitted name)", len(forwarded), len(admitted))
			}
		})
	}
}

// P6: two tenants × two datasets at 17 and 3: every (tenant, dataset) name
// carries its dataset's generation, as the vendored _vision_collection_names
// builds the cross product.
func TestDelegationNamesTheCrossProductAtEachDatasetsGeneration(t *testing.T) {
	v := newEnv(t)
	token, err := v.reg.Register(Delegation{UserID: TA, TenantIDs: []string{TA, TB},
		Datasets: []Dataset{{ID: KB1, TenantID: TA, VisionGeneration: 17}, {ID: KB2, TenantID: TB, VisionGeneration: 3}},
		Vision:   true, Deadline: v.now.Add(time.Minute)})
	if err != nil {
		t.Fatal(err)
	}
	want := map[string]collectionKind{
		"ragflow_" + TA: textCollection, "ragflow_" + TB: textCollection,
		"ragflow_doc_meta_" + TA: docMetaCollection, "ragflow_doc_meta_" + TB: docMetaCollection,
		"ragflow_" + TA + "_vision": visionCollection, "ragflow_" + TB + "_vision": visionCollection,
		"ragflow_" + TA + "_" + KB1 + "_g17_vision": visionCollection,
		"ragflow_" + TA + "_" + KB2 + "_g3_vision":  visionCollection,
		"ragflow_" + TB + "_" + KB1 + "_g17_vision": visionCollection,
		"ragflow_" + TB + "_" + KB2 + "_g3_vision":  visionCollection,
	}
	if got := v.reg.entries[token].collections; !reflect.DeepEqual(got, want) {
		t.Fatalf("collections %v\nwant %v", got, want)
	}
}

// P7: with Vision on, a dataset whose generation the codec refuses (a
// negative value) refuses the registration with the codec's error, and
// nothing is registered.
func TestDelegationRefusesAGenerationTheCodecRefuses(t *testing.T) {
	v := newEnv(t)
	_, err := v.reg.Register(Delegation{UserID: TA, TenantIDs: []string{TA},
		Datasets: []Dataset{{ID: KBV, TenantID: TA, VisionGeneration: -1}}, Vision: true, Deadline: v.now.Add(time.Minute)})
	if !errors.Is(err, qdrant.ErrVisionName) {
		t.Fatalf("Register: %v, want the codec's %v", err, qdrant.ErrVisionName)
	}
	if len(v.reg.entries) != 0 {
		t.Fatalf("registered %d delegations", len(v.reg.entries))
	}
}
