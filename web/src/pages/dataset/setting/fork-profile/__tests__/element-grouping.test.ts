import {
  ELEMENT_GROUPING_OFF_PATCH,
  ELEMENT_GROUPING_ON_PATCH,
  isElementGroupingActive,
} from '../configuration/element-grouping';

describe('element grouping mode (dataset settings)', () => {
  it('is active only when chunk_token_num===0 AND children_delimiter is empty', () => {
    expect(isElementGroupingActive(0, '')).toBe(true);
    expect(isElementGroupingActive(0, undefined)).toBe(true);
    expect(isElementGroupingActive(0, null)).toBe(true);
    expect(isElementGroupingActive('0', '')).toBe(true); // string coercion from the form
    // parent-child (non-empty children_delimiter) turns grouping OFF — mutually exclusive
    expect(isElementGroupingActive(0, '\n')).toBe(false);
    // a normal size is not grouping
    expect(isElementGroupingActive(512, '')).toBe(false);
    expect(isElementGroupingActive(128, '')).toBe(false);
  });

  it('ON patch = atomic grouping mode with enrichment forced on and parent-child off', () => {
    expect(ELEMENT_GROUPING_ON_PATCH).toEqual({
      chunk_token_num: 0,
      children_delimiter: '',
      enable_children: false,
      artifact_enrichment_enabled: true,
    });
    // the patch itself round-trips to "grouping active"
    expect(
      isElementGroupingActive(
        ELEMENT_GROUPING_ON_PATCH.chunk_token_num,
        ELEMENT_GROUPING_ON_PATCH.children_delimiter,
      ),
    ).toBe(true);
  });

  it('OFF patch restores the fresh-naive defaults (512 / "\\n") and is not grouping', () => {
    expect(ELEMENT_GROUPING_OFF_PATCH).toEqual({
      chunk_token_num: 512,
      delimiter: '\n',
      children_delimiter: '\n',
      enable_children: false,
      artifact_enrichment_enabled: false,
    });
    expect(
      isElementGroupingActive(
        ELEMENT_GROUPING_OFF_PATCH.chunk_token_num,
        ELEMENT_GROUPING_OFF_PATCH.children_delimiter,
      ),
    ).toBe(false);
  });
});
