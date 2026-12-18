package route

import (
	"bytes"
	"compress/zlib"
	"context"
	"crypto/hmac"
	"crypto/sha1"
	"encoding/binary"
	"errors"
	"io"
	"strings"
	"unicode/utf8"

	"ragflow/internal/common"
	"ragflow/internal/pyvalue"

	"go.uber.org/zap"
)

// AuthStore is every read the fork's _load_user makes (the request user
// loader of the sidecar's vendored API app), each with the fork's status
// condition. DBStore's user reads also require is_active = "1" (RC-798). A
// lookup that finds nothing answers nil without an error.
type AuthStore interface {
	// UserByAccessToken is UserService.query(access_token=…, status=VALID):
	// the first matching row in the database's own order.
	UserByAccessToken(ctx context.Context, accessToken string) (*AuthUser, error)
	// APITokenUser is APIToken.query(token=…): the user of the first row (RV-2:
	// the token's user_id, not its tenant). A NULL or empty user_id is no user,
	// the same answer as an unknown token.
	APITokenUser(ctx context.Context, token string) (userID string, found bool, err error)
	// UserByID is UserService.query(id=…, status=VALID).
	UserByID(ctx context.Context, id string) (*AuthUser, error)
}

// AuthUser is a user row as _load_user inspects it.
type AuthUser struct {
	ID string
	// AccessToken is the stored column ("" for NULL).
	AccessToken string
}

// minAccessTokenLength is _load_user's `len(access_token.strip()) < 32` rule.
const minAccessTokenLength = 32

// Authenticate is the fork's login_required with its default auth types
// (JWT, API): the user id the request acts as, or "" when the fork finds no
// user. authorization is the raw Authorization header ("" when absent: the
// fork then reads its session cookie, which the lab never issues, so no
// user). secret answers settings.get_secret_key(); its error, like any
// exception inside the fork's JWT block, falls through to the API-token block.
func Authenticate(ctx context.Context, store AuthStore, secret func(context.Context) (string, error), authorization string) string {
	if authorization == "" {
		return ""
	}
	token := latin1(authorization)
	if pyvalue.Lower(sliceRunes(token, 7)) == "bearer " {
		parts := pySplit(token, 1)
		if len(parts) < 2 {
			common.Warn("fork retrieval: Authorization header has invalid bearer format")
			return ""
		}
		token = parts[1]
	}
	// The JWT block: an exception anywhere falls through to API tokens; a
	// decoded token the rules reject answers no user without that attempt.
	user, decoded := jwtUser(ctx, store, secret, token)
	if decoded {
		return user
	}
	// The API-token block: an exception answers no user.
	userID, found, err := store.APITokenUser(ctx, token)
	if err != nil {
		common.Warn("fork retrieval: load_user from api token failed", zap.Error(err))
		return ""
	}
	if !found {
		return ""
	}
	u, err := store.UserByID(ctx, userID)
	if err != nil {
		common.Warn("fork retrieval: load_user from api token failed", zap.Error(err))
		return ""
	}
	if u == nil || pyvalue.Strip(u.AccessToken) == "" {
		return ""
	}
	return u.ID
}

// jwtUser is the fork's JWT block. decoded reports that the token was decoded
// and the block's own answer stands (a user or none); false is an exception,
// after which the fork tries the token as an API token.
func jwtUser(ctx context.Context, store AuthStore, secret func(context.Context) (string, error), token string) (string, bool) {
	key, err := secret(ctx)
	if err != nil {
		common.Warn("fork retrieval: load_user from jwt failed", zap.Error(err))
		return "", false
	}
	value, err := loadsAccessToken(token, key)
	if err != nil {
		return "", false
	}
	accessToken := pyvalue.Str(value)
	if pyvalue.Strip(accessToken) == "" || utf8.RuneCountInString(pyvalue.Strip(accessToken)) < minAccessTokenLength {
		return "", true
	}
	user, err := store.UserByAccessToken(ctx, accessToken)
	if err != nil {
		common.Warn("fork retrieval: load_user from jwt failed", zap.Error(err))
		return "", false
	}
	if user == nil || pyvalue.Strip(user.AccessToken) == "" {
		return "", true
	}
	return user.ID, true
}

// sliceRunes is s[:n] over code points.
func sliceRunes(s string, n int) string {
	for i := range s {
		if n == 0 {
			return s[:i]
		}
		n--
	}
	return s
}

// pySplit is str.split(maxsplit=n) with no separator: runs of Unicode
// whitespace separate and leading whitespace is dropped; trailing whitespace
// is dropped too, except from the remainder after maxsplit splits, which
// Python keeps as it stands ("  a b  ".split(maxsplit=1) == ['a', 'b  ']).
func pySplit(s string, maxsplit int) []string {
	var parts []string
	rest := strings.TrimLeftFunc(s, pyvalue.IsSpace)
	for rest != "" {
		if maxsplit >= 0 && len(parts) == maxsplit {
			parts = append(parts, rest)
			return parts
		}
		end := strings.IndexFunc(rest, pyvalue.IsSpace)
		if end < 0 {
			parts = append(parts, rest)
			return parts
		}
		parts = append(parts, rest[:end])
		rest = strings.TrimLeftFunc(rest[end:], pyvalue.IsSpace)
	}
	return parts
}

