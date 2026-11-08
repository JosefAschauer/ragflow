package handler

import (
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"sort"
	"strings"
	"testing"

	"github.com/gin-gonic/gin"

	"ragflow/internal/common"
	"ragflow/internal/forksettings/validate"
)

// TestForkRouteErrorEnvelopes pins writeForkRouteError's envelopes: a
// get_json_result branch of server_error_response (JSONResult) carries
// data null and its HTTP status (401 for the structured 401); every other
// refusal carries code and message only (get_error_data_result /
// get_result); a plain error is a server error without data.
func TestForkRouteErrorEnvelopes(t *testing.T) {
	gin.SetMode(gin.TestMode)
	answer := func(err error) (int, string) {
		w := httptest.NewRecorder()
		c, _ := gin.CreateTestContext(w)
		writeForkRouteError(c, err)
		var m map[string]json.RawMessage
		if e := json.Unmarshal(w.Body.Bytes(), &m); e != nil {
			t.Fatalf("body %q: %v", w.Body.String(), e)
		}
		var names []string
		for k, v := range m {
			if k == "data" && string(v) != "null" {
				k = "data:" + string(v)
			}
			names = append(names, k)
		}
		sort.Strings(names)
		return w.Code, strings.Join(names, ",")
	}
	for _, c := range []struct {
		name       string
		err        error
		wantStatus int
		wantKeys   string
	}{
		{"401", validate.ServerErrorResponse(&validate.ForkError{Repr: "<Unauthorized>", Code: json.RawMessage(`401`)}), http.StatusUnauthorized, "code,data,message"},
		{"repr", validate.ServerErrorResponse(&validate.ForkError{Repr: "E()", Code: json.RawMessage(`null`)}), http.StatusOK, "code,data,message"},
		{"str not_found", validate.ServerErrorResponse(&validate.ForkError{Repr: "E()", Str: "x not_found", Code: json.RawMessage(`null`)}), http.StatusOK, "code,message"},
		{"argument refusal", &validate.RouteError{Status: http.StatusOK, Code: common.CodeArgumentError, Message: "bad"}, http.StatusOK, "code,message"},
		{"plain error", errors.New("boom"), http.StatusOK, "code,message"},
	} {
		status, keys := answer(c.err)
		if status != c.wantStatus || keys != c.wantKeys {
			t.Errorf("%s: %d %s; want %d %s", c.name, status, keys, c.wantStatus, c.wantKeys)
		}
	}
}
