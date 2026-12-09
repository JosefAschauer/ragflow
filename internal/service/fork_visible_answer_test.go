//
//  Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
//
//  Licensed under the Apache License, Version 2.0 (the "License");
//  you may not use this file except in compliance with the License.
//  You may obtain a copy of the License at
//
//      http://www.apache.org/licenses/LICENSE-2.0
//
//  Unless required by applicable law or agreed to in writing, software
//  distributed under the License is distributed on an "AS IS" BASIS,
//  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
//  See the License for the specific language governing permissions and
//  limitations under the License.
//

package service

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/gin-gonic/gin"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	modelModule "ragflow/internal/entity/models"
	"ragflow/internal/permission"
)

// The pins below drive each final-answer site with the input shapes of the
// fork's visible form (S0 "A", S1 "<think>T</think>A", S2 "<think>T</think>",
// S6 "T</think>A", S8 "A<think>T</think>"). Every expected final is the fork's
// _extract_visible_answer / _remove_reasoning_content output for that raw text
// (see TestForkVisibleAnswer and TestRemoveReasoningContent).

// scriptedStep is one sender call of a streaming model: answer text, reasoning
// text, or both.
type scriptedStep struct {
	answer, reason string
}

// scriptedChatDriver stands in for a provider: the stream replays its steps,
// the one-shot call returns its reply. It never sends tool calls.
type scriptedChatDriver struct {
	*modelModule.DummyModel
	stream []scriptedStep
	reply  modelModule.ChatResponse
}

func (d *scriptedChatDriver) ChatStreamlyWithSender(ctx context.Context, modelName string, messages []modelModule.Message, apiConfig *modelModule.APIConfig, modelConfig *modelModule.ChatConfig, modelUsage *common.ModelUsage, sender func(*string, *string) error) error {
	for _, step := range d.stream {
		var answer, reason *string
		if step.answer != "" {
			text := step.answer
			answer = &text
		}
		if step.reason != "" {
			text := step.reason
			reason = &text
		}
		if err := sender(answer, reason); err != nil {
			return err
		}
	}
	return nil
}

func (d *scriptedChatDriver) ChatWithMessages(ctx context.Context, modelName string, messages []modelModule.Message, apiConfig *modelModule.APIConfig, chatModelConfig *modelModule.ChatConfig, modelUsage *common.ModelUsage) (*modelModule.ChatResponse, error) {
	reply := d.reply
	return &reply, nil
}

// recordingToolSession is the injected tool session that binds the tool path;
// the scripted model never calls a tool.
type recordingToolSession struct{}

func (recordingToolSession) ToolCall(name string, arguments map[string]interface{}) (string, error) {
	return "", nil
}

// scriptedChatFixture seeds the tenant's chat model with the scripted driver
// in place of the provider's. With a dataset the turn runs the retrieval
// pipeline (AsyncChat's own final), without one the solo path.
func scriptedChatFixture(t *testing.T, driver *scriptedChatDriver, withDataset bool) (*entity.Chat, context.Context) {
	t.Helper()
	db := setupChatPipelineVisionTestDB(t)
	seedChatPipelineVisionTenant(t, db, "glm-4-flash@ZHIPU-AI")
	if err := db.AutoMigrate(&entity.Knowledgebase{}, &entity.ForkDatasetProfile{}, &entity.Chat{}); err != nil {
		t.Fatal(err)
	}
	provider := dao.GetModelProviderManager().FindProvider(modelModule.CatalogProviderName("ZHIPU-AI"))
	if provider == nil {
		t.Fatal("ZHIPU-AI provider is not configured")
	}
	driver.DummyModel = modelModule.NewDummyModel(nil, modelModule.URLSuffix{})
	original := provider.ModelDriver
	provider.ModelDriver = driver
	t.Cleanup(func() { provider.ModelDriver = original })

	chat := dialForTest("glm-4-flash@ZHIPU-AI")
	if withDataset {
		if err := db.Create(&entity.Knowledgebase{ID: "kb-1", TenantID: "tenant-1", CreatedBy: "user-1", Name: "Knowledge"}).Error; err != nil {
			t.Fatal(err)
		}
		chat.KBIDs = entity.JSONSlice{"kb-1"}
	}
	return chat, serviceTestContext(t, "user-1", "tenant-1")
}

