// Package route is the Go route shell of the fork's POST /api/v1/retrieval
// (Gate Q1, slice Q1-d; plan gate_q1_plan_v2*.md, invariant L30). It answers
// exactly as the vendored route (retrieval_test in the sidecar's REST API
// chunk_api.py) does — request decoding, every validation
// message in the fork's order, model resolution with the fork's exception
// texts, the error mapping, the key mapping and the envelope — pinned by
// vision_sidecar/testdata/q1_retrieval_goldens.json. The fork's retrieval core
// runs in the query worker (Worker) under a read delegation (Delegations);
// features the lab does not serve are refused by name at the fork's position.
package route

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"errors"
	"math"
	"math/big"
	"net/http"
	"sort"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/forkquery"
	"ragflow/internal/forkquery/worker"
	"ragflow/internal/permission"
	"ragflow/internal/pyvalue"
	"ragflow/internal/visioncanonical"

	"go.uber.org/zap"
)

// DefaultTimeout is the lab's computation budget of one request (plan v2.1 R14).
const DefaultTimeout = 600 * time.Second

// Shell serves the route for fork-profile datasets.
type Shell struct {
	Store       Store
	Worker      Worker
	Delegations Delegations
	Catalog     Catalog
	// Endpoints are the model endpoints the worker may reach (its start
	// frame's allow list without the gateway): a model elsewhere is refused.
	Endpoints []worker.Endpoint
	// Timeout bounds the delegation and the worker call (DefaultTimeout when 0).
	Timeout time.Duration
	// Probe marks the probe shell (WP9): it serves RetrieveLegs only; the
	// interactive shell never sends legs.
	Probe bool
	// Now and NewRequestID default to the clock and a random id.
	Now          func() time.Time
	NewRequestID func() string
}

// Request is the raw HTTP request as the route receives it.
type Request struct {
	Method      string
	ContentType string
	Body        []byte
	// UserID is the authenticated user; "" when login_required finds none.
	UserID string
	// Deadline is the request's one deadline: the delegation's expiry and the
	// worker call's bound (plan q1d3 v4 C7). The handler sets it after the body
	// read; Serve fills a zero value with now + Timeout.
	Deadline time.Time
}

// tryExc is an exception raised inside the route's try (chunk_api.py:531-601).
type tryExc struct{ e *pyExc }

func (t tryExc) Error() string { return t.e.Repr }

// inTry marks a fork exception raised inside the route's try.
func inTry(err error) error {
	if e, ok := err.(*pyExc); ok {
		return tryExc{e}
	}
	return err
}

// errorAnswer answers an error of the pipeline: a fork exception through the
// handler that catches it at its position, a lab refusal or failure by name, a
// failed read as a lab failure.
func errorAnswer(err error) Response {
	switch e := err.(type) {
	case *labError:
		return e.answer()
	case tryExc:
		return routeException(e.e)
	case *pyExc:
		return serverErrorResponse(e)
	}
	return failed(FailStore).answer()
}

// Serve answers one request.
func (s *Shell) Serve(ctx context.Context, req Request) Response {
	if req.Method != http.MethodPost {
		// Routing fails before any hook: the app's handler answers the 405.
		return methodNotAllowed()
	}
	if req.UserID == "" {
		return unauthenticated()
	}
	if req.Deadline.IsZero() {
		req.Deadline = s.Deadline(s.now()())
	}
	ctx, cancel := context.WithDeadline(ctx, req.Deadline)
	defer cancel()
	payload, err := decodeBody(req.ContentType, req.Body)
	if err != nil {
		return errorAnswer(err)
	}
	resp, ranked, err := s.serve(ctx, req.UserID, req.Deadline, payload, nil)
	if err != nil {
		return errorAnswer(err)
	}
	if ranked == nil {
		return resp
	}
	return ranked.render()
}

// Answer is a Retrieve success: the worker's chunks with the engine's key
// names (chunk_id, content_with_weight, doc_id, docnm_kwd, kb_id, ...) and
// Go values (pyvalue.Native), its document aggregation and total.
type Answer struct {
	Chunks         []map[string]any
	DocAggs        []map[string]any
	Total          int64
	RerankFallback bool
}

// Retrieve answers one decoded request body (decodeBody's value domain) with
// the same pipeline Serve runs: chunks, or an *Error carrying the envelope
// Serve would answer. A request without a user is a lab failure, never an
// access check on an empty user; a zero deadline is now + Timeout.
func (s *Shell) Retrieve(ctx context.Context, userID string, deadline time.Time, payload *pyvalue.Dict) (Answer, error) {
	if userID == "" {
		return Answer{}, errorOf(failed(FailIdentity))
	}
	if deadline.IsZero() {
		deadline = s.Deadline(s.now()())
	}
	ctx, cancel := context.WithDeadline(ctx, deadline)
	defer cancel()
	resp, ranked, err := s.serve(ctx, userID, deadline, payload, nil)
	if err != nil {
		return Answer{}, errorOf(err)
	}
	if ranked == nil {
		if resp.Code == codeSuccess {
			// The question strips to nothing: an empty success.
			return Answer{Chunks: []map[string]any{}, DocAggs: []map[string]any{}}, nil
		}
		return Answer{}, &Error{Code: resp.Code, Message: resp.Message}
	}
	return ranked.answer()
}

