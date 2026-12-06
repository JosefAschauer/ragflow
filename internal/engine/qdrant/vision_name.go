package qdrant

import (
	"errors"
	"fmt"
	"math"
	"regexp"
	"strconv"
	"strings"
)

// The vision collection names (RC-267, prod rag/utils/vision_rag.py
// vision_index_name, parse_vision_collection_name and owned_by). The
// contract is the golden
// vision_sidecar/vendor/test/unit_test/rag/utils/rc267_vision_collection_name_golden.json:
//
//   - legacy, tenant-wide, never generated: ragflow_{tenant}_vision;
//   - per dataset, generation 0 (the name before RC-267): ragflow_{tenant}_{kb}_vision;
//   - per dataset, generation N >= 1: ragflow_{tenant}_{kb}_g{N}_vision.
//
// This file is the only Go code that spells these names.

// visionSuffix ends every vision collection name.
const visionSuffix = "_vision"

// MaxVisionGeneration is the largest generation (the INT NOT NULL DEFAULT 0
// columns knowledgebase.vision_generation and task.vision_generation).
const MaxVisionGeneration = math.MaxInt32

var (
	perKBVisionName  = regexp.MustCompile(`^ragflow_([0-9a-f]{32})_([0-9a-f]{32})(?:_g([1-9][0-9]*))?_vision$`)
	legacyVisionName = regexp.MustCompile(`^ragflow_([0-9a-f]{32})_vision$`)
)

// ErrVisionName is returned for a name the codec refuses to build or parse.
var ErrVisionName = errors.New("qdrant: invalid vision collection name")

// VisionName returns the dataset's vision collection for the generation. It
// refuses an empty kbID and a generation outside [0, MaxVisionGeneration];
// the ids are not checked for shape (the parser is the strict side), so
// generation 0 is byte-equal to the name before RC-267 for every caller.
func VisionName(tenantID, kbID string, generation int64) (string, error) {
	if kbID == "" {
		return "", fmt.Errorf("%w: a per-dataset vision collection needs a dataset id", ErrVisionName)
	}
	if generation < 0 || generation > MaxVisionGeneration {
		return "", fmt.Errorf("%w: vision generation %d outside 0..%d", ErrVisionName, generation, MaxVisionGeneration)
	}
	if generation == 0 {
		return "ragflow_" + tenantID + "_" + kbID + visionSuffix, nil
	}
	return "ragflow_" + tenantID + "_" + kbID + "_g" + strconv.FormatInt(generation, 10) + visionSuffix, nil
}

// LegacyVisionName returns the tenant-wide vision collection, which no
// dataset owns.
func LegacyVisionName(tenantID string) string {
	return "ragflow_" + tenantID + visionSuffix
}

// VisionNameKind classifies a parsed vision collection name.
type VisionNameKind int

const (
	// VisionNamePerKB is a per-dataset collection of some generation.
	VisionNamePerKB VisionNameKind = iota + 1
	// VisionNameLegacy is the tenant-wide collection.
	VisionNameLegacy
)

// VisionNameParts is a parsed vision collection name. KBID and Generation are
// set for VisionNamePerKB only.
type VisionNameParts struct {
	Kind       VisionNameKind
	TenantID   string
	KBID       string
	Generation int64
}

// ParseVisionName parses a whole name as a per-dataset or legacy vision
// collection with 32-character lowercase hex ids. Anything else, a
// generation above MaxVisionGeneration included, is ErrVisionName.
func ParseVisionName(name string) (VisionNameParts, error) {
	if m := perKBVisionName.FindStringSubmatch(name); m != nil {
		parts := VisionNameParts{Kind: VisionNamePerKB, TenantID: m[1], KBID: m[2]}
		if digits := m[3]; digits != "" {
			// The digit count bounds the value before the conversion: a name
			// is untrusted input.
			if len(digits) > len(strconv.Itoa(MaxVisionGeneration)) {
				return VisionNameParts{}, ErrVisionName
			}
			generation, err := strconv.ParseInt(digits, 10, 64)
			if err != nil || generation > MaxVisionGeneration {
				return VisionNameParts{}, ErrVisionName
			}
			parts.Generation = generation
		}
		return parts, nil
	}
	if m := legacyVisionName.FindStringSubmatch(name); m != nil {
		return VisionNameParts{Kind: VisionNameLegacy, TenantID: m[1]}, nil
	}
	return VisionNameParts{}, ErrVisionName
}

// OwnsVisionCollection reports whether the whole collection belongs to the
// dataset and may be dropped whole: a per-dataset name of any generation with
// exactly that tenant and dataset. The legacy collection is owned by none.
func OwnsVisionCollection(tenantID, kbID, name string) bool {
	parts, err := ParseVisionName(name)
	return err == nil && parts.Kind == VisionNamePerKB && parts.TenantID == tenantID && parts.KBID == kbID
}

// IsVisionCollection reports whether name is in the vision family by its
// suffix alone: the classification the vision routes, the text collection
// check and the lab-data import use. It is not the parser and admits ids of
// any shape.
func IsVisionCollection(name string) bool {
	return strings.HasSuffix(name, visionSuffix)
}
