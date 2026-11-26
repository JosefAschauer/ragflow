package forkquery

import (
	"encoding/json"
	"errors"
	"math"
	"reflect"
	"regexp"
	"strconv"

	"ragflow/internal/ingestion/forkindex"
)

// Bounds of the admitted shapes. Query limits follow knn_top_k (default 1024)
// and the datasets' vision_topk / vision_candidate_k / vision_sparse_topk /
// vision_global_prefetch_k (20 / 128 / 24 / 512), none of which the route or
// the worker bounds, so checkLimit only refuses what Qdrant cannot parse.
// Every scroll page is DEFAULT_SCROLL_BATCH_SIZE (qdrant_conn.py).
const (
	scrollLimit     = 256
	maxVectorLength = 1 << 16
	maxMultiRows    = 1 << 12
)

// The fork's vector names (qdrant_conn.py, vision_rag.py).
const (
	denseVector        = "dense"
	sparseVector       = "sparse"
	visionDenseVector  = "vision_dense"
	visionLateVector   = "vision_late"
	visionGlobalVector = "vision_global"
)

// Shape ids, as in q1a/inventory.md. S19 includes its optional top-level
// score_threshold and quantization rescore params, which slice Q1-c recorded
// (the inventory's fixture had neither). S24/S25 are the visual-graph
// neighbour expansion's reads (inventory section (f), q1vg_plan.md); the
// answer path's group hydration sends S25 too. S26-S28
// are the answer path's document-metadata reads on ragflow_doc_meta_<tenant>
// (w2c_audit.md §2, recorded in testdata/doc_meta_requests.json): one document
// by id (S26, DocMetadataService.get), every document of datasets (S27,
// get_flatted_meta_by_kbs) and named documents of one dataset (S28,
// get_metadata_for_documents). S29/S30 are the answer path's section reads on
// a text collection (s3c_design.md §2, recorded in
// testdata/answer_requests.json): the page window of one document
// (S29, section_evidence.py PageChunks.prefetch) and one page of one document
// (S30, the continuation pull-in of vision_pipeline.py). S23s is the split
// stage 1 of a stages-3 vision query on a collection with vision_global
// (RC-247, recorded in testdata/rc247_stages3_requests.json).
const (
	shapeHybrid         = "S2/S10/S13/S15"
	shapeDense          = "S14"
	shapeVision         = "S19"
	shapeVisionSplit    = "S23s"
	shapeVisionSparse   = "S20"
	shapeDocumentScroll = "S16"
	shapeHydration      = "S21"
	shapeGroupText      = "S18"
	shapeGroupVision    = "S22"
	shapeRetrieve       = "S17"
	shapeVisualGraph    = "S24"
	shapeNeighbourFetch = "S25"
	shapeDocMeta        = "S26"
	shapeMetaByKBs      = "S27"
	shapeMetaByIDs      = "S28"
	shapeSectionPages   = "S29"
	shapeContinuation   = "S30"
)

// The visual-graph relation rows the fork reads at query time
// (rag/visual_graph.py: VISUAL_GRAPH_MARKER_FIELD/VISUAL_GRAPH_MARKER,
// VISUALLY_SIMILAR_REL; search.py _expand_visual_neighbors). Pinning the values
// keeps the refused GraphRAG shapes S4/S6 (kb_id + knowledge_graph_kwd, with or
// without visual_graph_kwd and entities_kwd) refused.
var visualGraphMarkers = map[string]string{
	"knowledge_graph_kwd": "relation",
	"visual_graph_kwd":    "vg1",
	"important_kwd":       "visually_similar",
}

// figureName is a visual-graph figure node name, fig:<doc_id>:<page>:<point id>
// (visual_graph.py figure_node_name): the names the fork sends are those of the
// request's own vision candidates.
var figureName = regexp.MustCompile(`^fig:([A-Za-z0-9-]{1,64}):[0-9]{1,9}:[A-Za-z0-9-]{1,64}$`)

// refusal is a request the gateway does not admit; code is its X-Lab-Refusal.
type refusal struct{ code string }

func (r *refusal) Error() string { return "forkquery: refused " + r.code }

func refuse(code string) error { return &refusal{code} }

func refusalCode(err error) string {
	var r *refusal
	if errors.As(err, &r) {
		return r.code
	}
	return RefusalBody
}

func number(value any) (float64, bool) {
	n, ok := value.(json.Number)
	if !ok {
		return 0, false
	}
	f, err := n.Float64()
	return f, err == nil && !math.IsInf(f, 0) && !math.IsNaN(f)
}

// limitValue reads a non-negative integer that fits Qdrant's usize: limits,
// integer point ids and sparse indices.
func limitValue(value any) (uint64, bool) {
	n, ok := value.(json.Number)
	if !ok {
		return 0, false
	}
	v, err := strconv.ParseUint(n.String(), 10, 64)
	return v, err == nil
}

