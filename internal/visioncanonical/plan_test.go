package visioncanonical

import (
	"errors"
	"strings"
	"testing"
)

func planRequest() PlanRequest {
	return PlanRequest{Schema: PlanSchema, RequestID: "req-1", Profile: "fork-python-v1",
		Scope: Scope{TenantID: "t1", KBID: "kb1", DocID: "doc1", Generation: "g1"}}
}

const goodPlan = `{"schema":"fork-plan.v1","request_id":"req-1","scope":{"tenant_id":"t1","kb_id":"kb1","doc_id":"doc1","generation":"g1"},` +
	`"profile":"fork-python-v1","ranges":[{"from_page":0,"to_page":12,"digest":"0123456789abcdef"},{"from_page":12,"to_page":20,"digest":"fedcba9876543210"}],` +
	`"refused":[],"queue_suffix":"common","vision":false,"vision_settings":null,"toc":false}`

const visionSettingsJSON = `{"vision_quantization":"int8","vision_sparse_mode":"sentence_transformers",` +
	`"vision_sparse_model_id":"naver/splade-v3-distilbert","vision_retrieval_id":"jina@default@HuggingFace"}`

// TestValidatePlanResult pins the plan-mode result contract: exact envelope,
// scope and range spelling, ordered ranges with fork digests, distinct refusals.
func TestValidatePlanResult(t *testing.T) {
	limits := testLimits()
	if got, err := validatePlanResult([]byte(goodPlan), planRequest(), limits); err != nil || len(got.Ranges) != 2 || got.Ranges[1].FromPage != 12 {
		t.Fatalf("good plan = %+v, %v", got, err)
	}
	zero := strings.Replace(goodPlan, `[{"from_page":0,"to_page":12,"digest":"0123456789abcdef"},{"from_page":12,"to_page":20,"digest":"fedcba9876543210"}]`, `[]`, 1)
	if got, err := validatePlanResult([]byte(zero), planRequest(), limits); err != nil || len(got.Ranges) != 0 {
		t.Fatalf("zero-range plan = %+v, %v", got, err)
	}
	refused := strings.Replace(goodPlan, `"refused":[]`, `"refused":["vision","toc"]`, 1)
	if got, err := validatePlanResult([]byte(refused), planRequest(), limits); err != nil || len(got.Refused) != 2 {
		t.Fatalf("refused plan = %+v, %v", got, err)
	}
	// The longest label admission() can emit (64-byte parser id, a layout name
	// of 128 four-byte characters) is a refusal, as in admit mode; a byte more is not.
	long := "parser:" + strings.Repeat("p", 64) + "/" + strings.Repeat("\U0001F600", 128)
	for label, ok := range map[string]bool{long: true, long + "x": false} {
		plan := strings.Replace(goodPlan, `"refused":[]`, `"refused":["`+label+`"]`, 1)
		got, err := validatePlanResult([]byte(plan), planRequest(), limits)
		if ok && (err != nil || len(got.Refused) != 1 || got.Refused[0] != label) {
			t.Fatalf("longest label (%d bytes): %+v, %v", len(label), got, err)
		}
		if !ok && !errors.Is(err, ErrResult) {
			t.Fatalf("label of %d bytes: err = %v, want ErrResult", len(label), err)
		}
	}
	vision := strings.Replace(goodPlan, `"vision":false,"vision_settings":null`, `"vision":true,"vision_settings":`+visionSettingsJSON, 1)
	got, err := validatePlanResult([]byte(vision), planRequest(), limits)
	if err != nil || !got.Vision || got.VisionSettings == nil || got.VisionSettings.Quantization != "int8" ||
		got.VisionSettings.Map()["vision_retrieval_id"] != "jina@default@HuggingFace" || got.VisionSettings.Map()["vision_sparse_model_id"] != SparseModelSPLADE {
		t.Fatalf("vision plan = %+v, %v", got, err)
	}
	off := strings.Replace(vision, `"vision_sparse_mode":"sentence_transformers","vision_sparse_model_id":"naver/splade-v3-distilbert"`,
		`"vision_sparse_mode":"off","vision_sparse_model_id":""`, 1)
	if got, err := validatePlanResult([]byte(off), planRequest(), limits); err != nil || got.VisionSettings.SparseMode != "off" {
		t.Fatalf("sparse-off vision plan = %+v, %v", got, err)
	}
	toc := strings.Replace(goodPlan, `"toc":false`, `"toc":true`, 1)
	if got, err := validatePlanResult([]byte(toc), planRequest(), limits); err != nil || !got.TOC {
		t.Fatalf("toc plan = %+v, %v", got, err)
	}
	for name, bad := range map[string]string{
		"toc not a bool":               strings.Replace(goodPlan, `"toc":false`, `"toc":0`, 1),
		"toc null":                     strings.Replace(goodPlan, `"toc":false`, `"toc":null`, 1),
		"toc missing":                  strings.Replace(goodPlan, `,"toc":false`, ``, 1),
		"toc string":                   strings.Replace(goodPlan, `"toc":false`, `"toc":"true"`, 1),
		"vision flag without settings": strings.Replace(goodPlan, `"vision":false`, `"vision":true`, 1),
		"settings without flag":        strings.Replace(vision, `"vision":true`, `"vision":false`, 1),
		"vision not a bool":            strings.Replace(goodPlan, `"vision":false`, `"vision":0`, 1),
		"vision null":                  strings.Replace(goodPlan, `"vision":false`, `"vision":null`, 1),
		"vision missing":               strings.Replace(goodPlan, `"vision":false,`, ``, 1),
		"settings missing":             strings.Replace(goodPlan, `,"vision_settings":null`, ``, 1),
		"settings extra key":           strings.Replace(vision, `"vision_retrieval_id"`, `"extra":"x","vision_retrieval_id"`, 1),
		"settings missing key":         strings.Replace(vision, `"vision_quantization":"int8",`, ``, 1),
		"settings null value":          strings.Replace(vision, `"vision_quantization":"int8"`, `"vision_quantization":null`, 1),
		"unknown quantization":         strings.Replace(vision, `"int8"`, `"pq"`, 1),
		"empty quantization":           strings.Replace(vision, `"int8"`, `""`, 1),
		"bm25 sparse":                  strings.Replace(vision, `"sentence_transformers"`, `"bm25"`, 1),
		"other sparse model":           strings.Replace(vision, `naver/splade-v3-distilbert`, `other/splade`, 1),
		"sparse off with a model":      strings.Replace(vision, `"sentence_transformers"`, `"off"`, 1),
		"sparse on without a model":    strings.Replace(vision, `"naver/splade-v3-distilbert"`, `""`, 1),
		"legacy ref":                   strings.Replace(vision, `jina@default@HuggingFace`, `jina@HuggingFace`, 1),
		"bare ref":                     strings.Replace(vision, `jina@default@HuggingFace`, `jina`, 1),
		"empty ref":                    strings.Replace(vision, `jina@default@HuggingFace`, ``, 1),
		"case variant setting":         strings.Replace(vision, `"vision_quantization"`, `"Vision_quantization"`, 1),
	} {
		if _, err := validatePlanResult([]byte(bad), planRequest(), limits); !errors.Is(err, ErrResult) {
			t.Errorf("%s: err = %v, want ErrResult", name, err)
		}
	}
	for name, bad := range map[string]string{
		"foreign scope":      strings.Replace(goodPlan, `"doc_id":"doc1"`, `"doc_id":"doc2"`, 1),
		"other request":      strings.Replace(goodPlan, `"req-1"`, `"req-2"`, 1),
		"case variant scope": strings.Replace(goodPlan, `"tenant_id"`, `"Tenant_id"`, 1),
		"case variant range": strings.Replace(goodPlan, `"from_page":0`, `"From_page":0`, 1),
		"extra envelope key": strings.Replace(goodPlan, `"queue_suffix"`, `"extra":1,"queue_suffix"`, 1),
		"duplicate key":      strings.Replace(goodPlan, `"profile"`, `"profile":"fork-python-v1","profile"`, 1),
		"empty range":        strings.Replace(goodPlan, `"to_page":20`, `"to_page":12`, 1),
		"negative from":      strings.Replace(goodPlan, `"from_page":0`, `"from_page":-1`, 1),
		"bad digest":         strings.Replace(goodPlan, `0123456789abcdef`, `0123456789ABCDEF`, 1),
		"null ranges":        strings.Replace(goodPlan, `[{"from_page":0,"to_page":12,"digest":"0123456789abcdef"},{"from_page":12,"to_page":20,"digest":"fedcba9876543210"}]`, `null`, 1),
		"duplicate refusal":  strings.Replace(goodPlan, `"refused":[]`, `"refused":["toc","toc"]`, 1),
		"unknown queue":      strings.Replace(goodPlan, `"common"`, `"vision"`, 1),
		"trailing data":      goodPlan + `{}`,
	} {
		if _, err := validatePlanResult([]byte(bad), planRequest(), limits); !errors.Is(err, ErrResult) && !errors.Is(err, ErrLimit) {
			t.Errorf("%s: err = %v, want rejection", name, err)
		}
	}
}
