/**
 * Spot illustrations (names follow the asset pack: ill-offline, ill-error, ill-empty-inbox ...).
 * Drawn inline with theme colours because the pack's files were not available on this machine.
 */
import styles from './Illustration.module.scss';

export type IllustrationName = 'offline' | 'error' | 'empty-inbox' | 'empty-list' | 'not-found' | 'success';

export function Illustration({ name, size = 112 }: { name: IllustrationName; size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 120 120"
      aria-hidden="true"
      focusable="false"
      className={styles.ill}
    >
      <circle cx="60" cy="60" r="48" className={styles.halo} />
      <circle cx="98" cy="30" r="4" className={styles.spot} />
      <circle cx="22" cy="88" r="3" className={styles.spot} />
      {name === 'offline' && (
        <g className={styles.line}>
          <path d="M34 54a38 38 0 0 1 52 0" />
          <path d="M42 64a26 26 0 0 1 36 0" />
          <path d="M50 74a14 14 0 0 1 20 0" />
          <circle cx="60" cy="84" r="2.5" className={styles.fill} />
          <path d="M32 36l56 56" className={styles.alert} />
        </g>
      )}
      {name === 'error' && (
        <g className={styles.line}>
          <rect x="32" y="38" width="56" height="16" rx="4" className={styles.card} />
          <rect x="32" y="60" width="56" height="16" rx="4" className={styles.card} />
          <path d="M72 70l10-17 10 17z" className={styles.alertFill} />
          <path d="M82 59v5" className={styles.white} />
        </g>
      )}
      {name === 'empty-inbox' && (
        <g className={styles.line}>
          <path d="M34 66l8-22h36l8 22v16a4 4 0 0 1-4 4H38a4 4 0 0 1-4-4z" className={styles.card} />
          <path d="M34 66h16l4 6h12l4-6h16" />
          <circle cx="60" cy="36" r="9" className={styles.okFill} />
          <path d="M56 36l3 3 5-6" className={styles.white} />
        </g>
      )}
      {name === 'empty-list' && (
        <g className={styles.line}>
          <rect x="38" y="32" width="44" height="56" rx="6" className={styles.card} />
          <circle cx="48" cy="48" r="3" className={styles.okFill} />
          <path d="M56 48h18" />
          <circle cx="48" cy="60" r="3" className={styles.okFill} />
          <path d="M56 60h18" />
          <circle cx="48" cy="72" r="3" />
          <path d="M56 72h12" />
        </g>
      )}
      {name === 'not-found' && (
        <g className={styles.line}>
          <circle cx="56" cy="56" r="16" className={styles.card} />
          <path d="M68 68l14 14" />
          <path d="M51 51l10 10M61 51l-10 10" className={styles.alert} />
        </g>
      )}
      {name === 'success' && (
        <g className={styles.line}>
          <circle cx="60" cy="60" r="20" className={styles.okFill} />
          <path d="M51 60l6 6 12-13" className={styles.white} />
        </g>
      )}
    </svg>
  );
}