// checkLimit admits any positive integer limit Qdrant parses. Its REST API
// reads limit as usize: Qdrant 1.19.0 (the lab's qdrant-go) accepts
// 18446744073709551615 and answers 18446744073709551616 and -1 with "expected
// usize", and 0 with "must be 1 or larger". The route and the worker admit any
// knn_top_k > 0 (chunk_api.py, canonical_query.py), so a tighter bound would
// refuse mid-computation a request the fork answers.
func checkLimit(value any) (uint64, error) {
	v, ok := limitValue(value)
	if !ok || v < 1 {
		return 0, refuse(RefusalLimit)
	}
	return v, nil
}

func denseQuery(value any) bool {
	list, ok := value.([]any)
	if !ok || len(list) == 0 || len(list) > maxVectorLength {
		return false
	}
	for _, item := range list {
		if _, ok := number(item); !ok {
			return false
		}
	}
	return true
}

func multiVectorQuery(value any) bool {
	rows, ok := value.([]any)
	if !ok || len(rows) == 0 || len(rows) > maxMultiRows {
		return false
	}
	for _, row := range rows {
		if !denseQuery(row) {
			return false
		}
	}
	return true
}

func sparseQuery(value any) bool {
	sparse, err := forkindex.StrictObject(value, "indices", "values")
	if err != nil || len(sparse) != 2 {
		return false
	}
	indices, ok1 := sparse["indices"].([]any)
	values, ok2 := sparse["values"].([]any)
	if !ok1 || !ok2 || len(indices) == 0 || len(indices) != len(values) || len(indices) > maxVectorLength {
		return false
	}
	for i := range indices {
		if v, ok := limitValue(indices[i]); !ok || v > math.MaxUint32 {
			return false
		}
		if _, ok := number(values[i]); !ok {
			return false
		}
	}
	return true
}

// nearest unwraps the client's {"nearest": <query>} wrapper.
func nearest(value any) (any, bool) {
	wrapper, err := forkindex.StrictObject(value, "nearest")
	if err != nil || len(wrapper) != 1 {
		return nil, false
	}
	return wrapper["nearest"], true
}

// requireKeys checks that body is an object with all of required and any of
// optional, nothing else.
func requireKeys(value any, required []string, optional ...string) (map[string]any, error) {
	obj, err := forkindex.StrictObject(value, append(append([]string(nil), required...), optional...)...)
	if err != nil {
		return nil, refuse(RefusalBody)
	}
	for _, key := range required {
		if _, ok := obj[key]; !ok {
			return nil, refuse(RefusalBody)
		}
	}
	return obj, nil
}

func isFalse(value any) bool { return value == false }
func isTrue(value any) bool  { return value == true }

// readEnvelope checks the with_payload/with_vector pair every admitted query
// and scroll carries: payload on, no vectors.
func readEnvelope(obj map[string]any) error {
	if !isTrue(obj["with_payload"]) {
		return refuse(RefusalBody)
	}
	if !isFalse(obj["with_vector"]) {
		return refuse(RefusalWithVector)
	}
	return nil
}

// ---------------------------------------------------------------- filters

// leafSpec is one admitted filter: the match-value and match-any keys it must
// and may carry, its is_empty exclusions and its must_not clauses
// (qdrant_conn.py _build_filter on the conditions search.py and the answer
// path build).
type leafSpec struct {
	valueRequired []string
	anyRequired   []string
	anyOptional   []string
	// docRequiredWhenRestricted makes doc_id required when the delegation
	// names documents.
	docRequiredWhenRestricted bool
	emptyRequired             []string
	emptyOptional             []string
	availableInt              bool // must_not available_int < 1
	visionContextOnly         bool // must_not vision_context_only_b == true
	// structureGraphRows: must_not knowledge_graph_kwd any [entity, relation]
	// (inv-229, RC-12 (c): search.py _exclude_structure_graph_rows on ranked
	// text retrieval only; the vision leaves never carry it).
	structureGraphRows bool
}

var (
	// Text retrieval leaves (S2/S10/S13/S15 prefetches, S14): kb_id, the
	// group and navigation exclusions, compile_kwd when compilation is off,
	// the structure-row exclusion.
	textSearchLeaf = leafSpec{anyRequired: []string{"kb_id"}, anyOptional: []string{"doc_id"}, docRequiredWhenRestricted: true,
		emptyRequired: []string{"artifact_group_kind", "navigation_kind_kwd"}, emptyOptional: []string{"compile_kwd"}, availableInt: true,
		structureGraphRows: true}
	// S16: the zero-hit retry scrolls the same filter; it runs only with doc_id.
	documentScrollLeaf = leafSpec{anyRequired: []string{"kb_id", "doc_id"},
		emptyRequired: []string{"artifact_group_kind", "navigation_kind_kwd"}, emptyOptional: []string{"compile_kwd"}, availableInt: true,
		structureGraphRows: true}
	// Vision retrieval leaves (S19 prefetch, the S23s base filter, S20).
	visionSearchLeaf = leafSpec{anyRequired: []string{"kb_id"}, anyOptional: []string{"doc_id"}, docRequiredWhenRestricted: true,
		emptyRequired: []string{"artifact_group_kind", "navigation_kind_kwd"}, availableInt: true, visionContextOnly: true}
	// S21: hydration of vision hits' source chunks by id (no doc_id, even when
	// the request names documents: the response is checked instead).
	hydrationLeaf = leafSpec{anyRequired: []string{"id", "kb_id"}, availableInt: true}
	// S18/S22: group display lookups of a page's members.
	groupLeaf = leafSpec{anyRequired: []string{"id", "doc_id", "kb_id"}}
	// S29: the section step's page window of one document, every exclusion
	// unconditional (section_evidence.py PageChunks.prefetch).
	sectionPagesLeaf = leafSpec{valueRequired: []string{"doc_id"}, anyRequired: []string{"kb_id", "page_num_int"},
		emptyRequired: []string{"artifact_group_kind", "compile_kwd", "navigation_kind_kwd"}, availableInt: true}
	// S30: the next page of a selected chunk's page (vision_pipeline.py).
	continuationLeaf = leafSpec{valueRequired: []string{"doc_id", "page_num_int"}, anyRequired: []string{"kb_id"},
		emptyRequired: []string{"navigation_kind_kwd"}, availableInt: true}
)

