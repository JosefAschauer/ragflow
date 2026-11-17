package forkrun

import (
	"context"
	"errors"
	"fmt"
	"testing"
	"time"

	mysqldriver "github.com/go-sql-driver/mysql"
	"gorm.io/gorm"

	"ragflow/internal/common"
	"ragflow/internal/entity"
)

// TestPrepareEnrichTypesModelFailures pins code review r1 F2: a failed store
// read while the models are resolved (the embedding, vision and chat configs,
// the lane's image2text model) waits on the store; a model the rows refuse or
// that does not exist fails with CodeModel.
func TestPrepareEnrichTypesModelFailures(t *testing.T) {
	store := &fakeStore{profile: &entity.ForkDatasetProfile{KbID: "trial-kb", Profile: entity.ForkProfileV1}, docConfig: &entity.ForkDocumentConfig{}}
	dropped := fmt.Errorf("embedding model m: %w", &mysqldriver.MySQLError{Number: 2013, Message: "lost connection"})
	lane := EnrichmentVerdict{Generation: "log-1", ExpectedVersion: "7.vlm1.0123456789", VLMModel: "62812a38b00c11f1b27127838a5dd4f4"}
	cases := []struct {
		name string
		set  func(*fakeModels)
		v    EnrichmentVerdict
		want *classified
	}{
		{"embedding read dropped", func(m *fakeModels) { m.embeddingErr = dropped }, EnrichmentVerdict{Generation: "log-1", ExpectedVersion: "7"},
			waitingOn(WaitUnavailable, "store")},
		{"embedding lock wait", func(m *fakeModels) { m.embeddingErr = &mysqldriver.MySQLError{Number: 1205} },
			EnrichmentVerdict{Generation: "log-1", ExpectedVersion: "7"}, waitingOn(WaitUnavailable, "store")},
		{"embedding row missing", func(m *fakeModels) { m.embeddingErr = fmt.Errorf("embedding model m: %w", gorm.ErrRecordNotFound) },
			EnrichmentVerdict{Generation: "log-1", ExpectedVersion: "7"}, failedWith(EnrichmentFailed, CodeModel)},
		{"lane model provider read dropped", func(m *fakeModels) {
			m.vlmErr = fmt.Errorf("image2text model x: provider p: %w", storeReadError{errors.New("bad connection")})
		}, lane, waitingOn(WaitUnavailable, "store")},
		{"lane model has no base URL", func(m *fakeModels) { m.vlmErr = errors.New("image2text model x has no base URL") }, lane,
			failedWith(EnrichmentFailed, CodeModel)},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			r, models := enrichRunner(t, &enrichSidecar{call: doneCall("7")}, store)
			tc.set(models)
			_, err := r.PrepareEnrich(context.Background(), enrichInput(tc.v))
			if err == nil {
				t.Fatal("prepare succeeded")
			}
			got := classifiedOf(ClassifyEnrichment(ClassifyInput{SetupErr: err, Keys: BaseEnrichmentKeys()}))
			if fmt.Sprint(got) != fmt.Sprint(tc.want) {
				t.Fatalf("terminal %+v; want %+v", got, tc.want)
			}
		})
	}
	// The gateway's loopback listener failing is this process's: interrupted, no hold.
	if got := classifiedOf(ClassifyEnrichment(ClassifyInput{SetupErr: &LocalError{Err: errors.New("too many open files")}})); fmt.Sprint(got) !=
		fmt.Sprint(waitingOn(WaitInterrupted, "")) {
		t.Fatalf("local failure %+v", got)
	}
}

// TestEnrichmentRunnerFailureRearmsUnderTheNextRunner pins F2's recovery: a
// row failed because no runner could be built re-runs once under the first
// runner that is built, never again under it.
func TestEnrichmentRunnerFailureRearmsUnderTheNextRunner(t *testing.T) {
	for _, tc := range []struct {
		tried  []string
		rearms bool
	}{{[]string{CodeIdentity(CodeRunner, "")}, true}, {[]string{CodeIdentity(CodeRunner, testChildIdentity)}, false}} {
		db := sweepDB(t, common.COMPLETED)
		sweepRow(t, db, "row", -1, 0, EnrichmentVerdict{Published: true, Cause: EnrichmentFailed, Code: CodeRunner, Tried: tc.tried})
		got, _ := sweepOne(t, db, "row", NewEnrichmentSweep(0, testChildIdentity, nil))
		if (got == EnrichmentRequeued) != tc.rearms {
			t.Fatalf("tried %v: %q; want re-armed %v", tc.tried, got, tc.rearms)
		}
	}
}

