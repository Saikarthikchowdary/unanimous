import { useMemo, useState } from 'react';
import { useSearchParams } from 'react-router';
import { useListClashesQuery, useListOccurrencesQuery } from '../../api/calendarApi';
import { useGetStatusQuery } from '../../api/lumiApi';
import type { ApiProblem } from '../../api/problems';
import { Banner } from '../../components/Banner';
import { Button, IconButton } from '../../components/Button';
import { SkeletonRows } from '../../components/Panel';
import {
  addDays,
  addMonths,
  dayKey,
  dayLabel,
  dayOf,
  monthLabel,
  parseDayKey,
  WEEKDAY_LONG,
  zoneName,
  type Day,
  type Weekday,
} from '../../lib/calendar';
import { useTimeZone } from '../../lib/useTimeZone';
import { useNow } from '../../lib/useNow';
import { ListError, StaleBanner } from '../records/ListStates';
import { EventEditor } from './EventEditor';
import {
  nextZoneShift,
  ownZoneRange,
  timeRange,
  toItems,
  visibleDays,
  windowFor,
  type CalendarView,
  type Item,
} from './model';
import { MonthView, TimeGrid } from './Views';
import styles from './Calendar.module.scss';

const WEEK_START_KEY = 'lumi.weekStart';
const VIEWS: { id: CalendarView; label: string }[] = [
  { id: 'day', label: 'Day' },
  { id: 'week', label: 'Week' },
  { id: 'month', label: 'Month' },
];

/** Which day weeks start on: a choice kept on this computer (Monday unless changed). */
function useWeekStart(): [Weekday, (d: Weekday) => void] {
  const [value, setValue] = useState<Weekday>(() => {
    const text = globalThis.localStorage?.getItem(WEEK_START_KEY);
    const saved = text === null || text === undefined ? NaN : Number(text);
    return ([0, 1, 6].includes(saved) ? saved : 1) as Weekday;
  });
  return [
    value,
    (d) => {
      globalThis.localStorage?.setItem(WEEK_START_KEY, String(d));
      setValue(d);
    },
  ];
}

export function CalendarScreen() {
  const status = useGetStatusQuery();
  // Every time on this screen depends on the user's zone: wait for the backend's answer, never draw in a guess.
  if (status.isLoading) return <SkeletonRows rows={8} label="Loading the calendar" />;
  return <Calendar />;
}

