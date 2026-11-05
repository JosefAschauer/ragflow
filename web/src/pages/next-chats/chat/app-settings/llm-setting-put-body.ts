import { variableEnabledFieldMap } from '@/constants/chat';

/**
 * The chat PUT merges the submitted `llm_setting` over the stored one (invariant 214, RC-37),
 * so an omitted key is kept, never removed. A key the form must remove is therefore sent as
 * `null`, which the server reads as "remove":
 * - a switch variable (temperature, top_p, ...) that is switched off, or switched on with its
 *   value emptied (the form only knows "off" as an absent key);
 * - the legacy `conversation_memory_enabled`, superseded by the context size.
 */
export function withRemovedLlmSettingKeys(
  llmSetting: Record<string, unknown>,
): Record<string, unknown> {
  const next: Record<string, unknown> = { ...llmSetting };
  Object.values(variableEnabledFieldMap).forEach((field) => {
    if (next[field] === undefined || next[field] === '') {
      next[field] = null;
    }
  });
  next.conversation_memory_enabled = null;
  return next;
}