// parseFilter reads a filter of match-any, match-value and is_empty must
// clauses (each key once across all three) and an optional must_not list.
func parseFilter(value any) (filter map[string]any, matches map[string][]any, values map[string]any, empties map[string]struct{}, err error) {
	filter, err = forkindex.StrictObject(value, "must", "must_not")
	if err != nil {
		return nil, nil, nil, nil, refuse(RefusalFilter)
	}
	must, ok := filter["must"].([]any)
	if !ok || len(must) == 0 {
		return nil, nil, nil, nil, refuse(RefusalFilter)
	}
	matches = map[string][]any{}
	values = map[string]any{}
	empties = map[string]struct{}{}
	seen := map[string]struct{}{}
	for _, clause := range must {
		key, list, isAny := matchAnyClause(clause)
		var scalar any
		isValue := false
		if !isAny {
			key, scalar, isValue = matchValueClause(clause)
		}
		isEmpty := false
		if !isAny && !isValue {
			key, isEmpty = isEmptyClause(clause)
			if !isEmpty {
				return nil, nil, nil, nil, refuse(RefusalFilter)
			}
		}
		if _, dup := seen[key]; dup {
			return nil, nil, nil, nil, refuse(RefusalFilter)
		}
		seen[key] = struct{}{}
		switch {
		case isAny:
			matches[key] = list
		case isValue:
			values[key] = scalar
		default:
			empties[key] = struct{}{}
		}
	}
	return filter, matches, values, empties, nil
}

// checkFilter admits value as spec scoped to e. The clause sets are checked
// before any scope, so a leaf refuses a foreign clause as filter whatever its
// values.
func (e *delegation) checkFilter(value any, spec leafSpec) error {
	filter, matches, values, empties, err := parseFilter(value)
	if err != nil {
		return err
	}
	if err := sameKeys(values, spec.valueRequired, nil); err != nil {
		return err
	}
	if err := sameKeys(matches, spec.anyRequired, spec.anyOptional); err != nil {
		return err
	}
	if err := sameSet(empties, spec.emptyRequired, spec.emptyOptional); err != nil {
		return err
	}
	if err := checkMustNot(filter, spec); err != nil {
		return err
	}
	if err := e.checkScopeValues(matches["kb_id"], e.kbs, RefusalKBScope); err != nil {
		return err
	}
	docs, ok := matches["doc_id"]
	if doc, isValue := values["doc_id"]; isValue {
		docs, ok = []any{doc}, true
	}
	if ok {
		if e.docs != nil {
			if err := e.checkScopeValues(docs, e.docs, RefusalDocScope); err != nil {
				return err
			}
		} else if err := stringList(docs); err != nil {
			return err
		}
	} else if e.docs != nil && spec.docRequiredWhenRestricted {
		return refuse(RefusalDocScope)
	}
	if ids, ok := matches["id"]; ok {
		if err := stringList(ids); err != nil {
			return err
		}
	}
	if pages, ok := matches["page_num_int"]; ok {
		if len(pages) == 0 {
			return refuse(RefusalFilter)
		}
		for _, page := range pages {
			if _, ok := limitValue(page); !ok {
				return refuse(RefusalFilter)
			}
		}
	}
	if page, ok := values["page_num_int"]; ok {
		if _, ok := limitValue(page); !ok {
			return refuse(RefusalFilter)
		}
	}
	return nil
}

