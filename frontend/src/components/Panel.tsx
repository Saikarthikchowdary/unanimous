import type { ReactNode } from 'react';
import { Illustration, type IllustrationName } from './Illustration';
import styles from './Panel.module.scss';

interface StatePanelProps {
  illustration: IllustrationName;
  title: string;
  children?: ReactNode;
  action?: ReactNode;
  role?: 'alert' | 'status';
}

/** Empty and error panels: what happened, in plain words, and one thing to do. */
export function StatePanel({ illustration, title, children, action, role }: StatePanelProps) {
  return (
    <div className={styles.panel} role={role}>
      <Illustration name={illustration} />
      <h2 className={styles.title}>{title}</h2>
      {children ? <div className={styles.text}>{children}</div> : null}
      {action ? <div className={styles.action}>{action}</div> : null}
    </div>
  );
}

/** Grey bars shaped like the real rows, shown when loading takes longer than 150 ms. */
export function SkeletonRows({ rows = 3, label = 'Loading' }: { rows?: number; label?: string }) {
  return (
    <div className={styles.skeleton} role="status" aria-label={label}>
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className={styles.skeletonRow}>
          <span className={styles.bar} style={{ width: '62%' }} />
          <span className={styles.bar} style={{ width: '38%' }} />
        </div>
      ))}
    </div>
  );
}
