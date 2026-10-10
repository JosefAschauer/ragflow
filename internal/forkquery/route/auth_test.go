package route

import (
	"context"
	"errors"
	"reflect"
	"strings"
	"testing"

	"ragflow/internal/pyvalue"
)

// fakeAuthStore is an AuthStore whose answers (and failures) are scripted.
type fakeAuthStore struct {
	byToken  map[string]*AuthUser
	byID     map[string]*AuthUser
	apiToken map[string]string // token -> tenant id
	userErr  error
	apiErr   error
	calls    []string
}

func (f *fakeAuthStore) UserByAccessToken(_ context.Context, token string) (*AuthUser, error) {
	f.calls = append(f.calls, "user_by_token")
	if f.userErr != nil {
		return nil, f.userErr
	}
	return f.byToken[token], nil
}

func (f *fakeAuthStore) APITokenTenant(_ context.Context, token string) (string, bool, error) {
	f.calls = append(f.calls, "api_token")
	if f.apiErr != nil {
		return "", false, f.apiErr
	}
	tenant, ok := f.apiToken[token]
	return tenant, ok, nil
}

func (f *fakeAuthStore) UserByID(_ context.Context, id string) (*AuthUser, error) {
	f.calls = append(f.calls, "user_by_id")
	if f.userErr != nil {
		return nil, f.userErr
	}
	return f.byID[id], nil
}

func fixedSecret(secret string) func(context.Context) (string, error) {
	return func(context.Context) (string, error) { return secret, nil }
}

func goldenToken(t *testing.T, name string) (token, secret, accessToken string) {
	t.Helper()
	g := loadAuthGoldens(t)
	for _, c := range g.Cases {
		if c.Name == name {
			return c.Token, g.Secret, g.AccessToken
		}
	}
	t.Fatalf("no auth golden %q", name)
	return "", "", ""
}

// Authenticate follows _load_user (vendor/api/apps/__init__.py:150-235):
// bearer split, the JWT block (decoded tokens answer there, exceptions fall
// through), the API-token block, each with the fork's status and token rules.
func TestAuthenticate(t *testing.T) {
	token, secret, accessToken := goldenToken(t, "fresh")
	aged, _, _ := goldenToken(t, "48 h old")
	short, _, _ := goldenToken(t, "payload short string")
	blank, _, _ := goldenToken(t, "payload blank string")
	tampered, _, _ := goldenToken(t, "tampered payload")
	user := &AuthUser{ID: "user-1", AccessToken: accessToken}
	newStore := func() *fakeAuthStore {
		return &fakeAuthStore{byToken: map[string]*AuthUser{accessToken: user}, byID: map[string]*AuthUser{"tenant-1": {ID: "tenant-1", AccessToken: "stored-token"}},
			apiToken: map[string]string{"api-key": "tenant-1"}}
	}
	cases := []struct {
		name   string
		header string
		mutate func(*fakeAuthStore)
		secret func(context.Context) (string, error)
		want   string
		calls  []string
	}{
		{"no header: the session fallback the lab never has", "", nil, nil, "", nil},
		{"JWT without bearer", token, nil, nil, "user-1", []string{"user_by_token"}},
		{"JWT with bearer", "Bearer " + token, nil, nil, "user-1", []string{"user_by_token"}},
		{"bearer is case-insensitive", "BEARER " + token, nil, nil, "user-1", []string{"user_by_token"}},
		{"bearer with several spaces", "bearer   " + token, nil, nil, "user-1", []string{"user_by_token"}},
		{"bearer with a tab is a raw token", "Bearer\t" + token, nil, nil, "", []string{"api_token"}},
		{"bearer alone", "Bearer ", nil, nil, "", nil},
		{"bearer then only spaces", "Bearer    ", nil, nil, "", nil},
		// Trailing whitespace an HTTP server leaves (obs-text bytes, latin-1
		// decoded) stays on the token: here 5 UTF-8 bytes after the 27-character
		// signature, which itsdangerous cannot decode, so the fork tries the
		// suffixed token as an API token and finds no user.
		{"bearer token keeps its trailing Unicode whitespace", "Bearer " + token + " \xa0\xa0", nil, nil, "", []string{"api_token"}},
		{"aged JWT never expires", aged, nil, nil, "user-1", []string{"user_by_token"}},
		{"decoded short token: no API attempt", short, nil, nil, "", nil},
		{"decoded blank token: no API attempt", blank, nil, nil, "", nil},
		{"decoded unknown token: no API attempt", token, func(s *fakeAuthStore) { s.byToken = nil }, nil, "", []string{"user_by_token"}},
		{"decoded token of a user without a stored token", token, func(s *fakeAuthStore) { s.byToken[accessToken] = &AuthUser{ID: "user-1", AccessToken: "  "} }, nil, "", []string{"user_by_token"}},
		{"JWT lookup error falls through", token, func(s *fakeAuthStore) { s.userErr = errors.New("db down") }, nil, "", []string{"user_by_token", "api_token"}},
		{"secret unavailable falls through to an API token", "api-key", nil, func(context.Context) (string, error) { return "", errors.New("no key") }, "tenant-1", []string{"api_token", "user_by_id"}},
		{"tampered JWT falls through", tampered, nil, nil, "", []string{"api_token"}},
		{"API token", "api-key", nil, nil, "tenant-1", []string{"api_token", "user_by_id"}},
		{"API token with bearer", "Bearer api-key", nil, nil, "tenant-1", []string{"api_token", "user_by_id"}},
		{"API token of an unknown or invalid user", "api-key", func(s *fakeAuthStore) { s.byID = nil }, nil, "", []string{"api_token", "user_by_id"}},
		{"API token of a user without a stored token", "api-key", func(s *fakeAuthStore) { s.byID["tenant-1"].AccessToken = "" }, nil, "", []string{"api_token", "user_by_id"}},
		{"API token lookup error", "api-key", func(s *fakeAuthStore) { s.apiErr = errors.New("db down") }, nil, "", []string{"api_token"}},
		{"unknown token", "nope", nil, nil, "", []string{"api_token"}},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			store := newStore()
			if tc.mutate != nil {
				tc.mutate(store)
			}
			secretFn := fixedSecret(secret)
			if tc.secret != nil {
				secretFn = tc.secret
			}
			if got := Authenticate(context.Background(), store, secretFn, tc.header); got != tc.want {
				t.Errorf("user %q, want %q", got, tc.want)
			}
			if !reflect.DeepEqual(store.calls, tc.calls) {
				t.Errorf("lookups %v, want %v", store.calls, tc.calls)
			}
		})
	}
}