// runScriptedTurn runs one AsyncChat turn and returns its final result.
func runScriptedTurn(t *testing.T, chat *entity.Chat, ctx context.Context, stream bool, kwargs map[string]interface{}) AsyncChatResult {
	t.Helper()
	results, err := NewChatPipelineService().AsyncChat(ctx, chat,
		[]map[string]interface{}{{"role": "user", "content": "Question"}}, stream, kwargs)
	if err != nil {
		t.Fatal(err)
	}
	var final AsyncChatResult
	finals := 0
	for result := range results {
		if result.Final {
			final = result
			finals++
		}
	}
	if finals != 1 {
		t.Fatalf("got %d final results, want 1", finals)
	}
	return final
}

func toolKwargs() map[string]interface{} {
	return map[string]interface{}{
		"toolcall_session": recordingToolSession{},
		"tools":            []map[string]interface{}{{"type": "function", "function": map[string]interface{}{"name": "noop", "parameters": map[string]interface{}{"type": "object"}}}},
	}
}

// P-U2a / P-U2b: the stream final of the retrieval pipeline is the fork form
// of the raw model text, on the plain path (reasoning channel, inline tags)
// and on the tool path, whose raw text is the tool callback's accumulation.
func TestAsyncChatStreamFinalIsForkVisibleForm(t *testing.T) {
	for _, tc := range []struct {
		name   string
		stream []scriptedStep
		tools  bool
		want   string
	}{
		{name: "S1 reasoning channel", stream: []scriptedStep{{reason: "T"}, {answer: "A"}}, want: "<think>T</think>\n\nA"},
		{name: "S1 inline tags", stream: []scriptedStep{{answer: "<think>T</think>A"}}, want: "<think>T</think>\n\nA"},
		{name: "S7 pipe table", stream: []scriptedStep{{reason: "T"}, {answer: "| a | b |"}}, want: "<think>T</think>\n\n| a | b |"},
		{name: "S0 plain", stream: []scriptedStep{{answer: "A"}}, want: "A"},
		{name: "S1 tool path", stream: []scriptedStep{{reason: "T"}, {answer: "A"}}, tools: true, want: "<think>T</think>\n\nA"},
		{name: "S0 tool path", stream: []scriptedStep{{answer: "A"}}, tools: true, want: "A"},
		{name: "C1 delta starting with the text so far", stream: []scriptedStep{{answer: "The"}, {answer: "There"}}, want: "TheThere"},
		{name: "C2 repeated delta", stream: []scriptedStep{{answer: "1"}, {answer: "1"}}, want: "11"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			chat, ctx := scriptedChatFixture(t, &scriptedChatDriver{stream: tc.stream}, true)
			kwargs := map[string]interface{}{}
			if tc.tools {
				kwargs = toolKwargs()
			}
			final := runScriptedTurn(t, chat, ctx, true, kwargs)
			if final.Answer != tc.want {
				t.Fatalf("stream final = %q, want %q", final.Answer, tc.want)
			}
			// RC-356: the decorated final replaces the stored turn.
			if !final.AnswerIsAuthoritative {
				t.Fatal("retrieval stream final is not authoritative")
			}
		})
	}
}

