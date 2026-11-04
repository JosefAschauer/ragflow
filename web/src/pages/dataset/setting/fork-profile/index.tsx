import { Button } from '@/components/ui/button';
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from '@/components/ui/card';
import Divider from '@/components/ui/divider';
import { Form } from '@/components/ui/form';
import { DocumentParserType } from '@/constants/knowledge';
import { IConnector } from '@/interfaces/database/dataset';
import { useDataSourceInfo } from '@/pages/user-setting/data-source/constant';
import { IDataSourceBase } from '@/pages/user-setting/data-source/interface';
import { zodResolver } from '@hookform/resolvers/zod';
import { useEffect, useState } from 'react';
import { useForm, useWatch } from 'react-hook-form';
import { useTranslation } from 'react-i18next';
import { z } from 'zod';
import LinkDataSource, {
  IDataSourceNodeProps,
} from '../components/link-data-source';
import { ChunkMethodForm } from './chunk-method-form';
import ChunkMethodLearnMore from './chunk-method-learn-more';
import GraphRagItems from './components/graph-rag-form-fields';
import RaptorFormFields from './components/raptor-form-fields';
import { MainContainer } from './configuration-form-container';
import { ChunkMethodItem } from './configuration/common-item';
import { DataSetContext } from './dataset-context';
import { buildForkSettingsFormDefaults } from './form-defaults';
import { formSchema } from './form-schema';
import { GeneralForm } from './general-form';
import { useFetchKnowledgeConfigurationOnMount } from './hooks';
import { SavingButton } from './saving-button';
/**
 * The settings page of a fork-profile dataset: the fork's settings form over
 * the dataset's fork config (fork_parser_config), built-in chunk methods
 * only. Controls the lab has no route for are named in place; settings the
 * lab parse run refuses carry the refusal under their control.
 */
export default function ForkProfileDatasetSetting() {
  const { t } = useTranslation();

  const form = useForm<z.infer<typeof formSchema>>({
    resolver: zodResolver(formSchema),
    defaultValues: buildForkSettingsFormDefaults(t),
  });
  const { dataSourceInfo } = useDataSourceInfo();
  const { knowledgeDetails, loading: datasetSettingLoading } =
    useFetchKnowledgeConfigurationOnMount(form);
  const [sourceData, setSourceData] = useState<IDataSourceNodeProps[]>();

  useEffect(() => {
    if (knowledgeDetails) {
      const source_data: IDataSourceNodeProps[] = (
        knowledgeDetails?.connectors ?? []
      ).map((connector: IConnector) => {
        return {
          ...connector,
          icon:
            dataSourceInfo[connector.source as keyof typeof dataSourceInfo]
              ?.icon || '',
        };
      });

      setSourceData(source_data);
    }
  }, [knowledgeDetails, dataSourceInfo]);

  const handleLinkOrEditSubmit = (data: IDataSourceBase[] | undefined) => {
    if (data) {
      const connectors = data.map((connector) => {
        return {
          ...connector,
          auto_parse:
            (connector as IDataSourceBase & { auto_parse?: string })
              .auto_parse === '0'
              ? '0'
              : '1',
          icon:
            dataSourceInfo[connector.source as keyof typeof dataSourceInfo]
              ?.icon || '',
        };
      });
      setSourceData(connectors as IDataSourceNodeProps[]);
      form.setValue('connectors', connectors || []);
    }
  };

  const selectedTag = useWatch({
    name: 'chunk_method',
    control: form.control,
  });

  const unbindFunc = (data: IDataSourceBase) => {
    if (data) {
      const connectors = sourceData?.filter((connector) => {
        return connector.id !== data.id;
      });
      setSourceData(connectors as IDataSourceNodeProps[]);
      form.setValue('connectors', connectors || []);
    }
  };
  const handleAutoParse = ({
    source_id,
    isAutoParse,
  }: {
    source_id: string;
    isAutoParse: boolean;
  }) => {
    if (source_id) {
      const connectors = sourceData?.map((connector) => {
        if (connector.id === source_id) {
          return {
            ...connector,
            auto_parse: isAutoParse ? '1' : '0',
          };
        }
        return connector;
      });
      setSourceData(connectors as IDataSourceNodeProps[]);
      form.setValue('connectors', connectors || []);
    }
  };

  return (
    <div className="pr-5 pb-5">
      <Card className="p-0 h-full flex flex-col bg-transparent shadow-none">
        <CardHeader className="p-5 border-b-0.5 border-border-button">
          <header>
            <CardTitle as="h1">{t('knowledgeDetails.configuration')}</CardTitle>

            <CardDescription>
              {t('knowledgeConfiguration.titleDescription')}
            </CardDescription>
          </header>
        </CardHeader>

        <CardContent className="p-0 flex-1 h-0 flex divide-x-0.5">
          <DataSetContext.Provider
            value={{
              loading: datasetSettingLoading,
              knowledgeDetails: knowledgeDetails,
            }}
          >
            <Form {...form}>
              <form className="flex flex-col">
                <div className="flex-1 h-0 w-[768px] px-5 pt-5 overflow-y-auto scrollbar-auto">
                  <MainContainer className="text-text-secondary">
                    <div className="text-base font-medium text-text-primary">
                      {t('knowledgeConfiguration.baseInfo')}
                    </div>
                    <GeneralForm></GeneralForm>

                    <Divider />
                    <div className="text-base font-medium text-text-primary">
                      {t('knowledgeConfiguration.dataPipeline')}
                    </div>
                    <ChunkMethodItem line={1} name="chunk_method" />
                    <ChunkMethodForm />
                    <Divider />
                    <LinkDataSource
                      data={sourceData}
                      handleLinkOrEditSubmit={handleLinkOrEditSubmit}
                      unbindFunc={unbindFunc}
                      handleAutoParse={handleAutoParse}
                    />
                    <Divider />
                    <div className="text-base font-medium text-text-primary">
                      {t('knowledgeConfiguration.globalIndex')}
                    </div>
                    <GraphRagItems
                      className="border-none p-0"
                      effectiveLimits={
                        knowledgeDetails?.graphrag_effective_limits
                      }
                    ></GraphRagItems>
                    <Divider />
                    <RaptorFormFields
                      data={{
                        finish_at: knowledgeDetails.raptor_task_finish_at,
                        task_id: knowledgeDetails.raptor_task_id,
                      }}
                    />
                  </MainContainer>
                </div>

                <div className="p-5 text-right items-center flex justify-end gap-3 w-[768px]">
                  <Button
                    type="reset"
                    variant="transparent"
                    onClick={() => {
                      form.reset();
                    }}
                  >
                    {t('knowledgeConfiguration.cancel')}
                  </Button>

                  <SavingButton
                    documentCount={knowledgeDetails?.document_count}
                  />
                </div>
              </form>
            </Form>
          </DataSetContext.Provider>

          <div className="flex-1 p-5 overflow-auto">
            <ChunkMethodLearnMore
              parserId={selectedTag ?? DocumentParserType.Naive}
            />
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
