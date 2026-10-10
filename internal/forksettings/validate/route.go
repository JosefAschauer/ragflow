package validate

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"math/big"
	"net/http"
	"strings"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/pyvalue"
)

// Validator runs the fork's request model for one route's request (*Client,
// Bounded; fakes in tests).
type Validator interface {
	Validate(ctx context.Context, req Request) (*Answer, error)
}

// ErrNotConfigured is the settings routes' refusal while no validator runs
// (fork_sidecar.validate absent or the API process stopping; plan v2 F24).
var ErrNotConfigured = errors.New("fork validator: fork_sidecar.validate is not configured; settings of fork-profile datasets cannot be validated")

// Validators returns the API process's validator. The default refuses by
// name; the API mode installs the pool's (cmd startForkValidate) and restores
// the default when it stops.
var Validators = func() (Validator, error) { return nil, ErrNotConfigured }

// Bounded is a Validator whose every call, queue wait included, is bounded by
// Timeout (fork_sidecar.validate.timeout).
type Bounded struct {
	Client  *Client
	Timeout time.Duration
}

func (b Bounded) Validate(ctx context.Context, req Request) (*Answer, error) {
	ctx, cancel := context.WithTimeout(ctx, b.Timeout)
	defer cancel()
	return b.Client.Validate(ctx, req)
}

// RouteError is how a settings route answers when the validator ends it: the
// HTTP status, the response code and the message.
type RouteError struct {
	Status  int
	Code    common.ErrorCode
	Message string
}

func (e *RouteError) Error() string { return e.Message }

// Failure is the route's answer when the validator could not answer (not
// configured, busy, deadline, crash, protocol, a lab boundary, a request over
// the bounds): a lab failure by name, never a fork answer.
func Failure(err error) *RouteError {
	return &RouteError{Status: http.StatusOK, Code: common.CodeServerError, Message: "fork settings validator: " + err.Error()}
}

// DatasetRouteError is a dataset route's (create, update) answer to a, nil
// when a is a success. The fork's message is code 101
// (get_error_argument_result, dataset_api.py:149-150, 303-304), and so are
// the lab's top-level ext refusals (F-SET-8: a refused key, or the admitted
// keys' validation message). An exception the route does not catch goes to
// the app's handler (server_error_response).
func DatasetRouteError(a *Answer) *RouteError {
	switch {
	case a.OK:
		return nil
	case a.Error != nil:
		return ServerErrorResponse(a.Error)
	case a.RefusedKey != "":
		return &RouteError{Status: http.StatusOK, Code: common.CodeArgumentError, Message: fmt.Sprintf(
			"ext key '%s' is not admitted (%s): top-level ext takes the request model's fields except ext, dataset_id, chunk_method, embedding_model and auto_metadata_config (lab rule F-SET-8)",
			a.RefusedKey, a.Reason)}
	}
	return &RouteError{Status: http.StatusOK, Code: common.CodeArgumentError, Message: a.Message}
}

// DocumentEarlyError is the document PATCH's answer before its ownership
// checks: an exception of get_request_json (server_error_response) or the
// route's explicit null-name refusal (code 102, document_api.py:278-279). nil:
// the route goes on to the ownership checks.
func DocumentEarlyError(a *Answer) *RouteError {
	switch {
	case a.OK:
		return nil
	case a.Error != nil:
		return ServerErrorResponse(a.Error)
	case a.Stage == StageName:
		return &RouteError{Status: http.StatusOK, Code: common.CodeDataError, Message: a.Message}
	}
	return nil
}

// DocumentModelError is the document PATCH's answer after its ownership
// checks: UpdateDocumentReq's message with code 102 (document_api.py:292-295).
func DocumentModelError(a *Answer) *RouteError {
	if a.OK || a.Stage != StageModel {
		return nil
	}
	return &RouteError{Status: http.StatusOK, Code: common.CodeDataError, Message: a.Message}
}

// ServerErrorResponse ports api_utils.server_error_response (the fork app's
// handler of an exception a route does not catch): 401 when the exception's
// code is 401 or its repr names it, the index-not-found and not_found texts,
// otherwise code 100 with the repr.
func ServerErrorResponse(e *ForkError) *RouteError {
	lower := pyvalue.Lower(e.Repr)
	if codeIs401(e.Code) || strings.Contains(lower, "unauthorized") || strings.Contains(lower, "401") {
		return &RouteError{Status: http.StatusUnauthorized, Code: common.CodeUnauthorized, Message: "Unauthorized"}
	}
	if strings.Contains(e.Repr, "index_not_found_exception") {
		return &RouteError{Status: http.StatusOK, Code: common.CodeExceptionError, Message: "No chunk found, please upload file and parse it."}
	}
	if strings.Contains(e.Str, "not_found") {
		return &RouteError{Status: http.StatusOK, Code: common.CodeDataError, Message: "No chunk found! Check the chunk status please!"}
	}
	return &RouteError{Status: http.StatusOK, Code: common.CodeExceptionError, Message: e.Repr}
}

// codeIs401 is `getattr(e, "code", None) == 401` on the error frame's code (a
// JSON number equal to 401; a boolean, string or null never is).
func codeIs401(raw json.RawMessage) bool {
	if !is(raw, '0') {
		return false
	}
	f, ok := new(big.Float).SetString(string(bytes.TrimSpace(raw)))
	return ok && f.Cmp(big.NewFloat(401)) == 0
}
