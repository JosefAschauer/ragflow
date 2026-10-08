package route

import (
	"bytes"
	"errors"
	"io"
	"mime"
	"mime/multipart"
	"strings"
	"unicode/utf8"
)

// maxFormParts is Quart's MAX_FORM_PARTS (parse_qsl's max_num_fields).
const maxFormParts = 1000

// mimetype is werkzeug's Request.mimetype: the media type before any
// parameter, stripped and lowercased.
func mimetype(contentType string) string {
	value, _, _ := strings.Cut(contentType, ";")
	return strings.ToLower(strings.TrimSpace(value))
}

// decodeBody is api_utils._coerce_request_data under Quart (get_request_json):
// the payload dict, a *pyExc where the fork raises (answered by the app's
// error handler), or a refusal where Python's text handling is not reproduced.
func decodeBody(contentType string, body []byte) (*object, error) {
	if len(body) == 0 {
		return newObject(), nil
	}
	if strings.HasPrefix(strings.ToLower(contentType), "application/json") {
		mt := mimetype(contentType)
		if mt != "application/json" && !(strings.HasPrefix(mt, "application/") && strings.HasSuffix(mt, "+json")) {
			// get_json(force=False) answers None for a non-JSON mimetype.
			return nil, newPyExc("builtins.TypeError", "JSON payload must be an object.")
		}
		if !utf8.Valid(body) {
			// get_data(as_text=True) raises UnicodeDecodeError, whose repr carries the
			// body's bytes: not reproduced.
			return nil, refused(RefuseBody)
		}
		value, err := parsePyJSON(string(body))
		switch {
		case errors.Is(err, errBadJSON):
			return nil, werkzeugExc("BadRequest", 400, "Bad Request")
		case err != nil:
			return nil, refused(RefuseBody)
		}
		switch v := value.(type) {
		case *object:
			return v, nil
		case string:
			return nil, newPyExc("builtins.AttributeError", "'str' object has no attribute 'get'")
		}
		return nil, newPyExc("builtins.TypeError", "JSON payload must be an object.")
	}
	var form *object
	switch mt := mimetype(contentType); mt {
	case "application/x-www-form-urlencoded", "application/x-url-encoded":
		if !utf8.Valid(body) || strings.Count(string(body), "&")+1 > maxFormParts {
			// Quart's urlencoded parser turns the decode error and the field limit into 413.
			return nil, werkzeugExc("RequestEntityTooLarge", 413, "Request Entity Too Large")
		}
		form = parseQSL(string(body))
	case "multipart/form-data":
		form = parseMultipart(contentType, body)
	default:
		form = newObject()
	}
	if len(form.keys) == 0 {
		return nil, newPyExc("builtins.TypeError", "Request body is not a valid form payload.")
	}
	return form, nil
}

// parseQSL is urllib.parse.parse_qsl(keep_blank_values=True) followed by
// MultiDict.to_dict(): the first value of each name.
func parseQSL(qs string) *object {
	form := newObject()
	for _, pair := range strings.Split(qs, "&") {
		if pair == "" {
			continue
		}
		name, value, _ := strings.Cut(pair, "=")
		name = unquote(strings.ReplaceAll(name, "+", " "))
		if _, seen := form.get(name); !seen {
			form.set(name, unquote(strings.ReplaceAll(value, "+", " ")))
		}
	}
	return form
}

func unhex(c byte) (byte, bool) {
	switch {
	case c >= '0' && c <= '9':
		return c - '0', true
	case c >= 'a' && c <= 'f':
		return c - 'a' + 10, true
	case c >= 'A' && c <= 'F':
		return c - 'A' + 10, true
	}
	return 0, false
}

// unquote is urllib.parse.unquote(errors="replace"): %XX escapes decoded, a
// malformed escape kept as written, invalid UTF-8 replaced.
func unquote(s string) string {
	if !strings.Contains(s, "%") {
		return s
	}
	var out []byte
	for i := 0; i < len(s); i++ {
		if s[i] == '%' && i+2 < len(s) {
			hi, ok1 := unhex(s[i+1])
			lo, ok2 := unhex(s[i+2])
			if ok1 && ok2 {
				out = append(out, hi<<4|lo)
				i += 2
				continue
			}
		}
		out = append(out, s[i])
	}
	return strings.ToValidUTF8(string(out), "\uFFFD")
}

// parseMultipart reads the form fields (parts without a filename) of a
// multipart body; Quart's parser is silent, so a malformed body is an empty form.
func parseMultipart(contentType string, body []byte) *object {
	form := newObject()
	_, params, err := mime.ParseMediaType(contentType)
	if err != nil || params["boundary"] == "" {
		return form
	}
	reader := multipart.NewReader(bytes.NewReader(body), params["boundary"])
	fields := newObject()
	for {
		part, err := reader.NextPart()
		if err == io.EOF {
			return fields
		}
		if err != nil {
			return form
		}
		if part.FileName() != "" {
			continue
		}
		data, err := io.ReadAll(part)
		if err != nil {
			return form
		}
		name := part.FormName()
		if _, seen := fields.get(name); !seen {
			fields.set(name, strings.ToValidUTF8(string(data), "\uFFFD"))
		}
	}
}
