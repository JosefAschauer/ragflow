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

package handler

import (
	"errors"
	"net/http"
	"ragflow/internal/license"
	"regexp"
	"strings"

	"ragflow/internal/common"
	"ragflow/internal/forkquery/route"
	"ragflow/internal/service"

	"github.com/gin-gonic/gin"
	"go.uber.org/zap"
)

func respondFeatureDisabled(c *gin.Context, err error) bool {
	if !errors.Is(err, license.ErrFeatureDisabled) {
		return false
	}
	common.Respond(c, http.StatusForbidden, common.CodeForbidden, nil, err.Error())
	return true
}

// jsonInternalError logs the original error without exposing internal details.
func jsonInternalError(c *gin.Context, err error) {
	if respondFeatureDisabled(c, err) {
		return
	}
	common.Warn("handler internal error",
		zap.Error(err),
		zap.String("method", c.Request.Method),
		zap.String("path", c.Request.URL.Path),
	)
	common.RespondError(c, common.CodeServerError, common.CodeServerError.Message())
}

// datasetRetrievalPath is the fork's /api/v1/datasets/<dataset_id>/retrieval,
// which only its DELETE /datasets/<dataset_id>/<index_type> route matches:
// every other method is a Werkzeug MethodNotAllowed there (Gate Q1 deviation
// table, slice Q1-d3); DELETE and OPTIONS keep the NoRoute answer below.
var datasetRetrievalPath = regexp.MustCompile(`^/api/v1/datasets/[^/]+/retrieval$`)

var repeatedSlashes = regexp.MustCompile(`/{2,}`)

// forkRulePath is path as the fork's Werkzeug map matches it against a rule:
// repeated slashes merged (merge_slashes) and trailing slashes dropped
// (app.url_map.strict_slashes = False in the fork's API app setup).
func forkRulePath(path string) string {
	return strings.TrimRight(repeatedSlashes.ReplaceAllString(path, "/"), "/")
}

// IsForkRetrievalPath reports whether the fork routes path to its
// /api/v1/retrieval rule.
func IsForkRetrievalPath(path string) bool {
	return forkRulePath(path) == "/api/v1/retrieval"
}

// HandleNoRoute handles requests to undefined routes
func HandleNoRoute(c *gin.Context) {
	// Python parity: requests that resolve to a Werkzeug MethodNotAllowed in
	// the Python API render as HTTP 200 / code 100 with the exception's repr()
	// as the message. gin instead falls through to NoRoute, so emit the same
	// body here to keep the error paths byte-for-byte aligned.
	if isOAuthLoginNoRoute(c) ||
		(c.Request.Method == http.MethodPost && c.Request.URL.Path == "/api/v1/chats//sessions") ||
		(c.Request.Method == http.MethodPatch && strings.HasSuffix(c.Request.URL.Path, "/sessions/")) ||
		(c.Request.Method != http.MethodDelete && c.Request.Method != http.MethodOptions &&
			datasetRetrievalPath.MatchString(forkRulePath(c.Request.URL.Path))) {
		route.WriteMethodNotAllowed(c.Writer)
		return
	}

	// Log the request details on server side
	common.Logger.Warn("The requested URL was not found",
		zap.String("method", c.Request.Method),
		zap.String("path", c.Request.URL.Path),
		zap.String("query", c.Request.URL.RawQuery),
		zap.String("remote_addr", c.ClientIP()),
		zap.String("user_agent", c.Request.UserAgent()),
	)

	// Return JSON error response
	c.JSON(http.StatusNotFound, gin.H{
		"code":    404,
		"message": "Not Found: " + c.Request.URL.Path,
		"error":   "Not Found",
	})
}

// IngestionTaskErrorCode maps ingestion-task service errors to common.ErrorCode
// for HTTP responses.
func IngestionTaskErrorCode(err error) common.ErrorCode {
	var transitionErr *service.InvalidTaskTransitionError
	if errors.As(err, &transitionErr) {
		return common.CodeConflict
	}
	var conflictErr *service.TaskStatusConflictError
	if errors.As(err, &conflictErr) {
		return common.CodeConflict
	}
	if errors.Is(err, common.ErrTaskNotFound) {
		return common.CodeNotFound
	}
	return common.CodeExceptionError
}
