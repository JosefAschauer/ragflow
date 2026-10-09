package route

import (
	"context"
	"io"
	"net/http"
	"time"

	"ragflow/internal/common"
)

// The fork's Quart budgets the handler applies to its own connection: the
// body read (BODY_TIMEOUT, QUART_BODY_TIMEOUT unset in production) and the
// margin after the request's deadline within which the answer is written.
const (
	BodyTimeout = 600 * time.Second
	WriteMargin = 30 * time.Second
)

// Handler serves the fork's POST /api/v1/retrieval over HTTP, outside
// upstream's authentication middleware: method, then the fork's
// login_required, then the bounded body, then the shell (plan q1d3 v2 A6).
// It extends its connection's deadlines beyond the API server's (v4 C7, C8).
type Handler struct {
	Shell *Shell
	Auth  AuthStore
	// Secret answers settings.get_secret_key() for the JWT block.
	Secret func(context.Context) (string, error)
	// MaxContentLength is the fork's MAX_CONTENT_LENGTH.
	MaxContentLength int64
}

func (h *Handler) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	now := h.Shell.now()()
	rc := http.NewResponseController(w)
	_ = rc.SetReadDeadline(now.Add(BodyTimeout))
	_ = rc.SetWriteDeadline(now.Add(BodyTimeout + WriteMargin))
	req := Request{Method: r.Method, ContentType: r.Header.Get("Content-Type")}
	if r.Method == http.MethodPost {
		authorization := r.Header.Get("Authorization")
		if _, err := r.Cookie("session"); err == nil && authorization == "" {
			// The fork would read its signed Quart session (set only by its
			// OAuth/OIDC callbacks); the lab issues none (deviation session_cookie).
			common.Warn("fork retrieval: session cookie without Authorization answered as unauthenticated")
		}
		req.UserID = Authenticate(r.Context(), h.Auth, h.Secret, authorization)
		if req.UserID != "" {
			body, over, err := h.readBody(r)
			switch {
			case over:
				write(w, BodyTooLarge())
				return
			case err != nil:
				// The body ended before its declared or chunked end: the client is
				// gone or malformed; Quart's answer to this is not recorded.
				write(w, serverErrorResponse(werkzeugExc("BadRequest", 400, "Bad Request")))
				return
			}
			req.Body = body
			req.Deadline = h.Shell.Deadline(h.Shell.now()())
			_ = rc.SetWriteDeadline(req.Deadline.Add(WriteMargin))
		}
	}
	write(w, h.Shell.Serve(r.Context(), req))
}

// readBody reads at most MaxContentLength bytes: a longer declared length is
// refused unread, a longer chunked body at its limit+1 byte.
func (h *Handler) readBody(r *http.Request) (body []byte, over bool, err error) {
	if r.ContentLength > h.MaxContentLength {
		return nil, true, nil
	}
	body, err = io.ReadAll(io.LimitReader(r.Body, h.MaxContentLength+1))
	if err != nil {
		return nil, false, err
	}
	if int64(len(body)) > h.MaxContentLength {
		return nil, true, nil
	}
	return body, false, nil
}

// methodNotAllowed is the fork's answer to a request its Werkzeug map routes
// to a rule without the request's method: the app's exception handler renders
// the MethodNotAllowed (HTTP 200, code 100, data null, jsonify's newline).
func methodNotAllowed() Response {
	return serverErrorResponse(werkzeugExc("MethodNotAllowed", 405, "Method Not Allowed"))
}

// WriteMethodNotAllowed writes the fork's MethodNotAllowed answer with the
// fork's headers.
func WriteMethodNotAllowed(w http.ResponseWriter) { write(w, methodNotAllowed()) }

func write(w http.ResponseWriter, resp Response) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(resp.Status)
	_, _ = w.Write(resp.Body)
}
