import {
  AutoKeywordsFormField,
  AutoQuestionsFormField,
} from '@/components/auto-keywords-form-field';
import { ForkLayoutRecognizeFormField } from '../components/fork-layout-recognize-form-field';
import { ConfigurationFormContainer } from '../configuration-form-container';
import { useOwnerTenantId } from '../../../contexts/knowledge-base-context';
import { AutoMetadata, GlobalIndexModelItem } from './common-item';
import { FormLayout } from '@/constants/form';
import { AutoExtrasNote } from '../components/auto-extras-note';

export function OneConfiguration() {
  const ownerTenantId = useOwnerTenantId();
  return (
    <ConfigurationFormContainer>
      <ForkLayoutRecognizeFormField
        ownerTenantId={ownerTenantId}
      ></ForkLayoutRecognizeFormField>
      <GlobalIndexModelItem />
      <>
        <AutoMetadata />
        <AutoKeywordsFormField
          layout={FormLayout.Horizontal}
        ></AutoKeywordsFormField>
        <AutoQuestionsFormField
          layout={FormLayout.Horizontal}
        ></AutoQuestionsFormField>
        <AutoExtrasNote />
      </>

      {/* <TagItems></TagItems> */}
    </ConfigurationFormContainer>
  );
}
