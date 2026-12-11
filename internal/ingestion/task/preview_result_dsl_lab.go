package task

import (
	"fmt"
	"reflect"
)

// ResultSink is an OPTIONAL capability a ProgressSink may implement to receive
// the preview-run result DSL plus the raw pipeline run output (output["state"]
// [<id>] is each component's outputs map). The pipeline executor probes for it
// via a type assertion, so the ProgressSink contract stays unchanged and
// DB-backed (persist) sinks simply ignore it — keeping the coupling
// one-directional.
type ResultSink interface {
	SetResult(dsl map[string]any, output map[string]any)
}

// outputFormats is the priority order used to pick a component's payload key,
// mirroring NormalizeChunks (chunk_utils.go:27).
var outputFormats = []string{"chunks", "json", "text", "html", "markdown"}

// bookkeepingKeys are the TrackElapsed stamps every component's run output
// carries. They are copied into the outputs wrapper (as plain {value, type}
// entries) so the front-end timeline can render per-node elapsed times even
// for components with no recognized payload format (e.g. File).
var bookkeepingKeys = []string{"_elapsed_time", "_created_time"}

// BuildDebugResultDSL builds the `dsl` object the preview-log END marker
// carries so the front-end "View result" page can render each component's
// output.
//
// dsl is the raw canvas DSL JSON (optionally wrapped as {"dsl": {...}}). output
// is the pipeline run output keyed by component id (output[<id>] is that
// component's outputs map, which may carry chunks/json/text/html/markdown).
// The DSL definition is the operation-log one (buildPipelineLogDSL); with
// includeOutputs the fresh runtime outputs wrapper is attached to every
// component's obj.params. Without it the result carries the definition only.
func BuildDebugResultDSL(dsl string, output map[string]any, includeOutputs bool) (map[string]any, error) {
	result, err := buildPipelineLogDSL(dsl)
	if err != nil {
		return nil, fmt.Errorf("BuildDebugResultDSL: %w", err)
	}
	if !includeOutputs {
		return result, nil
	}
	built, _ := result["components"].(map[string]any)
	for id, raw := range built {
		comp, _ := raw.(map[string]any)
		obj, _ := comp["obj"].(map[string]any)
		params, _ := obj["params"].(map[string]any)
		if params == nil {
			continue
		}
		runOut, _ := lookupComponentOutput(output, id).(map[string]any)
		outputsWrapper := map[string]any{}
		if format, payload := detectFormat(runOut); format != "" {
			value := deepCopy(payload, true)
			outputsWrapper[format] = map[string]any{
				"value": value,
				"type":  pythonTypeName(value),
			}
			outputsWrapper["output_format"] = map[string]any{
				"value": format,
				"type":  pythonTypeName(format),
			}
		}
		// TrackElapsed stamps the bookkeeping pair into every component's run
		// output (internal/agent/canvas/node_body.go). Carry them into the
		// outputs wrapper as plain {value, type} entries so the front-end
		// timeline renders per-node elapsed times — it reads exactly
		// params.outputs._elapsed_time.value.
		for _, k := range bookkeepingKeys {
			if v, ok := runOut[k]; ok && v != nil {
				outputsWrapper[k] = map[string]any{"value": v, "type": pythonTypeName(v)}
			}
		}
		if len(outputsWrapper) > 0 {
			params["outputs"] = outputsWrapper
		}
	}
	return result, nil
}

// lookupComponentOutput resolves a single component's runtime output map from
// the pipeline run result.
//
// The production `pipe.Run` return value nests every component's outputs under
// output["state"][<componentID>] (finalizeResult attaches runState.Snapshot(),
// map[string]map[string]any keyed by cpn id). So the canonical lookup is
// output["state"][id].
//
// A flat keyed-by-id shape (output[id] directly) is accepted as a fallback so
// this builder stays usable for hand-built outputs in tests and any
// non-Snapshot callers; it is never produced by the real pipeline.
func lookupComponentOutput(output map[string]any, id string) any {
	// Snapshot returns map[string]map[string]any, but some callers build a
	// map[string]any-shaped state, so accept BOTH concrete types — a
	// single-type assertion would silently fail the real shape and fall through
	// to the (usually empty) top-level lookup.
	var found any
	var ok bool
	switch state := output["state"].(type) {
	case map[string]map[string]any:
		found, ok = state[id]
	case map[string]any:
		found, ok = state[id]
	}
	if ok {
		return found
	}
	// Fallback: flat shape (tests / non-Snapshot producers).
	return output[id]
}

// detectFormat returns the output key (chunks/json/text/html/markdown) present
// in a component's output map, by priority, plus the raw payload under it.
// Returns ("", nil) when the component produced no recognized output — the
// front-end then renders that step empty.
func detectFormat(out any) (string, any) {
	m, ok := out.(map[string]any)
	if !ok || m == nil {
		return "", nil
	}
	for _, f := range outputFormats {
		if v, exists := m[f]; exists && v != nil {
			return f, v
		}
	}
	return "", nil
}

// pythonTypeName returns the type string recorded next to every output value —
// str(type(value)) — for the values a Go run output carries. Every sequence
// reports "list" and every mapping "dict", regardless of the Go element type.
func pythonTypeName(v any) string {
	switch v.(type) {
	case nil:
		return "<class 'NoneType'>"
	case bool:
		return "<class 'bool'>"
	case string:
		return "<class 'str'>"
	case int, int8, int16, int32, int64, uint, uint8, uint16, uint32, uint64:
		return "<class 'int'>"
	case float32, float64:
		return "<class 'float'>"
	}
	switch reflect.TypeOf(v).Kind() {
	case reflect.Slice, reflect.Array:
		return "<class 'list'>"
	case reflect.Map:
		return "<class 'dict'>"
	}
	return fmt.Sprintf("<class '%T'>", v)
}
