import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { ReparseDialog } from '../reparse-dialog';

jest.mock('react-i18next', () => ({
  ...jest.requireActual('react-i18next'),
  useTranslation: () => ({ t: (key: string) => key }),
}));

// jsdom lacks the layout observer the checkbox primitive uses.
class NoopResizeObserver {
  observe() {}
  unobserve() {}
  disconnect() {}
}
globalThis.ResizeObserver ??= NoopResizeObserver as never;

/*
 * The reparse dialog's per-document vision toggle: it starts from the
 * document's stored flag (checked when there is none) and is sent when the
 * document has a flag or the box is unchecked.
 */

async function confirm(storedFlag: boolean | undefined, toggle: boolean) {
  const onClick = jest.fn();
  render(
    <ReparseDialog
      enable_vision_rag={storedFlag}
      handleOperationIconClick={onClick}
      visible
      hideModal={jest.fn()}
    />,
  );
  const checkbox = await screen.findByTestId('reparse-vision-rag-checkbox');
  if (toggle) {
    fireEvent.click(checkbox);
  }
  fireEvent.click(screen.getByRole('button', { name: 'common.confirm' }));
  await waitFor(() => expect(onClick).toHaveBeenCalledTimes(1));
  return onClick.mock.calls[0][0];
}

describe('ReparseDialog vision toggle', () => {
  it('P1: stored vision on, unchecked, sends false', async () => {
    const option = await confirm(true, true);
    expect(option).toEqual({
      delete: true,
      apply_kb: false,
      enable_vision_rag: false,
    });
  });

  it('P2: stored vision off, checked, sends true', async () => {
    const option = await confirm(false, true);
    expect(option).toEqual({
      delete: true,
      apply_kb: false,
      enable_vision_rag: true,
    });
  });

  it('P3: no stored flag, left checked, sends no key', async () => {
    const option = await confirm(undefined, false);
    expect(option).toEqual({ delete: true, apply_kb: false });
    expect(option).not.toHaveProperty('enable_vision_rag');
  });

  it('no stored flag, unchecked, sends false', async () => {
    const option = await confirm(undefined, true);
    expect(option.enable_vision_rag).toBe(false);
  });
});
