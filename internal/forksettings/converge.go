package forksettings

// The vision quantization converge of the settings route (RC-357, invariant
// 292; P-RC267 U8): after a committed save the current generation's vision
// collection is brought to the dataset row's quantization mode.

// The strict collection reader's answers besides a mode
// (qdrant_conn.py vision_quantization_state; vision_quantization_converge.py
// COLLECTION_LEVEL). internal/engine/qdrant answers the same literals; its
// external test pins the equality.
const (
	VisionStateMismatch               = "mismatch"
	VisionStateUnknownCollectionLevel = "unknown-collection-level"
)
