package labdata

import (
	"errors"
	"fmt"
	"net/http"
	"regexp"
	"strings"
)

// readOnlySession is the only non-SELECT statement the production MySQL
// connection ever runs, once, before any SELECT; the driver itself sends none
// (prodMySQLConfig).
const readOnlySession = "SET SESSION TRANSACTION READ ONLY"

// SelectGuard admits a statement only when it is one of the export's
// statements (selectTemplates): it must match a template's shape exactly,
// every value inside its placeholder's class. A read-only session does not
// make an arbitrary SELECT safe, because loadable functions such as
// asynchronous_connection_failover_add_source write server state from one,
// so the gate is this allow-list. The deny checks after it are a secondary
// defence: a single statement (no semicolon), no SQL comment, none of
// refusedFragments, no locking read in any spacing.
func SelectGuard(stmt string) error {
	if _, err := matchTemplate(stmt); err != nil {
		return err
	}
	trimmed := strings.TrimSpace(stmt)
	if trimmed == "" {
		return errors.New("empty statement")
	}
	if !strings.HasPrefix(strings.ToUpper(trimmed), "SELECT ") && !strings.HasPrefix(strings.ToUpper(trimmed), "SELECT\n") {
		return fmt.Errorf("statement does not start with SELECT: %.40q", trimmed)
	}
	if strings.ContainsAny(trimmed, ";\x00") {
		return errors.New("statement must be a single SELECT (semicolon)")
	}
	if strings.Contains(trimmed, "--") || strings.Contains(trimmed, "/*") || strings.Contains(trimmed, "#") {
		return errors.New("statement must not contain SQL comments")
	}
	upper := strings.ToUpper(trimmed)
	for _, fragment := range refusedFragments {
		if strings.Contains(upper, fragment) {
			return fmt.Errorf("statement contains %s", fragment)
		}
	}
	collapsed := strings.Join(strings.Fields(upper), " ")
	if strings.Contains(collapsed, "FOR UPDATE") || strings.Contains(collapsed, "FOR SHARE") || strings.Contains(collapsed, "LOCK IN SHARE MODE") {
		return errors.New("statement is a locking read")
	}
	return nil
}

// refusedFragments are refused anywhere in the upper-cased statement, also
// inside a literal or joined to one: MySQL splits 'x'INTO into a literal and a
// keyword. INTO, OUTFILE and DUMPFILE write a variable or a server file; the
// lock functions hold named locks on the one connection, SLEEP and BENCHMARK
// stall it, LOAD_FILE reads a server file. No export template contains any of
// them; a literal that does fails the export closed. The list is not the
// barrier (SelectGuard's allow-list is) and is not extended.
var refusedFragments = []string{"INTO", "OUTFILE", "DUMPFILE", "GET_LOCK", "RELEASE_LOCK", "RELEASE_ALL_LOCKS",
	"IS_FREE_LOCK", "IS_USED_LOCK", "SLEEP", "BENCHMARK", "LOAD_FILE"}

var qdrantRoute = regexp.MustCompile(`^/collections/[A-Za-z0-9_\-]+(/points/(scroll|count))?$`)

// QdrantRouteGuard admits GET /collections/<c>, POST /collections/<c>/points/scroll
// and POST /collections/<c>/points/count, without a query string.
func QdrantRouteGuard(method, path string) error {
	if strings.Contains(path, "?") {
		return fmt.Errorf("qdrant %s %s: query strings are not admitted", method, path)
	}
	if !qdrantRoute.MatchString(path) {
		return fmt.Errorf("qdrant %s %s: route is not admitted", method, path)
	}
	isCollection := !strings.Contains(path, "/points/")
	switch {
	case method == http.MethodGet && isCollection:
		return nil
	case method == http.MethodPost && !isCollection:
		return nil
	}
	return fmt.Errorf("qdrant %s %s: method is not admitted for this route", method, path)
}

var minioObjectRoute = regexp.MustCompile(`^/[a-z0-9][a-z0-9.\-]{1,62}/.+$`)

// MinioRouteGuard admits GET and HEAD of one object (/<bucket>/<key>) without
// a query string, i.e. GetObject and StatObject. A bucket-level request such
// as ?location or a listing is refused.
func MinioRouteGuard(method, target string) error {
	if strings.Contains(target, "?") {
		return fmt.Errorf("minio %s %s: query strings are not admitted", method, target)
	}
	if method != http.MethodGet && method != http.MethodHead {
		return fmt.Errorf("minio %s %s: method is not admitted", method, target)
	}
	if !minioObjectRoute.MatchString(target) || strings.HasSuffix(target, "/") {
		return fmt.Errorf("minio %s %s: not an object route", method, target)
	}
	return nil
}

// guardedTransport records every request on the ledger and sends only the
// ones its admit function accepts. A refused request is recorded as refused
// and returned as an error without touching the network.
type guardedTransport struct {
	inner  http.RoundTripper
	ledger *Ledger
	client string
	admit  func(method, target string) error
}

func (g *guardedTransport) RoundTrip(r *http.Request) (*http.Response, error) {
	// The escaped path: an object key holding '?' or '#' stays inside the
	// path (%3F, %23), so only a real query string reads as one.
	target := r.URL.EscapedPath()
	if r.URL.RawQuery != "" {
		target += "?" + r.URL.RawQuery
	}
	entry := Entry{Client: g.client, Op: r.Method, Target: target}
	if err := g.admit(r.Method, target); err != nil {
		entry.Refused = err.Error()
		_ = g.ledger.Record(entry)
		return nil, fmt.Errorf("labdata: production guard: %w", err)
	}
	if err := g.ledger.Record(entry); err != nil {
		return nil, fmt.Errorf("labdata: ledger: %w", err)
	}
	return g.inner.RoundTrip(r)
}
