import { act, fireEvent, render, screen } from '@testing-library/react';
import React from 'react';

jest.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string, options?: { version?: string }) =>
      options?.version ? `${key}:${options.version}` : key,
  }),
}));

import { TooltipProvider } from '@/components/ui/tooltip';
import {
  ArtifactGroupingMark,
  artifactGroupingStamp,
} from '../artifact-grouping';

// G9 P11 (g9_design.md): the list answers the stamp on fork-profile datasets
// only. A missing key hides the mark; null, "" and blank mean not run.
describe('artifactGroupingStamp', () => {
  it.each([
    [undefined, 'hidden'],
    [null, 'not_run'],
    ['', 'not_run'],
    ['  ', 'not_run'],
    ['v1', 'done'],
  ] as const)('%p -> %s', (version, want) => {
    expect(artifactGroupingStamp(version)).toBe(want);
  });
});

function renderMark(version: string | null | undefined) {
  const record = (
    version === undefined ? {} : { artifact_enrichment_version: version }
  ) as any;
  return render(
    React.createElement(
      TooltipProvider,
      null,
      React.createElement(ArtifactGroupingMark, { record }),
    ),
  );
}

// G9 P12: the mark's label and tooltip per input cell.
describe('ArtifactGroupingMark', () => {
  it('renders nothing when the list carries no stamp', () => {
    const { container } = renderMark(undefined);
    expect(
      container.querySelector(
        '[data-testid="ds-file-artifact-grouping-status"]',
      ),
    ).toBeNull();
  });

  it.each([null, '', '  '])('reads %p as not grouped', (version) => {
    renderMark(version);
    const mark = screen.getByTestId('ds-file-artifact-grouping-status');
    expect(mark.getAttribute('data-state')).toBe('not_run');
    expect(mark.textContent).toBe('knowledgeDetails.artifactGroupingNotRun');
  });

  it('reads a version as grouped and names it in the tooltip', async () => {
    renderMark('v1');
    const mark = screen.getByTestId('ds-file-artifact-grouping-status');
    expect(mark.getAttribute('data-state')).toBe('done');
    expect(mark.textContent).toBe('knowledgeDetails.artifactGroupingDone');
    await act(async () => {
      fireEvent.focus(mark);
    });
    expect(
      (
        await screen.findAllByText(
          'knowledgeDetails.artifactGroupingVersion:v1',
        )
      ).length,
    ).toBeGreaterThan(0);
  });
});
