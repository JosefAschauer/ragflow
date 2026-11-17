package qdrant

import (
	"encoding/json"
	"fmt"
	"io"
	"math"
	"net/http"
	"net/http/httptest"
	"sort"
	"strings"
	"testing"

	"ragflow/internal/engine/types"
)

// fakeQdrant is an in-memory Qdrant for the ChunkStore's unit pins. It
// evaluates filters, counts, scrolls and queries by Qdrant's documented
// semantics (the integration tier checks the same calls on qdrant-go 1.19.0),
// independently of the engine's translation. Every request is recorded.
type fakeQdrant struct {
	t           *testing.T
	collections map[string]*fakeCollection
	calls       []wireCall
	fail        map[string]int // route -> number of failures to inject
	// before, when set, runs on each request's route before it is served
	// (an interleaved concurrent write).
	before func(route string)
}

type fakeCollection struct {
	denseName string
	denseSize int
	sparse    map[string]string // sparse vector -> modifier
	indexes   map[string]string
	points    map[string]*fakePoint
}

type fakePoint struct {
	id      any
	payload map[string]any
	vectors map[string]any // dense: []float64; sparse: map[uint32]float64
}

func newFakeStore(t *testing.T) (*ChunkStore, *fakeQdrant) {
	t.Helper()
	f := &fakeQdrant{t: t, collections: map[string]*fakeCollection{}, fail: map[string]int{}}
	server := httptest.NewServer(http.HandlerFunc(f.serve))
	t.Cleanup(server.Close)
	c, err := NewClient(server.URL, nil)
	if err != nil {
		t.Fatal(err)
	}
	return NewChunkStore(c), f
}

func (f *fakeQdrant) routes() []string {
	out := make([]string, 0, len(f.calls))
	for _, c := range f.calls {
		out = append(out, c.Route)
	}
	return out
}

func (f *fakeQdrant) reset() { f.calls = nil }

func (f *fakeQdrant) callsTo(suffix string) []wireCall {
	var out []wireCall
	for _, c := range f.calls {
		if strings.HasSuffix(c.Route, suffix) {
			out = append(out, c)
		}
	}
	return out
}

func fakeReply(w http.ResponseWriter, status int, result any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	if status/100 != 2 {
		_ = json.NewEncoder(w).Encode(map[string]any{"status": map[string]any{"error": result}})
		return
	}
	_ = json.NewEncoder(w).Encode(map[string]any{"status": "ok", "result": result})
}

var fakeCompleted = map[string]any{"status": "completed", "operation_id": 1}

