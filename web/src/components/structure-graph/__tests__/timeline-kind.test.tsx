import { render, screen } from '@testing-library/react';
import { CompilationTemplateKind } from '@/constants/compilation';
import {
  GenerateType,
  GenerateTypeMap,
  ProcessingTypeMap,
} from '@/constants/knowledge';
import en from '@/locales/en';
import {
  ProcessingTypeViewModeMap,
  StructureKinds,
  ViewMode,
  ViewModeGenerateTypeMap,
  ViewModeIconMap,
  ViewModeLabelKeyMap,
} from '@/pages/dataset/compilation/constants';
import { CompilationEmptyState } from '@/pages/dataset/compilation/empty-state';
import { adaptTimelineToX6Data } from '../adapters';
import { RepresentationRenderer } from '../representation-renderer';

const mockTimelineRender = jest.fn();

jest.mock('../timeline-x6-graph', () => ({
  __esModule: true,
  default: (props: unknown) => {
    mockTimelineRender(props);
    return <div data-testid="timeline-x6-graph" />;
  },
}));
jest.mock('@/components/artifact-force-graph', () => ({
  __esModule: true,
  default: () => null,
}));
jest.mock('@/components/ui/tree-view', () => ({ TreeView: () => null }));
jest.mock('../mindmap-g6-graph', () => ({
  __esModule: true,
  default: () => null,
}));
jest.mock('@/ee/components/structure-graph/representation-renderer', () => ({
  __esModule: true,
  renderRepresentation: () => null,
}));
jest.mock('@/hooks/use-dataset-generate', () => ({
  useGenerateStatus: () => ({ status: 'idle' }),
}));
jest.mock('@/pages/dataset/compilation/compile-progress-board', () => ({
  CompileProgressBoard: () => null,
}));
jest.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));

const Template = {
  // The literal the backend sends, so a missing enum member cannot match.
  kind: 'timeline' as CompilationTemplateKind,
  template_id: 'tl',
  template_name: 'timeline',
  entities: [
    { id: 'T1', name: '1905', type: 'timestamp', description: 'A year' },
    { id: 'E1', name: 'Paper', type: 'event', description: 'An event' },
  ],
  relations: [
    { from: 'T1', to: 'E1', type: 'precedes' },
    { from: 'T1', to: 'Missing', type: 'precedes' },
  ],
};

describe('timeline compile kind', () => {
  it('adapts timestamps to circles, other entities to rects, and keeps only edges between known entities', () => {
    const { nodes, edges } = adaptTimelineToX6Data(Template);
    expect(nodes.map((node) => [node.id, node.shape])).toEqual([
      ['T1', 'circle'],
      ['E1', 'rect'],
    ]);
    expect(edges).toHaveLength(1);
    expect(edges[0]).toMatchObject({ source: 'T1', target: 'E1' });
  });

  it('renders the timeline graph for the timeline kind', () => {
    render(<RepresentationRenderer template={Template} />);
    expect(screen.getByTestId('timeline-x6-graph')).toBeTruthy();
    expect(mockTimelineRender).toHaveBeenCalled();
    expect(
      screen.queryByText('knowledgeCompilation.representationUnsupported'),
    ).toBeNull();
  });

  it('wires the timeline view into the compilation constants', () => {
    expect(StructureKinds).toContain(ViewMode.Timeline);
    expect(ViewModeGenerateTypeMap[ViewMode.Timeline]).toBe(
      GenerateType.Timeline,
    );
    expect(ProcessingTypeViewModeMap['Timeline']).toBe(ViewMode.Timeline);
    expect(ViewModeLabelKeyMap[ViewMode.Timeline]).toBe(
      'knowledgeCompilation.structureTimeline',
    );
    expect(ViewModeIconMap[ViewMode.Timeline]).toBeDefined();
  });

  it('maps the Timeline task type in the knowledge constants', () => {
    expect((ProcessingTypeMap as Record<string, string>)['Timeline']).toBe(
      'Timeline',
    );
    expect(GenerateTypeMap[GenerateType.Timeline]).toBe('Timeline');
  });

  it('titles the timeline empty state', () => {
    render(<CompilationEmptyState type={ViewMode.Timeline} />);
    expect(
      screen.getByText('knowledgeCompilation.noStructureTimeline'),
    ).toBeTruthy();
  });

  it('carries the timeline keys in the en resources', () => {
    const translation = en.translation as Record<string, any>;
    expect(translation.knowledgeCompilation.structureTimeline).toBe('Timeline');
    expect(translation.knowledgeCompilation.noStructureTimeline).toBe(
      'No timeline yet',
    );
    expect(translation.chunk.representationKinds.timeline).toBe('Timeline');
  });
});
