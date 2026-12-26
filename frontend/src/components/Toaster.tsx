import { useCallback, useMemo, useRef, useState, type ReactNode } from 'react';
import { Icon, type IconName } from './Icon';
import { ToastContext, type ToastInput, type ToastTone } from './toast';
import styles from './Toaster.module.scss';

interface Toast extends ToastInput {
  id: number;
}

const ICON: Record<ToastTone, IconName> = {
  success: 'circle-check',
  warn: 'triangle-alert',
  error: 'circle-x',
  info: 'info',
};

/** Toasts: bottom right, 5 s, never covering the chat composer. Built by hand (no library). */
export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const next = useRef(1);

  const dismiss = useCallback((id: number) => setToasts((all) => all.filter((t) => t.id !== id)), []);
  const show = useCallback(
    (toast: ToastInput) => {
      const id = next.current++;
      setToasts((all) => [...all.slice(-3), { ...toast, id }]);
      window.setTimeout(() => dismiss(id), 5000);
    },
    [dismiss],
  );
  const value = useMemo(() => show, [show]);

  return (
    <ToastContext.Provider value={value}>
      {children}
      <div className={styles.region} role="status" aria-live="polite">
        {toasts.map((toast) => (
          <div key={toast.id} className={`${styles.toast} ${styles[toast.tone]}`}>
            <Icon name={ICON[toast.tone]} />
            <span className={styles.text}>{toast.text}</span>
            {toast.action ? (
              <button type="button" className={styles.action} onClick={toast.action.onClick}>
                {toast.action.label}
              </button>
            ) : null}
            <button
              type="button"
              className={styles.close}
              aria-label="Dismiss"
              onClick={() => dismiss(toast.id)}
            >
              <Icon name="x" size={14} />
            </button>
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  );
}
