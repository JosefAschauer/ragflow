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
	"encoding/json"
	"strings"
	"testing"

	"ragflow/internal/entity"
	modelModule "ragflow/internal/entity/models"
	"ragflow/internal/permission"
)

// streamAudioEvent is one answer event as the SSE writer emitted it.
type streamAudioEvent struct {
	raw  string
	data map[string]interface{}
}

// runStreamAudioTurn streams one turn built from results and returns the
// answer events in emission order (the trailing `data: true` is dropped).
func runStreamAudioTurn(t *testing.T, legacy bool, results ...AsyncChatResult) []streamAudioEvent {
	t.Helper()
	store := newFakeSessionStore()
	store.sessions["session-1"] = &entity.ChatSession{
		ID:       "session-1",
		DialogID: "dialog-1",
		UserID:   strPtr("user-1"),
		Message:  json.RawMessage(`[{"role":"assistant","content":"Welcome!"}]`),
	}
	store.dialogs["dialog-1"] = &entity.Chat{
		ID:           "dialog-1",
		TenantID:     "tenant-owner",
		LLMID:        "chat@factory",
		LLMSetting:   entity.JSONMap{},
		PromptConfig: entity.JSONMap{"parameters": []interface{}{}},
	}
	store.dialogExists["tenant-owner|dialog-1"] = true

	svc := &ChatSessionService{
		chatSessionDAO:    store,
		permissionChecker: store,
		pipeline:          &fakePipeline{resultChan: makeResultChan(results...)},
	}

	streamChan := make(chan string, len(results)+4)
	_, err := svc.ChatCompletions(permission.WithIdentity(t.Context(),
		"user-1", permission.TenantIDFromContext(t.Context())),
		"dialog-1",
		"session-1",
		[]map[string]interface{}{{"role": "user", "content": "say hello"}},
		"",
		nil,
		"",
		nil,
		nil,
		legacy,
		true,
		streamChan,
		nil,
	)
	if err != nil {
		t.Fatalf("ChatCompletions failed: %v", err)
	}
	close(streamChan)

	var events []streamAudioEvent
	for raw := range streamChan {
		payload := strings.TrimSpace(strings.TrimPrefix(strings.TrimSpace(raw), "data:"))
		var wrapper map[string]interface{}
		if err := json.Unmarshal([]byte(payload), &wrapper); err != nil {
			t.Fatalf("failed to parse SSE payload %q: %v", payload, err)
		}
		data, ok := wrapper["data"].(map[string]interface{})
		if !ok {
			continue
		}
		events = append(events, streamAudioEvent{raw: raw, data: data})
	}
	return events
}

// wireAudio is the JSON form of an audio value as the pipeline produced it.
func wireAudio(t *testing.T, audio interface{}) interface{} {
	t.Helper()
	encoded, err := json.Marshal(audio)
	if err != nil {
		t.Fatalf("marshal audio: %v", err)
	}
	var decoded interface{}
	if err := json.Unmarshal(encoded, &decoded); err != nil {
		t.Fatalf("unmarshal audio: %v", err)
	}
	return decoded
}

func assertEventAudio(t *testing.T, label string, event streamAudioEvent, wantAnswer string, wantAudio interface{}) {
	t.Helper()
	if got := event.data["answer"]; got != wantAnswer {
		t.Fatalf("%s: answer = %q, want %q", label, got, wantAnswer)
	}
	got, present := event.data["audio_binary"]
	if !present {
		t.Fatalf("%s: audio_binary key is absent from %s", label, event.raw)
	}
	if wantAudio == nil {
		if got != nil || !strings.Contains(event.raw, `"audio_binary": null`) {
			t.Fatalf("%s: audio_binary = %v, want null in %s", label, got, event.raw)
		}
		return
	}
	if want := wireAudio(t, wantAudio); got != want {
		t.Fatalf("%s: audio_binary = %v, want %v", label, got, want)
	}
}

