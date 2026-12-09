package api

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"

	"ragflow/internal/entity"
)

// WP17 U4 RV-2 pins: the fork route's API-token identity is the token's
// user_id (not its tenant), over the kind world (the member's key carries the
// owner's tenant).

// kindMemberFork is a fork-profile dataset the member created in its own tenant.
const kindMemberFork = "0b0000000000000000000000000000b2"

func (w *kindWorld) addMemberFork(t *testing.T) {
	t.Helper()
	valid, language, embd := string(entity.StatusValid), "English", "jina-embeddings-v4@default@HuggingFace"
	if err := w.db.Create(&entity.Knowledgebase{ID: kindMemberFork, TenantID: kindMember, Name: "kb-member-fork",
		Language: &language, EmbdID: embd, TenantEmbdID: &embd, Permission: string(entity.TenantPermissionMe),
		CreatedBy: kindMember, ParserID: "naive", Status: &valid}).Error; err != nil {
		t.Fatal(err)
	}
	if err := w.db.Create(&entity.ForkDatasetProfile{KbID: kindMemberFork, Profile: entity.ForkProfileV1,
		ParserConfig: entity.JSONMap{}}).Error; err != nil {
		t.Fatal(err)
	}
}

func wantForkMessage(t *testing.T, rec *httptest.ResponseRecorder, message string) {
	t.Helper()
	var body struct {
		Code    json.Number `json:"code"`
		Message string      `json:"message"`
	}
	if err := json.Unmarshal(rec.Body.Bytes(), &body); err != nil {
		t.Fatalf("answer %d %s: %v", rec.Code, rec.Body.String(), err)
	}
	if rec.Code != http.StatusOK || body.Message != message {
		t.Errorf("answer %d %s, want 200 %q", rec.Code, rec.Body.String(), message)
	}
}

// RV-2: the member's key (tenant: the owner's) acts as the member on the fork
// route: the member's own private fork dataset passes the dataset check (the
// request then stops at its missing question).
func TestU4APIKeyActsAsItsUser(t *testing.T) {
	w := newKindWorld(t)
	w.addMemberFork(t)
	body, _ := json.Marshal(map[string]any{"dataset_ids": []string{kindMemberFork}})
	rec, _ := w.serve(w.engine, http.MethodPost, "/api/v1/retrieval", "Bearer "+kindMemberKey, body)
	if len(w.upstream) != 0 {
		t.Fatalf("upstream served a fork dataset")
	}
	wantForkMessage(t, rec, "`question` is required.")
}

// RV-2: the same key is denied the owner's private datasets on both routes:
// the fork-profile one on the fork route, the upstream one in the
// classification and then on the fork route.
func TestU4APIKeyUserDeniedOwnersPrivateDatasets(t *testing.T) {
	for _, id := range []string{kindOwnerFork, kindOwnerUpstream} {
		w := newKindWorld(t)
		body := kindBody(t, id)
		rec, _ := w.serve(w.engine, http.MethodPost, "/api/v1/retrieval", "Bearer "+kindMemberKey, body)
		if len(w.upstream) != 0 {
			t.Fatalf("%s: upstream served the owner's private dataset to the member", id)
		}
		wantForkMessage(t, rec, "You don't own the dataset "+id+".")
	}
}

// RV-2: a key whose user_id is NULL or empty has no user: the fork route
// answers its 401, as for an unknown key.
func TestU4APIKeyWithoutUserIsUnauthenticated(t *testing.T) {
	empty := ""
	for name, user := range map[string]*string{"null": nil, "empty": &empty} {
		t.Run(name, func(t *testing.T) {
			w := newKindWorld(t)
			if err := w.db.Create(&entity.APIToken{Token: "userless-key", UserID: user, TenantID: kindOwner}).Error; err != nil {
				t.Fatal(err)
			}
			body := kindBody(t, kindOwnerFork)
			rec, _ := w.serve(w.engine, http.MethodPost, "/api/v1/retrieval", "Bearer userless-key", body)
			if rec.Code != http.StatusUnauthorized || len(w.upstream) != 0 {
				t.Errorf("answer %d %s, upstream %d; want the fork's 401", rec.Code, rec.Body.String(), len(w.upstream))
			}
		})
	}
}
