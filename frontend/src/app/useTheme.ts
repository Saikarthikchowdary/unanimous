import { useEffect } from 'react';
import { useAppSelector } from './hooks';

/** Puts `theme-dark` on <html> for Dark, or for System when the computer is in dark mode. */
export function useTheme() {
  const theme = useAppSelector((state) => state.ui.theme);
  useEffect(() => {
    const media = window.matchMedia?.('(prefers-color-scheme: dark)');
    const apply = () => {
      const dark = theme === 'dark' || (theme === 'system' && Boolean(media?.matches));
      document.documentElement.classList.toggle('theme-dark', dark);
    };
    apply();
    media?.addEventListener?.('change', apply);
    return () => media?.removeEventListener?.('change', apply);
  }, [theme]);
}
