import { useState } from 'react';
import { Button } from '../../components/Button';
import { Dialog } from '../../components/Dialog';
import styles from './Calendar.module.scss';

export type Scope = 'this' | 'following' | 'all';

interface Option {
  id: Scope;
  label: string;
  help: string;
  /** why this choice is not offered, if it is not */
  blocked?: string | null;
}

/** Editing a repeating event always asks which events change (design: "Edit repeating event"). */
export function ScopeDialog({
  open,
  summary,
  dayText,
  onlyThisBlocked,
  followingBlocked,
  onApply,
  onClose,
  busy,
}: {
  open: boolean;
  summary: string;
  dayText: string;
  onlyThisBlocked: string | null;
  followingBlocked: string | null;
  onApply: (scope: Scope) => void;
  onClose: () => void;
  busy: boolean;
}) {
  const options: Option[] = [
    {
      id: 'this',
      label: 'Only this event',
      help: `${dayText} becomes an exception`,
      blocked: onlyThisBlocked,
    },
    {
      id: 'following',
      label: 'This and following events',
      help: `Starts a new series from ${dayText}`,
      blocked: followingBlocked,
    },
    {
      id: 'all',
      label: 'All events',
      help: 'Changes the whole series; one-off changes are kept where they still fit',
    },
  ];
  const first = options.find((o) => !o.blocked)?.id ?? 'all';
  const [choice, setChoice] = useState<Scope>(first);
  return (
    <Dialog
      open={open}
      title="Edit repeating event"
      onClose={onClose}
      actions={
        <>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" loading={busy} loadingText="Saving…" onClick={() => onApply(choice)}>
            Apply
          </Button>
        </>
      }
    >
      <p className={styles.muted}>{summary} Which events should change?</p>
      <fieldset className={styles.scopes}>
        <legend className={styles.srOnly}>Which events change</legend>
        {options.map((o) => (
          <label
            key={o.id}
            className={[
              styles.scope,
              choice === o.id ? styles.scopeOn : '',
              o.blocked ? styles.scopeOff : '',
            ].join(' ')}
          >
            <input
              type="radio"
              name="scope"
              value={o.id}
              checked={choice === o.id}
              disabled={Boolean(o.blocked)}
              onChange={() => setChoice(o.id)}
            />
            <span>
              <strong>{o.label}</strong>
              <span className={styles.muted}>{o.blocked ?? o.help}</span>
            </span>
          </label>
        ))}
      </fieldset>
    </Dialog>
  );
}
