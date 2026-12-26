import { Badge } from '../../components/Badge';
import { timeAgo } from '../../lib/time';
import { MAX_TRIES, type SaveState } from './useSaver';

/** Always shows whether the last change reached the backend (the design's "save status"). */
export function SaveStatus({
  state,
  dirty,
  onRetry,
}: {
  state: SaveState;
  dirty: boolean;
  onRetry: () => void;
}) {
  switch (state.phase) {
    case 'saving':
      return <Badge tone="info">Saving…</Badge>;
    case 'retrying':
      return (
        <span role="status">
          <Badge tone="warn">
            Retrying {state.attempt} of {MAX_TRIES}
          </Badge>{' '}
          <small>same request, no duplicate</small>
        </span>
      );
    case 'failed':
      return (
        <span role="alert">
          <Badge tone="error">Not saved</Badge> <small>kept here.</small>{' '}
          <button type="button" className="link-button" onClick={onRetry}>
            Try again
          </button>
        </span>
      );
    case 'conflict':
      return <Badge tone="warn">Changed elsewhere</Badge>;
    case 'saved':
      return dirty ? (
        <Badge tone="neutral">Unsaved changes</Badge>
      ) : (
        <Badge tone="success">Saved {timeAgo(state.at)}</Badge>
      );
    default:
      return dirty ? <Badge tone="neutral">Unsaved changes</Badge> : null;
  }
}
