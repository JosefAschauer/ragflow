package handler

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/engine/types"
	"ragflow/internal/service"
)

// The chunk list answers only the engine's coded refusal with its own code;
// any other error, coded or not (an engine pool error carries a code), stays
// a server error with HTTP 500.
func TestChunkHandlerListChunksAnswersOnlyTheRefusalWithItsCode(t *testing.T) {
	cases := []struct {
		name     string
		err      error
		wantHTTP int
		wantCode common.ErrorCode
	}{
		{"coded refusal", &types.CodedRefusal{ErrCode: common.CodeDataError, Message: "refused"},
			http.StatusOK, common.CodeDataError},
		{"other coded error", codedTestError{code: common.CodeDataError, msg: "pool exhausted"},
			http.StatusInternalServerError, common.CodeServerError},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			mock := &mockChunkSvc{listFn: func(context.Context, *service.ListChunksRequest) (*service.ListChunksResponse, error) {
				return nil, tc.err
			}}
			r, h := setupChunkHandlerWithUser("user-1", mock)
			r.GET("/api/v1/datasets/:dataset_id/documents/:document_id/chunks", h.ListChunks)
			w := httptest.NewRecorder()
			r.ServeHTTP(w, httptest.NewRequest(http.MethodGet, "/api/v1/datasets/kb-1/documents/doc-1/chunks", nil))

			if w.Code != tc.wantHTTP {
				t.Fatalf("status = %d, want %d; body %s", w.Code, tc.wantHTTP, w.Body.String())
			}
			var body struct {
				Code    common.ErrorCode `json:"code"`
				Message string           `json:"message"`
			}
			if err := json.Unmarshal(w.Body.Bytes(), &body); err != nil {
				t.Fatalf("body %q: %v", w.Body.String(), err)
			}
			if body.Code != tc.wantCode || body.Message != tc.err.Error() {
				t.Fatalf("body = %+v, want code %d message %q", body, tc.wantCode, tc.err.Error())
			}
		})
	}
}