// S1-F2: the tool loop sends <think>, each reasoning delta, </think> and each
// answer delta as separate calls of the stream callback, so the think state
// must outlive one call. The streamed (non-final) results carry the reasoning
// as Reasoning and the answer as Answer, with one start and one end marker.
func TestAsyncChatToolStreamRoutesReasoningAcrossDeltas(t *testing.T) {
	chat, ctx := scriptedChatFixture(t, &scriptedChatDriver{stream: []scriptedStep{
		{reason: "T1"}, {reason: "T2"}, {answer: "A"},
	}}, true)
	results, err := NewChatPipelineService().AsyncChat(ctx, chat,
		[]map[string]interface{}{{"role": "user", "content": "Question"}}, true, toolKwargs())
	if err != nil {
		t.Fatal(err)
	}
	var reasoning, answer strings.Builder
	starts, ends, finals := 0, 0, 0
	for result := range results {
		if result.Final {
			finals++
			continue
		}
		reasoning.WriteString(result.Reasoning)
		answer.WriteString(result.Answer)
		if result.StartToThink {
			starts++
		}
		if result.EndToThink {
			ends++
		}
	}
	if finals != 1 {
		t.Fatalf("got %d final results, want 1", finals)
	}
	if reasoning.String() != "T1T2" || answer.String() != "A" {
		t.Fatalf("streamed reasoning %q, answer %q; want %q and %q", reasoning.String(), answer.String(), "T1T2", "A")
	}
	if starts != 1 || ends != 1 {
		t.Fatalf("start markers %d, end markers %d; want one each", starts, ends)
	}
}

// P-U2a citation cells: with exactly one </think> only the body is decorated,
// so a marker in the reasoning cites nothing (the fork's decorate_answer split,
// dialog_service.py:3595-3599, and its body-only citations, :3625,3629); with
// none or several closers the whole text is decorated.
func TestDecorateStreamFinalCitesTheBodyOnly(t *testing.T) {
	newKBInfos := func() map[string]interface{} {
		return map[string]interface{}{
			"chunks": []map[string]interface{}{
				{"chunk_id": "c0", "content_with_weight": "first", "doc_id": "d0"},
				{"chunk_id": "c1", "content_with_weight": "second", "doc_id": "d1"},
			},
			"doc_aggs": []interface{}{
				map[string]interface{}{"doc_id": "d0", "doc_name": "zero.txt"},
				map[string]interface{}{"doc_id": "d1", "doc_name": "one.txt"},
			},
		}
	}
	for _, tc := range []struct {
		name     string
		raw      string
		answer   string
		noQuote  bool
		wantDocs []string
	}{
		{
			name:     "one closer: reasoning marker cites nothing",
			raw:      "<think>R [ID:0]</think>body [ID:1]",
			answer:   "<think>R [ID:0]</think>\n\nbody [ID:1]",
			wantDocs: []string{"d1"},
		},
		{
			name:     "several closers: the whole text is decorated",
			raw:      "<think>R [ID:0]</think>X<think>S</think>body [ID:1]",
			answer:   "<think>R [ID:0]XS</think>\n\nbody [ID:1]",
			wantDocs: []string{"d0", "d1"},
		},
		{
			name:     "no closer: the whole text is decorated",
			raw:      "<think>R [ID:0] body [ID:1]",
			answer:   "R [ID:0] body [ID:1]",
			wantDocs: []string{"d0", "d1"},
		},
		{
			// Citations off: the body loses its markers, the think part is
			// returned untouched, as the fork's think + answer
			// (dialog_service.py:4171); no doc_aggs ship without citations.
			name:    "quote off: the think part keeps its marker",
			raw:     "<think>R [ID:0]</think>A",
			answer:  "<think>R [ID:0]</think>\n\nA",
			noQuote: true,
		},
	} {
		t.Run(tc.name, func(t *testing.T) {
			s := &ChatPipelineService{}
			timer, _ := newTimerAndPrompt()
			kbinfos := newKBInfos()
			final := decorateStreamFinal(tc.raw, func(body string) AsyncChatResult {
				return s.decorateAnswer(t.Context(), body, kbinfos, "system prompt", []string{"q"}, 0, timer,
					nil, 0.0, !tc.noQuote, nil, "", nil, "", nil, nil, true)
			})
			if final.Answer != tc.answer {
				t.Fatalf("final answer = %q, want %q", final.Answer, tc.answer)
			}
			aggs, _ := final.Reference["doc_aggs"].([]interface{})
			var docs []string
			for _, agg := range aggs {
				docs = append(docs, agg.(map[string]interface{})["doc_id"].(string))
			}
			if strings.Join(docs, ",") != strings.Join(tc.wantDocs, ",") {
				t.Fatalf("doc_aggs = %v, want %v", docs, tc.wantDocs)
			}
		})
	}
}

