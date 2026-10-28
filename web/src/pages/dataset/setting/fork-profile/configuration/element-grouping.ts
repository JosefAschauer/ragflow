/*
 *  Pure, UI-free core of the dataset "Element grouping (figures & tables)" toggle.
 *
 *  Grouping mode = the artifact-enrichment GROUP eligibility gate on the backend
 *  (enrichment_ungrouped_by_config): chunk_token_num === 0 AND an empty children_delimiter (each
 *  parse element becomes its own atomic chunk / "fused children"). It is mutually exclusive with the
 *  parent-child feature (a non-empty children_delimiter turns grouping off). Kept as a derived state
 *  — no new persisted flag — so the UI toggle can never drift from what the backend actually does.
 *  (invariant 147)
 */

/** ON iff the parse config is in grouping mode: atomic chunks + no child delimiter. */
export function isElementGroupingActive(
  chunkTokenNum: unknown,
  childrenDelimiter: unknown,
): boolean {
  return Number(chunkTokenNum) === 0 && String(childrenDelimiter ?? '') === '';
}

/** Fields set when grouping is turned ON (enrichment forced on; parent-child off). */
export const ELEMENT_GROUPING_ON_PATCH: Record<string, unknown> = {
  chunk_token_num: 0,
  children_delimiter: '',
  enable_children: false,
  artifact_enrichment_enabled: true,
};

/** Fields restored when grouping is turned OFF — the fresh-naive defaults exactly as today. */
export const ELEMENT_GROUPING_OFF_PATCH: Record<string, unknown> = {
  chunk_token_num: 512,
  delimiter: '\n',
  children_delimiter: '\n',
  enable_children: false,
  artifact_enrichment_enabled: false,
};