// TestEnrichmentRearmIsForItsIdentity pins code review r1 F3: a code re-arm
// names the identity it is for; a process under another identity leaves the
// row (foreign, untouched), the identity's own process claims it, and the run
// spends the re-arm.
func TestEnrichmentRearmIsForItsIdentity(t *testing.T) {
	db := sweepDB(t, common.COMPLETED)
	rows := EnrichmentRows{DB: db}
	sweepRow(t, db, "row", -1, 0, EnrichmentVerdict{Published: true, Cause: EnrichmentFailed, Code: "runtime_failure:X:y",
		Tried: []string{"child:old"}})
	if got, _ := sweepOne(t, db, "row", NewEnrichmentSweep(0, "new", nil)); got != EnrichmentRequeued {
		t.Fatalf("re-arm %q", got)
	}
	if _, v := enrichmentRow(t, db, "row"); v.RearmFor != "child:new" {
		t.Fatalf("rearm_for %q", v.RearmFor)
	}
	if _, err := rows.PublishUnpublished(context.Background(), &recordingPublisher{}, "row"); err != nil {
		t.Fatal(err)
	}
	if _, _, got, err := rows.Claim(context.Background(), "row", BaseEnrichmentKeys().Declared(), "old"); err != nil || got != EnrichmentForeign {
		t.Fatalf("claim under the old identity: %q, %v; want foreign", got, err)
	}
	if row, v := enrichmentRow(t, db, "row"); row.Progress != 0 || v.Executions != 0 {
		t.Fatalf("foreign claim touched the row: %v %+v", row.Progress, v)
	}
	row, v, got, err := rows.Claim(context.Background(), "row", BaseEnrichmentKeys().Declared(), "new")
	if err != nil || got != EnrichmentClaimed {
		t.Fatalf("claim under its identity: %q, %v", got, err)
	}
	if _, err := rows.Finish(context.Background(), row, v, EnrichmentTerminal{Progress: -1, Cause: EnrichmentFailed, Code: "runtime_failure:X:y",
		Identity: "child:new", Message: "failed"}); err != nil {
		t.Fatal(err)
	}
	if _, v := enrichmentRow(t, db, "row"); v.RearmFor != "" || fmt.Sprint(v.Tried) != "[child:old child:new]" {
		t.Fatalf("after the run %+v; want the re-arm spent", v)
	}
	if got, _ := sweepOne(t, db, "row", NewEnrichmentSweep(0, "old", nil)); got != EnrichmentLeft {
		t.Fatalf("the old build's sweep: %q; want left (child:old tried)", got)
	}
}

// TestEnrichmentTrialHeadSkipsAnUnreleasableRow pins code review r1 F4: a head
// the previous pass could not re-decide (its document's lease held by a
// parse) is skipped, so the next row of the key's queue takes the trial.
func TestEnrichmentTrialHeadSkipsAnUnreleasableRow(t *testing.T) {
	db := sweepDB(t, common.COMPLETED)
	addDoc(t, db, "doc-2")
	now := time.Unix(10_000, 0)
	atTime(t, &now)
	past := now.Add(-time.Hour).UnixMilli()
	setHold(t, db, entity.ForkResourceHold{Resource: "store", Open: true, FailedSeconds: 1, LastEnd: past, Since: past})
	waitingRow(t, db, "doc-2", "head-under-parse", "store", past, past, 0)
	waitingRow(t, db, "doc-1", "next", "store", past+1, past, 0)
	if got, _ := sweepOne(t, db, "next", NewEnrichmentSweep(0, "", nil)); got != EnrichmentStillWaiting {
		t.Fatalf("without the skip: %q; want waiting behind the head", got)
	}
	if got, _ := sweepOne(t, db, "next", NewEnrichmentSweep(0, "", map[string]bool{"head-under-parse": true})); got != EnrichmentRequeued {
		t.Fatalf("with the head skipped: %q; want the trial", got)
	}
}

// TestEnrichmentTrialHeadOncePerKeyPerPass pins code review r1 F5: one pass
// scans the waiting rows once per key, however many rows it re-decides.
func TestEnrichmentTrialHeadOncePerKeyPerPass(t *testing.T) {
	db := sweepDB(t, common.COMPLETED)
	now := time.Unix(10_000, 0)
	atTime(t, &now)
	past := now.Add(-time.Hour).UnixMilli()
	setHold(t, db, entity.ForkResourceHold{Resource: "store", Open: true, FailedSeconds: 1, LastEnd: past, Since: past, TrialRow: ""})
	waitingRow(t, db, "doc-1", "head", "store", past, past, 0)
	for i := 0; i < 3; i++ {
		waitingRow(t, db, "doc-1", fmt.Sprintf("behind-%d", i), "store", past+int64(i+1), past, 0)
	}
	pass := NewEnrichmentSweep(0, "", nil)
	before := trialHeadScans.Load()
	for i := 0; i < 3; i++ {
		if got, _ := sweepOne(t, db, fmt.Sprintf("behind-%d", i), pass); got != EnrichmentStillWaiting {
			t.Fatalf("behind-%d: %q", i, got)
		}
	}
	if scans := trialHeadScans.Load() - before; scans != 1 {
		t.Fatalf("%d scans; want 1 per key per pass", scans)
	}
}
