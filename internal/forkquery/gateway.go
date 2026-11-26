package forkquery

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"net/url"
	"reflect"
	"regexp"
	"strings"

	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkindex"

	"gorm.io/gorm"
)

// Wire names of the worker contract (vision_sidecar/QUERY.md).
const (
	TokenHeader   = "X-Lab-Token"
	RefusalHeader = "X-Lab-Refusal"
)

// Refusal codes: the X-Lab-Refusal value and the ledger entry. They are fixed
// codes, never request text, and none contains "not_found", "401" or
// "unauthorized" (the route's error mapping would turn such a text into a
// different answer).
const (
	RefusalTokenMissing = "token_missing"
	RefusalTokenUnknown = "token_unknown"
	RefusalTokenExpired = "token_expired"
	RefusalRoute        = "route"
	RefusalCollection   = "collection"
	RefusalQueryString  = "query_string"
	RefusalBodySize     = "body_size"
	RefusalBody         = "body"
	RefusalFilter       = "filter"
	RefusalKBScope      = "kb_scope"
	RefusalDocScope     = "doc_scope"
	RefusalWithVector   = "with_vector"
	RefusalLimit        = "limit"
	RefusalContinuation = "continuation"
	RefusalIndexSchema  = "index_schema"
	RefusalRetrieve     = "retrieve_scope"
	RefusalScroll       = "scroll_scope"
	RefusalObject       = "object_scope"
	// RefusalNeighbour: a vision point fetched by id (S25: a visual-graph
	// neighbour or a group member of the answer path) lies outside the
	// delegation's datasets or documents (q1vg_plan.md).
	RefusalNeighbour = "neighbour_scope"
)

// RefusalCodes lists every refusal code the gateway answers.
var RefusalCodes = []string{RefusalTokenMissing, RefusalTokenUnknown, RefusalTokenExpired, RefusalRoute,
	RefusalCollection, RefusalQueryString, RefusalBodySize, RefusalBody, RefusalFilter, RefusalKBScope,
	RefusalDocScope, RefusalWithVector, RefusalLimit, RefusalContinuation, RefusalIndexSchema, RefusalRetrieve,
	RefusalScroll, RefusalObject, RefusalNeighbour}

const (
	maxRequestBytes  = 64 << 20
	maxExistsIDs     = 1 << 16
	existsBatch      = 500
	textIndexField   = "content_with_weight"
	indexWaitQuery   = "wait=true"
	collectionPrefix = "/collections/"
)

// ObjectReader reads one stored object.
type ObjectReader func(ctx context.Context, bucket, key string) ([]byte, error)

// Gateway serves the worker's reads for every registered delegation.
type Gateway struct {
	reg       *Registry
	qdrantURL *url.URL
	client    *http.Client
	objects   ObjectReader
}

// NewGateway builds the gateway in front of the Qdrant REST endpoint
// qdrantURL. objects reads the fork's stored objects; nil refuses every
// object read.
func NewGateway(reg *Registry, qdrantURL string, client *http.Client, objects ObjectReader) (*Gateway, error) {
	base, err := url.Parse(strings.TrimRight(qdrantURL, "/"))
	if err != nil || base.Scheme == "" || base.Host == "" {
		return nil, errors.New("forkquery: invalid Qdrant URL")
	}
	if reg == nil || client == nil {
		return nil, errors.New("forkquery: gateway needs a registry and an HTTP client")
	}
	return &Gateway{reg: reg, qdrantURL: base, client: client, objects: objects}, nil
}

// refuseHTTP answers the refusal marker (QUERY.md): HTTP 403 with
// X-Lab-Refusal. e is nil when the token is not a live delegation.
func refuseHTTP(w http.ResponseWriter, e *delegation, code string) {
	if e != nil {
		e.record(code)
	}
	w.Header().Set(RefusalHeader, code)
	http.Error(w, "forkquery: refused "+code, http.StatusForbidden)
}

// backendFailure is an ordinary error (no marker): the fork's retry and
// swallow behaviour applies to it, as to any Qdrant failure.
func backendFailure(w http.ResponseWriter) {
	http.Error(w, "forkquery: backend unavailable", http.StatusBadGateway)
}

