package service

import (
	"bytes"
	"context"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"sort"
	"strings"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/forkanswer"
	"ragflow/internal/forkmode"
	"ragflow/internal/forkquery"
	"ragflow/internal/forkquery/route"
	"ragflow/internal/pyvalue"

	"go.uber.org/zap"
)

// The fork chat branch of ChatCompletions (w2d_design.md §4.2, W0 v3 §4, §6):
// the route predicate over the dialog's datasets, the refusals of the shapes
// the lab does not serve, and the turn start (delegation, session row, the
// question, the answer frame). Every decision precedes every write.

// forkKBReader reads the dialog's dataset rows with their fork profile
// (route.Store's KnowledgebasesByIDs).
type forkKBReader interface {
	KnowledgebasesByIDs(ctx context.Context, ids []string) ([]route.Knowledgebase, error)
}

// SetForkAnswer wires the answer workers; without it fork chats stay refused
// by name (the service is built before the pools exist, as SetForkGuard).
func (s *ChatSessionService) SetForkAnswer(answer forkanswer.Service) { s.forkAnswer = &answer }

func (s *ChatSessionService) forkKBReader() (forkKBReader, error) {
	if s.forkKBs != nil {
		return s.forkKBs, nil
	}
	if dao.DB == nil {
		return nil, errors.New("fork chat: no database")
	}
	return route.DBStore{DB: dao.DB}, nil
}

// dialogKBIDs are the dialog's dataset ids: strings, non-empty, distinct, in
// dialog order.
func dialogKBIDs(dialog *entity.Chat) []string {
	ids := make([]string, 0, len(dialog.KBIDs))
	seen := map[string]bool{}
	for _, raw := range dialog.KBIDs {
		if id, ok := raw.(string); ok && id != "" && !seen[id] {
			seen[id] = true
			ids = append(ids, id)
		}
	}
	return ids
}

// forkRoute decides a turn's route from the dialog's datasets (W0 §4.1): no
// fork profile among them → the upstream path (rows nil, fork false); the
// fork branch only when every dataset carries the profile, the body is served
// (the handler's raw body, never the channel's) and answer workers run.
// Otherwise it refuses by name: dao.ErrForkChat for an unserved shape or
// without answer workers, dataset_id_spelling when a returned row matches a
// dialog id only under the database's collation (case, accents, trailing
// spaces; the worker filters on the dialog's spelling, as route.retrieve
// refuses), fork_profile for a mixed set (a dataset id without a row counts
// as a dataset without the profile). rows come in dialog order. Off fork
// mode no dataset carries the profile: the upstream path, with no read.
func (s *ChatSessionService) forkRoute(ctx context.Context, dialog *entity.Chat, served bool) ([]route.Knowledgebase, bool, error) {
	kbIDs := dialogKBIDs(dialog)
	if len(kbIDs) == 0 || !forkmode.Enabled() {
		return nil, false, nil
	}
	reader, err := s.forkKBReader()
	if err != nil {
		return nil, false, err
	}
	rows, err := reader.KnowledgebasesByIDs(ctx, kbIDs)
	if err != nil {
		return nil, false, fmt.Errorf("fork chat: %w", err)
	}
	byID := map[string]route.Knowledgebase{}
	rowProfiles := 0
	for _, row := range rows {
		byID[row.ID] = row
		if row.Profile {
			rowProfiles++
		}
	}
	ordered := make([]route.Knowledgebase, 0, len(kbIDs))
	profiles := 0
	for _, id := range kbIDs {
		row, ok := byID[id]
		if !ok {
			continue
		}
		delete(byID, id)
		if row.Profile {
			profiles++
		}
		ordered = append(ordered, row)
	}
	switch {
	case rowProfiles == 0:
		return nil, false, nil
	case !served:
		return nil, false, dao.ErrForkChat
	case len(byID) > 0:
		// A returned row no dialog id spells exactly: a collation match.
		return nil, false, forkanswer.Refuse(forkanswer.RefuseDatasetIDSpelling)
	case profiles < len(kbIDs):
		return nil, false, forkanswer.Refuse(forkanswer.RefuseProfile)
	case s.forkAnswer == nil:
		return nil, false, dao.ErrForkChat
	}
	return ordered, true, nil
}