func (f *fakeQdrant) serve(w http.ResponseWriter, r *http.Request) {
	raw, _ := io.ReadAll(r.Body)
	call := wireCall{Route: r.Method + " " + r.URL.Path, Query: r.URL.RawQuery, Raw: string(raw)}
	if len(raw) > 0 {
		if err := json.Unmarshal(raw, &call.Body); err != nil {
			f.t.Errorf("%s body: %v", call.Route, err)
		}
	}
	f.calls = append(f.calls, call)
	if f.before != nil {
		f.before(call.Route)
	}
	if f.fail[call.Route] > 0 {
		f.fail[call.Route]--
		fakeReply(w, http.StatusInternalServerError, "injected failure")
		return
	}
	if r.URL.Path == "/collections" && r.Method == "GET" {
		var list []any
		for name := range f.collections {
			list = append(list, map[string]any{"name": name})
		}
		fakeReply(w, 200, map[string]any{"collections": list})
		return
	}
	rest, ok := strings.CutPrefix(r.URL.Path, "/collections/")
	if !ok {
		f.t.Errorf("unexpected request %s", call.Route)
		fakeReply(w, 404, "unknown route")
		return
	}
	name, suffix, _ := strings.Cut(rest, "/")
	coll := f.collections[name]
	body := call.Body
	switch {
	case suffix == "exists" && r.Method == "GET":
		fakeReply(w, 200, map[string]any{"exists": coll != nil})
		return
	case suffix == "" && r.Method == "PUT":
		if coll != nil {
			fakeReply(w, http.StatusConflict, "collection already exists")
			return
		}
		coll = &fakeCollection{sparse: map[string]string{}, indexes: map[string]string{}, points: map[string]*fakePoint{}}
		for vname, cfg := range body["vectors"].(map[string]any) {
			coll.denseName = vname
			coll.denseSize = int(cfg.(map[string]any)["size"].(float64))
		}
		for sname, cfg := range body["sparse_vectors"].(map[string]any) {
			modifier, _ := cfg.(map[string]any)["modifier"].(string)
			coll.sparse[sname] = modifier
		}
		f.collections[name] = coll
		fakeReply(w, 200, true)
		return
	}
	if coll == nil {
		fakeReply(w, http.StatusNotFound, "Collection `"+name+"` doesn't exist!")
		return
	}
	switch {
	case suffix == "" && r.Method == "GET":
		sparse := map[string]any{}
		for s, m := range coll.sparse {
			sparse[s] = map[string]any{"modifier": m}
		}
		schema := map[string]any{}
		for k, v := range coll.indexes {
			schema[k] = map[string]any{"data_type": v}
		}
		fakeReply(w, 200, map[string]any{"points_count": len(coll.points), "payload_schema": schema, "config": map[string]any{"params": map[string]any{
			"vectors":        map[string]any{coll.denseName: map[string]any{"size": coll.denseSize, "distance": "Cosine"}},
			"sparse_vectors": sparse,
		}}})
	case suffix == "" && r.Method == "DELETE":
		delete(f.collections, name)
		fakeReply(w, 200, true)
	case suffix == "index" && r.Method == "PUT":
		coll.indexes[body["field_name"].(string)] = body["field_schema"].(string)
		fakeReply(w, 200, fakeCompleted)
	case suffix == "points" && r.Method == "PUT":
		for _, item := range body["points"].([]any) {
			p := item.(map[string]any)
			vectors, err := coll.vectorsOf(p["vector"].(map[string]any))
			if err != nil {
				fakeReply(w, 400, err.Error())
				return
			}
			coll.points[fmt.Sprint(p["id"])] = &fakePoint{id: p["id"], payload: p["payload"].(map[string]any), vectors: vectors}
		}
		fakeReply(w, 200, fakeCompleted)
	case suffix == "points" && r.Method == "POST":
		var out []any
		for _, id := range body["ids"].([]any) {
			if p := coll.points[fmt.Sprint(id)]; p != nil {
				out = append(out, coll.record(p, body["with_payload"], body["with_vector"]))
			}
		}
		fakeReply(w, 200, out)
	case suffix == "points/count":
		fakeReply(w, 200, map[string]any{"count": len(coll.matching(body["filter"]))})
	case suffix == "points/scroll":
		matched := coll.matching(body["filter"])
		start := 0
		if off, ok := body["offset"]; ok && off != nil {
			for start < len(matched) && fmt.Sprint(matched[start].id) != fmt.Sprint(off) {
				start++
			}
		}
		limit := int(body["limit"].(float64))
		end := min(start+limit, len(matched))
		var points []any
		for _, p := range matched[start:end] {
			points = append(points, coll.record(p, body["with_payload"], body["with_vector"]))
		}
		var next any
		if end < len(matched) {
			next = matched[end].id
		}
		fakeReply(w, 200, map[string]any{"points": points, "next_page_offset": next})
	case suffix == "points/delete":
		for _, p := range coll.matching(body["filter"]) {
			delete(coll.points, fmt.Sprint(p.id))
		}
		fakeReply(w, 200, fakeCompleted)
	case suffix == "points/payload" && r.Method == "POST":
		for _, p := range coll.matching(body["filter"]) {
			for k, v := range body["payload"].(map[string]any) {
				p.payload[k] = v
			}
		}
		fakeReply(w, 200, fakeCompleted)
	case suffix == "points/payload/delete":
		for _, p := range coll.matching(body["filter"]) {
			for _, k := range body["keys"].([]any) {
				delete(p.payload, k.(string))
			}
		}
		fakeReply(w, 200, fakeCompleted)
	case suffix == "points/batch":
		var results []any
		for _, op := range body["operations"].([]any) {
			m := op.(map[string]any)
			switch {
			case m["set_payload"] != nil:
				o := m["set_payload"].(map[string]any)
				for _, id := range o["points"].([]any) {
					if p := coll.points[fmt.Sprint(id)]; p != nil {
						for k, v := range o["payload"].(map[string]any) {
							p.payload[k] = v
						}
					}
				}
			case m["delete_payload"] != nil:
				o := m["delete_payload"].(map[string]any)
				for _, id := range o["points"].([]any) {
					if p := coll.points[fmt.Sprint(id)]; p != nil {
						for _, k := range o["keys"].([]any) {
							delete(p.payload, k.(string))
						}
					}
				}
			case m["overwrite_payload"] != nil:
				o := m["overwrite_payload"].(map[string]any)
				for _, id := range o["points"].([]any) {
					if p := coll.points[fmt.Sprint(id)]; p != nil {
						p.payload = o["payload"].(map[string]any)
					}
				}
			default:
				f.t.Errorf("unexpected batch operation %v", m)
			}
			results = append(results, fakeCompleted)
		}
		fakeReply(w, 200, results)
	case suffix == "points/vectors" && r.Method == "PUT":
		for _, item := range body["points"].([]any) {
			p := item.(map[string]any)
			vectors, err := coll.vectorsOf(p["vector"].(map[string]any))
			if err != nil {
				fakeReply(w, 400, err.Error())
				return
			}
			if pt := coll.points[fmt.Sprint(p["id"])]; pt != nil {
				for k, v := range vectors {
					pt.vectors[k] = v
				}
			}
		}
		fakeReply(w, 200, fakeCompleted)
	case suffix == "points/query":
		fakeReply(w, 200, map[string]any{"points": coll.query(body)})
	default:
		f.t.Errorf("unexpected request %s", call.Route)
		fakeReply(w, 404, "unknown route")
	}
}

