import { describe, expect, it } from 'vitest';
import {
  addDays,
  addMonths,
  clock,
  clockChange,
  dayLengthMinutes,
  dayOf,
  dayStart,
  monthGrid,
  parseDayKey,
  piecesForDay,
  startOfWeek,
  weekDays,
  zoneName,
  type Day,
} from './calendar';
import { buildRule, describeRule, NO_REPEAT, parseRule, splitRepeatPhrase } from './rrule';

const d = (year: number, month: number, day: number): Day => ({ year, month, day });
const at = (iso: string) => Date.parse(iso);

describe('days and weeks', () => {
  it('adds days and months across month and year ends', () => {
    expect(addDays(d(2026, 12, 31), 1)).toEqual(d(2027, 1, 1));
    expect(addDays(d(2026, 3, 1), -1)).toEqual(d(2026, 2, 28));
    expect(addMonths(d(2026, 1, 31), 1)).toEqual(d(2026, 2, 28));
  });

  it('starts weeks on Monday, Sunday or Saturday', () => {
    const thu = d(2026, 3, 5);
    expect(startOfWeek(thu, 1)).toEqual(d(2026, 3, 2));
    expect(startOfWeek(thu, 0)).toEqual(d(2026, 3, 1));
    expect(startOfWeek(thu, 6)).toEqual(d(2026, 2, 28));
    expect(weekDays(d(2026, 3, 1), 1)[6]).toEqual(d(2026, 3, 1)); // Sunday is the last of a Monday week
  });

  it('builds whole weeks for a month', () => {
    const march = monthGrid(2026, 3, 1);
    expect(march[0]?.[0]).toEqual(d(2026, 2, 23));
    expect(march.at(-1)?.[6]).toEqual(d(2026, 4, 5));
    expect(march).toHaveLength(6);
    expect(monthGrid(2026, 3, 0)[0]?.[0]).toEqual(d(2026, 3, 1)); // 1 March 2026 is a Sunday
  });

  it('refuses dates that do not exist', () => {
    expect(parseDayKey('2026-02-30')).toBeNull();
    expect(parseDayKey('2026-03-29')).toEqual(d(2026, 3, 29));
  });
});

describe('clock changes', () => {
  it('knows a spring-forward day is 23 hours and says where the hour goes', () => {
    expect(dayLengthMinutes(d(2026, 3, 29), 'Europe/Zurich')).toBe(1380);
    expect(clockChange(d(2026, 3, 29), 'Europe/Zurich')).toMatchObject({
      from: '02:00',
      to: '03:00',
      shift: 60,
    });
    expect(dayLengthMinutes(d(2026, 3, 29), 'Asia/Kolkata')).toBe(1440);
    expect(clockChange(d(2026, 3, 29), 'Asia/Kolkata')).toBeNull();
  });

  it('knows a fall-back day is 25 hours', () => {
    expect(dayLengthMinutes(d(2026, 10, 25), 'Europe/Zurich')).toBe(1500);
    expect(clockChange(d(2026, 10, 25), 'Europe/Zurich')).toMatchObject({
      from: '03:00',
      to: '02:00',
      shift: -60,
    });
    expect(dayLengthMinutes(d(2026, 3, 8), 'America/New_York')).toBe(1380);
  });

  it('shows the same moment in two zones', () => {
    const meeting = at('2026-03-04T09:30:00Z');
    expect(clock(meeting, 'Asia/Kolkata')).toBe('15:00');
    expect(clock(meeting, 'Europe/Zurich')).toBe('10:30');
    expect(zoneName(meeting, 'Europe/Zurich')).toMatch(/CET|GMT\+1/);
    // After Europe's change on 29 March, the same 10:30 Zurich meeting is 14:00 in India.
    expect(clock(at('2026-04-01T08:30:00Z'), 'Asia/Kolkata')).toBe('14:00');
  });
});

describe('placing events on days', () => {
  const zone = 'Asia/Kolkata';
  it('splits an overnight flight across two days', () => {
    // BLR 23:30 IST Friday -> lands ZRH 06:10 CET Saturday (= 10:40 IST).
    const flight = { id: 'f', start: at('2026-03-06T18:00:00Z'), end: at('2026-03-07T05:10:00Z') };
    const fri = piecesForDay([flight], d(2026, 3, 6), zone);
    const sat = piecesForDay([flight], d(2026, 3, 7), zone);
    expect(fri[0]).toMatchObject({ top: 23 * 60 + 30, bottom: 1440, continuesAfter: true });
    expect(sat[0]).toMatchObject({ top: 0, bottom: 10 * 60 + 40, continuesBefore: true });
    expect(dayOf(flight.end, 'Europe/Zurich')).toEqual(d(2026, 3, 7));
    expect(clock(flight.end, 'Europe/Zurich')).toBe('06:10');
  });

  it('puts overlapping events side by side', () => {
    const a = { start: at('2026-03-03T04:30:00Z'), end: at('2026-03-03T05:30:00Z') };
    const b = { start: at('2026-03-03T05:00:00Z'), end: at('2026-03-03T06:00:00Z') };
    const c = { start: at('2026-03-03T07:00:00Z'), end: at('2026-03-03T07:30:00Z') };
    const pieces = piecesForDay([a, b, c], d(2026, 3, 3), zone);
    expect(pieces.map((p) => [p.lane, p.lanes])).toEqual([
      [0, 2],
      [1, 2],
      [0, 1],
    ]);
  });

  it('starts the day column at local midnight', () => {
    expect(new Date(dayStart(d(2026, 3, 4), zone)).toISOString()).toBe('2026-03-03T18:30:00.000Z');
  });
});

describe('repeat rules', () => {
  it('writes and reads the rules the editor offers', () => {
    const weekly = { ...NO_REPEAT, freq: 'weekly' as const, days: [3 as const] };
    expect(buildRule(weekly)).toBe('FREQ=WEEKLY;BYDAY=WE');
    expect(parseRule('FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR').freq).toBe('weekdays');
    expect(parseRule('FREQ=WEEKLY;BYDAY=WE;COUNT=5')).toMatchObject({ end: 'after', count: 5, days: [3] });
    expect(describeRule(parseRule('FREQ=WEEKLY;BYDAY=WE'))).toBe('Every week on Wednesday');
    expect(buildRule({ ...weekly, end: 'on' }, '2026-03-31T18:29:59.000Z')).toBe(
      'FREQ=WEEKLY;BYDAY=WE;UNTIL=20260331T182959Z',
    );
  });

  it('keeps a rule it cannot show as custom', () => {
    const odd = parseRule('FREQ=MONTHLY;BYSETPOS=-1;BYDAY=FR');
    expect(odd.custom).toBe('FREQ=MONTHLY;BYSETPOS=-1;BYDAY=FR');
    expect(buildRule(odd)).toBe('FREQ=MONTHLY;BYSETPOS=-1;BYDAY=FR');
  });

  it('reads "every ..." from a typed phrase and leaves the moment for the backend', () => {
    expect(splitRepeatPhrase('every wednesday 3pm')).toMatchObject({
      repeat: { freq: 'weekly', days: [3] },
      rest: 'wednesday 3pm',
    });
    expect(splitRepeatPhrase('every day at 9am')).toMatchObject({
      repeat: { freq: 'daily' },
      rest: 'today at 9am',
    });
    expect(splitRepeatPhrase('next Friday 5pm')).toEqual({ repeat: null, rest: 'next Friday 5pm' });
  });
});