// checkVisualGraphFilter admits the relation scroll of _expand_visual_neighbors
// (S24): the three pinned marker values, exactly one of from_entity_kwd and
// to_entity_kwd holding figure names, kb_id within the delegation, no
// exclusion (the rows are stored available_int 0, so the fork sends none).
// When the delegation names documents, every name's document is one of them:
// the names are the figure names of the request's own vision candidates, which
// the vision search restricted to those documents.
func (e *delegation) checkVisualGraphFilter(value any) error {
	filter, matches, values, empties, err := parseFilter(value)
	if err != nil {
		return err
	}
	if _, ok := filter["must_not"]; ok || len(empties) != 0 || len(values) != 0 {
		return refuse(RefusalFilter)
	}
	if err := sameKeys(matches, []string{"kb_id", "knowledge_graph_kwd", "visual_graph_kwd", "important_kwd"},
		[]string{"from_entity_kwd", "to_entity_kwd"}); err != nil {
		return err
	}
	for key, want := range visualGraphMarkers {
		if !reflect.DeepEqual(matches[key], []any{want}) {
			return refuse(RefusalFilter)
		}
	}
	names, from := matches["from_entity_kwd"]
	if to, ok := matches["to_entity_kwd"]; ok == from {
		return refuse(RefusalFilter)
	} else if ok {
		names = to
	}
	if err := stringList(names); err != nil {
		return err
	}
	for _, item := range names {
		m := figureName.FindStringSubmatch(item.(string))
		if m == nil {
			return refuse(RefusalFilter)
		}
		if e.docs != nil {
			if _, ok := e.docs[m[1]]; !ok {
				return refuse(RefusalDocScope)
			}
		}
	}
	return e.checkScopeValues(matches["kb_id"], e.kbs, RefusalKBScope)
}

func sameKeys[V any](matches map[string]V, required, optional []string) error {
	set := make(map[string]struct{}, len(matches))
	for key := range matches {
		set[key] = struct{}{}
	}
	return sameSet(set, required, optional)
}

// sameSet checks that got holds every required key and otherwise only
// optional ones.
func sameSet(got map[string]struct{}, required, optional []string) error {
	allowed := map[string]struct{}{}
	for _, key := range required {
		if _, ok := got[key]; !ok {
			return refuse(RefusalFilter)
		}
		allowed[key] = struct{}{}
	}
	for _, key := range optional {
		allowed[key] = struct{}{}
	}
	for key := range got {
		if _, ok := allowed[key]; !ok {
			return refuse(RefusalFilter)
		}
	}
	return nil
}

func stringList(list []any) error {
	if len(list) == 0 {
		return refuse(RefusalFilter)
	}
	for _, item := range list {
		if s, ok := item.(string); !ok || s == "" {
			return refuse(RefusalFilter)
		}
	}
	return nil
}

func (e *delegation) checkScopeValues(list []any, scope map[string]struct{}, code string) error {
	if err := stringList(list); err != nil {
		return err
	}
	for _, item := range list {
		if _, ok := scope[item.(string)]; !ok {
			return refuse(code)
		}
	}
	return nil
}

// matchAnyClause reads {"key": k, "match": {"any": [...]}}.
func matchAnyClause(clause any) (string, []any, bool) {
	obj, err := forkindex.StrictObject(clause, "key", "match")
	if err != nil || len(obj) != 2 {
		return "", nil, false
	}
	key, ok := obj["key"].(string)
	if !ok {
		return "", nil, false
	}
	match, err := forkindex.StrictObject(obj["match"], "any")
	if err != nil || len(match) != 1 {
		return "", nil, false
	}
	list, ok := match["any"].([]any)
	return key, list, ok
}

// matchValueClause reads {"key": k, "match": {"value": v}}.
func matchValueClause(clause any) (string, any, bool) {
	obj, err := forkindex.StrictObject(clause, "key", "match")
	if err != nil || len(obj) != 2 {
		return "", nil, false
	}
	key, ok := obj["key"].(string)
	if !ok {
		return "", nil, false
	}
	match, err := forkindex.StrictObject(obj["match"], "value")
	if err != nil || len(match) != 1 {
		return "", nil, false
	}
	return key, match["value"], true
}

// isEmptyClause reads {"is_empty": {"key": k}}.
func isEmptyClause(clause any) (string, bool) {
	obj, err := forkindex.StrictObject(clause, "is_empty")
	if err != nil || len(obj) != 1 {
		return "", false
	}
	field, err := forkindex.StrictObject(obj["is_empty"], "key")
	if err != nil || len(field) != 1 {
		return "", false
	}
	key, ok := field["key"].(string)
	return key, ok
}

// checkMustNot admits exactly the spec's must_not clauses, in any order:
// available_int < 1, vision_context_only_b == true and knowledge_graph_kwd any
// [entity, relation].
func checkMustNot(filter map[string]any, spec leafSpec) error {
	raw, present := filter["must_not"]
	want := 0
	if spec.availableInt {
		want++
	}
	if spec.visionContextOnly {
		want++
	}
	if spec.structureGraphRows {
		want++
	}
	if !present {
		if want == 0 {
			return nil
		}
		return refuse(RefusalFilter)
	}
	list, ok := raw.([]any)
	if !ok || len(list) != want {
		return refuse(RefusalFilter)
	}
	seenAvailable, seenContext, seenStructure := false, false, false
	for _, clause := range list {
		switch {
		case spec.availableInt && !seenAvailable && availableClause(clause):
			seenAvailable = true
		case spec.visionContextOnly && !seenContext && contextOnlyClause(clause):
			seenContext = true
		case spec.structureGraphRows && !seenStructure && structureGraphRowsClause(clause):
			seenStructure = true
		default:
			return refuse(RefusalFilter)
		}
	}
	return nil
}

