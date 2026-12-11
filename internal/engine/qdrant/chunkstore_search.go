package qdrant

import (
	"context"
	"fmt"
	"slices"
	"sort"
	"strconv"
	"strings"

	"ragflow/internal/common"
	"ragflow/internal/engine/types"
)

// recallWeights is the fusion every engine but Infinity receives from
// retrieval (nlp/retrieval.go esFusionWeights): a vector recall pass whose
// order RerankWithKNN recomputes afterwards.
var recallWeights = [2]float64{0.001, 1}

// searchPlan is a validated SearchRequest.
type searchPlan struct {
	text        *types.MatchTextExpr
	dense       *types.MatchDenseExpr
	clauses     []queryNode
	fraction    float64
	similarity  float64
	k           int
	offset      int
	limit       int
	order       []types.OrderByField
	fields      []string // payload projection; nil = all
	vectorField string   // a selected q_<dim>_vec
	// vectorAny is a selected q_*_vec: each collection's own dense vector,
	// resolved per target (target.vector), as Infinity expands the wildcard
	// against the table's columns.
	vectorAny bool
}

// denseVectorWildcard is the dimension-agnostic vector selection the
// knowledge compiler sends (knowledge_compile/reader.go wikiSelectFields).
const denseVectorWildcard = "q_*_vec"

func planSearch(req *types.SearchRequest) (searchPlan, error) {
	p := searchPlan{offset: max(req.Offset, 0), limit: req.Limit}
	if p.limit <= 0 {
		p.limit = 30
	}
	var fusion *types.FusionExpr
	var kinds []string
	for _, expr := range req.MatchExprs {
		switch e := expr.(type) {
		case nil:
			continue
		case *types.MatchTextExpr:
			p.text = e
			kinds = append(kinds, "text")
		case *types.MatchDenseExpr:
			p.dense = e
			kinds = append(kinds, "dense")
		case *types.FusionExpr:
			fusion = e
			kinds = append(kinds, "fusion")
		default:
			return p, unsupported(fmt.Sprintf("match expression %T", expr))
		}
	}
	switch strings.Join(kinds, ",") {
	case "", "text", "dense":
	case "text,dense,fusion":
		if err := checkRecallFusion(fusion); err != nil {
			return p, err
		}
	default:
		return p, unsupported("match expressions [" + strings.Join(kinds, ", ") + "]")
	}
	if req.OrderBy != nil {
		for _, f := range req.OrderBy.Fields {
			if f.Field == "id" { // Elasticsearch skips it too (parseOrderByExpr)
				continue
			}
			p.order = append(p.order, f)
		}
	}
	if len(p.order) > 0 && len(kinds) > 0 {
		return p, unsupported("a scored match together with OrderBy")
	}
	if p.text != nil {
		// A strict subset of the indexed set is served only when the caller
		// declares the rows carry no other lexical field (fields_cover_rows):
		// the one sparse vector then matches the same rows, weighted by the
		// index's own boosts. Without the claim a subset is refused.
		coverRows, err := fieldsCoverRows(p.text.ExtraOptions)
		if err != nil {
			return p, err
		}
		if !sameLexicalFieldSet(p.text.Fields) && !(coverRows && lexicalFieldSubset(p.text.Fields)) {
			return p, unsupported(fmt.Sprintf("text match over fields %v; only the indexed set is served", p.text.Fields))
		}
		for key, value := range p.text.ExtraOptions {
			switch key {
			case "original_query", "boost", types.MatchTextFieldsCoverRows:
			case "minimum_should_match":
				f, ok := value.(float64)
				if !ok {
					return p, unsupported(fmt.Sprintf("minimum_should_match=%T", value))
				}
				p.fraction = f
			default:
				return p, unsupported("text match option " + key)
			}
		}
		clauses, err := parseQueryString(p.text.MatchingText)
		if err != nil {
			return p, err
		}
		p.clauses = clauses
	}
	if p.dense != nil {
		if len(p.dense.EmbeddingData) == 0 || p.dense.VectorColumnName != common.VectorColumnName(len(p.dense.EmbeddingData)) {
			return p, unsupported(fmt.Sprintf("dense match %s with %d values", p.dense.VectorColumnName, len(p.dense.EmbeddingData)))
		}
		for key, value := range p.dense.ExtraOptions {
			switch key {
			case "num_candidates", "min_score":
				// Accepted and ignored, as by every engine (min_score is read by none).
			case "similarity":
				f, ok := value.(float64)
				if !ok {
					return p, unsupported(fmt.Sprintf("similarity=%T", value))
				}
				p.similarity = f
			default:
				return p, unsupported("dense match option " + key)
			}
		}
		p.k = p.dense.TopN
		if p.k <= 0 {
			p.k = p.limit
		}
		p.k = min(p.k, 10000)
	}
	if len(req.SelectFields) > 0 && !slices.Contains(req.SelectFields, "*") {
		p.fields = []string{"id"}
		add := func(f string) {
			// An engine function such as Infinity's row_id() is no payload
			// key, and Qdrant refuses it as a with_payload path (HTTP 400).
			if strings.HasSuffix(f, "()") {
				return
			}
			if f == denseVectorWildcard {
				p.vectorAny = true
				return
			}
			if denseVectorKey.MatchString(f) {
				p.vectorField = f
				return
			}
			if !slices.Contains(p.fields, f) {
				p.fields = append(p.fields, f)
			}
		}
		for _, f := range req.SelectFields {
			add(f)
		}
		if len(kinds) > 0 {
			add("pagerank_fea")
			add("tag_feas")
		}
		for _, f := range p.order {
			add(f.Field)
		}
	}
	return p, nil
}

