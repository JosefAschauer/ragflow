package route

import (
	"bytes"
	"errors"
	"regexp"
	"strings"
	"unicode/utf8"

	"ragflow/internal/pyvalue"
)

// Quart's form limits: MAX_FORM_PARTS (parse_qsl's max_num_fields, the
// multipart decoder's max_parts) and MAX_FORM_MEMORY_SIZE (per multipart field).
const (
	maxFormParts      = 1000
	maxFormMemorySize = 500_000
)

func tooLarge() *pyExc { return werkzeugExc("RequestEntityTooLarge", 413, "Request Entity Too Large") }

// BodyTooLarge is the fork's answer to a body over MAX_CONTENT_LENGTH:
// request.get_data() raises RequestEntityTooLarge, which the app's exception
// handler answers as HTTP 200, code 100 with the exception's repr.
func BodyTooLarge() Response { return serverErrorResponse(tooLarge()) }

// mimetype is werkzeug's Request.mimetype: the media type before any
// parameter, stripped and lowercased.
func mimetype(contentType string) string {
	value, _ := parseOptionsHeader(latin1(contentType))
	return pyvalue.Lower(value)
}

// decodeBody is api_utils._coerce_request_data under Quart (get_request_json):
// the payload dict, a *pyExc where the fork raises (answered by the app's
// error handler), or a refusal where Python's text handling is not reproduced.
func decodeBody(contentType string, body []byte) (*pyvalue.Dict, error) {
	if len(body) == 0 {
		return pyvalue.NewDict(), nil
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
		value, err := pyvalue.JSONLoads(string(body), maxJSONDepth, pyvalue.SurrogateRefuse)
		switch {
		case errors.Is(err, pyvalue.ErrJSONSyntax), errors.Is(err, pyvalue.ErrIntDigits):
			// get_json answers every ValueError of json.loads with BadRequest.
			return nil, werkzeugExc("BadRequest", 400, "Bad Request")
		case err != nil:
			return nil, refused(RefuseBody)
		}
		switch v := value.(type) {
		case *pyvalue.Dict:
			return v, nil
		case string:
			return nil, newPyExc("builtins.AttributeError", "'str' object has no attribute 'get'")
		}
		return nil, newPyExc("builtins.TypeError", "JSON payload must be an object.")
	}
	var form *pyvalue.Dict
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
		form = pyvalue.NewDict()
	}
	if form.Len() == 0 {
		return nil, newPyExc("builtins.TypeError", "Request body is not a valid form payload.")
	}
	return form, nil
}