// P-U3: the solo stream final is the fork form of the parser's raw text; an
// answer that leads its think block yields the fork form, not the tagged raw text.
func TestAsyncChatSoloStreamFinalIsForkVisibleForm(t *testing.T) {
	for _, tc := range []struct {
		name   string
		stream []scriptedStep
		want   string
	}{
		{name: "S1 reasoning channel", stream: []scriptedStep{{reason: "T"}, {answer: "A"}}, want: "<think>T</think>\n\nA"},
		{name: "S1 inline tags", stream: []scriptedStep{{answer: "<think>T</think>A"}}, want: "<think>T</think>\n\nA"},
		{name: "S2 reasoning only", stream: []scriptedStep{{answer: "<think>T</think>"}}, want: "<think>T</think>\n\n"},
		{name: "S8 trailing block", stream: []scriptedStep{{answer: "A<think>T</think>"}}, want: "<think>AT</think>\n\n"},
		{name: "C1 delta starting with the text so far", stream: []scriptedStep{{answer: "The"}, {answer: "There"}}, want: "TheThere"},
		{name: "C2 repeated delta", stream: []scriptedStep{{answer: "1"}, {answer: "1"}}, want: "11"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			chat, ctx := scriptedChatFixture(t, &scriptedChatDriver{stream: tc.stream}, false)
			final := runScriptedTurn(t, chat, ctx, true, nil)
			if final.Answer != tc.want {
				t.Fatalf("solo stream final = %q, want %q", final.Answer, tc.want)
			}
			// RC-356: the fork's solo stream has no final, so the stored turn
			// stays the accumulated deltas.
			if final.AnswerIsAuthoritative {
				t.Fatal("solo stream final is authoritative")
			}
		})
	}
}

// P-U7: the non-stream tool loop's answer drops its reasoning as the fork's
// _remove_reasoning_content does, which keeps a stray closer whole.
func TestAsyncChatNonStreamToolAnswerDropsReasoning(t *testing.T) {
	for _, tc := range []struct {
		name   string
		answer string
		reason string
		want   string
	}{
		{name: "S1 reasoning", answer: "A", reason: "T", want: "A"},
		{name: "S6 stray closer kept whole", answer: "T</think>A", want: "T</think>A"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			driver := &scriptedChatDriver{}
			driver.reply.Answer = &tc.answer
			if tc.reason != "" {
				driver.reply.ReasonContent = &tc.reason
			}
			chat, ctx := scriptedChatFixture(t, driver, true)
			final := runScriptedTurn(t, chat, ctx, false, toolKwargs())
			if final.Answer != tc.want {
				t.Fatalf("non-stream tool final = %q, want %q", final.Answer, tc.want)
			}
		})
	}
}