// A streamed delta's audio rides that delta's event, and only that event.
func TestChatCompletionsStreamDeltaCarriesItsAudio(t *testing.T) {
	// The first delta's audio comes from synthesizeTTS itself, so the event
	// pins the wire encoding: the hex of the provider's bytes ("audio").
	name := "tts"
	ttsModel := modelModule.NewTTSModel(&ttsSpyDriver{}, &name, nil)
	firstAudio := (&ChatPipelineService{}).synthesizeTTS(t.Context(), ttsModel, "Hello")
	const firstAudioWire = "617564696f"
	secondAudio := "fffb9002"
	finalAudio := "52494646"

	deltas := []AsyncChatResult{
		{StartToThink: true},
		{Reasoning: "thinking"},
		{EndToThink: true, Answer: "Hello ", AudioBinary: firstAudio},
		{Answer: "world"},
		{Answer: "!", AudioBinary: secondAudio},
	}
	type want struct {
		answer string
		audio  interface{}
	}
	// A native marker frame carries the flag, not the tag text (RC-352 U4).
	nativeDeltas := []want{
		{"", nil},
		{"thinking", nil},
		{"Hello ", firstAudio},
		{"world", nil},
		{"!", secondAudio},
	}
	// The legacy stream repeats the answer so far on every event; the audio
	// is still the one delta's.
	legacyDeltas := []want{
		{"<think>", nil},
		{"<think>thinking", nil},
		{"<think>thinking</think>Hello ", firstAudio},
		{"<think>thinking</think>Hello world", nil},
		{"<think>thinking</think>Hello world!", secondAudio},
	}

	for _, tc := range []struct {
		name   string
		legacy bool
		final  AsyncChatResult
		deltas []want
		finals []want
	}{
		{
			name:   "native/final without audio",
			final:  AsyncChatResult{Answer: "Hello world!", Final: true},
			deltas: nativeDeltas,
			finals: []want{{"Hello world!", nil}},
		},
		{
			name:   "native/final with audio",
			final:  AsyncChatResult{Answer: "Hello world!", AudioBinary: finalAudio, Final: true},
			deltas: nativeDeltas,
			finals: []want{{"Hello world!", finalAudio}},
		},
		{
			name:   "native/error final",
			final:  AsyncChatResult{Answer: "**ERROR**: boom", AudioBinary: finalAudio, Final: true},
			deltas: nativeDeltas,
			finals: []want{{"**ERROR**: boom", nil}},
		},
		{
			name:   "legacy/final without audio",
			legacy: true,
			final:  AsyncChatResult{Answer: "Hello world!", Final: true},
			deltas: legacyDeltas,
			finals: []want{{"Hello world!", nil}},
		},
		{
			name:   "legacy/final with audio",
			legacy: true,
			final:  AsyncChatResult{Answer: "Hello world!", AudioBinary: finalAudio, Final: true},
			deltas: legacyDeltas,
			finals: []want{{"Hello world!", finalAudio}},
		},
		{
			name:   "legacy/error final",
			legacy: true,
			final:  AsyncChatResult{Answer: "**ERROR**: boom", AudioBinary: finalAudio, Final: true},
			deltas: legacyDeltas,
			finals: []want{{"**ERROR**: boom", nil}, {"**ERROR**: boom", nil}},
		},
	} {
		t.Run(tc.name, func(t *testing.T) {
			results := append(append([]AsyncChatResult{}, deltas...), tc.final)
			events := runStreamAudioTurn(t, tc.legacy, results...)
			wants := append(append([]want{}, tc.deltas...), tc.finals...)
			if len(events) != len(wants) {
				t.Fatalf("got %d answer events, want %d", len(events), len(wants))
			}
			if raw := events[2].raw; !strings.Contains(raw, `"audio_binary": "`+firstAudioWire+`"`) {
				t.Fatalf("delta event 2: audio_binary is not the hex string %q in %s", firstAudioWire, raw)
			}
			for i, w := range wants {
				label := "delta"
				if i >= len(tc.deltas) {
					label = "final"
				}
				assertEventAudio(t, label+" event "+string(rune('0'+i)), events[i], w.answer, w.audio)
			}
		})
	}
}

// RC-282: the legacy closing frame is the final event, as Python's
// final_chunk = {**final_answer, "answer": visible}: final:true, the final's
// answer as the native final sends it (the visible form of the streamed text
// only when the final has none), and the final's prompt, created_at and
// chat_id. The deltas before it stay final:false.
func TestChatCompletionsLegacyClosingFrameIsTheFinal(t *testing.T) {
	deltas := []AsyncChatResult{
		{StartToThink: true},
		{Reasoning: "thinking"},
		{EndToThink: true, Answer: "Hello "},
		{Answer: "world!"},
	}
	for _, tc := range []struct {
		name   string
		final  AsyncChatResult
		answer string
	}{
		{
			name:   "decorated final",
			final:  AsyncChatResult{Answer: "Hello world! [ID:0]", Prompt: "system prompt", CreatedAt: 42, Final: true},
			answer: "Hello world! [ID:0]",
		},
		{
			// The fork form of the streamed text (chat_api.py:1848).
			name:   "final without answer",
			final:  AsyncChatResult{Prompt: "system prompt", CreatedAt: 42, Final: true},
			answer: "<think>thinking</think>\n\nHello world!",
		},
		{
			name:   "authoritative final with reasoning",
			final:  AsyncChatResult{Answer: "<think>agent reasoning</think>Agent answer", Prompt: "system prompt", CreatedAt: 42, AnswerIsAuthoritative: true, Final: true},
			answer: "<think>agent reasoning</think>Agent answer",
		},
	} {
		t.Run(tc.name, func(t *testing.T) {
			results := append(append([]AsyncChatResult{}, deltas...), tc.final)
			events := runStreamAudioTurn(t, true, results...)
			if len(events) != len(deltas)+1 {
				t.Fatalf("got %d answer events, want %d", len(events), len(deltas)+1)
			}
			for i, event := range events[:len(deltas)] {
				if event.data["final"] != false {
					t.Fatalf("delta event %d: final = %v, want false in %s", i, event.data["final"], event.raw)
				}
			}
			closing := events[len(events)-1].data
			if closing["answer"] != tc.answer {
				t.Fatalf("closing frame answer = %q, want %q", closing["answer"], tc.answer)
			}
			if closing["final"] != true {
				t.Fatalf("closing frame final = %v, want true", closing["final"])
			}
			if closing["prompt"] != "system prompt" || closing["created_at"] != float64(42) || closing["chat_id"] != "dialog-1" {
				t.Fatalf("closing frame prompt/created_at/chat_id = %v/%v/%v", closing["prompt"], closing["created_at"], closing["chat_id"])
			}
		})
	}
}
