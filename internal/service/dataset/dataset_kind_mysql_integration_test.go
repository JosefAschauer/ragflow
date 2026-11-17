//go:build integration

package dataset

import (
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/dao/mysqltest"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode/forkmodetest"
	"ragflow/internal/forksettings/validate"
	"ragflow/internal/service"
)

// TestDatasetKindRoundTripOnMySQL pins D1l on MySQL: in fork mode an
// upstream create writes no profile row and a fork create writes one, and
// ForkDataset, the predicate the update, the embedding check and the PATCH
// route by, answers each kind from those rows (an id with spaces is the
// handler's to trim; an unknown id is upstream). The fork route's request
// model runs in a fake validator here: the real validator is the sidecar's
// worker, outside the Go test. It runs on the MySQL server of
// FORKQUERY_TEST_MYSQL_DSN (mysqltest.Open), never the lab's database.
func TestDatasetKindRoundTripOnMySQL(t *testing.T) {
	db := mysqltest.Open(t, "dataset_kind_it", "")
	models := []interface{}{
		&entity.Document{}, &entity.Knowledgebase{}, &entity.ForkDatasetProfile{}, &entity.ForkDocumentConfig{},
		&entity.ForkObjectInventory{}, &entity.Task{}, &entity.IngestionTask{}, &entity.File2Document{}, &entity.File{},
		&entity.User{}, &entity.Tenant{}, &entity.UserTenant{}, &entity.Connector{}, &entity.Connector2Kb{},
		&entity.TenantModelProvider{}, &entity.TenantModelInstance{}, &entity.TenantModel{}, &entity.UserCanvas{},
	}
	models = append(models, datasetTestExtraModels()...)
	if err := db.AutoMigrate(models...); err != nil {
		t.Fatal(err)
	}
	pushServiceDB(t, db)
	insertCreateDatasetTenant(t, "tenant-1")
	svc := testDatasetCreateService(t)
	svc.docEngine = qdrantTypedDocEngine{}
	forkmodetest.On(t)
	ctx := withDatasetTestContext(t.Context(), "tenant-1", "tenant-1")

	chunkMethod, parseType := "naive", 1
	up, code, err := svc.CreateDataset(ctx, &service.CreateDatasetRequest{Name: "ds-up", ParserID: &chunkMethod, ParseType: &parseType})
	if err != nil || code != common.CodeSuccess {
		t.Fatalf("upstream create = %d, %v", code, err)
	}
	useForkValidator(t, &fakeValidator{answers: []*validate.Answer{createAnswer(t, `{"name":"ds-fork"}`, `{}`)}})
	fork, err := svc.CreateForkDataset(ctx, "tenant-1", nil, []byte(`{"name":"ds-fork"}`))
	if err != nil {
		t.Fatalf("fork create = %v", err)
	}
	upID, forkID := up["id"].(string), fork["id"].(string)
	for id, want := range map[string]bool{upID: false, forkID: true, "00000000000000000000000000000001": false} {
		got, err := svc.ForkDataset(t.Context(), id)
		if err != nil || got != want {
			t.Errorf("ForkDataset(%s) = %v, %v; want %v", id, got, err, want)
		}
	}
	if profile, err := dao.NewForkProfileDAO().Get(t.Context(), db, upID); err != nil || profile != nil {
		t.Errorf("upstream dataset profile = %+v, %v; want none", profile, err)
	}
}