func checkRecallFusion(f *types.FusionExpr) error {
	weights, _ := f.FusionParams["weights"].(string)
	parts := strings.Split(weights, ",")
	if f.Method == "weighted_sum" && len(parts) == 2 {
		a, errA := strconv.ParseFloat(strings.TrimSpace(parts[0]), 64)
		b, errB := strconv.ParseFloat(strings.TrimSpace(parts[1]), 64)
		if errA == nil && errB == nil && a == recallWeights[0] && b == recallWeights[1] {
			return nil
		}
	}
	return unsupported(fmt.Sprintf("fusion %s %v (only the recall weights 0.001,1 are served)", f.Method, f.FusionParams))
}

// target is one existing dataset collection of a search.
type target struct {
	name, datasetID string
	scope           map[string]any
	vector          string // the collection's dense vector, for a q_*_vec selection
}

func (s *ChunkStore) targets(ctx context.Context, req *types.SearchRequest) ([]target, error) {
	if len(req.IndexNames) == 0 {
		return nil, fmt.Errorf("index names cannot be empty")
	}
	if !validDatasetIDs(req.KbIDs) {
		return nil, unsupported("search on a dataset index without KbIDs")
	}
	var result struct {
		Collections []struct {
			Name string `json:"name"`
		} `json:"collections"`
	}
	type pending struct{ name, ds string }
	var wanted []pending
	for _, index := range req.IndexNames {
		for _, ds := range req.KbIDs {
			name, err := DatasetCollection(index, ds)
			if err != nil {
				return nil, err
			}
			wanted = append(wanted, pending{name, ds})
		}
	}
	if err := s.client.send(ctx, "GET", "/collections", nil, &result); err != nil {
		return nil, err
	}
	existing := map[string]bool{}
	for _, c := range result.Collections {
		existing[c.Name] = true
	}
	var out []target
	for _, w := range wanted {
		if !existing[w.name] {
			continue // nothing indexed yet, as Infinity skips a missing table
		}
		scope, err := datasetFilter(req.Filter, w.ds)
		if err != nil {
			return nil, err
		}
		out = append(out, target{name: w.name, datasetID: w.ds, scope: scope})
	}
	return out, nil
}

