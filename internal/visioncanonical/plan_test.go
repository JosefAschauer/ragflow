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
	`"refused":[],"queue_suffix":"common"}`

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
