package forkquery

import (
	"bytes"
	"encoding/json"
	"net/http"
	"reflect"
	"strings"
	"testing"
)

// RC-247 (invariant 262): the stages-3 vision query of the vendored
// qdrant_conn.py, recorded from the worker (testdata/rc247_stages3_requests.json,
// vision_sidecar/test_canonical_query.py StagesThreeTests). with_global: the
// per-dataset collection has vision_global (split stage 1, S23s), the legacy
// collection has not (S19); without_global: S19 on both.

func stagesThreeCases(t *testing.T) map[string][]recordedRequest {
	t.Helper()
	var file struct {
		Cases map[string][]recordedRequest `json:"cases"`
	}
	if err := json.Unmarshal(readTestdata(t, "rc247_stages3_requests.json"), &file); err != nil {
		t.Fatal(err)
	}
	return file.Cases
}

var stagesThreeScopes = map[string]struct {
	shapes   []string
	admitted map[string]int
}{
	"with_global": {
		splitShapes(),
		map[string]int{"vision_query_S23s": 1, "vision_query_S19": 1, "vision_query_S20": 2, "text_query": 1},
	},
	"without_global": {
		[]string{"S1", shapeHybrid, shapeVision, shapeVision, shapeVisionSparse, shapeVisionSparse, shapeHydration, shapeGroupText, shapeGroupVision},
		map[string]int{"vision_query_S19": 2, "vision_query_S20": 2, "text_query": 1},
	},
}

// Every recorded request is admitted, forwarded byte for byte, classified as
// its shape, and every query is counted under its shape name (text queries
// keep text_query).
func TestStagesThreeRequestsAreAdmitted(t *testing.T) {
	cases := stagesThreeCases(t)
	if len(cases) != len(stagesThreeScopes) {
		t.Fatalf("recorded cases %d, scopes %d", len(cases), len(stagesThreeScopes))
	}
	for name, requests := range cases {
		t.Run(name, func(t *testing.T) {
			v := newEnv(t)
			scope := stagesThreeScopes[name]
			token := v.register(TA, datasets(KBV), nil, true)
			var shapes []string
			for i, r := range requests {
				before := len(v.qdrant.forwarded())
				got := v.send(token, r.Method, r.Path, r.bytes())
				if got.status != http.StatusOK || got.refusal != "" {
					t.Fatalf("request %d %s %s: status %d refusal %q body %s", i, r.Method, r.Path, got.status, got.refusal, got.body)
				}
				if strings.HasPrefix(r.Path, "/qdrant/") && !strings.Contains(r.Path, "/index") {
					after := v.qdrant.forwarded()
					last := after[len(after)-1]
					if len(after) != before+1 || last.Method != r.Method || "/qdrant"+last.Path != r.Path || !bytes.Equal(last.Body, r.bytes()) {
						t.Fatalf("request %d not forwarded verbatim: %+v", i, last)
					}
				}
				if shape := shapeOf(t, v.reg.entries[token], r); shape != "" {
					shapes = append(shapes, shape)
				}
			}
			if !reflect.DeepEqual(shapes, scope.shapes) {
				t.Fatalf("shapes %v, want %v", shapes, scope.shapes)
			}
			admitted := v.reg.Admitted(token)
			for key, want := range scope.admitted {
				if admitted[key] != want {
					t.Errorf("admitted[%s] = %d, want %d (%v)", key, admitted[key], want, admitted)
				}
			}
			for key := range admitted {
				if strings.HasSuffix(key, "_query") && key != "text_query" || strings.HasPrefix(key, "vision_query_") && scope.admitted[key] == 0 {
					t.Errorf("unexpected query counter %s (%v)", key, admitted)
				}
			}
			if refused := v.reg.Refused(token); refused != nil {
				t.Fatalf("refusals %v", refused)
			}
		})
	}
}

// splitBranch returns an S23s body's stage-1 branch whose filter wraps the
// base: the cascade's nested vision_global prefetch (0) or the plain
// vision_dense prefetch (1).
func splitBranch(b map[string]any, i int) map[string]any {
	branch := b["prefetch"].([]any)[i].(map[string]any)
	if i == 0 {
		return branch["prefetch"].(map[string]any)
	}
	return branch
}

func splitWrapper(b map[string]any, i int) map[string]any {
	return splitBranch(b, i)["filter"].(map[string]any)
}

// splitBase returns branch i's base filter, the wrapper's first must clause.
func splitBase(b map[string]any, i int) map[string]any {
	return splitWrapper(b, i)["must"].([]any)[0].(map[string]any)
}

