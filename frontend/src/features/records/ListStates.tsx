import type { ReactNode } from 'react';
import type { ApiProblem } from '../../api/problems';
import { Button } from '../../components/Button';
import { StatePanel } from '../../components/Panel';
import { Banner } from '../../components/Banner';

/** The list states every list screen shares (design: "List states"). */
export function ListError({
  problem,
  what,
  onRetry,
}: {
  problem: ApiProblem | undefined;
  what: string;
  onRetry: () => void;
}) {
  const offline = problem?.kind === 'unreachable' || problem?.kind === 'timeout';
  return (
    <StatePanel
      role="alert"
      illustration={offline ? 'offline' : 'error'}
      title={offline ? 'Backend not reachable' : `Could not load ${what}`}
      action={
        <Button variant="primary" icon="refresh-cw" onClick={onRetry}>
          {offline ? 'Retry now' : 'Try again'}
        </Button>
      }
    >
      {offline
        ? 'Nothing is shown because nothing was loaded yet.'
        : `The backend said: ${problem?.detail ?? problem?.message ?? 'unknown error'}. Nothing was changed.`}
    </StatePanel>
  );
}

/** Data is on screen but the last refresh failed: say how old it is and that saving will not work. */
export function StaleBanner({ since, onRetry }: { since: number | null; onRetry: () => void }) {
  const time = since
    ? new Intl.DateTimeFormat(undefined, { hour: '2-digit', minute: '2-digit' }).format(since)
    : 'earlier';
  return (
    <Banner
      tone="warn"
      icon="wifi-off"
      title="Backend not reachable."
      action={
        <Button size="small" icon="refresh-cw" onClick={onRetry}>
          Retry now
        </Button>
      }
    >
      Showing the last list from {time}. Changes cannot be saved until it is back.
    </Banner>
  );
}

export function NoResults({ query, onClear }: { query: string; onClear: () => void }) {
  return (
    <StatePanel
      illustration="not-found"
      title={query ? `No matches for "${query}"` : 'Nothing matches these filters'}
      action={<Button onClick={onClear}>Clear filters</Button>}
    >
      Try fewer words or remove a filter.
    </StatePanel>
  );
}

export function Empty({
  title,
  children,
  action,
}: {
  title: string;
  children?: ReactNode;
  action?: ReactNode;
}) {
  return (
    <StatePanel illustration="empty-list" title={title} action={action}>
      {children}
    </StatePanel>
  );
}
