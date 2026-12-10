package handler

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"

	"github.com/gin-gonic/gin"

	"ragflow/internal/common"
	"ragflow/internal/entity"
	"ragflow/internal/permission"
	dataset "ragflow/internal/service/dataset"
)

// graphDeleteUnreachedEngine is the service's answer when the request reaches
// DatasetArtifactService.DeleteDocumentGraph: the handler tests run without a
// document engine, so a request past the permission check ends here.
const graphDeleteUnreachedEngine = "document engine is not initialized"

// callDeleteDocumentGraph runs DELETE /datasets/{dataset_id}/documents/{document_id}/structure/graph
// as userID through the route handler and returns the HTTP status and the
// JSON envelope.
func callDeleteDocumentGraph(t *testing.T, userID, datasetID string) (int, artifactGraphResponse) {
	t.Helper()
	gin.SetMode(gin.TestMode)
	w := httptest.NewRecorder()
	req := httptest.NewRequest(http.MethodDelete, "/api/v1/datasets/"+datasetID+"/documents/doc-1/structure/graph", nil)
	c, _ := gin.CreateTestContext(w)
	c.Request = req.WithContext(permission.WithIdentity(req.Context(), userID, userID))
	c.Set("user", &entity.User{ID: userID})
	c.Params = gin.Params{{Key: "dataset_id", Value: datasetID}, {Key: "document_id", Value: "doc-1"}}
	h := &DatasetArtifactHandler{datasetSvc: dataset.NewDatasetService()}
	h.DeleteDocumentGraph(c)
	var body artifactGraphResponse
	if err := json.Unmarshal(w.Body.Bytes(), &body); err != nil {
		t.Fatalf("unmarshal response: %v body=%s", err, w.Body.String())
	}
	return w.Code, body
}

// TestDeleteDocumentGraphRefusesACallerWithoutReadAccess pins WP17 Must-keep 1
// at the route handler: deleting a document's structure graph needs read
// access to the dataset. A caller of another tenant gets the permission
// refusal in the JSON body (respondPermissionError, HTTP 200, code 403
// "Permission denied") and the delete never reaches the service. The owner's
// request (control) passes the check and reaches the service, which answers
// that the test has no document engine, so the refusal is not a lookup or
// authentication failure.
func TestDeleteDocumentGraphRefusesACallerWithoutReadAccess(t *testing.T) {
	db := setupArtifactGraphDB(t)
	const kbID = "33333333333343338333333333333333"
	insertArtifactGraphKB(t, db, kbID, "owner-1")

	// member-1 is a joined "normal" member of owner-1's tenant: the dataset's
	// permission "me" still refuses it, so a tenant-membership check alone is
	// not the read check.
	valid := string(entity.StatusValid)
	if err := db.Create(&entity.UserTenant{ID: "ut-graph-delete-member-1", UserID: "member-1", TenantID: "owner-1",
		Role: "normal", Status: &valid}).Error; err != nil {
		t.Fatalf("insert tenant member: %v", err)
	}
	for _, caller := range []string{"intruder-1", "member-1"} {
		t.Run("caller without read access "+caller, func(t *testing.T) {
			status, body := callDeleteDocumentGraph(t, caller, kbID)
			if status != http.StatusOK {
				t.Fatalf("HTTP status = %d, want 200 (the refusal is in the body); body=%+v", status, body)
			}
			if body.Code != int(common.CodeForbidden) || body.Message != "Permission denied" {
				t.Fatalf("body = %d %q, want %d %q; the delete must not reach the service",
					body.Code, body.Message, common.CodeForbidden, "Permission denied")
			}
		})
	}
	t.Run("owner reaches the delete", func(t *testing.T) {
		status, body := callDeleteDocumentGraph(t, "owner-1", kbID)
		if status != http.StatusOK || body.Code != int(common.CodeDataError) || body.Message != graphDeleteUnreachedEngine {
			t.Fatalf("status %d body %d %q, want 200 %d %q (the request reached the service)",
				status, body.Code, body.Message, common.CodeDataError, graphDeleteUnreachedEngine)
		}
	})
}
