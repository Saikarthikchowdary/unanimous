import { createContext, useContext } from 'react';

export type ToastTone = 'success' | 'warn' | 'error' | 'info';

export interface ToastInput {
  tone: ToastTone;
  text: string;
  action?: { label: string; onClick: () => void };
}

export const ToastContext = createContext<(toast: ToastInput) => void>(() => undefined);

/** Show a toast: bottom right, gone after 5 s. */
export function useToast() {
  return useContext(ToastContext);
}
