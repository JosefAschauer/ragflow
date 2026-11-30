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
	"strings"
	"unicode"

	"ragflow/internal/common"
	"ragflow/internal/tokenizer"
)

const thinkOpen = "<think>"
const thinkClose = "</think>"

var stripThinkReplacer = strings.NewReplacer("<think>", "", "</think>", "")

// ThinkStreamState holds accumulated state across streaming LLM chunks
// so that <think>...</think> tags can be surfaced as structured markers
type ThinkStreamState struct {
	// fullText accumulates all text received so far.
	fullText string
	// lastModelFull is the previous model-full snapshot for diffing
	lastModelFull string
	// inThink is true when we are currently inside a <think> block.
	inThink bool
	// closePending defers emission of </think> when no visible text follows the tag
	closePending bool
	// pendingAfterClose collects text received after a deferred </think>
	pendingAfterClose string
	// thinkBuffer is the think-buffer
	thinkBuffer string
	// answerBuffer accumulates answer-side text before token-batch flushing
	answerBuffer string
	// carry holds text at the end of a chunk that may be a partial <think> or </think> prefix.
	carry string
	// inReasoning tracks whether the model is currently streaming reasoning chunks
	// (via a dedicated reason field).  Kept separate from inThink, which tracks
	// <think>/</think> tag boundaries parsed from the text stream itself.
	inReasoning bool
}

// EnterReasoning marks the start of a reasoning block (model-level, not tag-based).
// It also writes a <think> marker into fullText so that the final answer sees
// the reasoning as a think block when the model exposes reasoning through a
// separate channel (e.g. delta.reasoning_content).
// It returns the deltas the fork's parser emits for the driver's `<think>`
// chunk, in order: a close deferred by earlier content (think buffer, marker),
// the buffered answer text, and the <think> marker unless a block is already
// open. entered is true when this is a new transition (reasoning was not
// already active).
func (s *ThinkStreamState) EnterReasoning() (deltas []ThinkDelta, entered bool) {
	if s.inReasoning {
		return nil, false
	}
	if s.closePending {
		s.closePending = false
		if piece := flushThinkBufferInternal(s); piece.Value != "" {
			deltas = append(deltas, piece)
		}
		s.inThink = false
		deltas = append(deltas, ThinkDelta{Kind: ThinkDeltaMarker, Value: thinkClose})
		s.answerBuffer += s.pendingAfterClose
		s.pendingAfterClose = ""
	}
	if piece := flushAnswerBufferInternal(s); piece.Value != "" {
		deltas = append(deltas, piece)
	}
	if !s.inThink {
		deltas = append(deltas, ThinkDelta{Kind: ThinkDeltaMarker, Value: thinkOpen})
	}
	s.inReasoning = true
	s.fullText += "<think>"
	// The fork's driver yields the tag as a stream chunk, so it is part of
	// last_model_full too (without it a content chunk that starts with the
	// reasoning so far would pass the cumulative-prefix check and be cut), and
	// the parser is inside the think block (a <think> within the reasoning
	// opens nothing).
	s.lastModelFull += "<think>"
	s.inThink = true
	return deltas, true
}

// ExitReasoning marks the end of a reasoning block (model-level, not tag-based).
// It writes a matching </think> marker into fullText so the reasoning segment is
// closed before the visible answer text begins.
// Returns true when this is a new transition (reasoning was active).
func (s *ThinkStreamState) ExitReasoning() bool {
	if !s.inReasoning {
		return false
	}
	s.inReasoning = false
	s.fullText += "</think>"
	s.lastModelFull += "</think>"
	s.inThink = false
	return true
}

// ThinkDeltaKind describes the type of a think-tag delta event.
type ThinkDeltaKind int

const (
	ThinkDeltaText   ThinkDeltaKind = iota // think-side or answer-side text
	ThinkDeltaMarker                       // <think> or </think> tag boundary
)

// ThinkDelta is a single event produced by NextThinkDelta.
type ThinkDelta struct {
	Kind  ThinkDeltaKind
	Value string
}

// emitText returns the batched text and its kind.
func emitText(state *ThinkStreamState, section string, text string, minTokens int) (string, ThinkDeltaKind) {
	if text == "" {
		return "", 0
	}
	if section == "think" {
		state.thinkBuffer += text
		if tokenizer.NumTokensFromString(state.thinkBuffer) >= minTokens {
			out := state.thinkBuffer
			state.thinkBuffer = ""
			return out, ThinkDeltaText
		}
		return "", 0
	}
	state.answerBuffer += text
	if tokenizer.NumTokensFromString(state.answerBuffer) >= minTokens {
		out := state.answerBuffer
		state.answerBuffer = ""
		return out, ThinkDeltaText
	}
	return "", 0
}

func flushThinkBufferInternal(state *ThinkStreamState) ThinkDelta {
	if state.thinkBuffer == "" {
		return ThinkDelta{}
	}
	out := state.thinkBuffer
	state.thinkBuffer = ""
	return ThinkDelta{Kind: ThinkDeltaText, Value: out}
}