func (g *Gateway) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	tokens := r.Header.Values(TokenHeader)
	if len(tokens) != 1 || tokens[0] == "" {
		refuseHTTP(w, nil, RefusalTokenMissing)
		return
	}
	e, code := g.reg.lookup(tokens[0])
	if code != "" {
		refuseHTTP(w, nil, code) // an expired delegation recorded it already
		return
	}
	body, err := io.ReadAll(io.LimitReader(r.Body, maxRequestBytes+1))
	if err != nil || len(body) > maxRequestBytes {
		refuseHTTP(w, e, RefusalBodySize)
		return
	}
	switch {
	case r.URL.Path == "/documents/exists":
		g.serveExists(w, r, e, body)
	case r.URL.Path == "/objects/get":
		g.serveObject(w, r, e, body)
	case strings.HasPrefix(r.URL.Path, "/qdrant/"):
		g.serveQdrant(w, r, e, body)
	default:
		refuseHTTP(w, e, RefusalRoute)
	}
}

// collectionPath splits /collections/<name>[<suffix>].
var collectionPath = regexp.MustCompile(`^/collections/([^/]+)(/exists|/index|/points|/points/query|/points/scroll)?$`)

func (g *Gateway) serveQdrant(w http.ResponseWriter, r *http.Request, e *delegation, body []byte) {
	path := strings.TrimPrefix(r.URL.Path, "/qdrant")
	m := collectionPath.FindStringSubmatch(path)
	if m == nil {
		refuseHTTP(w, e, RefusalRoute)
		return
	}
	collection, suffix := m[1], m[2]
	route := r.Method + " " + suffix
	switch route {
	case "GET /exists", "GET ", "PUT /index", "POST /points/query", "POST /points/scroll", "POST /points":
	default:
		refuseHTTP(w, e, RefusalRoute)
		return
	}
	kind, ok := e.collections[collection]
	if !ok {
		refuseHTTP(w, e, RefusalCollection)
		return
	}
	if kind == docMetaCollection {
		// DocMetadataService's readers send only the existence probe, the
		// by-id read (S26) and the scrolls (S27/S28). Since inv-204 a reader
		// no longer creates a missing collection (doc_metadata_service.py
		// _search_metadata); any create stays a refused write.
		switch route {
		case "GET /exists", "POST /points", "POST /points/scroll":
		default:
			refuseHTTP(w, e, RefusalRoute)
			return
		}
	}
	if route == "PUT /index" {
		if r.URL.RawQuery != indexWaitQuery {
			refuseHTTP(w, e, RefusalQueryString)
			return
		}
		g.answerIndex(w, r.Context(), e, kind, collection, body)
		return
	}
	if r.URL.RawQuery != "" {
		refuseHTTP(w, e, RefusalQueryString)
		return
	}
	if r.Method == http.MethodGet {
		if len(body) != 0 {
			refuseHTTP(w, e, RefusalBody)
			return
		}
		if suffix == "/exists" {
			e.admit(kindName(kind) + "_exists")
		} else {
			e.admit(kindName(kind) + "_info")
		}
		g.relay(w, r, e, path, body)
		return
	}
	parsed, err := forkindex.StrictJSON(body)
	if err != nil {
		refuseHTTP(w, e, RefusalBody)
		return
	}
	switch route {
	case "POST /points/query":
		shape, err := e.checkQuery(kind, parsed)
		if err != nil {
			refuseHTTP(w, e, refusalCode(err))
			return
		}
		// A vision query is counted by shape (S19, S23s, S20), so the answer
		// turn's log tells the split stage 1 from the two-stage body.
		if kind == visionCollection {
			e.admit("vision_query_" + shape)
		} else {
			e.admit(kindName(kind) + "_query")
		}
		g.relay(w, r, e, path, body)
	case "POST /points/scroll":
		g.serveScroll(w, r, e, kind, collection, path, body, parsed)
	case "POST /points":
		// S17 (parents of child chunks, text), S25 (visual-graph neighbours
		// and the answer path's group members, vision) and S26 (document
		// metadata, doc-meta): by-id reads, scoped on their answers; the
		// doc-meta answer by dataset only.
		if kind == visionCollection {
			lateVectors, err := checkNeighbourFetch(parsed)
			if err != nil {
				refuseHTTP(w, e, refusalCode(err))
				return
			}
			if lateVectors {
				e.admit("vision_late_vectors")
			} else {
				// Counted under the visual-graph name for log continuity: the
				// answer path's group hydration sends the same body.
				e.admit("vision_neighbours")
			}
			g.serveNeighbours(w, r, e, path, body)
			return
		}
		if err := checkRetrieve(parsed); err != nil {
			refuseHTTP(w, e, refusalCode(err))
			return
		}
		e.admit(kindName(kind) + "_retrieve")
		g.serveChecked(w, r, e, path, body, RefusalRetrieve, kind != docMetaCollection, func(result any) ([]any, bool) {
			points, ok := result.([]any)
			return points, ok
		}, nil)
	}
}

