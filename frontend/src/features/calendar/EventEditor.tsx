import { zodResolver } from '@hookform/resolvers/zod';
import { useMemo, useState } from 'react';
import { useForm, useWatch } from 'react-hook-form';
import { z } from 'zod';
import {
  useCancelOccurrenceMutation,
  useDeleteEventMutation,
  useGetEventQuery,
  useListOccurrencesQuery,
  useMoveOccurrenceMutation,
  useRestoreOccurrenceMutation,
  useSaveEventMutation,
  useSplitEventMutation,
  useUndeleteEventMutation,
} from '../../api/calendarApi';
import type { ApiProblem } from '../../api/problems';
import type { CalendarEvent, Clash, EventValues } from '../../api/types';
import { Banner } from '../../components/Banner';
import { Button, IconButton } from '../../components/Button';
import { Dialog } from '../../components/Dialog';
import { Field, TextInput } from '../../components/Field';
import { SkeletonRows } from '../../components/Panel';
import { useToast } from '../../components/toast';
import {
  clock,
  dayLabel,
  dayOf,
  parseDayKey,
  WEEKDAY_SHORT,
  zoneName,
  type Day,
  type Weekday,
} from '../../lib/calendar';
import {
  buildRule,
  describeRule,
  NO_REPEAT,
  parseRule,
  type EndKind,
  type Frequency,
  type RepeatChoice,
} from '../../lib/rrule';
import { fromLocalInput, toLocalInput } from '../../lib/tz';
import { newKey } from '../records/useSaver';
import { wallDeltaMinutes } from './model';
import { PhraseBox, type Understood } from './PhraseBox';
import { ScopeDialog, type Scope } from './ScopeDialog';
import styles from './Calendar.module.scss';

const LOCAL = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/;
const COMMON_ZONES = [
  'Asia/Kolkata',
  'Europe/Zurich',
  'Europe/London',
  'Europe/Berlin',
  'America/New_York',
  'America/Los_Angeles',
  'Asia/Singapore',
  'Asia/Tokyo',
  'Australia/Sydney',
  'UTC',
];

function allZones(): string[] {
  const intl = Intl as unknown as { supportedValuesOf?: (key: string) => string[] };
  try {
    return intl.supportedValuesOf?.('timeZone') ?? COMMON_ZONES;
  } catch {
    return COMMON_ZONES;
  }
}

const schema = z
  .object({
    title: z.string().trim().min(1, 'Give the event a title.').max(500),
    start: z.string().regex(LOCAL, 'Pick a start date and time.'),
    end: z.string().regex(LOCAL, 'Pick an end date and time.'),
    timezone: z.string().min(1),
    location: z.string().max(500),
    freq: z.enum(['none', 'daily', 'weekdays', 'weekly', 'monthly', 'yearly']),
    days: z.array(z.number().int().min(0).max(6)),
    endKind: z.enum(['never', 'on', 'after']),
    until: z.string(),
    count: z.number().int().min(1, 'At least 1.').max(1000),
    custom: z.string().nullable(),
  })
  .superRefine((v, ctx) => {
    const start = fromLocalInput(v.start, v.timezone);
    const end = fromLocalInput(v.end, v.timezone);
    if (start && end && Date.parse(end) <= Date.parse(start)) {
      ctx.addIssue({
        code: 'custom',
        path: ['end'],
        message: 'The end must be after the start (an overnight event ends the next day).',
      });
    }
    if (v.freq !== 'none' && v.endKind === 'on' && !parseDayKey(v.until)) {
      ctx.addIssue({ code: 'custom', path: ['until'], message: 'Pick the last date.' });
    }
  });

type FormValues = z.infer<typeof schema>;

function toForm(e: {
  title: string;
  start_at: string;
  end_at: string;
  timezone: string;
  location: string;
  recurrence: string | null;
}): FormValues {
  const choice = parseRule(e.recurrence, (iso) => dayOf(Date.parse(iso), e.timezone));
  return {
    title: e.title,
    start: toLocalInput(e.start_at, e.timezone),
    end: toLocalInput(e.end_at, e.timezone),
    timezone: e.timezone,
    location: e.location,
    freq: choice.freq,
    days: choice.days,
    endKind: choice.end,
    until: choice.until
      ? `${choice.until.year}-${String(choice.until.month).padStart(2, '0')}-${String(choice.until.day).padStart(2, '0')}`
      : '',
    count: choice.count,
    custom: choice.custom,
  };
}

