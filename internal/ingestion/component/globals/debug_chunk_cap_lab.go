package globals

import "context"

// DebugChunkCapKey is the run-input key (seeded into CanvasState.Globals)
// carrying the pipeline-preview chunk cap: when >= 1, a chunker node in a
// preview run emits at most this many leading chunks. 0 means "no cap" (no
// chunker, or cap disabled). The chunker decorator reads it via DebugChunkCap;
// the executor seeds the default into run inputs only for a preview run.
const DebugChunkCapKey = "debug_chunk_cap"

// DebugChunkCap reads the pipeline-preview chunk cap from CanvasState.Globals.
// Returns 0 when no cap is set (no preview run, no chunker node, or cap
// disabled). The stored value is normally an int (Go-side default); a
// JSON-decoded override may arrive as float64, both are accepted.
func DebugChunkCap(ctx context.Context) int {
	if st := canvasStateFromContext(ctx); st != nil {
		if v, ok := st.GetGlobal(DebugChunkCapKey); ok {
			switch n := v.(type) {
			case int:
				return n
			case int64:
				return int(n)
			case float64:
				return int(n)
			}
		}
	}
	return 0
}