// kindName is a collection kind's name in the admitted-shape counters.
func kindName(kind collectionKind) string {
	switch kind {
	case textCollection:
		return "text"
	case visionCollection:
		return "vision"
	case docMetaCollection:
		return "doc_meta"
	}
	return "unknown"
}

// relay forwards the exact request bytes and answers Qdrant's response.
func (g *Gateway) relay(w http.ResponseWriter, r *http.Request, e *delegation, path string, body []byte) {
	status, header, response, err := g.forward(r.Context(), e, r.Method, path, r.URL.RawQuery, r.Header.Get("Content-Type"), body)
	if err != nil {
		backendFailure(w)
		return
	}
	writeResponse(w, status, header, response)
}

func writeResponse(w http.ResponseWriter, status int, header http.Header, response []byte) {
	if ct := header.Get("Content-Type"); ct != "" {
		w.Header().Set("Content-Type", ct)
	}
	w.WriteHeader(status)
	_, _ = w.Write(response)
}

// forward sends the exact request bytes to Qdrant (never the token). The call
// ends at the delegation's deadline, measured on the registry's clock.
// bounded is ctx ending at the delegation's deadline (the registry's clock):
// no outbound call of the gateway outlives the delegation.
func (g *Gateway) bounded(ctx context.Context, e *delegation) (context.Context, context.CancelFunc) {
	return context.WithTimeout(ctx, g.reg.remaining(e))
}

func (g *Gateway) forward(ctx context.Context, e *delegation, method, path, query, contentType string, body []byte) (int, http.Header, []byte, error) {
	ctx, cancel := g.bounded(ctx, e)
	defer cancel()
	target := *g.qdrantURL
	target.Path = g.qdrantURL.Path + path
	target.RawQuery = query
	req, err := http.NewRequestWithContext(ctx, method, target.String(), bytes.NewReader(body))
	if err != nil {
		return 0, nil, nil, err
	}
	if contentType != "" {
		req.Header.Set("Content-Type", contentType)
	}
	resp, err := g.client.Do(req)
	if err != nil {
		return 0, nil, nil, err
	}
	defer resp.Body.Close()
	response, err := io.ReadAll(io.LimitReader(resp.Body, maxRequestBytes+1))
	if err == nil && len(response) > maxRequestBytes {
		return 0, nil, nil, errors.New("qdrant response exceeds the limit")
	}
	return resp.StatusCode, resp.Header, response, err
}

// qdrantResult decodes Qdrant's {"result": ...} envelope.
func qdrantResult(response []byte) (any, bool) {
	d := json.NewDecoder(bytes.NewReader(response))
	d.UseNumber()
	var envelope map[string]any
	if d.Decode(&envelope) != nil {
		return nil, false
	}
	result, ok := envelope["result"]
	return result, ok
}

// serveChecked forwards an admitted read whose answer the filter does not
// scope by itself and checks every returned point before the worker sees it:
// a foreign point refuses the whole request (never filtered). documents
// applies the delegation's document restriction to the points (false for the
// visual-graph relation rows, which carry no doc_id, and for the dataset-scoped
// doc-meta shapes). after runs on an
// admitted 200 answer's result; a non-empty code it returns refuses the
// request instead.
func (g *Gateway) serveChecked(w http.ResponseWriter, r *http.Request, e *delegation, path string, body []byte, code string,
	documents bool, points func(result any) ([]any, bool), after func(result any) string) {
	status, header, response, err := g.forward(r.Context(), e, r.Method, path, r.URL.RawQuery, r.Header.Get("Content-Type"), body)
	if err != nil {
		backendFailure(w)
		return
	}
	if status == http.StatusOK {
		result, ok := qdrantResult(response)
		var list []any
		if ok {
			list, ok = points(result)
		}
		if !ok {
			backendFailure(w)
			return
		}
		if err := e.checkPoints(list, code, documents); err != nil {
			refuseHTTP(w, e, code)
			return
		}
		if after != nil {
			if refused := after(result); refused != "" {
				refuseHTTP(w, e, refused)
				return
			}
		}
	}
	writeResponse(w, status, header, response)
}