func flushAnswerBufferInternal(state *ThinkStreamState) ThinkDelta {
	if state.answerBuffer == "" {
		return ThinkDelta{}
	}
	out := state.answerBuffer
	state.answerBuffer = ""
	return ThinkDelta{Kind: ThinkDeltaText, Value: out}
}

func stripThinkTags(s string) string {
	if s == "" {
		return ""
	}
	return stripThinkReplacer.Replace(s)
}

// tagPrefixLen returns the length of the longest suffix of s that could be a
// PARTIAL start of "<think>" or "</think>". Returns 0 if the suffix is a complete
// tag or no prefix match exists.
func tagPrefixLen(s string) int {
	for i := 0; i < len(s); i++ {
		sub := s[i:]
		if sub == thinkOpen || sub == thinkClose {
			return 0 // complete tag, not a partial prefix
		}
		if strings.HasPrefix(thinkOpen, sub) || strings.HasPrefix(thinkClose, sub) {
			return len(sub)
		}
	}
	return 0
}

// NextThinkDelta processes the next chunk of LLM output and returns any
// visible text or tag boundary markers that should be emitted.
func NextThinkDelta(state *ThinkStreamState, chunk string, minTokens int) []ThinkDelta {
	if state == nil {
		return nil
	}

	var newPart string
	if strings.HasPrefix(chunk, state.lastModelFull) {
		newPart = chunk[len(state.lastModelFull):]
		state.lastModelFull = chunk
	} else {
		newPart = chunk
		state.lastModelFull += chunk
	}
	if newPart == "" {
		return nil
	}
	state.fullText += newPart

	// Prepend carry from previous chunk that may complete a partial tag.
	pending := state.carry + newPart
	state.carry = ""

	// Check if pending ends with a partial <think> or </think> prefix.
	// Save it as carry so it isn't emitted as visible text.
	if n := tagPrefixLen(pending); n > 0 {
		state.carry = pending[len(pending)-n:]
		pending = pending[:len(pending)-n]
	}

	var deltas []ThinkDelta

	// Phase 1: handle deferred </think> from a previous chunk.
	if state.closePending {
		state.closePending = false
		if piece := flushThinkBufferInternal(state); piece.Value != "" {
			deltas = append(deltas, piece)
		}
		state.inThink = false
		deltas = append(deltas, ThinkDelta{Kind: ThinkDeltaMarker, Value: thinkClose})
		if state.pendingAfterClose != "" {
			pending = state.pendingAfterClose + pending
			state.pendingAfterClose = ""
		}
	}

	// Phase 2: process pending text for think tags.
	for pending != "" {
		openIdx := strings.Index(pending, thinkOpen)
		closeIdx := strings.Index(pending, thinkClose)

		// No tags remaining — emit to the appropriate section.
		if openIdx == -1 && closeIdx == -1 {
			if piece := stripThinkTags(pending); piece != "" {
				section := "answer"
				if state.inThink {
					section = "think"
				}
				if out, kind := emitText(state, section, piece, minTokens); out != "" {
					deltas = append(deltas, ThinkDelta{Kind: kind, Value: out})
				}
			}
			break
		}

		// <think> appears first (or no </think> found).
		if openIdx != -1 && (closeIdx == -1 || openIdx < closeIdx) {
			before := pending[:openIdx]
			if before != "" {
				piece := stripThinkTags(before)
				section := "answer"
				if state.inThink {
					section = "think"
				}
				if out, kind := emitText(state, section, piece, minTokens); out != "" {
					deltas = append(deltas, ThinkDelta{Kind: kind, Value: out})
				}
			}
			pending = pending[openIdx+len(thinkOpen):]
			if !state.inThink {
				if answerPiece := flushAnswerBufferInternal(state); answerPiece.Value != "" {
					deltas = append(deltas, answerPiece)
				}
				if thinkPiece := flushThinkBufferInternal(state); thinkPiece.Value != "" {
					deltas = append(deltas, thinkPiece)
				}
				state.inThink = true
				deltas = append(deltas, ThinkDelta{Kind: ThinkDeltaMarker, Value: thinkOpen})
			}
			continue
		}

		// </think> appears first.
		before := pending[:closeIdx]
		after := pending[closeIdx+len(thinkClose):]
		if before != "" {
			piece := stripThinkTags(before)
			section := "answer"
			if state.inThink {
				section = "think"
			}
			if out, kind := emitText(state, section, piece, minTokens); out != "" {
				deltas = append(deltas, ThinkDelta{Kind: kind, Value: out})
			}
		}
		// A close with no open block is dropped: no marker, the text after it
		// stays answer text (the fork's `if state.in_think` guard,
		// dialog_service.py _think_delta_events).
		if !state.inThink {
			pending = after
			continue
		}
		if strings.TrimSpace(after) != "" {
			if thinkPiece := flushThinkBufferInternal(state); thinkPiece.Value != "" {
				deltas = append(deltas, thinkPiece)
			}
			state.inThink = false
			deltas = append(deltas, ThinkDelta{Kind: ThinkDeltaMarker, Value: thinkClose})
			pending = after
			continue
		}
		// No visible text after close — defer the marker.
		state.closePending = true
		if after != "" {
			state.pendingAfterClose += after
		}
		pending = ""
		break
	}

	return deltas
}