func availableClause(clause any) bool {
	obj, err := forkindex.StrictObject(clause, "key", "range")
	if err != nil || len(obj) != 2 || obj["key"] != "available_int" {
		return false
	}
	rng, err := forkindex.StrictObject(obj["range"], "lt")
	if err != nil || len(rng) != 1 {
		return false
	}
	v, ok := number(rng["lt"])
	return ok && v == 1
}

func contextOnlyClause(clause any) bool {
	obj, err := forkindex.StrictObject(clause, "key", "match")
	if err != nil || len(obj) != 2 || obj["key"] != "vision_context_only_b" {
		return false
	}
	match, err := forkindex.StrictObject(obj["match"], "value")
	return err == nil && len(match) == 1 && match["value"] == true
}

// structureGraphRowsClause is search.py _exclude_structure_graph_rows as
// qdrant_conn.py _build_filter renders it: exactly the kinds of
// structure_rows.STRUCTURE_GRAPH_ROW_KINDS, in their order.
func structureGraphRowsClause(clause any) bool {
	obj, err := forkindex.StrictObject(clause, "key", "match")
	if err != nil || len(obj) != 2 || obj["key"] != "knowledge_graph_kwd" {
		return false
	}
	match, err := forkindex.StrictObject(obj["match"], "any")
	if err != nil || len(match) != 1 {
		return false
	}
	kinds, ok := match["any"].([]any)
	return ok && len(kinds) == 2 && kinds[0] == "entity" && kinds[1] == "relation"
}

// ---------------------------------------------------------------- queries

// checkQuery admits a points/query body on a collection of kind.
func (e *delegation) checkQuery(kind collectionKind, body any) (string, error) {
	top, ok := body.(map[string]any)
	if !ok {
		return "", refuse(RefusalBody)
	}
	switch kind {
	case textCollection:
		if _, ok := top["prefetch"]; ok {
			return shapeHybrid, e.checkHybrid(body)
		}
		return shapeDense, e.checkDenseOnly(body)
	case visionCollection:
		if _, ok := top["prefetch"]; ok {
			return e.checkMaxSim(body)
		}
		return shapeVisionSparse, e.checkVisionSparse(body)
	}
	return "", refuse(RefusalRoute)
}

// checkHybrid admits _query_points_hybrid: a dense and a token-sparse
// prefetch with one filter, fused by RRF, every limit equal.
func (e *delegation) checkHybrid(body any) error {
	top, err := requireKeys(body, []string{"prefetch", "query", "limit", "with_vector", "with_payload"})
	if err != nil {
		return err
	}
	if err := readEnvelope(top); err != nil {
		return err
	}
	if !reflect.DeepEqual(top["query"], map[string]any{"fusion": "rrf"}) {
		return refuse(RefusalBody)
	}
	limit, err := checkLimit(top["limit"])
	if err != nil {
		return err
	}
	prefetch, ok := top["prefetch"].([]any)
	if !ok || len(prefetch) != 2 {
		return refuse(RefusalBody)
	}
	dense, err := requireKeys(prefetch[0], []string{"query", "using", "filter", "limit"}, "score_threshold")
	if err != nil {
		return err
	}
	sparse, err := requireKeys(prefetch[1], []string{"query", "using", "filter", "limit"})
	if err != nil {
		return err
	}
	if dense["using"] != denseVector || !denseQuery(dense["query"]) || sparse["using"] != sparseVector || !sparseQuery(sparse["query"]) {
		return refuse(RefusalBody)
	}
	if threshold, ok := dense["score_threshold"]; ok {
		if _, ok := number(threshold); !ok {
			return refuse(RefusalBody)
		}
	}
	for _, leg := range []map[string]any{dense, sparse} {
		v, err := checkLimit(leg["limit"])
		if err != nil {
			return err
		}
		if v != limit {
			return refuse(RefusalLimit)
		}
	}
	if !reflect.DeepEqual(dense["filter"], sparse["filter"]) {
		return refuse(RefusalFilter)
	}
	if err := e.checkFilter(dense["filter"], textSearchLeaf); err != nil {
		return err
	}
	return e.checkFilter(sparse["filter"], textSearchLeaf)
}

// checkDenseOnly admits _search_points (an empty token-sparse query, S14).
func (e *delegation) checkDenseOnly(body any) error {
	top, err := requireKeys(body, []string{"query", "using", "filter", "limit", "with_vector", "with_payload"}, "score_threshold")
	if err != nil {
		return err
	}
	if err := readEnvelope(top); err != nil {
		return err
	}
	query, ok := nearest(top["query"])
	if !ok || top["using"] != denseVector || !denseQuery(query) {
		return refuse(RefusalBody)
	}
	if threshold, ok := top["score_threshold"]; ok {
		if _, ok := number(threshold); !ok {
			return refuse(RefusalBody)
		}
	}
	if _, err := checkLimit(top["limit"]); err != nil {
		return err
	}
	return e.checkFilter(top["filter"], textSearchLeaf)
}

