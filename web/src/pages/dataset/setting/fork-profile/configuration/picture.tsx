import {
  AutoKeywordsFormField,
  AutoQuestionsFormField,
} from '@/components/auto-keywords-form-field';
import { ConfigurationFormContainer } from '../configuration-form-container';
import {
  AutoMetadata,
  GlobalIndexModelItem,
  SymbolDomainItem,
  VisionRagSettings,
} from './common-item';
import { FormLayout } from '@/constants/form';

export function PictureConfiguration() {
  return (
    <ConfigurationFormContainer>
      <>
        <GlobalIndexModelItem />
        <SymbolDomainItem />
        <VisionRagSettings />
        <AutoMetadata />
        <AutoKeywordsFormField
          layout={FormLayout.Horizontal}
        ></AutoKeywordsFormField>
        <AutoQuestionsFormField
          layout={FormLayout.Horizontal}
        ></AutoQuestionsFormField>
      </>
      {/* <TagItems></TagItems> */}
    </ConfigurationFormContainer>
  );
}
