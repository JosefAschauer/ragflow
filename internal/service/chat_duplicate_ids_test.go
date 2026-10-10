package service

import (
	"reflect"
	"sort"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/entity"
)

// The fork answers errors + duplicate_messages (chat_api.py bulk_delete_chats,
// delete_sessions): per-id errors first, then the duplicate messages in the
// order of each id's first occurrence (check_duplicate_ids iterates its
// id_count dict in insertion order).

func TestBulkDeleteChatsDuplicateMessagesFollowTheForksOrder(t *testing.T) {
	db := setupChatDeleteServiceTestDB(t)
	for _, id := range []string{"chat-1", "chat-2", "chat-3"} {
		createChatDeleteServiceTestChat(t, db, id, "user-1")
	}
	result, err := NewChatService().BulkDeleteChats(t.Context(), "user-1", &BulkDeleteChatsRequest{
		IDs: []string{"chat-3", "", "chat-1", "missing", " a", "chat-1", "chat-2", "chat-3", "", "chat-2", " a"},
	})
	if err != nil {
		t.Fatalf("BulkDeleteChats: %v", err)
	}
	if got := result["success_count"]; got != 3 {
		t.Fatalf("success_count = %v, want 3", got)
	}
	want := []string{
		"Chat() not found.",
		"Chat(missing) not found.",
		"Chat( a) not found.",
		"Duplicate chat ids: chat-3",
		"Duplicate chat ids: ",
		"Duplicate chat ids: chat-1",
		"Duplicate chat ids:  a",
		"Duplicate chat ids: chat-2",
	}
	if got := result["errors"]; !reflect.DeepEqual(got, want) {
		t.Fatalf("errors = %#v\nwant     %#v", got, want)
	}
}

func TestDeleteSessionsDuplicateMessagesFollowTheForksOrder(t *testing.T) {
	store := newFakeSessionStore()
	store.dialogExists["user-1|chat-1"] = true
	for _, id := range []string{"s1", "s2", "s3"} {
		store.sessions[id] = &entity.ChatSession{ID: id, DialogID: "chat-1"}
	}
	svc := &ChatSessionService{
		chatSessionDAO: store,
		userTenantDAO:  &fakeTenantStore{},
		pipeline:       &fakePipeline{},
	}
	ids := []interface{}{"s3", "s1", "missing", "s1", "s2", "s3", "s2"}
	result, message, code, err := svc.DeleteSessions(t.Context(), "user-1", "chat-1", map[string]interface{}{"ids": ids})
	if err != nil || code != common.CodeSuccess {
		t.Fatalf("DeleteSessions: code=%v err=%v", code, err)
	}
	if message != "Partially deleted 3 sessions with 4 errors" {
		t.Fatalf("message = %q", message)
	}
	want := map[string]interface{}{
		"success_count": 3,
		"errors": []string{
			"The chat doesn't own the session missing",
			"Duplicate session ids: s3",
			"Duplicate session ids: s1",
			"Duplicate session ids: s2",
		},
	}
	if !reflect.DeepEqual(result, want) {
		t.Fatalf("result = %#v\nwant     %#v", result, want)
	}
}

