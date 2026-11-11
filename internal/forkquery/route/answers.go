package route

import (
	"math"
	"math/big"
	"net/http"
	"strings"

	"ragflow/internal/pyvalue"
)

// Response is the HTTP answer of the route; Code and Message are its
// envelope's code and message, which Retrieve answers as an Error.
type Response struct {
	Status  int
	Body    []byte
	Code    int
	Message string
	// workerException marks the route's mapping of an exception the worker
	// raised inside the retrieval (RetrieveLegs reports it as Error.Exception),
	// workerExceptionStr its str(e).
	workerException    bool
	workerExceptionStr string
}

func answer(status int, body map[string]any) Response {
	code, _ := body["code"].(int)
	message, _ := body["message"].(string)
	return Response{Status: status, Body: jsonify(body), Code: code, Message: message}
}

// Error is an answer of Retrieve other than chunks: the envelope's code and
// message, and whether it is a lab refusal. Lab is the lab's refusal or
// failure code ("" for a fork answer), Boundary the worker's boundary code of
// a FailBoundary, and Exception marks the route's mapping of an exception the
// worker raised inside the retrieval (RetrieveLegs and Probe only), Str its
// str(e) (the fork's evaluation rows carry it).
type Error struct {
	Refusal   bool
	Code      int
	Message   string
	Lab       string
	Boundary  string
	Exception bool
	Str       string
}

func (e *Error) Error() string { return e.Message }

// errorOf is the Error of a pipeline error, as Serve renders it.
func errorOf(err error) *Error {
	lab, isLab := err.(*labError)
	resp := errorAnswer(err)
	out := &Error{Refusal: isLab && lab.refusal, Code: resp.Code, Message: resp.Message}
	if isLab {
		out.Lab, out.Boundary = lab.code, lab.boundary
	}
	return out
}

// The fork's RetCode values the route answers with.
const (
	codeSuccess      = 0
	codeException    = 100
	codeDataError    = 102
	codeUnauthorized = 401
)

// getResult is api_utils.get_result: data only on success, message only on failure.
func getResult(code int, message string, data any) Response {
	body := map[string]any{"code": code}
	if code == codeSuccess {
		if data != nil {
			body["data"] = data
		}
	} else {
		if message == "" {
			message = "Error"
		}
		body["message"] = message
	}
	return answer(http.StatusOK, body)
}

// errorData is api_utils.get_error_data_result.
func errorData(message string) Response {
	return answer(http.StatusOK, map[string]any{"code": codeDataError, "message": message})
}

// jsonResult is api_utils.get_json_result.
func jsonResult(status, code int, message string) Response {
	return answer(status, map[string]any{"code": code, "message": message, "data": nil})
}

// unauthenticated is the app's quart_auth Unauthorized handler: login_required
// found no user.
func unauthenticated() Response {
	return jsonResult(http.StatusUnauthorized, codeUnauthorized, "<Unauthorized '401: Unauthorized'>")
}

// pyExc is a Python exception as the route's handlers inspect it: the worker's
// error frame {type, repr, str, code}, or an exception the fork raises at a
// site whose computation the lab moved to Go.
type pyExc struct {
	Type string
	Repr string
	Str  string
	// Code is getattr(e, "code", None) with its JSON type: *big.Int, float64,
	// string, bool or nil.
	Code any
}

func (e *pyExc) Error() string { return e.Repr }

// newPyExc is a builtin exception raised with one string argument.
func newPyExc(typ, msg string) *pyExc {
	short := typ
	if i := strings.LastIndexByte(typ, '.'); i >= 0 {
		short = typ[i+1:]
	}
	return &pyExc{Type: typ, Repr: short + "(" + pyvalue.StrRepr(msg) + ")", Str: msg}
}

func lookupError(msg string) *pyExc { return newPyExc("builtins.LookupError", msg) }

// werkzeugExc is an HTTPException's repr: <Name 'NNN: Description'>.
func werkzeugExc(name string, code int, description string) *pyExc {
	return &pyExc{Type: "werkzeug.exceptions." + name, Repr: "<" + name + " '" + itoa(code) + ": " + description + "'>",
		Str: itoa(code) + " " + description + ": ", Code: big.NewInt(int64(code))}
}

func itoa(n int) string { return big.NewInt(int64(n)).String() }

