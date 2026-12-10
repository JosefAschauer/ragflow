import { TooltipProvider } from '@/components/ui/tooltip';
import { fireEvent, render, screen } from '@testing-library/react';
import fs from 'node:fs';
import path from 'node:path';
import { FormProvider, useForm } from 'react-hook-form';
import { VisionChatRetrievalSettings } from '../vision-chat-retrieval-settings';

/*
 * Selecting a vision model clears its paired tenant model id, so the save
 * resolves the new name instead of keeping the previous model's id. Each
 * select filters on the type name the Go model catalog answers
 * (internal/entity/testdata/model_type_names.json, asserted by the Go test).
 */

const ModelTypeNames: Record<string, string> = JSON.parse(
  fs.readFileSync(
    path.resolve(
      __dirname,
      '../../../../../../../internal/entity/testdata/model_type_names.json',
    ),
    'utf8',
  ),
);

// jsdom lacks the layout observers the slider and select primitives use.
class NoopResizeObserver {
  observe() {}
  unobserve() {}
  disconnect() {}
}
globalThis.ResizeObserver ??= NoopResizeObserver as never;

jest.mock('@/routes', () => ({ Routes: {} }));

jest.mock('@/components/model-tree-select', () => ({
  ModelTreeSelect: ({
    modelTypes,
    onChange,
  }: {
    modelTypes: string[];
    onChange: (value: string) => void;
  }) => (
    <button
      type="button"
      data-testid={`model-select-${modelTypes.join('-')}`}
      onClick={() => onChange('new-model')}
    />
  ),
}));

function renderPanel() {
  const holder: Record<string, any> = {};
  function Wrapper() {
    const form = useForm({
      defaultValues: {
        llm_setting: {
          vision_rerank_id: 'old-reranker',
          tenant_vision_rerank_id: 'x',
          vision_grounding_id: 'old-grounder',
          tenant_vision_grounding_id: 'y',
        },
      },
    });
    holder.form = form;
    return (
      <TooltipProvider>
        <FormProvider {...form}>
          <VisionChatRetrievalSettings />
        </FormProvider>
      </TooltipProvider>
    );
  }
  render(<Wrapper />);
  return () => holder.form;
}

describe('VisionChatRetrievalSettings model selects', () => {
  it.each([
    [
      ModelTypeNames.ModelTypeVisionRerank,
      'vision_rerank_id',
      'tenant_vision_rerank_id',
    ],
    [
      ModelTypeNames.ModelTypeImage2Text,
      'vision_grounding_id',
      'tenant_vision_grounding_id',
    ],
  ])(
    'selecting a %s model clears the paired tenant id to null',
    (modelType, nameKey, idKey) => {
      const form = renderPanel();

      fireEvent.click(screen.getByTestId(`model-select-${modelType}`));

      expect(form().getValues(`llm_setting.${nameKey}`)).toBe('new-model');
      expect(form().getValues(`llm_setting.${idKey}`)).toBeNull();
      expect(form().formState.dirtyFields.llm_setting?.[idKey]).toBe(true);
    },
  );
});