// forkTurnInput is what the fork branch receives from ChatCompletions: the
// checked dialog and session, the rows in dialog order, the client's body
// and the normalizer's message id.
type forkTurnInput struct {
	userID, chatID string
	dialog         *entity.Chat
	// dialogColumns is the text of the refusal-gating columns from the
	// dialog's read; the frame carries it so the worker serves on it.
	dialogColumns dao.DialogColumnTexts
	session       *entity.ChatSession // nil: the turn creates one
	rows          []route.Knowledgebase
	body          json.RawMessage
	messageID     string
	receivedAt    float64
	stream        bool
	// send is the stream's bounded send: false when the request or the
	// given bound ends first (chat_fork_stream.go).
	send func(bound context.Context, data string) bool
}

// forkTurn runs a fork chat turn (W0 §4.3): the refusals on the body, the
// dialog and the rows, then Register → session Create → the question →
// Answerer.Stream, and nothing is written before Register. The worker's
// frames are relayed and the turn ends by forkRelay (chat_fork_stream.go).
func (s *ChatSessionService) forkTurn(ctx context.Context, in forkTurnInput) (map[string]interface{}, error) {
	body, err := decodeNumbers(in.body)
	if err != nil {
		return nil, fmt.Errorf("fork chat: body: %w", err)
	}
	payload, _ := body.(map[string]interface{})
	if payload == nil {
		return nil, errors.New("fork chat: the body is not an object")
	}
	configs, err := route.ParserConfigs(in.rows)
	if err != nil {
		return nil, forkLabError(err)
	}
	if lab := forkRefusals(payload, in.dialog, in.rows, configs, in.stream); lab != nil {
		return nil, lab
	}
	kbs, datasets, err := route.FrameKBs(in.rows, configs)
	if err != nil {
		return nil, forkLabError(err)
	}
	vision, visualGraph := route.DelegationFlags(in.rows, configs)
	tenants := map[string]bool{}
	for _, row := range in.rows {
		tenants[row.TenantID] = true
	}
	tenantIDs := make([]string, 0, len(tenants))
	for id := range tenants {
		tenantIDs = append(tenantIDs, id)
	}
	sort.Strings(tenantIDs)

	answer := s.forkAnswer
	deadline := answer.Deadline(answer.Clock())
	// The delegation precedes every write: a failure leaves no row behind.
	// Documents nil: the chat is dataset-scoped (w2d_design.md §3.1).
	token, err := answer.Delegations.Register(forkquery.Delegation{UserID: in.userID, TenantIDs: tenantIDs,
		Datasets: datasets, Vision: vision, VisualGraph: visualGraph, Documents: nil, Deadline: deadline})
	if err != nil {
		common.Warn("fork chat: delegation refused", zap.Error(err))
		return nil, forkanswer.Failure(forkanswer.FailDelegation)
	}
	defer answer.Delegations.Release(token)

	session := in.session
	if session == nil {
		session, err = s.createSessionForCompletion(ctx, in.chatID, in.dialog)
		if err != nil {
			return nil, err
		}
		// The correlation tag carries the id the server just allocated.
		ctx = common.WithSessionID(ctx, session.ID)
	}
	// The frame's conversation is built from the stored row before the
	// question is written, so a row the branch cannot read leaves no orphan
	// question behind.
	question := forkQuestion(payload, in.messageID, in.receivedAt)
	stored, reference, err := s.forkHistory(ctx, session.ID)
	if err != nil {
		return nil, err
	}
	// The dialog tenant's default models (its owner row), never the
	// requesting user's (D15 option A).
	if answer.TenantDefaults == nil {
		return nil, errors.New("fork chat: tenant default models are not configured")
	}
	defaults, err := answer.TenantDefaults(ctx, in.dialog.TenantID)
	if err != nil {
		return nil, fmt.Errorf("fork chat: tenant default models: %w", err)
	}
	message, err := encodeNumbers(append(stored, question))
	if err != nil {
		return nil, err
	}
	referenceJSON, err := encodeNumbers(reference)
	if err != nil {
		return nil, err
	}
	updates := map[string]interface{}{"history_update": dao.ConversationHistoryUpdate{Message: question}}
	if err := s.chatSessionDAO.UpdateByID(ctx, dao.DB, session.ID, updates); err != nil {
		return nil, err
	}
	name := ""
	if session.Name != nil {
		name = *session.Name
	}
	frame := &forkanswer.AnswerFrame{Type: "answer", RequestID: forkRequestID(), Token: token, ChatID: in.chatID,
		SessionID: session.ID, MessageID: in.messageID, TenantIDs: tenantIDs, KBs: kbs,
		Conversation: forkanswer.Conversation{ID: session.ID, DialogID: in.chatID, Name: name, UserID: in.userID,
			Message: message, Reference: referenceJSON},
		Request: in.body, TenantDefaults: forkanswer.TenantDefaultsOf(in.dialog.TenantID, defaults),
		DialogColumns: forkanswer.DialogColumnsOf(in.dialogColumns)}
	return s.forkRelay(ctx, in, forkTurnState{answer: answer, token: token, frame: frame, session: session})
}