func (c *fakeCollection) vectorsOf(raw map[string]any) (map[string]any, error) {
	out := map[string]any{}
	for name, v := range raw {
		if _, ok := c.sparse[name]; ok {
			m := v.(map[string]any)
			sv := map[uint32]float64{}
			idx, vals := m["indices"].([]any), m["values"].([]any)
			if len(idx) != len(vals) {
				return nil, fmt.Errorf("sparse length mismatch")
			}
			for i := range idx {
				k := uint32(idx[i].(float64))
				if _, dup := sv[k]; dup {
					return nil, fmt.Errorf("duplicate sparse index %d", k)
				}
				sv[k] = vals[i].(float64)
			}
			out[name] = sv
			continue
		}
		if name != c.denseName {
			return nil, fmt.Errorf("Wrong input: Not existing vector name: %s", name)
		}
		items := v.([]any)
		if len(items) != c.denseSize {
			return nil, fmt.Errorf("Wrong input: Vector dimension error: expected dim: %d, got %d", c.denseSize, len(items))
		}
		dense := make([]float64, len(items))
		for i, x := range items {
			dense[i] = x.(float64)
		}
		out[name] = dense
	}
	return out, nil
}

func (c *fakeCollection) record(p *fakePoint, withPayload, withVector any) map[string]any {
	rec := map[string]any{"id": p.id}
	switch sel := withPayload.(type) {
	case bool:
		if sel {
			rec["payload"] = p.payload
		}
	case []any:
		sub := map[string]any{}
		for _, k := range sel {
			if v, ok := p.payload[k.(string)]; ok {
				sub[k.(string)] = v
			}
		}
		rec["payload"] = sub
	}
	vec := map[string]any{}
	want := func(name string) bool {
		switch sel := withVector.(type) {
		case bool:
			return sel
		case []any:
			for _, n := range sel {
				if n == name {
					return true
				}
			}
		}
		return false
	}
	for name, v := range p.vectors {
		if !want(name) {
			continue
		}
		if sv, ok := v.(map[uint32]float64); ok {
			var idx []any
			var vals []any
			keys := make([]int, 0, len(sv))
			for k := range sv {
				keys = append(keys, int(k))
			}
			sort.Ints(keys)
			for _, k := range keys {
				idx = append(idx, k)
				vals = append(vals, sv[uint32(k)])
			}
			vec[name] = map[string]any{"indices": idx, "values": vals}
		} else {
			vec[name] = v
		}
	}
	if withVector != nil && withVector != false {
		rec["vector"] = vec
	}
	return rec
}

