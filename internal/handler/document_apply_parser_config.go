package handler

import (
	"fmt"
	"strings"

	"ragflow/internal/common"

	"github.com/gin-gonic/gin"
)

// ApplyDatasetParserConfig handles POST /api/v1/datasets/:dataset_id/documents/apply-parser-config.
func (h *DocumentHandler) ApplyDatasetParserConfig(c *gin.Context) {
	_, code, message := GetUser(c)
	if code != common.CodeSuccess {
		common.RespondError(c, code, message)
		return
	}
	datasetID := strings.TrimSpace(c.Param("dataset_id"))
	if datasetID == "" {
		common.RespondError(c, common.CodeArgumentError, "dataset_id is required")
		return
	}
	result, code, err := h.documentService.ApplyDatasetParserConfig(c.Request.Context(), datasetID)
	if err != nil {
		common.RespondError(c, code, err.Error())
		return
	}
	message = "Parser settings applied. Re-parse files manually to update their content."
	if result.ReparseRequiredDocuments > 0 {
		message = fmt.Sprintf("Parser settings applied. %d parsed files keep their settings because applying them would reset the file; "+
			"changing them per file resets the file. Re-parse files manually to update their content.", result.ReparseRequiredDocuments)
	}
	common.RespondSuccess(c, result, message)
}