// Search answers the request shapes of the design's §3.4 on the dataset
// collections of req.IndexNames x req.KbIDs; a missing collection is skipped.
// Hits carry the chunk id as id and _id, the collection as _index, and _score.
//   - no match: a filtered listing, exact Total, OrderBy applied client-side;
//   - [dense]: nearest on q_<dim>_vec with score_threshold = similarity; _score
//     is the raw cosine; Total = candidates for limit max(TopN, offset+limit);
//   - [text]: sparse query on lexical under the scope and lexical filter;
//     Total = exact count of that filter;
//   - [text, dense, fusion 0.001,1]: the dense hits under the same filter, in
//     dense order, then the lexical matches not among them in sparse order
//     (_score 0, as Elasticsearch scores the query leg under these weights);
//     Total = exact count of the lexical filter, which every dense hit passes.
//
// Every other shape is refused by name.
func (s *ChunkStore) Search(ctx context.Context, req *types.SearchRequest) (*types.SearchResult, error) {
	if req == nil {
		return nil, fmt.Errorf("nil search request")
	}
	plan, err := planSearch(req)
	if err != nil {
		return nil, err
	}
	targets, err := s.targets(ctx, req)
	if err != nil {
		return nil, err
	}
	if plan.vectorAny {
		for i := range targets {
			info, err := s.inspect(ctx, targets[i].name)
			if err != nil {
				return nil, err
			}
			targets[i].vector = info.denseName
		}
	}
	switch {
	case plan.text == nil && plan.dense == nil:
		return s.list(ctx, plan, targets)
	case plan.text == nil:
		return s.searchDense(ctx, plan, targets)
	default:
		return s.searchLexical(ctx, plan, targets)
	}
}

// payloadSelector is the wire projection: the caller's fields plus kb_id,
// which every scored hit is checked against (row() drops it again).
func (p searchPlan) payloadSelector() any {
	if p.fields == nil {
		return true
	}
	if slices.Contains(p.fields, "kb_id") {
		return p.fields
	}
	return append(slices.Clone(p.fields), "kb_id")
}

// vectorOf is the dense vector the hits of t return, "" for none.
func (p searchPlan) vectorOf(t target) string {
	if p.vectorField != "" {
		return p.vectorField
	}
	if p.vectorAny {
		return t.vector
	}
	return ""
}

func (p searchPlan) vectors(t target) []string {
	if v := p.vectorOf(t); v != "" {
		return []string{v}
	}
	return nil
}

// row renders one stored point as a hit.
func (p searchPlan) row(rec PointRecord, t target, score float64) map[string]any {
	row := chunkRow(rec.Payload)
	if p.fields != nil {
		for k := range row {
			if !slices.Contains(p.fields, k) {
				delete(row, k)
			}
		}
	}
	if v := p.vectorOf(t); v != "" {
		if vec, ok := rec.Vector[v]; ok {
			row[v] = normalizeNumbers(vec)
		}
	}
	id := rec.Payload["id"]
	row["id"], row["_id"], row["_index"], row["_score"] = id, id, t.name, score
	return row
}

func window(rows []map[string]any, offset, limit int) []map[string]any {
	if offset >= len(rows) {
		return []map[string]any{}
	}
	return rows[offset:min(offset+limit, len(rows))]
}

func (s *ChunkStore) list(ctx context.Context, p searchPlan, targets []target) (*types.SearchResult, error) {
	var rows []map[string]any
	var total int64
	if len(p.order) > 0 {
		for _, t := range targets {
			recs, err := s.scroll(ctx, t.name, t.scope, p.payloadSelector(), p.vectors(t))
			if err != nil {
				return nil, err
			}
			for _, r := range recs {
				rows = append(rows, p.row(r, t, 0))
			}
		}
		sortRows(rows, p.order)
		total = int64(len(rows))
	} else {
		need := p.offset + p.limit
		for _, t := range targets {
			n, err := s.count(ctx, t.name, t.scope)
			if err != nil {
				return nil, err
			}
			total += n
			if len(rows) >= need || n == 0 {
				continue
			}
			recs, err := s.scrollUpTo(ctx, t.name, t.scope, p.payloadSelector(), p.vectors(t), need-len(rows))
			if err != nil {
				return nil, err
			}
			for _, r := range recs {
				rows = append(rows, p.row(r, t, 0))
			}
		}
	}
	return &types.SearchResult{Chunks: window(rows, p.offset, p.limit), Total: total}, nil
}

type scoredHit struct {
	rec    PointRecord
	t      target
	score  float64
	report float64
}

func (s *ChunkStore) query(ctx context.Context, t target, body map[string]any) ([]Hit, error) {
	var result struct {
		Points []Hit `json:"points"`
	}
	if err := s.client.request(ctx, "POST", t.name, "/points/query", body, &result); err != nil {
		return nil, err
	}
	for _, h := range result.Points {
		if h.Payload["kb_id"] != t.datasetID {
			return nil, ErrScope
		}
	}
	return result.Points, nil
}

