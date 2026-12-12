import { GenerateStatus } from '@/constants/knowledge';
import { act, renderHook } from '@testing-library/react';
import { useRunEndEffect } from '../use-run-end-effect';

// The hook is debounced by 2000 ms; every assertion advances past it so a
// "does not fire" row cannot pass only because the debounce is still pending.
function settle() {
  act(() => {
    jest.advanceTimersByTime(2500);
  });
}

function mount(initial: GenerateStatus) {
  const onRunEnd = jest.fn();
  const hook = renderHook(
    ({ status }: { status: GenerateStatus }) =>
      useRunEndEffect(status, onRunEnd),
    { initialProps: { status: initial } },
  );
  settle();
  expect(onRunEnd).toHaveBeenCalledTimes(0);
  const step = (status: GenerateStatus) => {
    hook.rerender({ status });
    settle();
  };
  return { onRunEnd, step };
}

describe('useRunEndEffect', () => {
  beforeEach(() => {
    jest.useFakeTimers();
  });

  afterEach(() => {
    jest.useRealTimers();
  });

  it('F1 Failed to Start fires the run end', () => {
    const { onRunEnd, step } = mount(GenerateStatus.Failed);
    step(GenerateStatus.Start);
    expect(onRunEnd).toHaveBeenCalledTimes(1);
  });

  it('F1 Failed to Completed fires the run end', () => {
    const { onRunEnd, step } = mount(GenerateStatus.Failed);
    step(GenerateStatus.Completed);
    expect(onRunEnd).toHaveBeenCalledTimes(1);
  });

  it('F1 Failed to Failed does not fire', () => {
    const { onRunEnd, step } = mount(GenerateStatus.Failed);
    step(GenerateStatus.Failed);
    expect(onRunEnd).toHaveBeenCalledTimes(0);
  });

  it('F1 Failed to Running does not fire', () => {
    const { onRunEnd, step } = mount(GenerateStatus.Failed);
    step(GenerateStatus.Running);
    expect(onRunEnd).toHaveBeenCalledTimes(0);
  });

  it('F1 Running to Completed fires the run end', () => {
    const { onRunEnd, step } = mount(GenerateStatus.Running);
    step(GenerateStatus.Completed);
    expect(onRunEnd).toHaveBeenCalledTimes(1);
  });

  it('F1 Running to Failed fires the run end', () => {
    const { onRunEnd, step } = mount(GenerateStatus.Running);
    step(GenerateStatus.Failed);
    expect(onRunEnd).toHaveBeenCalledTimes(1);
  });
});