// parseQSL is urllib.parse.parse_qsl(keep_blank_values=True) followed by
// MultiDict.to_dict(): the first value of each name.
func parseQSL(qs string) *pyvalue.Dict {
	form := pyvalue.NewDict()
	for _, pair := range strings.Split(qs, "&") {
		if pair == "" {
			continue
		}
		name, value, _ := strings.Cut(pair, "=")
		name = unquote(strings.ReplaceAll(name, "+", " "))
		if _, seen := form.Get(name); !seen {
			form.Set(name, unquote(strings.ReplaceAll(value, "+", " ")))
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

// unquote is urllib.parse.unquote(s): utf-8 with errors="replace".
func unquote(s string) string { return pyUnquote(s, "utf-8") }

// pyUnquote is urllib.parse.unquote(s, encoding, errors="replace"): each run
// of ASCII characters is percent-decoded to bytes (a malformed escape kept as
// written) and decoded; other characters pass through.
func pyUnquote(s, encoding string) string {
	if !strings.Contains(s, "%") {
		return s
	}
	var out strings.Builder
	for i := 0; i < len(s); {
		if s[i] >= utf8.RuneSelf {
			_, size := utf8.DecodeRuneInString(s[i:])
			out.WriteString(s[i : i+size])
			i += size
			continue
		}
		j := i
		for j < len(s) && s[j] < utf8.RuneSelf {
			j++
		}
		run := s[i:j]
		var raw []byte
		for k := 0; k < len(run); k++ {
			if run[k] == '%' && k+2 < len(run) {
				hi, ok1 := unhex(run[k+1])
				lo, ok2 := unhex(run[k+2])
				if ok1 && ok2 {
					raw = append(raw, hi<<4|lo)
					k += 2
					continue
				}
			}
			raw = append(raw, run[k])
		}
		out.WriteString(pyDecode(raw, encoding))
		i = j
	}
	return out.String()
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

// latin1 is a header value as Python sees it: each byte one code point.
func latin1(s string) string {
	runes := make([]rune, len(s))
	for i := 0; i < len(s); i++ {
		runes[i] = rune(s[i])
	}
	return string(runes)
}

// werkzeug.http.parse_options_header's patterns (re.ASCII).
var (
	optionKey      = regexp.MustCompile("^([\\w!#$%&'*+\\-.^`|~]+)=")
	optionToken    = regexp.MustCompile("^[\\w!#$%&'*+\\-.^`|~]+")
	optionCharset  = regexp.MustCompile("^([\\w!#$%&*+\\-.^`|~]*)'[\\w!#$%&*+\\-.^`|~]*'([\\w!#$%&'*+\\-.^`|~]+)")
	optionContinue = regexp.MustCompile(`\*(\d+)$`)
)

// parseOptionsHeader is werkzeug.http.parse_options_header: the value before
// the first ";" and the valid key=value parameters (keys lowercased, RFC 2231
// charsets and continuations, quotes removed); invalid parts are skipped.
func parseOptionsHeader(value string) (string, map[string]string) {
	options := map[string]string{}
	head, rest, _ := strings.Cut(value, ";")
	head, rest = pyvalue.Strip(head), pyvalue.Strip(rest)
	if head == "" || rest == "" {
		return head, options
	}
	type part struct{ key, value string }
	var parts []part
	for {
		if m := optionKey.FindStringSubmatchIndex(rest); m != nil {
			key := pyvalue.Lower(rest[m[2]:m[3]])
			rest = rest[m[1]:]
			if token := optionToken.FindString(rest); token != "" {
				parts = append(parts, part{key, token})
			} else if strings.HasPrefix(rest, `"`) {
				for pos := 1; pos < len(rest); {
					if strings.HasPrefix(rest[pos:], `\\`) || strings.HasPrefix(rest[pos:], `\"`) {
						pos += 2
					} else if rest[pos] == '"' {
						parts = append(parts, part{key, rest[:pos+1]})
						rest = rest[pos+1:]
						break
					} else {
						pos++
					}
				}
			}
		}
		end := strings.Index(rest, ";")
		if end == -1 {
			break
		}
		rest = strings.TrimLeftFunc(rest[end+1:], pyvalue.IsSpace)
	}
	var encoding, continued string
	for _, p := range parts {
		key, val := p.key, p.value
		if strings.HasSuffix(key, "*") {
			key = key[:len(key)-1]
			if m := optionCharset.FindStringSubmatch(val); m != nil {
				encoding, val = pyvalue.Lower(m[1]), m[2]
			}
			if encoding == "" {
				encoding = continued
			}
			switch encoding {
			case "ascii", "us-ascii", "utf-8", "iso-8859-1":
				continued = encoding
				val = pyUnquote(val, encoding)
			}
		}
		if len(val) >= 1 && val[0] == '"' && val[len(val)-1] == '"' {
			// A lone '"' is both ends: pv[1:-1] is "". Three chained replaces, in
			// order, as Python's.
			val = strings.ReplaceAll(val[1:max(1, len(val)-1)], `\\`, `\`)
			val = strings.ReplaceAll(strings.ReplaceAll(val, `\"`, `"`), "%22", `"`)
		}
		if m := optionContinue.FindStringIndex(key); m != nil {
			key = key[:m[0]]
			options[key] += val
		} else {
			options[key] = val
		}
	}
	return head, options
}

// werkzeug.sansio.multipart's patterns: CRLF, LF or CR line breaks.
const lineBreak = `(?:\r\n|\n|\r)`

var (
	blankLine          = regexp.MustCompile(`\r\n\r\n|\r\r|\n\n`)
	leadingLineBreak   = regexp.MustCompile(`^` + lineBreak)
	headerContinuation = regexp.MustCompile(lineBreak + `[ \t]`)
)

// multipartHeaders is MultipartDecoder._parse_headers: continuation lines
// joined, one header per line, each line stripped and decoded as strict UTF-8
// (a UnicodeDecodeError is a ValueError: ok false).
func multipartHeaders(raw []byte) (headers [][2]string, ok bool) {
	raw = headerContinuation.ReplaceAll(raw, []byte(" "))
	for len(raw) > 0 {
		end, next := len(raw), len(raw)
		if i := bytes.IndexAny(raw, "\r\n"); i >= 0 {
			end, next = i, i+1
			if raw[i] == '\r' && i+1 < len(raw) && raw[i+1] == '\n' {
				next = i + 2
			}
		}
		line := bytes.Trim(raw[:end], " \t\n\r\v\f")
		raw = raw[next:]
		if len(line) == 0 {
			continue
		}
		if !utf8.Valid(line) {
			return nil, false
		}
		name, value, _ := strings.Cut(string(line), ":")
		headers = append(headers, [2]string{pyvalue.Strip(name), pyvalue.Strip(value)})
	}
	return headers, true
}

// header is werkzeug's Headers[name]: the first value, names compared lowercased.
func header(headers [][2]string, name string) (string, bool) {
	for _, h := range headers {
		if pyvalue.Lower(h[0]) == name {
			return h[1], true
		}
	}
	return "", false
}

// parseMultipart is Quart's MultiPartParser.parse over werkzeug's
// MultipartDecoder with the whole body in one chunk: the form fields (parts
// without a filename parameter, first value per name), each decoded by its
// part charset with errors="replace". The parser is silent, so a ValueError
// (no boundary, a part without Content-Disposition, a header that is not
// UTF-8) is an empty form; a part that the body ends inside is dropped; the
// part and field-size limits answer 413. A part without a name (werkzeug's
// None) is stored under "", which no route field reads.
func parseMultipart(contentType string, body []byte) (*pyvalue.Dict, error) {
	empty := pyvalue.NewDict()
	_, params := parseOptionsHeader(latin1(contentType))
	boundary := params["boundary"]
	for i := 0; i < len(boundary); i++ {
		if boundary[i] >= utf8.RuneSelf {
			return empty, nil // .encode("ascii") raises
		}
	}
	if boundary == "" {
		return empty, nil
	}
	quoted := regexp.QuoteMeta(boundary)
	tail := `(--[ \t\f\v]*` + lineBreak + `?|[ \t\f\v]*` + lineBreak + `)`
	preambleRe := regexp.MustCompile(lineBreak + `?--` + quoted + tail)
	boundaryRe := regexp.MustCompile(lineBreak + `--` + quoted + tail)
	marker := []byte("--" + boundary)
	const (
		statePreamble = iota
		statePart
		stateDataStart
		stateData
		stateEpilogue
	)
	state, buf := statePreamble, body
	// lastPartial is _last_partial_boundary_index.
	lastPartial := func(data []byte) int {
		complete := len(data) - len("\r\n--"+boundary)
		index := len(data)
		for _, c := range []byte{'\n', '\r'} {
			if i := bytes.LastIndexByte(data, c); i >= 0 && i >= complete {
				index = min(index, i)
			}
		}
		return index
	}
	// parseData is _parse_data on the buffer.
	parseData := func(start bool) ([]byte, int, bool) {
		dataStart := 0
		if start {
			if m := leadingLineBreak.FindIndex(buf); m != nil {
				dataStart = m[1]
			}
		}
		if !bytes.Contains(buf, marker) {
			end := lastPartial(buf[dataStart:]) + dataStart
			return buf[dataStart:end], end, true
		}
		m := boundaryRe.FindSubmatchIndex(buf)
		if m == nil {
			end := lastPartial(buf[dataStart:]) + dataStart
			return buf[dataStart:end], end, true
		}
		state = statePart
		if bytes.HasPrefix(buf[m[2]:m[3]], []byte("--")) {
			state = stateEpilogue
		}
		if m[0] < dataStart {
			return nil, m[1], false
		}
		return buf[dataStart:m[0]], m[1], false
	}
	form := pyvalue.NewDict()
	parts := 0
	var name, charset string
	var value []byte
	isField := false
	for {
		switch state {
		case statePreamble:
			m := preambleRe.FindSubmatchIndex(buf)
			if m == nil {
				return form, nil
			}
			state = statePart
			if bytes.HasPrefix(buf[m[2]:m[3]], []byte("--")) {
				state = stateEpilogue
			}
			buf = buf[m[1]:]
		case statePart:
			m := blankLine.FindIndex(buf)
			if m == nil {
				return form, nil
			}
			headers, ok := multipartHeaders(buf[:m[0]])
			buf = buf[(m[0]+m[1])/2:]
			if !ok {
				return empty, nil
			}
			disposition, present := header(headers, "content-disposition")
			if !present {
				return empty, nil
			}
			_, extra := parseOptionsHeader(disposition)
			_, isFile := extra["filename"]
			isField, name, value, charset = !isFile, extra["name"], nil, "utf-8"
			if ct, _ := header(headers, "content-type"); ct != "" {
				_, ctParams := parseOptionsHeader(ct)
				switch c := pyvalue.Lower(ctParams["charset"]); c {
				case "ascii", "us-ascii", "utf-8", "iso-8859-1":
					charset = c
				}
			}
			state = stateDataStart
			parts++
			if parts > maxFormParts {
				return nil, tooLarge()
			}
		case stateDataStart, stateData:
			start := state == stateDataStart
			data, del, more := parseData(start)
			buf = buf[del:]
			if !start && len(data) == 0 && more {
				return form, nil // NeedData: the body ends inside this part
			}
			if start && more {
				state = stateData
			}
			if isField {
				value = append(value, data...)
				if len(value) > maxFormMemorySize {
					return nil, tooLarge()
				}
			}
			if !more && isField {
				if _, seen := form.Get(name); !seen {
					form.Set(name, pyDecode(value, charset))
				}
			}
		case stateEpilogue:
			return form, nil
		}
	}
}