func (p searchPlan) denseBody(t target, filter map[string]any, limit int) map[string]any {
	return map[string]any{
		"query": denseJSON(p.dense.EmbeddingData), "using": p.dense.VectorColumnName, "filter": filter, "limit": limit,
		"score_threshold": p.similarity, "with_payload": p.payloadSelector(), "with_vector": vectorSelector(p.vectors(t)),
	}
}

func sortScored(hits []scoredHit) {
	sort.SliceStable(hits, func(i, j int) bool { return hits[i].score > hits[j].score })
}

func (p searchPlan) result(hits []scoredHit, total int64) *types.SearchResult {
	rows := make([]map[string]any, 0, len(hits))
	for _, h := range hits {
		rows = append(rows, p.row(h.rec, h.t, h.report))
	}
	return &types.SearchResult{Chunks: window(rows, p.offset, p.limit), Total: total}
}

func toRecord(h Hit) PointRecord { return PointRecord{ID: h.ID, Payload: h.Payload, Vector: h.Vector} }

func (s *ChunkStore) searchDense(ctx context.Context, p searchPlan, targets []target) (*types.SearchResult, error) {
	limit := max(p.k, p.offset+p.limit)
	var hits []scoredHit
	for _, t := range targets {
		points, err := s.query(ctx, t, p.denseBody(t, t.scope, limit))
		if err != nil {
			return nil, err
		}
		for _, h := range points {
			hits = append(hits, scoredHit{rec: toRecord(h), t: t, score: h.Score, report: h.Score})
		}
	}
	sortScored(hits)
	if len(hits) > limit {
		hits = hits[:limit]
	}
	return p.result(hits, int64(len(hits))), nil
}

// withLexical adds the lexical filter to a scope filter.
func withLexical(scope map[string]any, lexical map[string]any) map[string]any {
	f := make(map[string]any, len(scope)+1)
	for k, v := range scope {
		f[k] = v
	}
	f["min_should"] = lexical["min_should"]
	return f
}

func (s *ChunkStore) searchLexical(ctx context.Context, p searchPlan, targets []target) (*types.SearchResult, error) {
	lexical := lexicalFilter(p.clauses, p.fraction)
	sparse := querySparse(p.clauses)
	var total int64
	var dense, tail []scoredHit
	for _, t := range targets {
		filter := withLexical(t.scope, lexical)
		n, err := s.count(ctx, t.name, filter)
		if err != nil {
			return nil, err
		}
		total += n
		if n == 0 {
			continue
		}
		seen := map[string]bool{}
		if p.dense != nil {
			points, err := s.query(ctx, t, p.denseBody(t, filter, p.k))
			if err != nil {
				return nil, err
			}
			for _, h := range points {
				seen[fmt.Sprint(h.ID)] = true
				dense = append(dense, scoredHit{rec: toRecord(h), t: t, score: h.Score, report: h.Score})
			}
		}
		body := map[string]any{"query": sparse, "using": lexicalVector, "filter": filter, "limit": p.offset + p.limit + len(seen),
			"with_payload": p.payloadSelector(), "with_vector": vectorSelector(p.vectors(t))}
		points, err := s.query(ctx, t, body)
		if err != nil {
			return nil, err
		}
		for _, h := range points {
			if seen[fmt.Sprint(h.ID)] {
				continue
			}
			report := h.Score
			if p.dense != nil {
				report = 0
			}
			tail = append(tail, scoredHit{rec: toRecord(h), t: t, score: h.Score, report: report})
		}
	}
	sortScored(dense)
	sortScored(tail)
	return p.result(append(dense, tail...), total), nil
}

// sortRows orders a listing as Elasticsearch's sort clause does
// (parseOrderByExpr): page_num_int and top_int by the average of their
// values, other fields by their value (an array by its minimum ascending and
// maximum descending); a missing value sorts last in both directions.
// Ties keep scroll order.
func sortRows(rows []map[string]any, order []types.OrderByField) {
	sort.SliceStable(rows, func(i, j int) bool {
		for _, f := range order {
			if f.Field == "_score" || f.Field == "score" {
				continue // a listing has no score
			}
			a, okA := sortKey(rows[i][f.Field], f)
			b, okB := sortKey(rows[j][f.Field], f)
			if !okA || !okB {
				if okA != okB {
					return okA
				}
				continue
			}
			if c := compareKeys(a, b); c != 0 {
				if f.Type == types.SortDesc {
					return c > 0
				}
				return c < 0
			}
		}
		return false
	})
}

