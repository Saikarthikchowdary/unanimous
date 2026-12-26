import { useEffect, useRef } from 'react';
import { Icon } from '../../components/Icon';
import {
  dayKey,
  dayLabel,
  dayOf,
  itemsOnDay,
  piecesForDay,
  sameDay,
  WEEKDAY_SHORT,
  weekday,
  type Day,
} from '../../lib/calendar';
import { clockNotes, ownZoneRange, timeRange, type Item } from './model';
import styles from './Calendar.module.scss';

export const HOUR_PX = 44;
const MAX_IN_CELL = 3;

interface ViewProps {
  days: Day[];
  items: Item[];
  zone: string;
  today: Day;
  selected: string | null;
  onOpen: (item: Item) => void;
  onNewAt: (day: Day, hour?: number) => void;
}

function describe(item: Item, zone: string): string {
  const own = ownZoneRange(item, zone);
  return [
    item.occ.title,
    timeRange(item, zone),
    own ? `(${own} in ${item.occ.timezone})` : '',
    item.occ.recurring ? 'repeats' : '',
    item.occ.moved ? 'moved this time only' : '',
    item.clash ? 'clashes with another event' : '',
  ]
    .filter(Boolean)
    .join(', ');
}

function Chip({
  item,
  zone,
  selected,
  onOpen,
}: {
  item: Item;
  zone: string;
  selected: boolean;
  onOpen: () => void;
}) {
  return (
    <button
      type="button"
      className={[styles.chip, item.clash ? styles.clash : '', selected ? styles.selectedItem : ''].join(' ')}
      aria-label={describe(item, zone)}
      aria-pressed={selected}
      onClick={onOpen}
    >
      <span className={styles.chipTime}>{timeRange(item, zone).split(/[–→]/)[0]}</span>
      <span className={styles.chipTitle}>{item.occ.title}</span>
      {item.occ.recurring ? <Icon name="refresh-cw" size={14} /> : null}
    </button>
  );
}

export function MonthView({
  days,
  items,
  zone,
  today,
  selected,
  onOpen,
  onNewAt,
  month,
}: ViewProps & { month: number }) {
  const zones = [zone, ...items.map((i) => i.occ.timezone)];
  const header = days.slice(0, 7);
  return (
    <div className={styles.month} role="grid" aria-label="Month">
      <div className={styles.monthHead} role="row">
        {header.map((d) => (
          <div key={dayKey(d)} role="columnheader" className={styles.weekdayName}>
            {WEEKDAY_SHORT[weekday(d)]}
          </div>
        ))}
      </div>
      <div className={styles.monthBody}>
        {days.map((d) => {
          const here = itemsOnDay(items, d, zone);
          const notes = clockNotes(d, zones);
          return (
            <div
              key={dayKey(d)}
              role="gridcell"
              aria-label={dayLabel(d)}
              className={[
                styles.cell,
                d.month !== month ? styles.otherMonth : '',
                sameDay(d, today) ? styles.today : '',
              ].join(' ')}
            >
              <button
                type="button"
                className={styles.dayNumber}
                onClick={() => onNewAt(d)}
                aria-label={`New event on ${dayLabel(d)}`}
              >
                {d.day}
              </button>
              {here.slice(0, MAX_IN_CELL).map((item) => (
                <Chip
                  key={item.key}
                  item={item}
                  zone={zone}
                  selected={selected === item.key}
                  onOpen={() => onOpen(item)}
                />
              ))}
              {here.length > MAX_IN_CELL ? (
                <span className={styles.more}>+{here.length - MAX_IN_CELL} more</span>
              ) : null}
              {notes.map((n) => (
                <span key={n} className={styles.clockNote} title={n}>
                  <Icon name="clock" size={14} /> {n}
                </span>
              ))}
            </div>
          );
        })}
      </div>
    </div>
  );
}

