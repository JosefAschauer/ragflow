// Package forksettings holds the Go ports of the fork's settings logic for
// fork-profile datasets (Gate F plan v2 §F2, amended by v2.1-v2.3): parser
// config defaults and merges, the dataset update blocks, the document PATCH
// config path, the vision-setting propagation, the enrichment-backfill
// decision, apply_kb, the metadata projection and the GraphRAG limits.
//
// The ports are pinned by vision_sidecar/testdata/fork_settings_golden.json
// (golden_test.go): the fork's own functions, run by the F-a generator, and
// the lab rules F-SET-1, -10, -11, -12 and -13 recorded there as lab_output.
// CreateDatasetBlock (create_dataset's request block) and VisionKeysChanged
// (the lab's interim vision refusal) have no golden helper yet and are pinned
// by unit tests.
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
	"fmt"

	"ragflow/internal/common"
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
	// raises KeyError, also with a parser_config. The lab refuses before any
	// side effect. The paths where a parser_config avoids the call (a chunk
	// method switch) wrap it with that hint.
	ErrAudioDefaults = errors.New("forksettings: chunk method audio has no parser defaults in the fork (F-SET-11)")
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
	// ErrOverflow: a number is beyond what the fork's arithmetic converts
	// (the fork's OverflowError: int() of an infinite float, an int too large
	// for a float).
	ErrOverflow = errors.New("forksettings: number out of range")
)

// errAudioDefaultsHint wraps ErrAudioDefaults on a chunk-method switch,
// where sending a parser_config avoids the defaults lookup.
func errAudioDefaultsHint(err error) error {
	if errors.Is(err, ErrAudioDefaults) {
		return fmt.Errorf("%w; send a parser_config with it", err)
	}
	return err
}

// File types the chunk-method check reads (api/db FileType).
const (
	FileTypeVisual = "visual"
	FileTypeAural  = "aural"
)

// FileNameLenLimit is the fork's document name limit in UTF-8 bytes
// (api/constants.py FILE_NAME_LEN_LIMIT).
const FileNameLenLimit = 255

// Refusal is a fork error result: the code (the fork's RetCode, equal to
// common.ErrorCode) and message the route answers.
type Refusal struct {
	Code    common.ErrorCode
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