// LegsAnswer is a RetrieveLegs success: the worker's chunks in the Python
// value domain (engine key names, vector popped; ints *big.Int, floats
// float64) and its total.
type LegsAnswer struct {
	Chunks []*pyvalue.Dict
	Total  int64
}

// RetrieveLegs is Retrieve on the probe shell for the fork's coverage and
// evaluation jobs (wp9_design.md §3.2): the same pipeline, the retrieve frame
// carrying legs. On the interactive shell it fails legs_scope before any
// read. Errors are *Error, with Lab, Boundary and Exception set for the jobs'
// failure classes.
func (s *Shell) RetrieveLegs(ctx context.Context, userID string, deadline time.Time, payload *pyvalue.Dict, legs FrameLegs) (LegsAnswer, error) {
	if userID == "" {
		return LegsAnswer{}, errorOf(failed(FailIdentity))
	}
	if legs.SymbolDomains != nil {
		domains := legs.SymbolDomains
		if len(domains) == 0 || !sort.StringsAreSorted(domains) {
			return LegsAnswer{}, errorOf(failed(FailLegs))
		}
		for i := 1; i < len(domains); i++ {
			if domains[i] == domains[i-1] {
				return LegsAnswer{}, errorOf(failed(FailLegs))
			}
		}
	}
	if deadline.IsZero() {
		deadline = s.Deadline(s.now()())
	}
	ctx, cancel := context.WithDeadline(ctx, deadline)
	defer cancel()
	resp, ranked, err := s.serve(ctx, userID, deadline, payload, &legs)
	if err != nil {
		return LegsAnswer{}, errorOf(err)
	}
	if ranked == nil {
		if resp.Code == codeSuccess {
			return LegsAnswer{Chunks: []*pyvalue.Dict{}}, nil
		}
		return LegsAnswer{}, &Error{Code: resp.Code, Message: resp.Message, Exception: resp.workerException,
			Str: resp.workerExceptionStr}
	}
	total, err := ranked.total()
	if err != nil {
		return LegsAnswer{}, errorOf(err)
	}
	return LegsAnswer{Chunks: ranked.chunks, Total: total}, nil
}

// Deadline is the deadline the shell gives a request that begins at now.
func (s *Shell) Deadline(now time.Time) time.Time {
	timeout := s.Timeout
	if timeout <= 0 {
		timeout = DefaultTimeout
	}
	return now.Add(timeout)
}

func (s *Shell) now() func() time.Time {
	if s.Now != nil {
		return s.Now
	}
	return time.Now
}

// The fork's numeric defaults (chunk_api.py, pagination_utils.py).
const (
	defaultPage     = 1
	defaultPageSize = 30
	maxPageSize     = 100
)

// validatePage is pagination_utils.validate_rest_api_page.
func validatePage(value any) (*big.Int, error) {
	n, c := pyInt(value)
	switch c.kind {
	case convValue, convType:
		return big.NewInt(defaultPage), nil
	case convOverflow:
		return nil, newPyExc("builtins.OverflowError", c.msg)
	case convRefused:
		return nil, refused(RefuseDigits)
	}
	if n.Sign() < 1 {
		return big.NewInt(defaultPage), nil
	}
	return n, nil
}

// validatePageSize is pagination_utils.validate_rest_api_page_size.
func validatePageSize(value any) (*big.Int, error) {
	n, c := pyInt(value)
	switch c.kind {
	case convValue, convType:
		return big.NewInt(defaultPageSize), nil
	case convOverflow:
		return nil, newPyExc("builtins.OverflowError", c.msg)
	case convRefused:
		return nil, refused(RefuseDigits)
	}
	if n.Sign() < 1 {
		return big.NewInt(defaultPageSize), nil
	}
	if n.Cmp(big.NewInt(maxPageSize)) > 0 {
		return nil, newPyExc("builtins.ValueError", "page_size must be less than or equal to 100")
	}
	return n, nil
}

// floatParam and intParam are `float(value)` / `int(value)` under the route's
// `except (TypeError, ValueError)`: msg answers those, an OverflowError escapes.
func floatParam(value any, msg string) (float64, Response, error) {
	f, c := pyFloat(value)
	switch c.kind {
	case convValue, convType:
		return 0, errorData(msg), nil
	case convOverflow:
		return 0, Response{}, newPyExc("builtins.OverflowError", c.msg)
	case convRefused:
		return 0, Response{}, refused(RefuseDigits)
	}
	return f, Response{}, nil
}

func intParam(value any, msg string) (*big.Int, Response, error) {
	n, c := pyInt(value)
	switch c.kind {
	case convValue, convType:
		return nil, errorData(msg), nil
	case convOverflow:
		return nil, Response{}, newPyExc("builtins.OverflowError", c.msg)
	case convRefused:
		return nil, Response{}, refused(RefuseDigits)
	}
	return n, Response{}, nil
}

