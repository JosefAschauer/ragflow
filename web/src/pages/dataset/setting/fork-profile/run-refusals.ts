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
  | 'tag_kb'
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
 * tag_kb: tag sets on the dataset (canonical.py llm_extras' tags gate, the
 * dataset's tag_kb_ids). Auto keywords, auto questions and metadata
 * extraction run in the lab parse and are not refused.
 */
export function refusesTagKb(tagKbIds: unknown): boolean {
  return Array.isArray(tagKbIds)
    ? tagKbIds.length > 0
    : tagKbIds !== null && typeof tagKbIds === 'object'
      ? Object.keys(tagKbIds).length > 0
      : !!tagKbIds;
}

/**
 * parent_chunks: a non-empty child delimiter after element grouping (the
 * grouping mode itself requires an empty one, so the stored value decides).
 */
export function refusesParentChunks(childrenDelimiter: unknown): boolean {
  return String(childrenDelimiter ?? '') !== '';
}
