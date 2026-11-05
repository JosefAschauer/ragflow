import { removeUselessFieldsFromValues } from '@/utils/form';
import { withRemovedLlmSettingKeys } from '../llm-setting-put-body';

// Invariant 214 (RC-37): the PUT merges llm_setting, so a key the form must remove travels as null.
function saveBody(values: Record<string, any>) {
  const next = removeUselessFieldsFromValues(values, 'llm_setting.');
  return withRemovedLlmSettingKeys(next.llm_setting);
}

describe('chat settings PUT body (RC-37)', () => {
  it('W1: a switched-off variable is sent as null', () => {
    const body = saveBody({
      temperatureEnabled: false,
      llm_setting: { temperature: 0.4 },
    });
    expect(body).toHaveProperty('temperature', null);
  });

  it('W2: a switched-on variable keeps its value', () => {
    const body = saveBody({
      temperatureEnabled: true,
      topPEnabled: true,
      llm_setting: { temperature: 0.4, top_p: 0.9 },
    });
    expect(body.temperature).toBe(0.4);
    expect(body.top_p).toBe(0.9);
  });

  it('W3: a switched-on variable with an emptied value is sent as null', () => {
    const body = saveBody({
      maxTokensEnabled: true,
      llm_setting: { max_tokens: '' },
    });
    expect(body).toHaveProperty('max_tokens', null);
  });

  it('W4: the legacy conversation_memory_enabled is sent as null, other keys untouched', () => {
    const body = saveBody({
      llm_setting: {
        conversation_memory_enabled: false,
        conversation_memory_context_size: 8000,
        rerank_window: 40,
      },
    });
    expect(body).toHaveProperty('conversation_memory_enabled', null);
    expect(body.conversation_memory_context_size).toBe(8000);
    expect(body.rerank_window).toBe(40);
  });

  it('every switch variable is present in the body, set or null', () => {
    const body = saveBody({ llm_setting: {} });
    [
      'temperature',
      'top_p',
      'presence_penalty',
      'frequency_penalty',
      'max_tokens',
    ].forEach((field) => expect(body).toHaveProperty(field, null));
  });
});
