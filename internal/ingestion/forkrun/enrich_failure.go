package forkrun

import (
	"context"
	"database/sql"
	"database/sql/driver"
	"errors"
	"fmt"
	"net"
	"net/url"
	"slices"
	"strings"
	"time"

	mysqldriver "github.com/go-sql-driver/mysql"
	"go.uber.org/zap"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/ingestion/forkindex"
	"ragflow/internal/visioncanonical"
)

// A failed enrichment run gets its class from where it failed and from
// protocol facts, never from a message (unit 4 design §4): a resource that was
// unavailable makes the row wait, a run that is deterministic for its inputs
// fails it, a run that ended without a usable result waits at row scope.

// ResourceError is a setup step's failed read of a backend resource
// (forkindex.ResourceStore): the row waits on it.
type ResourceError struct {
	Resource string
	Err      error
}

func (e *ResourceError) Error() string { return e.Err.Error() }
func (e *ResourceError) Unwrap() error { return e.Err }

// SetupError is a setup step's validation failure: the run is deterministic
// for its inputs, the row fails with Code.
type SetupError struct {
	Code string
	Err  error
}

func (e *SetupError) Error() string { return e.Err.Error() }
func (e *SetupError) Unwrap() error { return e.Err }

func storeError(format string, err error) error {
	return &ResourceError{Resource: forkindex.ResourceStore, Err: fmt.Errorf(format, err)}
}

func setupError(code string, err error) error {
	return &SetupError{Code: code, Err: err}
}

// LocalError is a setup step's failure on this process's own transient means
// (a loopback listener when the descriptors or ports are exhausted): the row
// waits at row scope, interrupted; no shared resource is blamed.
type LocalError struct{ Err error }

func (e *LocalError) Error() string { return e.Err.Error() }
func (e *LocalError) Unwrap() error { return e.Err }

// isStoreFailure reports a failed read of the store by the error's types (code
// review r1 F2): a model row read that failed for another reason than a missing
// row (storeReadError), a driver or connection error, a context deadline, a
// lock conflict. A missing row is the configuration's.
func isStoreFailure(err error) bool {
	var read storeReadError
	var driverErr *mysqldriver.MySQLError
	var netErr net.Error
	if errors.As(err, &read) || errors.As(err, &driverErr) || errors.As(err, &netErr) || errors.Is(err, driver.ErrBadConn) ||
		errors.Is(err, sql.ErrConnDone) || errors.Is(err, context.DeadlineExceeded) || dao.IsLockConflict(err) {
		return true
	}
	// The driver's connection-state sentinels (a broken or desynchronised
	// connection); its authentication and protocol sentinels are configuration.
	for _, broken := range mysqlConnectionErrors {
		if errors.Is(err, broken) {
			return true
		}
	}
	return false
}

var mysqlConnectionErrors = []error{mysqldriver.ErrInvalidConn, mysqldriver.ErrMalformPkt, mysqldriver.ErrPktSync,
	mysqldriver.ErrPktSyncMul, mysqldriver.ErrBusyBuffer}

// modelError types a failed model resolution: a failed store read waits on the
// store, anything else is the dataset's model configuration (CodeModel).
func modelError(err error) error {
	if isStoreFailure(err) {
		return &ResourceError{Resource: forkindex.ResourceStore, Err: err}
	}
	return setupError(CodeModel, err)
}

// Go's failure codes. Their producer is Go's own classifier, setup and
// gateway admission (enrichmentRulesVersion); every other code comes from the
// child (the enrichment code identity).
const (
	CodeNoSidecar         = "no_sidecar"
	CodeNoForkProfile     = "no_fork_profile"
	CodeModel             = "model"
	CodeModelMismatch     = "model_mismatch"
	CodeChatKey           = "chat_key"
	CodeObjectOutside     = "object_outside_bucket"
	CodeVLMDisagree       = "vlm_disagree"
	CodeVisionUnrecorded  = "vision_settings_unrecorded"
	CodeAdmission         = "admission"
	CodeGateway           = "gateway"
	CodeSetup             = "setup"
	CodeRunner            = "runner"
	CodePanic             = "panic"
	CodeGatewayRefused    = "gateway_refused"
	CodeStampMissing      = "stamp_missing"
	CodeChildTooLarge     = "child_too_large"
	CodeLimit             = "limit"
	CodeOutcome           = "outcome"
	CodeLaneRejected      = "lane_rejected"
	CodeLaneLocal         = "lane_local"
	CodeNoCall            = "no_call"
	CodeSourceSize        = "source_size"
	resourceUnavailableOf = "resource_unavailable_"
	resourceRejectedOf    = "resource_rejected_"
)

