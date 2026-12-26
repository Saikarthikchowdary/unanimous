import { useEffect, useState } from 'react';

/** The current time, refreshed every `ms` (so "overdue" and the calendar's now-line stay right). */
export function useNow(ms = 60_000): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), ms);
    return () => clearInterval(timer);
  }, [ms]);
  return now;
}
