package visioncanonical

import (
	"fmt"
	"testing"
)

// TestModelEndpoint pins ModelEndpoint to canonical_index._model_endpoint over
// CPython 3.13's urlsplit: the query worker's http rule and the chat-shaped
// slots' http/https rule (review_t1_fix_sol N2: Python lowercases the hostname,
// so the Kelvin sign U+212A reads as "k").
func TestModelEndpoint(t *testing.T) {
	for base, want := range map[string]string{
		" http://h":          "h:80",
		"http://h\t":         "h:80",
		"http://H\nost:9000": "host:9000",
		"http://h:0":         "h:80",
		"HTTP://h":           "h:80",
		"http://u@h:81/x":    "h:81",
		"http://h:":          "h:80",
		"\x00http://h":       "h:80",
		"http://h:65535?q#f": "h:65535",
		"http://h:000080":    "h:80",
		"http://h:0000000":   "h:80",
		"http://h:0065536":   "",
		"http://h:+80":       "",
		"http://h: 80":       "",
		"http://[::1]:5":     "",
		"http://h:99999":     "",
		"http://h:８0":        "",
		"http://h:80\x00":    "",
		"https://h":          "",
		"http:h":             "",
		"http://h_1":         "",
		"http://":            "",
		"http://Key.com/":    "key.com:80",
		"http://h /v1":       "",
	} {
		host, port, ok := ModelEndpoint(base, "http")
		got := ""
		if ok {
			got = fmt.Sprintf("%s:%d", host, port)
		}
		if got != want {
			t.Errorf("ModelEndpoint(%q, http) = %q, want %q", base, got, want)
		}
	}
	for base, want := range map[string]string{
		"https://h":                "h:443",
		"https://h:0":              "h:443",
		"https://h:":               "h:443",
		"https://h:8443/v1":        "h:8443",
		"http://h":                 "h:80",
		" https://h":               "h:443",
		"ftp://h":                  "",
		"https://my_model.example": "",
		"https://Key.com/":         "key.com:443",
	} {
		host, port, ok := ModelEndpoint(base, "http", "https")
		got := ""
		if ok {
			got = fmt.Sprintf("%s:%d", host, port)
		}
		if got != want {
			t.Errorf("ModelEndpoint(%q, http, https) = %q, want %q", base, got, want)
		}
	}
}
