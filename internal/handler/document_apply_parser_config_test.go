package handler

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"strconv"
	"strings"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/entity"
	"ragflow/internal/permission"
	"ragflow/internal/service/document"

	"github.com/gin-gonic/gin"
)

func (f *fakeDocumentService) ApplyDatasetParserConfig(ctx context.Context, datasetID string, parserConfigDefaults entity.JSONMap) (*document.ApplyDatasetParserConfigResponse, common.ErrorCode, error) {
	return &document.ApplyDatasetParserConfigResponse{DatasetID: datasetID}, common.CodeSuccess, nil
}

type applyParserConfigService struct {
	fakeDocumentService
	called   bool
	code     common.ErrorCode
	err      error
	ctx      context.Context
	defaults entity.JSONMap
}

func (s *applyParserConfigService) ApplyDatasetParserConfig(ctx context.Context, datasetID string, parserConfigDefaults entity.JSONMap) (*document.ApplyDatasetParserConfigResponse, common.ErrorCode, error) {
	s.called = true
	s.ctx = ctx
	s.defaults = parserConfigDefaults
	if permission.UserIDFromContext(ctx) != "user-1" || datasetID != "kb-1" {
		return nil, common.CodeArgumentError, errors.New("wrong user or dataset")
	}
	return &document.ApplyDatasetParserConfigResponse{DatasetID: datasetID, TotalDocuments: 3, UpdatedDocuments: 2, UnchangedDocuments: 1}, s.code, s.err
}

func TestApplyDatasetParserConfigHandler(t *testing.T) {
	gin.SetMode(gin.TestMode)
	for _, tc := range []struct {
		name string
		body string
		auth bool
		code common.ErrorCode
		err  error
	}{
		{"success without body", "", true, common.CodeSuccess, nil},
		{"active ingestion", "", true, common.CodeConflict, errors.New("stop parsing before applying settings")},
		{"unauthenticated", "", false, common.CodeSuccess, nil},
	} {
		t.Run(tc.name, func(t *testing.T) {
			svc := &applyParserConfigService{code: tc.code, err: tc.err}
			h := NewDocumentHandler(svc, nil, nil)
			r := gin.New()
			r.POST("/api/v1/datasets/:dataset_id/documents/apply-parser-config", func(c *gin.Context) {
				if tc.auth {
					c.Set("user", &entity.User{ID: "user-1"})
					c.Request = c.Request.WithContext(permission.WithIdentity(c.Request.Context(), "user-1", ""))
				}
				h.ApplyDatasetParserConfig(c)
			})
			req := httptest.NewRequest(http.MethodPost, "/api/v1/datasets/kb-1/documents/apply-parser-config", strings.NewReader(tc.body))
			rec := httptest.NewRecorder()
			r.ServeHTTP(rec, req)
			var body struct {
				Code common.ErrorCode                           `json:"code"`
				Data *document.ApplyDatasetParserConfigResponse `json:"data"`
			}
			if err := json.Unmarshal(rec.Body.Bytes(), &body); err != nil {
				t.Fatal(err)
			}
			if svc.called != tc.auth {
				t.Fatalf("called=%t auth=%t", svc.called, tc.auth)
			}
			if !tc.auth {
				if body.Code == common.CodeSuccess {
					t.Fatal("unauthenticated request succeeded")
				}
				return
			}
			if body.Code != tc.code || permission.UserIDFromContext(svc.ctx) != "user-1" {
				t.Fatalf("response=%s context identity=%q", rec.Body.String(), permission.UserIDFromContext(svc.ctx))
			}
			// The shared-build handler never reads the body; the enterprise-only
			// case is covered by document_apply_parser_config_ee_test.go.
			if svc.defaults != nil {
				t.Fatalf("defaults = %#v, want none when the request carries no body", svc.defaults)
			}
			if tc.err == nil && (body.Data == nil || body.Data.UpdatedDocuments != 2 || body.Data.UnchangedDocuments != 1) {
				t.Fatalf("response=%s", rec.Body.String())
			}
		})
	}
}

type reparseRequiredService struct {
	fakeDocumentService
	reparse int64
}

func (s *reparseRequiredService) ApplyDatasetParserConfig(_ context.Context, datasetID string, _ entity.JSONMap) (*document.ApplyDatasetParserConfigResponse, common.ErrorCode, error) {
	return &document.ApplyDatasetParserConfigResponse{DatasetID: datasetID, TotalDocuments: 3, UpdatedDocuments: 3 - s.reparse,
		ReparseRequiredDocuments: s.reparse}, common.CodeSuccess, nil
}

// TestApplyDatasetParserConfigHandlerReportsReparseRequired pins the fork
// branch's wire: reparse_required_documents is always present (0 included)
// and a non-zero count names the kept parsed files in the message.
func TestApplyDatasetParserConfigHandlerReportsReparseRequired(t *testing.T) {
	gin.SetMode(gin.TestMode)
	for _, reparse := range []int64{0, 2} {
		h := NewDocumentHandler(&reparseRequiredService{reparse: reparse}, nil, nil)
		r := gin.New()
		r.POST("/api/v1/datasets/:dataset_id/documents/apply-parser-config", func(c *gin.Context) {
			c.Set("user", &entity.User{ID: "user-1"})
			h.ApplyDatasetParserConfig(c)
		})
		rec := httptest.NewRecorder()
		r.ServeHTTP(rec, httptest.NewRequest(http.MethodPost, "/api/v1/datasets/kb-1/documents/apply-parser-config", nil))
		var body struct {
			Message string                     `json:"message"`
			Data    map[string]json.RawMessage `json:"data"`
		}
		if err := json.Unmarshal(rec.Body.Bytes(), &body); err != nil {
			t.Fatal(err)
		}
		if got := string(body.Data["reparse_required_documents"]); got != strconv.FormatInt(reparse, 10) {
			t.Fatalf("reparse=%d: reparse_required_documents = %q in %s", reparse, got, rec.Body.String())
		}
		named := strings.Contains(body.Message, "2 parsed files keep their settings")
		if named != (reparse > 0) {
			t.Fatalf("reparse=%d: message %q", reparse, body.Message)
		}
	}
}