func sortKey(v any, f types.OrderByField) (any, bool) {
	values := payloadValues(v)
	if len(values) == 0 {
		return nil, false
	}
	if f.Field == "page_num_int" || f.Field == "top_int" {
		sum := 0.0
		for _, x := range values {
			n, ok := toNumber(x)
			if !ok {
				return nil, false
			}
			sum += n
		}
		return sum / float64(len(values)), true
	}
	var best any
	for _, x := range values {
		var key any = fmt.Sprint(x)
		if n, ok := toNumber(x); ok {
			key = n
		}
		if best == nil || (f.Type == types.SortDesc && compareKeys(key, best) > 0) || (f.Type != types.SortDesc && compareKeys(key, best) < 0) {
			best = key
		}
	}
	return best, true
}

func toNumber(v any) (float64, bool) {
	switch n := v.(type) {
	case float64:
		return n, true
	case int64:
		return float64(n), true
	case int:
		return float64(n), true
	}
	return 0, false
}

// compareKeys orders numbers before strings, numbers numerically.
func compareKeys(a, b any) int {
	fa, na := a.(float64)
	fb, nb := b.(float64)
	switch {
	case na && nb:
		switch {
		case fa < fb:
			return -1
		case fa > fb:
			return 1
		}
		return 0
	case na:
		return -1
	case nb:
		return 1
	}
	return strings.Compare(a.(string), b.(string))
}

// KNNScores returns, for the candidates of a previous ChunkStore search, the
// raw cosine of each chunk's dense vector to queryVector, by chunk id, in the
// hits.hits[]{_id, _score} shape GetScores reads. One query per _index, with
// the candidates' point ids as filter and an exact search; score_threshold 0
// as Elasticsearch's similarity 0.0. A chunk without a dense vector is absent.
func (s *ChunkStore) KNNScores(ctx context.Context, chunks []map[string]interface{}, queryVector []float64, _ int) (map[string]interface{}, error) {
	if len(chunks) == 0 || len(queryVector) == 0 {
		return nil, nil
	}
	byIndex := map[string][]any{}
	var indexes []string
	seen := map[string]bool{}
	for _, chunk := range chunks {
		id, ok := chunk["_id"].(string)
		if !ok || id == "" {
			continue
		}
		index, _ := chunk["_index"].(string)
		if !strings.HasPrefix(index, datasetCollectionPrefix) || !collectionName.MatchString(index) {
			return nil, unsupported(fmt.Sprintf("KNN candidate %s in index %q", id, index))
		}
		if seen[index+"\x00"+id] {
			continue
		}
		seen[index+"\x00"+id] = true
		sid, err := StorageID(id)
		if err != nil {
			return nil, err
		}
		if _, ok := byIndex[index]; !ok {
			indexes = append(indexes, index)
		}
		byIndex[index] = append(byIndex[index], sid)
	}
	var hits []any
	for _, index := range indexes {
		ids := byIndex[index]
		body := map[string]any{
			"query": denseJSON(queryVector), "using": common.VectorColumnName(len(queryVector)),
			"filter": map[string]any{"must": []any{map[string]any{"has_id": ids}}},
			"limit":  len(ids), "score_threshold": 0.0, "params": map[string]any{"exact": true},
			"with_payload": []string{"id"}, "with_vector": false,
		}
		var result struct {
			Points []Hit `json:"points"`
		}
		if err := s.client.request(ctx, "POST", index, "/points/query", body, &result); err != nil {
			return nil, err
		}
		for _, h := range result.Points {
			id, ok := h.Payload["id"].(string)
			if !ok {
				return nil, ErrScope
			}
			hits = append(hits, map[string]any{"_id": id, "_score": h.Score, "_index": index})
		}
	}
	return map[string]any{"hits": map[string]any{"hits": hits}}, nil
}
