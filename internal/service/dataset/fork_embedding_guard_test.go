package dataset

import (
	"context"
	"fmt"
	"maps"
	"reflect"
	"strings"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/entity"
	"ragflow/internal/forkquery/route"
	"ragflow/internal/forksettings/validate"

	"gorm.io/gorm"
)

const guardText = "Cannot change the embedding model of a dataset with %d chunk(s): %s Re-parse the documents with the new model in a new dataset, or delete the documents first."

// putEmbedding runs the fork PUT whose validated dump is fields.
func putEmbedding(t *testing.T, svc *DatasetService, fields string) error {
	t.Helper()
	useForkValidator(t, &fakeValidator{answers: []*validate.Answer{updateAnswer(fields, `{}`)}})
	_, err := svc.UpdateForkDataset(withDatasetTestContext(t.Context(), "tenant-1", "tenant-1"), "kb-f", "tenant-1", nil, []byte(`{}`))
	return err
}

// setModel stores the dataset's embedding model (the tenant model id nil
// for "").
func setModel(t *testing.T, db *gorm.DB, embdID, tenantEmbdID string) {
	t.Helper()
	if err := db.Model(&entity.Knowledgebase{}).Where("id = ?", "kb-f").Updates(map[string]any{
		"embd_id": embdID, "tenant_embd_id": stringPtrIfNotEmpty(tenantEmbdID)}).Error; err != nil {
		t.Fatal(err)
	}
}

func assertModel(t *testing.T, db *gorm.DB, embdID, tenantEmbdID string) {
	t.Helper()
	kb := kbRow(t, db, "kb-f")
	if kb.EmbdID != embdID || ptrStringValue(kb.TenantEmbdID) != tenantEmbdID {
		t.Fatalf("knowledgebase model %q %v, want %q %q", kb.EmbdID, kb.TenantEmbdID, embdID, tenantEmbdID)
	}
}

// G1: no check when the model does not change: the same embd_id, or another
// spelling that resolves to the stored tenant model id (both halves of
// model_changed must differ).
func TestForkGuardModelUnchanged(t *testing.T) {
	svc, db, w, _ := checkWorld(t, 5)
	setModel(t, db, checkRef, "tm-1")
	if err := putEmbedding(t, svc, `{"embd_id":"`+checkRef+`"}`); err != nil {
		t.Fatal(err)
	}
	if err := putEmbedding(t, svc, `{"embd_id":"jina-embeddings-v4@HuggingFace"}`); err != nil {
		t.Fatal(err)
	}
	assertModel(t, db, "jina-embeddings-v4@HuggingFace", "tm-1")
	// The id differs, the ref is the stored one: unchanged too.
	setModel(t, db, checkRef, "tm-legacy")
	if err := putEmbedding(t, svc, `{"embd_id":"`+checkRef+`"}`); err != nil {
		t.Fatal(err)
	}
	if len(w.frames) != 0 {
		t.Fatalf("%d checks for an unchanged model", len(w.frames))
	}
}

// G2: a changed model on a dataset without chunks is written unchecked.
func TestForkGuardNoChunksNoCheck(t *testing.T) {
	svc, db, w, _ := checkWorld(t, 0)
	if err := putEmbedding(t, svc, `{"embd_id":"`+checkRef+`"}`); err != nil {
		t.Fatal(err)
	}
	assertModel(t, db, checkRef, "tm-1")
	if len(w.frames) != 0 {
		t.Fatalf("%d checks without chunks", len(w.frames))
	}
}

// G3: a changed model on a dataset with chunks runs the check once (the
// candidate as the PUT names it, check_num absent) and, passing, is written.
func TestForkGuardPassingCheckWrites(t *testing.T) {
	svc, db, w, store := checkWorld(t, 5)
	if err := putEmbedding(t, svc, `{"embd_id":"`+checkRef+`","description":"d"}`); err != nil {
		t.Fatal(err)
	}
	assertModel(t, db, checkRef, "tm-1")
	if len(w.frames) != 1 || len(store.scrolls) != 1 || w.frames[0].KB.ID != "kb-f" || w.frames[0].Model.LLMName != "jina-embeddings-v4" {
		t.Fatalf("frames %+v scrolls %v", w.frames, store.scrolls)
	}
	if kb := kbRow(t, db, "kb-f"); kb.Description == nil || *kb.Description != "d" {
		t.Fatalf("description %v", kb.Description)
	}
}

