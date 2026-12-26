/**
 * The few repeat rules the event editor offers, as RRULE text for the backend, and back again.
 * Our own small builder (the brief rules out RRULE libraries). The backend expands the rule
 * (dateutil) on the wall clock of the event's own zone; this file only writes and reads the text.
 */
import { WEEKDAY_LONG, type Day, type Weekday } from './calendar';

export type Frequency = 'none' | 'daily' | 'weekdays' | 'weekly' | 'monthly' | 'yearly';
export type EndKind = 'never' | 'on' | 'after';

export interface RepeatChoice {
  freq: Frequency;
  /** weekly: which days (0 = Sunday) */
  days: Weekday[];
  interval: number;
  end: EndKind;
  /** end === 'on': the last date (inclusive), in the event's zone */
  until: Day | null;
  /** end === 'after': how many events in all */
  count: number;
  /** a rule this editor cannot show (from an import); kept as it is unless the user changes the repeat */
  custom: string | null;
}

const CODES = ['SU', 'MO', 'TU', 'WE', 'TH', 'FR', 'SA'] as const;
const pad = (n: number) => String(n).padStart(2, '0');

export const NO_REPEAT: RepeatChoice = {
  freq: 'none',
  days: [],
  interval: 1,
  end: 'never',
  until: null,
  count: 10,
  custom: null,
};

/** RRULE text for a choice, or null for "does not repeat". `untilUtc`: the end-of-day instant for 'on'. */
export function buildRule(choice: RepeatChoice, untilUtc?: string | null): string | null {
  if (choice.custom) return choice.custom;
  if (choice.freq === 'none') return null;
  const parts: string[] = [];
  if (choice.freq === 'weekdays') parts.push('FREQ=WEEKLY', 'BYDAY=MO,TU,WE,TH,FR');
  else parts.push(`FREQ=${choice.freq.toUpperCase()}`);
  if (choice.interval > 1) parts.push(`INTERVAL=${choice.interval}`);
  if (choice.freq === 'weekly' && choice.days.length) {
    parts.push(
      'BYDAY=' +
        [...choice.days]
          .sort()
          .map((d) => CODES[d])
          .join(','),
    );
  }
  if (choice.end === 'after' && choice.count > 0) parts.push(`COUNT=${choice.count}`);
  if (choice.end === 'on' && untilUtc)
    parts.push(`UNTIL=${untilUtc.replace(/[-:]/g, '').replace(/\.\d+/, '')}`);
  return parts.join(';');
}

/** Read RRULE text back into a choice. Anything this editor does not offer becomes `custom`. */
export function parseRule(
  rule: string | null | undefined,
  untilToDay?: (utcIso: string) => Day,
): RepeatChoice {
  if (!rule) return { ...NO_REPEAT };
  const map = new Map<string, string>();
  for (const part of rule.replace(/^RRULE:/i, '').split(';')) {
    const [k, v] = part.split('=');
    if (k && v) map.set(k.toUpperCase(), v);
  }
  const known = new Set(['FREQ', 'INTERVAL', 'BYDAY', 'COUNT', 'UNTIL']);
  const freqText = map.get('FREQ');
  const custom = { ...NO_REPEAT, freq: 'weekly' as Frequency, custom: rule };
  if (!freqText || [...map.keys()].some((k) => !known.has(k))) return custom;
  const days = (map.get('BYDAY') ?? '')
    .split(',')
    .filter(Boolean)
    .map((c) => CODES.indexOf(c.toUpperCase() as (typeof CODES)[number]));
  if (days.some((d) => d < 0)) return custom;
  const choice: RepeatChoice = {
    ...NO_REPEAT,
    interval: Number(map.get('INTERVAL') ?? 1),
    days: days as Weekday[],
  };
  const f = freqText.toLowerCase();
  if (f === 'weekly' && days.join() === '1,2,3,4,5' && choice.interval === 1) choice.freq = 'weekdays';
  else if (['daily', 'weekly', 'monthly', 'yearly'].includes(f)) choice.freq = f as Frequency;
  else return custom;
  if (choice.freq !== 'weekly' && choice.freq !== 'weekdays' && days.length) return custom;
  if (map.has('COUNT')) {
    choice.end = 'after';
    choice.count = Number(map.get('COUNT'));
  } else if (map.has('UNTIL')) {
    const u = map.get('UNTIL') ?? '';
    const m = /^(\d{4})(\d{2})(\d{2})(?:T(\d{2})(\d{2})(\d{2})Z?)?$/.exec(u);
    if (!m) return custom;
    choice.end = 'on';
    const iso = `${m[1]}-${m[2]}-${m[3]}T${m[4] ?? '23'}:${m[5] ?? '59'}:${m[6] ?? '59'}Z`;
    choice.until = untilToDay
      ? untilToDay(iso)
      : { year: Number(m[1]), month: Number(m[2]), day: Number(m[3]) };
  }
  return choice;
}

