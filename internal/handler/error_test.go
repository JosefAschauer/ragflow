package handler

import (
	"net/http"
	"net/http/httptest"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/service"

	"github.com/gin-gonic/gin"
)

// The parity rows answer the fork's MethodNotAllowed byte for byte, with its
// Content-Type (production probed 2026-10-09: HTTP 200, these 82 bytes).
func TestHandleNoRouteMatchesPythonMethodNotAllowed(t *testing.T) {
	gin.SetMode(gin.TestMode)
	const want = `{"code":100,"data":null,"message":"<MethodNotAllowed '405: Method Not Allowed'>"}` + "\n"
	for _, tc := range []struct{ method, path string }{
		{http.MethodGet, "/api/v1/auth/login/"},
		{http.MethodPost, "/api/v1/chats//sessions"},
		{http.MethodPatch, "/api/v1/chats/chat-1/sessions/"},
		{http.MethodGet, "/api/v1/datasets/abc/retrieval"},
		{http.MethodTrace, "/api/v1/datasets/abc//retrieval"},
		{http.MethodGet, "/api/v1/datasets/abc/retrieval/"},
		{http.MethodPut, "//api//v1/datasets/abc/retrieval//"},
	} {
		recorder := httptest.NewRecorder()
		context, _ := gin.CreateTestContext(recorder)
		context.Request = httptest.NewRequest(tc.method, tc.path, nil)

		HandleNoRoute(context)

		if recorder.Code != http.StatusOK || recorder.Body.String() != want ||
			recorder.Header().Get("Content-Type") != "application/json" {
			t.Errorf("%s %s: %d %q %q, want 200 %q application/json", tc.method, tc.path,
				recorder.Code, recorder.Header().Get("Content-Type"), recorder.Body.String(), want)
		}
	}
}

func TestIngestionTaskErrorCode(t *testing.T) {
	testCases := []struct {
		name string
		err  error
		want common.ErrorCode
	}{
		{
			name: "invalid transition",
			err:  &service.InvalidTaskTransitionError{TaskID: "task-1", From: common.CREATED, To: common.COMPLETED},
			want: common.CodeConflict,
		},
		{
			name: "status conflict",
			err:  &service.TaskStatusConflictError{TaskID: "task-1", ExpectedFrom: common.CREATED, AttemptedTo: common.RUNNING, ActualCurrent: common.STOPPING},
			want: common.CodeConflict,
		},
		{
			name: "task not found",
			err:  common.ErrTaskNotFound,
			want: common.CodeNotFound,
		},
		{
			name: "fallback",
			err:  common.ErrInvalidToken,
			want: common.CodeExceptionError,
		},
	}

	for _, tc := range testCases {
		if got := IngestionTaskErrorCode(tc.err); got != tc.want {
			t.Fatalf("%s: got %d, want %d", tc.name, got, tc.want)
		}
	}
}
