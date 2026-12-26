/**
 * The calendar's own small date-time helper (no date library, brief M3). Built on lib/tz.ts (Intl).
 *
 * Two kinds of value:
 *  - a Day: a plain calendar date {year, month, day} with no zone. Grids are made of Days.
 *  - an instant: UTC milliseconds. Events are instants; the backend sends and takes UTC.
 * A Day becomes real times only together with a zone: dayStart(day, zone) .. dayStart(next day, zone).
 * That is how clock-change days come out right: such a day is 23 or 25 hours long, never "24 by rule".
 */
import { wallAt, wallToUtc, type Wall } from './tz';

export interface Day {
  year: number;
  month: number; // 1-12
  day: number;
}

/** 0 = Sunday ... 6 = Saturday, as in Date.getUTCDay. */
export type Weekday = 0 | 1 | 2 | 3 | 4 | 5 | 6;

const pad = (n: number) => String(n).padStart(2, '0');

export function dayKey(d: Day): string {
  return `${d.year}-${pad(d.month)}-${pad(d.day)}`;
}

export function parseDayKey(text: string | null | undefined): Day | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(text ?? '');
  if (!m) return null;
  const d = { year: Number(m[1]), month: Number(m[2]), day: Number(m[3]) };
  const check = new Date(Date.UTC(d.year, d.month - 1, d.day));
  return check.getUTCMonth() === d.month - 1 && check.getUTCDate() === d.day ? d : null;
}

/** Calendar arithmetic on the date alone (no zone, so no clock changes to trip over). */
export function addDays(d: Day, n: number): Day {
  const t = new Date(Date.UTC(d.year, d.month - 1, d.day + n));
  return { year: t.getUTCFullYear(), month: t.getUTCMonth() + 1, day: t.getUTCDate() };
}

export function addMonths(d: Day, n: number): Day {
  const first = new Date(Date.UTC(d.year, d.month - 1 + n, 1));
  const last = new Date(Date.UTC(first.getUTCFullYear(), first.getUTCMonth() + 1, 0)).getUTCDate();
  return { year: first.getUTCFullYear(), month: first.getUTCMonth() + 1, day: Math.min(d.day, last) };
}

export function weekday(d: Day): Weekday {
  return new Date(Date.UTC(d.year, d.month - 1, d.day)).getUTCDay() as Weekday;
}

export function compareDays(a: Day, b: Day): number {
  return a.year - b.year || a.month - b.month || a.day - b.day;
}

export const sameDay = (a: Day, b: Day) => compareDays(a, b) === 0;

/** The first day of the week that holds `d`, for weeks that start on `weekStart`. */
export function startOfWeek(d: Day, weekStart: Weekday): Day {
  return addDays(d, -((weekday(d) - weekStart + 7) % 7));
}

export function weekDays(d: Day, weekStart: Weekday): Day[] {
  const first = startOfWeek(d, weekStart);
  return Array.from({ length: 7 }, (_, i) => addDays(first, i));
}

/** The weeks shown for a month: whole weeks from the one holding the 1st to the one holding the last day. */
export function monthGrid(year: number, month: number, weekStart: Weekday): Day[][] {
  const first: Day = { year, month, day: 1 };
  const last = addDays(addMonths(first, 1), -1);
  const weeks: Day[][] = [];
  for (let start = startOfWeek(first, weekStart); compareDays(start, last) <= 0; start = addDays(start, 7)) {
    weeks.push(Array.from({ length: 7 }, (_, i) => addDays(start, i)));
  }
  return weeks;
}

/** The date in `zone` at an instant. */
export function dayOf(utcMs: number, zone: string): Day {
  const w = wallAt(utcMs, zone);
  return { year: w.year, month: w.month, day: w.day };
}

/** The instant a day begins in a zone (00:00 there; if 00:00 does not exist that day, the first moment that does). */
export function dayStart(d: Day, zone: string): number {
  return wallToUtc({ ...d, hour: 0, minute: 0 }, zone);
}

/** How long a day really is in a zone, in minutes: 1440, or 1380 / 1500 on clock-change days. */
export function dayLengthMinutes(d: Day, zone: string): number {
  return (dayStart(addDays(d, 1), zone) - dayStart(d, zone)) / 60_000;
}

/** Minutes east of UTC in a zone at an instant (India: 330). */
export function offsetMinutes(utcMs: number, zone: string): number {
  const w = wallAt(utcMs, zone);
  return Math.round(
    (Date.UTC(w.year, w.month - 1, w.day, w.hour, w.minute) - Math.floor(utcMs / 60_000) * 60_000) / 60_000,
  );
}

export interface ClockChange {
  /** the instant the clocks change */
  at: number;
  /** wall time just before, e.g. "02:00", and what the clocks show just after, e.g. "03:00" */
  from: string;
  to: string;
  /** +60: clocks go forward (a shorter day); -60: back (a longer day) */
  shift: number;
}