// forkHistory is the stored conversation as the fork's conversation row holds
// it: the messages, and the reference list, one entry per answered turn in
// order. The references live on the assistant messages themselves
// (migrateConversationReferences: the assistant messages after the first
// question, in order); the messages the fork sees carry none.
func (s *ChatSessionService) forkHistory(ctx context.Context, sessionID string) (messages, references []interface{}, err error) {
	row, err := s.chatSessionDAO.GetByID(ctx, dao.DB, sessionID, dao.ConversationHistoryOptions{IncludeReference: true})
	if err != nil {
		return nil, nil, fmt.Errorf("fork chat: stored conversation: %w", err)
	}
	if messages, err = decodeNumberList(row.Message); err != nil {
		return nil, nil, fmt.Errorf("fork chat: stored message: %w", err)
	}
	references = []interface{}{}
	asked := false
	for _, item := range messages {
		message, _ := item.(map[string]interface{})
		if message == nil {
			continue
		}
		reference, has := message["reference"]
		delete(message, "reference")
		switch stringValue(message["role"]) {
		case "user":
			asked = true
		case "assistant":
			if asked && has && reference != nil {
				references = append(references, reference)
			}
		}
	}
	return messages, references, nil
}

// forkLabError is a route helper's refusal as the chat path's LabError; any
// other error passes through.
func forkLabError(err error) error {
	if code, ok := route.RefusalCode(err); ok {
		return forkanswer.Refuse(code)
	}
	return err
}

func forkRequestID() string {
	raw := make([]byte, 12)
	_, _ = rand.Read(raw)
	return "a-" + hex.EncodeToString(raw)
}

// forkQuestion is the turn's question as the fork path stores and sends it:
// the body's last message, or {"role": "user", "content": question[, "files"]}
// when a question is given or messages are absent (the normalizer's rule),
// with the normalizer's id and the receipt time, decoded with UseNumber so an
// integer keeps its digits (review r1 #5).
func forkQuestion(body map[string]interface{}, messageID string, receivedAt float64) map[string]interface{} {
	question := forkQuestionText(body)
	messages, _ := body["messages"].([]interface{})
	var message map[string]interface{}
	if question != "" || len(messages) == 0 {
		message = map[string]interface{}{"role": "user", "content": question}
		if files, ok := body["files"].([]interface{}); ok && len(files) > 0 {
			message["files"] = files
		}
	} else {
		last, _ := messages[len(messages)-1].(map[string]interface{})
		message = make(map[string]interface{}, len(last)+2)
		for k, v := range last {
			message[k] = v
		}
	}
	message["id"] = messageID
	message["created_at"] = receivedAt
	return message
}

func forkQuestionText(body map[string]interface{}) string {
	if question, _ := body["question"].(string); question != "" {
		return question
	}
	query, _ := body["query"].(string)
	return query
}