// runSessionTurn runs one ChatCompletions turn over a fake pipeline and returns
// the answer events (stream), the reply (non-stream) and the stored messages.
func runSessionTurn(t *testing.T, legacy, stream bool, results ...AsyncChatResult) ([]streamAudioEvent, map[string]interface{}, []map[string]interface{}) {
	t.Helper()
	store := newFakeSessionStore()
	store.sessions["session-1"] = &entity.ChatSession{
		ID: "session-1", DialogID: "dialog-1", UserID: strPtr("user-1"),
		Message: json.RawMessage(`[{"role":"assistant","content":"Welcome!"}]`),
	}
	store.dialogs["dialog-1"] = &entity.Chat{ID: "dialog-1", TenantID: "tenant-owner", LLMID: "chat@factory",
		LLMSetting: entity.JSONMap{}, PromptConfig: entity.JSONMap{"parameters": []interface{}{}}}
	store.dialogExists["tenant-owner|dialog-1"] = true
	svc := &ChatSessionService{chatSessionDAO: store, permissionChecker: store,
		pipeline: &fakePipeline{resultChan: makeResultChan(results...)}}
	streamChan := make(chan string, len(results)+4)
	reply, err := svc.ChatCompletions(permission.WithIdentity(t.Context(), "user-1", permission.TenantIDFromContext(t.Context())),
		"dialog-1", "session-1", []map[string]interface{}{{"role": "user", "content": "question"}},
		"", nil, "", nil, nil, legacy, stream, streamChan, nil)
	if err != nil {
		t.Fatalf("ChatCompletions failed: %v", err)
	}
	close(streamChan)
	var events []streamAudioEvent
	for raw := range streamChan {
		payload := strings.TrimSpace(strings.TrimPrefix(strings.TrimSpace(raw), "data:"))
		var wrapper map[string]interface{}
		if err := json.Unmarshal([]byte(payload), &wrapper); err != nil {
			t.Fatalf("parse SSE payload %q: %v", payload, err)
		}
		if data, ok := wrapper["data"].(map[string]interface{}); ok {
			events = append(events, streamAudioEvent{raw: raw, data: data})
		}
	}
	return events, reply, parseMessages(store.sessions["session-1"].Message)
}

// storedAssistant returns the content of the turn's stored answer, or "" and
// false when the turn was not saved (only the welcome message is assistant).
func storedAssistant(messages []map[string]interface{}) (string, bool) {
	var contents []string
	for _, message := range messages {
		if stringValue(message["role"]) == "assistant" {
			contents = append(contents, stringValue(message["content"]))
		}
	}
	if len(contents) < 2 {
		return "", false
	}
	return contents[len(contents)-1], true
}

// P-U4: error classification reads the answer without its reasoning
// (RemoveReasoningContent) at every final-answer site: reasoning that quotes
// the error marker leaves a good turn good (final frame, audio, saved), and an
// error reply that contains </think> stays an error (no final frame, not saved).
func TestChatCompletionsErrorMarkerReadsTheBody(t *testing.T) {
	const quoting = "<think>the tool said **ERROR** once</think>\n\nA"
	const errorReply = "**ERROR**: x</think>y"
	const errorReplyBlock = "**ERROR**: <think>x</think>y"
	audio := "fffb9002"
	for _, tc := range []struct {
		name       string
		legacy     bool
		stream     bool
		answer     string
		wantFailed bool
	}{
		{name: "native stream, reasoning quotes the marker", stream: true, answer: quoting},
		{name: "legacy stream, reasoning quotes the marker", stream: true, legacy: true, answer: quoting},
		{name: "non-stream, reasoning quotes the marker", answer: quoting},
		{name: "native stream, error reply with a closer", stream: true, answer: errorReply, wantFailed: true},
		{name: "legacy stream, error reply with a closer", stream: true, legacy: true, answer: errorReply, wantFailed: true},
		{name: "non-stream, error reply with a closer", answer: errorReply, wantFailed: true},
		{name: "native stream, error reply with a think block", stream: true, answer: errorReplyBlock, wantFailed: true},
		{name: "non-stream, error reply with a think block", answer: errorReplyBlock, wantFailed: true},
	} {
		t.Run(tc.name, func(t *testing.T) {
			events, reply, stored := runSessionTurn(t, tc.legacy, tc.stream,
				AsyncChatResult{Answer: tc.answer, AudioBinary: audio, Final: true})
			content, saved := storedAssistant(stored)
			if saved == tc.wantFailed {
				t.Fatalf("turn saved = %v (content %q), want %v", saved, content, !tc.wantFailed)
			}
			if !tc.stream {
				want := "A"
				if tc.wantFailed {
					want = tc.answer
				}
				if got := stringValue(reply["answer"]); got != want {
					t.Fatalf("non-stream answer = %q, want %q", got, want)
				}
				return
			}
			// The turn has no deltas, so every non-final frame is an error frame.
			var finals, errorFrames int
			for _, event := range events {
				if event.data["final"] == true {
					finals++
					if !tc.wantFailed && tc.legacy && event.data["audio_binary"] == nil {
						t.Fatalf("legacy closing frame lost its audio: %s", event.raw)
					}
				} else {
					errorFrames++
				}
			}
			wantErrorFrames, wantFinals := 0, 1
			if tc.wantFailed {
				wantErrorFrames = 1
				if !tc.legacy {
					wantFinals = 0
				}
			}
			if errorFrames != wantErrorFrames || finals != wantFinals {
				t.Fatalf("error frames %d, final frames %d; want %d, %d", errorFrames, finals, wantErrorFrames, wantFinals)
			}
		})
	}
}