/** The clock change inside a day in a zone, if there is one. */
export function clockChange(d: Day, zone: string): ClockChange | null {
  let lo = dayStart(d, zone);
  let hi = dayStart(addDays(d, 1), zone);
  const before = offsetMinutes(lo, zone);
  const after = offsetMinutes(hi, zone);
  if (before === after) return null;
  while (hi - lo > 60_000) {
    const mid = lo + Math.floor((hi - lo) / 120_000) * 60_000;
    if (offsetMinutes(mid, zone) === before) lo = mid;
    else hi = mid;
  }
  const wallBefore = wallAt(hi - 60_000, zone);
  const wallAfter = wallAt(hi, zone);
  const shown = (w: Wall, plus: number) => {
    const total = (w.hour * 60 + w.minute + plus + 1440) % 1440;
    return `${pad(Math.floor(total / 60))}:${pad(total % 60)}`;
  };
  return { at: hi, from: shown(wallBefore, 1), to: shown(wallAfter, 0), shift: after - before };
}

/** "IST", "CET", "GMT+5:30": the short name of a zone at an instant. */
export function zoneName(utcMs: number, zone: string): string {
  const part = new Intl.DateTimeFormat('en-GB', { timeZone: zone, timeZoneName: 'short' })
    .formatToParts(new Date(utcMs))
    .find((p) => p.type === 'timeZoneName');
  return part?.value ?? zone;
}

/** "15:00" in a zone. */
export function clock(utcMs: number, zone: string): string {
  const w = wallAt(utcMs, zone);
  return `${pad(w.hour)}:${pad(w.minute)}`;
}

/** "Wed 4 Mar" (with the year if it is not `thisYear`). */
export function dayLabel(d: Day, thisYear?: number): string {
  const text = new Intl.DateTimeFormat('en-GB', {
    timeZone: 'UTC',
    weekday: 'short',
    day: 'numeric',
    month: 'short',
    ...(thisYear !== undefined && thisYear !== d.year ? { year: 'numeric' } : {}),
  }).format(new Date(Date.UTC(d.year, d.month - 1, d.day)));
  return text.replace(',', '');
}

export function monthLabel(year: number, month: number): string {
  return new Intl.DateTimeFormat('en-GB', { timeZone: 'UTC', month: 'long', year: 'numeric' }).format(
    new Date(Date.UTC(year, month - 1, 1)),
  );
}

export const WEEKDAY_SHORT = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'] as const;
export const WEEKDAY_LONG = [
  'Sunday',
  'Monday',
  'Tuesday',
  'Wednesday',
  'Thursday',
  'Friday',
  'Saturday',
] as const;

/** Days between two Days (b - a). */
export function daysBetween(a: Day, b: Day): number {
  return Math.round(
    (Date.UTC(b.year, b.month - 1, b.day) - Date.UTC(a.year, a.month - 1, a.day)) / 86_400_000,
  );
}

// ---------- placing events on a day ----------

export interface Span {
  start: number;
  end: number;
}

export interface Piece<T> {
  item: T;
  /** minutes from the top of the day column (wall-clock rows: 0 = 00:00, 1440 = 24:00) */
  top: number;
  bottom: number;
  /** the event began before this day / goes on after it */
  continuesBefore: boolean;
  continuesAfter: boolean;
  lane: number;
  lanes: number;
}

const wallMinutes = (utcMs: number, zone: string) => {
  const w = wallAt(utcMs, zone);
  return w.hour * 60 + w.minute;
};

/**
 * The part of each event that falls on one day, in rows of wall-clock time, with side-by-side lanes for
 * events that overlap. An overnight event appears on both days: until 24:00 on the first, from 00:00 on
 * the next.
 */
export function piecesForDay<T extends Span>(items: T[], d: Day, zone: string): Piece<T>[] {
  const from = dayStart(d, zone);
  const to = dayStart(addDays(d, 1), zone);
  const pieces = items
    .filter((it) => it.start < to && it.end > from)
    .sort((a, b) => a.start - b.start || b.end - a.end)
    .map((item) => {
      const continuesBefore = item.start < from;
      const continuesAfter = item.end > to;
      const top = continuesBefore ? 0 : wallMinutes(item.start, zone);
      let bottom = continuesAfter ? 1440 : wallMinutes(item.end, zone);
      if (!continuesAfter && bottom === 0) bottom = 1440;
      if (bottom <= top) bottom = Math.min(1440, top + 15); // clocks went back inside the event
      return { item, top, bottom, continuesBefore, continuesAfter, lane: 0, lanes: 1 };
    });
  // Lanes: events that overlap (directly or through a chain) share the width.
  let group: Piece<T>[] = [];
  let groupEnd = -1;
  const close = () => {
    const laneEnds: number[] = [];
    for (const p of group) {
      let lane = laneEnds.findIndex((end) => end <= p.top);
      if (lane === -1) lane = laneEnds.length;
      laneEnds[lane] = p.bottom;
      p.lane = lane;
    }
    for (const p of group) p.lanes = laneEnds.length;
    group = [];
  };
  for (const p of pieces) {
    if (group.length && p.top >= groupEnd) close();
    group.push(p);
    groupEnd = Math.max(groupEnd, p.bottom);
  }
  if (group.length) close();
  return pieces;
}

/** The items that touch a day (for the month grid), in start order. */
export function itemsOnDay<T extends Span>(items: T[], d: Day, zone: string): T[] {
  const from = dayStart(d, zone);
  const to = dayStart(addDays(d, 1), zone);
  return items.filter((it) => it.start < to && it.end > from).sort((a, b) => a.start - b.start);
}
