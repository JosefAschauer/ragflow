package validate

import (
	"encoding/json"
	"net/http"
	"testing"

	"ragflow/internal/common"
)

// TestServerErrorResponse pins the port of api_utils.server_error_response
// the settings routes apply to an exception their route does not catch.
func TestServerErrorResponse(t *testing.T) {
	for name, c := range map[string]struct {
		e    ForkError
		want RouteError
	}{
		"code 401":          {ForkError{Repr: "<Unauthorized>", Code: json.RawMessage(`401`)}, RouteError{http.StatusUnauthorized, common.CodeUnauthorized, "Unauthorized"}},
		"code 401.0":        {ForkError{Repr: "X()", Code: json.RawMessage(`401.0`)}, RouteError{http.StatusUnauthorized, common.CodeUnauthorized, "Unauthorized"}},
		"code \"401\"":      {ForkError{Repr: "X()", Code: json.RawMessage(`"40"`)}, RouteError{http.StatusOK, common.CodeExceptionError, "X()"}},
		"repr names 401":    {ForkError{Repr: "BadRequest('got 401')", Code: json.RawMessage(`400`)}, RouteError{http.StatusUnauthorized, common.CodeUnauthorized, "Unauthorized"}},
		"repr UNAUTHORIZED": {ForkError{Repr: "E('UNAUTHORIZED')", Code: json.RawMessage(`null`)}, RouteError{http.StatusUnauthorized, common.CodeUnauthorized, "Unauthorized"}},
		"index not found":   {ForkError{Repr: "E('index_not_found_exception')", Code: json.RawMessage(`null`)}, RouteError{http.StatusOK, common.CodeExceptionError, "No chunk found, please upload file and parse it."}},
		"str not_found":     {ForkError{Repr: "E()", Str: "x not_found", Code: json.RawMessage(`null`)}, RouteError{http.StatusOK, common.CodeDataError, "No chunk found! Check the chunk status please!"}},
		"repr":              {ForkError{Repr: "UnicodeDecodeError('utf-8')", Code: json.RawMessage(`null`)}, RouteError{http.StatusOK, common.CodeExceptionError, "UnicodeDecodeError('utf-8')"}},
	} {
		if got := ServerErrorResponse(&c.e); *got != c.want {
			t.Errorf("%s: %+v, want %+v", name, *got, c.want)
		}
	}
}

// TestRouteErrors pins each route's code per outcome (plan v2 F7): dataset
// routes answer the fork's message and the ext rule with 101; the document
// PATCH answers the null-name refusal before its ownership checks and the
// model's message after them, both with 102.
func TestRouteErrors(t *testing.T) {
	if r := DatasetRouteError(&Answer{OK: true}); r != nil {
		t.Fatalf("success = %+v", r)
	}
	if r := DatasetRouteError(&Answer{Stage: StageRequest, Message: "m"}); r.Code != common.CodeArgumentError || r.Message != "m" {
		t.Fatalf("fork message = %+v", r)
	}
	if r := DatasetRouteError(&Answer{Stage: StageExt, Message: "e"}); r.Code != common.CodeArgumentError || r.Message != "e" {
		t.Fatalf("ext message = %+v", r)
	}
	if r := DatasetRouteError(&Answer{Stage: StageExt, RefusedKey: "tenant_id", Reason: "unknown_field"}); r.Code != common.CodeArgumentError {
		t.Fatalf("ext refusal = %+v", r)
	}
	name := &Answer{Stage: StageName, Message: "n"}
	model := &Answer{Stage: StageModel, Message: "m"}
	if r := DocumentEarlyError(name); r == nil || r.Code != common.CodeDataError || r.Message != "n" {
		t.Fatalf("early name = %+v", r)
	}
	if r := DocumentEarlyError(model); r != nil {
		t.Fatalf("the model's message answered before the ownership checks: %+v", r)
	}
	if r := DocumentModelError(model); r == nil || r.Code != common.CodeDataError || r.Message != "m" {
		t.Fatalf("model = %+v", r)
	}
	if r := DocumentModelError(name); r != nil {
		t.Fatalf("model check answered the name stage: %+v", r)
	}
}