// metadataEnrichment is resolve_reference_metadata_preferences(req) without a
// search config: whether the route enriches, and whether the resolved fields
// are an empty set, on which enrich_chunks_with_document_metadata returns
// without reading anything.
func metadataEnrichment(req *pyvalue.Dict) (include, noFields bool) {
	resolved := pyvalue.NewDict()
	if ref, ok := getOr(req, "reference_metadata", nil).(*pyvalue.Dict); ok {
		for _, key := range ref.Keys() {
			value, _ := ref.Get(key)
			resolved.Set(key, value)
		}
	}
	if value, ok := req.Get("include_metadata"); ok {
		resolved.Set("include", pyvalue.Truthy(value))
	}
	if value, ok := req.Get("metadata_fields"); ok {
		resolved.Set("fields", value)
	}
	include = pyvalue.Truthy(getOr(resolved, "include", false))
	switch fields := getOr(resolved, "fields", nil).(type) {
	case nil:
	case []any:
		noFields = true
		for _, field := range fields {
			if _, isText := field.(string); isText {
				noFields = false
			}
		}
	default:
		noFields = true // not a list: the fork resolves set()
	}
	return include, noFields
}

// enrichmentReads reports whether enrich_chunks_with_document_metadata reads
// the metadata store for these chunks: some chunk names a document and a
// truthy dataset id (a list of ids counts when one of them is truthy).
func enrichmentReads(chunks []*pyvalue.Dict) bool {
	for _, chunk := range chunks {
		kb, _ := chunk.Get("kb_id")
		doc, _ := chunk.Get("doc_id")
		if !pyvalue.Truthy(kb) || !pyvalue.Truthy(doc) {
			continue
		}
		list, isList := kb.([]any)
		if !isList {
			return true
		}
		for _, id := range list {
			if pyvalue.Truthy(id) {
				return true
			}
		}
	}
	return false
}

// frameEncodable reports whether a value placed at depth in a frame passes the
// worker's frame check (canonical.finite_tree: finite numbers, depth <= 64).
func frameEncodable(value any, depth int) bool {
	if depth > 64 {
		return false
	}
	switch v := value.(type) {
	case float64:
		return !math.IsNaN(v) && !math.IsInf(v, 0)
	case *pyvalue.Dict:
		for _, key := range v.Keys() {
			if item, _ := v.Get(key); !frameEncodable(item, depth+1) {
				return false
			}
		}
	case []any:
		for _, item := range v {
			if !frameEncodable(item, depth+1) {
				return false
			}
		}
	}
	return true
}

// APIKeys is the route's response key mapping: engine key name to API name.
var APIKeys = map[string]string{
	"chunk_id":            "id",
	"content_with_weight": "content",
	"doc_id":              "document_id",
	"important_kwd":       "important_keywords",
	"question_kwd":        "questions",
	"docnm_kwd":           "document_keyword",
	"kb_id":               "dataset_id",
}

