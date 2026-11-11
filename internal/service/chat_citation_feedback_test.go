package service

import (
	"context"
	"encoding/json"
	"errors"
	"testing"
	"time"

	"ragflow/internal/entity"
	"ragflow/internal/permission"
	"ragflow/internal/pyvalue"
)

// datasetGate adds dataset decisions to the fake session store's chat and
// session checks.
type datasetGate struct {
	*fakeSessionStore
	readable map[string]bool
	asked    []string
}

func (g *datasetGate) CheckResource(ctx context.Context, ref permission.ResourceRef, op permission.Operation) error {
	if ref.Kind == permission.ResourceKindDataset {
		g.asked = append(g.asked, ref.ID+":"+string(op))
		if g.readable[ref.ID] && op == permission.OperationRead {
			return nil
		}
		return permission.ErrPermissionDenied
	}
	return g.fakeSessionStore.CheckResource(ctx, ref, op)
}

func feedbackService(t *testing.T, messages string) (*ChatSessionService, *datasetGate) {
	t.Helper()
	store := newFakeSessionStore()
	store.sessions["session-1"] = &entity.ChatSession{ID: "session-1", DialogID: "chat-1", UserID: strPtr("user-1"),
		Message: json.RawMessage(messages)}
	store.sessions["session-other"] = &entity.ChatSession{ID: "session-other", DialogID: "chat-2", UserID: strPtr("user-1"),
		Message: json.RawMessage(`[]`)}
	store.dialogExists["user-1|chat-1"] = true
	store.dialogs["chat-1"] = &entity.Chat{ID: "chat-1", TenantID: "tenant-owner"}
	gate := &datasetGate{fakeSessionStore: store, readable: map[string]bool{"kb-1": true}}
	return &ChatSessionService{chatSessionDAO: store, permissionChecker: gate}, gate
}

// feedbackBody is a decoder answering text's object.
func feedbackBody(t *testing.T, text string) func() (*pyvalue.Dict, error) {
	t.Helper()
	v, err := pyvalue.JSONLoads(text, 16, pyvalue.SurrogatePass)
	if err != nil {
		t.Fatal(err)
	}
	return func() (*pyvalue.Dict, error) { return v.(*pyvalue.Dict), nil }
}

const (
	withPrologue = `[{"role":"assistant","content":"Welcome!"},{"role":"user","content":"Q1","id":"u1"},` +
		`{"role":"assistant","content":"A1 [ID:0]","id":"a1","reference":{"chunks":[{"doc_id":"d1","kb_id":"kb-1","docnm_kwd":"One.pdf"}]}},` +
		`{"role":"user","content":"Q2","id":"u2"},` +
		`{"role":"assistant","content":"A2 [ID:0]","id":"a2","reference":{"chunks":[{"doc_id":"d2","kb_id":"kb-2","docnm_kwd":"Two.pdf"}]}}]`
	noPrologue = `[{"role":"user","content":"Q1","id":"u1"},` +
		`{"role":"assistant","content":"A1","id":"a1","reference":{"chunks":[{"doc_id":"d1","kb_id":"kb-1","docnm_kwd":"One.pdf"}]}}]`
)

func ctxUser(t *testing.T, user string) context.Context {
	return permission.WithIdentity(t.Context(), user, "")
}

// R-f: the reference is the answer's own (message id), with and without a
// prologue; the question is the nearest preceding user message; a session of
// another chat is "Session not found!".
func TestCitationFeedbackReference(t *testing.T) {
	for name, messages := range map[string]string{"with prologue": withPrologue, "no prologue": noPrologue} {
		svc, _ := feedbackService(t, messages)
		entry, code, msg, err := svc.CitationFeedback(ctxUser(t, "user-1"), "user-1", "chat-1", "session-1", "a1",
			feedbackBody(t, `{"verdict": "correct", "citation_index": 0}`), time.UnixMilli(1))
		if err != nil || code != 0 {
			t.Fatalf("%s: %v %d %s", name, err, code, msg)
		}
		if q, _ := entry.Get("question"); q != "Q1" {
			t.Errorf("%s: question %v", name, q)
		}
		gold, _ := entry.Get("gold_citations")
		if got := pyvalue.JSONDumps(gold); got != `[{"doc": "One.pdf"}]` {
			t.Errorf("%s: gold %s", name, got)
		}
		prov, _ := entry.Get("provenance")
		if tn, _ := prov.(*pyvalue.Dict).Get("tenant_id"); tn != "tenant-owner" {
			t.Errorf("%s: provenance tenant %v (the chat's)", name, tn)
		}
	}
	svc, _ := feedbackService(t, withPrologue)
	if _, code, msg, _ := svc.CitationFeedback(ctxUser(t, "user-1"), "user-1", "chat-1", "session-other", "a1",
		feedbackBody(t, `{"verdict": "missing"}`), time.UnixMilli(1)); code != 102 || msg != "Session not found!" {
		t.Errorf("another chat's session: %d %q", code, msg)
	}
}

