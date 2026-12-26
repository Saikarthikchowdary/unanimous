import styles from './Logo.module.scss';

/** Lumi's mark: a sparkle on teal. Drawn inline (the asset pack's logo files were not available here). */
export function LogoMark({ size = 28 }: { size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 32 32"
      aria-hidden="true"
      focusable="false"
      className={styles.mark}
    >
      <rect width="32" height="32" rx="8" className={styles.tile} />
      <path
        className={styles.spark}
        d="M15.6 7.5l1.6 5.3a2 2 0 0 0 1.3 1.3l5.3 1.6-5.3 1.6a2 2 0 0 0-1.3 1.3l-1.6 5.3-1.6-5.3a2 2 0 0 0-1.3-1.3L7.4 15.7l5.3-1.6a2 2 0 0 0 1.3-1.3z"
      />
    </svg>
  );
}

export function Logo() {
  return (
    <span className={styles.logo}>
      <LogoMark />
      <span className={styles.word}>Lumi</span>
    </span>
  );
}
