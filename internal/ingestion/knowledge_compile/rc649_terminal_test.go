package knowledge_compile

import (
	"context"
	"errors"
	"fmt"
	"slices"
	"strings"
	"testing"
	"time"
	"unicode/utf8"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"

	"ragflow/internal/entity"
	kccommon "ragflow/internal/ingestion/component/knowledge_compiler/common"
	"ragflow/internal/service/nav"
)

// U3a (RC-649 a2/a3, rc649_fix_design_20261211.md §2.3 items 1-5, 7): a
// dataset's consecutive claims without a successful Ack are counted at claim;
// the claim after the maxClaimAttempts-th moves the row to failed, which only a
// doc_deleted/doc_enabled/doc_disabled publish or the retry endpoint leaves.
// T24 is the both-implementation loop of every pin below that runs through
// orderImpls (T1, T2, T5-T14, T25).

// claimWithError claims the dataset, records errMsg on that claim when it is
// not empty, and expires the lease, as a worker whose batch failed would leave
// it.
func (o orderImpl) claimWithError(t *testing.T, errMsg string) ClaimResult {
	t.Helper()
	cr := o.claim(t)
	if errMsg != "" {
		if err := o.sched.SetError(t.Context(), orderKB, cr.Token, errMsg); err != nil {
			t.Fatalf("fixture: SetError: %v", err)
		}
	}
	o.expire(t)
	return cr
}

// failDataset publishes (d1, doc_deleted) and drives the dataset to failed:
// maxClaimAttempts claims, each failing with e<i>, then the terminal claim.
func (o orderImpl) failDataset(t *testing.T) {
	t.Helper()
	o.publish(t, "d1", EventTypeDeleted)
	for i := 1; i <= maxClaimAttempts; i++ {
		o.claimWithError(t, fmt.Sprintf("e%d", i))
	}
	if cr, ok, err := o.sched.Claim(t.Context(), orderKB); err != nil || ok {
		t.Fatalf("fixture: terminal Claim = %+v ok %v err %v, want not acquired", cr, ok, err)
	}
	if st := o.lease(t).state; st != DatasetStateFailed {
		t.Fatalf("fixture: state %q after the attempt cap, want failed", st)
	}
}

func (o orderImpl) wantAttempts(t *testing.T, when string, want int) {
	t.Helper()
	if got, _ := o.status(t); got != want {
		t.Errorf("%s: claim_attempts = %d, want %d", when, got, want)
	}
}

func (o orderImpl) retry(t *testing.T) bool {
	t.Helper()
	rearmed, err := o.sched.(failedRetrier).RetryFailed(t.Context(), orderKB)
	if err != nil {
		t.Fatalf("RetryFailed: %v", err)
	}
	return rearmed
}

// T1: the counter counts claims and a successful Ack resets it.
func TestRC649T1ClaimCountsAndAckResets(t *testing.T) {
	for _, o := range orderImpls(t) {
		t.Run(o.name, func(t *testing.T) {
			o.publish(t, "d1", EventTypeCompleted)
			o.claimWithError(t, "")
			o.wantAttempts(t, "after the first claim", 1)
			cr := o.claim(t)
			o.wantAttempts(t, "after the second claim", 2)
			if _, err := o.sched.Ack(t.Context(), orderKB, cr.Token, cr.Entries); err != nil {
				t.Fatalf("Ack: %v", err)
			}
			o.wantAttempts(t, "after the Ack", 0)
		})
	}
}

// T2: an Ack with a stale token resets nothing.
func TestRC649T2StaleAckKeepsTheCount(t *testing.T) {
	for _, o := range orderImpls(t) {
		t.Run(o.name, func(t *testing.T) {
			o.publish(t, "d1", EventTypeCompleted)
			stale := o.claimWithError(t, "")
			o.claim(t)
			if _, err := o.sched.Ack(t.Context(), orderKB, stale.Token, stale.Entries); !errors.Is(err, ErrClaimTokenMismatch) {
				t.Fatalf("stale Ack err = %v, want ErrClaimTokenMismatch", err)
			}
			o.wantAttempts(t, "after the stale Ack", 2)
		})
	}
}

