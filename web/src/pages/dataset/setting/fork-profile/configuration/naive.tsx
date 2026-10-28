import {
  AutoKeywordsFormField,
  AutoQuestionsFormField,
} from '@/components/auto-keywords-form-field';
import { ChildrenDelimiterForm } from '@/components/children-delimiter-form';
import { DelimiterFormField } from '@/components/delimiter-form-field';
import { ExcelToHtmlFormField } from '@/components/excel-to-html-form-field';
import { ForkLayoutRecognizeFormField } from '../components/fork-layout-recognize-form-field';
import { MaxTokenNumberFormField } from '@/components/max-token-number-from-field';
import {
  ConfigurationFormContainer,
  MainContainer,
} from '../configuration-form-container';
import { useOwnerTenantId } from '../../../contexts/knowledge-base-context';
import {
  ArtifactEnrichmentToggle,
  ArtifactEnrichmentVlmModelItem,
  AutoMetadata,
  ElementGroupingToggle,
  EnableTocToggle,
  GlobalIndexModelItem,
  HeadingPrefixToggle,
  ImageContextWindow,
  OverlappedPercent,
  SymbolDomainItem,
  VisionRagSettings,
} from './common-item';
import { isElementGroupingActive } from './element-grouping';
import { FormLayout } from '@/constants/form';
import { Separator } from '@/components/ui/separator';
import { useFormContext } from 'react-hook-form';
import { AutoExtrasNote } from '../components/auto-extras-note';
import { ParentChunksNote } from '../components/parent-chunks-note';

export function NaiveConfiguration() {
  const ownerTenantId = useOwnerTenantId();
  const form = useFormContext();
  // Element-grouping mode is derived, not a separate persisted flag: it is ON exactly when the
  // backend eligibility gate (enrichment_ungrouped_by_config) is open — chunk_token_num===0 AND
  // empty children_delimiter. While on, it OWNS those knobs, so they are locked. (invariant 147)
  const grouping = isElementGroupingActive(
    form.watch('parser_config.chunk_token_num'),
    form.watch('parser_config.children_delimiter'),
  );
  return (
    <MainContainer>
      <ConfigurationFormContainer>
        <ForkLayoutRecognizeFormField
          testId="ds-settings-parser-pdf-parser-select"
          ownerTenantId={ownerTenantId}
        ></ForkLayoutRecognizeFormField>
        <ElementGroupingToggle />
        <MaxTokenNumberFormField
          initialValue={512}
          disabled={grouping}
          sliderTestId="ds-settings-parser-recommended-chunk-size-slider"
          numberInputTestId="ds-settings-parser-recommended-chunk-size-input"
        ></MaxTokenNumberFormField>
        <EnableTocToggle />
        <OverlappedPercent />
        <DelimiterFormField disabled={grouping}></DelimiterFormField>
        <ChildrenDelimiterForm disabled={grouping} />
        <ParentChunksNote />
        <ImageContextWindow />
        <SymbolDomainItem />
        <VisionRagSettings />
        <ArtifactEnrichmentToggle disabled={grouping} />
        <ArtifactEnrichmentVlmModelItem />
        <HeadingPrefixToggle />
        <ExcelToHtmlFormField></ExcelToHtmlFormField>
      </ConfigurationFormContainer>
      <ConfigurationFormContainer>
        <Separator />
        <GlobalIndexModelItem />
        <AutoMetadata />
        <AutoKeywordsFormField
          layout={FormLayout.Horizontal}
        ></AutoKeywordsFormField>
        <AutoQuestionsFormField
          layout={FormLayout.Horizontal}
        ></AutoQuestionsFormField>
        <AutoExtrasNote />
        {/* <TagItems></TagItems> */}
      </ConfigurationFormContainer>
    </MainContainer>
  );
}