func bothSplitBases(b map[string]any, change func(base map[string]any)) {
	change(splitBase(b, 0))
	change(splitBase(b, 1))
}

func globalClause(name string) map[string]any { return map[string]any{"has_vector": name} }

// P-G: each cell changes one part of the recorded split body.
func TestStagesThreeRefusals(t *testing.T) {
	cases := stagesThreeCases(t)
	var split, fallback recordedRequest
	for _, r := range cases["with_global"] {
		if strings.HasSuffix(r.Path, "_"+KBV+"_vision/points/query") {
			split = r
			break
		}
	}
	for _, r := range cases["without_global"] {
		if strings.HasSuffix(r.Path, "_"+KBV+"_vision/points/query") {
			fallback = r
			break
		}
	}
	if split.Path == "" || fallback.Path == "" {
		t.Fatal("no recorded per-dataset vision query")
	}
	visionColl := "/qdrant/collections/ragflow_" + TA + "_" + KBV + "_vision"
	type tc struct {
		name string
		body []byte
		docs []string
		want string
	}
	refusals := []tc{
		{"has_vector dropped from the cascade", mutate(t, split, func(b map[string]any) {
			w := splitWrapper(b, 0)
			w["must"] = w["must"].([]any)[:1]
		}), nil, RefusalFilter},
		{"has_vector dropped from the plain branch", mutate(t, split, func(b map[string]any) {
			delete(splitWrapper(b, 1), "must_not")
		}), nil, RefusalFilter},
		{"has_vector swapped between the branches", mutate(t, split, func(b map[string]any) {
			splitBranch(b, 0)["filter"] = map[string]any{"must": []any{splitBase(b, 0)}, "must_not": []any{globalClause("vision_global")}}
			splitBranch(b, 1)["filter"] = map[string]any{"must": []any{splitBase(b, 1), globalClause("vision_global")}}
		}), nil, RefusalFilter},
		{"another vector name in the cascade", mutate(t, split, func(b map[string]any) {
			splitWrapper(b, 0)["must"].([]any)[1] = globalClause("vision_dense")
		}), nil, RefusalFilter},
		{"another vector name in the plain branch", mutate(t, split, func(b map[string]any) {
			splitWrapper(b, 1)["must_not"] = []any{globalClause("vision_late")}
		}), nil, RefusalFilter},
		{"has_vector with another key", mutate(t, split, func(b map[string]any) {
			splitWrapper(b, 0)["must"].([]any)[1] = map[string]any{"has_vector": "vision_global", "key": "kb_id"}
		}), nil, RefusalFilter},
		{"base without kb_id", mutate(t, split, func(b map[string]any) {
			bothSplitBases(b, func(base map[string]any) {
				dropMust(base, func(c map[string]any) bool { return clauseKey(c) != "kb_id" })
			})
		}), nil, RefusalFilter},
		{"bases differ", mutate(t, split, func(b map[string]any) {
			setAny(splitBase(b, 1), "doc_id", DV)
		}), nil, RefusalFilter},
		{"foreign kb_id", mutate(t, split, func(b map[string]any) {
			bothSplitBases(b, func(base map[string]any) { setAny(base, "kb_id", KBV, KBX) })
		}), nil, RefusalKBScope},
		{"base without the context exclusion", mutate(t, split, func(b map[string]any) {
			bothSplitBases(b, func(base map[string]any) { base["must_not"] = base["must_not"].([]any)[:1] })
		}), nil, RefusalFilter},
		{"no doc_id under a document restriction", split.bytes(), []string{DV}, RefusalDocScope},
		{"third prefetch", mutate(t, split, func(b map[string]any) {
			prefetch := b["prefetch"].([]any)
			b["prefetch"] = append(prefetch, prefetch[1])
		}), nil, RefusalBody},
		{"single-cascade body (the former S23)", mutate(t, split, func(b map[string]any) {
			base := splitBase(b, 0)
			splitBranch(b, 0)["filter"] = base
			b["prefetch"] = b["prefetch"].([]any)[:1]
		}), nil, RefusalBody},
		{"base-less forms", mutate(t, split, func(b map[string]any) {
			splitBranch(b, 0)["filter"] = map[string]any{"must": []any{globalClause("vision_global")}}
			splitBranch(b, 1)["filter"] = map[string]any{"must_not": []any{globalClause("vision_global")}}
		}), nil, RefusalFilter},
		{"base-less cascade", mutate(t, split, func(b map[string]any) {
			splitBranch(b, 0)["filter"] = map[string]any{"must": []any{globalClause("vision_global")}}
		}), nil, RefusalFilter},
		{"base-less plain branch", mutate(t, split, func(b map[string]any) {
			splitBranch(b, 1)["filter"] = map[string]any{"must_not": []any{globalClause("vision_global")}}
		}), nil, RefusalFilter},
		{"unequal pooled queries", mutate(t, split, func(b map[string]any) {
			rows := splitBranch(b, 1)["query"].([]any)
			rows[0] = append([]any{json.Number("0.5")}, rows[0].([]any)[1:]...)
		}), nil, RefusalBody},
		{"unequal stage-1 limits", mutate(t, split, func(b map[string]any) {
			splitBranch(b, 1)["limit"] = 64
		}), nil, RefusalLimit},
		{"final query differs from the stage-1 query", mutate(t, split, func(b map[string]any) {
			rows := b["query"].(map[string]any)["nearest"].([]any)
			rows[0] = append([]any{json.Number("0.5")}, rows[0].([]any)[1:]...)
		}), nil, RefusalBody},
		{"global limit below the stage-1 limit", mutate(t, split, func(b map[string]any) {
			b["prefetch"].([]any)[0].(map[string]any)["prefetch"].(map[string]any)["limit"] = 64
		}), nil, RefusalLimit},
		{"extra key in the cascade wrapper", mutate(t, split, func(b map[string]any) {
			splitWrapper(b, 0)["should"] = []any{}
		}), nil, RefusalFilter},
		{"extra clause in the plain wrapper", mutate(t, split, func(b map[string]any) {
			w := splitWrapper(b, 1)
			w["must_not"] = append(w["must_not"].([]any), map[string]any{"key": "available_int", "range": map[string]any{"lt": 1}})
		}), nil, RefusalFilter},
		{"filter on the cascade's outer stage", mutate(t, split, func(b map[string]any) {
			b["prefetch"].([]any)[0].(map[string]any)["filter"] = splitWrapper(b, 0)
		}), nil, RefusalBody},
		{"nested prefetch in the plain branch", mutate(t, split, func(b map[string]any) {
			splitBranch(b, 1)["prefetch"] = splitBranch(b, 0)
		}), nil, RefusalBody},
		{"fallback S19 with a nested prefetch", mutate(t, fallback, func(b map[string]any) {
			stage := b["prefetch"].([]any)[0].(map[string]any)
			stage["prefetch"] = map[string]any{"query": []any{0.1}, "using": "vision_global", "filter": stage["filter"], "limit": 512}
		}), nil, RefusalBody},
	}
	for _, c := range refusals {
		t.Run(c.name, func(t *testing.T) {
			v := newEnv(t)
			token := v.register(TA, datasets(KBV), c.docs, true)
			got := v.send(token, http.MethodPost, visionColl+"/points/query", c.body)
			if got.status != http.StatusForbidden || got.refusal != c.want {
				t.Fatalf("status %d refusal %q, want %q (%s)", got.status, got.refusal, c.want, got.body)
			}
			if admitted := v.reg.Admitted(token); len(admitted) != 0 {
				t.Fatalf("admitted %v", admitted)
			}
		})
	}
	// The unchanged bodies pass the same delegation (each cell's refusal is its change's).
	for _, r := range []recordedRequest{split, fallback} {
		v := newEnv(t)
		token := v.register(TA, datasets(KBV), nil, true)
		if got := v.send(token, http.MethodPost, r.Path, r.bytes()); got.status != http.StatusOK {
			t.Fatalf("recorded body refused: %+v", got)
		}
	}
	// Under a document restriction the split body is admitted with the
	// document in both bases (search.py adds doc_id to the base, as for S19).
	v := newEnv(t)
	token := v.register(TA, datasets(KBV), []string{DV}, true)
	restricted := mutate(t, split, func(b map[string]any) {
		bothSplitBases(b, func(base map[string]any) { setAny(base, "doc_id", DV) })
	})
	if got := v.send(token, http.MethodPost, visionColl+"/points/query", restricted); got.status != http.StatusOK || got.refusal != "" {
		t.Fatalf("split body with doc_id under a restriction: %+v %s", got, got.body)
	}
	if admitted := v.reg.Admitted(token); admitted["vision_query_S23s"] != 1 {
		t.Fatalf("admitted %v", admitted)
	}
}
