package forkindex

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"os"
	"slices"
	"testing"
	"time"
)

type resourceWireGolden struct {
	Resources []string `json:"resources"`
	Route     struct {
		Method string   `json:"method"`
		Path   string   `json:"path"`
		Keys   []string `json:"keys"`
	} `json:"route"`
	RouteResources []string          `json:"route_resources"`
	Events         []string          `json:"events"`
	Bodies         []json.RawMessage `json:"bodies"`
	Refused        []json.RawMessage `json:"refused_bodies"`
}

func readResourceWireGolden(t *testing.T) resourceWireGolden {
	t.Helper()
	raw, err := os.ReadFile("../../../vision_sidecar/testdata/enrich_resource_wire.json")
	if err != nil {
		t.Fatal(err)
	}
	var golden resourceWireGolden
	if err := json.Unmarshal(raw, &golden); err != nil {
		t.Fatal(err)
	}
	return golden
}

// TestEnrichResourceWireGolden pins the gateway's half of the resource wire
// (pin 14): the resource lists, the route's events, every golden body admitted
// and every refused one refused.
func TestEnrichResourceWireGolden(t *testing.T) {
	golden := readResourceWireGolden(t)
	if !slices.Equal(golden.Resources, Resources) || !slices.Equal(golden.RouteResources, RouteResources) ||
		!slices.Equal(golden.Events, []string{ResourceBegin, ResourceOK, ResourceEnd}) || golden.Route.Path != "/enrichment/resource" ||
		golden.Route.Method != http.MethodPost {
		t.Fatalf("golden %+v differs from the gateway's lists", golden)
	}
	h := newEnrichHarness(t, enrichmentAttempt(false))
	for _, body := range golden.Bodies {
		if status := h.do(t, golden.Route.Method, golden.Route.Path, string(body)); status != http.StatusOK {
			t.Errorf("body %s: status %d", body, status)
		}
	}
	if h.refusal() != "" {
		t.Fatalf("an admitted body was recorded as a refusal: %s", h.refusal())
	}
	for _, body := range golden.Refused {
		if status := h.do(t, golden.Route.Method, golden.Route.Path, string(body)); status != http.StatusForbidden {
			t.Errorf("refused body %s: status %d", body, status)
		}
	}
}

// TestEnrichResourceJournal pins the journal Go classifies from (pins 15, R2-2,
// R2-3, R2-6): a begin is in flight until its ok or end, an ok is timed, and a
// bind's ok never counts as work.
func TestEnrichResourceJournal(t *testing.T) {
	now := time.Unix(1000, 0)
	clock = func() time.Time { return now }
	t.Cleanup(func() { clock = time.Now })
	h := newEnrichHarness(t, enrichmentAttempt(false))
	post := func(resource, event string, bind bool) {
		t.Helper()
		body, _ := json.Marshal(map[string]any{"resource": resource, "event": event, "bind": bind})
		if status := h.do(t, http.MethodPost, "/enrichment/resource", string(body)); status != http.StatusOK {
			t.Fatalf("%s %s: status %d", resource, event, status)
		}
	}
	post(ResourceEmbedding, ResourceBegin, true)
	if j := h.gateway.Resources(); j.InFlight != ResourceEmbedding {
		t.Fatalf("begin: in flight %q", j.InFlight)
	}
	post(ResourceEmbedding, ResourceOK, true)
	j := h.gateway.Resources()
	if j.InFlight != "" || !j.OK[ResourceEmbedding].Any.Equal(now) || !j.OK[ResourceEmbedding].Work.IsZero() {
		t.Fatalf("bind ok: %+v", j)
	}
	now = now.Add(time.Minute)
	post(ResourceEmbedding, ResourceBegin, false)
	post(ResourceEmbedding, ResourceOK, false)
	if j := h.gateway.Resources(); !j.OK[ResourceEmbedding].Work.Equal(now) {
		t.Fatalf("work ok: %+v", j)
	}
	// R2-6: a call the fork swallowed ends without an ok; end clears it, no ok counted.
	post(ResourceVLM, ResourceBegin, false)
	post(ResourceVLM, ResourceEnd, false)
	if j := h.gateway.Resources(); j.InFlight != "" || !j.OK[ResourceVLM].Any.IsZero() {
		t.Fatalf("end after a swallowed failure: %+v", j)
	}
	// A begin left open (the run was killed during the call) stays in flight.
	post(ResourceVision, ResourceBegin, false)
	if j := h.gateway.Resources(); j.InFlight != ResourceVision {
		t.Fatalf("kill during a call: in flight %q", j.InFlight)
	}
}

// TestEnrichResourceRouteRefusals pins pin 16: the route on a dry-run, index or
// abstain attempt is refused.
func TestEnrichResourceRouteRefusals(t *testing.T) {
	body := `{"resource":"embedding","event":"begin","bind":false}`
	dry := enrichmentAttempt(false)
	dry.Enrichment.DryRun, dry.Enrichment.ExpectedVersion = true, ""
	if status := newEnrichHarness(t, dry).do(t, http.MethodPost, "/enrichment/resource", body); status != http.StatusForbidden {
		t.Errorf("dry run: status %d", status)
	}
	index := newHarness(t, true)
	if status := index.do(t, http.MethodPost, "/enrichment/resource", body); status != http.StatusForbidden {
		t.Errorf("index attempt: status %d", status)
	}
	if status := newEnrichHarness(t, enrichmentAttempt(false)).do(t, http.MethodGet, "/enrichment/resource", ""); status != http.StatusMethodNotAllowed {
		t.Errorf("GET: status %d", status)
	}
}

// TestEnrichObjectReadsCarryTheirResource pins pin 17's gateway half: a failed
// object get or exists read is the attempt's backend failure on objects; a
// failed document read is one on store; a read that worked is an ok.
func TestEnrichObjectReadsCarryTheirResource(t *testing.T) {
	h := newEnrichHarness(t, enrichmentAttempt(false))
	if status := h.do(t, http.MethodGet, "/objects/get?bucket=kb1&key=crop1", ""); status != http.StatusOK {
		t.Fatalf("get: %d", status)
	}
	if h.gateway.Resources().OK[ResourceObjects].Any.IsZero() {
		t.Fatal("a successful object read is not an ok on objects")
	}
	h.gateway.GetObject = func(context.Context, string, string) ([]byte, error) { return nil, errors.New("minio down") }
	if status := h.do(t, http.MethodGet, "/objects/get?bucket=kb1&key=crop1", ""); status != http.StatusInternalServerError {
		t.Fatalf("failed get: %d", status)
	}
	if h.gateway.BackendResource() != ResourceObjects || h.gateway.BackendFailure() == "" {
		t.Fatalf("failed get: backend %q on %q", h.gateway.BackendFailure(), h.gateway.BackendResource())
	}
	d := newEnrichHarness(t, enrichmentAttempt(false))
	d.docErr = errors.New("mysql down")
	if status := d.do(t, http.MethodGet, "/enrichment/document", ""); status != http.StatusBadGateway {
		t.Fatalf("document: %d", status)
	}
	if d.gateway.BackendResource() != ResourceStore {
		t.Fatalf("document read failure on %q", d.gateway.BackendResource())
	}
}