function choiceOf(v: FormValues): RepeatChoice {
  return {
    ...NO_REPEAT,
    freq: v.freq as Frequency,
    days: v.days as Weekday[],
    end: v.endKind as EndKind,
    until: parseDayKey(v.until),
    count: v.count,
    custom: v.custom,
  };
}

function toValues(v: FormValues): EventValues {
  const untilUtc = v.endKind === 'on' && v.until ? fromLocalInput(`${v.until}T23:59`, v.timezone) : null;
  return {
    title: v.title.trim(),
    start_at: fromLocalInput(v.start, v.timezone) as string,
    end_at: fromLocalInput(v.end, v.timezone) as string,
    timezone: v.timezone,
    location: v.location.trim(),
    recurrence: buildRule(choiceOf(v), untilUtc),
    project_id: null,
  };
}

function changedFields(before: EventValues, after: EventValues): (keyof EventValues)[] {
  return (Object.keys(after) as (keyof EventValues)[]).filter((k) => {
    if (k === 'project_id') return false;
    if (k === 'start_at' || k === 'end_at') return Date.parse(before[k]) !== Date.parse(after[k]);
    return (before[k] ?? null) !== (after[k] ?? null);
  });
}

const keyDay = (key: string) => parseDayKey(key.slice(0, 10)) as Day;

function clashText(clashes: Clash[], selfId: string | null, zone: string): string[] {
  return clashes.map((c) => {
    const other = c.first.event_id === selfId ? c.second : c.first;
    const at = Date.parse(other.start_at);
    return `${other.title} on ${dayLabel(dayOf(at, zone))} (${clock(at, zone)})`;
  });
}

interface EditorProps {
  zone: string;
  /** existing event */
  eventId?: string;
  /** the occurrence the user opened ("2026-03-11T15:00", original local start) */
  occurrence?: string;
  /** new event: the day and hour to start from, in the user's zone */
  newAt?: { day: Day; hour: number };
  onClose: () => void;
  onSaved: (event: CalendarEvent) => void;
}

export function EventEditor(props: EditorProps) {
  const query = useGetEventQuery(props.eventId ?? '', { skip: !props.eventId });
  if (!props.eventId) return <EventForm {...props} event={null} reload={() => undefined} />;
  if (query.isLoading) {
    return (
      <aside className={styles.panel} aria-label="Event">
        <SkeletonRows rows={6} label="Loading the event" />
      </aside>
    );
  }
  if (!query.data) {
    return (
      <aside className={styles.panel} aria-label="Event">
        <Banner tone="error" title="Could not open this event." role="alert">
          {(query.error as ApiProblem | undefined)?.message ?? 'It may have been deleted.'}
        </Banner>
        <Button onClick={props.onClose}>Close</Button>
      </aside>
    );
  }
  return <EventForm {...props} event={query.data} reload={() => void query.refetch()} key={query.data.id} />;
}