// matching returns the points the filter selects, in point-id order (the
// scroll order of Qdrant for UUID ids is their byte order; the fake uses the
// string order, which is the same for canonical UUIDs).
func (c *fakeCollection) matching(filter any) []*fakePoint {
	var out []*fakePoint
	for _, p := range c.points {
		if filter == nil || evalFilter(filter.(map[string]any), p) {
			out = append(out, p)
		}
	}
	sort.Slice(out, func(i, j int) bool { return fmt.Sprint(out[i].id) < fmt.Sprint(out[j].id) })
	return out
}

func evalFilter(f map[string]any, p *fakePoint) bool {
	for _, c := range asList(f["must"]) {
		if !evalCondition(c.(map[string]any), p) {
			return false
		}
	}
	for _, c := range asList(f["must_not"]) {
		if evalCondition(c.(map[string]any), p) {
			return false
		}
	}
	if should := asList(f["should"]); len(should) > 0 {
		hit := false
		for _, c := range should {
			hit = hit || evalCondition(c.(map[string]any), p)
		}
		if !hit {
			return false
		}
	}
	if ms, ok := f["min_should"].(map[string]any); ok {
		n := 0
		for _, c := range asList(ms["conditions"]) {
			if evalCondition(c.(map[string]any), p) {
				n++
			}
		}
		if n < int(ms["min_count"].(float64)) {
			return false
		}
	}
	return true
}

func asList(v any) []any {
	switch x := v.(type) {
	case nil:
		return nil
	case []any:
		return x
	case map[string]any:
		return []any{x}
	}
	return nil
}

func evalCondition(c map[string]any, p *fakePoint) bool {
	if ids, ok := c["has_id"]; ok {
		for _, id := range ids.([]any) {
			if fmt.Sprint(id) == fmt.Sprint(p.id) {
				return true
			}
		}
		return false
	}
	if e, ok := c["is_empty"]; ok {
		v, present := p.payload[e.(map[string]any)["key"].(string)]
		if !present || v == nil {
			return true
		}
		if l, ok := v.([]any); ok && len(l) == 0 {
			return true
		}
		return false
	}
	key, ok := c["key"].(string)
	if !ok {
		return evalFilter(c, p) // nested filter
	}
	values := payloadValues(p.payload[key])
	if m, ok := c["match"].(map[string]any); ok {
		targets := []any{m["value"]}
		if a, ok := m["any"]; ok {
			targets = a.([]any)
		}
		for _, v := range values {
			for _, t := range targets {
				if fmt.Sprint(v) == fmt.Sprint(t) {
					return true
				}
			}
		}
		return false
	}
	if rg, ok := c["range"].(map[string]any); ok {
		for _, v := range values {
			x, ok := v.(float64)
			if !ok {
				continue
			}
			okAll := true
			for op, bound := range rg {
				b := bound.(float64)
				switch op {
				case "lt":
					okAll = okAll && x < b
				case "lte":
					okAll = okAll && x <= b
				case "gt":
					okAll = okAll && x > b
				case "gte":
					okAll = okAll && x >= b
				}
			}
			if okAll {
				return true
			}
		}
		return false
	}
	panic(fmt.Sprintf("fake qdrant: unknown condition %v", c))
}

