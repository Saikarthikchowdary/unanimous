import type { LlmModel } from '../../api/types';
import { Button } from '../../components/Button';
import { Dialog } from '../../components/Dialog';
import { Icon } from '../../components/Icon';
import { formatUsdExact } from '../../lib/money';
import styles from './Models.module.scss';
import { targetWords, type Pending, type SwitchTarget } from './switchTypes';

export function SwitchDialog({
  pending,
  target,
  current,
  model,
  busy,
  problem,
  onClose,
  onRetry,
  onConfirm,
}: {
  pending: Pending;
  target: SwitchTarget;
  current: string;
  model: LlmModel | undefined;
  busy: boolean;
  problem: string | null;
  onClose: () => void;
  onRetry: () => void;
  onConfirm: () => void;
}) {
  const { check } = pending;
  const blocked = !check.ok;
  return (
    <Dialog
      open
      title={
        blocked
          ? `Cannot make ${pending.model} ${targetWords(target)}`
          : `Make ${pending.model} ${targetWords(target)}?`
      }
      onClose={onClose}
      actions={
        blocked ? (
          <>
            <Button onClick={onClose}>Close</Button>
            <Button icon="refresh-cw" loading={busy} onClick={onRetry}>
              Try again
            </Button>
          </>
        ) : (
          <>
            <Button onClick={onClose}>Cancel</Button>
            <Button variant="primary" loading={busy} onClick={onConfirm}>
              Yes, use {pending.model}
            </Button>
          </>
        )
      }
    >
      <div className={styles.dialogBody}>
        {blocked ? (
          <p>
            The backend checked it just now and it cannot be used. {targetWords(target)[0]!.toUpperCase()}
            {targetWords(target).slice(1)} stays <strong>{current}</strong>.
          </p>
        ) : (
          <p>It can be used, but please confirm:</p>
        )}
        <div className={styles.checked} aria-label="What was checked">
          <p className={styles.checkedH}>What was checked</p>
          <ul>
            <li>
              <Icon name={model ? 'check' : 'x'} size={14} />{' '}
              {model ? 'Model is in the list' : 'Model is not in the list'}
            </li>
            {check.errors.map((e, i) => (
              <li key={`e${i}`} className={styles.bad}>
                <Icon name="x" size={14} /> {e.message}
              </li>
            ))}
            {check.warnings.map((w, i) => (
              <li key={`w${i}`} className={styles.warnText}>
                <Icon name="triangle-alert" size={14} /> {w.message}
              </li>
            ))}
            {model ? (
              <li>
                <Icon name="check" size={14} /> Price known: {formatUsdExact(model.input_price)} in /{' '}
                {formatUsdExact(model.output_price)} out per million tokens
              </li>
            ) : null}
          </ul>
        </div>
        {problem ? (
          <p className={styles.bad} role="alert">
            {problem}
          </p>
        ) : null}
      </div>
    </Dialog>
  );
}