// goCodes are the codes Go's own rules produce; a change of those rules
// raises enrichmentRulesVersion (pin 37).
var goCodes = map[string]bool{CodeNoSidecar: true, CodeNoForkProfile: true, CodeModel: true, CodeModelMismatch: true,
	CodeChatKey: true, CodeObjectOutside: true, CodeVLMDisagree: true, CodeVisionUnrecorded: true, CodeAdmission: true,
	CodeGateway: true, CodeSetup: true, CodeRunner: true, CodePanic: true, CodeGatewayRefused: true, CodeStampMissing: true,
	CodeNoCall: true, CodeSourceSize: true}

// enrichmentRulesVersion is the identity of Go's enrichment rules: the
// classifier, the setup and the gateway's admission. A failed or refused row
// with a Go code re-runs once when it is raised (design §7.1).
// TestEnrichmentRulesDigest fails until it is raised after a change of the
// files it hashes. 2: model-resolution store reads wait instead of failing
// (code review r1 F2). 3: the lane model's api_base must pass the sidecar's
// endpoint rule and the readers' identifier bound at setup (CodeModel), not
// at the request check (P-PARSERS T1 review F1/N1). 4: the endpoint rule is
// urlsplit's full netloc check (brackets, NFKC, the port's digit limit) and the
// setup bounds the lane model's profile and runtime_model_name (CodeModel;
// P-PARSERS T2 U10). 5: the setup names the vision collection of the
// verdict's vision generation, and the gateway admits that generation's name
// only (P-RC267 U3).
const enrichmentRulesVersion = 5

// Code families (design §7.1): which identity re-arms a failed code.
const (
	familyChild  = "child"
	familyRules  = "rules"
	familyRunner = "runner"
	familyNever  = "never"
)

// codeFamily is the family of a failure code. Rejected requests (credentials,
// quota, request shape: a configuration matter, and for the VLM a paid call)
// and the cgroup limit are never re-armed by a code change. A runner that
// could not be built is the deployment's (code review r1 F2): it re-arms once
// under the next runner that is built.
func codeFamily(code string) string {
	switch {
	case strings.HasPrefix(code, resourceRejectedOf), code == CodeLaneRejected, code == CodeChildTooLarge:
		return familyNever
	case code == CodeRunner:
		return familyRunner
	case goCodes[code]:
		return familyRules
	default:
		return familyChild
	}
}

// CodeIdentity is the identity under which a code was produced: the child's
// enrichment code identity, Go's rules version, or for a runner failure the
// runner's own identity ("" when none was built); "" for a code no change
// re-arms.
func CodeIdentity(code, childIdentity string) string {
	switch codeFamily(code) {
	case familyChild:
		return "child:" + childIdentity
	case familyRunner:
		return "runner:" + childIdentity
	case familyRules:
		return fmt.Sprintf("rules:%d", enrichmentRulesVersion)
	default:
		return ""
	}
}

// identityOwned reports whether a process whose child identity is
// childIdentity runs under identity (code review r1 F3): a re-arm made for an
// identity is spent only by a run under it.
func identityOwned(identity, childIdentity string) bool {
	switch {
	case identity == "":
		return true
	case strings.HasPrefix(identity, "rules:"):
		return identity == fmt.Sprintf("rules:%d", enrichmentRulesVersion)
	default:
		return identity == "child:"+childIdentity || identity == "runner:"+childIdentity
	}
}

// Classes of a waiting row.
const (
	// WaitUnavailable: a resource was unavailable; resource scope applies.
	WaitUnavailable = "unavailable"
	// WaitInterrupted: no terminal write, or killed outside a resource call.
	WaitInterrupted = "interrupted"
	// WaitUnusable: a call returned a reply that could not be used.
	WaitUnusable = "unusable"
)

// EnrichmentKeys are a row's resources by kind: the hold key of each resource
// the row declares (design §5.2): the endpoint host:port of its embedding,
// vision and VLM models, the kind itself for store, objects and memory.
type EnrichmentKeys map[string]string

// BaseEnrichmentKeys are the keys every row declares whatever its models.
func BaseEnrichmentKeys() EnrichmentKeys {
	return EnrichmentKeys{forkindex.ResourceStore: forkindex.ResourceStore, forkindex.ResourceObjects: forkindex.ResourceObjects,
		forkindex.ResourceMemory: forkindex.ResourceMemory}
}