// serve is the route below its body decoding: an answer of its own (a
// validation message, the empty success), or the worker's ranks.
func (s *Shell) serve(ctx context.Context, userID string, deadline time.Time, payload *pyvalue.Dict, legs *FrameLegs) (Response, *ranked, error) {
	// The request user is the identity of the readable-document reads (RV-1
	// (c)); the dataset check binds userID itself.
	ctx = permission.WithIdentity(ctx, userID, permission.TenantIDFromContext(ctx))
	// Legs travel only on the probe shell, and the probe shell only with legs
	// (L43): checked before any read.
	if s.Probe && legs == nil {
		return Response{}, nil, failed(FailLegsRequired)
	}
	if !s.Probe && legs != nil {
		return Response{}, nil, failed(FailLegsScope)
	}
	if !payload.Has("document_ids") && payload.Has("doc_ids") {
		value, _ := payload.Get("doc_ids")
		payload.Set("document_ids", value)
	}
	if !payload.Has("page_size") && payload.Has("size") {
		value, _ := payload.Get("size")
		payload.Set("page_size", value)
	}
	requestFields := map[string]bool{}
	for _, key := range payload.Keys() {
		requestFields[key] = true
	}
	if value, _ := payload.Get("search_id"); pyvalue.Truthy(value) {
		return Response{}, nil, refused(RefuseSearchID)
	}
	datasetIDs, _ := payload.Get("dataset_ids")
	if !pyvalue.Truthy(datasetIDs) {
		return errorData("`dataset_ids` is required."), nil, nil
	}
	list, ok := datasetIDs.([]any)
	if !ok {
		return errorData("`dataset_ids` should be a list"), nil, nil
	}
	kbIDs := make([]string, 0, len(list))
	for _, item := range list {
		id, ok := item.(string)
		if !ok {
			return Response{}, nil, refused(RefuseDatasetIDType)
		}
		accessible, err := s.Store.Accessible(ctx, id, userID)
		if err != nil {
			return Response{}, nil, err
		}
		if !accessible {
			return errorData("You don't own the dataset " + id + "."), nil, nil
		}
		kbIDs = append(kbIDs, id)
	}
	rows, err := s.Store.KnowledgebasesByIDs(ctx, kbIDs)
	if err != nil {
		return Response{}, nil, err
	}
	// get_by_ids answers one row per id in primary-key order (plan v2.2); the
	// embedding message and the vision settings follow that order, so the shell
	// does not rely on the store for it.
	sort.Slice(rows, func(i, j int) bool { return rows[i].ID < rows[j].ID })
	// The readable-document reads take the stored dataset ids, never the
	// request's spelling (r3a): a collated id keeps the spelling refusal.
	storedIDs := make([]string, 0, len(rows))
	for i := range rows {
		storedIDs = append(storedIDs, rows[i].ID)
	}
	configs, err := ParserConfigs(rows)
	if err != nil {
		return Response{}, nil, err
	}
	r := &resolver{ctx: ctx, store: s.Store, catalog: s.Catalog}
	if msg := r.embeddingAgreement(rows); msg != "" {
		return getResult(codeDataError, msg, nil), nil, nil
	}
	if !payload.Has("question") {
		return errorData("`question` is required."), nil, nil
	}
	page, err := validatePage(getOr(payload, "page", big.NewInt(defaultPage)))
	if err != nil {
		return Response{}, nil, err
	}
	size, err := validatePageSize(getOr(payload, "page_size", big.NewInt(defaultPageSize)))
	if err != nil {
		return Response{}, nil, err
	}
	question, _ := payload.Get("question")
	if text, isText := question.(string); isText {
		question = pyvalue.Strip(text)
	}
	if !pyvalue.Truthy(question) {
		return emptyResult(), nil, nil
	}
	documentIDs := getOr(payload, "document_ids", []any{})
	useKG := getOr(payload, "use_kg", false)
	tocEnhance := getOr(payload, "toc_enhance", false)
	langs := getOr(payload, "cross_languages", []any{})
	docList, ok := documentIDs.([]any)
	if !ok {
		return errorData("`document_ids` should be a list"), nil, nil
	}
	if len(docList) > 0 {
		owned, err := s.Store.DocumentIDsOfDatasets(ctx, kbIDs)
		if err != nil {
			return Response{}, nil, err
		}
		ownedSet := map[string]bool{}
		for _, id := range owned {
			ownedSet[id] = true
		}
		for _, doc := range docList {
			if id, isText := doc.(string); !isText || !ownedSet[id] {
				return errorData("The datasets don't own the document " + pyvalue.Str(doc)), nil, nil
			}
		}
	}
	// Every listed document is an owned id (a string) from here on.
	var docIDs []string
	for _, doc := range docList {
		docIDs = append(docIDs, doc.(string))
	}
	// scope is the request's document restriction after RV-1: nil (every
	// document), []string{} (none readable) or the readable ids.
	var scope []string
	if len(docList) > 0 {
		var foreign string
		scope, foreign, err = s.explicitScope(ctx, storedIDs, docIDs)
		if err != nil {
			return Response{}, nil, err
		}
		if foreign != "" {
			return errorData("The datasets don't own the document " + foreign), nil, nil
		}
	}
	metadataCondition, _ := payload.Get("metadata_condition")
	var metaFilter any
	if !requestFields["metadata_condition"] {
		metaFilter, _ = payload.Get("meta_data_filter")
	}
	switch {
	case pyvalue.Truthy(metaFilter):
		filter, isObj := metaFilter.(*pyvalue.Dict)
		if !isObj {
			return Response{}, nil, newPyExc("builtins.AttributeError", "'"+pyTypeName(metaFilter)+"' object has no attribute 'get'")
		}
		method, _ := filter.Get("method")
		switch method {
		case "auto", "semi_auto":
			return Response{}, nil, refused(RefuseMetaFilterAuto)
		case "disabled":
			// apply_meta_data_filter keeps the caller's scope: None when unrestricted.
		case "manual":
			return Response{}, nil, refused(RefuseMetaFilterManual)
		default:
			// F-Q-11: the fork falls through to an empty scope (or the caller's ids).
			return Response{}, nil, refused(RefuseMetaFilterMethod)
		}
	case pyvalue.Truthy(metadataCondition):
		return Response{}, nil, refused(RefuseMetadataCondition)
	}
	similarity, resp, err := floatParam(getOr(payload, "similarity_threshold", 0.2), "`similarity_threshold` should be a number")
	if err != nil || resp.Body != nil {
		return resp, nil, err
	}
	vectorWeight, resp, err := floatParam(getOr(payload, "vector_similarity_weight", 0.3), "`vector_similarity_weight` should be a number")
	if err != nil || resp.Body != nil {
		return resp, nil, err
	}
	knnParam := "top_k"
	if payload.Has("knn_top_k") {
		knnParam = "knn_top_k"
	}
	knnTopK, resp, err := intParam(getOr(payload, knnParam, big.NewInt(1024)), "`"+knnParam+"` should be an integer")
	if err != nil || resp.Body != nil {
		return resp, nil, err
	}
	if knnTopK.Sign() <= 0 {
		return errorData("`" + knnParam + "` must be greater than 0"), nil, nil
	}
	candidatesDefault := big.NewInt(2048)
	if knnTopK.Cmp(candidatesDefault) > 0 {
		candidatesDefault = knnTopK
	}
	knnCandidates, resp, err := intParam(getOr(payload, "knn_num_candidates", candidatesDefault), "`knn_num_candidates` should be an integer")
	if err != nil || resp.Body != nil {
		return resp, nil, err
	}
	if knnCandidates.Cmp(knnTopK) < 0 {
		return errorData("`knn_num_candidates` must be greater than or equal to `knn_top_k`"), nil, nil
	}
	var rerankCandidates *big.Int
	if value, _ := payload.Get("rerank_candidates_count"); value != nil {
		rerankCandidates, resp, err = intParam(value, "`rerank_candidates_count` should be an integer")
		if err != nil || resp.Body != nil {
			return resp, nil, err
		}
		if rerankCandidates.Sign() <= 0 {
			return errorData("`rerank_candidates_count` must be greater than 0"), nil, nil
		}
		window := new(big.Int).Mul(page, size)
		if rerankCandidates.Cmp(window) < 0 {
			text, err := pyIntStr(window)
			if err != nil {
				return Response{}, nil, err
			}
			return errorData("`rerank_candidates_count` must be at least `page` multiplied by `page_size` (" + text + ")"), nil, nil
		}
	}
	includeCompilation, isBool := getOr(payload, "include_knowledge_compilation", true).(bool)
	if !isBool {
		return errorData("`include_knowledge_compilation` should be a boolean"), nil, nil
	}
	highlight := false
	switch v := getOr(payload, "highlight", nil).(type) {
	case nil:
	case bool:
		highlight = v
	case string:
		lower := pyvalue.Lower(v)
		if lower != "true" && lower != "false" {
			return errorData("`highlight` should be a boolean"), nil, nil
		}
		highlight = lower == "true"
	default:
		return errorData("`highlight` should be a boolean"), nil, nil
	}
	enrich, noFields := metadataEnrichment(payload)

	// ---- the route's try (chunk_api.py:531-601)
	tenantIDs := make([]string, 0, len(rows))
	for i := range rows {
		tenantIDs = append(tenantIDs, rows[i].TenantID)
	}
	// The fork's dict.fromkeys over get_by_ids' rows: first appearance over the
	// datasets in primary-key order (F-Q-10).
	tenantIDs = distinctInOrder(tenantIDs)
	kb, err := s.Store.KnowledgebaseByID(ctx, kbIDs[0])
	if err != nil {
		return Response{}, nil, inTry(err)
	}
	if kb == nil {
		return errorData("Dataset not found!"), nil, nil
	}
	embedding, err := r.kbEmbedding(kb)
	if err != nil {
		return Response{}, nil, inTry(err)
	}
	var rerank *RerankConfig
	if value, _ := payload.Get("rerank_id"); pyvalue.Truthy(value) {
		ref, isText := value.(string)
		if !isText {
			return Response{}, nil, refused(RefuseModelRef)
		}
		model, err := r.resolveModelConfig(kb.TenantID, typeRerank, ref)
		if err != nil {
			return Response{}, nil, inTry(err)
		}
		rerank = &RerankConfig{ModelConfig: model.cfg, NeedsKey: model.keyed}
	}
	if pyvalue.Truthy(langs) {
		return Response{}, nil, refused(RefuseCrossLanguages)
	}
	if pyvalue.Truthy(getOr(payload, "keyword", false)) {
		return Response{}, nil, refused(RefuseKeyword)
	}
	// retrieval(..., rank_feature=label_question(question, kbs)): tag datasets.
	for i := range rows {
		if value, _ := configs[rows[i].ID].Get("tag_kb_ids"); pyvalue.Truthy(value) {
			return Response{}, nil, refused(RefuseTagKBs)
		}
	}
	// Inside Dealer.retrieval: search() reads the question before anything else.
	questionText, isText := question.(string)
	if !isText {
		switch question.(type) {
		case *big.Int, float64, bool:
			return Response{}, nil, tryExc{newPyExc("builtins.TypeError",
				"expected string or bytes-like object, got '"+pyTypeName(question)+"'")}
		}
		return Response{}, nil, refused(RefuseQuestionType)
	}
	if math.IsNaN(similarity) || math.IsInf(similarity, 0) || math.IsNaN(vectorWeight) || math.IsInf(vectorWeight, 0) {
		return Response{}, nil, refused(RefuseNonFinite)
	}
	plan, err := r.decideVision(rows, configs)
	if err != nil {
		return Response{}, nil, inTry(err)
	}
	params := FrameParams{
		Question:                    questionText,
		Page:                        json.Number(page.String()),
		Size:                        json.Number(size.String()),
		SimilarityThreshold:         json.Number(pyvalue.FloatRepr(similarity)),
		VectorSimilarityWeight:      json.Number(pyvalue.FloatRepr(vectorWeight)),
		DocIDs:                      docIDs,
		KnnTopK:                     json.Number(knnTopK.String()),
		KnnNumCandidates:            json.Number(knnCandidates.String()),
		Highlight:                   highlight,
		IncludeKnowledgeCompilation: includeCompilation,
	}
	if rerankCandidates != nil {
		n := json.Number(rerankCandidates.String())
		params.RerankCandidatesCount = &n
	}
	models := FrameModels{Embedding: embedding.cfg, Vision: plan.vision, Sparse: plan.sparse, Rerank: rerank}
	if !s.reachable(models) {
		return Response{}, nil, refused(RefuseModelEndpoint)
	}
	if len(docList) == 0 {
		if scope, err = s.implicitScope(ctx, storedIDs); err != nil {
			return Response{}, nil, err
		}
	}
	// One scope for the worker's doc_ids, the delegation, the frame and the
	// response scope check.
	params.DocIDs = scope
	return s.retrieve(ctx, userID, deadline, kbIDs, rows, configs, tenantIDs, scope, plan.on, models,
		params, pyvalue.Truthy(tocEnhance), pyvalue.Truthy(useKG), enrich && !noFields, legs)
}