// RC-356: the stream writer stores an authoritative non-empty final (the
// retrieval final carries the citation markers the deltas lack), and the
// accumulated deltas otherwise: an unflagged final (solo) or an empty one, as
// the fork's structure_answer keeps the accumulated content when the final
// answer is empty. One store block serves the native and the legacy stream.
func TestChatCompletionsStreamStoresAuthoritativeFinal(t *testing.T) {
	deltas := []AsyncChatResult{
		{StartToThink: true},
		{Reasoning: "T"},
		{EndToThink: true, Answer: "A"},
	}
	const streamed = "<think>T</think>A"
	for _, tc := range []struct {
		name  string
		final AsyncChatResult
		want  string
	}{
		{name: "authoritative final", final: AsyncChatResult{Answer: "<think>T</think>\n\nA [ID:0]", AnswerIsAuthoritative: true, Final: true}, want: "<think>T</think>\n\nA [ID:0]"},
		{name: "unflagged final", final: AsyncChatResult{Answer: "<think>T</think>\n\nA", Final: true}, want: streamed},
		{name: "authoritative empty final", final: AsyncChatResult{AnswerIsAuthoritative: true, Final: true}, want: streamed},
		// No deltas (SQL path): the unflagged final is the stored turn.
		{name: "final only", final: AsyncChatResult{Answer: "S [ID:0]", Final: true}, want: "S [ID:0]"},
	} {
		for _, legacy := range []bool{false, true} {
			t.Run(fmt.Sprintf("%s/legacy=%t", tc.name, legacy), func(t *testing.T) {
				results := append([]AsyncChatResult{}, deltas...)
				if tc.name == "final only" {
					results = nil
				}
				events, _, stored := runSessionTurn(t, legacy, true, append(results, tc.final)...)
				if content, saved := storedAssistant(stored); !saved || content != tc.want {
					t.Fatalf("stored answer = %q (saved %v), want %q", content, saved, tc.want)
				}
				if !legacy {
					return
				}
				// The legacy closing frame falls back to the visible form of
				// the streamed text when the final answer is empty.
				wantClosing := tc.final.Answer
				if wantClosing == "" {
					wantClosing = ForkVisibleAnswer(streamed)
				}
				last := events[len(events)-1].data
				if last["final"] != true || last["answer"] != wantClosing {
					t.Fatalf("legacy closing frame = %v, want final answer %q", last, wantClosing)
				}
			})
		}
	}
}

// P-U8 native non-stream: the reply and the stored turn carry the answer
// without its reasoning, authoritative or not (the fork's non-stream route,
// chat_api.py:1919-1922, over the bundle-stripped answer).
func TestChatCompletionsNonStreamAnswerDropsReasoning(t *testing.T) {
	for _, tc := range []struct {
		name          string
		authoritative bool
	}{
		{name: "authoritative", authoritative: true},
		{name: "regular"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			_, reply, stored := runSessionTurn(t, false, false,
				AsyncChatResult{Answer: "<think>R</think>\n\nA", AnswerIsAuthoritative: tc.authoritative, Final: true})
			if got := stringValue(reply["answer"]); got != "A" {
				t.Fatalf("non-stream answer = %q, want %q", got, "A")
			}
			if content, saved := storedAssistant(stored); !saved || content != "A" {
				t.Fatalf("stored answer = %q (saved %v), want %q", content, saved, "A")
			}
		})
	}
}

