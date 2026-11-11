package service

import (
	"context"
	"errors"
	"time"

	"ragflow/internal/dao"
	"ragflow/internal/forkeval/store"
	"ragflow/internal/permission"
	"ragflow/internal/pyvalue"
)

// citationFeedbackDenied reports a permission refusal (as opposed to a
// failed permission read).
func citationFeedbackDenied(err error) bool {
	return errors.Is(err, permission.ErrPermissionDenied) || errors.Is(err, permission.ErrResourceNotFound) ||
		errors.Is(err, permission.ErrMembershipNotFound) || errors.Is(err, permission.ErrUnauthenticated)
}

// CitationFeedback is R9 (wp9_design.md §3.5, §3.7, U9): chat Read, the
// session belongs to the chat, session Update (the sibling thumb route's
// checks), the fork's entry built over the stored messages with the answer's
// own reference (D5), then, when a citation is cited, dataset Read on the
// cited chunk's dataset (D12). The request body is decoded (body) after the
// chat check and before the session is read, the fork's order; a decode error
// is returned as is. It answers the entry to append (its id is assigned by the
// journal), or the fork's code (109, 102) and message; err is a failed read
// (code 100) or the decode's error.
func (s *ChatSessionService) CitationFeedback(ctx context.Context, userID, chatID, sessionID, messageID string,
	body func() (*pyvalue.Dict, error), now time.Time) (*pyvalue.Dict, int, string, error) {
	if err := s.permissionChecker.CheckResource(ctx, permission.ResourceRef{Kind: permission.ResourceKindChat, ID: chatID},
		permission.OperationRead); err != nil {
		if citationFeedbackDenied(err) {
			return nil, 109, "No authorization.", nil
		}
		return nil, 0, "", err
	}
	req, err := body()
	if err != nil {
		return nil, 0, "", err
	}
	options := sessionHistoryOptions()
	options.IncludeReference = true
	session, err := s.chatSessionDAO.GetByID(ctx, dao.DB, sessionID, options)
	if err != nil || session.DialogID != chatID {
		if err != nil && !isChatSessionNotFound(err) {
			return nil, 0, "", err
		}
		return nil, 102, "Session not found!", nil
	}
	if err := s.permissionChecker.CheckResource(ctx, permission.ResourceRef{Kind: permission.ResourceKindChatSession, ID: sessionID},
		permission.OperationUpdate); err != nil {
		if citationFeedbackDenied(err) {
			return nil, 109, "No authorization.", nil
		}
		return nil, 0, "", err
	}
	dialog, err := s.chatSessionDAO.GetDialogByID(ctx, dao.DB, chatID)
	if err != nil {
		return nil, 0, "", err
	}
	messages, err := citationMessages(string(session.Message))
	if err != nil {
		return nil, 0, "", err
	}
	entry, err := store.CitationFeedback(req, chatID, sessionID, messageID, messages,
		store.Provenance{UserID: userID, TenantID: dialog.TenantID}, now)
	var fe *store.FeedbackError
	if errors.As(err, &fe) {
		return nil, 102, fe.Message, nil
	}
	if err != nil {
		return nil, 0, "", err
	}
	prov, _ := entry.Get("provenance")
	citation, _ := prov.(*pyvalue.Dict).Get("citation")
	if ds, _ := citation.(*pyvalue.Dict).Get("dataset_id"); pyvalue.Truthy(ds) {
		id := pyvalue.Str(ds)
		if err := s.permissionChecker.CheckResource(ctx, permission.ResourceRef{Kind: permission.ResourceKindDataset, ID: id},
			permission.OperationRead); err != nil {
			if citationFeedbackDenied(err) {
				return nil, 102, "You don't own the dataset " + id, nil
			}
			return nil, 0, "", err
		}
	}
	return entry, 0, "", nil
}

// citationMessages reads the stored messages (the conversation's JSON list)
// as R9 needs them: id, role, content and each message's own reference.
func citationMessages(raw string) ([]store.Message, error) {
	if raw == "" {
		return nil, nil
	}
	v, err := pyvalue.JSONLoads(raw, 512, pyvalue.SurrogatePass)
	if err != nil {
		return nil, err
	}
	list, _ := v.([]any)
	out := make([]store.Message, 0, len(list))
	for _, item := range list {
		m, isDict := item.(*pyvalue.Dict)
		if !isDict {
			continue
		}
		text := func(key string) string {
			v, _ := m.Get(key)
			s, _ := v.(string)
			return s
		}
		msg := store.Message{ID: text("id"), Role: text("role"), Content: text("content")}
		if ref, _ := m.Get("reference"); ref != nil {
			msg.Reference, _ = ref.(*pyvalue.Dict)
		}
		out = append(out, msg)
	}
	return out, nil
}
