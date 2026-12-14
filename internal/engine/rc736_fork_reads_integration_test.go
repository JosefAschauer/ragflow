//go:build integration

package engine

import (
	"errors"
	"testing"

	"ragflow/internal/dao"
	"ragflow/internal/dao/mysqltest"
	"ragflow/internal/engine/types"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode/forkmodetest"

	"gorm.io/gorm"
)

// RC-736 R2-6 on the lab's MySQL (utf8mb4_unicode_ci): a dataset id in another
// letter case than the profile row matches the row under the collation, and
// the router must classify it as Search does (dao.ErrForkMixedRetrieval), not
// serve it as a fork dataset. SQLite's default collation cannot express this.

const caseDataset = "rc736casedataset"

func caseRouter(t *testing.T, database string) *forkQdrantRouter {
	t.Helper()
	forkmodetest.On(t)
	db := mysqltest.Open(t, database, "&loc=Local")
	if err := db.AutoMigrate(&entity.ForkDatasetProfile{}, &entity.Knowledgebase{}); err != nil {
		t.Fatal(err)
	}
	if err := db.Create(&entity.ForkDatasetProfile{KbID: caseDataset, Profile: entity.ForkProfileV1}).Error; err != nil {
		t.Fatal(err)
	}
	bounded, _ := newBounded(t)
	r := newForkQdrantRouter(bounded, &fakeChunkStore{})
	r.db = func() *gorm.DB { return db }
	return r
}

const upperCaseDataset = "RC736CASEDATASET"

func TestRC736C1_ListDatasetInAnotherLetterCase(t *testing.T) {
	r := caseRouter(t, "rc736_c1")
	if _, _, err := r.ListDocumentChunks(t.Context(), listQ(caseDataset)); errors.Is(err, dao.ErrForkMixedRetrieval) {
		t.Fatalf("the exact spelling is refused: %v", err)
	}
	if _, _, err := r.ListDocumentChunks(t.Context(), listQ(upperCaseDataset)); !errors.Is(err, dao.ErrForkMixedRetrieval) {
		t.Fatalf("ListDocumentChunks(%s) = %v; want ErrForkMixedRetrieval", upperCaseDataset, err)
	}
}

func TestRC736C2_ImageDatasetInAnotherLetterCase(t *testing.T) {
	r := caseRouter(t, "rc736_c2")
	q := types.DocumentImageOwner{IndexName: routerIndex, DatasetID: upperCaseDataset, ImageID: upperCaseDataset + "-img"}
	if _, _, err := r.FindDocumentImageOwner(t.Context(), q); !errors.Is(err, dao.ErrForkMixedRetrieval) {
		t.Fatalf("FindDocumentImageOwner(%s) = %v; want ErrForkMixedRetrieval", upperCaseDataset, err)
	}
}

func TestRC736C3_GraphDatasetInAnotherLetterCase(t *testing.T) {
	r := caseRouter(t, "rc736_c3")
	if _, _, err := r.DatasetGraph(t.Context(), graphQ(upperCaseDataset)); !errors.Is(err, dao.ErrForkMixedRetrieval) {
		t.Fatalf("DatasetGraph(%s) = %v; want ErrForkMixedRetrieval", upperCaseDataset, err)
	}
}