// FlushRemaining drains all remaining buffered text and handles deferred
// markers. Call this after all LLM chunks have been processed.
func FlushRemaining(state *ThinkStreamState) []ThinkDelta {
	if state == nil {
		return nil
	}
	var deltas []ThinkDelta
	if state.thinkBuffer != "" {
		deltas = append(deltas, ThinkDelta{Kind: ThinkDeltaText, Value: state.thinkBuffer})
		state.thinkBuffer = ""
	}
	if state.closePending {
		state.inThink = false
		state.closePending = false
		deltas = append(deltas, ThinkDelta{Kind: ThinkDeltaMarker, Value: thinkClose})
	}
	if state.answerBuffer != "" {
		deltas = append(deltas, ThinkDelta{Kind: ThinkDeltaText, Value: state.answerBuffer})
		state.answerBuffer = ""
	}
	if state.pendingAfterClose != "" {
		deltas = append(deltas, ThinkDelta{Kind: ThinkDeltaText, Value: state.pendingAfterClose})
		state.pendingAfterClose = ""
	}
	if state.carry != "" {
		deltas = append(deltas, ThinkDelta{Kind: ThinkDeltaText, Value: state.carry})
		state.carry = ""
	}
	return deltas
}

// StreamThinkTagDelta — channel-based pipeline.
// ---------------------------------------------------------------------------

// StreamThinkTagDelta takes a channel of raw LLM text chunks and produces a
// channel of structured deltas.  When ctx is cancelled (e.g. client
// disconnect), the goroutine drains the input channel silently and exits.
// The returned function reports the parser's raw text, think tags included
// and cumulative chunks counted once; call it only after the delta channel is
// closed.
func StreamThinkTagDelta(ctx context.Context, chunks <-chan string, minTokens int) (<-chan ThinkDelta, func() string) {
	out := make(chan ThinkDelta, 32)
	state := &ThinkStreamState{}
	go func() {
		defer close(out)
		for {
			select {
			case <-ctx.Done():
				go func() {
					for range chunks {
					}
				}()
				return
			case chunk, ok := <-chunks:
				if !ok {
					for _, d := range FlushRemaining(state) {
						select {
						case out <- d:
						case <-ctx.Done():
							return
						}
					}
					return
				}
				deltas := NextThinkDelta(state, chunk, minTokens)
				for _, d := range deltas {
					select {
					case out <- d:
					case <-ctx.Done():
						go func() {
							for range chunks {
							}
						}()
						return
					}
				}
			}
		}
	}()
	return out, func() string { return state.fullText }
}

// ExtractVisibleAnswer returns the visible answer text after the last </think>.
// Stray <think>/</think> tags are stripped. If there is no </think>, all tags are stripped.
func ExtractVisibleAnswer(raw string) string {
	if raw == "" {
		return ""
	}
	// Cut through the last </think> (common.StripThinkTrailing), then strip
	// residual stray tags. With no </think> the cut is a no-op and all tags
	// are stripped — same behaviour as before.
	return stripThinkTags(common.StripThinkTrailing(raw))
}

// ForkVisibleAnswer is the fork's final-answer form (dialog_service.py
// _extract_visible_answer). Without </think> it strips every think tag.
// Otherwise it splits on the last </think>: the reasoning (tags stripped,
// trimmed) and the answer (tags stripped) become
// "<think>reasoning</think>\n\nanswer" with the answer's leading whitespace
// removed; blank reasoning yields the answer alone. The blank line keeps a
// markdown block (a pipe table) after the rendered think section intact.
// Trimming follows Python's str.strip, which also removes U+001C-U+001F.
func ForkVisibleAnswer(raw string) string {
	idx := strings.LastIndex(raw, thinkClose)
	if idx < 0 {
		return stripThinkTags(raw)
	}
	thought := strings.TrimFunc(stripThinkTags(raw[:idx]), isPythonSpace)
	answer := stripThinkTags(raw[idx+len(thinkClose):])
	if thought == "" {
		return answer
	}
	return thinkOpen + thought + thinkClose + "\n\n" + strings.TrimLeftFunc(answer, isPythonSpace)
}

// RemoveReasoningContent is the fork's non-stream answer strip
// (llm_service.py _remove_reasoning_content). It returns the text whole when
// it starts with **ERROR**, has no <think>, has no </think>, or its last
// </think> precedes its first <think>; otherwise the text after the last
// </think>, tags in that tail kept.
func RemoveReasoningContent(text string) string {
	if strings.HasPrefix(text, "**ERROR**") {
		return text
	}
	first := strings.Index(text, thinkOpen)
	if first < 0 {
		return text
	}
	last := strings.LastIndex(text, thinkClose)
	if last < 0 || last < first {
		return text
	}
	return text[last+len(thinkClose):]
}

// isPythonSpace reports whether Python's str.isspace holds for r: Go's
// unicode.IsSpace plus the separators U+001C-U+001F.
func isPythonSpace(r rune) bool {
	return unicode.IsSpace(r) || (r >= 0x1c && r <= 0x1f)
}
