// Package forkindex runs the fork's own Qdrant index path through Go: the
// index-mode sidecar's unchanged QdrantConnection uses this gateway as its
// Qdrant URL, and its text-lexical migration state and task checkpoints arrive
// here too. Go validates every request against one task attempt, executes the
// admitted mutations itself and journals them (rebase invariant L15). The
// sidecar has no Qdrant, SQL or object-store access of its own.
package forkindex

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"math"
	"math/big"
	"net/http"
	"net/url"
	"reflect"
	"regexp"
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
	"time"
	"unicode/utf8"

	"go.uber.org/zap"

	"ragflow/internal/common"
	"ragflow/internal/engine/qdrant"
	"ragflow/internal/pyvalue"
)

// Constants of the fork's rag/utils/qdrant_conn.py and text_lexical_migration.py.
const (
	StatePrefix       = "qdrant.text_lexical_migration."
	stateSource       = "qdrant_text_lexical_migration"
	stateDataType     = "json"
	denseVector       = "dense"
	sparseVector      = "sparse"
	textLexicalVector = "text_lexical"
	// textLexicalGenerationField is the payload marker the fork stamps with
	// every text_lexical write (text_lexical.py TEXT_LEXICAL_GENERATION_FIELD).
	textLexicalGenerationField = "text_lexical_generation_kwd"
	maxRequestBytes            = 64 << 20
)

// payloadIndexFields are the fields the fork indexes on ordinary collections:
// TEXT_INDEX_FIELDS and the text-lexical generation marker.
var payloadIndexFields = map[string]struct{}{"content_with_weight": {}, "text_lexical_generation_kwd": {}}

// StateRow is one system_settings row of migration state.
type StateRow struct {
	Name, Value, Source, DataType string
}

// StateStore is the Go writer of system_settings migration rows. Insert must
// fail on an existing name; Update of a missing name is a no-op, as in the fork.
type StateStore interface {
	Get(ctx context.Context, name string) ([]StateRow, error)
	Insert(ctx context.Context, row StateRow) error
	Update(ctx context.Context, row StateRow) error
	Delete(ctx context.Context, name string) error
}

// TaskCheckpoint stores a task's chunk_ids checkpoint. A nil value is SQL NULL.
type TaskCheckpoint interface {
	ChunkIDs(ctx context.Context, taskID string) (*string, error)
	SetChunkIDs(ctx context.Context, taskID string, chunkIDs *string) error
}

// ObjectRemover deletes one stored object.
type ObjectRemover func(ctx context.Context, bucket, key string) error

// Chunk is what the gateway needs of one canonical row.
type Chunk struct {
	ID string `json:"id"`
	// AvailableInt is the row's own available_int (a JSON number), or empty.
	AvailableInt string `json:"available_int,omitempty"`
	// Compiled marks a compiled product (compile_kwd), which the fork's
	// availability stamp skips.
	Compiled bool `json:"compiled,omitempty"`
	// SourceBlocks is the raw JSON text of the row's source_blocks_json value
	// (a JSON string holding JSON text, a JSON array, or anything else); it
	// derives the range's structural vision unit ids.
	SourceBlocks json.RawMessage `json:"source_blocks,omitempty"`
	// ImgID and DisplayImgID are the row's own image references; a region
	// vision unit reuses exactly these.
	ImgID        string `json:"img_id,omitempty"`
	DisplayImgID string `json:"display_img_id,omitempty"`
	// RegionPage is the page the fork gives the chunk's region unit (its first
	// page_num_int entry, else its first position's page), or 0 when the row
	// yields none.
	RegionPage int `json:"region_page,omitempty"`
}

// Attempt is the trusted scope of one index attempt, built by the coordinator.
type Attempt struct {
	// TenantID is the tenant Go derived Collection from; the vision
	// collection names come from it (qdrant.VisionName).
	TenantID   string `json:"tenant_id"`
	Collection string `json:"collection"` // ragflow_<tenant>, derived by Go
	KBID       string `json:"kb_id"`
	DocID      string `json:"doc_id"`
	TaskID     string `json:"task_id"`
	DocEnabled bool   `json:"doc_enabled"`
	// Chunks are the canonical rows admitted for this attempt.
	Chunks []Chunk `json:"chunks"`
	// Objects are the (bucket, key) objects this attempt may delete on the
	// fork's insertion rollback.
	Objects [][2]string `json:"objects"`

	// VisionCollection is the dataset's vision collection of VisionGeneration
	// (qdrant.VisionName), derived by Go, or "" when the range has no vision.
	// It is the only vision collection admitted.
	VisionCollection string `json:"vision_collection,omitempty"`
	// VisionGeneration is the dataset's vision generation the attempt's run
	// read (P-RC267 D2): every vision collection name of the attempt is of
	// this generation. An attempt that names none carries 0.
	VisionGeneration int32 `json:"vision_generation"`
	// FromPage and ToPage are the range as the fork's task carries it: 0-based
	// from, so the pages are (FromPage, ToPage] counted from 1.
	FromPage int `json:"from_page,omitempty"`
	ToPage   int `json:"to_page,omitempty"`
	// PageUnits is whether the fork renders a page unit per page of the range
	// (a PDF or VISUAL document). Without page units the range is the fork's
	// non-PDF sentinel: no page-unit ids and no span bound, region and
	// structural units only.
	PageUnits bool `json:"page_units,omitempty"`
	// ObjectKeys are the canonical objects (bucket, key) the sidecar may read.
	// Objects stays the set the fork's rollback may delete.
	ObjectKeys [][2]string `json:"object_keys,omitempty"`
	// VisionSettings is the create-time snapshot of exactly the keys in
	// visionSettingKeys, required when VisionCollection is set.
	VisionSettings map[string]string `json:"vision_settings,omitempty"`

	// Chat is the tenant chat model of a range that builds a TOC, nil otherwise.
	// Only such an attempt may use the LLM cache route.
	Chat *ChatModel `json:"chat,omitempty"`

	// Enrichment makes this an artifact-enrichment attempt (enrichment.go): no
	// canonical chunks, objects or chat model; the group, stamp, delete, panel,
	// version and decisions writes of the fork's enrichment run instead.
	Enrichment *EnrichmentAttempt `json:"enrichment,omitempty"`

	// VisualGraph makes this a dataset visual-graph build attempt
	// (visualgraph.go): no document, canonical chunks, objects or vision writes;
	// TaskID is the build row. The graph rows' upsert and delete run instead.
	VisualGraph *VisualGraphAttempt `json:"visual_graph,omitempty"`

	// Abstain makes this the dataset-scoped attempt of the abstain A/B
	// (wp9_u11_design.md §3.5): no document, chunks, objects, chat model,
	// enrichment, visual graph or vision; it admits GET /objects/get and GET
	// /objects/exists of ObjectKeys and nothing else.
	Abstain bool `json:"abstain,omitempty"`
}