// forkRefusals is W0 §6 as amended (w2d_design.md §4.2 B2) on the client's
// body, the dialog and the rows' fork parser_config, in the design's order;
// nil when the turn is served. Every trigger is the fork's effective value
// (dialog config, body key, dataset row, last message), not a body key alone.
func forkRefusals(body map[string]interface{}, dialog *entity.Chat, rows []route.Knowledgebase, configs map[string]*pyvalue.Dict, stream bool) *forkanswer.LabError {
	if lab := forkMessagesRefusal(body); lab != nil {
		return lab
	}
	// The worker reads `stream` by truth value (canonical_answer.py
	// stream_mode: bool(request.get("stream", True))) while the handler's
	// typed bind streams on null; a body whose flag the two read differently
	// is refused rather than answered in a mode the client did not ask for.
	if value, ok := body["stream"]; ok && pyTruthy(value) != stream {
		return forkanswer.Refuse(forkanswer.RefuseStreamFlag)
	}
	if body["messages"] != nil && forkQuestionText(body) != "" {
		return forkanswer.Refuse(forkanswer.RefuseQuestionAndMessages)
	}
	if !forkBoolFlag(body, true, "store_history_messages", "store_history") {
		return forkanswer.Refuse(forkanswer.RefuseNoStoreHistory)
	}
	if forkBoolFlag(body, false, "pass_all_history_messages", "pass_all_history") {
		return forkanswer.Refuse(forkanswer.RefusePassAllHistory)
	}
	if pyTruthy(body["llm_id"]) {
		return forkanswer.Refuse(forkanswer.RefuseChatModelOverride)
	}
	// RC-258 (operator decision 2026-11-23: refuse): the worker passes the body
	// as **req to async_chat, which binds a client's tools and toolcall_session
	// to the chat model. Either key present, whatever its value, is refused.
	for _, key := range []string{"tools", "toolcall_session"} {
		if _, ok := body[key]; ok {
			return forkanswer.Refuse(forkanswer.RefuseClientTools)
		}
	}
	promptConfig := map[string]interface{}(dialog.PromptConfig)
	if pyTruthy(promptConfig["tts"]) {
		return forkanswer.Refuse(forkanswer.RefuseTTS)
	}
	if pyTruthy(promptConfig["use_kg"]) {
		return forkanswer.Refuse(forkanswer.RefuseUseKG)
	}
	if forkRowFlag(rows, configs, "field_map") {
		return forkanswer.Refuse(forkanswer.RefuseSQLRetrieval)
	}
	// _should_use_web_search(prompt_config, request.internet): a provider the
	// fork knows and the request's flag normalising to true.
	if forkHasWebSearchProvider(promptConfig) {
		if flag := normalizeInternetFlag(plainNumber(body["internet"])); flag != nil && *flag {
			return forkanswer.Refuse(forkanswer.RefuseWebSearch)
		}
	}
	// reasoning: the body key present and truthy ("0" included, W0 v2 §6),
	// else the dialog's prompt_config.reasoning truthy and not 0 / "0".
	if value, ok := body["reasoning"]; ok {
		if pyTruthy(value) {
			return forkanswer.Refuse(forkanswer.RefuseReasoning)
		}
	} else if value := promptConfig["reasoning"]; pyTruthy(value) && strings.TrimSpace(fmt.Sprint(value)) != "0" {
		return forkanswer.Refuse(forkanswer.RefuseReasoning)
	}
	if pyTruthy(promptConfig["keyword"]) {
		return forkanswer.Refuse(forkanswer.RefuseKeyword)
	}
	if pyTruthy(promptConfig["cross_languages"]) {
		return forkanswer.Refuse(forkanswer.RefuseCrossLanguages)
	}
	if pyTruthy(promptConfig["toc_enhance"]) {
		return forkanswer.Refuse(forkanswer.RefuseTocEnhance)
	}
	if forkRowFlag(rows, configs, "tag_kb_ids") {
		return forkanswer.Refuse(forkanswer.RefuseTagKBs)
	}
	if forkAttachments(body) {
		return forkanswer.Refuse(forkanswer.RefuseAttachments)
	}
	llmSetting := map[string]interface{}(dialog.LLMSetting)
	if pyTruthy(llmSetting["vision_rerank_id"]) || pyTruthy(llmSetting["tenant_vision_rerank_id"]) {
		return forkanswer.Refuse(forkanswer.RefuseVisionRerank)
	}
	// The dialog's meta_data_filter: auto and semi_auto call the chat model
	// (gen_meta_filter); manual is served through the gateway (W2c D2).
	if dialog.MetaDataFilter != nil {
		if method, _ := (*dialog.MetaDataFilter)["method"].(string); method == "auto" || method == "semi_auto" {
			return forkanswer.Refuse(forkanswer.RefuseMetaFilterAuto)
		}
	}
	if forkRowFlag(rows, configs, "visual_graph_harvest") {
		return forkanswer.Refuse(forkanswer.RefuseVisualGraphHarvest)
	}
	return nil
}

// forkHasWebSearchProvider is the fork's has_web_search_provider
// (rag/utils/web_search_conn.py): You.com needs no key; tavily (the default),
// querit and serply need their key; every other provider is unknown to the
// fork.
func forkHasWebSearchProvider(promptConfig map[string]interface{}) bool {
	if len(promptConfig) == 0 {
		return false
	}
	provider := "tavily"
	if value, ok := promptConfig["web_search_provider"]; ok {
		provider, _ = value.(string)
	}
	switch provider {
	case "youcom":
		return true
	case "tavily", "querit", "serply":
		key, _ := promptConfig[provider+"_api_key"].(string)
		return strings.TrimSpace(key) != ""
	}
	return false
}