function EventForm({
  zone,
  occurrence,
  newAt,
  onClose,
  onSaved,
  event,
  reload,
}: EditorProps & { event: CalendarEvent | null; reload: () => void }) {
  const toast = useToast();
  const [save, saving] = useSaveEventMutation();
  const [move, moving] = useMoveOccurrenceMutation();
  const [split, splitting] = useSplitEventMutation();
  const [cancelOcc] = useCancelOccurrenceMutation();
  const [restoreOcc] = useRestoreOccurrenceMutation();
  const [remove] = useDeleteEventMutation();
  const [undelete] = useUndeleteEventMutation();
  const [problem, setProblem] = useState<ApiProblem | null>(null);
  const [clashes, setClashes] = useState<string[]>([]);
  const [pending, setPending] = useState<EventValues | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const zones = useMemo(() => allZones(), []);

  const recurring = Boolean(event?.recurrence);
  const occ = recurring ? occurrence : undefined;
  // The form shows the event the user opened: for a repeating event, that one occurrence's times.
  const shown = useMemo(() => {
    if (!event) {
      const day = newAt?.day ?? dayOf(0, zone);
      const pad = (n: number) => String(n).padStart(2, '0');
      const hour = newAt?.hour ?? 9;
      const startLocal = `${day.year}-${pad(day.month)}-${pad(day.day)}T${pad(hour)}:00`;
      const start = fromLocalInput(startLocal, zone) as string;
      return {
        title: '',
        start_at: start,
        end_at: new Date(Date.parse(start) + 3_600_000).toISOString(),
        timezone: zone,
        location: '',
        recurrence: null,
      };
    }
    const exc = occ ? event.exceptions[occ] : undefined;
    if (occ && exc && 'start_at' in exc) return { ...event, start_at: exc.start_at, end_at: exc.end_at };
    if (occ) {
      const start = fromLocalInput(occ, event.timezone) as string;
      const length = Date.parse(event.end_at) - Date.parse(event.start_at);
      return { ...event, start_at: start, end_at: new Date(Date.parse(start) + length).toISOString() };
    }
    return event;
  }, [event, occ, newAt, zone]);
  const baseline = useMemo(() => toForm(shown), [shown]);

  const form = useForm<FormValues>({
    resolver: zodResolver(schema),
    defaultValues: baseline,
    mode: 'onBlur',
  });
  const { register, handleSubmit, setValue, control, formState } = form;
  const v = useWatch({ control }) as FormValues;
  const errors = formState.errors;
  const values = useMemo(
    () => (LOCAL.test(v.start ?? '') && LOCAL.test(v.end ?? '') ? toValues({ ...baseline, ...v }) : null),
    [v, baseline],
  );

  // Clash preview before saving (one-off events; for repeating ones the backend's answer after saving says).
  const preview = useListOccurrencesQuery(
    values ? { start: values.start_at, end: values.end_at } : { start: '', end: '' },
    { skip: !values || v.freq !== 'none' || Date.parse(values.end_at) <= Date.parse(values.start_at) },
  );
  const previewClashes = (preview.currentData ?? []).filter((o) => o.event_id !== event?.id);

  const startUtc = values ? Date.parse(values.start_at) : null;
  const otherZone = v.timezone && v.timezone !== zone && startUtc !== null;

  const useUnderstood = (u: Understood) => {
    const length = values ? Date.parse(values.end_at) - Date.parse(values.start_at) : 3_600_000;
    const start = toLocalInput(u.at, v.timezone);
    setValue('start', start, { shouldDirty: true, shouldValidate: true });
    setValue(
      'end',
      toLocalInput(new Date(Date.parse(u.at) + (length > 0 ? length : 3_600_000)).toISOString(), v.timezone),
      {
        shouldDirty: true,
        shouldValidate: true,
      },
    );
    if (u.repeat) {
      setValue('freq', u.repeat.freq, { shouldDirty: true });
      setValue('days', u.repeat.days, { shouldDirty: true });
      setValue('custom', null);
    }
  };

  const finish = (saved: CalendarEvent, message: string) => {
    setProblem(null);
    setPending(null);
    const found = clashText(saved.clashes ?? [], saved.id, zone);
    setClashes(found);
    toast({
      tone: found.length ? 'warn' : 'success',
      text: found.length ? `${message}. Clashes with ${found.join('; ')}.` : `${message}.`,
    });
    onSaved(saved);
  };

  const fail = (caught: unknown) => {
    const p = caught as ApiProblem;
    setPending(null);
    setProblem(p);
  };

  const submit = handleSubmit(async (form) => {
    const next = toValues(form);
    if (!event) {
      await save({ values: next, idempotencyKey: newKey() })
        .unwrap()
        .then((saved) => finish(saved, 'Event saved'), fail);
      return;
    }
    const changed = changedFields(toValues(baseline), next);
    if (!changed.length) {
      toast({ tone: 'info', text: 'Nothing changed.' });
      return;
    }
    if (recurring && occ) {
      setPending(next);
      return;
    }
    const patch = Object.fromEntries(changed.map((k) => [k, next[k]])) as Partial<EventValues>;
    await save({ id: event.id, version: event.version, values: patch, idempotencyKey: newKey() })
      .unwrap()
      .then((saved) => finish(saved, 'Event saved'), fail);
  });

  const applyScope = async (scope: Scope) => {
    if (!event || !occ || !pending) return;
    const changed = changedFields(toValues(baseline), pending);
    const partial = Object.fromEntries(changed.map((k) => [k, pending[k]])) as Partial<EventValues>;
    try {
      if (scope === 'this') {
        const saved = await move({
          id: event.id,
          version: event.version,
          occurrence: occ,
          start_at: pending.start_at,
          end_at: pending.end_at,
        }).unwrap();
        finish(saved, `${dayLabel(keyDay(occ))} moved; the rest of the series is unchanged`);
      } else if (scope === 'following') {
        const result = await split({
          id: event.id,
          version: event.version,
          occurrence: occ,
          changes: partial,
          idempotencyKey: newKey(),
        }).unwrap();
        finish(result.series, `Changed from ${dayLabel(keyDay(occ))} on`);
        if (result.dropped_exceptions.length) {
          toast({
            tone: 'warn',
            text: `${result.dropped_exceptions.length} one-off change(s) no longer fit the new times and were removed.`,
          });
        }
      } else {
        // "All": move the whole series by the same wall-clock amount the user moved this one.
        if ('start_at' in partial || 'end_at' in partial || 'timezone' in partial) {
          const delta = wallDeltaMinutes(occ, toLocalInput(pending.start_at, pending.timezone));
          const seriesLocal = toLocalInput(event.start_at, event.timezone);
          const shifted = new Date(Date.parse(`${seriesLocal}:00Z`) + delta * 60_000)
            .toISOString()
            .slice(0, 16);
          const start = fromLocalInput(shifted, pending.timezone) as string;
          partial.start_at = start;
          partial.end_at = new Date(
            Date.parse(start) + (Date.parse(pending.end_at) - Date.parse(pending.start_at)),
          ).toISOString();
        }
        const saved = await save({
          id: event.id,
          version: event.version,
          values: partial,
          idempotencyKey: newKey(),
        }).unwrap();
        finish(saved, 'All events changed');
      }
    } catch (caught) {
      fail(caught);
    }
  };

  const skipThis = async () => {
    if (!event || !occ) return;
    await cancelOcc({ id: event.id, version: event.version, occurrence: occ })
      .unwrap()
      .then((saved) => {
        toast({
          tone: 'success',
          text: `${dayLabel(keyDay(occ))} skipped. The rest of the series is unchanged.`,
        });
        onSaved(saved);
        onClose();
      }, fail);
  };

  const deleteAll = async () => {
    if (!event) return;
    setConfirmDelete(false);
    await remove({ id: event.id, version: event.version })
      .unwrap()
      .then(() => {
        toast({
          tone: 'info',
          text: `“${event.title}” moved to the Trash.`,
          action: { label: 'Undo', onClick: () => void undelete(event.id) },
        });
        onClose();
      }, fail);
  };

  const choice = choiceOf({ ...baseline, ...v });
  const exceptions = Object.entries(event?.exceptions ?? {}).sort(([a], [b]) => a.localeCompare(b));
  const firstKey = event ? toLocalInput(event.start_at, event.timezone) : '';
  const busy = saving.isLoading || moving.isLoading || splitting.isLoading;
  const timeOnly = pending
    ? changedFields(toValues(baseline), pending).every((k) => k === 'start_at' || k === 'end_at')
    : true;

  return (
    <aside className={styles.panel} aria-label={event ? `Event: ${event.title}` : 'New event'}>
      <div className={styles.panelTop}>
        <h2 className={styles.panelH}>
          {event ? (occ ? `${event.title} · ${dayLabel(keyDay(occ))}` : event.title) : 'New event'}
        </h2>
        <IconButton icon="x" label="Close" onClick={onClose} />
      </div>
      {problem ? (
        <Banner
          tone={problem.kind === 'conflict' ? 'warn' : 'error'}
          role="alert"
          title={problem.kind === 'conflict' ? 'This event was changed elsewhere.' : 'Not saved.'}
          action={
            problem.kind === 'conflict' ? (
              <Button size="small" icon="refresh-cw" onClick={reload}>
                Load the latest
              </Button>
            ) : undefined
          }
        >
          {problem.kind === 'conflict'
            ? 'Someone changed it since you opened it. Load the latest version, then redo your change.'
            : problem.fields?.map((f) => `${f.field}: ${f.problem}`).join('; ') || problem.message}
        </Banner>
      ) : null}
      <form className={styles.form} onSubmit={(e) => void submit(e)} noValidate>
        <Field label="Title" required error={errors.title?.message}>
          {({ inputId, describedBy, invalid }) => (
            <TextInput id={inputId} aria-describedby={describedBy} invalid={invalid} {...register('title')} />
          )}
        </Field>
        <PhraseBox zone={v.timezone || zone} onUse={useUnderstood} />
        <div className={styles.pair}>
          <Field label="Start" error={errors.start?.message}>
            {({ inputId, describedBy, invalid }) => (
              <TextInput
                id={inputId}
                type="datetime-local"
                aria-describedby={describedBy}
                invalid={invalid}
                {...register('start')}
              />
            )}
          </Field>
          <Field label="End" error={errors.end?.message}>
            {({ inputId, describedBy, invalid }) => (
              <TextInput
                id={inputId}
                type="datetime-local"
                aria-describedby={describedBy}
                invalid={invalid}
                {...register('end')}
              />
            )}
          </Field>
        </div>
        <label className={styles.small}>
          Time zone
          <select className={styles.select} {...register('timezone')}>
            {[...new Set([v.timezone, zone, ...COMMON_ZONES, ...zones])].filter(Boolean).map((z) => (
              <option key={z} value={z}>
                {z}
              </option>
            ))}
          </select>
        </label>
        {otherZone && values ? (
          <p className={styles.alsoShown}>
            In your time ({zone}): {dayLabel(dayOf(startUtc as number, zone))}{' '}
            {clock(startUtc as number, zone)}–{clock(Date.parse(values.end_at), zone)}{' '}
            {zoneName(startUtc as number, zone)}. The times above are in {v.timezone}.
          </p>
        ) : null}
        <Field label="Location">
          {({ inputId }) => <TextInput id={inputId} {...register('location')} />}
        </Field>
        <div className={styles.pair}>
          <label className={styles.small}>
            Repeat
            <select
              className={styles.select}
              value={v.custom ? 'custom' : v.freq}
              onChange={(e) => {
                const f = e.target.value as Frequency;
                setValue('custom', null, { shouldDirty: true });
                setValue('freq', f, { shouldDirty: true });
                if (f === 'weekly' && !(v.days ?? []).length && startUtc !== null) {
                  setValue('days', [
                    new Date(Date.parse(`${(v.start ?? '').slice(0, 10)}T00:00:00Z`)).getUTCDay(),
                  ]);
                }
              }}
            >
              {v.custom ? <option value="custom">Custom ({v.custom})</option> : null}
              <option value="none">Does not repeat</option>
              <option value="daily">Every day</option>
              <option value="weekdays">Every weekday (Mon–Fri)</option>
              <option value="weekly">Every week</option>
              <option value="monthly">Every month</option>
              <option value="yearly">Every year</option>
            </select>
          </label>
          {v.freq !== 'none' && !v.custom ? (
            <label className={styles.small}>
              Ends
              <select className={styles.select} {...register('endKind')}>
                <option value="never">Never</option>
                <option value="on">On a date</option>
                <option value="after">After a number of times</option>
              </select>
            </label>
          ) : null}
        </div>
        {v.freq === 'weekly' && !v.custom ? (
          <fieldset className={styles.weekdays}>
            <legend className={styles.small}>On</legend>
            {[1, 2, 3, 4, 5, 6, 0].map((d) => (
              <label key={d} className={(v.days ?? []).includes(d) ? styles.dayOn : styles.dayOff}>
                <input
                  type="checkbox"
                  checked={(v.days ?? []).includes(d)}
                  onChange={(e) =>
                    setValue(
                      'days',
                      e.target.checked ? [...(v.days ?? []), d] : (v.days ?? []).filter((x) => x !== d),
                      { shouldDirty: true },
                    )
                  }
                />
                {WEEKDAY_SHORT[d]}
              </label>
            ))}
          </fieldset>
        ) : null}
        {v.freq !== 'none' && !v.custom && v.endKind === 'on' ? (
          <Field label="Last date" error={errors.until?.message}>
            {({ inputId, invalid }) => (
              <TextInput id={inputId} type="date" invalid={invalid} {...register('until')} />
            )}
          </Field>
        ) : null}
        {v.freq !== 'none' && !v.custom && v.endKind === 'after' ? (
          <Field label="How many times" error={errors.count?.message}>
            {({ inputId, invalid }) => (
              <TextInput
                id={inputId}
                type="number"
                min={1}
                invalid={invalid}
                {...register('count', { valueAsNumber: true })}
              />
            )}
          </Field>
        ) : null}
        {v.freq !== 'none' ? (
          <p className={styles.muted}>
            {describeRule(choice, parseDayKey((v.start ?? '').slice(0, 10)) ?? undefined)}, in {v.timezone}’s
            local time (it stays at the same clock time when clocks change there).
          </p>
        ) : null}
        {previewClashes.length ? (
          <Banner
            tone="warn"
            icon="triangle-alert"
            title={`Clashes with ${previewClashes.map((o) => `${o.title} (${clock(Date.parse(o.start_at), zone)})`).join(', ')}.`}
          >
            You can still save.
          </Banner>
        ) : null}
        {clashes.length ? (
          <Banner tone="warn" icon="triangle-alert" title="Saved, with clashes.">
            {clashes.join('; ')}. Both stay on the calendar.
          </Banner>
        ) : null}
        <div className={styles.foot}>
          {event ? (
            <>
              {occ ? (
                <Button variant="ghost" icon="circle-x" onClick={() => void skipThis()}>
                  Skip this one
                </Button>
              ) : null}
              <Button
                variant="ghost"
                className={styles.danger}
                icon="trash-2"
                onClick={() => setConfirmDelete(true)}
              >
                {recurring ? 'Delete series' : 'Delete'}
              </Button>
            </>
          ) : null}
          <span className={styles.spacer} />
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" variant="primary" loading={busy} loadingText="Saving…">
            Save event
          </Button>
        </div>
      </form>
      {recurring && exceptions.length ? (
        <section className={styles.exceptions} aria-label="Exceptions in this series">
          <h3 className={styles.small}>Exceptions in this series</h3>
          <ul>
            {exceptions.map(([key, change]) => (
              <li key={key}>
                <span>
                  <strong>
                    {dayLabel(keyDay(key))} {key.slice(11)}
                  </strong>
                  <span className={styles.muted}>
                    {'cancelled' in change
                      ? 'Skipped'
                      : `Moved to ${dayLabel(dayOf(Date.parse(change.start_at), zone))} ${clock(Date.parse(change.start_at), zone)} (your time)`}
                  </span>
                </span>
                <Button
                  size="small"
                  variant="ghost"
                  onClick={() =>
                    event &&
                    void restoreOcc({ id: event.id, version: event.version, occurrence: key })
                      .unwrap()
                      .then((saved) => onSaved(saved), fail)
                  }
                >
                  Undo
                </Button>
              </li>
            ))}
          </ul>
        </section>
      ) : null}
      {pending && event && occ ? (
        <ScopeDialog
          open
          busy={busy}
          summary={`You changed ${changedFields(toValues(baseline), pending)
            .map((k) => k.replace('_at', '').replace('recurrence', 'repeat'))
            .join(', ')}.`}
          dayText={dayLabel(keyDay(occ))}
          onlyThisBlocked={timeOnly ? null : 'Only the time of a single event can change on its own.'}
          followingBlocked={
            occ === firstKey ? 'This is the first event, so this is the same as all events.' : null
          }
          onApply={(scope) => void applyScope(scope)}
          onClose={() => setPending(null)}
        />
      ) : null}
      {confirmDelete && event ? (
        <Dialog
          open
          title={recurring ? 'Delete the whole series?' : 'Delete this event?'}
          onClose={() => setConfirmDelete(false)}
          actions={
            <>
              <Button variant="ghost" onClick={() => setConfirmDelete(false)}>
                Keep it
              </Button>
              <Button variant="danger" onClick={() => void deleteAll()}>
                Move to Trash
              </Button>
            </>
          }
        >
          {recurring
            ? 'Every event in this series moves to the Trash. To remove one week only, use “Skip this one”.'
            : 'It moves to the Trash; you can undo.'}
        </Dialog>
      ) : null}
    </aside>
  );
}