// Gateway serves one attempt. It is safe for concurrent requests.
type Gateway struct {
	attempt   Attempt
	qdrantURL *url.URL
	client    *http.Client
	state     StateStore
	tasks     TaskCheckpoint
	remove    ObjectRemover
	canceled  func() bool

	chunks     map[string]Chunk  // by canonical chunk id
	pointIDs   map[string]string // storage id (normalised) -> canonical chunk id
	objects    map[[2]string]struct{}
	objectKeys map[[2]string]struct{}
	stateName  string

	// units are the range's vision unit ids by kind; unitByStorage maps a
	// vision point's storage id to its unit id. Both are nil without vision.
	units         visionUnitSet
	unitByStorage map[string]string

	// PutObject stores one object (the coordinator inventories it first and is
	// idempotent per key) and GetObject reads one; nil refuses the route.
	PutObject func(ctx context.Context, bucket, key string, body []byte) error
	GetObject func(ctx context.Context, bucket, key string) ([]byte, error)
	// VisionSettings records or checks the create-time vision settings
	// snapshot; the gateway calls it right before it forwards a vision create
	// and before each vision upsert. nil refuses both.
	VisionSettings func(ctx context.Context, snapshot map[string]string) error

	// LLMCacheGet and LLMCacheSet are the shared LLM cache (Kvrocks); the gateway
	// passes them the namespaced key. A missing value reads as "". nil refuses
	// the route. The coordinator sets them like PutObject.
	LLMCacheGet func(ctx context.Context, key string) (string, error)
	LLMCacheSet func(ctx context.Context, key, value string, ttl time.Duration) error

	// Status, when set, reads the document's status ("1" enabled, "0"
	// disabled) live. The fork reads it when an insert starts
	// (_apply_document_availability); the sidecar asks /document/status at
	// that moment, and inserts are validated against the value it got. Without
	// it the attempt's DocEnabled is served.
	Status func(ctx context.Context) (string, error)
	// Shared marks an index call that holds the tenant lock shared (rebase
	// invariant L26): other index calls of the collection run beside it, so
	// it changes no schema. A payload-index PUT is answered without forwarding
	// when the live collection already has that index; every other schema
	// mutation is refused with ErrSharedSchemaMutation.
	Shared bool
	// docEnabled is the availability the fork stamped rows with: the last
	// status served to the sidecar.
	docEnabled atomic.Bool

	// The enrichment routes of an Enrichment attempt; each nil refuses its route.
	// Document reads the live document behind /enrichment/document and the stamp;
	// WriteVersion writes the stamp column after the gateway's checks and returns
	// the rows changed; LeaseAlive reports the document's run lease; Decisions is
	// the VLM decisions store; ObjectExists answers /objects/exists for ObjectKeys.
	Document     func(ctx context.Context) (EnrichmentDocument, error)
	WriteVersion func(ctx context.Context, version string) (int64, error)
	LeaseAlive   func() bool
	Decisions    DecisionStore
	ObjectExists func(ctx context.Context, bucket, key string) (bool, error)
	// textChunks and visionPoints are the external ids of an Enrichment attempt;
	// textStorage the storage ids of textChunks; visionReadName the dataset's
	// vision collection, admitted for reads even when the attempt has none.
	textChunks     map[string]struct{}
	textStorage    map[string]struct{}
	visionPoints   map[string]struct{}
	visionReadName string

	// vgDocuments and vgVisionReads are a VisualGraph attempt's dataset
	// documents and its readable vision collections; vgMutated and
	// vgSuperseded back Mutated and Superseded.
	vgDocuments   map[string]struct{}
	vgVisionReads map[string]struct{}
	vgMutated     atomic.Bool
	vgSuperseded  atomic.Bool

	// OnForward, when set, receives every forwarded mutation's exact request
	// and response status (audit evidence), including compensation.
	OnForward func(method, path, query string, body []byte, status int)

	// stopping and inflight let Stop wait for every admitted mutation, so
	// compensation never races a write that is still being forwarded.
	stateMu  sync.Mutex
	stopping bool
	inflight sync.WaitGroup

	mu           sync.Mutex
	written      map[journalKey]struct{} // (collection, storage id) possibly written, journalled before forwarding
	putJournal   map[[2]string]struct{}  // objects an /objects/put may have stored (journalled before the put)
	putStored    map[[2]string]struct{}  // objects whose put succeeded
	firstRefusal *Refusal
	// sharedRefusal is the first ErrSharedSchemaMutation refusal.
	sharedRefusal *Refusal
	// firstBackend is the text of the first backend failure of a check (502):
	// not a refusal, kept so the failure is not lost behind the sidecar's code;
	// firstBackendResource is the resource it failed on (ResourceStore or
	// ResourceObjects).
	firstBackend         string
	firstBackendResource string
	// resources is an enrichment attempt's journal of resource calls
	// (resource.go), guarded by mu.
	resources     resourceJournal
	checkpointSet bool
	checkpointWas *string
	// cacheNamespace prefixes the attempt's cache keys; cacheMisses are the keys
	// that missed on a GET of this attempt; cacheRefusals counts the cache
	// route's failures by reason, apart from firstRefusal (all guarded by mu).
	cacheNamespace string
	cacheMisses    map[string]struct{}
	cacheRefusals  map[string]int
	// cacheValueLimit is the largest answer the cache route stores.
	cacheValueLimit int
	// toc is the attempt's TOC step (guarded by mu); empty without a chat model.
	toc tocState
	// textPoints maps every canonical text point an upsert wrote (Qdrant
	// answered 2xx; normalised storage id) to whether its last such write
	// carried no vectors (guarded by mu); Stop logs the count once per attempt.
	textPoints       map[string]bool
	textPointsLogged bool
	// stamp is the version the stamp route wrote, "" until then (guarded by mu).
	stamp string
}

// New builds a gateway. canceled reports a cancelled or superseded attempt;
// mutations are refused once it returns true.
func New(attempt Attempt, qdrantURL string, client *http.Client, state StateStore, tasks TaskCheckpoint,
	remove ObjectRemover, canceled func() bool) (*Gateway, error) {
	base, err := url.Parse(strings.TrimRight(qdrantURL, "/"))
	if err != nil || base.Scheme == "" || base.Host == "" {
		return nil, errors.New("forkindex: invalid Qdrant URL")
	}
	// A visual-graph or abstain attempt is scoped to a dataset, never to a document.
	if !ordinaryCollection(attempt.Collection) || attempt.TenantID == "" || attempt.Collection != "ragflow_"+attempt.TenantID ||
		attempt.KBID == "" || attempt.TaskID == "" ||
		(attempt.DocID == "") != (attempt.VisualGraph != nil || attempt.Abstain) {
		return nil, errors.New("forkindex: invalid attempt scope")
	}
	if attempt.Abstain && (attempt.Enrichment != nil || attempt.VisualGraph != nil || len(attempt.Chunks) != 0 ||
		len(attempt.Objects) != 0 || attempt.Chat != nil || attempt.VisionCollection != "" || attempt.VisionSettings != nil) {
		return nil, errors.New("forkindex: an abstain attempt carries no enrichment, visual graph, chunks, objects, chat model or vision")
	}
	if len(StatePrefix)+len(attempt.Collection) > 128 {
		return nil, errors.New("forkindex: collection name too long for migration state")
	}
	if canceled == nil {
		canceled = func() bool { return false }
	}
	g := &Gateway{attempt: attempt, qdrantURL: base, client: client, state: state, tasks: tasks, remove: remove,
		canceled: canceled, chunks: map[string]Chunk{}, pointIDs: map[string]string{}, objects: map[[2]string]struct{}{},
		objectKeys: map[[2]string]struct{}{}, stateName: StatePrefix + attempt.Collection, written: map[journalKey]struct{}{},
		putJournal: map[[2]string]struct{}{}, putStored: map[[2]string]struct{}{}, cacheMisses: map[string]struct{}{}, cacheRefusals: map[string]int{}, cacheValueLimit: maxRequestBytes}
	for _, chunk := range attempt.Chunks {
		storage, err := qdrant.StorageID(chunk.ID)
		if err != nil {
			return nil, fmt.Errorf("forkindex: chunk id %q: %w", chunk.ID, err)
		}
		g.chunks[chunk.ID] = chunk
		g.pointIDs[pointKey(storage)] = chunk.ID
	}
	for _, object := range attempt.Objects {
		g.objects[object] = struct{}{}
	}
	for _, object := range attempt.ObjectKeys {
		// An abstain attempt reads crops of its own dataset only (the request's
		// bucket rule, held here too).
		if attempt.Abstain && object[0] != attempt.KBID {
			return nil, fmt.Errorf("forkindex: abstain object %s/%s is outside the dataset's bucket", object[0], object[1])
		}
		g.objectKeys[object] = struct{}{}
	}
	if attempt.Chat != nil {
		namespace, ok := llmCacheNamespace(attempt.Chat.Mode)
		if !ok || attempt.Chat.Name == "" || attempt.Chat.InputLimit <= 0 {
			return nil, errors.New("forkindex: invalid chat model")
		}
		g.cacheNamespace = namespace
	}
	if attempt.Enrichment != nil {
		if err := g.initEnrichment(); err != nil {
			return nil, err
		}
	}
	if attempt.VisualGraph != nil {
		if err := g.initVisualGraph(); err != nil {
			return nil, err
		}
	}
	if attempt.VisionCollection != "" {
		if err := g.initVision(); err != nil {
			return nil, err
		}
	}
	g.docEnabled.Store(attempt.DocEnabled)
	return g, nil
}