// endpointKey is the host:port of a model's base URL, the resource key of a
// model endpoint (embedding and vision on one runtime are one resource).
func endpointKey(base string) string {
	u, err := url.Parse(base)
	if err != nil || u.Hostname() == "" {
		return "endpoint:" + base
	}
	port := u.Port()
	if port == "" {
		port = map[bool]string{true: "443", false: "80"}[u.Scheme == "https"]
	}
	return net.JoinHostPort(strings.ToLower(u.Hostname()), port)
}

// Declared is the sorted, distinct set of keys.
func (k EnrichmentKeys) Declared() []string {
	seen := map[string]bool{}
	var out []string
	for _, key := range k {
		if !seen[key] {
			seen[key] = true
			out = append(out, key)
		}
	}
	slices.Sort(out)
	return out
}

// key is the hold key of a resource kind; an undeclared model kind keeps its
// kind as the key.
func (k EnrichmentKeys) key(resource string) string {
	if key, ok := k[resource]; ok {
		return key
	}
	return resource
}

// ClassifyInput is one enrichment run's end.
type ClassifyInput struct {
	LeaseLost bool
	Call      *EnrichCall
	SetupErr  error
	Duration  float64
	Keys      EnrichmentKeys
	// Expected is the row's expected version.
	Expected string
}

// resourceCode reads a child code resource_<kind>_<r>: the kind
// (WaitUnavailable or "rejected") and the resource.
func resourceCode(code string) (string, string, bool) {
	for prefix, kind := range map[string]string{resourceUnavailableOf: WaitUnavailable, resourceRejectedOf: "rejected"} {
		if resource, ok := strings.CutPrefix(code, prefix); ok {
			for _, known := range forkindex.Resources {
				if resource == known {
					return kind, resource, true
				}
			}
		}
	}
	return "", "", false
}