// explicitScope narrows the request's document ids to what the ctx user reads
// (RV-1 (b)/(d)): a readable valid id stays, a readable non-valid id is
// dropped, any other id is foreign and refused. Every id dropped is the empty
// scope []string{}, never nil.
func (s *Shell) explicitScope(ctx context.Context, kbIDs, docIDs []string) (scope []string, foreign string, err error) {
	readable, err := s.Store.ReadableDocumentIDs(ctx, kbIDs, docIDs)
	if err != nil {
		return nil, "", err
	}
	readableSet := make(map[string]bool, len(readable))
	for _, id := range readable {
		readableSet[id] = true
	}
	var nonValid map[string]bool
	scope = []string{}
	for _, id := range docIDs {
		if readableSet[id] {
			scope = append(scope, id)
			continue
		}
		if nonValid == nil {
			_, ids, err := s.Store.DocumentCounts(ctx, kbIDs)
			if err != nil {
				return nil, "", err
			}
			nonValid = make(map[string]bool, len(ids))
			for _, nv := range ids {
				nonValid[nv] = true
			}
		}
		if nonValid[id] {
			ok, err := s.Store.DocumentReadable(ctx, id)
			if err != nil {
				return nil, "", err
			}
			if ok {
				continue
			}
		}
		return nil, id, nil
	}
	return scope, "", nil
}