// beginMutation admits one mutation unless the attempt is cancelled or
// stopping; the caller must call endMutation when the mutation is complete.
func (g *Gateway) beginMutation() bool {
	g.stateMu.Lock()
	defer g.stateMu.Unlock()
	if g.stopping || g.canceled() {
		return false
	}
	g.inflight.Add(1)
	return true
}

func (g *Gateway) endMutation() { g.inflight.Done() }

// Stop refuses new mutations and waits for admitted ones to finish. It returns
// an error if they do not finish before ctx ends; compensation is then unsafe.
func (g *Gateway) Stop(ctx context.Context) error {
	g.stateMu.Lock()
	g.stopping = true
	g.stateMu.Unlock()
	done := make(chan struct{})
	go func() {
		g.inflight.Wait()
		close(done)
	}()
	select {
	case <-done:
		g.logTextPoints()
		return nil
	case <-ctx.Done():
		g.logTextPoints()
		return errors.New("forkindex: mutations still in flight")
	}
}

// logTextPoints writes the attempt's one line counting the canonical text
// points written without text similarity vectors (rows without evidence text,
// plan Q3); later calls write nothing.
func (g *Gateway) logTextPoints() {
	g.mu.Lock()
	if g.textPointsLogged {
		g.mu.Unlock()
		return
	}
	g.textPointsLogged = true
	vectorless := 0
	for _, none := range g.textPoints {
		if none {
			vectorless++
		}
	}
	total := len(g.textPoints)
	g.mu.Unlock()
	common.Info("fork index: canonical text points without text similarity vectors", zap.String("task_id", g.attempt.TaskID),
		zap.String("doc_id", g.attempt.DocID), zap.Int("vectorless", vectorless), zap.Int("text_points", total))
}

// ordinaryCollection rejects the fork's vision and metadata collections, whose
// point construction differs (qdrant_conn.py:107-112), and any name that
// would add a path segment to the forwarded URL.
func ordinaryCollection(name string) bool {
	return qdrant.TextCollection(name) && !strings.Contains(name, "/")
}

func (g *Gateway) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	// A dry-run enrichment attempt admits the read allow-list and nothing else,
	// before any route or check runs: the one choke for every writer below.
	if e := g.attempt.Enrichment; e != nil && e.DryRun && !dryRunRead(r.Method, r.URL.Path) {
		g.refuse(w, http.StatusForbidden, "dry run admits reads only: "+r.Method+" "+r.URL.Path)
		return
	}
	// An abstain attempt admits its two object reads and nothing else, before
	// any route.
	if g.attempt.Abstain && !(r.Method == http.MethodGet && (r.URL.Path == "/objects/get" || r.URL.Path == "/objects/exists")) {
		g.refuse(w, http.StatusForbidden, "abstain attempt admits object reads only: "+r.Method+" "+r.URL.Path)
		return
	}
	if g.attempt.VisualGraph != nil && !visualGraphPath(r.URL.Path) {
		g.refuse(w, http.StatusForbidden, "route not admitted on a visual-graph attempt: "+r.URL.Path)
		return
	}
	switch {
	case strings.HasPrefix(r.URL.Path, "/qdrant/") || r.URL.Path == "/qdrant":
		g.serveQdrant(w, r)
	case strings.HasPrefix(r.URL.Path, "/state/"):
		g.serveState(w, r)
	case r.URL.Path == "/task/chunk_ids":
		g.serveCheckpoint(w, r)
	case r.URL.Path == "/objects/delete":
		g.serveObjectDelete(w, r)
	case r.URL.Path == "/objects/get":
		g.serveObjectGet(w, r)
	case r.URL.Path == "/objects/put":
		g.serveObjectPut(w, r)
	case r.URL.Path == "/objects/exists":
		g.serveObjectExists(w, r)
	case r.URL.Path == "/llm_cache":
		g.serveLLMCache(w, r)
	case r.URL.Path == "/document/status":
		g.serveDocumentStatus(w, r)
	case strings.HasPrefix(r.URL.Path, "/enrichment/"):
		g.serveEnrichment(w, r)
	case strings.HasPrefix(r.URL.Path, "/vg-lease/"):
		g.serveVisualGraphLease(w, r)
	default:
		g.refuse(w, http.StatusNotFound, "unknown endpoint")
	}
}

// Refusal is the first request an attempt's gateway refused as not admitted.
// Reason names the check; Err, when the refusal came from a typed check (for
// example a vision settings mismatch), is that error and stays reachable
// through errors.Is and errors.As. The text carries ids, setting names and
// values, never document text or secrets.
type Refusal struct {
	Status int
	Reason string
	Err    error
}

func (r *Refusal) Error() string { return "gateway refused: " + r.Reason }

func (r *Refusal) Unwrap() error { return r.Err }

// Refusal returns the attempt's first refusal, or nil.
func (g *Gateway) Refusal() error {
	g.mu.Lock()
	defer g.mu.Unlock()
	if g.firstRefusal == nil {
		return nil
	}
	return g.firstRefusal
}

// ErrSharedSchemaMutation refuses a schema step of an index call that holds
// the tenant lock shared. The range fails and is re-run; a collection that
// still needs the step is then held exclusive.
var ErrSharedSchemaMutation = errors.New("schema step under a shared index lock; re-run the range (lab refusal fork_index_shared_schema)")

// SharedRefusal returns the attempt's first ErrSharedSchemaMutation refusal,
// or nil, whichever refusal came first.
func (g *Gateway) SharedRefusal() error {
	g.mu.Lock()
	defer g.mu.Unlock()
	if g.sharedRefusal == nil {
		return nil
	}
	return g.sharedRefusal
}

