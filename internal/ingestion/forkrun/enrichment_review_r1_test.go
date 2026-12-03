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
	"ragflow/internal/visioncanonical"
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
	// The driver's connection-state sentinels wait on the store; its
	// authentication sentinels are configuration.
	for err, want := range map[error]*classified{
		mysqldriver.ErrInvalidConn: waitingOn(WaitUnavailable, "store"), mysqldriver.ErrMalformPkt: waitingOn(WaitUnavailable, "store"),
		mysqldriver.ErrPktSync: waitingOn(WaitUnavailable, "store"), mysqldriver.ErrPktSyncMul: waitingOn(WaitUnavailable, "store"),
		mysqldriver.ErrBusyBuffer: waitingOn(WaitUnavailable, "store"), mysqldriver.ErrNativePassword: failedWith(EnrichmentFailed, CodeModel),
	} {
		wrapped := modelError(fmt.Errorf("fork profile: embedding model: lookup failed: %w", err))
		if got := classifiedOf(ClassifyEnrichment(ClassifyInput{SetupErr: wrapped, Keys: BaseEnrichmentKeys()})); fmt.Sprint(got) != fmt.Sprint(want) {
			t.Errorf("%v: %+v; want %+v", err, got, want)
		}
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
	if _, v := enrichmentRow(t, db, "row"); fmt.Sprint(v.Rearm) != "&{child:new failed runtime_failure:X:y}" {
		t.Fatalf("rearm %+v", v.Rearm)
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
	if _, v := enrichmentRow(t, db, "row"); v.Rearm != nil || fmt.Sprint(v.Tried) != "[child:old child:new]" {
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

// TestEnrichmentRearmForAGoneBuildIsRedecided pins F3's recovery: a queued
// row re-armed for an identity that never claimed it (that build is gone) is
// re-decided by the live build's sweep once stale: re-armed for the live
// identity and re-sent when it never ran the row, back to the failure it was
// re-armed from when it already did.
func TestEnrichmentRearmForAGoneBuildIsRedecided(t *testing.T) {
	for _, tc := range []struct {
		name     string
		tried    []string
		want     string
		progress float64
		rearm    string
		cause    string
		sent     int
	}{
		{"live identity untried", []string{"child:old"}, EnrichmentRequeued, 0, "&{child:new failed runtime_failure:X:y}", "", 1},
		{"live identity tried", []string{"child:new", "child:old"}, EnrichmentLeft, -1, "<nil>", EnrichmentFailed, 0},
	} {
		t.Run(tc.name, func(t *testing.T) {
			db := sweepDB(t, common.COMPLETED)
			sweepRow(t, db, "row", 0, 0, EnrichmentVerdict{Published: true, Tried: tc.tried,
				Rearm: &EnrichmentRearm{For: "child:gone", Cause: EnrichmentFailed, Code: "runtime_failure:X:y"}})
			if got, _ := sweepOne(t, db, "row", NewEnrichmentSweep(0, "new", nil)); got != EnrichmentLeft {
				t.Fatalf("before the row is stale: %q; want left", got)
			}
			backdate(t, db, "row")
			got, publisher := sweepOne(t, db, "row", NewEnrichmentSweep(0, "new", nil))
			row, v := enrichmentRow(t, db, "row")
			if got != tc.want || row.Progress != tc.progress || fmt.Sprint(v.Rearm) != tc.rearm || v.Cause != tc.cause ||
				len(publisher.messages) != tc.sent {
				t.Fatalf("%q: progress %v, rearm %v, cause %q, %d sent", got, row.Progress, v.Rearm, v.Cause, len(publisher.messages))
			}
			if tc.cause != "" && v.Code != "runtime_failure:X:y" {
				t.Fatalf("code %q; want the failure it was re-armed from", v.Code)
			}
		})
	}
}

// TestEnrichmentUndecidedHeadDropsThePassCache pins F4 with F5: a head the
// pass fails to re-decide joins the skip set and drops the pass's cached head,
// so the next row of the key takes the trial in the same pass.
func TestEnrichmentUndecidedHeadDropsThePassCache(t *testing.T) {
	db := sweepDB(t, common.COMPLETED)
	addDoc(t, db, "doc-2")
	now := time.Unix(10_000, 0)
	atTime(t, &now)
	past := now.Add(-time.Hour).UnixMilli()
	setHold(t, db, entity.ForkResourceHold{Resource: "store", Open: true, FailedSeconds: 1, LastEnd: past, Since: past})
	waitingRow(t, db, "doc-2", "head-under-parse", "store", past, past, 0)
	waitingRow(t, db, "doc-1", "next", "store", past+1, past, 0)
	skip := map[string]bool{}
	pass := NewEnrichmentSweep(0, "", skip)
	if got, _ := sweepOne(t, db, "next", pass); got != EnrichmentStillWaiting {
		t.Fatalf("behind the head: %q", got)
	}
	pass.Decided("head-under-parse", false)
	if got, _ := sweepOne(t, db, "next", pass); got != EnrichmentRequeued || !skip["head-under-parse"] {
		t.Fatalf("after the head was not re-decided: %q, skip %v; want the trial", got, skip)
	}
	pass.Decided("head-under-parse", true)
	if skip["head-under-parse"] {
		t.Fatal("a re-decided row stays skipped")
	}
}

// TestEnrichmentRearmSurvivesAWaitingEnd pins F3's spend rule: a run under the
// re-arm's identity that ends waiting (or is requeued on a settings change) has no outcome, so
// the row stays that identity's; another build's claim is still foreign.
func TestEnrichmentRearmSurvivesAWaitingEnd(t *testing.T) {
	for _, tc := range []struct {
		name string
		end  EnrichmentTerminal
	}{
		{"waiting on the store", EnrichmentTerminal{Progress: -1, Cause: EnrichmentWaiting, Class: WaitUnavailable, Resource: "store",
			Message: "waiting"}},
		{"requeued on a settings change", EnrichmentTerminal{Requeue: true, Message: "queued"}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			db := sweepDB(t, common.COMPLETED)
			rows := EnrichmentRows{DB: db}
			rearm := &EnrichmentRearm{For: "child:new", Cause: EnrichmentFailed, Code: "runtime_failure:X:y"}
			sweepRow(t, db, "row", 0, 0, EnrichmentVerdict{Published: true, Tried: []string{"child:old"}, Rearm: rearm})
			row, v, got, err := rows.Claim(context.Background(), "row", BaseEnrichmentKeys().Declared(), "new")
			if err != nil || got != EnrichmentClaimed {
				t.Fatalf("claim: %q, %v", got, err)
			}
			if _, err := rows.Finish(context.Background(), row, v, tc.end); err != nil {
				t.Fatal(err)
			}
			if _, v := enrichmentRow(t, db, "row"); fmt.Sprint(v.Rearm) != fmt.Sprint(rearm) {
				t.Fatalf("rearm %+v after the %s end; want it kept", v.Rearm, tc.name)
			}
			if err := db.Model(&entity.Task{}).Where("id = ?", "row").Update("progress", 0).Error; err != nil {
				t.Fatal(err)
			}
			if _, err := rows.PublishUnpublished(context.Background(), &recordingPublisher{}, "row"); err != nil {
				t.Fatal(err)
			}
			if _, _, got, err := rows.Claim(context.Background(), "row", BaseEnrichmentKeys().Declared(), "old"); err != nil || got != EnrichmentForeign {
				t.Fatalf("the other build's claim: %q, %v; want foreign", got, err)
			}
		})
	}
}

// TestPrepareEnrichAppliesTheSlotCheck pins the enrichment lane's share of
// P-PARSERS T2 U10 (pin EP4): in cloud mode a lane model whose base the
// sidecar's endpoint rule refuses, whose base fails the readers' identifier
// bound, or whose profile or runtime name is over 512 characters fails setup
// with CodeModel, before any call; every case the readers admit passes the
// model step.
func TestPrepareEnrichAppliesTheSlotCheck(t *testing.T) {
	store := &fakeStore{profile: &entity.ForkDatasetProfile{KbID: "trial-kb", Profile: entity.ForkProfileV1}, docConfig: &entity.ForkDocumentConfig{}}
	lane := EnrichmentVerdict{Generation: "log-1", ExpectedVersion: "7.vlm1.0123456789", VLMModel: "62812a38b00c11f1b27127838a5dd4f4"}
	for name, c := range endpointCases {
		t.Run(name, func(t *testing.T) {
			r, models := enrichRunner(t, &enrichSidecar{call: doneCall("7.vlm1.0123456789")}, store)
			r.ChatMode, r.ChatKeyFile = visioncanonical.ChatModeCloud, keyFile(t, "k\n", true)
			config := visioncanonical.ChatModelConfig{Ref: lane.VLMModel, LLMFactory: "OpenRouter", LLMName: "vlm-model",
				ModelType: visioncanonical.VLMModelType, APIBase: c.base, MaxTokens: 8192}
			slotNames(&config, c.profile, c.runtime)
			models.vlm = &config
			_, err := r.PrepareEnrich(context.Background(), enrichInput(lane))
			refused := err != nil && fmt.Sprint(classifiedOf(ClassifyEnrichment(ClassifyInput{SetupErr: err, Keys: BaseEnrichmentKeys()}))) ==
				fmt.Sprint(failedWith(EnrichmentFailed, CodeModel))
			if refused != !(c.endpoint && c.slot) {
				t.Fatalf("err = %v; want a CodeModel setup failure %v", err, !(c.endpoint && c.slot))
			}
		})
	}
}