// G4, G11: a returned verdict that is not true, a fork pre-step's
// (False, msg) included, is the fork's refusal naming the locked row's chunk
// count; nothing is written.
func TestForkGuardRefusesWithTheForksText(t *testing.T) {
	for name, tc := range map[string]struct {
		answer *route.CheckAnswer
		setup  func(svc *DatasetService, db *gorm.DB)
		reason string
	}{
		"false":         {answer: &route.CheckAnswer{OK: true, Verdict: &route.Verdict{Status: "false", Message: "Embedding failure. dim"}}, reason: "Embedding failure. dim"},
		"not_effective": {answer: &route.CheckAnswer{OK: true, Verdict: &route.Verdict{Status: "not_effective", Code: 10, Message: "below 0.9"}}, reason: "below 0.9"},
		"pre-step": {setup: func(svc *DatasetService, db *gorm.DB) {
			svc.forkModels.store = accessStore{DBStore: route.DBStore{DB: db}, accessible: false}
		}, reason: "no authorization"},
	} {
		t.Run(name, func(t *testing.T) {
			svc, db, w, _ := checkWorld(t, 7)
			if tc.answer != nil {
				w.answer = tc.answer
			}
			if tc.setup != nil {
				tc.setup(svc, db)
			}
			err := putEmbedding(t, svc, `{"embd_id":"`+checkRef+`","description":"d"}`)
			if r := routeError(t, err); r.Code != common.CodeDataError || r.Message != fmt.Sprintf(guardText, 7, tc.reason) {
				t.Fatalf("answer %d %q", r.Code, r.Message)
			}
			assertModel(t, db, "BAAI/bge-large-zh-v1.5@Builtin", "")
			if kb := kbRow(t, db, "kb-f"); kb.Description != nil {
				t.Fatalf("description written: %v", *kb.Description)
			}
		})
	}
}

// counterStore hides the owner's model from the n-th model read on: the
// check's own resolution (R6) or the pass's resolve_model_id (G6).
type counterStore struct {
	route.DBStore
	reads  *int
	hideAt int
}

func (s counterStore) ModelByProviderInstanceTypeName(ctx context.Context, providerID, instanceID string, typeBit int, name string) (*entity.TenantModel, error) {
	*s.reads++
	if *s.reads >= s.hideAt {
		return nil, nil
	}
	return s.DBStore.ModelByProviderInstanceTypeName(ctx, providerID, instanceID, typeBit, name)
}

