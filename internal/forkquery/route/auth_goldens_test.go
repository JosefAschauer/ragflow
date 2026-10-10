package route

import (
	"encoding/json"
	"os"
	"strings"
	"testing"

	"ragflow/internal/pyvalue"
)

// authGoldens are itsdangerous's own answers (vision_sidecar/harness/
// gen_auth_goldens.py, CPython 3.13 with the production venv's itsdangerous).
type authGoldens struct {
	Python       string `json:"python"`
	Itsdangerous string `json:"itsdangerous"`
	Secret       string `json:"secret"`
	AccessToken  string `json:"access_token"`
	Cases        []struct {
		Name  string `json:"name"`
		Token string `json:"token"`
		Want  struct {
			OK    bool   `json:"ok"`
			Value string `json:"value"`
			Error string `json:"error"`
		} `json:"want"`
	} `json:"cases"`
}

func loadAuthGoldens(t *testing.T) *authGoldens {
	t.Helper()
	raw, err := os.ReadFile(sidecarDir + "/testdata/q1_auth_goldens.json")
	if err != nil {
		t.Fatal(err)
	}
	var g authGoldens
	if err := json.Unmarshal(raw, &g); err != nil {
		t.Fatal(err)
	}
	if len(g.Cases) < 50 || g.Secret == "" {
		t.Fatalf("goldens too small: %d cases", len(g.Cases))
	}
	return &g
}

// loadsAccessToken answers every recorded token as the fork's
// URLSafeTimedSerializer.loads does: str() of the decoded value, or an
// exception (the fork then tries the token as an API token).
func TestAuthGoldens(t *testing.T) {
	g := loadAuthGoldens(t)
	t.Logf("goldens of CPython %s, itsdangerous %s", g.Python, g.Itsdangerous)
	accepted, rejected := 0, 0
	for _, c := range g.Cases {
		value, err := loadsAccessToken(c.Token, g.Secret)
		switch {
		case c.Want.OK && err != nil:
			t.Errorf("%s: rejected (%v), itsdangerous decodes %q", c.Name, err, c.Want.Value)
		case !c.Want.OK && err == nil:
			t.Errorf("%s: decoded %q, itsdangerous raises %s", c.Name, pyvalue.Str(value), c.Want.Error)
		case c.Want.OK:
			accepted++
			if got := pyvalue.Str(value); got != c.Want.Value {
				t.Errorf("%s: str() = %q, want %q", c.Name, got, c.Want.Value)
			}
		default:
			rejected++
		}
	}
	if accepted < 20 || rejected < 15 {
		t.Errorf("goldens accept %d and reject %d tokens; both kinds must be represented", accepted, rejected)
	}
}

// The wrong secret rejects every accepted golden.
func TestAuthGoldensNeedTheSecret(t *testing.T) {
	g := loadAuthGoldens(t)
	for _, c := range g.Cases {
		if !c.Want.OK {
			continue
		}
		if _, err := loadsAccessToken(c.Token, g.Secret+"x"); err == nil {
			t.Errorf("%s: decoded with another secret", c.Name)
		}
	}
}

// a2bBase64 follows CPython's non-strict binascii: padding ends the decode at
// quad position 2 or 3 only, non-alphabet bytes are skipped, a quad left with
// one character or unpadded is an error.
func TestA2bBase64(t *testing.T) {
	cases := []struct {
		in   string
		want string
		ok   bool
	}{
		{"", "", true},
		{"QQ==", "A", true},
		{"QUI=", "AB", true},
		{"QUJD", "ABC", true},
		{"QQ==junk", "A", true},       // padding ends the decode
		{"Q=Q=", "", false},           // '=' at quad position 1 is skipped: the quad stays unpadded
		{"Q=UJD", "ABC", true},        // the skipped '=' costs nothing
		{"=QQ==", "A", true},          // '=' at quad position 0 is skipped
		{"QQ", "", false},             // unpadded
		{"Q", "", false},              // one character
		{"QUJD=", "ABC", true},        // '=' at position 0 after a full quad
		{"QU JD", "ABC", true},        // a space is skipped
		{"QUJD\xc3\xa9", "ABC", true}, // non-ASCII bytes are skipped
		{"QQ=", "", false},            // one pad where two are needed
		{"QQ=x=", "A\x0c", true},      // a data character resets the pads
		{"QUI=QQ==", "AB", true},      // the rest is discarded
		{"QUJ=", "AB", true},          // one pad completes a 3-character quad
		{"Q===", "", false},           // pads at quad position 1 never count: one character left
		{"QUJDQ===", "", false},       // the same after a full quad
	}
	for _, c := range cases {
		got, ok := a2bBase64([]byte(c.in))
		if ok != c.ok || (ok && string(got) != c.want) {
			t.Errorf("a2b_base64(%q) = %q %v, want %q %v", c.in, got, ok, c.want, c.ok)
		}
	}
	// pyBase64Decode pads on the raw length and translates the URL-safe alphabet.
	if got, ok := pyBase64Decode([]byte("-_8")); !ok || !strings.EqualFold(string(got), "\xfb\xff") {
		t.Errorf("pyBase64Decode(-_8) = %x %v", got, ok)
	}
}