// serveNeighbours serves the by-id vision reads (S25: visual-graph neighbours
// and the answer path's group members; A4: patch grounding's late vectors): a
// point outside the delegation's datasets refuses the request; under a
// document restriction, a point of another document of a delegated dataset is
// removed from the answer, so the fork skips it as a point it could not fetch.
// The fork drops a cross-document neighbour itself since F-Q-16 (search.py
// _expand_visual_neighbors); the removal stays a second line.
func (g *Gateway) serveNeighbours(w http.ResponseWriter, r *http.Request, e *delegation, path string, body []byte) {
	status, header, response, err := g.forward(r.Context(), e, r.Method, path, r.URL.RawQuery, r.Header.Get("Content-Type"), body)
	if err != nil {
		backendFailure(w)
		return
	}
	if status != http.StatusOK {
		writeResponse(w, status, header, response)
		return
	}
	d := json.NewDecoder(bytes.NewReader(response))
	d.UseNumber()
	var envelope map[string]any
	if d.Decode(&envelope) != nil {
		backendFailure(w)
		return
	}
	points, ok := envelope["result"].([]any)
	if !ok {
		backendFailure(w)
		return
	}
	if err := e.checkPoints(points, RefusalNeighbour, false); err != nil {
		refuseHTTP(w, e, RefusalNeighbour)
		return
	}
	if e.docs == nil {
		writeResponse(w, status, header, response)
		return
	}
	kept := make([]any, 0, len(points))
	for _, item := range points {
		payload, _ := item.(map[string]any)["payload"].(map[string]any)
		doc, ok := payload["doc_id"].(string)
		if !ok {
			refuseHTTP(w, e, RefusalNeighbour)
			return
		}
		if _, ok := e.docs[doc]; ok {
			kept = append(kept, item)
		}
	}
	envelope["result"] = kept
	out, err := json.Marshal(envelope)
	if err != nil {
		backendFailure(w)
		return
	}
	writeResponse(w, status, header, out)
}

// serveScroll admits a first page in a recorded shape, or a continuation that
// is the first request plus exactly the offset this gateway returned on the
// previous page of that chain (q1a/continuation.md); it records each answer's
// next_page_offset. A first page restarts its chain: offsets of an earlier run
// are no longer admitted.
func (g *Gateway) serveScroll(w http.ResponseWriter, r *http.Request, e *delegation, kind collectionKind, collection, path string,
	body []byte, parsed any) {
	request, ok := parsed.(map[string]any)
	if !ok {
		refuseHTTP(w, e, RefusalBody)
		return
	}
	first := request
	offset, continuation := request["offset"]
	if continuation {
		first = make(map[string]any, len(request)-1)
		for key, value := range request {
			if key != "offset" {
				first[key] = value
			}
		}
	}
	shape, err := e.checkScroll(kind, first)
	if err != nil {
		refuseHTTP(w, e, refusalCode(err))
		return
	}
	chain, err := chainKey(collection, first)
	if err != nil {
		refuseHTTP(w, e, RefusalBody)
		return
	}
	var gen uint64
	if continuation {
		key, ok := offsetKey(offset)
		if ok {
			gen, ok = e.useOffset(chain, key)
		}
		if !ok {
			refuseHTTP(w, e, RefusalContinuation)
			return
		}
	} else if gen, ok = e.restartChain(chain); !ok {
		refuseHTTP(w, e, RefusalContinuation)
		return
	}
	e.admit(kindName(kind) + "_scroll")
	scrollPoints := func(result any) ([]any, bool) {
		page, ok := result.(map[string]any)
		if !ok {
			return nil, false
		}
		points, ok := page["points"].([]any)
		return points, ok
	}
	settled := false
	remember := func(result any) string {
		settled = true
		page, _ := result.(map[string]any)
		key := ""
		if next := page["next_page_offset"]; next != nil {
			if k, valid := offsetKey(next); valid {
				key = k
			}
		}
		e.settleChain(chain, gen, key)
		return ""
	}
	// Every page is checked: S21 carries no doc_id, so its answer is the only
	// place the delegation's documents can be enforced. S24's relation rows
	// have none (their documents are enforced on the names and on S25), and
	// the doc-meta pages (S27/S28) are scoped by dataset only.
	g.serveChecked(w, r, e, path, body, RefusalScroll, shape != shapeVisualGraph && kind != docMetaCollection, scrollPoints, remember)
	if !settled {
		// A failed or refused page ends its run without a continuation.
		e.settleChain(chain, gen, "")
	}
}