// query runs a dense (cosine) or sparse (dot product with idf) nearest query.
func (c *fakeCollection) query(body map[string]any) []any {
	using := body["using"].(string)
	matched := c.matching(body["filter"])
	type scored struct {
		p     *fakePoint
		score float64
	}
	var hits []scored
	if _, sparse := c.sparse[using]; sparse {
		q := body["query"].(map[string]any)
		qi, qv := q["indices"].([]any), q["values"].([]any)
		df := map[uint32]int{}
		n := 0
		for _, p := range c.points {
			if sv, ok := p.vectors[using].(map[uint32]float64); ok {
				n++
				for k := range sv {
					df[k]++
				}
			}
		}
		for _, p := range matched {
			sv, ok := p.vectors[using].(map[uint32]float64)
			if !ok {
				continue
			}
			score, hit := 0.0, false
			for i := range qi {
				k := uint32(qi[i].(float64))
				if w, ok := sv[k]; ok {
					hit = true
					idf := 1.0
					if c.sparse[using] == "idf" {
						idf = math.Log((float64(n-df[k])+0.5)/(float64(df[k])+0.5) + 1)
					}
					score += qv[i].(float64) * w * idf
				}
			}
			if hit {
				hits = append(hits, scored{p, score})
			}
		}
	} else {
		var q []float64
		for _, x := range body["query"].([]any) {
			q = append(q, x.(float64))
		}
		for _, p := range matched {
			d, ok := p.vectors[using].([]float64)
			if !ok {
				continue
			}
			hits = append(hits, scored{p, fakeCosine(q, d)})
		}
	}
	sort.SliceStable(hits, func(i, j int) bool {
		if hits[i].score != hits[j].score {
			return hits[i].score > hits[j].score
		}
		return fmt.Sprint(hits[i].p.id) < fmt.Sprint(hits[j].p.id)
	})
	var out []any
	threshold, hasThreshold := body["score_threshold"].(float64)
	for _, h := range hits {
		if hasThreshold && h.score < threshold {
			continue
		}
		rec := c.record(h.p, body["with_payload"], body["with_vector"])
		rec["score"] = h.score
		out = append(out, rec)
		if len(out) == int(body["limit"].(float64)) {
			break
		}
	}
	return out
}

func fakeCosine(a, b []float64) float64 {
	var dot, na, nb float64
	for i := range a {
		dot += a[i] * b[i]
		na += a[i] * a[i]
		nb += b[i] * b[i]
	}
	if na == 0 || nb == 0 {
		return 0
	}
	return dot / (math.Sqrt(na) * math.Sqrt(nb))
}

// esMatches is the reference evaluator of an engine condition, written from
// buildBoolQueryFromConditionRaw's truth table (elasticsearch/chunk.go) over a
// chunk map, independently of the Qdrant translation. A key the reference
// does not model panics, so a pin cannot pass on a shape nobody evaluated.
func esMatches(condition map[string]any, chunk map[string]any) bool {
	return esMatchesRaw(types.CompilationFilter(condition), chunk)
}

// esMatchesRaw is buildBoolQueryFromConditionRaw: children are not rewritten again.
func esMatchesRaw(condition map[string]any, chunk map[string]any) bool {
	for k, v := range condition {
		if !esClause(k, v, chunk) {
			return false
		}
	}
	return true
}

func esClause(k string, v any, chunk map[string]any) bool {
	switch k {
	case "and":
		for _, c := range types.FilterClauses(v) {
			if !esMatchesRaw(c, chunk) {
				return false
			}
		}
		return true
	case "or":
		children := types.FilterClauses(v)
		if len(children) == 0 {
			return true
		}
		for _, c := range children {
			if esMatchesRaw(c, chunk) {
				return true
			}
		}
		return false
	case "available_int":
		n, _ := conditionNumber(v)
		x, present := chunk["available_int"].(float64)
		below := present && x < 1
		if n == 0 {
			return below
		}
		return !below
	case "must_not":
		m := v.(map[string]any)
		if f, ok := m["exists"].(string); ok && len(m) == 1 {
			return !esExists(chunk, f)
		}
		return !esMatchesRaw(m, chunk)
	case "exists":
		return esExists(chunk, v.(string))
	case "knowledge_graph_kwd":
		return esTerms(chunk["type_kwd"], v) || esTerms(chunk["knowledge_graph_kwd"], v)
	case "id":
		if items, isList := conditionList(v); v == nil || v == "" || (isList && len(items) == 0) {
			return true // idTermClauses renders no clause (see the deviation pin)
		}
		return esTerms(chunk["id"], v)
	}
	if v == nil || v == "" {
		return true
	}
	return esTerms(chunk[k], v)
}

func esExists(chunk map[string]any, field string) bool {
	v, ok := chunk[field]
	if !ok || v == nil {
		return false
	}
	if l, ok := v.([]any); ok && len(l) == 0 {
		return false
	}
	return true
}

func esTerms(stored any, want any) bool {
	targets, isList := conditionList(want)
	if !isList {
		targets = []any{want}
	}
	for _, s := range payloadValues(stored) {
		for _, t := range targets {
			if fmt.Sprint(s) == fmt.Sprint(t) {
				return true
			}
		}
	}
	return false
}