// refuseShared refuses a schema step under a shared hold with
// ErrSharedSchemaMutation.
func (g *Gateway) refuseShared(w http.ResponseWriter, step string) {
	err := fmt.Errorf("%w: %s", ErrSharedSchemaMutation, step)
	refusal := &Refusal{Status: http.StatusForbidden, Reason: capReason(err.Error()), Err: err}
	g.mu.Lock()
	if g.firstRefusal == nil {
		g.firstRefusal = refusal
	}
	if g.sharedRefusal == nil {
		g.sharedRefusal = refusal
	}
	g.mu.Unlock()
	http.Error(w, "forkindex: "+err.Error(), http.StatusForbidden)
}

// maxRefusalReason bounds a recorded reason in bytes.
const maxRefusalReason = 256

// Verdict marks err as a verdict about the request (for example a vision
// settings mismatch), as opposed to a backend failure. Only a verdict keeps
// its error chain in a Refusal; the chain stays reachable through errors.Is
// and errors.As.
func Verdict(err error) error {
	if err == nil {
		return nil
	}
	return &verdictError{err}
}

type verdictError struct{ err error }

func (e *verdictError) Error() string { return e.err.Error() }
func (e *verdictError) Unwrap() error { return e.err }

// backendError is a failure of a backend behind a gateway check. Its text is
// flattened so no context error chain can leak out of the gateway.
type backendError struct{ msg string }

func (e *backendError) Error() string { return e.msg }

// capReason bounds reason to maxRefusalReason bytes without splitting a rune.
func capReason(reason string) string {
	if len(reason) <= maxRefusalReason {
		return reason
	}
	cut := maxRefusalReason
	for cut > 0 && !utf8.RuneStart(reason[cut]) {
		cut--
	}
	return reason[:cut]
}

// record keeps the first admission refusal (forbidden, method, size, unknown
// endpoint); a cancelled attempt or a failing backend is not a refusal of the
// request. It takes g.mu, so callers must not hold it; the status filter keeps
// the 500 that serveCheckpoint serves under g.mu away from the lock.
func (g *Gateway) record(status int, reason string, err error) {
	switch status {
	case http.StatusForbidden, http.StatusMethodNotAllowed, http.StatusRequestEntityTooLarge, http.StatusNotFound:
	default:
		return
	}
	g.mu.Lock()
	defer g.mu.Unlock()
	if g.firstRefusal == nil {
		g.firstRefusal = &Refusal{Status: status, Reason: capReason(reason), Err: err}
	}
}

// recordBackend keeps the first backend failure's text and the resource it
// failed on (ResourceStore or ResourceObjects). It takes g.mu, so callers must
// not hold it.
func (g *Gateway) recordBackend(resource, text string) {
	g.mu.Lock()
	defer g.mu.Unlock()
	if g.firstBackend == "" {
		g.firstBackend, g.firstBackendResource = capReason(text), resource
	}
}

// BackendFailure is the text of the attempt's first backend failure in a
// gateway check, or "". It is text only: no error chain crosses.
func (g *Gateway) BackendFailure() string {
	g.mu.Lock()
	defer g.mu.Unlock()
	return g.firstBackend
}

// BackendResource is the resource of the attempt's first backend failure
// (ResourceStore or ResourceObjects), "" without one.
func (g *Gateway) BackendResource() string {
	g.mu.Lock()
	defer g.mu.Unlock()
	return g.firstBackendResource
}

func (g *Gateway) refuse(w http.ResponseWriter, status int, reason string) {
	g.record(status, reason, nil)
	http.Error(w, "forkindex: "+reason, status)
}

// refuseErr refuses with err's text. Only a Verdict keeps its chain in the
// recorded refusal; any other error is recorded as text.
func (g *Gateway) refuseErr(w http.ResponseWriter, status int, err error) {
	var verdict *verdictError
	if errors.As(err, &verdict) {
		g.record(status, err.Error(), err)
	} else {
		g.record(status, err.Error(), nil)
	}
	http.Error(w, "forkindex: "+err.Error(), status)
}

type route struct {
	method   string
	pattern  *regexp.Regexp
	mutation bool
	// enrichment marks a route admitted on an Enrichment attempt only.
	enrichment bool
	// visualGraph marks a route admitted on a VisualGraph attempt only.
	visualGraph bool
	check       func(g *Gateway, ctx context.Context, body any, m []string) error
	// vgCheck replaces check on a VisualGraph attempt; a route without one keeps
	// check (the schema routes). pointWrite marks the graph-row writes.
	vgCheck    func(g *Gateway, ctx context.Context, body any, m []string) error
	pointWrite bool
	// visionCheck judges the same request on the attempt's vision collection;
	// a mutation without one is refused there. Reads are admitted on both.
	visionCheck func(g *Gateway, ctx context.Context, body any, m []string) error
	// visionSettings marks the vision requests that need the create-time
	// settings record-or-check right before they are forwarded.
	visionSettings bool
	// settingsBeforeBody runs the settings check before the body check. It is set
	// for upserts, whose check only compares (the collection exists), so a
	// refused or failed settings check leaves no evidence of the body behind;
	// a create keeps the body check first, so a refused create records nothing.
	settingsBeforeBody bool
	// schema marks a collection schema mutation, which a Shared attempt never
	// forwards; ensure marks the payload-index PUT it answers when the live
	// index matches.
	schema, ensure bool
}

// routes is the admitted Qdrant REST surface of the fork's create_idx and
// insert path (qdrant_client 1.18 REST), with its insertion rollback, and of
// the enrichment run's retrieve and field-scoped payload writes. Every
// mutation body is checked against the shapes the fork sends.
var routes = []route{
	{method: http.MethodGet, pattern: regexp.MustCompile(`^/$`)},
	{method: http.MethodGet, pattern: regexp.MustCompile(`^/collections/([^/]+)/exists$`)},
	{method: http.MethodGet, pattern: regexp.MustCompile(`^/collections/([^/]+)$`)},
	{method: http.MethodPut, pattern: regexp.MustCompile(`^/collections/([^/]+)$`), mutation: true, check: checkCreate,
		visionCheck: (*Gateway).checkVisionCreate, visionSettings: true, schema: true},
	{method: http.MethodPatch, pattern: regexp.MustCompile(`^/collections/([^/]+)$`), mutation: true, check: checkSparsePatch,
		visionCheck: checkVisionSparsePatch, schema: true},
	{method: http.MethodPut, pattern: regexp.MustCompile(`^/collections/([^/]+)/index$`), mutation: true, check: checkPayloadIndex,
		visionCheck: checkVisionPayloadIndex, schema: true, ensure: true},
	{method: http.MethodPut, pattern: regexp.MustCompile(`^/collections/([^/]+)/vectors/([^/]+)$`), mutation: true, check: checkVectorName,
		schema: true},
	{method: http.MethodPut, pattern: regexp.MustCompile(`^/collections/([^/]+)/points$`), mutation: true, check: (*Gateway).checkUpsert,
		visionCheck: (*Gateway).checkVisionUpsert, visionSettings: true, settingsBeforeBody: true,
		vgCheck: (*Gateway).checkVisualGraphUpsert, pointWrite: true},
	{method: http.MethodPost, pattern: regexp.MustCompile(`^/collections/([^/]+)/points/count$`)},
	{method: http.MethodPost, pattern: regexp.MustCompile(`^/collections/([^/]+)/points/scroll$`)},
	{method: http.MethodPost, pattern: regexp.MustCompile(`^/collections/([^/]+)/points/delete$`), mutation: true,
		check: (*Gateway).checkDelete, visionCheck: (*Gateway).checkDelete,
		vgCheck: (*Gateway).checkVisualGraphDelete, pointWrite: true},
	// The visual-graph build's batched kNN reads (query_batch_points).
	{method: http.MethodPost, pattern: regexp.MustCompile(`^/collections/([^/]+)/points/query/batch$`), visualGraph: true},
	// The enrichment run's retrieve (a read on both collections, unscoped like
	// scroll) and its member stamps on the text collection only.
	{method: http.MethodPost, pattern: regexp.MustCompile(`^/collections/([^/]+)/points$`), enrichment: true},
	{method: http.MethodPost, pattern: regexp.MustCompile(`^/collections/([^/]+)/points/payload$`), mutation: true,
		enrichment: true, check: (*Gateway).checkPayloadSet},
	{method: http.MethodPost, pattern: regexp.MustCompile(`^/collections/([^/]+)/points/payload/delete$`), mutation: true,
		enrichment: true, check: (*Gateway).checkPayloadDelete},
}