// P-U5: the Ask final is the fork form of the parser's raw text
// (dialog_service.py:5253, last_state.full_text). A reasoning-only answer keeps
// its think block (the fork's markdown normalizer would also strip the trailing
// blank line; Go never ran it). A short stray closer keeps reasoning and
// answer apart. C1/C2 (RC-369, invariant 294): every chunk is a delta, so a
// chunk that starts with the text so far is appended whole.
func TestAskServiceFinalIsForkVisibleForm(t *testing.T) {
	for _, tc := range []struct {
		name   string
		chunks []string
		want   string
	}{
		{name: "S1 tagged chunks", chunks: []string{"<think>", "T", "</think>", "A"}, want: "<think>T</think>\n\nA"},
		{name: "S2 reasoning only", chunks: []string{"<think>T</think>"}, want: "<think>T</think>\n\n"},
		{name: "S6 short stray closer", chunks: []string{"T</think>A"}, want: "<think>T</think>\n\nA"},
		{name: "C1 delta starting with the text so far", chunks: []string{"The", "There"}, want: "TheThere"},
		{name: "C2 repeated delta", chunks: []string{"1", "1"}, want: "11"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			ret := &fakeRetriever{result: &RetrievalTestResponse{
				Chunks:  []map[string]interface{}{{"id": "c1", "content_with_weight": "chunk", "docnm_kwd": "Doc", "kb_id": "kb1", "doc_id": "d1"}},
				DocAggs: []map[string]interface{}{},
			}}
			deltas := collect(NewAskService(ret, nil, 0, 0).Stream(t.Context(), &fakeStreamLLM{chunks: tc.chunks}, "test", []string{"kb1"}))
			var finals []string
			for _, d := range deltas {
				if d.Kind == AskDeltaError {
					t.Fatalf("unexpected error delta %q", d.Value)
				}
				if d.Kind == AskDeltaFinal {
					finals = append(finals, d.Value)
				}
			}
			if len(finals) != 1 || finals[0] != tc.want {
				t.Fatalf("Ask finals = %q, want [%q]", finals, tc.want)
			}
		})
	}
}

// P-U6: the agent's final carries its reasoning in the fork form: reasoning
// trimmed, a blank line, the answer; without reasoning the answer alone.
func TestAgenticFinalAnswerIsForkVisibleForm(t *testing.T) {
	for _, tc := range []struct {
		final, reasoning, want string
	}{
		{final: "A", reasoning: " R ", want: "<think>R</think>\n\nA"},
		{final: "A", reasoning: "", want: "A"},
	} {
		if got := agenticFinalAnswer(tc.final, tc.reasoning); got != tc.want {
			t.Fatalf("agenticFinalAnswer(%q, %q) = %q, want %q", tc.final, tc.reasoning, got, tc.want)
		}
	}
}