// Every golden token sent as "Bearer <token>" answers what the fork's
// _load_user answers: the header split leaves the token as it stands, the
// user when itsdangerous decodes it to the access token, otherwise no user
// (an undecodable token is tried as an API token, which no row matches).
func TestAuthenticateGoldenBearerHeaders(t *testing.T) {
	g := loadAuthGoldens(t)
	sent := 0
	for _, c := range g.Cases {
		// The wire carries the token's code points as latin-1 bytes.
		wire := make([]byte, 0, len(c.Token))
		for _, r := range c.Token {
			if r > 0xff {
				wire = nil
				break
			}
			wire = append(wire, byte(r))
		}
		if wire == nil || c.Token == "" || pyvalue.IsSpace([]rune(c.Token)[0]) {
			continue
		}
		sent++
		store := &fakeAuthStore{byToken: map[string]*AuthUser{g.AccessToken: {ID: "user-1", AccessToken: g.AccessToken}}}
		want := ""
		if c.Want.OK && c.Want.Value == g.AccessToken {
			want = "user-1"
		}
		if got := Authenticate(context.Background(), store, fixedSecret(g.Secret), "Bearer "+string(wire)); got != want {
			t.Errorf("%s: user %q, want %q", c.Name, got, want)
		}
		if !c.Want.OK && (len(store.calls) == 0 || store.calls[len(store.calls)-1] != "api_token") {
			t.Errorf("%s: lookups %v, want the API-token attempt", c.Name, store.calls)
		}
	}
	if sent < 50 {
		t.Errorf("%d goldens sent as headers", sent)
	}
}

// The unstripped str() is what the lookup compares; strip serves only the
// empty and length rules (a token padded with spaces is looked up padded).
func TestAuthenticateLooksUpTheUnstrippedToken(t *testing.T) {
	token, secret, accessToken := goldenToken(t, "payload whitespace around")
	store := &fakeAuthStore{byToken: map[string]*AuthUser{`"` + accessToken + `"`: nil}}
	if got := Authenticate(context.Background(), store, fixedSecret(secret), token); got != "" {
		t.Fatalf("user %q", got)
	}
	store.byToken = map[string]*AuthUser{accessToken: {ID: "u", AccessToken: "x"}}
	if got := Authenticate(context.Background(), store, fixedSecret(secret), token); got != "u" {
		t.Fatalf("user %q, want u", got)
	}
}

// The header reaches the fork latin-1 decoded: its bytes are what is signed
// over, so a UTF-8 header and the same bytes as code points verify alike.
func TestAuthenticateLatin1Header(t *testing.T) {
	token, secret, _ := goldenToken(t, "non-ascii suffix")
	// The golden token holds the two code points Ã© (the fork's view of é);
	// the wire carries the single byte pair C3 A9, which latin1() widens.
	wire := strings.ReplaceAll(token, "Ã©", "é")
	if wire == token {
		t.Fatal("golden does not carry the suffix")
	}
	if _, err := loadsAccessToken(latin1(wire), secret); err != nil {
		t.Errorf("latin-1 widened header rejected: %v", err)
	}
}

func TestPySplit(t *testing.T) {
	cases := []struct {
		in   string
		want []string
	}{
		{"Bearer tok", []string{"Bearer", "tok"}},
		{"Bearer   tok en", []string{"Bearer", "tok en"}},
		{"  Bearer tok  ", []string{"Bearer", "tok  "}},
		{"Bearer tok\u00a0\u0085", []string{"Bearer", "tok\u00a0\u0085"}},
		{"Bearer \u00a0", []string{"Bearer"}},
		{"Bearer", []string{"Bearer"}},
		{"Bearer  tok", []string{"Bearer", "tok"}},
		{"", nil},
	}
	for _, c := range cases {
		if got := pySplit(c.in, 1); !reflect.DeepEqual(got, c.want) {
			t.Errorf("split(%q, 1) = %q, want %q", c.in, got, c.want)
		}
	}
}
