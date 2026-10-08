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

// Quart's form limits: MAX_FORM_PARTS (parse_qsl's max_num_fields, the
// multipart decoder's max_parts) and MAX_FORM_MEMORY_SIZE (per multipart field).
const (
	maxFormParts      = 1000
	maxFormMemorySize = 500_000
)

func tooLarge() *pyExc { return werkzeugExc("RequestEntityTooLarge", 413, "Request Entity Too Large") }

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
			return nil, tooLarge()
		}
		form = parseQSL(string(body))
	case "multipart/form-data":
		var err error
		if form, err = parseMultipart(contentType, body); err != nil {
			return nil, err
		}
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
	return pyDecode(out, "utf-8")
}

// pyDecode is bytes.decode(charset, "replace") for the charsets werkzeug's
// get_part_charset admits: an invalid UTF-8 sequence becomes one U+FFFD per
// maximal subpart, as CPython's decoder replaces.
func pyDecode(b []byte, charset string) string {
	var out strings.Builder
	switch charset {
	case "iso-8859-1":
		for _, c := range b {
			out.WriteRune(rune(c))
		}
		return out.String()
	case "ascii", "us-ascii":
		for _, c := range b {
			if c > 0x7f {
				out.WriteRune(utf8.RuneError)
			} else {
				out.WriteByte(c)
			}
		}
		return out.String()
	}
	for i := 0; i < len(b); {
		r, size := utf8.DecodeRune(b[i:])
		if r != utf8.RuneError || size > 1 {
			out.WriteRune(r)
			i += size
			continue
		}
		// The lead byte's admissible continuation ranges (Unicode Table 3-7).
		need, lo, hi := 0, byte(0x80), byte(0xbf)
		switch c := b[i]; {
		case c >= 0xc2 && c <= 0xdf:
			need = 1
		case c == 0xe0:
			need, lo = 2, 0xa0
		case c >= 0xe1 && c <= 0xec, c == 0xee, c == 0xef:
			need = 2
		case c == 0xed:
			need, hi = 2, 0x9f
		case c == 0xf0:
			need, lo = 3, 0x90
		case c >= 0xf1 && c <= 0xf3:
			need = 3
		case c == 0xf4:
			need, hi = 3, 0x8f
		}
		n := 1
		for ; n <= need && i+n < len(b) && b[i+n] >= lo && b[i+n] <= hi; n++ {
			lo, hi = 0x80, 0xbf
		}
		out.WriteRune(utf8.RuneError)
		i += n
	}
	return out.String()
}

// parseMultipart reads the form fields (parts without a filename parameter) of
// a multipart body as werkzeug's MultipartDecoder does: raw part bodies, each
// decoded by its part charset. Quart's parser is silent, so a malformed body is
// an empty form; the part and field-size limits answer 413.
func parseMultipart(contentType string, body []byte) (*object, error) {
	form := newObject()
	_, params, err := mime.ParseMediaType(contentType)
	if err != nil || params["boundary"] == "" {
		return form, nil
	}
	reader := multipart.NewReader(bytes.NewReader(body), params["boundary"])
	fields := newObject()
	for parts := 1; ; parts++ {
		part, err := reader.NextRawPart()
		if err == io.EOF {
			return fields, nil
		}
		if err != nil {
			return form, nil
		}
		disposition := part.Header.Get("Content-Disposition")
		if disposition == "" {
			return form, nil // "Missing Content-Disposition header", before the part counts
		}
		if parts > maxFormParts {
			return nil, tooLarge()
		}
		_, extra, _ := mime.ParseMediaType(disposition)
		if _, isFile := extra["filename"]; isFile {
			continue
		}
		data, err := io.ReadAll(io.LimitReader(part, maxFormMemorySize+1))
		if err != nil {
			return form, nil
		}
		if len(data) > maxFormMemorySize {
			return nil, tooLarge()
		}
		charset := "utf-8"
		if _, ctParams, err := mime.ParseMediaType(part.Header.Get("Content-Type")); err == nil {
			switch c := strings.ToLower(ctParams["charset"]); c {
			case "ascii", "us-ascii", "utf-8", "iso-8859-1":
				charset = c
			}
		}
		name := extra["name"]
		if _, seen := fields.get(name); !seen {
			fields.set(name, pyDecode(data, charset))
		}
	}
}