// R-a (R9): a chat the caller cannot read is 109 "No authorization." before
// the session is looked up; a readable chat whose session the caller may not
// update (another member's session) is 109 too.
func TestCitationFeedbackChatDenied(t *testing.T) {
	svc, _ := feedbackService(t, withPrologue)
	if _, code, msg, _ := svc.CitationFeedback(ctxUser(t, "user-1"), "user-1", "chat-unknown", "session-1", "a1",
		feedbackBody(t, `{"verdict": "missing"}`), time.UnixMilli(1)); code != 109 || msg != "No authorization." {
		t.Errorf("chat denied: %d %q", code, msg)
	}
	if _, code, msg, _ := svc.CitationFeedback(ctxUser(t, "stranger"), "stranger", "chat-1", "session-1", "a1",
		feedbackBody(t, `{"verdict": "missing"}`), time.UnixMilli(1)); code != 109 || msg != "No authorization." {
		t.Errorf("session update denied: %d %q", code, msg)
	}
}

// R-a9 (D12): the cited chunk's dataset must be readable; a verdict without
// a citation reads no dataset.
func TestCitationFeedbackCitedDataset(t *testing.T) {
	svc, gate := feedbackService(t, withPrologue)
	entry, code, msg, _ := svc.CitationFeedback(ctxUser(t, "user-1"), "user-1", "chat-1", "session-1", "a2",
		feedbackBody(t, `{"verdict": "wrong", "citation_index": 0}`), time.UnixMilli(1))
	if entry != nil || code != 102 || msg != "You don't own the dataset kb-2" {
		t.Errorf("private cited dataset: %v %d %q", entry, code, msg)
	}
	gate.asked = nil
	entry, code, _, _ = svc.CitationFeedback(ctxUser(t, "user-1"), "user-1", "chat-1", "session-1", "a2",
		feedbackBody(t, `{"verdict": "missing"}`), time.UnixMilli(1))
	if entry == nil || code != 0 || len(gate.asked) != 0 {
		t.Errorf("missing without a citation: %v %d, dataset checks %v", entry, code, gate.asked)
	}
	entry, code, _, _ = svc.CitationFeedback(ctxUser(t, "user-1"), "user-1", "chat-1", "session-1", "a1",
		feedbackBody(t, `{"verdict": "wrong", "citation_index": 0}`), time.UnixMilli(1))
	if entry == nil || code != 0 || len(gate.asked) != 1 || gate.asked[0] != "kb-1:read" {
		t.Errorf("readable cited dataset: %v %d %v", entry, code, gate.asked)
	}
	if _, code, msg, _ := svc.CitationFeedback(ctxUser(t, "user-1"), "user-1", "chat-1", "session-1", "a1",
		feedbackBody(t, `{"verdict": "wrong", "citation_index": "x"}`), time.UnixMilli(1)); code != 102 ||
		msg != "citation_index must be an integer" {
		t.Errorf("bad index: %d %q", code, msg)
	}
}

// S2: the body is decoded after the chat check and before the session is
// read, the fork's order: a denied chat never decodes (109); a decode error
// precedes "Session not found!".
func TestCitationFeedbackDecodeOrder(t *testing.T) {
	svc, _ := feedbackService(t, withPrologue)
	decodeErr := errors.New("malformed body")
	decoded := 0
	failing := func() (*pyvalue.Dict, error) { decoded++; return nil, decodeErr }
	if _, code, msg, err := svc.CitationFeedback(ctxUser(t, "user-1"), "user-1", "chat-unknown", "session-1", "a1",
		failing, time.UnixMilli(1)); code != 109 || msg != "No authorization." || err != nil || decoded != 0 {
		t.Errorf("denied chat: %d %q %v, decoded %d", code, msg, err, decoded)
	}
	if _, code, _, err := svc.CitationFeedback(ctxUser(t, "user-1"), "user-1", "chat-1", "session-other", "a1",
		failing, time.UnixMilli(1)); !errors.Is(err, decodeErr) || code != 0 || decoded != 1 {
		t.Errorf("decode before the session: %d %v", code, err)
	}
}
