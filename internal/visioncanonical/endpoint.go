package visioncanonical

import (
	"regexp"
	"slices"
	"strings"

	"golang.org/x/text/unicode/norm"

	"ragflow/internal/pyvalue"
)

// modelHostPattern is canonical_index._model_endpoint's hostname check.
var modelHostPattern = regexp.MustCompile(`^[A-Za-z0-9.-]{1,253}$`)

// ipvFuturePattern is urllib.parse._check_bracketed_host's IPvFuture literal.
var ipvFuturePattern = regexp.MustCompile(`^v[a-fA-F0-9]+\..+$`)

// maxPortDigits is CPython's int() limit for a decimal string
// (sys.get_int_max_str_digits()): a longer port text raises ValueError.
const maxPortDigits = 4300

// ModelEndpoint is the sidecar's (host, port) of a model's api_base:
// canonical_index._model_endpoint(config, schemes) over CPython 3.13.11's
// urlsplit and its hostname and port properties, step for step (P-PARSERS T2
// design D8): leading C0 controls and spaces stripped, tab/CR/LF removed
// anywhere; the scheme lowercased and in schemes; a lone bracket in the netloc
// refused; with both brackets, the host after the last "@" an IPvFuture
// literal (an IP address in brackets never passes the host pattern); a
// non-ASCII netloc whose NFKC form gains one of "/?#@:" refused; the hostname
// lowercased as Python's str.lower does and matching the sidecar's pattern;
// the port ASCII digits only, at most 4300 of them, at most 65535, and 0 or
// none as 443 for https and 80 otherwise. ok is false exactly where the
// sidecar refuses or raises. It is the one endpoint rule of every model slot
// Go sends: the query worker's (http) and the chat-shaped slots' (http,
// https), abstain included.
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
	open, closed := strings.Contains(netloc, "["), strings.Contains(netloc, "]")
	if open != closed || open && !bracketedNetlocValid(netloc) || !nfkcNetlocValid(netloc) {
		return "", 0, false
	}
	// The hostname and port properties (_hostinfo).
	hostinfo := netloc[strings.LastIndex(netloc, "@")+1:]
	var host, portText string
	if _, bracketed, found := strings.Cut(hostinfo, "["); found {
		var rest string
		host, rest, _ = strings.Cut(bracketed, "]")
		_, portText, _ = strings.Cut(rest, ":")
	} else {
		host, portText, _ = strings.Cut(hostinfo, ":")
	}
	host = pyvalue.Lower(host)
	if !modelHostPattern.MatchString(host) {
		return "", 0, false
	}
	port := 0
	if portText != "" {
		if len(portText) > maxPortDigits {
			return "", 0, false
		}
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

// bracketedNetlocValid is urllib.parse._check_bracketed_netloc for a netloc
// that holds both brackets: no text before the host's "[", only a ":" port
// after its "]", and the host an IPvFuture literal. Python's other accepted
// host, an IP address, either raises (IPv4) or holds a ":" (IPv6), which the
// host pattern refuses, so the endpoint is refused either way.
func bracketedNetlocValid(netloc string) bool {
	hostAndPort := netloc[strings.LastIndex(netloc, "@")+1:]
	var host string
	if before, bracketed, found := strings.Cut(hostAndPort, "["); found {
		if before != "" {
			return false
		}
		var port string
		host, port, _ = strings.Cut(bracketed, "]")
		if port != "" && !strings.HasPrefix(port, ":") {
			return false
		}
	} else {
		host, _, _ = strings.Cut(hostAndPort, ":")
	}
	return ipvFuturePattern.MatchString(host)
}

// nfkcNetlocValid is urllib.parse._checknetloc: a non-ASCII netloc, without
// its "@", ":", "#" and "?", must not gain any of "/?#@:" under NFKC.
func nfkcNetlocValid(netloc string) bool {
	for i := 0; i < len(netloc); i++ {
		if netloc[i] >= 0x80 {
			n := strings.NewReplacer("@", "", ":", "", "#", "", "?", "").Replace(netloc)
			normalized := norm.NFKC.String(n)
			return normalized == n || !strings.ContainsAny(normalized, "/?#@:")
		}
	}
	return true
}