// checkMaxSim admits _query_points_multivector as search.py's vision branch
// calls it: one vision_dense stage-1 prefetch (filtered, S19), or on a
// collection with vision_global the split stage 1 (S23s, checkSplitStage1);
// an optional score threshold and the quantization rescore params.
func (e *delegation) checkMaxSim(body any) (string, error) {
	top, err := requireKeys(body, []string{"prefetch", "query", "using", "limit", "with_vector", "with_payload"}, "score_threshold", "params")
	if err != nil {
		return "", err
	}
	if err := readEnvelope(top); err != nil {
		return "", err
	}
	query, ok := nearest(top["query"])
	if !ok || top["using"] != visionLateVector || !multiVectorQuery(query) {
		return "", refuse(RefusalBody)
	}
	if threshold, ok := top["score_threshold"]; ok {
		if v, ok := number(threshold); !ok || v <= 0 {
			return "", refuse(RefusalBody)
		}
	}
	if params, ok := top["params"]; ok && !rescoreParams(params) {
		return "", refuse(RefusalBody)
	}
	if _, err := checkLimit(top["limit"]); err != nil {
		return "", err
	}
	prefetch, ok := top["prefetch"].([]any)
	if !ok {
		return "", refuse(RefusalBody)
	}
	switch len(prefetch) {
	case 1:
		stage1, _, err := plainStage1(prefetch[0])
		if err != nil {
			return "", err
		}
		return shapeVision, e.checkFilter(stage1["filter"], visionSearchLeaf)
	case 2:
		return shapeVisionSplit, e.checkSplitStage1(query, prefetch[0], prefetch[1])
	}
	return "", refuse(RefusalBody)
}

// plainStage1 checks a vision_dense stage-1 prefetch: query, using, filter
// and limit, nothing else (a nested prefetch is refused), and returns it with
// its limit.
func plainStage1(value any) (map[string]any, uint64, error) {
	stage, err := requireKeys(value, []string{"query", "using", "filter", "limit"})
	if err != nil {
		return nil, 0, err
	}
	if stage["using"] != visionDenseVector || !multiVectorQuery(stage["query"]) {
		return nil, 0, refuse(RefusalBody)
	}
	limit, err := checkLimit(stage["limit"])
	if err != nil {
		return nil, 0, err
	}
	return stage, limit, nil
}

// checkSplitStage1 admits the split stage 1 qdrant_conn.py
// _query_points_multivector sends to a collection with vision_global (RC-247,
// invariant 262): the global cascade, whose nested vision_global prefetch
// keeps the points holding that vector ({"must": [<base>, has_vector]}),
// beside a plain vision_dense prefetch of the points without it ({"must":
// [<base>], "must_not": [has_vector]}). The base filter is the same on both
// branches and admitted as the vision leaf; both branches carry the final
// MaxSim query (search.py sends prefetch_vector=query_multivector) and the same
// stage-1 limit, and the nested global limit is at least that limit
// (max(global_prefetch_k, stage1_limit)). The base-less forms carry no kb_id
// scope.
func (e *delegation) checkSplitStage1(final, first, second any) error {
	cascade, err := requireKeys(first, []string{"query", "using", "limit", "prefetch"})
	if err != nil {
		return err
	}
	if cascade["using"] != visionDenseVector || !multiVectorQuery(cascade["query"]) {
		return refuse(RefusalBody)
	}
	limit, err := checkLimit(cascade["limit"])
	if err != nil {
		return err
	}
	// The cascade nests one prefetch object (not a list).
	global, err := requireKeys(cascade["prefetch"], []string{"query", "using", "filter", "limit"})
	if err != nil {
		return err
	}
	if global["using"] != visionGlobalVector || !denseQuery(global["query"]) {
		return refuse(RefusalBody)
	}
	globalLimit, err := checkLimit(global["limit"])
	if err != nil {
		return err
	}
	if globalLimit < limit {
		return refuse(RefusalLimit)
	}
	withGlobal, err := forkindex.StrictObject(global["filter"], "must")
	must, ok := withGlobal["must"].([]any)
	if err != nil || !ok || len(must) != 2 || !hasGlobalVector(must[1]) {
		return refuse(RefusalFilter)
	}
	plain, plainLimit, err := plainStage1(second)
	if err != nil {
		return err
	}
	withoutGlobal, err := forkindex.StrictObject(plain["filter"], "must", "must_not")
	plainMust, mustOK := withoutGlobal["must"].([]any)
	mustNot, mustNotOK := withoutGlobal["must_not"].([]any)
	if err != nil || !mustOK || !mustNotOK || len(plainMust) != 1 || len(mustNot) != 1 || !hasGlobalVector(mustNot[0]) {
		return refuse(RefusalFilter)
	}
	if !reflect.DeepEqual(cascade["query"], plain["query"]) || !reflect.DeepEqual(cascade["query"], final) {
		return refuse(RefusalBody)
	}
	if plainLimit != limit {
		return refuse(RefusalLimit)
	}
	if !reflect.DeepEqual(must[0], plainMust[0]) {
		return refuse(RefusalFilter)
	}
	return e.checkFilter(must[0], visionSearchLeaf)
}