// runOpenAITurn runs one OpenAI-compatible completion over the scripted model
// with references requested and returns the stream's final_content or the
// non-stream message content.
func runOpenAITurn(t *testing.T, driver *scriptedChatDriver, stream, withDataset bool) string {
	t.Helper()
	chat, _ := scriptedChatFixture(t, driver, withDataset)
	// A chat is readable by its owner tenant's own identity, which becomes
	// the tenant's one owner (a tenant with two owners fails every check) and
	// holds the model provider.
	if err := dao.DB.Model(&entity.UserTenant{}).Where("id = ?", "user-tenant-1").Update("role", "normal").Error; err != nil {
		t.Fatal(err)
	}
	if err := dao.DB.Model(&entity.TenantModelProvider{}).Where("id = ?", "provider-zhipu").Update("user_id", "tenant-1").Error; err != nil {
		t.Fatal(err)
	}
	ctx := serviceTestContext(t, "tenant-1", "tenant-1")
	valid := string(entity.StatusValid)
	chat.Status = &valid
	chat.LLMSetting = entity.JSONMap{}
	if err := dao.DB.Create(chat).Error; err != nil {
		t.Fatal(err)
	}
	if withDataset {
		// The owner tenant's own dataset, as a chat's datasets are checked
		// for the caller.
		if err := dao.DB.Model(&entity.Knowledgebase{}).Where("id = ?", "kb-1").Updates(map[string]interface{}{
			"created_by": "tenant-1", "status": valid, "permission": string(entity.TenantPermissionTeam),
		}).Error; err != nil {
			t.Fatal(err)
		}
	}
	gin.SetMode(gin.TestMode)
	svc := &OpenAIChatService{chatSvc: NewChatService(), pipeline: NewChatPipelineService()}
	w := httptest.NewRecorder()
	c, _ := gin.CreateTestContext(w)
	body := `{"model":"model","messages":[{"role":"user","content":"Question"}],"stream":` +
		map[bool]string{true: "true", false: "false"}[stream] + `,"extra_body":{"reference":true}}`
	c.Request = httptest.NewRequest(http.MethodPost, "/api/v1/openai/"+chat.ID+"/chat/completions", strings.NewReader(body)).WithContext(ctx)
	c.Request.Header.Set("Content-Type", "application/json")
	svc.OpenAIChatCompletions(c, chat.ID, []byte(body))
	if !stream {
		var resp struct {
			Choices []struct {
				Message struct {
					Content string `json:"content"`
				} `json:"message"`
			} `json:"choices"`
		}
		if err := json.Unmarshal(w.Body.Bytes(), &resp); err != nil || len(resp.Choices) != 1 {
			t.Fatalf("non-stream body %q: %v", w.Body.String(), err)
		}
		return resp.Choices[0].Message.Content
	}
	var finals []string
	for _, line := range strings.Split(w.Body.String(), "\n") {
		payload, ok := strings.CutPrefix(strings.TrimSpace(line), "data:")
		if !ok {
			continue
		}
		var chunk struct {
			Choices []struct {
				Delta map[string]interface{} `json:"delta"`
			} `json:"choices"`
		}
		if json.Unmarshal([]byte(strings.TrimSpace(payload)), &chunk) != nil || len(chunk.Choices) == 0 {
			continue
		}
		if content, ok := chunk.Choices[0].Delta["final_content"].(string); ok {
			finals = append(finals, content)
		}
	}
	if len(finals) != 1 {
		t.Fatalf("got %d final_content values in %q, want 1", len(finals), w.Body.String())
	}
	return finals[0]
}

// P-U8 OpenAI route: the stream's final_content is the final answer as it is,
// in the fork form for every final (recorded divergence: on a solo turn the
// fork sends no final, so its final_content is the streamed body); the
// non-stream content drops the reasoning, as the fork's stripped async_chat
// answer does (openai_api.py:355).
func TestOpenAIFinalContentForms(t *testing.T) {
	t.Run("stream final_content keeps the think block", func(t *testing.T) {
		got := runOpenAITurn(t, &scriptedChatDriver{stream: []scriptedStep{{reason: "T"}, {answer: "A"}}}, true, false)
		if want := "<think>T</think>\n\nA"; got != want {
			t.Fatalf("final_content = %q, want %q", got, want)
		}
	})
	t.Run("retrieval stream final_content keeps the think block", func(t *testing.T) {
		got := runOpenAITurn(t, &scriptedChatDriver{stream: []scriptedStep{{answer: "<think>T</think>A"}}}, true, true)
		if want := "<think>T</think>\n\nA"; got != want {
			t.Fatalf("final_content = %q, want %q", got, want)
		}
	})
	t.Run("non-stream content drops the reasoning", func(t *testing.T) {
		answer := "<think>T</think>A"
		driver := &scriptedChatDriver{}
		driver.reply.Answer = &answer
		if got := runOpenAITurn(t, driver, false, false); got != "A" {
			t.Fatalf("content = %q, want %q", got, "A")
		}
	})
}
