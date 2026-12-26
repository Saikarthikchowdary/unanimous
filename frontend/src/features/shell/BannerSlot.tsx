import { useState } from 'react';
import { useNavigate } from 'react-router';
import { useAppSelector } from '../../app/hooks';
import type { BackendStatus } from '../../api/types';
import { displayAddress } from '../../api/address';
import { Banner } from '../../components/Banner';
import { Button } from '../../components/Button';
import { Dialog } from '../../components/Dialog';
import { FAST_POLL_MS } from './useConnectionMonitor';

/**
 * One banner at a time, the most serious first: not reachable > token rejected > slow > LLM key missing.
 * Each looks different, so "backend off", "wrong token" and "slow" are never confused.
 */
export function BannerSlot({ status, onRetry }: { status: BackendStatus | undefined; onRetry: () => void }) {
  const { health, origin } = useAppSelector((state) => state.connection);
  const navigate = useNavigate();
  const [howTo, setHowTo] = useState(false);
  const address = origin ? displayAddress(origin) : 'the backend';

  if (health === 'unreachable' || health === 'reconnecting') {
    return (
      <Banner
        tone="error"
        role="alert"
        icon="wifi-off"
        title={health === 'reconnecting' ? 'Lost the backend. Reconnecting…' : 'Backend not reachable.'}
        action={
          <Button size="small" icon="refresh-cw" onClick={onRetry}>
            Retry now
          </Button>
        }
      >
        Nothing answered at {address}. Retrying every {FAST_POLL_MS / 1000} s. Your unsaved work stays on this
        screen.
      </Banner>
    );
  }
  if (health === 'unauthorized') {
    return (
      <Banner
        tone="warn"
        role="alert"
        icon="key-round"
        title="Token rejected."
        action={
          <Button size="small" onClick={() => void navigate('/connect')}>
            Update token
          </Button>
        }
      >
        The backend is running but refused the token. It may have been changed.
      </Banner>
    );
  }
  if (health === 'slow') {
    return (
      <Banner
        tone="warn"
        icon="clock"
        title="The backend is slow to answer."
        action={
          <Button size="small" icon="refresh-cw" onClick={onRetry}>
            Retry now
          </Button>
        }
      >
        It is running but did not reply in time. Nothing was lost; Lumi keeps trying.
      </Banner>
    );
  }
  if (status && !status.llm.key_present) {
    return (
      <>
        <Banner
          tone="info"
          icon="key-round"
          title="No LLM API key."
          action={
            <Button size="small" onClick={() => setHowTo(true)}>
              How to fix
            </Button>
          }
        >
          Chat and other AI features will not work until the backend has a key. Everything else works.
        </Banner>
        <Dialog
          open={howTo}
          title="Add your LLM API key"
          onClose={() => setHowTo(false)}
          actions={
            <Button variant="primary" onClick={() => setHowTo(false)}>
              Done
            </Button>
          }
        >
          <ol>
            <li>
              Open the <code>.env</code> file next to the backend (copy <code>.env.example</code> if there is
              none).
            </li>
            <li>
              Add the line <code>{status.llm.key_env}=your-key</code>.
            </li>
            <li>Restart the backend. Keys are only read from the environment and are never shown here.</li>
          </ol>
        </Dialog>
      </>
    );
  }
  return null;
}
