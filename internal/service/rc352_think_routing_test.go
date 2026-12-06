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
	"reflect"
	"strings"
	"testing"
)

// thinkSequence renders a turn's non-final results as markers and text:
// "S" / "E" for StartToThink / EndToThink, "a:<text>" for answer text and
// "r:<text>" for the Reasoning field; adjacent text of one kind is joined, so
// the token-batching of the parser does not change the sequence.
func thinkSequence(results []AsyncChatResult) []string {
	var seq []string
	appendText := func(prefix, text string) {
		if text == "" {
			return
		}
		if n := len(seq); n > 0 && strings.HasPrefix(seq[n-1], prefix) {
			seq[n-1] += text
			return
		}
		seq = append(seq, prefix+text)
	}
	for _, r := range results {
		if r.Final {
			continue
		}
		if r.StartToThink {
			seq = append(seq, "S")
		}
		if r.EndToThink {
			seq = append(seq, "E")
		}
		appendText("r:", r.Reasoning)
		appendText("a:", r.Answer)
	}
	return seq
}

// TestPlainStreamThinkSequence pins RC-352 U2: on both plain stream paths
// (AsyncChat with a dataset, AsyncChatSolo without) inline <think> tags in the
// content become StartToThink/EndToThink results, as the fork's
// _stream_with_think_delta does on its merged stream, and the reason channel
// shares the parser state without cutting the content.
func TestPlainStreamThinkSequence(t *testing.T) {
	cases := []struct {
		name   string
		stream []scriptedStep
		want   []string
	}{
		{"P1 inline tags in one piece", []scriptedStep{{answer: "<think>R</think>A"}},
			[]string{"S", "a:R", "E", "a:A"}},
		{"P2 tags across whitespace pieces (stub form)", []scriptedStep{
			{answer: "<think>Stub"}, {answer: " reasoning"}, {answer: " line.</think>|"}, {answer: " a"}, {answer: " |"}},
			[]string{"S", "a:Stub reasoning line.", "E", "a:| a |"}},
		{"P2b tag split inside the tag", []scriptedStep{{answer: "<thi"}, {answer: "nk>R</thi"}, {answer: "nk>A"}},
			[]string{"S", "a:R", "E", "a:A"}},
		{"P3 reply ends at the close", []scriptedStep{{answer: "<think>R</think>"}},
			[]string{"S", "a:R", "E"}},
		{"P4 reason channel then content", []scriptedStep{{reason: "R"}, {answer: "A"}},
			[]string{"S", "a:R", "E", "a:A"}},
		{"P5 no tags", []scriptedStep{{answer: "A"}, {answer: " b"}},
			[]string{"a:A b"}},
		{"P8 content starting with the reasoning", []scriptedStep{{reason: "The"}, {answer: "There"}},
			[]string{"S", "a:The", "E", "a:There"}},
		{"C1 delta starting with the text so far (RC-369)", []scriptedStep{{answer: "The"}, {answer: "There"}},
			[]string{"a:TheThere"}},
		{"C2 repeated delta (RC-369)", []scriptedStep{{answer: "1"}, {answer: "1"}},
			[]string{"a:11"}},
		{"P10 close without open", []scriptedStep{{answer: "</think>A"}},
			[]string{"a:A"}},
		{"P11 unclosed think", []scriptedStep{{answer: "<think>R"}},
			[]string{"S", "a:R"}},
		{"P12 reason channel and inline tags", []scriptedStep{{reason: "R"}, {answer: "<think>x</think>A"}},
			[]string{"S", "a:R", "E", "S", "a:x", "E", "a:A"}},
		{"P13 reasoning only", []scriptedStep{{reason: "R"}},
			[]string{"S", "a:R", "E"}},
		{"P14 deferred close inside the reasoning", []scriptedStep{{reason: "a<think>x</think>"}, {answer: "C"}},
			[]string{"S", "a:ax", "E", "a:C"}},
		{"P15 open inside the reasoning", []scriptedStep{{reason: "x<think>R"}, {answer: "A"}},
			[]string{"S", "a:xR", "E", "a:A"}},
		{"P16 close inside the reasoning, then more reasoning", []scriptedStep{{reason: "R</think>Q"}, {answer: "A"}},
			[]string{"S", "a:R", "E", "a:QA"}},
		{"P17 buffered content, then reasoning", []scriptedStep{{answer: "A "}, {reason: "R"}, {answer: "B"}},
			[]string{"a:A ", "S", "a:R", "E", "a:B"}},
		{"P18 inline block closed, then reasoning", []scriptedStep{{answer: "<think>x</think>"}, {reason: "R"}, {answer: "A"}},
			[]string{"S", "a:x", "E", "S", "a:R", "E", "a:A"}},
		{"P19 inline block open, then reasoning", []scriptedStep{{answer: "<think>x"}, {reason: "R"}, {answer: "A"}},
			[]string{"S", "a:xR", "E", "a:A"}},
	}
	for _, path := range []struct {
		name        string
		withDataset bool
	}{{"AsyncChat", true}, {"AsyncChatSolo", false}} {
		for _, tc := range cases {
			t.Run(path.name+"/"+tc.name, func(t *testing.T) {
				chat, ctx := scriptedChatFixture(t, &scriptedChatDriver{stream: tc.stream}, path.withDataset)
				results, err := NewChatPipelineService().AsyncChat(ctx, chat,
					[]map[string]interface{}{{"role": "user", "content": "Question"}}, true, nil)
				if err != nil {
					t.Fatal(err)
				}
				var all []AsyncChatResult
				for r := range results {
					all = append(all, r)
				}
				if got := thinkSequence(all); !reflect.DeepEqual(got, tc.want) {
					t.Fatalf("sequence = %q, want %q", got, tc.want)
				}
			})
		}
	}
}

