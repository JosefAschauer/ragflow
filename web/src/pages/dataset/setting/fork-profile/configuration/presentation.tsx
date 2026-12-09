import {
  AutoKeywordsFormField,
  AutoQuestionsFormField,
} from '@/components/auto-keywords-form-field';
import { ForkLayoutRecognizeFormField } from '../components/fork-layout-recognize-form-field';
import {
  ConfigurationFormContainer,
  MainContainer,
} from '../configuration-form-container';
import { useResourceTenantId } from '../../../contexts/knowledge-base-context';
import { AutoMetadata, GlobalIndexModelItem } from './common-item';
import { FormLayout } from '@/constants/form';

export function PresentationConfiguration() {
  const ownerTenantId = useResourceTenantId();
  return (
    <MainContainer>
      <ConfigurationFormContainer>
        <ForkLayoutRecognizeFormField
          resourceTenantId={ownerTenantId}
        ></ForkLayoutRecognizeFormField>
        <GlobalIndexModelItem />
      </ConfigurationFormContainer>

      <ConfigurationFormContainer>
        <AutoMetadata />
        <AutoKeywordsFormField
          layout={FormLayout.Horizontal}
        ></AutoKeywordsFormField>
        <AutoQuestionsFormField
          layout={FormLayout.Horizontal}
        ></AutoQuestionsFormField>
      </ConfigurationFormContainer>

      {/* <ConfigurationFormContainer>
        <TagItems></TagItems>
      </ConfigurationFormContainer> */}
    </MainContainer>
  );
}
