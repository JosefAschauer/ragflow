// Package forksettings holds the Go ports of the fork's settings logic for
// fork-profile datasets (Gate F plan v2 §F2, amended by v2.1-v2.3): parser
// config defaults and merges, the dataset update blocks, the document PATCH
// config path, the vision-setting propagation, the enrichment-backfill
// decision, apply_kb, the metadata projection and the GraphRAG limits.
//
// Every port is pinned by vision_sidecar/testdata/fork_settings_golden.json
// (golden_test.go): the fork's own functions, run by the F-a generator, and
// the lab rules F-SET-1, -10, -11, -12 and -13 recorded there as lab_output.
// The ports implement the lab rules; they never reproduce the fork defects
// those rules fix.
//
// Values are decoded JSON: nil, bool, string, json.Number (decoders use
// UseNumber, so 2.0 stays a float token), []any and map[string]any. The ports
// compare and test them with Python's semantics (True == 1 == 1.0; an empty
// container is false), because the fork's code does. Parser ids are the
// fork's (naive, not Go's general): callers translate with
// entity.LegacyParserID on the way in (plan v2.1 G-N2).
//
// The ports are pure. Reads and writes the fork performs inline (document
// rows, resets, store steps, model lookups) are callbacks or plan steps that
// the storage, route and reset slices (F-d to F-g) implement.
package forksettings

import (
	"errors"
)

// Errors the ports return where the fork raises. Each names the Python
// exception class the fork raises at that point (golden case field
// `exception`).
var (
	// ErrUnknownChunkMethod: get_parser_config has no entry for the method
	// (the fork's KeyError).
	ErrUnknownChunkMethod = errors.New("forksettings: unknown chunk method")
	// ErrAudioDefaults is the lab's named refusal for F-SET-11: the fork's
	// validator admits `audio`, but get_parser_config has no entry for it and
	// raises KeyError. The lab refuses before any side effect.
	ErrAudioDefaults = errors.New("forksettings: chunk method audio has no parser defaults in the fork (F-SET-11); send a parser_config with it")
	// ErrNotObject: a value the fork reads as an object is not one (the
	// fork's AttributeError).
	ErrNotObject = errors.New("forksettings: value is not an object")
	// ErrType: a value has a type the fork's code cannot use (the fork's
	// TypeError). The fork's request models refuse such values before the
	// ports run.
	ErrType = errors.New("forksettings: value has the wrong type")
	// ErrDatasetNotFound: the dataset row is gone (the fork's LookupError
	// "Can't find this dataset!").
	ErrDatasetNotFound = errors.New("forksettings: can't find this dataset")
)

// RetCode values the ports answer (common/constants.py RetCode).
const (
	CodeExceptionError = 100
	CodeArgumentError  = 101
	CodeDataError      = 102
)

// TaskStatus values (common/constants.py TaskStatus): a document row's `run`.
const (
	TaskUnstart  = "0"
	TaskRunning  = "1"
	TaskCancel   = "2"
	TaskDone     = "3"
	TaskFail     = "4"
	TaskSchedule = "5"
)

// File types the chunk-method check reads (api/db FileType).
const (
	FileTypeVisual = "visual"
	FileTypeAural  = "aural"
)

// FileNameLenLimit is the fork's document name limit in UTF-8 bytes
// (api/constants.py FILE_NAME_LEN_LIMIT).
const FileNameLenLimit = 255

// Refusal is a fork error result: the code and message the route answers.
type Refusal struct {
	Code    int
	Message string
}

// Env is the deployment environment the fork reads through os.environ:
// VISION_SPARSE_MODE and VISION_SPARSE_MODEL (get_parser_config's sparse
// defaults), MAX_CONCURRENT_CHATS and MAX_CONCURRENT_PROCESS_AND_EXTRACT_CHUNK
// (the GraphRAG deployment ceilings). A key that is absent is unset.
type Env map[string]string

// ProductionEnv returns production's values for the keys Env carries
// (ragflow_test, read-only, 2026-10-08; plan v2 F12): the lab setting's
// default, so lab defaults equal production's.
func ProductionEnv() Env {
	return Env{
		"VISION_SPARSE_MODE":                       "sentence_transformers",
		"VISION_SPARSE_MODEL":                      "naver/splade-v3-distilbert",
		"MAX_CONCURRENT_CHATS":                     "32",
		"MAX_CONCURRENT_PROCESS_AND_EXTRACT_CHUNK": "32",
	}
}