/** Week and day views: hour rows, one column per day, events placed by their wall-clock time in the user's zone. */
export function TimeGrid({
  days,
  items,
  zone,
  today,
  selected,
  onOpen,
  onNewAt,
  now,
}: ViewProps & { now: number }) {
  const scroller = useRef<HTMLDivElement>(null);
  useEffect(() => {
    scroller.current?.scrollTo?.({ top: HOUR_PX * 7 });
  }, []);
  const zones = [zone, ...items.map((i) => i.occ.timezone)];
  const nowDay = dayOf(now, zone);
  return (
    <div className={styles.grid} style={{ ['--cols' as string]: days.length }}>
      <div className={styles.gridHead}>
        <div className={styles.gutter} />
        {days.map((d) => {
          const notes = clockNotes(d, zones);
          return (
            <div
              key={dayKey(d)}
              className={[styles.colHead, sameDay(d, today) ? styles.todayHead : ''].join(' ')}
            >
              <span className={styles.weekdayName}>{WEEKDAY_SHORT[weekday(d)]}</span>
              <span className={styles.colDay}>{d.day}</span>
              {notes.map((n) => (
                <span key={n} className={styles.clockNote} title={n}>
                  <Icon name="clock" size={14} /> {n}
                </span>
              ))}
            </div>
          );
        })}
      </div>
      <div className={styles.gridBody} ref={scroller}>
        <div className={styles.hours} style={{ height: HOUR_PX * 24 }}>
          {Array.from({ length: 24 }, (_, h) => (
            <span key={h} className={styles.hourLabel} style={{ top: h * HOUR_PX }}>
              {String(h).padStart(2, '0')}:00
            </span>
          ))}
        </div>
        {days.map((d) => {
          const pieces = piecesForDay(items, d, zone);
          const isToday = sameDay(d, nowDay);
          return (
            <div
              key={dayKey(d)}
              className={styles.column}
              style={{ height: HOUR_PX * 24 }}
              aria-label={`${dayLabel(d)}: ${pieces.length} event${pieces.length === 1 ? '' : 's'}`}
              role="group"
              onDoubleClick={(e) => {
                const rect = e.currentTarget.getBoundingClientRect();
                onNewAt(d, Math.floor((e.clientY - rect.top) / HOUR_PX));
              }}
            >
              {Array.from({ length: 24 }, (_, h) => (
                <div key={h} className={styles.hourLine} style={{ top: h * HOUR_PX }} />
              ))}
              {isToday ? <NowLine now={now} zone={zone} /> : null}
              {pieces.map((p) => {
                const own = ownZoneRange(p.item, zone);
                return (
                  <button
                    type="button"
                    key={p.item.key}
                    className={[
                      styles.block,
                      p.item.clash ? styles.clash : '',
                      selected === p.item.key ? styles.selectedItem : '',
                      p.continuesBefore ? styles.fromBefore : '',
                      p.continuesAfter ? styles.goesOn : '',
                    ].join(' ')}
                    style={{
                      top: (p.top / 60) * HOUR_PX,
                      height: Math.max(18, ((p.bottom - p.top) / 60) * HOUR_PX - 2),
                      left: `calc(${(p.lane / p.lanes) * 100}% + 2px)`,
                      width: `calc(${100 / p.lanes}% - 4px)`,
                    }}
                    aria-label={describe(p.item, zone)}
                    aria-pressed={selected === p.item.key}
                    onClick={() => onOpen(p.item)}
                  >
                    <span className={styles.blockTitle}>
                      {p.item.occ.title}
                      {p.item.occ.recurring ? <Icon name="refresh-cw" size={14} /> : null}
                    </span>
                    <span className={styles.blockTime}>{timeRange(p.item, zone)}</span>
                    {own ? <span className={styles.blockOwn}>{own}</span> : null}
                    {p.item.clash ? <span className={styles.clashTag}>Clash</span> : null}
                  </button>
                );
              })}
            </div>
          );
        })}
      </div>
    </div>
  );
}

function NowLine({ now, zone }: { now: number; zone: string }) {
  const parts = new Intl.DateTimeFormat('en-GB', {
    timeZone: zone,
    hour: '2-digit',
    minute: '2-digit',
    hourCycle: 'h23',
  })
    .format(new Date(now))
    .split(':')
    .map(Number);
  const minutes = (parts[0] ?? 0) * 60 + (parts[1] ?? 0);
  return <div className={styles.nowLine} style={{ top: (minutes / 60) * HOUR_PX }} aria-hidden="true" />;
}