// implicitScope is the scope of a request without document ids (RV-1 (a)):
// nothing readable is the empty scope; a user who reads every document of the
// datasets (every valid one, and each non-valid one by the document check) is
// unrestricted (nil); otherwise the readable ids.
func (s *Shell) implicitScope(ctx context.Context, kbIDs []string) ([]string, error) {
	readable, err := s.Store.ReadableDocumentIDs(ctx, kbIDs, nil)
	if err != nil {
		return nil, err
	}
	if len(readable) == 0 {
		return []string{}, nil
	}
	valid, nonValid, err := s.Store.DocumentCounts(ctx, kbIDs)
	if err != nil {
		return nil, err
	}
	if int64(len(readable)) != valid {
		return readable, nil
	}
	for _, id := range nonValid {
		ok, err := s.Store.DocumentReadable(ctx, id)
		if err != nil {
			return nil, err
		}
		if !ok {
			return readable, nil
		}
	}
	return nil, nil
}

// emptyResult is the route's success without chunks.
func emptyResult() Response {
	return getResult(codeSuccess, "", map[string]any{"total": 0, "chunks": []any{}, "doc_aggs": pyvalue.NewDict()})
}

// retrieve delegates the reads, runs the worker and releases its answer.
func (s *Shell) retrieve(ctx context.Context, userID string, deadline time.Time, kbIDs []string, rows []Knowledgebase,
	configs map[string]*pyvalue.Dict, tenantIDs, docIDs []string, vision bool, models FrameModels, params FrameParams,
	tocEnhance, useKG, enrich bool, legs *FrameLegs) (Response, *ranked, error) {
	byID := map[string]*Knowledgebase{}
	for i := range rows {
		byID[rows[i].ID] = &rows[i]
	}
	var datasets []forkquery.Dataset
	var kbs []FrameKB
	// visualGraph admits the visual-graph relation scroll (S24) only when a
	// delegated dataset has the fork's master gate on; the fork reads it from
	// one of them (search.py _expand_visual_neighbors). The by-id vision read
	// (S25) needs only vision.
	visualGraph := vision && visualGraphEnabled(rows, configs)
	seen := map[string]bool{}
	for _, id := range kbIDs {
		if seen[id] {
			continue // a repeated id filters nothing more (kb_id match-any)
		}
		seen[id] = true
		row := byID[id]
		if row == nil {
			// The database matched id under its collation (case and accents;
			// trailing spaces under PAD SPACE) while the fork filters on the
			// request's spelling; or the row was deleted since get_by_ids.
			kb, err := s.Store.KnowledgebaseByID(ctx, id)
			if err == nil && kb != nil {
				return Response{}, nil, refused(RefuseDatasetIDSpelling)
			}
			return Response{}, nil, failed(FailStore)
		}
		// The delegation and the frame row take the generation from the same
		// row, so the worker names the collection the registry admits.
		datasets = append(datasets, forkquery.Dataset{ID: id, TenantID: row.TenantID, VisionGeneration: row.VisionGeneration})
		kb, err := frameKB(row, configs[id])
		if err != nil {
			return Response{}, nil, err
		}
		kbs = append(kbs, kb)
	}
	// An empty scope (RV-1: nothing readable) runs no worker call. The
	// delegation is still registered, unrestricted, for its validation, and
	// released; the flags the lab refuses after a worker answer are refused
	// first, then the route's empty answer.
	emptyScope := docIDs != nil && len(docIDs) == 0
	documents := docIDs
	if emptyScope {
		documents = nil
	}
	token, err := s.Delegations.Register(forkquery.Delegation{UserID: userID, TenantIDs: tenantIDs,
		Datasets: datasets, Vision: vision, VisualGraph: visualGraph, Documents: documents, Deadline: deadline})
	if err != nil {
		return Response{}, nil, failed(FailDelegation)
	}
	defer s.Delegations.Release(token)
	if emptyScope {
		if tocEnhance {
			return Response{}, nil, refused(RefuseTocEnhance)
		}
		if useKG {
			return Response{}, nil, refused(RefuseUseKG)
		}
		return emptyResult(), nil, nil
	}
	frame := &RetrieveFrame{Type: "retrieve", RequestID: s.requestID(), Token: token, TenantIDs: tenantIDs,
		KBs: kbs, Documents: docIDs, Models: models, Params: params, Legs: legs}
	callCtx, cancel := context.WithDeadline(ctx, deadline)
	defer cancel()
	result, err := s.Worker.Retrieve(callCtx, frame)
	if err == nil && result != nil && len(result.RerankFallback) > 0 {
		warnRerankFallback(frame.RequestID, result.RerankFallback)
	}
	// A gateway refusal takes precedence over every answer of the worker: it may
	// have been swallowed into a code 0 answer or surfaced as an exception.
	if (err == nil && result != nil && result.Refused) || len(s.Delegations.Refused(token)) > 0 {
		return Response{}, nil, failed(FailGateway)
	}
	if err != nil {
		common.Warn("fork query worker call failed", zap.String("request_id", frame.RequestID), zap.Error(err))
	}
	if err != nil || result == nil {
		return Response{}, nil, workerFailure(err)
	}
	if result.Type != "result" || result.RequestID != frame.RequestID {
		return Response{}, nil, failed(FailResult)
	}
	if result.Boundary != "" {
		return Response{}, nil, &labError{code: FailBoundary, boundary: result.Boundary}
	}
	if !result.OK {
		if result.Error == nil {
			return Response{}, nil, failed(FailResult)
		}
		exc, err := result.Error.exception()
		if err != nil {
			return Response{}, nil, failed(FailResult)
		}
		resp := routeException(exc)
		resp.workerException, resp.workerExceptionStr = true, exc.Str
		return resp, nil, nil
	}
	ranks, chunks, err := parseRanks(result.Ranks)
	if err != nil {
		return Response{}, nil, err
	}
	if tocEnhance {
		return Response{}, nil, refused(RefuseTocEnhance)
	}
	if useKG {
		return Response{}, nil, refused(RefuseUseKG)
	}
	for _, chunk := range chunks {
		chunk.Pop("vector")
	}
	if enrich && enrichmentReads(chunks) {
		return Response{}, nil, refused(RefuseMetadataEnrich)
	}
	if err := s.checkScope(ctx, ranks, chunks, datasets, docIDs); err != nil {
		return Response{}, nil, err
	}
	if err := s.Delegations.Recheck(ctx, token); err != nil {
		return Response{}, nil, recheckFailure(err)
	}
	return Response{}, &ranked{ranks: ranks, chunks: chunks, rerankFallback: len(result.RerankFallback) > 0}, nil
}