// codeIs401 is Python's `getattr(e, "code", None) == 401`.
func codeIs401(code any) bool {
	switch v := code.(type) {
	case *big.Int:
		return v.IsInt64() && v.Int64() == 401
	case float64:
		return v == 401 && !math.IsNaN(v)
	}
	return false
}

// serverErrorResponse is api_utils.server_error_response: the app's handler for
// an exception raised outside the route's try, and the route's fallback. Only
// a structured 401 is a session failure (inv-177): a message naming 401 or
// unauthorized (a provider's credential error) answers code 100.
func serverErrorResponse(e *pyExc) Response {
	if codeIs401(e.Code) {
		return jsonResult(http.StatusUnauthorized, codeUnauthorized, "Unauthorized")
	}
	if strings.Contains(e.Repr, "index_not_found_exception") {
		return jsonResult(http.StatusOK, codeException, "No chunk found, please upload file and parse it.")
	}
	if strings.Contains(e.Str, "not_found") {
		return errorData("No chunk found! Check the chunk status please!")
	}
	return jsonResult(http.StatusOK, codeException, e.Repr)
}

// routeException is the route's own `except Exception` (chunk_api.py:598-601):
// "not_found" in str(e) first, then server_error_response.
func routeException(e *pyExc) Response {
	if strings.Contains(e.Str, "not_found") {
		return getResult(codeDataError, "No chunk found! Check the chunk status please!", nil)
	}
	return serverErrorResponse(e)
}

// labError is the lab's own answer: a refusal of a fork feature the lab does not
// serve (yet), or a failure of the lab's machinery. It is never a fork answer;
// its code and reason are fixed texts and never contain "not_found", "401" or
// "unauthorized", so no client and no mapping takes it for one.
type labError struct {
	refusal bool
	code    string
	// decode marks a RefuseModelConfig raised where a stored column is not
	// decodable by the lab (not UTF-8, a lone surrogate, nesting past
	// maxJSONDepth), as opposed to a config the worker cannot serve; the
	// answer is the same, EmbeddingAvailability tells them apart.
	decode bool
	// boundary is the worker's boundary code of a FailBoundary (not in the
	// message, which stays the fixed text).
	boundary string
}

func (e *labError) Error() string { return e.message() }

func (e *labError) message() string {
	if e.refusal {
		return "lab refused " + e.code + ": " + refusalReasons[e.code]
	}
	return "lab failure " + e.code + ": " + failureReasons[e.code]
}

func (e *labError) answer() Response {
	code := codeException
	if e.refusal {
		code = codeDataError
	}
	return answer(http.StatusOK, map[string]any{"code": code, "message": e.message()})
}

func refused(code string) *labError { return &labError{refusal: true, code: code} }

// refusedDecode is RefuseModelConfig at a decode site (labError.decode).
func refusedDecode() *labError {
	return &labError{refusal: true, code: RefuseModelConfig, decode: true}
}
func failed(code string) *labError { return &labError{code: code} }

// Refusal codes: fork features the lab does not serve, each at the fork's
// position in the route.
const (
	RefuseSearchID          = "search_id"
	RefuseDatasetIDType     = "dataset_id_type"
	RefuseProfile           = "fork_profile"
	RefuseMetaFilterManual  = "meta_data_filter_manual"
	RefuseMetaFilterAuto    = "meta_data_filter_auto"
	RefuseMetaFilterMethod  = "meta_data_filter_method"
	RefuseMetadataCondition = "metadata_condition"
	RefuseLegacyModel       = "legacy_model"
	RefuseModelRef          = "model_reference"
	RefuseModelConfig       = "model_config"
	RefuseModelExtra        = "model_extra"
	RefuseCrossLanguages    = "cross_languages"
	RefuseKeyword           = "keyword"
	RefuseTagKBs            = "tag_kb_ids"
	RefuseQuestionType      = "question_type"
	RefuseNonFinite         = "non_finite_number"
	RefuseDigits            = "number_digits"
	RefuseTocEnhance        = "toc_enhance"
	RefuseUseKG             = "use_kg"
	RefuseMetadataEnrich    = "reference_metadata"
	RefuseVisionModel       = "vision_model"
	RefuseBody              = "request_body"
	RefuseDatasetIDSpelling = "dataset_id_spelling"
	RefuseParserConfig      = "parser_config"
	RefuseModelEndpoint     = "model_endpoint"
)

