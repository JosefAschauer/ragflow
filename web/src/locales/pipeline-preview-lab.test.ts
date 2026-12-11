import i18n from './config';

// Pin (e): the lab preview strings reach the merged bundles.
describe('pipeline preview translations (lab)', () => {
  it('en holds the four preview keys', () => {
    for (const key of [
      'flow.tokenizerRequired',
      'flow.exportJson',
      'flow.viewResult',
      'flow.debugRunLimits',
    ]) {
      expect(i18n.exists(key, { lng: 'en' })).toBe(true);
    }
    expect(i18n.t('flow.viewResult', { lng: 'en' })).toBe('View result');
  });

  it('zh holds flow.viewResult', () => {
    expect(i18n.t('flow.viewResult', { lng: 'zh-Hans' })).toBe('查看结果');
  });
});