// chainKey identifies a scroll chain by the SHA-256 of its collection and the
// first request's canonical body, so a chain's state does not grow with the
// body.
func chainKey(collection string, first map[string]any) (string, error) {
	canonical, err := json.Marshal(first)
	if err != nil {
		return "", err
	}
	h := sha256.New()
	h.Write([]byte(collection))
	h.Write([]byte{0})
	h.Write(canonical)
	return string(h.Sum(nil)), nil
}

// offsetKey is the canonical JSON of a point id offset (UUID string or
// unsigned integer).
func offsetKey(offset any) (string, bool) {
	switch v := offset.(type) {
	case string:
		if v == "" {
			return "", false
		}
	case json.Number:
		if _, ok := limitValue(v); !ok {
			return "", false
		}
	default:
		return "", false
	}
	raw, err := json.Marshal(offset)
	return string(raw), err == nil
}

// restartChain starts a new run of chain for a first page (the fork's retry
// restarts a scroll at page 1, continuation.md rule 3): offsets of earlier
// runs are no longer admitted, and answers of their pages still in flight
// record nothing (rule 2). It reports false when chain would be one chain
// more than maxChains allows.
func (e *delegation) restartChain(chain string) (uint64, bool) {
	e.mu.Lock()
	defer e.mu.Unlock()
	if e.chains[chain] == nil && len(e.chains) >= maxChains {
		return 0, false
	}
	e.chainGen++
	e.chains[chain] = &chainRun{gen: e.chainGen, offsets: map[string]struct{}{}}
	return e.chainGen, true
}

// useOffset consumes an offset this gateway returned on the current run of
// chain and returns that run's generation.
func (e *delegation) useOffset(chain, key string) (uint64, bool) {
	e.mu.Lock()
	defer e.mu.Unlock()
	run := e.chains[chain]
	if run == nil {
		return 0, false
	}
	if _, ok := run.offsets[key]; !ok {
		return 0, false
	}
	delete(run.offsets, key)
	return run.gen, true
}

// settleChain records the answer of a page of run gen: its next_page_offset
// (key, "" for none) when gen is still chain's current run; a chain left
// without pending offsets is forgotten.
func (e *delegation) settleChain(chain string, gen uint64, key string) {
	e.mu.Lock()
	defer e.mu.Unlock()
	run := e.chains[chain]
	if run == nil || run.gen != gen {
		return // an answer of an earlier run
	}
	if key != "" {
		run.offsets[key] = struct{}{}
	}
	if len(run.offsets) == 0 {
		delete(e.chains, chain)
	}
}

// answerIndex answers the fork's _ensure_text_indexes PUT without forwarding
// it: success only when the live collection already has exactly that payload
// index (inventory S1, review F14).
func (g *Gateway) answerIndex(w http.ResponseWriter, ctx context.Context, e *delegation, kind collectionKind, collection string, body []byte) {
	if kind != textCollection {
		refuseHTTP(w, e, RefusalRoute)
		return
	}
	parsed, err := forkindex.StrictJSON(body)
	if err != nil {
		refuseHTTP(w, e, RefusalBody)
		return
	}
	index, err := requireKeys(parsed, []string{"field_name", "field_schema"})
	if err != nil || index["field_name"] != textIndexField {
		refuseHTTP(w, e, RefusalBody)
		return
	}
	schema, err := requireKeys(index["field_schema"], []string{"type", "tokenizer", "lowercase", "on_disk"})
	if err != nil {
		refuseHTTP(w, e, RefusalBody)
		return
	}
	e.admit("text_index")
	status, _, response, err := g.forward(ctx, e, http.MethodGet, collectionPrefix+collection, "", "", nil)
	if err != nil || status != http.StatusOK {
		backendFailure(w)
		return
	}
	info, ok := qdrantResult(response)
	if !ok {
		backendFailure(w)
		return
	}
	infoMap, _ := info.(map[string]any)
	payloadSchema, _ := infoMap["payload_schema"].(map[string]any)
	live, _ := payloadSchema[textIndexField].(map[string]any)
	if live == nil || live["data_type"] != "text" || !reflect.DeepEqual(live["params"], map[string]any(schema)) {
		refuseHTTP(w, e, RefusalIndexSchema)
		return
	}
	w.Header().Set("Content-Type", "application/json")
	_, _ = w.Write([]byte(`{"result":{"operation_id":0,"status":"completed"},"status":"ok","time":0}`))
}