// G6, G10, G12: what the fork raises is the update route's except, unwrapped
// (an OperationalError "Database operation failed", anything else "Internal
// server error"); the lab's refusals answer their own text.
func TestForkGuardRaisedAndRefusedAnswersAreUnwrapped(t *testing.T) {
	for name, tc := range map[string]struct {
		setup   func(svc *DatasetService, db *gorm.DB, w *fakeCheckWorker)
		message string
	}{
		// The pass reads the model twice (availability, resolve_model_id), the
		// check twice (availability, the owner's resolve_model_config).
		"G6 resolve_model_id LookupError": {setup: func(svc *DatasetService, db *gorm.DB, _ *fakeCheckWorker) {
			svc.forkModels.store = counterStore{DBStore: route.DBStore{DB: db}, reads: new(int), hideAt: 2}
		}, message: route.MessageInternalError},
		"R6 owner LookupError": {setup: func(svc *DatasetService, db *gorm.DB, _ *fakeCheckWorker) {
			svc.forkModels.store = counterStore{DBStore: route.DBStore{DB: db}, reads: new(int), hideAt: 4}
		}, message: route.MessageInternalError},
		"worker error": {setup: func(_ *DatasetService, _ *gorm.DB, w *fakeCheckWorker) {
			w.answer = &route.CheckAnswer{Error: &route.ErrorFrame{Type: "builtins.RuntimeError"}}
		}, message: route.MessageInternalError},
		"transport": {setup: func(_ *DatasetService, _ *gorm.DB, w *fakeCheckWorker) {
			w.answer, w.err = nil, context.DeadlineExceeded
		}, message: route.MessageInternalError},
		"store read": {setup: func(svc *DatasetService, db *gorm.DB, _ *fakeCheckWorker) {
			svc.forkModels.store = failingAccess{DBStore: route.DBStore{DB: db}}
		}, message: route.MessageDatabaseFailed},
		// A cancelled or expired request is no OperationalError.
		"cancelled store read": {setup: func(svc *DatasetService, db *gorm.DB, _ *fakeCheckWorker) {
			svc.forkModels.store = failingAccess{DBStore: route.DBStore{DB: db}, err: context.Canceled}
		}, message: route.MessageInternalError},
		"expired store read": {setup: func(svc *DatasetService, db *gorm.DB, _ *fakeCheckWorker) {
			svc.forkModels.store = failingAccess{DBStore: route.DBStore{DB: db}, err: fmt.Errorf("read: %w", context.DeadlineExceeded)}
		}, message: route.MessageInternalError},
		"R7 endpoint": {setup: func(svc *DatasetService, _ *gorm.DB, _ *fakeCheckWorker) {
			svc.forkCheck.endpoints = nil
		}, message: fmt.Sprintf(refusalCheckModel, checkRef, "its endpoint is not one the query worker may reach")},
		"R8 frame": {setup: func(_ *DatasetService, _ *gorm.DB, w *fakeCheckWorker) {
			w.answer, w.err = nil, route.ErrCheckFrameSize
		}, message: refusalCheckFrame},
	} {
		t.Run(name, func(t *testing.T) {
			svc, db, w, _ := checkWorld(t, 5)
			tc.setup(svc, db, w)
			err := putEmbedding(t, svc, `{"embd_id":"`+checkRef+`"}`)
			if r := routeError(t, err); r.Code != common.CodeDataError || r.Message != tc.message {
				t.Fatalf("answer %d %q, want %q", r.Code, r.Message, tc.message)
			}
			assertModel(t, db, "BAAI/bge-large-zh-v1.5@Builtin", "")
		})
	}
}

// failingAccess fails the check's accessible read (the pass locks the row
// through its own DAO).
type failingAccess struct {
	route.DBStore
	err error
}

func (f failingAccess) Accessible(context.Context, string, string) (bool, error) {
	if f.err != nil {
		return false, f.err
	}
	return false, fmt.Errorf("mysql gone")
}

// G8: the pair the check passed for changes before the pass (another tenant
// model now answers the ref): the update checks again, at most twice, then
// answers "Database operation failed"; a pair stable after the second check
// is written with it.
func TestForkGuardVerdictIsKeyedToThePair(t *testing.T) {
	swapModel := func(t *testing.T, db *gorm.DB, from, to string) {
		t.Helper()
		if err := db.Exec("UPDATE tenant_model SET id = ? WHERE id = ?", to, from).Error; err != nil {
			t.Fatal(err)
		}
	}
	t.Run("changes after each check", func(t *testing.T) {
		svc, db, w, _ := checkWorld(t, 5)
		w.onCheck = func(n int) { swapModel(t, db, fmt.Sprintf("tm-%d", n), fmt.Sprintf("tm-%d", n+1)) }
		err := putEmbedding(t, svc, `{"embd_id":"`+checkRef+`"}`)
		if r := routeError(t, err); r.Message != route.MessageDatabaseFailed || len(w.frames) != 2 {
			t.Fatalf("answer %q after %d checks", r.Message, len(w.frames))
		}
		assertModel(t, db, "BAAI/bge-large-zh-v1.5@Builtin", "")
	})
	t.Run("stable after the second check", func(t *testing.T) {
		svc, db, w, _ := checkWorld(t, 5)
		w.onCheck = func(n int) {
			if n == 1 {
				swapModel(t, db, "tm-1", "tm-2")
			}
		}
		if err := putEmbedding(t, svc, `{"embd_id":"`+checkRef+`"}`); err != nil {
			t.Fatal(err)
		}
		assertModel(t, db, checkRef, "tm-2")
		if len(w.frames) != 2 {
			t.Fatalf("%d checks", len(w.frames))
		}
	})
}

