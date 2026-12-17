package admin

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/gin-gonic/gin"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/testutil"
)

// TestRC787A1_DeleteUserAnswersConflictWhileADatasetIsUnderALiveDeleteLease
// (RC-787 M0, A1): the admin handler answers CodeConflict, not a server error,
// when the user delete is refused in the lease loop because another delete
// holds one of the user's datasets. It drives the real Service.DeleteUser and
// UserDeletionService.DeleteTx on the unit fixture; the refusal comes before
// any external step, so no engine or storage is needed.
func TestRC787A1_DeleteUserAnswersConflictWhileADatasetIsUnderALiveDeleteLease(t *testing.T) {
	gin.SetMode(gin.TestMode)
	models := []interface{}{
		&entity.User{}, &entity.Tenant{}, &entity.UserTenant{},
		&entity.Knowledgebase{}, &entity.ForkDatasetProfile{}, &entity.ForkDocumentConfig{}, &entity.ForkObjectInventory{}, &entity.ForkEnrichmentDecision{}, &entity.Document{}, &entity.Task{}, &entity.File{}, &entity.File2Document{},
		&entity.Chat{}, &entity.ChatSession{}, &entity.ConversationMessage{}, &entity.ConversationReference{},
		&entity.API4Conversation{}, &entity.API4ConversationMessage{}, &entity.API4ConversationReference{},
		&entity.ChatChannel{}, &entity.UserCanvas{}, &entity.UserCanvasVersion{},
		&entity.Search{}, &entity.Memory{}, &entity.MemoryTask{}, &entity.MCPServer{},
		&entity.SkillSearchConfig{},
		&entity.CompilationTemplate{}, &entity.CompilationTemplateGroup{},
		&entity.Connector{}, &entity.Connector2Kb{}, &entity.SyncLogs{},
		&entity.KnowledgeCompileDataset{}, &entity.KnowledgeCompileBacklog{}, &entity.KnowledgeCompileInflight{}, &entity.WikiDocumentDirty{}, &entity.PipelineOperationLog{},
		&entity.IngestionTask{}, &entity.IngestionTaskLog{}, &entity.FileCommit{}, &entity.FileCommitItem{},
		&entity.TenantModelProvider{}, &entity.TenantModelInstance{}, &entity.TenantModel{},
		&entity.TenantLangfuse{}, &entity.APIToken{}, &entity.InvitationCode{},
	}
	models = append(models, fileCommitAdminTestModels()...)
	db := testutil.SetupTestDB(t, models...)
	t.Cleanup(testutil.ReplaceDBForTest(t, db))

	active := string(entity.StatusValid)
	user := &entity.User{ID: "victim", Email: "victim@example.test", Nickname: "Victim", IsActive: "0", IsAuthenticated: "1", IsAnonymous: "0"}
	later := time.Now().Add(10 * time.Minute)
	for _, row := range []any{
		user,
		&entity.UserTenant{ID: "membership", UserID: user.ID, TenantID: "owned-tenant", Role: "owner"},
		&entity.Knowledgebase{ID: "kb-1", TenantID: "owned-tenant", Name: "Dataset", ParserID: "naive", CreatedBy: user.ID,
			Permission: "me", EmbdID: "e", Status: &active},
		// Another delete holds the dataset: a live delete lease.
		&entity.KnowledgeCompileDataset{DatasetID: "kb-1", TenantID: "owned-tenant", ClaimOwner: "delete:other", ClaimToken: "tok-other", ClaimExpiresAt: &later},
	} {
		if err := db.Create(row).Error; err != nil {
			t.Fatal(err)
		}
	}

	recorder := httptest.NewRecorder()
	ctx, _ := gin.CreateTestContext(recorder)
	ctx.Request = httptest.NewRequest(http.MethodDelete, "/api/v1/admin/users/"+user.Email, nil)
	ctx.Params = gin.Params{{Key: "username", Value: user.Email}}

	(&Handler{service: NewService()}).DeleteUser(ctx)

	var response struct {
		Code    common.ErrorCode `json:"code"`
		Message string           `json:"message"`
	}
	if err := json.Unmarshal(recorder.Body.Bytes(), &response); err != nil {
		t.Fatalf("decode response %q: %v", recorder.Body.String(), err)
	}
	if response.Code != common.CodeConflict {
		t.Fatalf("response = %s; want code %d (CodeConflict)", recorder.Body.String(), common.CodeConflict)
	}
	// The refusal came from the lease loop, not from another step.
	if !strings.Contains(response.Message, "under a live delete lease") {
		t.Fatalf("message %q does not name the live delete lease", response.Message)
	}
	// Nothing was committed, and the other holder's lease is untouched.
	if _, err := dao.NewUserDAO().GetByID(t.Context(), db, user.ID); err != nil {
		t.Fatalf("the user row is gone: %v", err)
	}
	var row entity.KnowledgeCompileDataset
	if err := db.Take(&row, "dataset_id = ?", "kb-1").Error; err != nil {
		t.Fatal(err)
	}
	if row.ClaimOwner != "delete:other" || row.ClaimToken != "tok-other" {
		t.Fatalf("the other holder's lease changed: owner %q token %q", row.ClaimOwner, row.ClaimToken)
	}
}
