package forksettings

import (
	"fmt"
	"time"
)

// The vision quantization converge of the settings route (RC-357, invariant
// 292; P-RC267 U8): after a committed save the current generation's vision
// collection is brought to the dataset row's quantization mode. The rule and
// the route's texts port prod's code and are pinned by the settings golden.

// The strict collection reader's answers besides a mode
// (qdrant_conn.py vision_quantization_state; vision_quantization_converge.py
// COLLECTION_LEVEL). internal/engine/qdrant answers the same literals; its
// external test pins the equality.
const (
	VisionStateMismatch               = "mismatch"
	VisionStateUnknownCollectionLevel = "unknown-collection-level"
)

// The converge's end states (vision_quantization_converge.py).
const (
	ConvergeConverged   = "CONVERGED"
	ConvergeUnconverged = "UNCONVERGED"
	ConvergeUnknown     = "UNKNOWN"
)

// ConvergeDeadline is how long the settings route waits for a submitted
// converge, counted from the submit (_VISION_CONVERGE_DEADLINE_S). The
// converge itself has no deadline.
const ConvergeDeadline = 10 * time.Second

// ConvergeOutcome is prod's ConvergeOutcome. Mode is "" where prod's is None
// (no row read yet, or the row is gone); Read is "" where prod's is None (the
// collection is absent or was not read).
type ConvergeOutcome struct {
	State  string
	Mode   string
	Read   string
	Reason string
}

// ConvergeRow is one read of the dataset row: the owner tenant, the dataset's
// vision generation and its parser_config, from one statement.
type ConvergeRow struct {
	TenantID   string
	Generation int64
	Config     map[string]any
}

// ConvergeVisionQuantization ports _converge and the unexpected-error branch
// of converge_vision_quantization (vision_quantization_converge.py). readRow
// answers found == false for a gone row; collection names the row's
// collection; read answers exists == false for an absent collection; a write
// error is the caller's to log, and the next pass reads again. There is no
// iteration cap: the stall rule ends the loop unless a save commits between
// passes. A panic in a step ends UNKNOWN, as prod's `except Exception`.
func ConvergeVisionQuantization(
	readRow func() (ConvergeRow, bool, error),
	collection func(ConvergeRow) (string, error),
	read func(collection string) (state string, exists bool, err error),
	write func(collection, mode string) error,
) (outcome ConvergeOutcome) {
	var seenMode, seenRead string
	defer func() {
		if r := recover(); r != nil {
			outcome = ConvergeOutcome{ConvergeUnknown, seenMode, seenRead, fmt.Sprintf("unexpected error: %v", r)}
		}
	}()
	type pass struct {
		generation int64
		mode       string
	}
	var previous *pass
	stalled := 0
	for {
		row, found, err := readRow()
		if err != nil {
			return ConvergeOutcome{ConvergeUnknown, seenMode, seenRead, fmt.Sprintf("the dataset row could not be read (%v)", err)}
		}
		if !found {
			return ConvergeOutcome{ConvergeConverged, "", seenRead, "dataset row gone"}
		}
		mode := VisionQuantization(row.Config)
		seenMode = mode
		if !truthy(row.Config["enable_vision_rag"]) {
			return ConvergeOutcome{ConvergeConverged, mode, seenRead, "vision off"}
		}
		current := pass{row.Generation, mode}
		isNew := previous == nil || *previous != current
		previous = &current
		name, err := collection(row)
		if err != nil {
			return ConvergeOutcome{ConvergeUnknown, mode, seenRead, fmt.Sprintf("unexpected error: %v", err)}
		}
		state, exists, err := read(name)
		if err != nil {
			return ConvergeOutcome{ConvergeUnknown, mode, seenRead, fmt.Sprintf("the vision collection %s could not be read (%v)", name, err)}
		}
		if !exists {
			return ConvergeOutcome{ConvergeConverged, mode, "", "collection absent"}
		}
		seenRead = state
		if state == mode {
			return ConvergeOutcome{ConvergeConverged, mode, state, "collection matches the row"}
		}
		if state == VisionStateUnknownCollectionLevel {
			return ConvergeOutcome{ConvergeUnknown, mode, state, fmt.Sprintf("the vision collection %s has a collection-level quantization config, which needs an operator fix", name)}
		}
		if isNew {
			stalled = 0
		} else {
			stalled++
		}
		if stalled >= 2 {
			return ConvergeOutcome{ConvergeUnconverged, mode, state, fmt.Sprintf("the vision collection %s still reads '%s' after a repeated write", name, state)}
		}
		_ = write(name, mode)
	}
}

// ConvergeFailureText ports _converge_failure_text: the committed-save text of
// a converge that did not end CONVERGED. A collection-level config is not
// healed by a resend, so its text does not ask for one.
func ConvergeFailureText(mode, reason, read string) string {
	text := fmt.Sprintf("The settings were saved, but the vision collection's quantization could not be confirmed as '%s' (%s).", mode, reason)
	if read == VisionStateUnknownCollectionLevel {
		return text
	}
	return text + " Save again to apply it."
}

// ConvergeResponseText ports _converge_response_text after its wait: ""
// when no converge was submitted or it ended CONVERGED, else the text.
// outcome is what the route read, once, at its deadline: nil when the
// converge had not finished. savedConfig is the committed parser_config;
// deadline is the wait the route used, printed in seconds.
func ConvergeResponseText(submitted bool, outcome *ConvergeOutcome, savedConfig map[string]any, deadline time.Duration) string {
	if !submitted || (outcome != nil && outcome.State == ConvergeConverged) {
		return ""
	}
	mode := VisionQuantization(savedConfig)
	if outcome == nil {
		return fmt.Sprintf("The settings were saved; the vision collection's quantization change to '%s' was not confirmed within %g s and continues in the background.", mode, deadline.Seconds())
	}
	if outcome.Mode != "" {
		mode = outcome.Mode
	}
	return ConvergeFailureText(mode, outcome.Reason, outcome.Read)
}

// PostCommitMessage ports _post_commit_result's rule on a route result after
// a committed save: no text leaves it as it is; a success becomes a refusal
// with the text; a failure keeps its message first, then the text.
func PostCommitMessage(ok bool, message, text string) (bool, string) {
	if text == "" {
		return ok, message
	}
	if ok {
		return false, text
	}
	return false, message + " " + text
}

// PageRankNotAppliedText is update_dataset's answer after a failed PageRank
// store call (RC-377). The lab's reason is the store error's text (P-RC267 U8
// A10).
func PageRankNotAppliedText(pagerank int64, reason string) string {
	return fmt.Sprintf("PageRank %d was not applied to the dataset's chunks (%s); the other settings were saved. Retry.", pagerank, reason)
}