// T3: every whole-row save of the scheduling row writes back the count it read
// under the lock: UpdateProgress, CancelInflight, BeginRestoreLease and
// EndRestoreLease leave attempts 2 alone. publishEntry is T13's; claimRow and
// Ack change the count on purpose (T1).
func TestRC649T3WholeRowSavesKeepTheCount(t *testing.T) {
	db := openLeaseTestDB(t)
	s := newScheduler(db, nil, "worker", time.Minute)
	expire := func() {
		t.Helper()
		if err := db.Model(&entity.KnowledgeCompileDataset{}).Where("dataset_id = ?", orderKB).
			Update("claim_expires_at", time.Now().Add(-time.Minute)).Error; err != nil {
			t.Fatal(err)
		}
	}
	want := func(when string) {
		t.Helper()
		row, err := s.loadRow(t.Context(), orderKB)
		if err != nil || row == nil || row.ClaimAttempts != 2 {
			t.Errorf("%s: row %+v err %v, want claim_attempts 2", when, row, err)
		}
	}
	if err := s.Publish(t.Context(), "tenant", orderKB, "d1", string(EventTypeCompleted), []string{"wiki"}, nil); err != nil {
		t.Fatal(err)
	}
	if _, ok, err := s.Claim(t.Context(), orderKB); err != nil || !ok {
		t.Fatalf("fixture: Claim ok %v err %v", ok, err)
	}
	expire()
	cr, ok, err := s.Claim(t.Context(), orderKB)
	if err != nil || !ok {
		t.Fatalf("fixture: Claim ok %v err %v", ok, err)
	}
	want("fixture")
	if err := s.UpdateProgress(t.Context(), orderKB, cr.Token, 0.5, "merging", "half"); err != nil {
		t.Fatal(err)
	}
	want("after UpdateProgress")
	if err := s.CancelInflight(t.Context(), orderKB, cr.Token); err != nil {
		t.Fatal(err)
	}
	want("after CancelInflight")
	token, err := BeginRestoreLease(t.Context(), orderKB, time.Minute)
	if err != nil {
		t.Fatal(err)
	}
	want("after BeginRestoreLease")
	if err := EndRestoreLease(t.Context(), orderKB, token); err != nil {
		t.Fatal(err)
	}
	want("after EndRestoreLease")
}

// T5: the claim after maxClaimAttempts failed claims goes terminal.
func TestRC649T5CapGoesTerminal(t *testing.T) {
	for _, o := range orderImpls(t) {
		t.Run(o.name, func(t *testing.T) {
			o.publish(t, "d1", EventTypeDeleted)
			o.publish(t, "d2", EventTypeCompleted)
			for i := 1; i <= maxClaimAttempts; i++ {
				o.claimWithError(t, fmt.Sprintf("e%d", i))
			}
			cr, ok, err := o.sched.Claim(t.Context(), orderKB)
			if err != nil || ok {
				t.Fatalf("Claim at the cap = %+v ok %v err %v, want not acquired", cr, ok, err)
			}
			lease := o.lease(t)
			if lease.state != DatasetStateFailed || lease.owner != "" || lease.token != "" || lease.expires != nil {
				t.Errorf("after the cap: %+v, want failed with no claim", lease)
			}
			attempts, msg := o.status(t)
			if attempts != maxClaimAttempts || !strings.Contains(msg, fmt.Sprint(maxClaimAttempts)) || !strings.Contains(msg, fmt.Sprintf("e%d", maxClaimAttempts)) {
				t.Errorf("attempts %d, error_msg %q; want %d and a message naming %d and e%d", attempts, msg, maxClaimAttempts, maxClaimAttempts, maxClaimAttempts)
			}
			backlog, inflight := o.queues(t)
			if want := []string{del1, "d2/doc_completed"}; !slices.Equal(backlog, want) || len(inflight) != 0 {
				t.Errorf("backlog %v, inflight %v; want %v and empty", backlog, inflight, want)
			}
		})
	}
}

