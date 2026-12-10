// The lab keeps the DingTalk AI Table data source that upstream v1.1.0 moved to
// the enterprise edition (PLAN D7, unit U7).
(globalThis as any).CSS = {
  ...(globalThis as any).CSS,
  supports: () => false,
};

const SOURCE = 'dingtalk_ai_table';
const t = (key: string) => key;

describe('DingTalk AI Table data source', () => {
  it('is available and listed under business applications', () => {
    const {
      getAvailableDataSourceKeys,
      getCategorizedDataSourceKeys,
    } = require('./backend-adapter');
    const { DataSourceCategory } = require('./constant');

    expect(getAvailableDataSourceKeys()).toContain(SOURCE);
    const business = getCategorizedDataSourceKeys().find(
      (group: { category: string }) =>
        group.category === DataSourceCategory.BusinessApplications,
    );
    expect(business?.sources).toContain(SOURCE);
  });

  it('has its card, form fields, default values and deleted-file sync', () => {
    const {
      DataSourceFeatureVisibilityMap,
      DataSourceFormDefaultValues,
      generateDataSourceInfo,
      getCommonExtraFields,
      getDataSourceFieldsWithExtras,
    } = require('./constant');
    const { FormFieldType } = require('@/components/dynamic-form');

    expect(generateDataSourceInfo(t)[SOURCE]).toMatchObject({
      name: 'Dingtalk AI Table',
      description: 'setting.dingtalkAITableDescription',
    });

    const commonNames = new Set(
      getCommonExtraFields(t, SOURCE).map(
        (field: { name: string }) => field.name,
      ),
    );
    const ownFields = getDataSourceFieldsWithExtras(t, SOURCE)
      .filter((field: { name: string }) => !commonNames.has(field.name))
      .map(({ name, type, required }: any) => ({ name, type, required }));
    expect(ownFields).toEqual([
      {
        name: 'config.credentials.access_token',
        type: FormFieldType.Password,
        required: true,
      },
      { name: 'config.table_id', type: FormFieldType.Text, required: true },
      {
        name: 'config.operator_id',
        type: FormFieldType.Text,
        required: true,
      },
    ]);

    expect(DataSourceFeatureVisibilityMap[SOURCE]?.syncDeletedFiles).toBe(true);
    expect(DataSourceFormDefaultValues[SOURCE]).toMatchObject({
      source: SOURCE,
      config: {
        table_id: '',
        operator_id: '',
        credentials: { access_token: '' },
      },
    });
  });
});
