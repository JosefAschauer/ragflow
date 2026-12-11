package types

// DatasetStructureSupported reports whether a document engine type serves the
// dataset-structure rows (type_kwd + scope_kwd + raw compile_kwd filters, the
// vector-less kg_build_meta marker). It is the one engine set both guards read:
// the compile writer's (knowledge_compile engineWriter.datasetStructureSupported)
// and the structure read route's (datasetartifact datasetStructureSupported), so
// the write and read sides cannot disagree.
//
// Qdrant serves them on the upstream chunk store; a fork-profile dataset is
// refused there by the bounded engine, by name. OceanBase, SeekDB, SereneDB and
// the other SQL engines have explicit schemas without these filter keys. The
// empty type is a process with no engine initialised (unit tests).
func DatasetStructureSupported(engineType string) bool {
	switch engineType {
	case "infinity", "elasticsearch", "opensearch", "qdrant", "":
		return true
	default:
		return false
	}
}
