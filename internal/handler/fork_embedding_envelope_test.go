package handler

import (
	"encoding/json"
	"net/http"
	"sort"
	"strings"
	"testing"

	"github.com/gin-gonic/gin"

	"ragflow/internal/common"
	"ragflow/internal/service/dataset"
)

// TestForkCheckRouteAnswersInTheForksEnvelopes pins the key set of each
// check_embedding answer (dataset_api.py:1462-1468): success is get_result
// (code and data, no message), not_effective is get_json_result (code,
// message and data), a failure and the body refusal are get_error_data_result
// (code and message, no data key).
func TestForkCheckRouteAnswersInTheForksEnvelopes(t *testing.T) {
	keys := func(routes *fakeForkDatasetRoutes, body string) string {
		t.Helper()
		h := &DatasetsHandler{forkDatasetRoutes: routes}
		c, w := forkContext(http.MethodPost, "/api/v1/datasets/kb-1/embedding/check", []byte(body), &jsonType)
		c.Params = gin.Params{{Key: "dataset_id", Value: "kb-1"}}
		h.CheckEmbedding(c)
		var m map[string]json.RawMessage
		if err := json.Unmarshal(w.Body.Bytes(), &m); err != nil {
			t.Fatalf("body %q: %v", w.Body.String(), err)
		}
		var names []string
		for k := range m {
			names = append(names, k)
		}
		sort.Strings(names)
		return strings.Join(names, ",")
	}
	data := json.RawMessage(`{"summary":{}}`)
	for _, c := range []struct {
		name   string
		answer dataset.ForkCheckAnswer
		body   string
		want   string
	}{
		{"success", dataset.ForkCheckAnswer{Code: common.CodeSuccess, Data: data}, `{"embd_id":"m"}`, "code,data"},
		{"not_effective", dataset.ForkCheckAnswer{Code: common.CodeNotEffective, Message: "below", Data: data, NotEffective: true}, `{"embd_id":"m"}`, "code,data,message"},
		{"not_effective without data", dataset.ForkCheckAnswer{Code: common.CodeNotEffective, Message: "below", NotEffective: true}, `{"embd_id":"m"}`, "code,data,message"},
		{"failure", dataset.ForkCheckAnswer{Code: common.CodeDataError, Message: "no chunks"}, `{"embd_id":"m"}`, "code,message"},
		{"body refusal", dataset.ForkCheckAnswer{}, `{}`, "code,message"},
	} {
		if got := keys(&fakeForkDatasetRoutes{mode: true, checkAnswer: c.answer}, c.body); got != c.want {
			t.Errorf("%s: keys %s; want %s", c.name, got, c.want)
		}
	}
}