// hasGlobalVector reports whether clause is exactly {"has_vector":
// "vision_global"}.
func hasGlobalVector(clause any) bool {
	condition, err := forkindex.StrictObject(clause, "has_vector")
	return err == nil && len(condition) == 1 && condition["has_vector"] == visionGlobalVector
}

// rescoreParams admits exactly {"quantization": {"rescore": true,
// "oversampling": 2.0}} (search.py: quantized vision collections).
func rescoreParams(value any) bool {
	params, err := forkindex.StrictObject(value, "quantization")
	if err != nil || len(params) != 1 {
		return false
	}
	quant, err := forkindex.StrictObject(params["quantization"], "rescore", "oversampling")
	if err != nil || len(quant) != 2 || quant["rescore"] != true {
		return false
	}
	v, ok := number(quant["oversampling"])
	return ok && v == 2
}

// checkVisionSparse admits _query_points_sparse on a vision collection (S20).
func (e *delegation) checkVisionSparse(body any) error {
	top, err := requireKeys(body, []string{"query", "using", "filter", "limit", "with_vector", "with_payload"})
	if err != nil {
		return err
	}
	if err := readEnvelope(top); err != nil {
		return err
	}
	query, ok := nearest(top["query"])
	if !ok || top["using"] != sparseVector || !sparseQuery(query) {
		return refuse(RefusalBody)
	}
	if _, err := checkLimit(top["limit"]); err != nil {
		return err
	}
	return e.checkFilter(top["filter"], visionSearchLeaf)
}

// ---------------------------------------------------------------- scrolls

// checkScroll admits a first scroll page (no offset) on a collection of kind.
// The gateway checks every page's points as well: S21 carries no doc_id.
// The doc-meta kind is settled before the key switch: S27's kb-only filter
// and S28's match-value clause are no text shape. A text filter with a
// match-value doc_id is a section read: S29 with a page list, S30 otherwise.
func (e *delegation) checkScroll(kind collectionKind, body map[string]any) (string, error) {
	top, err := requireKeys(body, []string{"filter", "limit", "with_payload", "with_vector"})
	if err != nil {
		return "", err
	}
	if err := readEnvelope(top); err != nil {
		return "", err
	}
	if v, ok := limitValue(top["limit"]); !ok || v != scrollLimit {
		return "", refuse(RefusalLimit)
	}
	filter, ok := top["filter"].(map[string]any)
	if !ok {
		return "", refuse(RefusalFilter)
	}
	keys, values := filterMatchKeys(filter)
	switch {
	case kind == docMetaCollection:
		return e.checkMetaFilter(filter)
	case kind == visionCollection:
		return shapeGroupVision, e.checkFilter(filter, groupLeaf)
	case keys["visual_graph_kwd"]:
		// S24 runs only after the vision branch produced candidates and only
		// for a dataset with the visual graph on: any other delegation never
		// sends it.
		if !e.Vision || !e.VisualGraph {
			return "", refuse(RefusalFilter)
		}
		return shapeVisualGraph, e.checkVisualGraphFilter(filter)
	case keys["id"] && keys["doc_id"]:
		return shapeGroupText, e.checkFilter(filter, groupLeaf)
	case keys["id"]:
		return shapeHydration, e.checkFilter(filter, hydrationLeaf)
	case values["doc_id"] && keys["page_num_int"]:
		return shapeSectionPages, e.checkFilter(filter, sectionPagesLeaf)
	case values["doc_id"]:
		return shapeContinuation, e.checkFilter(filter, continuationLeaf)
	default:
		return shapeDocumentScroll, e.checkFilter(filter, documentScrollLeaf)
	}
}

// checkMetaFilter admits the doc-meta scrolls of DocMetadataService
// (qdrant_conn.py _build_filter on its conditions), scoped to the delegation's
// datasets only (w2c_audit.md §4): a must list and nothing else, holding either
// one kb_id match-any clause of delegated datasets (S27: every document of the
// datasets, the kbs of several delegated tenants allowed on one tenant's
// collection as the fork sends them) or exactly a kb_id match-value clause
// naming one delegated dataset and an id match-any clause of document ids
// (S28). The ids are not checked against the delegation's documents: S27
// returns every document of the datasets anyway, and the fork's answer scope is
// wider than the request's documents.
func (e *delegation) checkMetaFilter(filter map[string]any) (string, error) {
	strict, err := forkindex.StrictObject(filter, "must")
	if err != nil || len(strict) != 1 {
		return "", refuse(RefusalFilter)
	}
	must, ok := strict["must"].([]any)
	if !ok {
		return "", refuse(RefusalFilter)
	}
	switch len(must) {
	case 1:
		key, kbs, ok := matchAnyClause(must[0])
		if !ok || key != "kb_id" {
			return "", refuse(RefusalFilter)
		}
		return shapeMetaByKBs, e.checkScopeValues(kbs, e.kbs, RefusalKBScope)
	case 2:
		var kb any
		var ids []any
		for _, clause := range must {
			if key, value, ok := matchValueClause(clause); ok && key == "kb_id" && kb == nil {
				kb = value
				continue
			}
			if key, list, ok := matchAnyClause(clause); ok && key == "id" && ids == nil {
				ids = list
				continue
			}
			return "", refuse(RefusalFilter)
		}
		if kb == nil || ids == nil {
			return "", refuse(RefusalFilter)
		}
		if err := e.checkScopeValues([]any{kb}, e.kbs, RefusalKBScope); err != nil {
			return "", err
		}
		return shapeMetaByIDs, stringList(ids)
	}
	return "", refuse(RefusalFilter)
}