// workerFailure names a worker call that produced no result frame (err nil
// and no result is a worker failure too).
func workerFailure(err error) *labError {
	switch {
	case errors.Is(err, worker.ErrBusy):
		return failed(FailBusy)
	case errors.Is(err, worker.ErrNotStarted):
		return failed(FailStart)
	case errors.Is(err, worker.ErrDeadline):
		return failed(FailDeadline)
	case errors.Is(err, worker.ErrMemory):
		return failed(FailMemory)
	case errors.Is(err, ErrMalformedResult):
		return failed(FailResult)
	}
	return failed(FailWorker)
}

// ranked is the worker's checked answer: its ranks and their chunks with the
// engine's key names, vector popped.
type ranked struct {
	ranks          *pyvalue.Dict
	chunks         []*pyvalue.Dict
	rerankFallback bool
}

// render is the route's success answer: the chunks renamed by APIKeys in the
// worker's key order, the later key winning (a dict comprehension).
func (r *ranked) render() Response {
	mapped := make([]any, len(r.chunks))
	for i, chunk := range r.chunks {
		out := pyvalue.NewDict()
		for _, key := range chunk.Keys() {
			name := key
			if renamed, ok := APIKeys[key]; ok {
				name = renamed
			}
			value, _ := chunk.Get(key)
			out.Set(name, value)
		}
		mapped[i] = out
	}
	r.ranks.Set("chunks", mapped)
	if r.rerankFallback {
		// The answer kept the fused order: marked next to code and data, never stored.
		return answer(http.StatusOK, map[string]any{"code": codeSuccess, "data": r.ranks, "rerank_fallback": true})
	}
	return getResult(codeSuccess, "", r.ranks)
}

// answer is the Retrieve success: the chunks keep the engine's key names.
func (r *ranked) answer() (Answer, error) {
	out := Answer{Chunks: make([]map[string]any, len(r.chunks)), DocAggs: []map[string]any{},
		RerankFallback: r.rerankFallback}
	for i, chunk := range r.chunks {
		out.Chunks[i] = pyvalue.Native(chunk).(map[string]any)
	}
	if aggs, isList := getOr(r.ranks, "doc_aggs", nil).([]any); isList {
		for _, item := range aggs {
			// checkScope admitted only objects.
			out.DocAggs = append(out.DocAggs, pyvalue.Native(item).(map[string]any))
		}
	}
	total, err := r.total()
	if err != nil {
		return Answer{}, errorOf(err)
	}
	out.Total = total
	return out, nil
}

// total is the ranks' total as an int64 (0 when absent).
func (r *ranked) total() (int64, error) {
	switch total := getOr(r.ranks, "total", nil).(type) {
	case *big.Int:
		if !total.IsInt64() {
			return 0, failed(FailResult)
		}
		return total.Int64(), nil
	case float64:
		return int64(total), nil
	case nil:
		return 0, nil
	}
	return 0, failed(FailResult)
}