// delete_sessions keeps req.get("ids") as sent (chat_api.py): a truthy list of
// blank ids is not the delete_all branch, and a blank id fails the per-id
// lookup (review_round7 N2). The message texts and TypeError reprs of these
// str ids and non-list values are production's (fix round 8 probe); the order
// of several per-id errors is the lab's first-occurrence choice, where the
// fork iterates list(set(ids)). Non-str elements are a lab rule, pinned by
// TestDeleteSessionsLooksUpNonStrIDsByTheirStr.
func TestDeleteSessionsKeepsEveryIDAsTheForkDoes(t *testing.T) {
	for _, tc := range []struct {
		name    string
		req     map[string]interface{}
		code    common.ErrorCode
		message string
		deleted bool
	}{
		{"blank ids with delete_all", map[string]interface{}{"ids": []interface{}{"", ""}, "delete_all": true}, common.CodeDataError,
			"The chat doesn't own the session ; Duplicate session ids: ", false},
		{"space id", map[string]interface{}{"ids": []interface{}{" "}}, common.CodeDataError, "The chat doesn't own the session  ", false},
		{"str ids iterate characters", map[string]interface{}{"ids": "s1", "delete_all": true}, common.CodeDataError,
			"The chat doesn't own the session s; The chat doesn't own the session 1", false},
		{"unhashable id", map[string]interface{}{"ids": []interface{}{[]interface{}{"s1"}}, "delete_all": true}, common.CodeExceptionError,
			`TypeError("unhashable type: 'list'")`, false},
		{"int ids", map[string]interface{}{"ids": 3.0, "delete_all": true}, common.CodeExceptionError, `TypeError("'int' object is not iterable")`, false},
		{"falsy ids with delete_all", map[string]interface{}{"ids": "", "delete_all": true}, common.CodeSuccess, "success", true},
		{"empty list with delete_all", map[string]interface{}{"ids": []interface{}{}, "delete_all": true}, common.CodeSuccess, "success", true},
	} {
		t.Run(tc.name, func(t *testing.T) {
			store := newFakeSessionStore()
			store.dialogExists["user-1|chat-1"] = true
			for _, id := range []string{"s1", "s2", "s3"} {
				store.sessions[id] = &entity.ChatSession{ID: id, DialogID: "chat-1"}
			}
			svc := &ChatSessionService{chatSessionDAO: store, userTenantDAO: &fakeTenantStore{}, pipeline: &fakePipeline{}}
			_, message, code, err := svc.DeleteSessions(t.Context(), "user-1", "chat-1", tc.req)
			if err != nil {
				message = err.Error()
			}
			if code != tc.code || message != tc.message {
				t.Fatalf("code=%v message=%q\nwant code=%v message=%q", code, message, tc.code, tc.message)
			}
			if remaining := len(store.sessions); (remaining == 0) != tc.deleted || (!tc.deleted && remaining != 3) {
				t.Fatalf("%d sessions remain (deleted=%v)", remaining, tc.deleted)
			}
		})
	}
}

// Lab rule, not the fork's (review_round8 R8-1/R8-2, operator 2026-10-10): a
// non-str element of ids is looked up as its str() (pyvalue.Str) among this
// chat's sessions, with a string comparison, and deduplicated on that text.
// The fork passes the typed value to peewee: a None id drops the id filter
// (the chat's sessions match, nothing is deleted, success); an int or bool is
// compared to the VARCHAR id with MySQL's numeric coercion ('7abc' = 7) and
// delete_by_id deletes by it without the chat filter (F-Q-17); 7 and "7" are
// two dict keys; an int above 2^53 keeps its digits. The lab's outcomes below
// are the recorded deviation.
func TestDeleteSessionsLooksUpNonStrIDsByTheirStr(t *testing.T) {
	for _, tc := range []struct {
		name     string
		ids      []interface{}
		sessions []string
		code     common.ErrorCode
		message  string
		left     []string
	}{
		{"null, int, bool and float ids", []interface{}{7.0, nil, true, 1.5}, []string{"s1", "s2", "s3"}, common.CodeDataError,
			"The chat doesn't own the session 7; The chat doesn't own the session None; The chat doesn't own the session True; The chat doesn't own the session 1.5",
			[]string{"s1", "s2", "s3"}},
		{"int and str of the same text collide", []interface{}{7.0, "7"}, []string{"s1"}, common.CodeDataError,
			"The chat doesn't own the session 7; Duplicate session ids: 7", []string{"s1"}},
		{"int above 2^53 prints as the float it decodes to", []interface{}{1.2345678901234567e19}, []string{"s1"}, common.CodeDataError,
			"The chat doesn't own the session 1.2345678901234567e+19", []string{"s1"}},
		{"no numeric coercion", []interface{}{7.0}, []string{"7abc"}, common.CodeDataError,
			"The chat doesn't own the session 7", []string{"7abc"}},
		{"str() matches the session id", []interface{}{7.0}, []string{"7", "s1"}, common.CodeSuccess, "success", []string{"s1"}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			store := newFakeSessionStore()
			store.dialogExists["user-1|chat-1"] = true
			for _, id := range tc.sessions {
				store.sessions[id] = &entity.ChatSession{ID: id, DialogID: "chat-1"}
			}
			svc := &ChatSessionService{chatSessionDAO: store, userTenantDAO: &fakeTenantStore{}, pipeline: &fakePipeline{}}
			_, message, code, err := svc.DeleteSessions(t.Context(), "user-1", "chat-1", map[string]interface{}{"ids": tc.ids})
			if err != nil {
				message = err.Error()
			}
			if code != tc.code || message != tc.message {
				t.Fatalf("code=%v message=%q\nwant code=%v message=%q", code, message, tc.code, tc.message)
			}
			left := make([]string, 0, len(store.sessions))
			for id := range store.sessions {
				left = append(left, id)
			}
			sort.Strings(left)
			if !reflect.DeepEqual(left, tc.left) {
				t.Fatalf("sessions left %v, want %v", left, tc.left)
			}
		})
	}
}