// forkMessagesRefusal is the fork's per-item check of `messages`
// (chat_api.py _normalize_completion_messages): every item an object with
// `role` and `content`, with the fork's texts.
func forkMessagesRefusal(body map[string]interface{}) *forkanswer.LabError {
	raw, ok := body["messages"]
	if !ok || raw == nil {
		return nil
	}
	messages, isList := raw.([]interface{})
	if !isList || len(messages) == 0 {
		return forkanswer.RefuseWith(forkanswer.RefuseInvalidMessages, "`messages` must be a non-empty list.")
	}
	for _, item := range messages {
		message, isObject := item.(map[string]interface{})
		if !isObject {
			return forkanswer.RefuseWith(forkanswer.RefuseInvalidMessages, "Every item in `messages` must be an object.")
		}
		if _, hasRole := message["role"]; !hasRole {
			return forkanswer.RefuseWith(forkanswer.RefuseInvalidMessages, "Every item in `messages` must include `role` and `content`.")
		}
		if _, hasContent := message["content"]; !hasContent {
			return forkanswer.RefuseWith(forkanswer.RefuseInvalidMessages, "Every item in `messages` must include `role` and `content`.")
		}
	}
	return nil
}

// forkAttachments reports the files the fork would attach: the last
// message's `files`, or the body's `files` when the question builds the
// message (get_files_content, _normalize_completion_messages).
func forkAttachments(body map[string]interface{}) bool {
	if messages, ok := body["messages"].([]interface{}); ok && len(messages) > 0 {
		last, _ := messages[len(messages)-1].(map[string]interface{})
		return pyTruthy(last["files"])
	}
	return pyTruthy(body["files"])
}

// forkRowFlag reports a dataset whose fork parser_config has key truthy.
func forkRowFlag(rows []route.Knowledgebase, configs map[string]*pyvalue.Dict, key string) bool {
	for i := range rows {
		if value, _ := configs[rows[i].ID].Get(key); pyvalue.Truthy(value) {
			return true
		}
	}
	return false
}

// forkBoolFlag is the fork's _get_bool_request_flag (chat_api.py:423-431):
// the first name present decides; a string is true only for 1/true/yes/on,
// anything else by its truthiness.
func forkBoolFlag(body map[string]interface{}, fallback bool, names ...string) bool {
	for _, name := range names {
		value, ok := body[name]
		if !ok {
			continue
		}
		if text, isText := value.(string); isText {
			switch strings.ToLower(strings.TrimSpace(text)) {
			case "1", "true", "yes", "on":
				return true
			}
			return false
		}
		return pyTruthy(value)
	}
	return fallback
}

// pyTruthy is bool() of a value decoded with UseNumber (json.Number) or by
// the entity layer (float64).
func pyTruthy(v interface{}) bool {
	switch x := v.(type) {
	case nil:
		return false
	case bool:
		return x
	case string:
		return x != ""
	case json.Number:
		f, err := x.Float64()
		return err != nil || f != 0
	case float64:
		return x != 0
	case int:
		return x != 0
	case int64:
		return x != 0
	case []interface{}:
		return len(x) > 0
	case map[string]interface{}:
		return len(x) > 0
	}
	return true
}

// plainNumber is a UseNumber value as the float64 decode would give it, for
// helpers written for the handler's decode.
func plainNumber(v interface{}) interface{} {
	if n, ok := v.(json.Number); ok {
		if f, err := n.Float64(); err == nil {
			return f
		}
	}
	return v
}

// decodeNumbers decodes JSON with UseNumber: integers keep their digits.
func decodeNumbers(raw []byte) (interface{}, error) {
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.UseNumber()
	var value interface{}
	if err := decoder.Decode(&value); err != nil {
		return nil, err
	}
	return value, nil
}

// decodeNumberList is a stored list column decoded with UseNumber; empty or
// null is an empty list.
func decodeNumberList(raw json.RawMessage) ([]interface{}, error) {
	if len(bytes.TrimSpace(raw)) == 0 {
		return []interface{}{}, nil
	}
	value, err := decodeNumbers(raw)
	if err != nil {
		return nil, err
	}
	if value == nil {
		return []interface{}{}, nil
	}
	list, ok := value.([]interface{})
	if !ok {
		return nil, errors.New("not a list")
	}
	return list, nil
}

// encodeNumbers marshals a UseNumber value: digits as decoded, strings not
// HTML-escaped (the worker's json.loads sees the stored text).
func encodeNumbers(value interface{}) (json.RawMessage, error) {
	var buf bytes.Buffer
	encoder := json.NewEncoder(&buf)
	encoder.SetEscapeHTML(false)
	if err := encoder.Encode(value); err != nil {
		return nil, err
	}
	return json.RawMessage(bytes.TrimSuffix(buf.Bytes(), []byte("\n"))), nil
}
