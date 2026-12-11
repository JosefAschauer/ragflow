package service

import (
	pipelinepkg "ragflow/internal/ingestion/pipeline"
)

// LabPipelinePreviewEnabled reports whether the lab serves the pipeline
// preview reads (logs, component debug, agentbot logs) for canvasID. The lab
// keeps the preview of canvas rows; a built-in pipeline id from the registry
// stays refused, as it never had a community preview.
func LabPipelinePreviewEnabled(canvasID string) bool {
	registry, err := pipelinepkg.DefaultRegistry()
	if err != nil {
		return true
	}
	_, builtin := registry.Get(canvasID)
	return !builtin
}