// Errors of loadsAccessToken: each is an itsdangerous exception the fork's
// JWT block catches.
var (
	errBadSignature = errors.New("itsdangerous.BadSignature")
	errBadTimestamp = errors.New("itsdangerous.BadTimeSignature")
	errBadPayload   = errors.New("itsdangerous.BadPayload")
	errTimestamp    = errors.New("timestamp out of datetime range")
)

// maxTimestamp is the last value datetime.fromtimestamp accepts
// (9999-12-31T23:59:59Z); itsdangerous converts the timestamp on the success
// path, so a later one raises.
const maxTimestamp = 253402300799

// loadsAccessToken is itsdangerous 2.2.0's URLSafeTimedSerializer.loads
// without max_age over the token as the fork receives it: the signature and
// timestamp decoded as base64_decode does (pyBase64Decode), the signature
// compared as bytes, the payload (zlib when it starts with ".") decoded as
// Python's json.loads. The value is the decoded JSON value.
func loadsAccessToken(token, secret string) (any, error) {
	signed := []byte(token)
	dot := bytes.LastIndexByte(signed, '.')
	if dot < 0 {
		return nil, errBadSignature
	}
	value, sig := signed[:dot], signed[dot+1:]
	wantSig, ok := pyBase64Decode(sig)
	if !ok {
		return nil, errBadSignature
	}
	derived := sha1.Sum([]byte("itsdangerous" + "signer" + secret))
	mac := hmac.New(sha1.New, derived[:])
	mac.Write(value)
	if !hmac.Equal(mac.Sum(nil), wantSig) {
		return nil, errBadSignature
	}
	dot = bytes.LastIndexByte(value, '.')
	if dot < 0 {
		return nil, errBadTimestamp
	}
	payload, tsBytes := value[:dot], value[dot+1:]
	ts, ok := pyBase64Decode(tsBytes)
	if !ok || len(ts) > 8 {
		return nil, errBadTimestamp
	}
	var buf [8]byte
	copy(buf[8-len(ts):], ts)
	if binary.BigEndian.Uint64(buf[:]) > maxTimestamp {
		return nil, errTimestamp
	}
	decompress := false
	if len(payload) > 0 && payload[0] == '.' {
		payload, decompress = payload[1:], true
	}
	raw, ok := pyBase64Decode(payload)
	if !ok {
		return nil, errBadPayload
	}
	if decompress {
		zr, err := zlib.NewReader(bytes.NewReader(raw))
		if err != nil {
			return nil, errBadPayload
		}
		if raw, err = io.ReadAll(zr); err != nil {
			return nil, errBadPayload
		}
	}
	if !utf8.Valid(raw) {
		return nil, errBadPayload
	}
	decoded, err := pyvalue.JSONLoads(string(raw), maxJSONDepth, pyvalue.SurrogateRefuse)
	if err != nil {
		return nil, errBadPayload
	}
	return decoded, nil
}

// pyBase64Decode is itsdangerous.encoding.base64_decode on bytes: "=" padding
// to a multiple of 4 of the raw length, base64.urlsafe_b64decode (the "-_"
// to "+/" translation, then binascii.a2b_base64 in non-strict mode).
func pyBase64Decode(s []byte) ([]byte, bool) {
	padded := make([]byte, 0, len(s)+3)
	for _, c := range s {
		switch c {
		case '-':
			c = '+'
		case '_':
			c = '/'
		}
		padded = append(padded, c)
	}
	for i := (4 - len(s)%4) % 4; i > 0; i-- {
		padded = append(padded, '=')
	}
	return a2bBase64(padded)
}

// a2bBase64 is CPython 3.13's binascii.a2b_base64(strict_mode=False): bytes
// outside the alphabet are skipped; a "=" at quad position 0 or 1 is skipped;
// a "=" at position 2 or 3 counts as padding and, once the quad is padded,
// ends the decode (the rest is discarded); after the data, one character left
// in a quad, or a quad left unpadded, is an error.
func a2bBase64(data []byte) ([]byte, bool) {
	out := make([]byte, 0, len(data)*3/4)
	quadPos, pads := 0, 0
	var leftchar byte
	for _, c := range data {
		if c == '=' {
			if quadPos >= 2 {
				pads++
				if quadPos+pads >= 4 {
					return out, true
				}
			}
			continue
		}
		v := base64Value(c)
		if v >= 64 {
			continue
		}
		pads = 0
		switch quadPos {
		case 0:
			quadPos, leftchar = 1, v
		case 1:
			quadPos = 2
			out = append(out, leftchar<<2|v>>4)
			leftchar = v & 0x0f
		case 2:
			quadPos = 3
			out = append(out, leftchar<<4|v>>2)
			leftchar = v & 0x03
		case 3:
			quadPos = 0
			out = append(out, leftchar<<6|v)
			leftchar = 0
		}
	}
	if quadPos != 0 {
		return nil, false
	}
	return out, true
}

// base64Value is binascii's table_a2b_base64: 64 and over for bytes outside
// the standard alphabet.
func base64Value(c byte) byte {
	switch {
	case c >= 'A' && c <= 'Z':
		return c - 'A'
	case c >= 'a' && c <= 'z':
		return c - 'a' + 26
	case c >= '0' && c <= '9':
		return c - '0' + 52
	case c == '+':
		return 62
	case c == '/':
		return 63
	}
	return 64
}
