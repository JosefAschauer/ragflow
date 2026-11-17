package forkindex

import (
	"io"
	"net/http"
	"slices"
	"time"
)

// The resources an enrichment run's failure is attributed to (unit 4 design
// §4.2; golden vision_sidecar/testdata/enrich_resource_wire.json). The child
// posts its calls to the first three (RouteResources) to /enrichment/resource;
// the gateway observes ResourceStore (Qdrant forwards, the document, version
// and decision routes) and ResourceObjects (the object routes) itself; memory
// is the child admission's observation.
const (
	ResourceEmbedding = "embedding"
	ResourceVision    = "vision"
	ResourceVLM       = "vlm"
	ResourceStore     = "store"
	ResourceObjects   = "objects"
	ResourceMemory    = "memory"
)

// Resources is the one resource list: the code suffixes, the kinds every
// enrichment row declares and the kinds of the hold records.
var Resources = []string{ResourceEmbedding, ResourceVision, ResourceVLM, ResourceStore, ResourceObjects, ResourceMemory}

// RouteResources are the resources the child reports on /enrichment/resource.
var RouteResources = []string{ResourceEmbedding, ResourceVision, ResourceVLM}

// The events of /enrichment/resource: a call began, it returned a usable
// answer, it ended (in a finally around every call, so a call that failed in
// a way the fork swallowed leaves nothing in flight; review r2 R2-6).
const (
	ResourceBegin = "begin"
	ResourceOK    = "ok"
	ResourceEnd   = "end"
)

// ResourceCall is one resource's last answer the gateway saw: Any is the time
// of its last ok, Work the time of its last ok that was not the embedding
// bind's encode(["ok"]) (review r2 R2-3: a bind proves no recovery of an open
// hold). Zero: none.
type ResourceCall struct {
	Any, Work time.Time
}

// ResourceJournal is what an enrichment attempt saw of its run's resource
// calls: the resource of a begin with no ok or end after it ("" when no call
// is in flight), and per resource the last ok.
type ResourceJournal struct {
	InFlight string
	OK       map[string]ResourceCall
}

// resourceJournal is the gateway's mutable journal (guarded by Gateway.mu).
type resourceJournal struct {
	inFlight string
	ok       map[string]ResourceCall
}

// Resources returns a copy of the attempt's resource journal. Go reads it
// after the call returned, also when the child was killed.
func (g *Gateway) Resources() ResourceJournal {
	g.mu.Lock()
	defer g.mu.Unlock()
	out := ResourceJournal{InFlight: g.resources.inFlight, OK: make(map[string]ResourceCall, len(g.resources.ok))}
	for resource, call := range g.resources.ok {
		out.OK[resource] = call
	}
	return out
}

// clock is the journal's time source; tests replace it.
var clock = time.Now

// noteResourceOK records a usable answer of resource at the current time.
func (g *Gateway) noteResourceOK(resource string) {
	g.mu.Lock()
	defer g.mu.Unlock()
	g.noteResourceLocked(resource, ResourceOK, false)
}

// noteResourceLocked applies one event; g.mu is held.
func (g *Gateway) noteResourceLocked(resource, event string, bind bool) {
	switch event {
	case ResourceBegin:
		g.resources.inFlight = resource
	case ResourceOK, ResourceEnd:
		if g.resources.inFlight == resource {
			g.resources.inFlight = ""
		}
	}
	if event != ResourceOK {
		return
	}
	if g.resources.ok == nil {
		g.resources.ok = map[string]ResourceCall{}
	}
	now := clock()
	call := g.resources.ok[resource]
	call.Any = now
	if !bind {
		call.Work = now
	}
	g.resources.ok[resource] = call
}

// serveEnrichmentResource is POST /enrichment/resource {resource, event,
// bind}: the child's journal of one call to the embedding, vision or VLM
// endpoint. A dry-run attempt never reaches it (ServeHTTP admits reads only),
// an index, abstain or visual-graph attempt neither (serveEnrichment).
func (g *Gateway) serveEnrichmentResource(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		g.refuse(w, http.StatusMethodNotAllowed, "enrichment resource method not admitted")
		return
	}
	resource, event, bind, err := readResourceEvent(r)
	if err != nil {
		g.refuseErr(w, http.StatusForbidden, err)
		return
	}
	g.mu.Lock()
	g.noteResourceLocked(resource, event, bind)
	g.mu.Unlock()
	writeJSON(w, map[string]any{"recorded": true})
}

// maxResourceEventBytes bounds an /enrichment/resource body.
const maxResourceEventBytes = 256

// resourceEventError refuses a malformed /enrichment/resource body.
type resourceEventError string

func (e resourceEventError) Error() string { return string(e) }

// readResourceEvent parses the strict {resource, event, bind} body.
func readResourceEvent(r *http.Request) (string, string, bool, error) {
	raw, err := io.ReadAll(io.LimitReader(r.Body, maxResourceEventBytes+1))
	if err != nil || len(raw) > maxResourceEventBytes {
		return "", "", false, resourceEventError("resource event body too large")
	}
	parsed, err := StrictJSON(raw)
	if err != nil {
		return "", "", false, resourceEventError("resource event body is not strict JSON")
	}
	fields, err := StrictObject(parsed, "resource", "event", "bind")
	if err != nil || len(fields) != 3 {
		return "", "", false, resourceEventError("resource event body must be {resource, event, bind}")
	}
	resource, ok := fields["resource"].(string)
	if !ok || !slices.Contains(RouteResources, resource) {
		return "", "", false, resourceEventError("resource event names no child resource")
	}
	event, ok := fields["event"].(string)
	if !ok || (event != ResourceBegin && event != ResourceOK && event != ResourceEnd) {
		return "", "", false, resourceEventError("resource event is not begin, ok or end")
	}
	bind, ok := fields["bind"].(bool)
	if !ok {
		return "", "", false, resourceEventError("resource event bind is not a boolean")
	}
	return resource, event, bind, nil
}