// TestNextThinkDeltaCloseWithoutOpen pins the fork's `if state.in_think`
// guard on the close (F3): a stray </think> yields no marker, now or deferred.
func TestNextThinkDeltaCloseWithoutOpen(t *testing.T) {
	for _, chunk := range []string{"x</think>A", "x</think>", "x</think> "} {
		state := &ThinkStreamState{}
		deltas := append(NextThinkDelta(state, chunk, 0), FlushRemaining(state)...)
		for _, d := range deltas {
			if d.Kind == ThinkDeltaMarker {
				t.Fatalf("%q: unexpected marker %q in %+v", chunk, d.Value, deltas)
			}
		}
	}
}

// TestOpenAIStreamEventsRouting pins RC-352 U1 (openai_api.py: in-think
// answer text is reasoning_content, content otherwise).
func TestOpenAIStreamEventsRouting(t *testing.T) {
	type ev struct {
		kind  OpenAIStreamEventKind
		delta string
	}
	cases := []struct {
		name    string
		results []AsyncChatResult
		want    []ev
	}{
		{"Q1 plain path: answer between markers", []AsyncChatResult{
			{StartToThink: true}, {Answer: "R"}, {EndToThink: true}, {Answer: "A"}},
			[]ev{{OpenAIEventReasoning, "R"}, {OpenAIEventContent, "A"}}},
		{"Q2 marker result carrying text", []AsyncChatResult{
			{StartToThink: true, Answer: "R"}, {EndToThink: true, Answer: "A"}},
			[]ev{{OpenAIEventReasoning, "R"}, {OpenAIEventContent, "A"}}},
		{"Q5 no markers", []AsyncChatResult{{Answer: "A"}, {Answer: "B"}},
			[]ev{{OpenAIEventContent, "A"}, {OpenAIEventContent, "B"}}},
		{"Q6 tool/agentic: Reasoning field", []AsyncChatResult{
			{StartToThink: true}, {Reasoning: "R"}, {EndToThink: true}, {Answer: "A"}},
			[]ev{{OpenAIEventReasoning, "R"}, {OpenAIEventContent, "A"}}},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			inThink := false
			var got []ev
			for _, r := range tc.results {
				var events []OpenAIStreamEvent
				inThink, events = openAIStreamEvents(inThink, r)
				for _, e := range events {
					got = append(got, ev{e.Kind, e.Delta})
				}
			}
			if !reflect.DeepEqual(got, tc.want) {
				t.Fatalf("events = %+v, want %+v", got, tc.want)
			}
		})
	}
}

// TestNativeMarkerFrameCarriesFlagOnly pins RC-352 U4: a native stream marker
// frame carries the flag and the marker result's own (empty) answer, as the
// fork's does; the web client appends the tag for the flag.
func TestNativeMarkerFrameCarriesFlagOnly(t *testing.T) {
	events := runStreamAudioTurn(t, false,
		AsyncChatResult{StartToThink: true},
		AsyncChatResult{Answer: "R"},
		AsyncChatResult{EndToThink: true},
		AsyncChatResult{Answer: "A"},
		AsyncChatResult{Answer: "<think>R</think>\n\nA", Final: true},
	)
	var start, end map[string]interface{}
	for _, e := range events {
		if e.data["start_to_think"] == true {
			start = e.data
		}
		if e.data["end_to_think"] == true {
			end = e.data
		}
	}
	if start == nil || end == nil {
		t.Fatalf("marker frames missing: %+v", events)
	}
	if start["answer"] != "" || end["answer"] != "" {
		t.Fatalf("marker frame answers = %q / %q, want empty", start["answer"], end["answer"])
	}
	var joined strings.Builder
	for _, e := range events {
		if e.data["final"] == true {
			continue
		}
		if s, ok := e.data["answer"].(string); ok {
			joined.WriteString(s)
		}
	}
	if got := joined.String(); got != "RA" {
		t.Fatalf("joined deltas = %q, want %q", got, "RA")
	}
}