// T6: the terminal message is written even when no batch recorded an error.
func TestRC649T6TerminalWithoutRecordedError(t *testing.T) {
	for _, o := range orderImpls(t) {
		t.Run(o.name, func(t *testing.T) {
			o.publish(t, "d1", EventTypeDeleted)
			for i := 1; i <= maxClaimAttempts; i++ {
				o.claimWithError(t, "")
			}
			if _, ok, err := o.sched.Claim(t.Context(), orderKB); err != nil || ok {
				t.Fatalf("Claim at the cap ok %v err %v, want not acquired", ok, err)
			}
			_, msg := o.status(t)
			if st := o.lease(t).state; st != DatasetStateFailed || !strings.Contains(msg, fmt.Sprint(maxClaimAttempts)) {
				t.Errorf("state %q, error_msg %q; want failed and a message naming %d", st, msg, maxClaimAttempts)
			}
		})
	}
}

// T7: a claim keeps the previous attempt's error (base cleared it).
func TestRC649T7ClaimKeepsTheError(t *testing.T) {
	for _, o := range orderImpls(t) {
		t.Run(o.name, func(t *testing.T) {
			o.publish(t, "d1", EventTypeCompleted)
			o.claimWithError(t, "e1")
			o.claim(t)
			if _, msg := o.status(t); msg != "e1" {
				t.Errorf("error_msg after the next claim = %q, want e1", msg)
			}
		})
	}
}

// T8: a successful Ack clears the error.
func TestRC649T8AckClearsTheError(t *testing.T) {
	for _, o := range orderImpls(t) {
		t.Run(o.name, func(t *testing.T) {
			o.publish(t, "d1", EventTypeCompleted)
			o.claimWithError(t, "e1")
			cr := o.claim(t)
			if _, err := o.sched.Ack(t.Context(), orderKB, cr.Token, cr.Entries); err != nil {
				t.Fatalf("Ack: %v", err)
			}
			if attempts, msg := o.status(t); attempts != 0 || msg != "" {
				t.Errorf("after the Ack attempts %d, error_msg %q; want 0 and empty", attempts, msg)
			}
		})
	}
}

// T9: Claim(id) on a failed dataset (the notify path) changes nothing.
func TestRC649T9ClaimRefusesAFailedDataset(t *testing.T) {
	for _, o := range orderImpls(t) {
		t.Run(o.name, func(t *testing.T) {
			o.failDataset(t)
			_, before := o.status(t)
			if cr, ok, err := o.sched.Claim(t.Context(), orderKB); err != nil || ok {
				t.Fatalf("Claim = %+v ok %v err %v, want not acquired", cr, ok, err)
			}
			attempts, msg := o.status(t)
			if st := o.lease(t).state; st != DatasetStateFailed || attempts != maxClaimAttempts || msg != before {
				t.Errorf("state %q, attempts %d, error_msg %q; want failed, %d, %q", st, attempts, msg, maxClaimAttempts, before)
			}
			// The guard is the state, not the count: a failed row whose count is
			// below the cap is refused too (the cap alone would claim it).
			switch s := o.sched.(type) {
			case *mysqlScheduler:
				if err := s.db.Model(&entity.KnowledgeCompileDataset{}).Where("dataset_id = ?", orderKB).
					Update("claim_attempts", 0).Error; err != nil {
					t.Fatal(err)
				}
			case *FakeScheduler:
				s.mu.Lock()
				s.rows[orderKB].attempts = 0
				s.mu.Unlock()
			}
			if cr, ok, err := o.sched.Claim(t.Context(), orderKB); err != nil || ok {
				t.Errorf("Claim of a failed row below the cap = %+v ok %v err %v, want not acquired", cr, ok, err)
			}
			if st := o.lease(t).state; st != DatasetStateFailed {
				t.Errorf("state after a refused claim below the cap = %q, want failed", st)
			}
		})
	}
}

