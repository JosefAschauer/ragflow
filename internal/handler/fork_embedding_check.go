package handler

import (
	"context"
	"net/http"
	"strings"
	"time"

	"github.com/gin-gonic/gin"

	"ragflow/internal/common"
	"ragflow/internal/forkquery/route"
	"ragflow/internal/pyvalue"
)

// forkCheckJSONDepth bounds the check body's nesting (the route reads only
// two top-level keys).
const forkCheckJSONDepth = 64

// liftForkCheckDeadlines extends the connection's deadlines beyond the API
// server's (ReadTimeout 60 s, WriteTimeout 180 s) for a route that may run the
// fork's embedding check, as the fork retrieval route does
// (route/handler.go:35-61): the body read gets route.BodyTimeout. The
// returned function, called after the body read, starts the check's budget:
// its context ends at now + timeout, and the write deadline at that deadline
// plus route.WriteMargin.
func liftForkCheckDeadlines(c *gin.Context, timeout time.Duration) func() (context.Context, context.CancelFunc) {
	rc := http.NewResponseController(c.Writer)
	now := time.Now()
	_ = rc.SetReadDeadline(now.Add(route.BodyTimeout))
	_ = rc.SetWriteDeadline(now.Add(route.BodyTimeout + route.WriteMargin))
	return func() (context.Context, context.CancelFunc) {
		deadline := time.Now().Add(timeout)
		_ = rc.SetWriteDeadline(deadline.Add(route.WriteMargin))
		return context.WithDeadline(c.Request.Context(), deadline)
	}
}

// isJSONMimetype is Werkzeug's Request.is_json: application/json or
// application/*+json, parameters ignored.
func isJSONMimetype(contentType *string) bool {
	if contentType == nil {
		return false
	}
	mimetype := strings.ToLower(strings.TrimSpace(strings.SplitN(*contentType, ";", 2)[0]))
	return mimetype == "application/json" || strings.HasPrefix(mimetype, "application/") && strings.HasSuffix(mimetype, "+json")
}

// forkCheckRequest is the fork check route's reading of its body
// (dataset_api.py:1457-1461): `req = await request.get_json()` (None without a
// JSON content type; a body json.loads rejects raises BadRequest into the
// route's except), then `not req or not req.get("embd_id")`. A truthy body
// that is not an object raises at .get (AttributeError): "Internal server
// error". A truthy embd_id that is not a str is refused the same way (lab:
// the fork hands it to verify_embedding_availability). answer is "" when the
// route goes on with embdID and check_num (present: the key is in the body).
func forkCheckRequest(contentType *string, body []byte) (embdID string, checkNum any, present bool, answer string) {
	if !isJSONMimetype(contentType) {
		return "", nil, false, "`embd_id` is required."
	}
	req, err := pyvalue.JSONLoads(string(body), forkCheckJSONDepth, pyvalue.SurrogatePass)
	if err != nil {
		return "", nil, false, route.MessageInternalError
	}
	if !pyvalue.Truthy(req) {
		return "", nil, false, "`embd_id` is required."
	}
	obj, isObj := req.(*pyvalue.Dict)
	if !isObj {
		return "", nil, false, route.MessageInternalError
	}
	value, _ := obj.Get("embd_id")
	if !pyvalue.Truthy(value) {
		return "", nil, false, "`embd_id` is required."
	}
	embdID, isText := value.(string)
	if !isText {
		return "", nil, false, route.MessageInternalError
	}
	checkNum, present = obj.Get("check_num")
	return embdID, checkNum, present, ""
}

// checkForkEmbedding is the check route on the fork-profile engine
// (F-SET-4 v2 §4): the raw body read as the fork reads it, then the fork's
// check_embedding, answered as its route answers.
func (h *DatasetsHandler) checkForkEmbedding(c *gin.Context, datasetID, userID string) {
	var start func() (context.Context, context.CancelFunc)
	if timeout := h.forkDatasetRoutes.ForkEmbeddingCheckTimeout(); timeout > 0 {
		start = liftForkCheckDeadlines(c, timeout)
	}
	contentType, body, ok := readForkSettingsBody(c)
	if !ok {
		return
	}
	embdID, checkNum, present, refusal := forkCheckRequest(contentType, body)
	if refusal != "" {
		common.RespondError(c, common.CodeDataError, refusal)
		return
	}
	ctx := c.Request.Context()
	if start != nil {
		var cancel context.CancelFunc
		ctx, cancel = start()
		defer cancel()
	}
	answer := h.forkDatasetRoutes.CheckForkEmbedding(ctx, datasetID, userID, embdID, checkNum, present)
	var data any
	if answer.Data != nil {
		data = answer.Data
	}
	switch {
	case answer.Code == common.CodeSuccess:
		common.SuccessNoMessage(c, data)
	case answer.NotEffective:
		common.ForkJSONResult(c, http.StatusOK, answer.Code, answer.Message, data)
	default:
		common.RespondError(c, answer.Code, answer.Message)
	}
}
