/**
 * Two documents that disagree, side by side. Lumi never picks one by itself: it says which is newer
 * and the user decides (or ignores it). A decided contradiction stays visible with the decision.
 */
import type { ReactNode } from 'react';
import type { ConflictSide, ConflictStatus } from '../../api/types';
import { Badge } from '../../components/Badge';
import { markPassage } from '../../lib/marking';
import { Marked } from './Marked';
import { displayPath, fileName } from './reach';
import { differing, newerSide } from './logic';
import styles from './Knowledge.module.scss';

export interface ConflictView {
  id: number;
  a: ConflictSide;
  b: ConflictSide;
  statement_a: string;
  statement_b: string;
  status?: ConflictStatus;
  subject?: string;
  found_at?: string;
}

function Side({
  side,
  statement,
  other,
  label,
  newer,
  right,
}: {
  side: ConflictSide;
  statement: string;
  other: string;
  label: string;
  newer: boolean;
  right: boolean;
}) {
  const pieces = markPassage(statement, differing(statement, other).join(' '));
  return (
    <div
      className={`${styles.side} ${right ? styles.sideRight : ''}`}
      aria-label={`${label}: ${fileName(side.path)}`}
    >
      <div className={styles.sideTop}>
        <span>
          {label} · {fileName(side.path)}
        </span>
        <span className={styles.muted}>{side.version_label || side.modified || ''}</span>
      </div>
      <span className={styles.where}>
        {displayPath(side.workspace, side.path)}
        {side.location ? ` · ${side.location}` : ''}
        {side.modified ? ` · changed ${side.modified}` : ''}
      </span>
      <p>
        “<Marked pieces={pieces} onlyStrong />”
      </p>
      <div className={styles.actions}>
        {newer ? <Badge tone="info">Newer</Badge> : null}
        {right ? <Badge tone="success">You marked this as correct</Badge> : null}
      </div>
    </div>
  );
}

export function ConflictCard({ conflict, actions }: { conflict: ConflictView; actions?: ReactNode }) {
  const newer = newerSide(conflict.a, conflict.b);
  const status = conflict.status ?? 'open';
  const title = conflict.subject
    ? `Contradiction about: ${conflict.subject}`
    : `${fileName(conflict.a.path)} and ${fileName(conflict.b.path)} disagree`;
  return (
    <section className={styles.card} aria-label={`Contradiction ${conflict.id}`}>
      <div className={styles.cardTop}>
        <span className={styles.actions}>
          <Badge tone={status === 'open' ? 'warn' : 'neutral'}>
            {status === 'open' ? 'Contradiction' : status === 'dismissed' ? 'Ignored' : 'Decided'}
          </Badge>
          <span className={styles.cardH}>{title}</span>
        </span>
        {conflict.found_at ? (
          <span className={styles.muted}>found {conflict.found_at.slice(0, 10)}</span>
        ) : null}
      </div>
      <div className={styles.versus}>
        <Side
          side={conflict.a}
          statement={conflict.statement_a}
          other={conflict.statement_b}
          label="A"
          newer={newer === 'a'}
          right={status === 'a_correct'}
        />
        <Side
          side={conflict.b}
          statement={conflict.statement_b}
          other={conflict.statement_a}
          label="B"
          newer={newer === 'b'}
          right={status === 'b_correct'}
        />
      </div>
      <p className={styles.muted}>
        Lumi does not pick one. It shows both
        {newer ? ` and tells you which is newer (${newer.toUpperCase()})` : ' (their dates are the same)'}.
        You decide.
      </p>
      {actions}
    </section>
  );
}