// The exact parameter values the fork sends (qdrant_conn.py
// _sparse_vector_params, _text_index_params, _ensure_text_lexical_marker_index,
// text_lexical_migration.ensure_schema). Values, not only keys, are checked: a
// different modifier or index type would change the whole tenant collection.
var (
	forkSparseParams     = map[string]any{"index": map[string]any{"on_disk": true}, "modifier": "idf"}
	forkSparseNameConfig = map[string]any{"sparse": map[string]any{"modifier": "idf"}}
	forkTextTokenizers   = map[string]struct{}{"prefix": {}, "whitespace": {}, "word": {}, "multilingual": {}}
)

// checkSparseParams admits the fork's sparse params for its two sparse names;
// requireBoth demands both (collection create).
func checkSparseParams(value any, requireBoth bool) error {
	vectors, err := StrictObject(value, sparseVector, textLexicalVector)
	if err != nil || len(vectors) == 0 || (requireBoth && len(vectors) != 2) {
		return errors.New("sparse vectors must be the fork's sparse and text_lexical")
	}
	for _, params := range vectors {
		if !reflect.DeepEqual(params, forkSparseParams) {
			return errors.New("sparse vector params differ from the fork's")
		}
	}
	return nil
}

// checkCreate admits the fork's create_idx body exactly: one dense cosine
// vector of positive size, both sparse vectors, on-disk payload.
func checkCreate(_ *Gateway, _ context.Context, body any, _ []string) error {
	create, err := StrictObject(body, "vectors", "sparse_vectors", "on_disk_payload")
	if err != nil || create["on_disk_payload"] != true || len(create) != 3 {
		return errors.New("collection create differs from the fork's")
	}
	vectors, err := StrictObject(create["vectors"], denseVector)
	if err != nil || len(vectors) != 1 {
		return errors.New("collection must define only the dense vector")
	}
	dense, err := StrictObject(vectors[denseVector], "size", "distance")
	if err != nil || dense["distance"] != "Cosine" || len(dense) != 2 {
		return errors.New("dense vector must be the fork's single cosine vector")
	}
	if size, ok := dense["size"].(json.Number); !ok || !positiveInteger(size) {
		return errors.New("dense vector size must be a positive integer")
	}
	return checkSparseParams(create["sparse_vectors"], true)
}

func positiveInteger(n json.Number) bool {
	v, err := n.Int64()
	return err == nil && v > 0
}

// checkSparsePatch admits the fork's update_collection calls, which only set
// sparse-vector params (_ensure_sparse_schema, ensure_schema).
func checkSparsePatch(_ *Gateway, _ context.Context, body any, _ []string) error {
	patch, err := StrictObject(body, "sparse_vectors")
	if err != nil || len(patch) != 1 {
		return errors.New("collection update differs from the fork's")
	}
	return checkSparseParams(patch["sparse_vectors"], false)
}

// The filter payload indexes create_idx makes on a new collection (inv-200,
// qdrant_conn.py TEXT_FILTER_INDEX_FIELDS and VISION_FILTER_INDEX_FIELDS,
// ensure_filter_indexes), field name to the PayloadSchemaType value
// qdrant_client sends.
var (
	textFilterIndexes = map[string]string{"kb_id": "keyword", "doc_id": "keyword", "available_int": "integer",
		"artifact_group_kind": "keyword", "navigation_kind_kwd": "keyword", "compile_kwd": "keyword",
		"knowledge_graph_kwd": "keyword",
		// RC-40 (inv-209): the owner fields the fork's failed-parse cleanup scrolls on.
		"source_doc_ids": "keyword", "source_id": "keyword", "doc_ids_kwd": "keyword"}
	visionFilterIndexes = map[string]string{"kb_id": "keyword", "doc_id": "keyword", "available_int": "integer",
		"artifact_group_kind": "keyword", "navigation_kind_kwd": "keyword", "vision_context_only_b": "bool"}
)

// checkFilterIndex admits one of the filter payload indexes with its exact
// schema; known is false for a field outside the set.
func checkFilterIndex(index map[string]any, fields map[string]string) (known bool, err error) {
	name, _ := index["field_name"].(string)
	schema, known := fields[name]
	if !known {
		return false, nil
	}
	if index["field_schema"] != schema {
		return true, fmt.Errorf("filter index on %s must be %s", name, schema)
	}
	return true, nil
}

// checkVisionPayloadIndex admits the vision collection's filter payload
// indexes (inv-200) and nothing else.
func checkVisionPayloadIndex(_ *Gateway, _ context.Context, body any, _ []string) error {
	index, err := StrictObject(body, "field_name", "field_schema")
	if err != nil || len(index) != 2 {
		return errors.New("payload index differs from the fork's")
	}
	if known, err := checkFilterIndex(index, visionFilterIndexes); !known || err != nil {
		if err == nil {
			err = errors.New("payload index on a field the fork does not index")
		}
		return err
	}
	return nil
}

// checkPayloadIndex admits the fork's text payload indexes with their exact
// schemas: the generation marker, the text index and the filter indexes
// (inv-200).
func checkPayloadIndex(_ *Gateway, _ context.Context, body any, _ []string) error {
	index, err := StrictObject(body, "field_name", "field_schema")
	if err != nil || len(index) != 2 {
		return errors.New("payload index differs from the fork's")
	}
	if known, err := checkFilterIndex(index, textFilterIndexes); known {
		return err
	}
	switch index["field_name"] {
	case "text_lexical_generation_kwd":
		if index["field_schema"] != "keyword" {
			return errors.New("generation marker index must be keyword")
		}
	case "content_with_weight":
		schema, err := StrictObject(index["field_schema"], "type", "tokenizer", "lowercase", "on_disk")
		tokenizer, _ := schema["tokenizer"].(string)
		_, known := forkTextTokenizers[tokenizer]
		if err != nil || len(schema) != 4 || schema["type"] != "text" || !known || schema["lowercase"] != true || schema["on_disk"] != true {
			return errors.New("text index differs from the fork's")
		}
	default:
		return errors.New("payload index on a field the fork does not index")
	}
	return nil
}