// T10 (the sqlite and fake half of T24; the MySQL pin is in
// rc649_terminal_mysql_integration_test.go): a failed dataset that sorts first
// does not hide a ready one from TryClaim.
func TestRC649T10TryClaimSkipsAFailedDataset(t *testing.T) {
	for _, o := range orderImpls(t) {
		t.Run(o.name, func(t *testing.T) {
			o.failDataset(t)
			if o.sql {
				s := o.sched.(*mysqlScheduler)
				if err := s.db.Model(&entity.KnowledgeCompileDataset{}).Where("dataset_id = ?", orderKB).
					Updates(map[string]any{"priority": 10, "updated_at": time.Now().Add(-time.Hour)}).Error; err != nil {
					t.Fatal(err)
				}
			}
			if o.sql {
				seedKnowledgebases(t, o.sched.(*mysqlScheduler).db, "kb-b")
			}
			if err := o.sched.Publish(t.Context(), "tenant", "kb-b", "b1", string(EventTypeCompleted), []string{"wiki"}, nil); err != nil {
				t.Fatal(err)
			}
			cr, ok, err := o.sched.TryClaim(t.Context())
			if err != nil || !ok || cr.DatasetID != "kb-b" {
				t.Errorf("TryClaim = %+v ok %v err %v, want kb-b's batch", cr, ok, err)
			}
		})
	}
}

// T11: each user-action event re-arms a failed dataset; its claim takes the old
// entries first.
func TestRC649T11UserEventRearms(t *testing.T) {
	for _, event := range []EventType{EventTypeDeleted, EventTypeEnabled, EventTypeDisabled} {
		for _, o := range orderImpls(t) {
			t.Run(string(event)+"/"+o.name, func(t *testing.T) {
				o.failDataset(t)
				o.publish(t, "d2", event)
				if st := o.lease(t).state; st != DatasetStatePending {
					t.Errorf("state after %s = %q, want pending", event, st)
				}
				o.wantAttempts(t, "after the re-arm", 0)
				cr, ok, err := o.sched.Claim(t.Context(), orderKB)
				if want := []string{del1, "d2/" + string(event)}; err != nil || !ok || !slices.Equal(pairs(cr.Entries), want) {
					t.Fatalf("Claim = %v ok %v err %v, want %v", pairs(cr.Entries), ok, err, want)
				}
				if st := o.lease(t).state; st != DatasetStateRunning {
					t.Errorf("state after the claim = %q, want running", st)
				}
				o.wantAttempts(t, "after the claim", 1)
			})
		}
	}
}

// T12: doc_completed appends to a failed dataset without re-arming it.
func TestRC649T12CompletedDoesNotRearm(t *testing.T) {
	for _, o := range orderImpls(t) {
		t.Run(o.name, func(t *testing.T) {
			o.failDataset(t)
			o.publish(t, "d2", EventTypeCompleted)
			if st := o.lease(t).state; st != DatasetStateFailed {
				t.Errorf("state = %q, want failed", st)
			}
			o.wantAttempts(t, "after doc_completed", maxClaimAttempts)
			if backlog, _ := o.queues(t); !slices.Equal(backlog, []string{del1, "d2/doc_completed"}) {
				t.Errorf("backlog %v, want the entry appended after the failed head", backlog)
			}
			if _, ok, err := o.sched.Claim(t.Context(), orderKB); err != nil || ok {
				t.Errorf("Claim ok %v err %v, want not acquired", ok, err)
			}
		})
	}
}

