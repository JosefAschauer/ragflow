package service

import (
	"reflect"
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
		IDs: []string{"chat-3", "chat-1", "missing", "chat-1", "chat-2", "chat-3", "chat-2"},
	})
	if err != nil {
		t.Fatalf("BulkDeleteChats: %v", err)
	}
	if got := result["success_count"]; got != 3 {
		t.Fatalf("success_count = %v, want 3", got)
	}
	want := []string{
		"Chat(missing) not found.",
		"Duplicate chat ids: chat-3",
		"Duplicate chat ids: chat-1",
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