// serveExists answers DocumentService.get_by_ids(ids).dicts() as plain
// existence of document rows: no scope filtering (review F23).
func (g *Gateway) serveExists(w http.ResponseWriter, r *http.Request, e *delegation, body []byte) {
	if r.Method != http.MethodPost {
		refuseHTTP(w, e, RefusalRoute)
		return
	}
	if r.URL.RawQuery != "" {
		refuseHTTP(w, e, RefusalQueryString)
		return
	}
	parsed, err := forkindex.StrictJSON(body)
	if err != nil {
		refuseHTTP(w, e, RefusalBody)
		return
	}
	request, err := requireKeys(parsed, []string{"ids"})
	if err != nil {
		refuseHTTP(w, e, RefusalBody)
		return
	}
	list, ok := request["ids"].([]any)
	if !ok || len(list) > maxExistsIDs {
		refuseHTTP(w, e, RefusalBody)
		return
	}
	ids := make([]string, 0, len(list))
	seen := map[string]struct{}{}
	for _, item := range list {
		id, ok := item.(string)
		if !ok {
			refuseHTTP(w, e, RefusalBody)
			return
		}
		if _, dup := seen[id]; !dup {
			seen[id] = struct{}{}
			ids = append(ids, id)
		}
	}
	e.admit("documents_exists")
	ctx, cancel := g.bounded(r.Context(), e)
	defer cancel()
	present := map[string]struct{}{}
	for start := 0; start < len(ids); start += existsBatch {
		end := min(start+existsBatch, len(ids))
		var found []string
		if err := g.reg.db.WithContext(ctx).Model(&entity.Document{}).Where("id IN ?", ids[start:end]).
			Pluck("id", &found).Error; err != nil {
			backendFailure(w)
			return
		}
		for _, id := range found {
			present[id] = struct{}{}
		}
	}
	exists := make([]string, 0, len(present))
	for _, id := range ids {
		if _, ok := present[id]; ok {
			exists = append(exists, id)
		}
	}
	out, _ := json.Marshal(map[string]any{"exists": exists})
	w.Header().Set("Content-Type", "application/json")
	_, _ = w.Write(out)
}

// serveObject serves one object of a delegated dataset's fork object
// inventory (multimodal rerank and answer images). A key the dataset's
// inventory does not list answers 404 without reading storage: an ordinary
// error, which the fork skips per image (s3c_design.md §2.4). When the
// delegation names documents, an inventoried object of another document is
// refused.
func (g *Gateway) serveObject(w http.ResponseWriter, r *http.Request, e *delegation, body []byte) {
	if r.Method != http.MethodGet || len(body) != 0 {
		refuseHTTP(w, e, RefusalRoute)
		return
	}
	values, err := url.ParseQuery(r.URL.RawQuery)
	if err != nil || len(values) != 2 || len(values["bucket"]) != 1 || len(values["key"]) != 1 {
		refuseHTTP(w, e, RefusalQueryString)
		return
	}
	bucket, key := values["bucket"][0], values["key"][0]
	if _, ok := e.kbs[bucket]; !ok || key == "" || g.objects == nil {
		refuseHTTP(w, e, RefusalObject)
		return
	}
	ctx, cancel := g.bounded(r.Context(), e)
	defer cancel()
	inventory := func() *gorm.DB {
		return g.reg.db.WithContext(ctx).Model(&entity.ForkObjectInventory{}).
			Where("kb_id = ? AND bucket = ? AND object_key = ?", bucket, bucket, key)
	}
	var count int64
	if err := inventory().Count(&count).Error; err != nil {
		backendFailure(w)
		return
	}
	if count == 0 {
		e.admit("object_missing")
		http.Error(w, "forkquery: object not inventoried", http.StatusNotFound)
		return
	}
	if e.Documents != nil {
		if err := inventory().Where("doc_id IN ?", e.Documents).Count(&count).Error; err != nil {
			backendFailure(w)
			return
		}
		if count == 0 {
			refuseHTTP(w, e, RefusalObject)
			return
		}
	}
	e.admit("object")
	data, err := g.objects(ctx, bucket, key)
	if err != nil || len(data) > forkindex.MaxObjectBytes {
		backendFailure(w)
		return
	}
	w.Header().Set("Content-Type", "application/octet-stream")
	_, _ = w.Write(data)
}
