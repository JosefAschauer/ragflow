package handler

import (
	"errors"
	"fmt"
	"io"
	"net/http"

	"github.com/gin-gonic/gin"

	"ragflow/internal/common"
	"ragflow/internal/forksettings/validate"
)

// errForkSettingsBody refuses a settings body over the validator's bound (a
// lab deviation, vision_sidecar/VALIDATE.md "Lab deviations": the fork
// admits bodies up to its MAX_CONTENT_LENGTH).
var errForkSettingsBody = fmt.Sprintf("request body over %d bytes: the lab's fork settings validator admits at most that (lab refusal fork_settings_body)", validate.MaxBody)

// readForkSettingsBody reads a fork settings route's raw body, at most
// validate.MaxBody bytes (a larger body is refused by name before the
// validator), and the raw Content-Type header (nil when absent): the worker
// decodes both as the fork does. ok false: the answer is written.
func readForkSettingsBody(c *gin.Context) (contentType *string, body []byte, ok bool) {
	if values := c.Request.Header.Values("Content-Type"); len(values) > 0 {
		value := values[0]
		contentType = &value
	}
	body, err := io.ReadAll(io.LimitReader(c.Request.Body, validate.MaxBody+1))
	if err != nil {
		writeForkRouteError(c, validate.Failure(fmt.Errorf("read the request body: %w", err)))
		return nil, nil, false
	}
	if len(body) > validate.MaxBody {
		common.RespondError(c, common.CodeDataError, errForkSettingsBody)
		return nil, nil, false
	}
	return contentType, body, true
}

// writeForkRouteError answers a fork settings route's refusal: a
// *validate.RouteError with its status, code and message, in the fork's
// get_json_result envelope (data null) when it marks one and otherwise
// without a data key; any other error as a server error.
func writeForkRouteError(c *gin.Context, err error) {
	var routeErr *validate.RouteError
	if errors.As(err, &routeErr) {
		if routeErr.JSONResult {
			common.ForkJSONResult(c, routeErr.Status, routeErr.Code, routeErr.Message, nil)
			return
		}
		common.Respond(c, routeErr.Status, routeErr.Code, nil, routeErr.Message)
		return
	}
	common.Respond(c, http.StatusOK, common.CodeServerError, nil, err.Error())
}
