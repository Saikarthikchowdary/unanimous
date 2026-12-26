import { useMemo } from 'react';
import { Button } from '../../components/Button';
import { Dialog } from '../../components/Dialog';
import { Icon } from '../../components/Icon';
import { display, planConflict, type ConflictInfo, type FieldSpec } from './conflictPlan';
import styles from './ConflictDialog.module.scss';

export type { ConflictInfo, FieldSpec };
type Values = Record<string, unknown>;

interface ConflictDialogProps {
  open: boolean;
  what: string; // "note" | "task"
  fields: FieldSpec[];
  info: ConflictInfo | null;
  onKeepMine: () => void;
  onTakeTheirs: () => void;
  onCombine: (values: Values, linesToCheck: number) => void;
  onClose: () => void;
  busy?: boolean;
}

/** "This note changed somewhere else": both versions side by side, and three clear choices. */
export function ConflictDialog({
  open,
  what,
  fields,
  info,
  onKeepMine,
  onTakeTheirs,
  onCombine,
  onClose,
  busy,
}: ConflictDialogProps) {
  const plan = useMemo(() => (info ? planConflict(fields, info) : null), [fields, info]);
  if (!info || !plan) return null;
  const shown = plan.clashing.length ? plan.clashing : fields.filter((f) => f.name in info.mine);
  const savedAt = info.theirs.updated_at
    ? new Intl.DateTimeFormat(undefined, { hour: '2-digit', minute: '2-digit' }).format(
        new Date(info.theirs.updated_at),
      )
    : null;
  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={`This ${what} changed somewhere else`}
      actions={
        <>
          <Button onClick={onKeepMine} disabled={busy}>
            Keep mine
          </Button>
          <Button onClick={onTakeTheirs} disabled={busy}>
            Take theirs
          </Button>
          <Button
            variant="primary"
            icon="copy"
            disabled={busy || !info.base}
            onClick={() => onCombine(plan.combined, plan.linesToCheck)}
          >
            Combine
          </Button>
        </>
      }
    >
      <p className={styles.lead}>
        <Icon name="refresh-cw" /> You edited version {info.startedFrom}. While you were editing, version{' '}
        {info.theirs.version} was saved. Nothing has been overwritten. Choose what to keep.
      </p>
      <div className={styles.sides}>
        <section className={`${styles.side} ${styles.mine}`} aria-label="Yours">
          <h3>
            Yours <span>(version {info.startedFrom}, not saved)</span>
          </h3>
          {shown.map((f) => (
            <div key={f.name} className={styles.value}>
              <b>{f.label}</b>
              <pre>{display(f, info.mine[f.name])}</pre>
            </div>
          ))}
        </section>
        <section className={`${styles.side} ${styles.theirs}`} aria-label="Elsewhere">
          <h3>
            Elsewhere{' '}
            <span>
              (version {info.theirs.version}
              {savedAt ? `, saved ${savedAt}` : ''})
            </span>
          </h3>
          {shown.map((f) => (
            <div key={f.name} className={styles.value}>
              <b>{f.label}</b>
              <pre>{display(f, info.theirs[f.name])}</pre>
            </div>
          ))}
        </section>
      </div>
      <p className={styles.combined}>
        <b>Combined result</b> · {plan.notes.join('; ') || 'your changes on top of theirs'}
        {plan.linesToCheck ? (
          <span className={styles.check}>
            {' '}
            · {plan.linesToCheck} place{plan.linesToCheck > 1 ? 's' : ''} to check
          </span>
        ) : null}
        {!info.base ? <span> · not available: the starting version could not be loaded</span> : null}
      </p>
    </Dialog>
  );
}