function Calendar() {
  const zone = useTimeZone();
  const now = useNow(60_000);
  const today = dayOf(now, zone);
  const [params, setParams] = useSearchParams();
  const view = (
    ['day', 'week', 'month'].includes(params.get('view') ?? '') ? params.get('view') : 'week'
  ) as CalendarView;
  const anchor = parseDayKey(params.get('date')) ?? today;
  const eventId = params.get('event');
  const occurrence = params.get('occ') ?? undefined;
  const newDay = parseDayKey(params.get('new'));
  const newHour = Number(params.get('hour') ?? 9);
  const [weekStart, setWeekStart] = useWeekStart();

  const set = (changes: Record<string, string | null>) =>
    setParams(
      (current) => {
        const next = new URLSearchParams(current);
        for (const [k, val] of Object.entries(changes)) {
          if (val) next.set(k, val);
          else next.delete(k);
        }
        return next;
      },
      { replace: true },
    );

  const days = useMemo(() => visibleDays(view, anchor, weekStart), [view, anchor, weekStart]);
  const window = useMemo(() => windowFor(days, zone), [days, zone]);
  const occurrences = useListOccurrencesQuery(window);
  const clashes = useListClashesQuery(window);
  const items = useMemo(
    () => toItems(occurrences.data ?? [], clashes.data ?? []),
    [occurrences.data, clashes.data],
  );
  const selectedKey = eventId ? `${eventId}|${occurrence ?? ''}` : null;
  const selected = items.find((i) => i.key === selectedKey) ?? null;

  const step = (n: number) => {
    const next = view === 'month' ? addMonths(anchor, n) : addDays(anchor, view === 'week' ? 7 * n : n);
    set({ date: dayKey(next) });
  };
  const title =
    view === 'month'
      ? monthLabel(anchor.year, anchor.month)
      : view === 'week'
        ? `${dayLabel(days[0] as Day)} – ${dayLabel(days[6] as Day, today.year)}`
        : dayLabel(anchor, today.year);
  const open = (item: Item) =>
    set({ event: item.occ.event_id, occ: item.occ.occurrence, new: null, hour: null });
  const newAt = (day: Day, hour?: number) =>
    set({ new: dayKey(day), hour: String(hour ?? 9), event: null, occ: null });
  const close = () => set({ event: null, occ: null, new: null, hour: null });
  const editing = Boolean(eventId || newDay);
  const clashCount = (clashes.data ?? []).length;

  let body;
  if (occurrences.isLoading) body = <SkeletonRows rows={8} label="Loading the calendar" />;
  else if (!occurrences.data && occurrences.isError) {
    body = (
      <ListError
        problem={occurrences.error as ApiProblem}
        what="the calendar"
        onRetry={() => void occurrences.refetch()}
      />
    );
  } else if (view === 'month') {
    body = (
      <MonthView
        days={days}
        items={items}
        zone={zone}
        today={today}
        selected={selectedKey}
        onOpen={open}
        onNewAt={newAt}
        month={anchor.month}
      />
    );
  } else {
    body = (
      <TimeGrid
        days={days}
        items={items}
        zone={zone}
        today={today}
        selected={selectedKey}
        onOpen={open}
        onNewAt={newAt}
        now={now}
      />
    );
  }

  return (
    <div className={[styles.layout, editing ? styles.withPanel : ''].join(' ')}>
      <section className={styles.main} aria-label="Calendar">
        <header className={styles.head}>
          <div>
            <h1 className={styles.h}>Calendar</h1>
            <p className={styles.muted}>{title}</p>
          </div>
          <div className={styles.toolbar}>
            <span
              className={styles.zoneChip}
              title="Every time on this screen is in your time zone (Settings → Time zone)"
            >
              Shown in {zone} ({zoneName(now, zone)})
            </span>
            <div className={styles.segment} role="group" aria-label="View">
              {VIEWS.map((v) => (
                <button
                  key={v.id}
                  type="button"
                  aria-pressed={view === v.id}
                  className={view === v.id ? styles.segOn : styles.seg}
                  onClick={() => set({ view: v.id })}
                >
                  {v.label}
                </button>
              ))}
            </div>
            <Button size="small" onClick={() => set({ date: null })}>
              Today
            </Button>
            <IconButton icon="chevron-left" label={`Previous ${view}`} onClick={() => step(-1)} />
            <IconButton icon="chevron-right" label={`Next ${view}`} onClick={() => step(1)} />
            <label className={styles.weekStart}>
              Week starts
              <select value={weekStart} onChange={(e) => setWeekStart(Number(e.target.value) as Weekday)}>
                {[1, 0, 6].map((d) => (
                  <option key={d} value={d}>
                    {WEEKDAY_LONG[d]}
                  </option>
                ))}
              </select>
            </label>
            <Button variant="primary" icon="plus" onClick={() => newAt(view === 'day' ? anchor : today)}>
              New event
            </Button>
          </div>
        </header>
        {occurrences.data && occurrences.isError ? (
          <StaleBanner
            since={occurrences.fulfilledTimeStamp ?? null}
            onRetry={() => void occurrences.refetch()}
          />
        ) : null}
        {occurrences.data && !occurrences.isError && items.length === 0 ? (
          <Banner tone="neutral" icon="calendar" title={`Nothing on the calendar this ${view}.`}>
            Double-click a time, click a day number, or use New event. Typing “next Friday 5pm” works too.
          </Banner>
        ) : null}
        {clashCount ? (
          <p className={styles.clashSummary} role="status">
            {clashCount} clash{clashCount === 1 ? '' : 'es'} in this {view}: events marked “Clash” overlap in
            real time. Both stay.
          </p>
        ) : null}
        <div className={styles.viewBox}>{body}</div>
      </section>
      {editing ? (
        <div className={styles.side}>
          {selected ? <Details item={selected} zone={zone} /> : null}
          <EventEditor
            key={`${eventId ?? 'new'}|${occurrence ?? ''}|${params.get('new') ?? ''}`}
            zone={zone}
            eventId={eventId ?? undefined}
            occurrence={occurrence}
            newAt={newDay ? { day: newDay, hour: Number.isFinite(newHour) ? newHour : 9 } : undefined}
            onClose={close}
            onSaved={(saved) =>
              set({
                event: saved.id,
                new: null,
                hour: null,
                occ: saved.recurrence ? (occurrence ?? null) : null,
              })
            }
          />
        </div>
      ) : (
        <aside className={styles.side} aria-label="Legend">
          <div className={styles.card}>
            <h2 className={styles.small}>How to read it</h2>
            <ul className={styles.legend}>
              <li>Times are in your zone. An event set in another zone also shows its own time.</li>
              <li>↻ repeats · “moved” = changed this time only.</li>
              <li>
                <span className={styles.legendClash} /> Clash: overlaps another event in real time.
              </li>
              <li>Clock changes are marked on the day they happen.</li>
            </ul>
          </div>
        </aside>
      )}
    </div>
  );
}

/** The selected occurrence: your time, its own time, and when a clock change will move it for you. */
function Details({ item, zone }: { item: Item; zone: string }) {
  const own = ownZoneRange(item, zone);
  const shift = nextZoneShift(item, zone);
  return (
    <section className={styles.card} aria-label="When">
      <h2 className={styles.detailsH}>{item.occ.title}</h2>
      <dl className={styles.times}>
        <dt>Your time ({zoneName(item.start, zone)})</dt>
        <dd>
          {dayLabel(dayOf(item.start, zone))} {timeRange(item, zone)}
        </dd>
        {own ? (
          <>
            <dt>Event time ({item.occ.timezone})</dt>
            <dd>
              {dayLabel(dayOf(item.start, item.occ.timezone))} {own}
            </dd>
          </>
        ) : null}
      </dl>
      {item.occ.moved ? (
        <p className={styles.muted}>Moved: this time only. The rest of the series is unchanged.</p>
      ) : null}
      {shift ? <p className={styles.shiftNote}>{shift.text}</p> : null}
    </section>
  );
}
