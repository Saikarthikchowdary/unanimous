import { useEffect, useRef, useState } from 'react';
import { useAppSelector } from '../../app/hooks';
import { displayAddress } from '../../api/address';
import { Icon } from '../../components/Icon';
import { Button } from '../../components/Button';
import type { Health } from '../connection/connectionSlice';
import { timeAgo } from '../../lib/time';
import styles from './StatusPill.module.scss';

const LOOK: Record<Health, { label: string; tone: 'success' | 'warn' | 'error' | 'neutral' }> = {
  unknown: { label: 'Checking…', tone: 'neutral' },
  connected: { label: 'Connected', tone: 'success' },
  slow: { label: 'Slow to answer', tone: 'warn' },
  reconnecting: { label: 'Reconnecting', tone: 'warn' },
  unauthorized: { label: 'Token rejected', tone: 'warn' },
  unreachable: { label: 'Not reachable', tone: 'error' },
};

/** The backend's state, always visible in the top bar. Click for details and a Retry button. */
export function StatusPill({ onRetry, version }: { onRetry: () => void; version?: string }) {
  const { health, origin, lastOkAt, lastProblem } = useAppSelector((state) => state.connection);
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const look = LOOK[health];

  useEffect(() => {
    if (!open) return;
    const close = (event: MouseEvent | KeyboardEvent) => {
      if (
        event instanceof KeyboardEvent ? event.key === 'Escape' : !box.current?.contains(event.target as Node)
      ) {
        setOpen(false);
      }
    };
    document.addEventListener('mousedown', close);
    document.addEventListener('keydown', close);
    return () => {
      document.removeEventListener('mousedown', close);
      document.removeEventListener('keydown', close);
    };
  }, [open]);

  return (
    <div className={styles.wrap} ref={box}>
      <button
        type="button"
        className={`${styles.pill} ${styles[look.tone]}`}
        aria-expanded={open}
        aria-haspopup="dialog"
        onClick={() => setOpen((v) => !v)}
      >
        <span className={styles.dot} aria-hidden="true" />
        <span>{look.label}</span>
        <Icon name="chevron-down" size={14} />
      </button>
      {open ? (
        <div className={styles.popover} role="dialog" aria-label="Backend connection">
          <dl className={styles.facts}>
            <dt>Backend</dt>
            <dd>{origin ? displayAddress(origin) : '—'}</dd>
            {version ? (
              <>
                <dt>Version</dt>
                <dd>{version}</dd>
              </>
            ) : null}
            <dt>Last answer</dt>
            <dd>{lastOkAt ? timeAgo(lastOkAt) : 'none yet'}</dd>
          </dl>
          {lastProblem && health !== 'connected' ? (
            <p className={styles.problem}>{lastProblem.message}</p>
          ) : null}
          <Button size="small" icon="refresh-cw" onClick={onRetry}>
            Retry now
          </Button>
        </div>
      ) : null}
    </div>
  );
}