// warnRerankFallback logs the fork's rerank fallback WARNINGs of one worker
// answer, whatever the route answers.
func warnRerankFallback(requestID string, records []RerankFallback) {
	kinds := make([]string, len(records))
	errs := make([]string, len(records))
	for i, record := range records {
		kinds[i], errs[i] = record.Kind, record.Error
	}
	common.Warn("fork query rerank fell back to the fused order", zap.String("request_id", requestID),
		zap.Strings("kinds", kinds), zap.Strings("errors", errs))
}

// reachable reports whether every model endpoint of the frame is one the
// worker may reach: its (host, port) is in the start frame's allow list, which
// the worker compares as given.
func (s *Shell) reachable(models FrameModels) bool {
	bases := []string{models.Embedding.APIBase}
	if v, ok := models.Vision.(*VisionConfig); ok {
		bases = append(bases, v.APIBase)
	}
	if models.Rerank != nil {
		bases = append(bases, models.Rerank.APIBase)
	}
	for _, base := range bases {
		if !EndpointAllowed(base, s.Endpoints) {
			return false
		}
	}
	return true
}

// EndpointAllowed reports whether a model's api_base is one of the query
// worker's endpoints, as the worker parses and compares it.
func EndpointAllowed(base string, endpoints []worker.Endpoint) bool {
	host, port, ok := visioncanonical.ModelEndpoint(base, "http")
	if !ok {
		return false
	}
	for _, e := range endpoints {
		if e.Host == host && e.Port == port {
			return true
		}
	}
	return false
}

// recheckFailure names a failed release recheck: a revocation, a vanished
// document or an expired delegation is FailRecheck; anything else (the wrapped
// database error) is a failed read, never a revocation.
func recheckFailure(err error) *labError {
	for _, named := range []error{forkquery.ErrAccessRevoked, forkquery.ErrDocumentGone,
		forkquery.ErrDelegationExpired, forkquery.ErrUnknownDelegation} {
		if errors.Is(err, named) {
			return failed(FailRecheck)
		}
	}
	return failed(FailStore)
}

func (s *Shell) requestID() string {
	if s.NewRequestID != nil {
		return s.NewRequestID()
	}
	raw := make([]byte, 12)
	_, _ = rand.Read(raw)
	return "q-" + hex.EncodeToString(raw)
}

// parseRanks reads the worker's ranks: an object whose chunks are objects, key
// order kept (the key mapping's collisions resolve by it, as in the fork).
func parseRanks(raw json.RawMessage) (*pyvalue.Dict, []*pyvalue.Dict, error) {
	parsed, err := pyvalue.JSONLoads(string(raw), maxJSONDepth, pyvalue.SurrogateRefuse)
	ranks, ok := parsed.(*pyvalue.Dict)
	if err != nil || !ok {
		return nil, nil, failed(FailResult)
	}
	list, ok := getOr(ranks, "chunks", nil).([]any)
	if !ok {
		return nil, nil, failed(FailResult)
	}
	chunks := make([]*pyvalue.Dict, len(list))
	for i, item := range list {
		if chunks[i], ok = item.(*pyvalue.Dict); !ok {
			return nil, nil, failed(FailResult)
		}
	}
	return ranks, chunks, nil
}

// checkScope is the response scope check (plan v2 Q1-4, F11): every chunk's
// dataset is delegated, and every chunk's and doc_aggs' document is a delegated
// document, or with no document restriction a document of a delegated dataset.
func (s *Shell) checkScope(ctx context.Context, ranks *pyvalue.Dict, chunks []*pyvalue.Dict, datasets []forkquery.Dataset,
	docIDs []string) error {
	kbSet := map[string]bool{}
	var kbIDs []string
	for _, ds := range datasets {
		kbSet[ds.ID] = true
		kbIDs = append(kbIDs, ds.ID)
	}
	var docs []string
	for _, chunk := range chunks {
		kb, _ := getOr(chunk, "kb_id", nil).(string)
		doc, isText := getOr(chunk, "doc_id", nil).(string)
		if !kbSet[kb] || !isText {
			return failed(FailScope)
		}
		docs = append(docs, doc)
	}
	switch aggs := getOr(ranks, "doc_aggs", nil).(type) {
	case []any:
		for _, item := range aggs {
			agg, isObj := item.(*pyvalue.Dict)
			if !isObj {
				return failed(FailScope)
			}
			doc, isText := getOr(agg, "doc_id", nil).(string)
			if !isText {
				return failed(FailScope)
			}
			docs = append(docs, doc)
		}
	case *pyvalue.Dict:
		if aggs.Len() > 0 {
			return failed(FailScope)
		}
	default:
		return failed(FailScope)
	}
	if len(docs) == 0 {
		return nil
	}
	if docIDs != nil {
		allowed := map[string]bool{}
		for _, id := range docIDs {
			allowed[id] = true
		}
		for _, doc := range docs {
			if !allowed[doc] {
				return failed(FailScope)
			}
		}
		return nil
	}
	present, err := s.Store.DocumentsInDatasets(ctx, distinctSorted(docs), kbIDs)
	if err != nil {
		return failed(FailStore)
	}
	for _, doc := range docs {
		if !present[doc] {
			return failed(FailScope)
		}
	}
	return nil
}
