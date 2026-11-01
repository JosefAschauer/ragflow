/*
 *  Settings the lab stores but its parse run refuses: one predicate per
 *  refusal of the run's admission (vision_sidecar/canonical_plan.py
 *  admission), evaluated on the dataset's own config. The form shows the
 *  refusal under the control while the value is set; nothing is blocked.
 */

export type RunRefusalCode =
  | 'parser'
  | 'raptor'
  | 'artifact_heading_prefix'
  | 'visual_graph'
  | 'llm_extras'
  | 'parent_chunks';

/** Layout parsers the lab runs (canonical.py LOCAL_LAYOUT_PARSERS). */
const LocalLayoutParsers = ['DeepDOC', 'Docling'];

/** parser:<method>/<layout>: only naive PDFs with a local layout parser. */
export function refusesParser(method: unknown, layout: unknown): boolean {
  const effectiveLayout = layout ?? 'DeepDOC';
  return (
    method !== 'naive' ||
    typeof effectiveLayout !== 'string' ||
    !LocalLayoutParsers.includes(effectiveLayout)
  );
}

/** raptor: inline RAPTOR runs on raptor.do_raptor (use_raptor is no gate). */
export function refusesRaptor(raptor: unknown): boolean {
  if (raptor === undefined || raptor === null) return false;
  if (typeof raptor !== 'object' || Array.isArray(raptor)) return !!raptor;
  return !!(raptor as Record<string, unknown>).do_raptor;
}

/**
 * artifact_heading_prefix: the heading-prefix re-embed runs inside the
 * enrichment follow-up, so the flag refuses only while enrichment is on.
 */
export function refusesArtifactHeadingPrefix(
  enrichment: unknown,
  headingPrefix: unknown,
): boolean {
  return !!enrichment && !!headingPrefix;
}

/** visual_graph: the settle-time visual-graph build. */
export function refusesVisualGraph(enabled: unknown): boolean {
  return !!enabled;
}

/**
 * llm_extras: auto keywords or questions, metadata extraction with a schema,
 * or tag sets (canonical.py requests_model_capability on the dataset config).
 */
export function refusesLlmExtras(config: {
  auto_keywords?: unknown;
  auto_questions?: unknown;
  enable_metadata?: unknown;
  metadata?: unknown;
  built_in_metadata?: unknown;
  tag_kb_ids?: unknown;
}): boolean {
  const nonEmpty = (value: unknown) =>
    Array.isArray(value)
      ? value.length > 0
      : value !== null && typeof value === 'object'
        ? Object.keys(value).length > 0
        : !!value;
  const metadataSchema =
    nonEmpty(config.metadata) || nonEmpty(config.built_in_metadata);
  return (
    !!Number(config.auto_keywords ?? 0) ||
    !!Number(config.auto_questions ?? 0) ||
    (!!config.enable_metadata && metadataSchema) ||
    nonEmpty(config.tag_kb_ids)
  );
}

/**
 * parent_chunks: a non-empty child delimiter after element grouping (the
 * grouping mode itself requires an empty one, so the stored value decides).
 */
export function refusesParentChunks(childrenDelimiter: unknown): boolean {
  return String(childrenDelimiter ?? '') !== '';
}
