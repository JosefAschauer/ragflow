package visioncanonical

import (
	"encoding/json"
	"errors"
	"os"
	"slices"
	"strconv"
	"strings"
	"testing"
)

func planRequest() PlanRequest {
	return PlanRequest{Schema: PlanSchema, RequestID: "req-1", Profile: "fork-python-v1",
		Scope: Scope{TenantID: "t1", KBID: "kb1", DocID: "doc1", Generation: "g1"}}
}

const goodPlan = `{"schema":"fork-plan.v1","request_id":"req-1","scope":{"tenant_id":"t1","kb_id":"kb1","doc_id":"doc1","generation":"g1"},` +
	`"profile":"fork-python-v1","ranges":[{"from_page":0,"to_page":12,"digest":"0123456789abcdef"},{"from_page":12,"to_page":20,"digest":"fedcba9876543210"}],` +
	`"refused":[],"queue_suffix":"common","vision":false,"vision_settings":null,"toc":false,` + enrichmentOff +
	`,"figure_description":false,"llm_extras":false,"chat_llm_id":""}`

// enrichmentOff is the verdict of a document nobody enabled enrichment for;
// enrichmentTCM the lab TCM dataset's (enabled, VLM lane, vision on).
const enrichmentOff = `"enrichment":{"enabled":false,"expected_version":"7","vlm_model":"","vision_for_doc":false}`
const enrichmentTCM = `"enrichment":{"enabled":true,"expected_version":"7.vlm1.928686bbc4","vlm_model":"62812a38b00c11f1b27127838a5dd4f4","vision_for_doc":true}`