// answerEnsure answers the fork's payload-index PUT of a Shared attempt
// without forwarding it (as forkquery's answerIndex): success only when the
// live collection at collectionPath already has that field with the identical
// schema; any other answer is the shared-schema refusal.
func (g *Gateway) answerEnsure(w http.ResponseWriter, ctx context.Context, collectionPath string, body any) {
	index, _ := body.(map[string]any)
	field, _ := index["field_name"].(string)
	status, _, response, err := g.forward(ctx, http.MethodGet, collectionPath, "", "", nil)
	if err != nil || status != http.StatusOK {
		g.recordBackend(ResourceStore, fmt.Sprintf("payload index %s: collection read failed (status %d)", field, status))
		g.refuse(w, http.StatusBadGateway, "qdrant unavailable")
		return
	}
	info, err := StrictJSON(response)
	if err != nil {
		g.recordBackend(ResourceStore, "payload index "+field+": collection info is not strict JSON")
		g.refuse(w, http.StatusBadGateway, "qdrant unavailable")
		return
	}
	infoMap, _ := info.(map[string]any)
	result, _ := infoMap["result"].(map[string]any)
	payloadSchema, _ := result["payload_schema"].(map[string]any)
	if !sameIndex(payloadSchema[field], index["field_schema"]) {
		g.refuseShared(w, "payload index "+field+" differs from the live collection's")
		return
	}
	w.Header().Set("Content-Type", "application/json")
	_, _ = w.Write([]byte(`{"result":{"operation_id":0,"status":"completed"},"status":"ok","time":0}`))
}

// sameIndex reports whether Qdrant's live payload_schema entry is the index
// the fork asks for: a bare type name has no params, a typed schema is the
// params Qdrant reports.
func sameIndex(live, schema any) bool {
	entry, _ := live.(map[string]any)
	if entry == nil {
		return false
	}
	switch s := schema.(type) {
	case string:
		_, params := entry["params"]
		return entry["data_type"] == s && !params
	case map[string]any:
		return entry["data_type"] == s["type"] && reflect.DeepEqual(entry["params"], s)
	}
	return false
}

func checkVectorName(_ *Gateway, _ context.Context, body any, m []string) error {
	if m[2] != textLexicalVector || !reflect.DeepEqual(body, forkSparseNameConfig) {
		return errors.New("only the fork's text_lexical vector may be created")
	}
	return nil
}

func (g *Gateway) serveQdrant(w http.ResponseWriter, r *http.Request) {
	path := strings.TrimPrefix(r.URL.Path, "/qdrant")
	if path == "" {
		path = "/"
	}
	var matched *route
	var groups []string
	for i := range routes {
		if routes[i].method == r.Method {
			if m := routes[i].pattern.FindStringSubmatch(path); m != nil {
				matched, groups = &routes[i], m
				break
			}
		}
	}
	if matched == nil {
		g.refuse(w, http.StatusForbidden, "request not admitted")
		return
	}
	if matched.enrichment && g.attempt.Enrichment == nil {
		g.refuse(w, http.StatusForbidden, "request admitted on an enrichment attempt only")
		return
	}
	vg := g.attempt.VisualGraph != nil
	if matched.visualGraph && !vg {
		g.refuse(w, http.StatusForbidden, "request admitted on a visual-graph attempt only")
		return
	}
	vision := false
	if len(groups) > 1 {
		switch {
		case groups[1] == g.attempt.Collection:
		case g.attempt.VisionCollection != "" && groups[1] == g.attempt.VisionCollection:
			vision = true
		case !matched.mutation && g.visionReadName != "" && groups[1] == g.visionReadName:
			// The enrichment run asks whether the dataset's vision collection
			// exists (its GC) whether or not the attempt writes vision points.
			vision = true
		case vg && g.isVisualGraphVision(groups[1]):
			// The build reads the dataset's vision points and never writes them.
			if matched.mutation {
				g.refuse(w, http.StatusForbidden, "a visual-graph attempt writes no vision collection")
				return
			}
			vision = true
		default:
			g.refuse(w, http.StatusForbidden, "foreign collection")
			return
		}
	}
	check := matched.check
	if vg && matched.vgCheck != nil {
		check = matched.vgCheck
	}
	if vision {
		check = matched.visionCheck
		if matched.mutation && check == nil {
			g.refuse(w, http.StatusForbidden, "request not admitted on the vision collection")
			return
		}
	}
	if g.Shared && matched.schema && !matched.ensure {
		// Before the body and the settings record: a shared hold changes no
		// schema and records nothing.
		g.refuseShared(w, r.Method+" "+path)
		return
	}
	body, err := io.ReadAll(io.LimitReader(r.Body, maxRequestBytes+1))
	if err != nil || len(body) > maxRequestBytes {
		g.refuse(w, http.StatusRequestEntityTooLarge, "request body too large")
		return
	}
	var parsed any
	if matched.mutation {
		if !g.beginMutation() {
			g.refuse(w, http.StatusConflict, "attempt cancelled or stopping")
			return
		}
		defer g.endMutation()
		parsed, err = StrictJSON(body)
		if err != nil {
			g.refuse(w, http.StatusForbidden, "mutation body is not strict JSON")
			return
		}
		settings := func() bool {
			if !vision || !matched.visionSettings {
				return true
			}
			err := g.checkVisionSettings(r.Context())
			if err == nil {
				return true
			}
			var backend *backendError
			if errors.As(err, &backend) {
				// A backend failure says nothing about the request: not a refusal,
				// but its text is kept (flattened, capped) for the caller.
				g.recordBackend(ResourceStore, err.Error())
				g.refuse(w, http.StatusBadGateway, err.Error())
				return false
			}
			g.refuseErr(w, http.StatusForbidden, err)
			return false
		}
		if matched.settingsBeforeBody && !settings() {
			return
		}
		if check != nil {
			if err := check(g, r.Context(), parsed, groups); err != nil {
				var backend *backendError
				if errors.As(err, &backend) {
					g.recordBackend(ResourceStore, err.Error())
					g.refuse(w, http.StatusBadGateway, err.Error())
					return
				}
				g.refuseErr(w, http.StatusForbidden, err)
				return
			}
		}
		if g.Shared && matched.ensure {
			g.answerEnsure(w, r.Context(), strings.TrimSuffix(path, "/index"), parsed)
			return
		}
		if !matched.settingsBeforeBody && !settings() {
			return
		}
		// Journal intended writes before forwarding: a transport failure after
		// Qdrant committed must still be compensated. A visual-graph attempt has
		// no compensation: its coordinator wipes the dataset's vg1 rows.
		if !vg {
			g.journalIntent(groups, path, parsed)
		}
	}
	var status int
	var header http.Header
	var response []byte
	if vg && matched.mutation {
		// Every mutation of a visual-graph attempt is forwarded inside the fence.
		res, fenceErr := g.forwardFenced(r.Context(), r.Method, path, r.URL.RawQuery, r.Header.Get("Content-Type"), body,
			matched.pointWrite)
		if !res.called {
			if fenceErr == nil {
				fenceErr = errors.New("fence returned without forwarding")
			}
			g.fenceRefused(w, fenceErr)
			return
		}
		status, header, response, err = res.status, res.header, res.response, res.err
		if err == nil && fenceErr != nil {
			// The forward ran, then the fence failed (its release): the write may
			// have landed, and the fork must not take it as done.
			err = fenceErr
		}
	} else {
		status, header, response, err = g.forward(r.Context(), r.Method, path, r.URL.RawQuery, r.Header.Get("Content-Type"), body)
	}
	if matched.mutation {
		if g.OnForward != nil {
			g.OnForward(r.Method, path, r.URL.RawQuery, body, status)
		}
	}
	if err != nil {
		switch {
		case vg && matched.mutation:
			// A fenced forward that failed or timed out counts as a mutation
			// (Mutated) and is recorded.
			g.recordBackend(ResourceStore, "fenced forward failed: "+err.Error())
		case g.attempt.Enrichment != nil:
			// An enrichment run's failure on the store is attributed to it
			// (unit 4 design §4.2), whatever the child does with the 502.
			g.recordBackend(ResourceStore, "qdrant forward failed: "+err.Error())
		}
		g.refuse(w, http.StatusBadGateway, "qdrant unavailable")
		return
	}
	if g.attempt.Enrichment != nil {
		if status >= 500 {
			g.recordBackend(ResourceStore, fmt.Sprintf("qdrant answered %d", status))
		} else if status/100 == 2 {
			g.noteResourceOK(ResourceStore)
		}
	}
	if !vision && r.Method == http.MethodPut && strings.HasSuffix(path, "/points") && status/100 == 2 {
		g.recordTextPoints(parsed)
	}
	if ct := header.Get("Content-Type"); ct != "" {
		w.Header().Set("Content-Type", ct)
	}
	w.WriteHeader(status)
	_, _ = w.Write(response)
}

