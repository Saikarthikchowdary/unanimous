import type { ReactNode } from 'react';
import styles from './Badge.module.scss';
import type { Tone } from './Banner';

/** A small status label: soft background, dark text and a dot (the dot is decoration; the text carries it). */
export function Badge({ tone, children, dot = true }: { tone: Tone; children: ReactNode; dot?: boolean }) {
  return (
    <span className={`${styles.badge} ${styles[tone]}`}>
      {dot ? <span className={styles.dot} aria-hidden="true" /> : null}
      {children}
    </span>
  );
}

/** A neutral outlined chip, e.g. where a setting comes from. */
export function Chip({ children, title }: { children: ReactNode; title?: string }) {
  return (
    <span className={styles.chip} title={title}>
      {children}
    </span>
  );
}
