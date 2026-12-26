import { useGetStatusQuery } from '../../api/lumiApi';
import { useAppSelector } from '../../app/hooks';

export const FAST_POLL_MS = 5_000;
export const SLOW_POLL_MS = 30_000;

/**
 * Keeps asking the backend how it is: every 5 s while it is not answering (so the banner clears by itself
 * when it is back), every 30 s otherwise. Stops while the token is rejected: asking again will not help.
 */
export function useConnectionMonitor() {
  const health = useAppSelector((state) => state.connection.health);
  const troubled = health === 'unreachable' || health === 'reconnecting' || health === 'slow';
  return useGetStatusQuery(undefined, {
    pollingInterval: health === 'unauthorized' ? 0 : troubled ? FAST_POLL_MS : SLOW_POLL_MS,
    skipPollingIfUnfocused: !troubled,
  });
}