const ordinal = (n: number) => {
  const teen = n % 100 >= 11 && n % 100 <= 13;
  return `${n}${teen ? 'th' : (['th', 'st', 'nd', 'rd'][n % 10] ?? 'th')}`;
};

/** "Every week on Wednesday", "Every 2 weeks on Mon, Thu, 5 times", for people. */
export function describeRule(choice: RepeatChoice, start?: Day): string {
  if (choice.custom) return `Custom repeat (${choice.custom})`;
  if (choice.freq === 'none') return 'Does not repeat';
  const every = (unit: string) =>
    choice.interval > 1 ? `Every ${choice.interval} ${unit}s` : `Every ${unit}`;
  let text: string;
  switch (choice.freq) {
    case 'daily':
      text = every('day');
      break;
    case 'weekdays':
      text = 'Every weekday (Mon–Fri)';
      break;
    case 'weekly': {
      const names = choice.days.length
        ? [...choice.days]
            .sort()
            .map((d) => (choice.days.length > 1 ? WEEKDAY_LONG[d].slice(0, 3) : WEEKDAY_LONG[d]))
        : [];
      text = `${every('week')}${names.length ? ` on ${names.join(', ')}` : ''}`;
      break;
    }
    case 'monthly':
      text = `${every('month')}${start ? ` on the ${ordinal(start.day)}` : ''}`;
      break;
    default:
      text = every('year');
  }
  if (choice.end === 'after') text += `, ${choice.count} times`;
  if (choice.end === 'on' && choice.until) {
    const u = choice.until;
    text += `, until ${u.day} ${new Intl.DateTimeFormat('en-GB', { month: 'short', timeZone: 'UTC' }).format(new Date(Date.UTC(u.year, u.month - 1, 1)))} ${u.year}`;
  }
  return text;
}

export function untilKey(d: Day): string {
  return `${d.year}-${pad(d.month)}-${pad(d.day)}`;
}

/**
 * The repeat part of a typed phrase. The backend's phrase reader understands one moment ("wednesday 3pm");
 * "every ..." is read here, and the rest is sent to the backend:
 *   "every wednesday 3pm" -> weekly on Wednesday + "wednesday 3pm"
 *   "every day at 9"      -> daily + "today at 9"
 *   "every weekday 9am"   -> Mon-Fri + "today 9am"
 */
export function splitRepeatPhrase(text: string): { repeat: RepeatChoice | null; rest: string } {
  const trimmed = text.trim();
  const m =
    /^every\s+(day|weekday|monday|tuesday|wednesday|thursday|friday|saturday|sunday|week|month|year)\b\s*(.*)$/i.exec(
      trimmed,
    );
  if (!m) return { repeat: null, rest: trimmed };
  const word = (m[1] ?? '').toLowerCase();
  const rest = (m[2] ?? '').trim();
  const dayIndex = WEEKDAY_LONG.findIndex((d) => d.toLowerCase() === word);
  if (dayIndex >= 0) {
    return {
      repeat: { ...NO_REPEAT, freq: 'weekly', days: [dayIndex as Weekday] },
      rest: `${word} ${rest}`.trim(),
    };
  }
  const freq: Frequency =
    word === 'day'
      ? 'daily'
      : word === 'weekday'
        ? 'weekdays'
        : word === 'week'
          ? 'weekly'
          : word === 'month'
            ? 'monthly'
            : 'yearly';
  let when = rest.replace(/^(from|starting|on)\s+/i, '');
  if (!when) when = 'today';
  else if (/^(at\b|\d|noon|midnight|morning|evening)/i.test(when)) when = `today ${when}`;
  return { repeat: { ...NO_REPEAT, freq }, rest: when };
}
