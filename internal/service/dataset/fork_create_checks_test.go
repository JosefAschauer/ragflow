package dataset

import (
	"context"
	"errors"
	"slices"
	"testing"

	"gorm.io/gorm"

	"ragflow/internal/common"
	"ragflow/internal/entity"
	"ragflow/internal/forksettings/validate"
	"ragflow/internal/permission"
)

// recordingCreateChecker records the fork create's permission calls on top
// of the database checker, and fails the calls named in fail.
type recordingCreateChecker struct {
	real  datasetCreateChecker
	db    *gorm.DB
	calls *[]string
	fail  map[string]error
}

func (r recordingCreateChecker) record(call string) error {
	if _, inTx := r.db.Statement.ConnPool.(gorm.TxCommitter); inTx {
		call += " in tx"
	}
	*r.calls = append(*r.calls, call)
	return r.fail[call]
}

func (r recordingCreateChecker) CheckTenant(ctx context.Context, tenantID string, requirement permission.TenantRequirement) error {
	if err := r.record("tenant " + tenantID + " " + string(requirement)); err != nil {
		return err
	}
	return r.real.CheckTenant(ctx, tenantID, requirement)
}

func (r recordingCreateChecker) CheckFeature(ctx context.Context, feature permission.Feature, action permission.Action) error {
	if err := r.record("feature " + string(feature) + " " + string(action)); err != nil {
		return err
	}
	return r.real.CheckFeature(ctx, feature, action)
}

func (r recordingCreateChecker) GrantResourceOwner(ctx context.Context, resource permission.ResourceRef) error {
	if err := r.record("grant " + string(resource.Kind)); err != nil {
		return err
	}
	return r.real.GrantResourceOwner(ctx, resource)
}

// useRecordingCreateChecker swaps forkCreateChecker for a recording one and
// returns the recorded calls.
func useRecordingCreateChecker(t *testing.T, fail map[string]error) *[]string {
	t.Helper()
	calls := &[]string{}
	previous := forkCreateChecker
	forkCreateChecker = func(db *gorm.DB) datasetCreateChecker {
		return recordingCreateChecker{real: previous(db), db: db, calls: calls, fail: fail}
	}
	t.Cleanup(func() { forkCreateChecker = previous })
	return calls
}

// assertNoDatasetWritten asserts the fork create wrote no knowledgebase and
// no fork profile.
func assertNoDatasetWritten(t *testing.T, db *gorm.DB) {
	t.Helper()
	var kbs, profiles int64
	db.Model(&entity.Knowledgebase{}).Count(&kbs)
	db.Model(&entity.ForkDatasetProfile{}).Count(&profiles)
	if kbs != 0 || profiles != 0 {
		t.Fatalf("knowledgebases %d, profiles %d; want none written", kbs, profiles)
	}
}

func forkCreate(t *testing.T, svc *DatasetService, userID string) (map[string]interface{}, error) {
	t.Helper()
	useForkValidator(t, &fakeValidator{answers: []*validate.Answer{createAnswer(t, `{"name":"ds-fork"}`, `{}`)}})
	return svc.CreateForkDataset(withDatasetTestContext(t.Context(), userID, "tenant-1"), "tenant-1", nil, []byte(`{"name":"ds-fork"}`))
}

func assertForkRefusal(t *testing.T, err error, code common.ErrorCode, message string) {
	t.Helper()
	var refusal *validate.RouteError
	if !errors.As(err, &refusal) || refusal.Code != code || refusal.Message != message {
		t.Fatalf("CreateForkDataset = %v; want refusal %d %q", err, code, message)
	}
}

// RC-169 C1: the fork create refuses a user who is no member of the tenant,
// as upstream's create does, and writes nothing.
func TestCreateForkDatasetRefusesANonMember(t *testing.T) {
	svc, db := forkCreateService(t)
	_, err := forkCreate(t, svc, "outsider")
	assertForkRefusal(t, err, common.CodeForbidden, "Permission denied")
	assertNoDatasetWritten(t, db)
}

// RC-169 C2: a dataset write the feature check refuses is refused before
// any write.
func TestCreateForkDatasetRefusesWithoutTheDatasetWriteFeature(t *testing.T) {
	svc, db := forkCreateService(t)
	useRecordingCreateChecker(t, map[string]error{"feature dataset write": permission.ErrPermissionDenied})
	_, err := forkCreate(t, svc, "tenant-1")
	assertForkRefusal(t, err, common.CodeForbidden, "Permission denied")
	assertNoDatasetWritten(t, db)
}

// RC-169 C3: upstream create's order: tenant membership, the dataset write
// feature, both before any write, then the owner grant inside the
// transaction that writes the knowledgebase.
func TestCreateForkDatasetChecksInUpstreamsOrder(t *testing.T) {
	svc, _ := forkCreateService(t)
	calls := useRecordingCreateChecker(t, nil)
	if _, err := forkCreate(t, svc, "tenant-1"); err != nil {
		t.Fatalf("CreateForkDataset = %v", err)
	}
	if want := []string{"tenant tenant-1 member", "feature dataset write", "grant dataset in tx"}; !slices.Equal(*calls, want) {
		t.Fatalf("permission calls = %q, want %q", *calls, want)
	}
}

// RC-169 C4: a failed owner grant rolls the knowledgebase and its profile
// back.
func TestCreateForkDatasetWritesNothingWhenTheGrantFails(t *testing.T) {
	svc, db := forkCreateService(t)
	useRecordingCreateChecker(t, map[string]error{"grant dataset in tx": errors.New("injected grant failure")})
	_, err := forkCreate(t, svc, "tenant-1")
	assertForkRefusal(t, err, common.CodeDataError, "Failed to save dataset")
	assertNoDatasetWritten(t, db)
}