var refusalReasons = map[string]string{
	RefuseSearchID:          "search apps are not served by the lab (Gate Q1)",
	RefuseDatasetIDType:     "dataset ids must be strings",
	RefuseProfile:           "every dataset of the request must carry the fork profile",
	RefuseMetaFilterManual:  "the document metadata store is not served by the lab (Gate Q1)",
	RefuseMetaFilterAuto:    "metadata filter generation needs a chat model (Gate Q3)",
	RefuseMetaFilterMethod:  "meta_data_filter needs a method of disabled, manual, auto or semi_auto",
	RefuseMetadataCondition: "the document metadata store is not served by the lab (Gate Q1)",
	RefuseLegacyModel:       "legacy tenant_llm model references are not served by the lab",
	RefuseModelRef:          "model references must be strings",
	RefuseModelConfig:       "the model's stored configuration cannot be served by the lab",
	RefuseModelExtra:        "the model's stored configuration is not decodable",
	RefuseCrossLanguages:    "cross-language rewriting needs a chat model (Gate Q3)",
	RefuseKeyword:           "keyword extraction needs a chat model (Gate Q3)",
	RefuseTagKBs:            "datasets with tag datasets are not served by the lab (Gate Q1)",
	RefuseQuestionType:      "question must be a string",
	RefuseNonFinite:         "similarity_threshold and vector_similarity_weight must be finite",
	RefuseDigits:            "numbers must be written with ASCII digits",
	RefuseTocEnhance:        "TOC enhancement needs a chat model (Gate Q3)",
	RefuseUseKG:             "knowledge-graph retrieval is not served by the lab (Gate Q1)",
	RefuseMetadataEnrich:    "the document metadata store is not served by the lab (Gate Q1)",
	RefuseVisionModel:       "the datasets' vision model cannot be served by the lab",
	RefuseBody:              "the request body cannot be represented (invalid UTF-8, lone surrogate or nesting)",
	RefuseDatasetIDSpelling: "dataset ids must be spelled as stored (case and trailing spaces)",
	RefuseParserConfig:      "the dataset's parser_config cannot be sent to the query worker (non-finite number or nesting)",
	RefuseModelEndpoint:     "the model's endpoint is not one the query worker may reach",
}

// Failure codes of the lab's machinery.
const (
	FailStore      = "store"
	FailDelegation = "delegation"
	FailWorker     = "worker"
	FailStart      = "worker_start"
	FailBusy       = "worker_busy"
	FailDeadline   = "worker_deadline"
	FailMemory     = "worker_memory"
	FailBoundary   = "worker_boundary"
	FailResult     = "worker_result"
	FailGateway    = "gateway_refusal"
	FailRecheck    = "release_recheck"
	FailScope      = "response_scope"
	FailIdentity   = "identity"
	// FailLegsScope: symbol legs on the interactive shell; FailLegsRequired:
	// a request without legs on the probe shell (WP9 L43: only the jobs carry
	// legs, only through the probe pool); FailLegs: legs the probe worker
	// refuses (symbol domains not null and not a sorted list of distinct
	// names).
	FailLegsScope    = "legs_scope"
	FailLegsRequired = "legs_required"
	FailLegs         = "legs"
	// FailProbeValue: a probe frame value the worker cannot receive (a
	// non-finite number Go cannot convert as the fork would, a gold case
	// shape the fork answers with another exception, a frame over the bound).
	FailProbeValue = "probe_value"
)

var failureReasons = map[string]string{
	FailStore:        "a database read failed",
	FailDelegation:   "the read delegation could not be registered",
	FailWorker:       "the query worker did not answer",
	FailStart:        "the query worker has not started",
	FailBusy:         "every query worker is busy and the queue is full",
	FailDeadline:     "the request's time budget ran out",
	FailMemory:       "the query worker exceeded its memory bound",
	FailBoundary:     "the query worker refused the request at its boundary",
	FailResult:       "the query worker's answer is malformed",
	FailGateway:      "the read gateway refused a request of the query worker",
	FailRecheck:      "dataset or document access changed during the request",
	FailScope:        "the answer holds data outside the request's datasets or documents",
	FailIdentity:     "the request names no user",
	FailLegsScope:    "symbol legs are served by the probe workers only",
	FailLegsRequired: "the probe workers serve only requests with symbol legs",
	FailLegs:         "symbol domains must be null or a non-empty sorted list of distinct names",
	FailProbeValue:   "a value of the probe frame cannot be sent to the probe worker",
}