// forward sends the exact request bytes to Qdrant.
func (g *Gateway) forward(ctx context.Context, method, path, query, contentType string, body []byte) (int, http.Header, []byte, error) {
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
		return 0, nil, nil, errors.New("qdrant response exceeds the limit") // fail closed, never truncate
	}
	return resp.StatusCode, resp.Header, response, err
}

// upsertPoints returns the strict points list of an upsert body.
func upsertPoints(body any) ([]map[string]any, error) {
	upsert, err := StrictObject(body, "points")
	if err != nil {
		return nil, errors.New("upsert must be a points list")
	}
	list, ok := upsert["points"].([]any)
	if !ok || len(list) == 0 {
		return nil, errors.New("upsert must be a nonempty points list")
	}
	points := make([]map[string]any, 0, len(list))
	for _, item := range list {
		point, err := StrictObject(item, "id", "vector", "payload")
		if err != nil {
			return nil, err
		}
		points = append(points, point)
	}
	return points, nil
}

// checkUpsert admits only this attempt's points, scoped to its dataset and
// document, with the availability the fork's insert path produces.
func (g *Gateway) checkUpsert(_ context.Context, body any, _ []string) error {
	points, err := upsertPoints(body)
	if err != nil {
		return err
	}
	ev := &tocEvidence{}
	for _, point := range points {
		chunkID, ok := g.pointIDs[pointKey(point["id"])]
		if !ok {
			// Not a canonical row: a group point on an enrichment attempt; else
			// only the fork's TOC chunk may be (a TOC attempt).
			var err error
			if g.attempt.Enrichment != nil {
				err = g.checkGroupPoint(point, false)
			} else {
				err = g.checkTOCPoint(point, ev)
			}
			if err != nil {
				return err
			}
			continue
		}
		payload, ok := point["payload"].(map[string]any)
		if !ok || payload["id"] != chunkID || payload["kb_id"] != g.attempt.KBID || payload["doc_id"] != g.attempt.DocID {
			return errors.New("point payload outside this attempt's chunk, dataset or document")
		}
		available, ok := payload["available_int"].(json.Number)
		if !ok || available.String() != g.expectedAvailability(g.chunks[chunkID]) {
			return errors.New("point availability differs from the fork's")
		}
		if _, err := textVectorShape(point); err != nil {
			return err
		}
		if g.attempt.Chat != nil {
			ev.recordCanonical(point)
		}
	}
	// The evidence of the points is kept only now that the whole body is admitted.
	return g.commitTOC(ev)
}

// recordTextPoints notes, for each canonical point of an upsert Qdrant
// accepted, whether it was written without vectors (the body was admitted, so
// every canonical point has a valid shape).
func (g *Gateway) recordTextPoints(body any) {
	points, err := upsertPoints(body)
	if err != nil {
		return
	}
	g.mu.Lock()
	defer g.mu.Unlock()
	if g.textPoints == nil {
		g.textPoints = map[string]bool{}
	}
	for _, point := range points {
		key := pointKey(point["id"])
		if _, canonical := g.pointIDs[key]; !canonical {
			continue
		}
		none, _ := textVectorShape(point)
		g.textPoints[key] = none
	}
}

// textVectorShape admits the vectors of a canonical text point (remedy B, plan
// Q3): exactly dense, sparse and text_lexical in the fork's shapes, or none at
// all ({}) on a row that carries the text-lexical generation marker, which is
// how _make_point writes a chunk row without evidence text. A partial set, an
// unknown name, {} without the marker or a missing text_lexical (an insert
// with include_text_lexical=False) is refused. It reports whether the point
// carries no vectors. The gateway checks the shape only; whether the row has
// evidence text is the sidecar's decision (working decision O2).
func textVectorShape(point map[string]any) (bool, error) {
	named, err := StrictObject(point["vector"], denseVector, sparseVector, textLexicalVector)
	if err != nil {
		return false, errors.New("text point vectors must be the fork's dense, sparse and text_lexical")
	}
	if len(named) == 0 {
		payload, _ := point["payload"].(map[string]any)
		if marker, ok := payload[textLexicalGenerationField].(string); !ok || marker == "" {
			return false, errors.New("text point without vectors lacks the text-lexical generation marker")
		}
		return true, nil
	}
	if len(named) != 3 {
		return false, errors.New("text point carries some of dense, sparse and text_lexical: all three or none")
	}
	if !denseShape(named[denseVector]) {
		return false, errors.New("text point dense vector is not a nonempty list of finite numbers")
	}
	for _, name := range []string{sparseVector, textLexicalVector} {
		if !sparseShape(named[name]) {
			return false, fmt.Errorf("text point %s vector is not {indices, values} of one length", name)
		}
	}
	return false, nil
}

// denseShape admits a nonempty list of finite JSON numbers.
func denseShape(value any) bool {
	list, ok := value.([]any)
	if !ok || len(list) == 0 {
		return false
	}
	for _, item := range list {
		if !finiteNumber(item) {
			return false
		}
	}
	return true
}

// sparseShape admits {indices, values}: two lists of one length (possibly
// empty), indices integers in [0, 2**32), values finite numbers.
func sparseShape(value any) bool {
	sparse, err := StrictObject(value, "indices", "values")
	if err != nil || len(sparse) != 2 {
		return false
	}
	indices, okIndices := sparse["indices"].([]any)
	values, okValues := sparse["values"].([]any)
	if !okIndices || !okValues || len(indices) != len(values) {
		return false
	}
	for i := range indices {
		n, ok := indices[i].(json.Number)
		if !ok {
			return false
		}
		if index, err := strconv.ParseUint(n.String(), 10, 64); err != nil || index >= 1<<32 {
			return false
		}
		if !finiteNumber(values[i]) {
			return false
		}
	}
	return true
}