// T13: a re-arming event on a dataset that is not failed does not end a streak.
func TestRC649T13NoResetMidStreak(t *testing.T) {
	for _, state := range []string{DatasetStateRunning, DatasetStatePending} {
		for _, o := range orderImpls(t) {
			t.Run(state+"/"+o.name, func(t *testing.T) {
				o.publish(t, "d1", EventTypeCompleted)
				for i := 0; i < 2; i++ {
					cr := o.claim(t)
					if state == DatasetStatePending {
						if err := o.sched.CancelInflight(t.Context(), orderKB, cr.Token); err != nil {
							t.Fatal(err)
						}
					} else {
						o.expire(t)
					}
				}
				if st := o.lease(t).state; st != state {
					t.Fatalf("fixture: state %q, want %q", st, state)
				}
				o.publish(t, "d2", EventTypeDeleted)
				o.wantAttempts(t, "after doc_deleted", 2)
			})
		}
	}
}

// T14: the retry endpoint's scheduler half re-arms a failed dataset and keeps
// its backlog; on any other state it changes nothing.
func TestRC649T14RetryRearms(t *testing.T) {
	for _, o := range orderImpls(t) {
		t.Run(o.name, func(t *testing.T) {
			o.failDataset(t)
			o.publish(t, "d2", EventTypeCompleted)
			if !o.retry(t) {
				t.Fatal("RetryFailed on a failed dataset reported no re-arm")
			}
			attempts, msg := o.status(t)
			if st := o.lease(t).state; st != DatasetStatePending || attempts != 0 || msg == "" {
				t.Errorf("after the retry state %q, attempts %d, error_msg %q; want pending, 0, the kept error", st, attempts, msg)
			}
			cr, ok, err := o.sched.Claim(t.Context(), orderKB)
			if want := []string{del1, "d2/doc_completed"}; err != nil || !ok || !slices.Equal(pairs(cr.Entries), want) {
				t.Fatalf("Claim after the retry = %v ok %v err %v, want %v", pairs(cr.Entries), ok, err, want)
			}
			if o.retry(t) {
				t.Error("RetryFailed on a running dataset reported a re-arm")
			}
			if st := o.lease(t).state; st != DatasetStateRunning {
				t.Errorf("state after a retry of a running dataset = %q, want running", st)
			}
			o.wantAttempts(t, "after a retry of a running dataset", 1)
		})
	}
}

// T20: cancel and restore keep a failed dataset failed with its count.
func TestRC649T20CancelAndRestoreKeepFailed(t *testing.T) {
	for _, step := range []string{"BeginRestoreLease+CancelInflight", "BeginRestoreLease+EndRestoreLease"} {
		t.Run(step, func(t *testing.T) {
			s := newScheduler(openLeaseTestDB(t), nil, "worker", time.Minute)
			o := sqlOrderImplOn(s)
			o.failDataset(t)
			token, err := BeginRestoreLease(t.Context(), orderKB, time.Minute)
			if err != nil {
				t.Fatal(err)
			}
			if st := o.lease(t).state; st != DatasetStateFailed {
				t.Errorf("state after BeginRestoreLease = %q, want failed", st)
			}
			if step == "BeginRestoreLease+CancelInflight" {
				err = s.CancelInflight(t.Context(), orderKB, "")
			} else {
				err = EndRestoreLease(t.Context(), orderKB, token)
			}
			if err != nil {
				t.Fatal(err)
			}
			lease := o.lease(t)
			if lease.state != DatasetStateFailed || lease.token != "" {
				t.Errorf("after %s: %+v, want failed and released", step, lease)
			}
			o.wantAttempts(t, "after "+step, maxClaimAttempts)
		})
	}
}

