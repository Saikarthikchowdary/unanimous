import type { ReactNode } from 'react';
import { Icon, type IconName } from './Icon';
import styles from './Banner.module.scss';

export type Tone = 'error' | 'warn' | 'info' | 'success' | 'neutral' | 'ai';

const ICON_FOR: Record<Tone, IconName> = {
  error: 'wifi-off',
  warn: 'key-round',
  info: 'info',
  success: 'circle-check',
  neutral: 'info',
  ai: 'eye',
};

interface BannerProps {
  tone: Tone;
  icon?: IconName;
  title: string;
  children?: ReactNode;
  action?: ReactNode;
  /** "alert" interrupts a screen reader; use it only for problems that need attention now. */
  role?: 'alert' | 'status';
}

/** One strip under the top bar (or inside a card): the most serious message first. */
export function Banner({ tone, icon, title, children, action, role = 'status' }: BannerProps) {
  return (
    <div className={`${styles.banner} ${styles[tone]}`} role={role}>
      <Icon name={icon ?? ICON_FOR[tone]} className={styles.icon} />
      <div className={styles.text}>
        <strong>{title}</strong> {children}
      </div>
      {action ? <div className={styles.action}>{action}</div> : null}
    </div>
  );
}