// filterMatchKeys returns the keys of the filter's match-any and match-value
// clauses; it only selects the spec, which checkFilter then applies in full.
func filterMatchKeys(filter map[string]any) (anyKeys, valueKeys map[string]bool) {
	anyKeys, valueKeys = map[string]bool{}, map[string]bool{}
	must, _ := filter["must"].([]any)
	for _, clause := range must {
		if key, _, ok := matchAnyClause(clause); ok {
			anyKeys[key] = true
		} else if key, _, ok := matchValueClause(clause); ok {
			valueKeys[key] = true
		}
	}
	return anyKeys, valueKeys
}

// ---------------------------------------------------------------- retrieve

// checkRetrieve admits QdrantConnection.get as retrieval_by_children (S17,
// text) and DocMetadataService.get (S26, doc-meta) call it: one point id,
// payload, the dense vector, no filter.
func checkRetrieve(body any) error {
	top, err := requireKeys(body, []string{"ids", "with_payload", "with_vector"})
	if err != nil {
		return err
	}
	ids, ok := top["ids"].([]any)
	if !ok || len(ids) != 1 {
		return refuse(RefusalBody)
	}
	if err := checkPointID(ids[0]); err != nil {
		return err
	}
	if !isTrue(top["with_payload"]) {
		return refuse(RefusalBody)
	}
	if !reflect.DeepEqual(top["with_vector"], []any{denseVector}) {
		return refuse(RefusalWithVector)
	}
	return nil
}

// checkNeighbourFetch admits the by-id reads of a vision collection: point
// ids, payload, no filter. get_points_payloads, as _expand_visual_neighbors and
// the answer path's _hydrate_group_members call it (S25), sends no vector;
// retrieve_vision_vectors, patch grounding's read of the hits' late-interaction
// vectors (A4, inv-206, qdrant_conn.py:1337-1363), sends exactly the
// vision_late vector, which it reports with lateVectors. The ids are relation
// rows' other endpoints, a group's members or the answer's hits, so the answer
// is checked against the delegation's datasets and documents instead.
func checkNeighbourFetch(body any) (lateVectors bool, err error) {
	top, err := requireKeys(body, []string{"ids", "with_payload", "with_vector"})
	if err != nil {
		return false, err
	}
	ids, ok := top["ids"].([]any)
	if !ok || len(ids) == 0 {
		return false, refuse(RefusalBody)
	}
	for _, id := range ids {
		if err := checkPointID(id); err != nil {
			return false, err
		}
	}
	if !isTrue(top["with_payload"]) {
		return false, refuse(RefusalBody)
	}
	switch {
	case isFalse(top["with_vector"]):
		return false, nil
	case reflect.DeepEqual(top["with_vector"], []any{visionLateVector}):
		return true, nil
	}
	return false, refuse(RefusalWithVector)
}

// checkPointID admits a Qdrant point id: a non-empty string (uuid) or an
// unsigned integer.
func checkPointID(id any) error {
	switch v := id.(type) {
	case string:
		if v == "" {
			return refuse(RefusalBody)
		}
	case json.Number:
		if _, ok := limitValue(v); !ok {
			return refuse(RefusalBody)
		}
	default:
		return refuse(RefusalBody)
	}
	return nil
}

// checkPoints checks every returned point's payload against the delegation:
// kb_id always; doc_id when documents is set and the delegation names
// documents. documents is false for S24's relation rows (no doc_id: their
// scope is the names the request sent and the S25 answer) and for the doc-meta
// shapes S26-S28 (dataset-scoped only; their payload id is the document).
func (e *delegation) checkPoints(points []any, code string, documents bool) error {
	for _, item := range points {
		point, ok := item.(map[string]any)
		if !ok {
			return refuse(code)
		}
		payload, ok := point["payload"].(map[string]any)
		if !ok {
			return refuse(code)
		}
		kb, ok := payload["kb_id"].(string)
		if !ok {
			return refuse(code)
		}
		if _, ok := e.kbs[kb]; !ok {
			return refuse(code)
		}
		if documents && e.docs != nil {
			doc, ok := payload["doc_id"].(string)
			if !ok {
				return refuse(code)
			}
			if _, ok := e.docs[doc]; !ok {
				return refuse(code)
			}
		}
	}
	return nil
}
