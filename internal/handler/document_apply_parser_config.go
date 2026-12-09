package handler

import (
	"fmt"
	"strings"

	"ragflow/internal/common"

	"github.com/gin-gonic/gin"
)

// ApplyDatasetParserConfig handles POST /api/v1/datasets/:dataset_id/documents/apply-parser-config.
func (h *DocumentHandler) ApplyDatasetParserConfig(c *gin.Context) {
	common.StartOperationLog(c, "apply_dataset_parser_config")
	defer common.FinishOperationLog(c)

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
	// The body is optional and only the enterprise build reads it: the open
	// source build keeps no version history, so there is nothing to compare the
	// saved settings against and the request body is not parsed at all.
	parserConfigDefaults, parseErr := parserConfigDefaultsFromRequest(c)
	if parseErr != nil {
		common.RespondError(c, common.CodeArgumentError, parseErr.Error())
		return
	}
	result, code, err := h.documentService.ApplyDatasetParserConfig(c.Request.Context(), datasetID, parserConfigDefaults)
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