// planEnrichmentGolden is the cross-boundary golden the sidecar test checks
// against the fork's own functions (design r2 Q5, pin P1).
const planEnrichmentGolden = "../../vision_sidecar/testdata/plan_enrichment_golden.json"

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
	figures := strings.Replace(goodPlan, `"figure_description":false`, `"figure_description":true`, 1)
	if got, err := validatePlanResult([]byte(figures), planRequest(), limits); err != nil || !got.FigureDescription {
		t.Fatalf("figure plan = %+v, %v", got, err)
	}
	// P-PARSERS T2 V9b: the two extras keys decode; a 512-character id is carried.
	for _, id := range []string{"gpt-x@default@OpenAI-API-Compatible", strings.Repeat("\u00e9", 512)} {
		extras := strings.Replace(goodPlan, `"llm_extras":false,"chat_llm_id":""`, `"llm_extras":true,"chat_llm_id":"`+id+`"`, 1)
		if got, err := validatePlanResult([]byte(extras), planRequest(), limits); err != nil || !got.LLMExtras || got.ChatLLMID != id {
			t.Fatalf("extras plan (%d characters) = %+v, %v", len([]rune(id)), got, err)
		}
	}
	tcm := strings.Replace(goodPlan, enrichmentOff, enrichmentTCM, 1)
	got, err = validatePlanResult([]byte(tcm), planRequest(), limits)
	want := PlanEnrichment{Enabled: true, ExpectedVersion: "7.vlm1.928686bbc4", VLMModel: "62812a38b00c11f1b27127838a5dd4f4", VisionForDoc: true}
	if err != nil || got.Enrichment != want {
		t.Fatalf("tcm enrichment plan = %+v, %v", got, err)
	}
	// The longest version the column holds, and a lane-off verdict with vision for the document.
	longest := strings.Replace(tcm, `7.vlm1.928686bbc4`, strings.Repeat("v", 32), 1)
	if got, err := validatePlanResult([]byte(longest), planRequest(), limits); err != nil || len(got.Enrichment.ExpectedVersion) != 32 {
		t.Fatalf("32-char version = %+v, %v", got, err)
	}
	hp := strings.Replace(goodPlan, `"expected_version":"7","vlm_model":"","vision_for_doc":false`, `"expected_version":"7.hp1","vlm_model":"","vision_for_doc":true`, 1)
	if got, err := validatePlanResult([]byte(hp), planRequest(), limits); err != nil || got.Enrichment.ExpectedVersion != "7.hp1" || !got.Enrichment.VisionForDoc || got.Enrichment.Enabled {
		t.Fatalf("heading-prefix verdict = %+v, %v", got, err)
	}
	// A dataset model of another shape (the fork stores any string): planned while
	// the document's enrichment is off; with enrichment on only beside the named refusal.
	ref := strings.Replace(tcm, `62812a38b00c11f1b27127838a5dd4f4`, `vlm-model@inst@Provider`, 1)
	refOff := strings.Replace(ref, `"enabled":true`, `"enabled":false`, 1)
	refRefused := strings.Replace(ref, `"refused":[]`, `"refused":["`+RefusalEnrichmentVLMModel+`"]`, 1)
	for name, plan := range map[string]string{"enrichment off": refOff, "refused by name": refRefused,
		"plain model name, enrichment off": strings.Replace(refOff, `vlm-model@inst@Provider`, `qwen2.5-vl-3b-instruct-AWQ`, 1)} {
		if got, err := validatePlanResult([]byte(plan), planRequest(), limits); err != nil || !strings.Contains(got.Enrichment.VLMModel, "-") {
			t.Fatalf("%s: %+v, %v", name, got, err)
		}
	}
	for name, bad := range map[string]string{
		"enrichment missing":                      strings.Replace(goodPlan, `,`+enrichmentOff, ``, 1),
		"enrichment null":                         strings.Replace(goodPlan, enrichmentOff, `"enrichment":null`, 1),
		"enrichment not an object":                strings.Replace(goodPlan, enrichmentOff, `"enrichment":[]`, 1),
		"enrichment extra key":                    strings.Replace(goodPlan, `"vision_for_doc":false}`, `"vision_for_doc":false,"lane":"off"}`, 1),
		"enrichment missing key":                  strings.Replace(goodPlan, `"vlm_model":"",`, ``, 1),
		"enrichment case variant key":             strings.Replace(goodPlan, `"vlm_model"`, `"VLM_model"`, 1),
		"enabled null":                            strings.Replace(goodPlan, `"enabled":false`, `"enabled":null`, 1),
		"enabled not a bool":                      strings.Replace(goodPlan, `"enabled":false`, `"enabled":0`, 1),
		"enabled string":                          strings.Replace(goodPlan, `"enabled":false`, `"enabled":"false"`, 1),
		"vision_for_doc null":                     strings.Replace(goodPlan, `"vision_for_doc":false`, `"vision_for_doc":null`, 1),
		"vision_for_doc not a bool":               strings.Replace(goodPlan, `"vision_for_doc":false`, `"vision_for_doc":1`, 1),
		"version empty":                           strings.Replace(goodPlan, `"expected_version":"7"`, `"expected_version":""`, 1),
		"version null":                            strings.Replace(goodPlan, `"expected_version":"7"`, `"expected_version":null`, 1),
		"version number":                          strings.Replace(goodPlan, `"expected_version":"7"`, `"expected_version":7`, 1),
		"version 33 chars":                        strings.Replace(tcm, `7.vlm1.928686bbc4`, strings.Repeat("v", 33), 1),
		"version with a dash":                     strings.Replace(goodPlan, `"expected_version":"7"`, `"expected_version":"7-hp1"`, 1),
		"version with a space":                    strings.Replace(goodPlan, `"expected_version":"7"`, `"expected_version":"7 "`, 1),
		"version non-ascii":                       strings.Replace(goodPlan, `"expected_version":"7"`, `"expected_version":"7é"`, 1),
		"version trailing newline":                strings.Replace(goodPlan, `"expected_version":"7"`, `"expected_version":"7\n"`, 1),
		"model 31 hex, enrichment on":             strings.Replace(tcm, `62812a38b00c11f1b27127838a5dd4f4`, `62812a38b00c11f1b27127838a5dd4f`, 1),
		"model 33 hex, enrichment on":             strings.Replace(tcm, `62812a38b00c11f1b27127838a5dd4f4`, `62812a38b00c11f1b27127838a5dd4f4a`, 1),
		"model uppercase, enrichment on":          strings.Replace(tcm, `62812a38b00c11f1b27127838a5dd4f4`, `62812A38B00C11F1B27127838A5DD4F4`, 1),
		"model ref, enrichment on, no refusal":    ref,
		"model ref, enrichment on, other refusal": strings.Replace(ref, `"refused":[]`, `"refused":["artifact_heading_prefix"]`, 1),
		"model trailing newline":                  strings.Replace(tcm, `62812a38b00c11f1b27127838a5dd4f4"`, `62812a38b00c11f1b27127838a5dd4f4\n"`, 1),
		"model control character":                 strings.Replace(refOff, `vlm-model@inst@Provider`, `vlm\u0000model`, 1),
		"model leading space":                     strings.Replace(refOff, `vlm-model@inst@Provider`, ` vlm-model`, 1),
		"model over the identifier bound":         strings.Replace(refOff, `vlm-model@inst@Provider`, strings.Repeat("m", 257), 1),
		"model null":                              strings.Replace(goodPlan, `"vlm_model":""`, `"vlm_model":null`, 1),
		"model not a string":                      strings.Replace(goodPlan, `"vlm_model":""`, `"vlm_model":1`, 1),
	} {
		if _, err := validatePlanResult([]byte(bad), planRequest(), limits); !errors.Is(err, ErrResult) {
			t.Errorf("%s: err = %v, want ErrResult", name, err)
		}
	}
	for name, bad := range map[string]string{
		"toc not a bool": strings.Replace(goodPlan, `"toc":false`, `"toc":0`, 1),
		"toc null":       strings.Replace(goodPlan, `"toc":false`, `"toc":null`, 1),
		"toc missing":    strings.Replace(goodPlan, `,"toc":false`, ``, 1),
		"toc string":     strings.Replace(goodPlan, `"toc":false`, `"toc":"true"`, 1),
		// V7: the figure flag is a required boolean.
		"figure_description missing":    strings.Replace(goodPlan, `,"figure_description":false`, ``, 1),
		"figure_description null":       strings.Replace(goodPlan, `"figure_description":false`, `"figure_description":null`, 1),
		"figure_description not a bool": strings.Replace(goodPlan, `"figure_description":false`, `"figure_description":0`, 1),
		"figure_description string":     strings.Replace(goodPlan, `"figure_description":false`, `"figure_description":"false"`, 1),
		// P-PARSERS T2 V9, V9b: both extras keys are required and typed; today's 12-key result is refused.
		"llm_extras missing":           strings.Replace(goodPlan, `,"llm_extras":false`, ``, 1),
		"llm_extras null":              strings.Replace(goodPlan, `"llm_extras":false`, `"llm_extras":null`, 1),
		"llm_extras not a bool":        strings.Replace(goodPlan, `"llm_extras":false`, `"llm_extras":"false"`, 1),
		"chat_llm_id missing":          strings.Replace(goodPlan, `,"chat_llm_id":""`, ``, 1),
		"chat_llm_id null":             strings.Replace(goodPlan, `"chat_llm_id":""`, `"chat_llm_id":null`, 1),
		"chat_llm_id not a string":     strings.Replace(goodPlan, `"chat_llm_id":""`, `"chat_llm_id":7`, 1),
		"chat_llm_id 513":              strings.Replace(goodPlan, `"chat_llm_id":""`, `"chat_llm_id":"`+strings.Repeat("\u00e9", 513)+`"`, 1),
		"the 12-key result":            strings.Replace(goodPlan, `,"llm_extras":false,"chat_llm_id":""`, ``, 1),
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

// TestPlanEnrichmentGolden pins the cross-boundary golden (P1): every verdict
// the fork's own functions produce for the golden's configurations is a result
// this contract decodes unchanged. The sidecar test proves the other half, that
// plan mode emits exactly these values.
func TestPlanEnrichmentGolden(t *testing.T) {
	data, err := os.ReadFile(planEnrichmentGolden)
	if err != nil {
		t.Fatal(err)
	}
	var golden struct {
		Cases []struct {
			Name              string          `json:"name"`
			Enrichment        json.RawMessage `json:"enrichment"`
			Refused           []string        `json:"refused"`
			FigureDescription *bool           `json:"figure_description"`
		} `json:"cases"`
	}
	if err := json.Unmarshal(data, &golden); err != nil || len(golden.Cases) < 10 {
		t.Fatalf("golden: %v, %d cases", err, len(golden.Cases))
	}
	limits := testLimits()
	seen := map[string]bool{}
	refusals := map[string]bool{}
	for _, c := range golden.Cases {
		refused, err := json.Marshal(c.Refused)
		if err != nil || c.Refused == nil {
			t.Fatalf("%s: refused %v", c.Name, c.Refused)
		}
		plan := strings.Replace(goodPlan, enrichmentOff, `"enrichment":`+string(c.Enrichment), 1)
		plan = strings.Replace(plan, `"refused":[]`, `"refused":`+string(refused), 1)
		if c.FigureDescription == nil {
			t.Fatalf("%s: no figure_description", c.Name)
		}
		plan = strings.Replace(plan, `"figure_description":false`, `"figure_description":`+strconv.FormatBool(*c.FigureDescription), 1)
		got, err := validatePlanResult([]byte(plan), planRequest(), limits)
		if err != nil {
			t.Errorf("%s: %v", c.Name, err)
			continue
		}
		var want PlanEnrichment
		if err := json.Unmarshal(c.Enrichment, &want); err != nil || got.Enrichment != want || !slices.Equal(got.Refused, c.Refused) ||
			got.FigureDescription != *c.FigureDescription {
			t.Errorf("%s: decoded %+v %v, golden %s %v (%v)", c.Name, got.Enrichment, got.Refused, c.Enrichment, c.Refused, err)
		}
		seen[want.ExpectedVersion] = true
		for _, r := range c.Refused {
			refusals[r] = true
		}
	}
	// The golden carries every enrichment refusal label this contract admits.
	for _, label := range []string{"artifact_heading_prefix", RefusalEnrichmentVLMModel} {
		if !refusals[label] {
			t.Errorf("golden has no case refusing %q", label)
		}
	}
	// The golden spans the lane-off, VLM, heading-prefix and combined versions.
	for _, version := range []string{"7", "7.vlm1.928686bbc4", "7.hp1", "7.vlm1.928686bbc4.hp1"} {
		if !seen[version] {
			t.Errorf("golden has no case with expected_version %q", version)
		}
	}
}

// TestFigureVerdictCasesPlan pins V8 on the plan wire: every result the sidecar's plan() produced for a document
// row of T1 design 9.1 passes validatePlanResult against its own request and decodes to the case's flag.
func TestFigureVerdictCasesPlan(t *testing.T) {
	seen := map[bool]bool{}
	for _, c := range loadFigureVerdictCases(t) {
		var req PlanRequest
		if err := json.Unmarshal(c.PlanRequest, &req); err != nil {
			t.Fatalf("%s: plan request: %v", c.Name, err)
		}
		got, err := validatePlanResult(c.PlanResult, req, testLimits())
		if err != nil || got.FigureDescription != c.FigureDescription || len(got.Refused) != 0 {
			t.Errorf("%s: %+v, %v; want figure_description %v", c.Name, got, err, c.FigureDescription)
		}
		seen[c.FigureDescription] = true
	}
	if !seen[true] || !seen[false] {
		t.Errorf("the cases cover figure_description %v", seen)
	}
}

// TestExtrasVerdictCasesPlan pins V10 on the plan wire: every result the
// sidecar's plan() produced passes validatePlanResult against its own request
// and decodes to the case's llm_extras, chat_llm_id and refusals.
func TestExtrasVerdictCasesPlan(t *testing.T) {
	seen := map[string]bool{}
	for _, c := range loadExtrasVerdictCases(t) {
		var req PlanRequest
		if err := json.Unmarshal(c.PlanRequest, &req); err != nil {
			t.Fatalf("%s: plan request: %v", c.Name, err)
		}
		got, err := validatePlanResult(c.PlanResult, req, testLimits())
		if err != nil || got.LLMExtras != c.LLMExtras || got.ChatLLMID != c.ChatLLMID || !slices.Equal(got.Refused, c.Refused) {
			t.Errorf("%s: %+v, %v; want %v %q %v", c.Name, got, err, c.LLMExtras, c.ChatLLMID, c.Refused)
		}
		for _, r := range c.Refused {
			seen[r] = true
		}
	}
	if !seen[RefusalChatLLMID] || !seen[RefusalTagKB] {
		t.Errorf("the cases refuse %v; want both %s and %s", seen, RefusalChatLLMID, RefusalTagKB)
	}
}

// TestCallPlanRefusesANegativeVisionGeneration pins Q6's Go validation
// (P-RC267 U4): a negative vision_generation is refused before the process;
// the same request at N passes the request check.
func TestCallPlanRefusesANegativeVisionGeneration(t *testing.T) {
	command := Command{Executable: "/nonexistent/python"}
	r := planRequest()
	r.VisionGeneration = -1
	if _, err := CallPlan(t.Context(), command, r, testLimits()); !errors.Is(err, ErrRequest) {
		t.Fatalf("negative generation: %v; want ErrRequest", err)
	}
	r.VisionGeneration = 17
	if _, err := CallPlan(t.Context(), command, r, testLimits()); err == nil || errors.Is(err, ErrRequest) {
		t.Fatalf("generation 17: %v; want past the request check", err)
	}
}
