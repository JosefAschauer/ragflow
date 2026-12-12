import { GenerateStatus } from '@/constants/knowledge';
import { useDebounceFn } from 'ahooks';
import { useEffect, useRef } from 'react';

// Fires once when a compilation run leaves the Running state, no matter how it
// ended: finished at 100% (Running -> Completed), paused (the task is unbound,
// so the trace resets and Running -> Start), or failed (Running -> Failed).
// It also fires when a failed dataset leaves Failed for Start or Completed: a
// retry that re-arms and drains between two slow polls never shows Running.
// Failed -> Running does not fire; that run's own end fires later. Views
// refresh their data through this single path so pausing behaves exactly like
// completion. Debounced to fire 2 s after the run settles, so the refetch
// reads final state.
export function useRunEndEffect(
  status: GenerateStatus,
  onRunEnd: () => void = () => {},
) {
  const prevStatusRef = useRef(status);
  const { run: scheduleRunEnd } = useDebounceFn(onRunEnd, { wait: 2000 });

  useEffect(() => {
    const prevStatus = prevStatusRef.current;
    prevStatusRef.current = status;
    const leftRunning =
      prevStatus === GenerateStatus.Running &&
      status !== GenerateStatus.Running;
    const leftFailed =
      prevStatus === GenerateStatus.Failed &&
      status !== GenerateStatus.Running &&
      status !== GenerateStatus.Failed;
    if (leftRunning || leftFailed) {
      scheduleRunEnd();
    }
  }, [status, scheduleRunEnd]);
}
