package qdrant_test

import (
	"ragflow/internal/engine"
	"ragflow/internal/engine/qdrant"
)

// internal/engine imports this package to register it, so the interface
// assertion lives in an external test package to avoid an import cycle.
var _ engine.DocEngine = (*qdrant.DocEngine)(nil)
