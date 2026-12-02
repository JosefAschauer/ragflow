package visioncanonical

import (
	"regexp"
	"slices"
	"strings"

	"ragflow/internal/pyvalue"
)

// modelHostPattern is canonical_index._model_endpoint's hostname check.
var modelHostPattern = regexp.MustCompile(`^[A-Za-z0-9.-]{1,253}$`)

// ModelEndpoint is the sidecar's (host, port) of a model's api_base:
// canonical_index._model_endpoint(config, schemes) over CPython 3.13's urlsplit
// (leading C0 controls and spaces stripped, tab/CR/LF removed, the scheme
// lowercased, the hostname lowercased as Python's str.lower does, port 0 or
// none as 443 for https and 80 otherwise). ok is false where the sidecar
// refuses or raises. It is the one endpoint rule of every model slot Go sends:
// the query worker's (http) and the chat-shaped slots' (http, https).
func ModelEndpoint(base string, schemes ...string) (string, int, bool) {
	s := strings.TrimLeftFunc(base, func(r rune) bool { return r <= ' ' })
	s = strings.NewReplacer("\t", "", "\r", "", "\n", "").Replace(s)
	scheme := ""
	if i := strings.IndexByte(s, ':'); i > 0 && (s[0]|0x20 >= 'a' && s[0]|0x20 <= 'z') {
		valid := true
		for _, c := range []byte(s[:i]) {
			lower := c | 0x20
			if !(lower >= 'a' && lower <= 'z' || c >= '0' && c <= '9' || c == '+' || c == '-' || c == '.') {
				valid = false
				break
			}
		}
		if valid {
			scheme, s = strings.ToLower(s[:i]), s[i+1:]
		}
	}
	if !slices.Contains(schemes, scheme) || !strings.HasPrefix(s, "//") {
		return "", 0, false
	}
	netloc := s[2:]
	if i := strings.IndexAny(netloc, "/?#"); i >= 0 {
		netloc = netloc[:i]
	}
	hostinfo := netloc[strings.LastIndex(netloc, "@")+1:]
	host, portText, _ := strings.Cut(hostinfo, ":")
	host = pyvalue.Lower(host)
	if !modelHostPattern.MatchString(host) {
		return "", 0, false
	}
	port := 0
	if portText != "" {
		for _, c := range []byte(portText) {
			if c < '0' || c > '9' {
				return "", 0, false
			}
			// Leading zeros are allowed (int("000080") is 80); past 65535 is a ValueError.
			if port = port*10 + int(c-'0'); port > 65535 {
				return "", 0, false
			}
		}
	}
	if port == 0 {
		port = 80
		if scheme == "https" {
			port = 443
		}
	}
	return host, port, true
}