// T25: the budget is the dataset's: a batch that grew by a newer event still
// spends the attempts its unacked prefix already used.
func TestRC649T25OneBudgetAcrossBatches(t *testing.T) {
	for _, o := range orderImpls(t) {
		t.Run(o.name, func(t *testing.T) {
			o.publish(t, "d1", EventTypeDeleted)
			for i := 1; i < maxClaimAttempts; i++ {
				o.claimWithError(t, "")
			}
			o.publish(t, "d2", EventTypeCompleted)
			cr := o.claim(t)
			if want := []string{del1, "d2/doc_completed"}; !slices.Equal(pairs(cr.Entries), want) {
				t.Fatalf("attempt %d batch = %v, want %v", maxClaimAttempts, pairs(cr.Entries), want)
			}
			o.expire(t)
			if _, ok, err := o.sched.Claim(t.Context(), orderKB); err != nil || ok {
				t.Fatalf("Claim after %d attempts ok %v err %v, want not acquired", maxClaimAttempts, ok, err)
			}
			if st := o.lease(t).state; st != DatasetStateFailed {
				t.Errorf("state %q, want failed", st)
			}
			if backlog, _ := o.queues(t); !slices.Equal(backlog, []string{del1, "d2/doc_completed"}) {
				t.Errorf("backlog %v, want both entries in order", backlog)
			}
		})
	}
}

// O13b (§2.2, built with U3): an Ack of a strict subset of the claimed batch
// fails with ErrAckIncomplete from the real Ack; processClaim writes no
// COMPLETED dataset log, the attempt count is not reset, and error_msg (set to
// "e-prev" before) becomes the "ack failed" record of that exit rather than
// being cleared. The full-batch run is the control: the same harness does see
// the COMPLETED log and the reset.
func TestRC649O13bIncompleteAckResetsNothing(t *testing.T) {
	for _, tc := range []struct {
		name   string
		subset bool
	}{{"strict subset", true}, {"control: whole batch", false}} {
		t.Run(tc.name, func(t *testing.T) {
			previousNav := nav.GetNavService()
			nav.SetNavService(&recordingNavService{})
			t.Cleanup(func() { nav.SetNavService(previousNav) })
			db, err := gorm.Open(sqlite.Open("file:"+strings.ReplaceAll(t.Name(), "/", "_")+"?mode=memory&cache=shared"), &gorm.Config{})
			if err != nil {
				t.Fatal(err)
			}
			if err := db.AutoMigrate(&entity.PipelineOperationLog{}, &entity.IngestionTaskLog{}, &entity.Document{}); err != nil {
				t.Fatal(err)
			}
			// The consumer reads the status of a status event's document: both
			// documents are disabled, the retraction path this test exercises.
			for _, doc := range []string{"d1", "d2"} {
				status := "0"
				if err := db.Create(&entity.Document{ID: doc, KbID: orderKB, UserID: "u", ParserID: "naive",
					ParserConfig: entity.JSONMap{}, CreatedBy: "u", Suffix: ".txt", Status: &status}).Error; err != nil {
					t.Fatal(err)
				}
			}
			f := NewFakeScheduler()
			consumer := NewConsumer(f,
				WithStorage(&fakeEngine{engineType: "infinity"}, db),
				WithReader(&fakeReader{}),
				WithWriter(&fakeWriter{}),
				withWikiContributionStore(&memoryWikiContributionStore{items: map[string]wikiDocumentContribution{}}),
			)
			for _, doc := range []string{"d1", "d2"} {
				if err := f.Publish(t.Context(), "tenant", orderKB, doc, string(EventTypeDisabled), []string{"wiki"}, []string{kccommon.TaskTypeWiki}); err != nil {
					t.Fatal(err)
				}
			}
			cr, ok, err := f.Claim(t.Context(), orderKB)
			if err != nil || !ok || len(cr.Entries) != 2 {
				t.Fatalf("fixture: Claim = %+v ok %v err %v", cr, ok, err)
			}
			if err := f.SetError(t.Context(), orderKB, cr.Token, "e-prev"); err != nil {
				t.Fatal(err)
			}
			if tc.subset {
				cr.Entries = cr.Entries[:1]
				if _, err := f.Ack(context.WithoutCancel(t.Context()), orderKB, cr.Token, cr.Entries); !errors.Is(err, ErrAckIncomplete) {
					t.Fatalf("fixture: Ack of the subset err = %v, want ErrAckIncomplete", err)
				}
			}
			consumer.processClaim(t.Context(), cr)

			var logs []entity.PipelineOperationLog
			if err := db.Find(&logs).Error; err != nil {
				t.Fatal(err)
			}
			done := 0
			for _, log := range logs {
				if log.OperationStatus == "DONE" {
					done++
				}
			}
			f.mu.Lock()
			attempts, msg := f.rows[orderKB].attempts, f.rows[orderKB].errorMsg
			f.mu.Unlock()
			if tc.subset {
				if len(logs) == 0 || done != 0 || attempts != 1 || !strings.HasPrefix(msg, "ack failed: "+ErrAckIncomplete.Error()) {
					t.Errorf("logs %d (DONE %d), attempts %d, error_msg %q; want logs without DONE, 1, an ack failed message", len(logs), done, attempts, msg)
				}
			} else if len(logs) == 0 || done != len(logs) || attempts != 0 || msg != "" {
				t.Errorf("control: logs %d (DONE %d), attempts %d, error_msg %q; want every log DONE, 0, empty", len(logs), done, attempts, msg)
			}
		})
	}
}

