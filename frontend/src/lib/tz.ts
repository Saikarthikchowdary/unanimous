/**
 * Dates in the user's time zone (the backend's `timezone` setting), with Intl only: no date library.
 * The backend stores and sends UTC; the screens show and take wall-clock time in that zone.
 */
const partsCache = new Map<string, Intl.DateTimeFormat>();

function parts(timeZone: string): Intl.DateTimeFormat {
  let format = partsCache.get(timeZone);
  if (!format) {
    format = new Intl.DateTimeFormat('en-GB', {
      timeZone,
      hourCycle: 'h23',
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
    });
    partsCache.set(timeZone, format);
  }
  return format;
}

export interface Wall {
  year: number;
  month: number;
  day: number;
  hour: number;
  minute: number;
}

/** The wall-clock time in `timeZone` at a UTC instant. */
export function wallAt(utcMs: number, timeZone: string): Wall {
  const got: Record<string, number> = {};
  for (const part of parts(timeZone).formatToParts(new Date(utcMs))) {
    if (part.type !== 'literal') got[part.type] = Number(part.value);
  }
  return {
    year: got.year ?? 0,
    month: got.month ?? 1,
    day: got.day ?? 1,
    hour: got.hour ?? 0,
    minute: got.minute ?? 0,
  };
}

function offsetMs(utcMs: number, timeZone: string): number {
  const w = wallAt(utcMs, timeZone);
  return Date.UTC(w.year, w.month - 1, w.day, w.hour, w.minute) - Math.floor(utcMs / 60_000) * 60_000;
}

/** A wall-clock time in `timeZone` -> the UTC instant. In a DST gap the later valid time is used. */
export function wallToUtc(wall: Wall, timeZone: string): number {
  const guess = Date.UTC(wall.year, wall.month - 1, wall.day, wall.hour, wall.minute);
  let utc = guess - offsetMs(guess, timeZone);
  utc = guess - offsetMs(utc, timeZone);
  return utc;
}

const pad = (n: number) => String(n).padStart(2, '0');

/** UTC ISO text -> "YYYY-MM-DDTHH:MM" for <input type="datetime-local">, in the zone. */
export function toLocalInput(iso: string | null, timeZone: string): string {
  if (!iso) return '';
  const w = wallAt(Date.parse(iso), timeZone);
  return `${w.year}-${pad(w.month)}-${pad(w.day)}T${pad(w.hour)}:${pad(w.minute)}`;
}

/** "YYYY-MM-DDTHH:MM" in the zone -> UTC ISO text, or null if empty or not a date. */
export function fromLocalInput(value: string, timeZone: string): string | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})$/.exec(value);
  if (!m) return null;
  const [, y, mo, d, h, mi] = m.map(Number) as [number, number, number, number, number, number];
  return new Date(wallToUtc({ year: y, month: mo, day: d, hour: h, minute: mi }, timeZone)).toISOString();
}

/** Midnight at the start of the day that contains `utcMs`, in the zone, as UTC ISO; `addDays` moves it. */
export function startOfDay(utcMs: number, timeZone: string, addDays = 0): string {
  const w = wallAt(utcMs, timeZone);
  const day = new Date(Date.UTC(w.year, w.month - 1, w.day + addDays));
  return new Date(
    wallToUtc(
      { year: day.getUTCFullYear(), month: day.getUTCMonth() + 1, day: day.getUTCDate(), hour: 0, minute: 0 },
      timeZone,
    ),
  ).toISOString();
}

/** "Today", "Tomorrow", "Yesterday", "Fri 6 Mar", or "6 Mar 2025" for another year. */
export function friendlyDay(iso: string, timeZone: string, now = Date.now()): string {
  const target = Date.parse(iso);
  const days = Math.round(
    (Date.parse(startOfDay(target, timeZone)) - Date.parse(startOfDay(now, timeZone))) / 86_400_000,
  );
  if (days === 0) return 'Today';
  if (days === 1) return 'Tomorrow';
  if (days === -1) return 'Yesterday';
  const sameYear = wallAt(target, timeZone).year === wallAt(now, timeZone).year;
  return new Intl.DateTimeFormat('en-GB', {
    timeZone,
    day: 'numeric',
    month: 'short',
    ...(sameYear ? { weekday: 'short' } : { year: 'numeric' }),
  })
    .format(new Date(target))
    .replace(',', '');
}

/** "Tue 3 Mar 2026, 17:00 IST" */
export function fullDateTime(iso: string, timeZone: string): string {
  return new Intl.DateTimeFormat('en-GB', {
    timeZone,
    weekday: 'short',
    day: 'numeric',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    hourCycle: 'h23',
    timeZoneName: 'short',
  })
    .format(new Date(iso))
    .replace(/,/g, '')
    .replace(/(\d{4}) /, '$1, ');
}