// ClassifyEnrichment turns one enrichment run into the row's terminal write
// (design §4.3), in this order: a run whose lease ended writes nothing (nil);
// a stamp the gateway wrote is done, whatever the outcome says; the
// admission's refusal and the gateway's refusal; setup errors by their type;
// the process result (a backend failure, a resource code, any other code, an
// OOM kill, a kill during a resource call, a transport limit); the outcome
// and the lane's counts. Messages are diagnostic text, never read.
func ClassifyEnrichment(in ClassifyInput) *EnrichmentTerminal {
	if in.LeaseLost {
		return nil
	}
	call := in.Call
	t := &EnrichmentTerminal{Duration: in.Duration}
	failed := func(cause, code, msg string) *EnrichmentTerminal {
		t.Progress, t.Cause, t.Code, t.Message = -1, cause, code, msg
		return t
	}
	waiting := func(class, resource, msg string) *EnrichmentTerminal {
		t.Progress, t.Cause, t.Class, t.Resource, t.Message = -1, EnrichmentWaiting, class, resource, msg
		return t
	}
	if call != nil {
		t.Evidence = evidence(call, in.Keys)
		if call.Stamp != "" && call.Stamp == in.Expected {
			if call.Result == nil || call.Result.Outcome != visioncanonical.EnrichDone {
				outcome := "none"
				if call.Result != nil {
					outcome = call.Result.Outcome
				}
				common.Warn("fork enrichment: the gateway wrote the version stamp but the run reported another outcome; done",
					zap.String("outcome", outcome), zap.NamedError("call_error", call.Err))
			}
			t.Progress = 1
			t.Message = "done: the document carries the expected enrichment version"
			if call.Result != nil && call.Result.ProgressMsg != "" {
				t.Message = call.Result.ProgressMsg
			}
			return t
		}
	}
	if err := in.SetupErr; err != nil {
		var resource *ResourceError
		var setup *SetupError
		var local *LocalError
		switch {
		case errors.Is(err, ErrChildTooLarge):
			return failed(EnrichmentRefused, CodeChildTooLarge, "admission: "+err.Error())
		case errors.Is(err, ErrSettingsChanged):
			t.Progress, t.Requeue, t.Message = 0, true, "re-queued: the dataset's settings changed since the parse"
			return t
		case errors.As(err, &resource):
			return waiting(WaitUnavailable, in.Keys.key(resource.Resource), "setup: "+err.Error())
		case errors.As(err, &setup):
			return failed(EnrichmentFailed, setup.Code, "setup: "+err.Error())
		case errors.As(err, &local), errors.Is(err, context.Canceled), errors.Is(err, context.DeadlineExceeded):
			return waiting(WaitInterrupted, "", "setup: "+err.Error())
		default:
			return failed(EnrichmentFailed, CodeSetup, "setup: "+err.Error())
		}
	}
	if call == nil {
		return failed(EnrichmentFailed, CodeNoCall, "sidecar: no call was made")
	}
	if call.Refusal != nil {
		msg := call.Refusal.Error()
		if !strings.HasPrefix(msg, "gateway refused: ") {
			msg = "gateway refused: " + msg
		}
		return failed(EnrichmentRefused, CodeGatewayRefused, msg)
	}
	code := visioncanonical.FailureCode(call.Err)
	if code == documentStaleCode {
		return failed(EnrichmentAbandoned, "", "abandoned: reparsed (the version stamp found the document stale)")
	}
	if call.Backend != "" {
		resource := call.BackendResource
		if resource == "" {
			resource = forkindex.ResourceStore
		}
		return waiting(WaitUnavailable, in.Keys.key(resource), "backend: "+call.Backend)
	}
	if call.Err != nil {
		if kind, resource, ok := resourceCode(code); ok {
			if kind == WaitUnavailable {
				return waiting(WaitUnavailable, in.Keys.key(resource), "sidecar: "+code)
			}
			return failed(EnrichmentFailed, code, "sidecar: "+code)
		}
		switch {
		case code != "":
			return failed(EnrichmentFailed, code, "sidecar: "+code)
		case call.OOMKilled:
			return waiting(WaitUnavailable, in.Keys.key(forkindex.ResourceMemory), "sidecar: the child was OOM-killed")
		case errors.Is(call.Err, visioncanonical.ErrLimit):
			return failed(EnrichmentFailed, CodeLimit, "sidecar: "+call.Err.Error())
		case call.Journal.InFlight != "":
			return waiting(WaitUnavailable, in.Keys.key(call.Journal.InFlight), fmt.Sprintf("sidecar: killed during a call to %s: %v",
				call.Journal.InFlight, call.Err))
		default:
			return waiting(WaitInterrupted, "", "sidecar: "+call.Err.Error())
		}
	}
	result := call.Result
	switch result.Outcome {
	case visioncanonical.EnrichDone:
		return failed(EnrichmentRefused, CodeStampMissing, "stamp missing: outcome done, the gateway wrote no stamp")
	case visioncanonical.EnrichAbandoned:
		return failed(EnrichmentAbandoned, "", "abandoned: "+result.ProgressMsg)
	case visioncanonical.EnrichLaneFailed:
		vlm := result.Stats.VLM
		counts := fmt.Sprintf("(calls %d, reused %d, errors %d: unavailable %d, rejected %d, unusable %d; candidates %d, cap %d)",
			vlm.Calls, vlm.Reused, vlm.Errors, vlm.ErrorsUnavailable, vlm.ErrorsRejected, vlm.ErrorsUnusable, vlm.Candidates, call.CapUsed)
		switch {
		case vlm.ErrorsUnavailable > 0:
			return waiting(WaitUnavailable, in.Keys.key(forkindex.ResourceVLM), "lane: the model was unavailable "+counts)
		case vlm.ErrorsUnusable > 0:
			return waiting(WaitUnusable, forkindex.ResourceVLM, "lane: a reply was unusable "+counts)
		case vlm.ErrorsRejected > 0:
			return failed(EnrichmentFailed, CodeLaneRejected, "lane: the model rejected a request "+counts)
		case vlm.Errors > 0:
			return failed(EnrichmentFailed, CodeLaneLocal, "lane: a local error "+counts)
		}
		cause := LaneUnresolvableModel
		if vlm.StoppedAtCap {
			cause = LaneCapped
		}
		failed(EnrichmentLaneFailed, "", "lane: "+cause+" "+counts)
		t.Lane = &EnrichmentLane{Cause: cause, CapUsed: call.CapUsed}
		return t
	default:
		// lease_lost while Go's lease held, or an outcome this kind never asks for.
		return failed(EnrichmentFailed, CodeOutcome, "sidecar: outcome "+result.Outcome+" while the run lease is held")
	}
}

// evidence is what the run proved of its resources (design §5.3 rule 4): per
// hold key the time of its last usable answer and of its last one that was
// not the embedding bind; memory when the child exited without an OOM kill.
func evidence(call *EnrichCall, keys EnrichmentKeys) map[string]forkindex.ResourceCall {
	out := map[string]forkindex.ResourceCall{}
	for resource, ok := range call.Journal.OK {
		key := keys.key(resource)
		have := out[key]
		if ok.Any.After(have.Any) {
			have.Any = ok.Any
		}
		if ok.Work.After(have.Work) {
			have.Work = ok.Work
		}
		out[key] = have
	}
	if call.ChildExited && !call.OOMKilled {
		now := call.Ended
		if now.IsZero() {
			now = time.Now()
		}
		out[keys.key(forkindex.ResourceMemory)] = forkindex.ResourceCall{Any: now, Work: now}
	}
	return out
}