// F1 (U3 review r1): the terminal message is cut on a rune boundary, so strict
// MySQL never rejects the terminal save for invalid UTF-8.
func TestRC649F1TerminalMessageCutsOnRuneBoundary(t *testing.T) {
	prefix := fmt.Sprintf("failed after %d attempts: ", maxClaimAttempts)
	lastErr := strings.Repeat("é", 3000) + strings.Repeat("x", 4000)
	if len(prefix+lastErr) <= 4000 || (prefix + lastErr)[3999]&0xC0 != 0xC0 {
		t.Fatal("fixture: byte 4000 of the message must start a two-byte rune")
	}
	msg := terminalClaimMessage(lastErr)
	if !utf8.ValidString(msg) || utf8.RuneCountInString(msg) != 4000 || !strings.HasPrefix(prefix+lastErr, msg) {
		t.Fatalf("terminal message: valid UTF-8 %v, %d runes, prefix of the input %v; want valid, exactly 4000, a prefix",
			utf8.ValidString(msg), utf8.RuneCountInString(msg), strings.HasPrefix(prefix+lastErr, msg))
	}
}

// F1 (U3 review r1): SetError cuts error_msg on a rune boundary.
func TestRC649F1SetErrorCutsOnRuneBoundary(t *testing.T) {
	s := newScheduler(openLeaseTestDB(t), nil, "worker", time.Minute)
	if err := s.Publish(t.Context(), "tenant", orderKB, "d1", string(EventTypeCompleted), []string{"wiki"}, nil); err != nil {
		t.Fatal(err)
	}
	cr, ok, err := s.Claim(t.Context(), orderKB)
	if err != nil || !ok {
		t.Fatalf("fixture: Claim ok %v err %v", ok, err)
	}
	errMsg := "x" + strings.Repeat("é", 3000) + strings.Repeat("x", 4000)
	if errMsg[3999]&0xC0 != 0xC0 {
		t.Fatal("fixture: byte 4000 of the error must start a two-byte rune")
	}
	if err := s.SetError(t.Context(), orderKB, cr.Token, errMsg); err != nil {
		t.Fatalf("SetError: %v", err)
	}
	row, err := s.loadRow(t.Context(), orderKB)
	if err != nil || row == nil {
		t.Fatalf("loadRow: %+v %v", row, err)
	}
	if !utf8.ValidString(row.ErrorMsg) || utf8.RuneCountInString(row.ErrorMsg) != 4000 || !strings.HasPrefix(errMsg, row.ErrorMsg) {
		t.Fatalf("error_msg: valid UTF-8 %v, %d runes, prefix of the input %v; want valid, exactly 4000, a prefix",
			utf8.ValidString(row.ErrorMsg), utf8.RuneCountInString(row.ErrorMsg), strings.HasPrefix(errMsg, row.ErrorMsg))
	}
}
