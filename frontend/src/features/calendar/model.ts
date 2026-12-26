/**
 * What the calendar views draw, worked out from the backend's occurrences and clashes.
 * Pure functions, so the time-zone logic is tested without a screen.
 */
import type { Clash, Occurrence } from '../../api/types';
import {
  addDays,
  clock,
  clockChange,
  dayKey,
  dayLabel,
  dayOf,
  dayStart,
  monthGrid,
  parseDayKey,
  weekDays,
  zoneName,
  type Day,
  type Weekday,
} from '../../lib/calendar';
import { wallToUtc } from '../../lib/tz';

export type CalendarView = 'month' | 'week' | 'day';

export interface Item {
  /** event id + occurrence: one box on the grid */
  key: string;
  occ: Occurrence;
  start: number;
  end: number;
  clash: boolean;
}

export const itemKey = (eventId: string, occurrence: string) => `${eventId}|${occurrence}`;

export function toItems(occurrences: Occurrence[], clashes: Clash[]): Item[] {
  const clashing = new Set<string>();
  for (const c of clashes) {
    clashing.add(itemKey(c.first.event_id, c.first.occurrence));
    clashing.add(itemKey(c.second.event_id, c.second.occurrence));
  }
  return occurrences.map((occ) => {
    const key = itemKey(occ.event_id, occ.occurrence);
    return {
      key,
      occ,
      start: Date.parse(occ.start_at),
      end: Date.parse(occ.end_at),
      clash: clashing.has(key),
    };
  });
}

/** The days a view shows, and the UTC window to ask the backend for. */
export function visibleDays(view: CalendarView, anchor: Day, weekStart: Weekday): Day[] {
  if (view === 'day') return [anchor];
  if (view === 'week') return weekDays(anchor, weekStart);
  return monthGrid(anchor.year, anchor.month, weekStart).flat();
}

export function windowFor(days: Day[], zone: string): { start: string; end: string } {
  const first = days[0] as Day;
  const last = days[days.length - 1] as Day;
  return {
    start: new Date(dayStart(first, zone)).toISOString(),
    end: new Date(dayStart(addDays(last, 1), zone)).toISOString(),
  };
}

/** "15:00–16:00" in the user's zone; an end on another day says which ("23:30 → Sat 06:10"). */
export function timeRange(item: Item, zone: string): string {
  const startDay = dayOf(item.start, zone);
  const endDay = dayOf(item.end, zone);
  const sameDay = dayKey(startDay) === dayKey(endDay);
  return sameDay
    ? `${clock(item.start, zone)}–${clock(item.end, zone)}`
    : `${clock(item.start, zone)} → ${dayLabel(endDay).split(' ')[0]} ${clock(item.end, zone)}`;
}

/** The event's own-zone times, when its zone is not the user's ("23:30 IST → Sat 06:10 CET"). */
export function ownZoneRange(item: Item, zone: string): string | null {
  const own = item.occ.timezone;
  if (own === zone) return null;
  const startDay = dayOf(item.start, own);
  const endDay = dayOf(item.end, own);
  const end =
    dayKey(startDay) === dayKey(endDay)
      ? clock(item.end, own)
      : `${dayLabel(endDay).split(' ')[0]} ${clock(item.end, own)}`;
  return `${clock(item.start, own)}–${end} ${zoneName(item.end, own)}`;
}

export interface ZoneNote {
  day: Day;
  text: string;
}

/**
 * Clock changes on a day in any zone that matters here: the user's own and every event zone on screen.
 * "Clocks in Europe/Zurich go forward 02:00 → 03:00".
 */
export function clockNotes(d: Day, zones: string[]): string[] {
  const notes: string[] = [];
  for (const z of new Set(zones)) {
    const change = clockChange(d, z);
    if (change) {
      notes.push(`Clocks in ${z} go ${change.shift > 0 ? 'forward' : 'back'} ${change.from} → ${change.to}`);
    }
  }
  return notes;
}

/**
 * For a repeating event in another zone: the next date the time it shows in the user's zone changes,
 * because one of the two zones changes its clocks ("After 29 March this event is at 14:00 IST").
 */
export function nextZoneShift(item: Item, zone: string, searchDays = 120): ZoneNote | null {
  const own = item.occ.timezone;
  if (own === zone || !item.occ.recurring) return null;
  const m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/.exec(item.occ.start_local);
  if (!m) return null;
  const wall = { hour: Number(m[4]), minute: Number(m[5]) };
  const from = parseDayKey(`${m[1]}-${m[2]}-${m[3]}`) as Day;
  const shown = (d: Day) => clock(wallToUtc({ ...d, ...wall }, own), zone);
  const now = shown(from);
  for (let i = 1; i <= searchDays; i += 1) {
    const d = addDays(from, i);
    const changeOwn = clockChange(d, own);
    const changeUser = clockChange(d, zone);
    if (!changeOwn && !changeUser) continue;
    const later = shown(addDays(d, 1));
    if (later === now) continue;
    const mover = changeOwn && !changeUser ? own : changeUser && !changeOwn ? zone : `${own} and ${zone}`;
    const still = changeOwn && !changeUser ? zone : changeUser && !changeOwn ? own : null;
    return {
      day: d,
      text:
        `From ${dayLabel(d)} this event is at ${later} ${zoneName(wallToUtc({ ...addDays(d, 1), ...wall }, own), zone)}` +
        ` (now ${now}), because ${mover} changes its clocks${still ? ` and ${still} does not` : ''}.`,
    };
  }
  return null;
}

/** Wall-clock minutes between an occurrence's original start ("2026-03-11T15:00") and a new local time. */
export function wallDeltaMinutes(originalKey: string, newLocal: string): number {
  const toMinutes = (text: string) => {
    const m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/.exec(text);
    if (!m) return 0;
    return Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3]), Number(m[4]), Number(m[5])) / 60_000;
  };
  return toMinutes(newLocal) - toMinutes(originalKey);
}
