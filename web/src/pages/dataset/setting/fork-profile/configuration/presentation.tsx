import {
  AutoKeywordsFormField,
  AutoQuestionsFormField,
} from '@/components/auto-keywords-form-field';
import { ForkLayoutRecognizeFormField } from '../components/fork-layout-recognize-form-field';
import {
  ConfigurationFormContainer,
  MainContainer,
} from '../configuration-form-container';
import { useOwnerTenantId } from '../../../contexts/knowledge-base-context';
import { AutoMetadata, GlobalIndexModelItem } from './common-item';
import { FormLayout } from '@/constants/form';
import { AutoExtrasNote } from '../components/auto-extras-note';

export function PresentationConfiguration() {
  const ownerTenantId = useOwnerTenantId();
  return (
    <MainContainer>
      <ConfigurationFormContainer>
        <ForkLayoutRecognizeFormField
          ownerTenantId={ownerTenantId}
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
        <AutoExtrasNote />
      </ConfigurationFormContainer>

      {/* <ConfigurationFormContainer>
        <TagItems></TagItems>
      </ConfigurationFormContainer> */}
    </MainContainer>
  );
}