// G9: the guard answers before the pagerank refusal (fork order: guard,
// then pagerank); with a passing check the pagerank refusal answers.
func TestForkGuardBeforeThePagerankRefusal(t *testing.T) {
	svc, db, w, _ := checkWorld(t, 5)
	if svc.docEngine.SupportsPageRank() {
		t.Fatal("the fixture engine must refuse pagerank")
	}
	w.answer = &route.CheckAnswer{OK: true, Verdict: &route.Verdict{Status: "false", Message: "Embedding failure. dim"}}
	err := putEmbedding(t, svc, `{"embd_id":"`+checkRef+`","pagerank":3}`)
	if r := routeError(t, err); r.Message != fmt.Sprintf(guardText, 5, "Embedding failure. dim") {
		t.Fatalf("answer %q", r.Message)
	}
	w.answer = passing()
	err = putEmbedding(t, svc, `{"embd_id":"`+checkRef+`","pagerank":3}`)
	if r := routeError(t, err); r.Message != "'pagerank' can only be set when doc_engine is elasticsearch" {
		t.Fatalf("answer %q", r.Message)
	}
	assertModel(t, db, "BAAI/bge-large-zh-v1.5@Builtin", "")
}

// G5, G7: on the vision path the check runs once, before the tenant lock and
// any store step; a vision refusal after a passing check writes nothing.
func TestForkGuardOnTheVisionPath(t *testing.T) {
	world := func(t *testing.T) (*DatasetService, *gorm.DB, *visionFakes) {
		svc, db, fakes := visionFixture(t, visionStored(t, nil), 5, visionRecord(nil), perDatasetVision)
		forkModelWorld(t, db, svc)
		w, _ := useCheck(t, svc)
		w.onCheck = func(int) { fakes.journal = append(fakes.journal, "check") }
		return svc, db, fakes
	}
	t.Run("G5 check once before the store steps", func(t *testing.T) {
		svc, db, fakes := world(t)
		if err := putEmbedding(t, svc, `{"embd_id":"`+checkRef+`","parser_config":{"vision_quantization":"int8"}}`); err != nil {
			t.Fatal(err)
		}
		want := []string{"check", "lock gen=0", "exists " + perDatasetVision + " gen=0", "quantize " + perDatasetVision + " int8 gen=0", "unlock gen=1"}
		if !reflect.DeepEqual(fakes.journal, want) {
			t.Fatalf("journal =\n%s", strings.Join(fakes.journal, "\n"))
		}
		assertModel(t, db, checkRef, "tm-1")
	})
	t.Run("G7 vision refusal after a passing check", func(t *testing.T) {
		svc, db, fakes := world(t)
		fakes.busy = true
		err := putEmbedding(t, svc, `{"embd_id":"`+checkRef+`","parser_config":{"vision_quantization":"int8"}}`)
		if r := routeError(t, err); r.Message != refusalVisionBusy {
			t.Fatalf("answer %q", r.Message)
		}
		if !reflect.DeepEqual(fakes.journal, []string{"check", "lock gen=0"}) {
			t.Fatalf("journal = %v", fakes.journal)
		}
		assertModel(t, db, "BAAI/bge-large-zh-v1.5@Builtin", "")
		if state := visionState(t); state.Generation != 0 || !maps.Equal(state.Record, visionRecord(nil)) {
			t.Fatalf("state = %+v", state)
		}
	})
}