func finiteNumber(value any) bool {
	n, ok := value.(json.Number)
	if !ok {
		return false
	}
	f, err := strconv.ParseFloat(n.String(), 64)
	return err == nil && !math.IsInf(f, 0) && !math.IsNaN(f)
}

// expectedAvailability mirrors chunk_service apply_document_availability and
// _make_point's setdefault: a disabled document's ordinary rows become 0,
// compiled rows and enabled documents keep the row's own value, default 1.
func (g *Gateway) expectedAvailability(chunk Chunk) string {
	if !g.docEnabled.Load() && !chunk.Compiled {
		return "0"
	}
	if chunk.AvailableInt != "" {
		return chunk.AvailableInt
	}
	return "1"
}

// checkDelete admits the fork's insertion rollback: deleting points this
// attempt may have written, by id. On an enrichment attempt an id outside the
// journal may be a stale group of the document (checkGroupDelete).
func (g *Gateway) checkDelete(ctx context.Context, body any, m []string) error {
	ids, err := deleteIDs(body)
	if err != nil {
		return err
	}
	var unknown []any
	g.mu.Lock()
	for _, id := range ids {
		if _, ok := g.written[journalKey{m[1], pointKey(id)}]; !ok {
			unknown = append(unknown, id)
		}
	}
	g.mu.Unlock()
	if len(unknown) == 0 {
		return nil
	}
	if g.attempt.Enrichment == nil {
		return errors.New("delete of a point this attempt did not write")
	}
	return g.checkGroupDelete(ctx, m[1], unknown)
}

func deleteIDs(body any) ([]any, error) {
	del, err := StrictObject(body, "points")
	if err != nil {
		return nil, errors.New("delete must list point ids")
	}
	ids, ok := del["points"].([]any)
	if !ok || len(ids) == 0 {
		return nil, errors.New("delete must list point ids")
	}
	return ids, nil
}

// pointKey normalises a point id: integers by value, UUID strings to
// Qdrant's canonical lowercase hyphenated form, which is how points read back.
func pointKey(id any) string {
	if n, ok := id.(json.Number); ok {
		return n.String()
	}
	s := fmt.Sprint(id)
	hexDigits := strings.ToLower(strings.Trim(strings.ReplaceAll(strings.ReplaceAll(strings.ReplaceAll(s, "urn:", ""), "uuid:", ""), "-", ""), "{}"))
	if len(hexDigits) == 32 && strings.Trim(hexDigits, "0123456789abcdef") == "" {
		return hexDigits[:8] + "-" + hexDigits[8:12] + "-" + hexDigits[12:16] + "-" + hexDigits[16:20] + "-" + hexDigits[20:]
	}
	return s
}

// journalIntent records the ids an admitted upsert may write.
func (g *Gateway) journalIntent(groups []string, path string, body any) {
	if !strings.HasSuffix(path, "/points") || len(groups) < 2 {
		return
	}
	points, err := upsertPoints(body)
	if err != nil {
		return
	}
	g.mu.Lock()
	defer g.mu.Unlock()
	for _, point := range points {
		g.written[journalKey{groups[1], pointKey(point["id"])}] = struct{}{}
	}
}

// journalKey is one point the attempt may have written: collection and
// normalised storage id.
type journalKey struct{ collection, id string }

// Upserted returns every storage id this attempt may have written. The
// journal only grows: a delete never removes an id, because an upsert of the
// same id may still commit after it, and deleting an absent point is a no-op.
func (g *Gateway) Upserted() []string { return g.journalled(g.attempt.Collection) }

// VisionUpserted is Upserted for the vision collection.
func (g *Gateway) VisionUpserted() []string {
	if g.attempt.VisionCollection == "" {
		return nil
	}
	return g.journalled(g.attempt.VisionCollection)
}

func (g *Gateway) journalled(collection string) []string {
	g.mu.Lock()
	defer g.mu.Unlock()
	ids := make([]string, 0, len(g.written))
	for key := range g.written {
		if key.collection == collection {
			ids = append(ids, key.id)
		}
	}
	return ids
}

// ChunkFromRow extracts what the gateway admits of one canonical row: its id,
// its own available_int (the raw JSON number), whether it is a compiled
// product, the raw source_blocks_json value and its image references.
func ChunkFromRow(raw json.RawMessage) (Chunk, error) {
	var row map[string]json.RawMessage
	if err := json.Unmarshal(raw, &row); err != nil {
		return Chunk{}, fmt.Errorf("canonical row: %w", err)
	}
	var chunk Chunk
	if err := json.Unmarshal(row["id"], &chunk.ID); err != nil || chunk.ID == "" {
		return Chunk{}, errors.New("canonical row without id")
	}
	if v, ok := row["available_int"]; ok {
		chunk.AvailableInt = string(v)
	}
	_, chunk.Compiled = row["compile_kwd"]
	chunk.SourceBlocks = row["source_blocks_json"]
	for field, dst := range map[string]*string{"img_id": &chunk.ImgID, "display_img_id": &chunk.DisplayImgID} {
		if v, ok := row[field]; ok {
			var s string
			if json.Unmarshal(v, &s) == nil {
				*dst = s
			}
		}
	}
	chunk.RegionPage = regionPage(row["page_num_int"], row["position_int"])
	return chunk, nil
}

// regionPage ports _chunk_pages and the page choice of _load_region_vision_units
// (pages[0] if pages else positions[0][0]) for one row; 0 when the fork would
// raise or find no page.
func regionPage(pageNum, positionInt json.RawMessage) int {
	var pages []*big.Int
	value, _ := pyvalue.JSONLoads(string(pageNum), jsonMaxDepth, pyvalue.SurrogatePass)
	switch v := value.(type) {
	case []any:
		for _, item := range v {
			if item == nil {
				continue
			}
			n, ok := pyInt(item)
			if !ok {
				return 0
			}
			pages = append(pages, n)
		}
	case nil:
		positions, _ := pyvalue.JSONLoads(string(positionInt), jsonMaxDepth, pyvalue.SurrogatePass)
		list, _ := positions.([]any)
		for _, pos := range list {
			if first, ok := pos.([]any); ok && len(first) > 0 {
				if n, ok := pyInt(first[0]); ok {
					pages = append(pages, n)
				}
			}
		}
	default:
		if n, ok := pyInt(v); ok {
			pages = append(pages, n)
		}
	}
	if len(pages) == 0 {
		list, _ := pyvalue.JSONLoads(string(positionInt), jsonMaxDepth, pyvalue.SurrogatePass)
		positions, _ := list.([]any)
		for _, pos := range positions {
			first, ok := pos.([]any)
			if !ok || len(first) < 5 {
				continue
			}
			var n0 *big.Int
			valid := true
			for i := 0; i < 5; i++ {
				n, ok := pyInt(first[i])
				if !ok {
					valid = false
					break
				}
				if i == 0 {
					n0 = n
				}
			}
			if valid {
				pages = append(pages, n0)
				break
			}
		}
	}
	if len(pages) == 0 || !pages[0].IsInt64() || pages[0].Int64() < 0 || pages[0].Int64() > math.MaxInt32 {
		return 0
	}
	return int(pages[0].Int64())
}
