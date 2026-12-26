import { zodResolver } from '@hookform/resolvers/zod';
import { useRef, useState, type DragEvent } from 'react';
import { useForm } from 'react-hook-form';
import { z } from 'zod';
import { useListWorkspacesQuery } from '../../api/filesApi';
import {
  useCancelJobMutation,
  useCreateReminderMutation,
  useDeleteScheduleMutation,
  useGetBriefingScheduleQuery,
  useListJobKindsQuery,
  useListJobsQuery,
  useListNotificationsQuery,
  useListRemindersQuery,
  useListUploadsQuery,
  useSetBriefingMutation,
  useStopBriefingMutation,
  useUpdateReminderMutation,
  type ReminderInput,
} from '../../api/jobsApi';
import type { ApiProblem } from '../../api/problems';
import type { JobKind, Schedule } from '../../api/types';
import { useAppSelector } from '../../app/hooks';
import { Badge, Chip } from '../../components/Badge';
import { Button, IconButton } from '../../components/Button';
import { Dialog } from '../../components/Dialog';
import { Field } from '../../components/Field';
import { SkeletonRows } from '../../components/Panel';
import { useToast } from '../../components/toast';
import { buildRule, describeRule, NO_REPEAT, parseRule, type Frequency } from '../../lib/rrule';
import { fromLocalInput, fullDateTime, toLocalInput } from '../../lib/tz';
import { startUpload, type UploadController, type UploadView } from '../../lib/uploader';
import { useNow } from '../../lib/useNow';
import { useTimeZone } from '../../lib/useTimeZone';
import { ListError } from '../records/ListStates';
import { MISSED_RULE, missedWork, percent } from './jobLabels';
import styles from './Jobs.module.scss';

export function SchedulePage() {
  return (
    <div className={styles.grid}>
      <RemindersCard />
      <div className={styles.page}>
        <BriefingCard />
        <MissedCard />
      </div>
      <UploadsCard />
    </div>
  );
}

// ---------------- reminders ----------------

function missedRule(reminder: Schedule, kinds: JobKind[] | undefined): string | null {
  const kind = kinds?.find((k) => k.kind === reminder.kind);
  if (!kind) return null;
  return MISSED_RULE[reminder.rule ? kind.missed_repeating : kind.missed_once] ?? null;
}

function RemindersCard() {
  const toast = useToast();
  const zone = useTimeZone();
  const reminders = useListRemindersQuery();
  const kinds = useListJobKindsQuery();
  const [update] = useUpdateReminderMutation();
  const [remove] = useDeleteScheduleMutation();
  const [editing, setEditing] = useState<Schedule | 'new' | null>(null);

  const toggle = async (r: Schedule) => {
    await update({ id: r.id, changes: { enabled: !r.enabled } })
      .unwrap()
      .then(
        () =>
          toast({
            tone: 'success',
            text: r.enabled ? `"${r.title}" is paused.` : `"${r.title}" is on again.`,
          }),
        (p: ApiProblem) => toast({ tone: 'error', text: p.detail ?? p.message }),
      );
  };
  const del = async (r: Schedule) => {
    await remove(r.id)
      .unwrap()
      .then(
        () => toast({ tone: 'success', text: `"${r.title}" was deleted.` }),
        (p: ApiProblem) => toast({ tone: 'error', text: p.message }),
      );
  };

  const items = reminders.data ?? [];
  return (
    <section className={styles.card} aria-labelledby="reminders-h">
      <div className={styles.cardTop}>
        <h2 id="reminders-h" className={styles.cardH}>
          Reminders
        </h2>
        <Button size="small" icon="plus" onClick={() => setEditing('new')}>
          New reminder
        </Button>
      </div>
      {reminders.isLoading ? <SkeletonRows rows={3} label="Loading reminders" /> : null}
      {reminders.isError && !reminders.data ? (
        <ListError
          problem={reminders.error as ApiProblem}
          what="reminders"
          onRetry={() => void reminders.refetch()}
        />
      ) : null}
      {reminders.data && !items.length ? <p className={styles.muted}>No reminders yet.</p> : null}
      <ul className={styles.rows}>
        {items.map((r) => {
          const rule = missedRule(r, kinds.data);
          return (
            <li key={r.id} className={styles.row}>
              <div className={styles.rowMain}>
                <span className={styles.rowTitle}>{r.title}</span>
                <span className={styles.muted}>
                  {r.enabled && r.next_run_at
                    ? `Next: ${fullDateTime(r.next_run_at, r.timezone ?? zone)}`
                    : 'Paused'}
                  {r.rule ? ` · ${describeRule(parseRule(r.rule))}` : ''}
                  {r.floating ? ' · follows your time zone' : ''}
                </span>
                {r.note ? <span className={styles.muted}>{r.note}</span> : null}
              </div>
              <div className={styles.chips}>
                {rule ? <Chip title="What happens if the computer is off when it is due">{rule}</Chip> : null}
                <Button size="small" variant="ghost" onClick={() => void toggle(r)}>
                  {r.enabled ? 'Pause' : 'Turn on'}
                </Button>
                <IconButton icon="file-text" label={`Edit ${r.title}`} onClick={() => setEditing(r)} />
                <IconButton icon="trash-2" label={`Delete ${r.title}`} onClick={() => void del(r)} />
              </div>
            </li>
          );
        })}
      </ul>
      {editing ? (
        <ReminderEditor reminder={editing === 'new' ? null : editing} onClose={() => setEditing(null)} />
      ) : null}
    </section>
  );
}

const REPEATS: { value: Frequency; label: string }[] = [
  { value: 'none', label: 'Does not repeat' },
  { value: 'daily', label: 'Every day' },
  { value: 'weekdays', label: 'Every weekday' },
  { value: 'weekly', label: 'Every week' },
  { value: 'monthly', label: 'Every month' },
];

const reminderSchema = z.object({
  title: z.string().trim().min(1, 'Give it a title').max(300, 'At most 300 characters'),
  at: z.string().regex(/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/, 'Pick a date and time'),
  repeat: z.enum(['none', 'daily', 'weekdays', 'weekly', 'monthly', 'custom']),
  note: z.string().max(2000, 'At most 2000 characters'),
});
type ReminderForm = z.infer<typeof reminderSchema>;

function ReminderEditor({ reminder, onClose }: { reminder: Schedule | null; onClose: () => void }) {
  const toast = useToast();
  const zone = useTimeZone();
  const now = useNow();
  const [create, creating] = useCreateReminderMutation();
  const [update, updating] = useUpdateReminderMutation();
  const [serverError, setServerError] = useState<string | null>(null);
  const reminderZone = reminder?.timezone ?? zone;
  const current = reminder ? parseRule(reminder.rule) : NO_REPEAT;
  const startIso = reminder?.next_run_at ?? new Date(Math.ceil(now / 3_600_000) * 3_600_000).toISOString();
  const {
    register,
    handleSubmit,
    formState: { errors, dirtyFields },
  } = useForm<ReminderForm>({
    resolver: zodResolver(reminderSchema),
    defaultValues: {
      title: reminder?.title ?? '',
      at: toLocalInput(startIso, reminderZone),
      repeat: current.custom ? 'custom' : (current.freq as ReminderForm['repeat']),
      note: reminder?.note ?? '',
    },
  });

  const submit = async (form: ReminderForm) => {
    setServerError(null);
    const at = fromLocalInput(form.at, reminderZone);
    const repeat =
      form.repeat === 'custom' ? (reminder?.rule ?? null) : buildRule({ ...NO_REPEAT, freq: form.repeat });
    try {
      if (!reminder) {
        const body: ReminderInput = { title: form.title.trim(), at: at!, note: form.note };
        if (repeat) body.repeat = repeat;
        await create(body).unwrap();
        toast({ tone: 'success', text: `Reminder "${form.title.trim()}" is set.` });
      } else {
        const changes: Partial<ReminderInput> = {};
        if (dirtyFields.title) changes.title = form.title.trim();
        if (dirtyFields.at) changes.at = at!;
        if (dirtyFields.repeat) changes.repeat = repeat;
        if (dirtyFields.note) changes.note = form.note;
        if (!Object.keys(changes).length) return onClose();
        await update({ id: reminder.id, changes }).unwrap();
        toast({ tone: 'success', text: 'Reminder saved.' });
      }
      onClose();
    } catch (caught) {
      const p = caught as ApiProblem;
      setServerError(p.detail ?? p.message);
    }
  };

  return (
    <Dialog
      open
      title={reminder ? 'Edit reminder' : 'New reminder'}
      onClose={onClose}
      actions={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button
            variant="primary"
            type="submit"
            form="reminder-form"
            loading={creating.isLoading || updating.isLoading}
          >
            {reminder ? 'Save' : 'Set reminder'}
          </Button>
        </>
      }
    >
      <form
        id="reminder-form"
        className={styles.form}
        onSubmit={(e) => void handleSubmit(submit)(e)}
        noValidate
      >
        <Field label="Title" required error={errors.title?.message}>
          {({ inputId, describedBy, invalid }) => (
            <input
              id={inputId}
              className={styles.input}
              aria-describedby={describedBy}
              aria-invalid={invalid}
              {...register('title')}
            />
          )}
        </Field>
        <div className={styles.formRow}>
          <Field label="When" required error={errors.at?.message} help={`Times are in ${reminderZone}.`}>
            {({ inputId, describedBy, invalid }) => (
              <input
                id={inputId}
                type="datetime-local"
                className={styles.input}
                aria-describedby={describedBy}
                aria-invalid={invalid}
                {...register('at')}
              />
            )}
          </Field>
          <Field label="Repeat">
            {({ inputId }) => (
              <select id={inputId} className={styles.select} {...register('repeat')}>
                {REPEATS.map((r) => (
                  <option key={r.value} value={r.value}>
                    {r.label}
                  </option>
                ))}
                {current.custom ? <option value="custom">{describeRule(current)}</option> : null}
              </select>
            )}
          </Field>
        </div>
        <Field label="Note" error={errors.note?.message}>
          {({ inputId, describedBy }) => (
            <textarea
              id={inputId}
              className={styles.textarea}
              aria-describedby={describedBy}
              {...register('note')}
            />
          )}
        </Field>
        {serverError ? (
          <p className={styles.why} role="alert">
            {serverError}
          </p>
        ) : null}
      </form>
    </Dialog>
  );
}

// ---------------- daily briefing ----------------

function BriefingCard() {
  const toast = useToast();
  const zone = useTimeZone();
  const briefing = useGetBriefingScheduleQuery();
  const kinds = useListJobKindsQuery();
  const [setBriefing, saving] = useSetBriefingMutation();
  const [stop, stopping] = useStopBriefingMutation();
  const current = briefing.data ?? null;
  const [time, setTime] = useState<string | null>(null);
  const shownTime = time ?? (current?.start_local.slice(11, 16) || '07:30');
  const rule = kinds.data?.find((k) => k.kind === 'briefing.daily');

  const save = async () => {
    await setBriefing({ time: shownTime })
      .unwrap()
      .then(
        () => {
          setTime(null);
          toast({ tone: 'success', text: `The briefing will be waiting every day at ${shownTime}.` });
        },
        (p: ApiProblem) => toast({ tone: 'error', text: p.detail ?? p.message }),
      );
  };
  const off = async () => {
    await stop()
      .unwrap()
      .then(
        () => toast({ tone: 'success', text: 'No more daily briefing.' }),
        (p: ApiProblem) => toast({ tone: 'error', text: p.message }),
      );
  };

  return (
    <section className={styles.card} aria-labelledby="briefing-h">
      <div className={styles.cardTop}>
        <h2 id="briefing-h" className={styles.cardH}>
          Daily briefing
        </h2>
        {briefing.isSuccess ? (
          <Badge tone={current ? 'success' : 'neutral'}>{current ? 'On' : 'Off'}</Badge>
        ) : null}
      </div>
      {briefing.isLoading ? <SkeletonRows rows={2} label="Loading the briefing" /> : null}
      {briefing.isError ? (
        <ListError
          problem={briefing.error as ApiProblem}
          what="the briefing"
          onRetry={() => void briefing.refetch()}
        />
      ) : null}
      {briefing.isSuccess ? (
        <>
          <p>
            {current ? (
              <>
                Every day at {current.start_local.slice(11, 16)}{' '}
                {current.floating ? `(${current.zone_now}, follows you when travelling)` : current.timezone}.{' '}
                {current.last_run_at
                  ? `Last run ${fullDateTime(current.last_run_at, zone)}.`
                  : 'Not run yet.'}
              </>
            ) : (
              'No daily briefing. Turn it on to find a summary of your day waiting each morning.'
            )}
          </p>
          {rule ? (
            <p className={styles.muted}>
              If the computer was off: {MISSED_RULE[rule.missed_once]?.toLowerCase()}. {rule.why}
            </p>
          ) : null}
          <div className={styles.chips}>
            <label className={styles.check}>
              Time
              <input
                type="time"
                className={styles.input}
                value={shownTime}
                onChange={(e) => setTime(e.target.value)}
                aria-label="Briefing time"
              />
            </label>
            <Button size="small" variant="primary" loading={saving.isLoading} onClick={() => void save()}>
              {current ? 'Change time' : 'Turn on'}
            </Button>
            {current ? (
              <Button size="small" variant="ghost" loading={stopping.isLoading} onClick={() => void off()}>
                Turn off
              </Button>
            ) : null}
          </div>
        </>
      ) : null}
    </section>
  );
}

// ---------------- missed work ----------------

function MissedCard() {
  const zone = useTimeZone();
  const notes = useListNotificationsQuery();
  const jobs = useListJobsQuery({ limit: 200 });
  const items = missedWork(notes.data?.items ?? [], jobs.data?.items ?? [], zone);
  return (
    <section className={styles.card} aria-labelledby="missed-h">
      <h2 id="missed-h" className={styles.cardH}>
        Missed while off
      </h2>
      {notes.isLoading ? <SkeletonRows rows={2} label="Loading missed work" /> : null}
      {notes.isError ? <p className={styles.why}>Could not load what was missed.</p> : null}
      {notes.isSuccess && !items.length ? (
        <p className={styles.muted}>Nothing was missed. Everything ran on time.</p>
      ) : null}
      <ul className={styles.rows}>
        {items.slice(0, 20).map((m) => (
          <li key={m.key} className={`${styles.row} ${styles.warn}`}>
            {m.text}
          </li>
        ))}
      </ul>
    </section>
  );
}

// ---------------- uploads and imports ----------------

function UploadsCard() {
  const toast = useToast();
  const connection = useAppSelector((s) => s.connection);
  const workspaces = useListWorkspacesQuery();
  const recent = useListUploadsQuery();
  const jobs = useListJobsQuery({ limit: 200 });
  const [cancelJob] = useCancelJobMutation();
  const [views, setViews] = useState<UploadView[]>([]);
  const controllers = useRef(new Map<string, UploadController>());
  const fileInput = useRef<HTMLInputElement>(null);
  const [chosen, setChosen] = useState<string | null>(null);
  const [asCalendar, setAsCalendar] = useState(false);
  const [over, setOver] = useState(false);
  const usable = (workspaces.data ?? []).filter((w) => w.available);
  const workspace = chosen ?? usable[0]?.name ?? null;

  const add = (files: FileList | File[]) => {
    if (!workspace || !connection.origin) {
      toast({ tone: 'warn', text: 'Add an allowed folder in Files first: uploads are saved into one.' });
      return;
    }
    for (const file of Array.from(files)) {
      const onChange = (v: UploadView) => setViews((all) => all.map((x) => (x.key === v.key ? v : x)));
      const c = startUpload(
        { origin: connection.origin, token: connection.token },
        file,
        {
          workspace,
          action: asCalendar && file.name.toLowerCase().endsWith('.ics') ? 'import_calendar' : 'store',
        },
        onChange,
      );
      controllers.current.set(c.view().key, c);
      setViews((all) => [c.view(), ...all]);
    }
  };

  const onDrop = (e: DragEvent) => {
    e.preventDefault();
    setOver(false);
    if (e.dataTransfer.files.length) add(e.dataTransfer.files);
  };

  const local = new Set(views.map((v) => v.upload?.id).filter(Boolean));
  const earlier = (recent.data ?? []).filter((u) => !local.has(u.id)).slice(0, 8);
  const imports = (jobs.data?.items ?? []).filter(
    (j) => j.kind === 'import.calendar' && (j.status === 'running' || j.status === 'queued'),
  );

  return (
    <section className={`${styles.card} ${styles.wide}`} aria-labelledby="uploads-h">
      <div className={styles.cardTop}>
        <h2 id="uploads-h" className={styles.cardH}>
          Uploads and imports
        </h2>
        <div className={styles.chips}>
          {usable.length > 1 ? (
            <select
              className={styles.select}
              aria-label="Save uploads into"
              value={workspace ?? ''}
              onChange={(e) => setChosen(e.target.value)}
            >
              {usable.map((w) => (
                <option key={w.name} value={w.name}>
                  {w.name}
                </option>
              ))}
            </select>
          ) : null}
          <label className={styles.check}>
            <input type="checkbox" checked={asCalendar} onChange={(e) => setAsCalendar(e.target.checked)} />
            Import .ics files into the calendar
          </label>
          <Button size="small" icon="plus" onClick={() => fileInput.current?.click()} disabled={!workspace}>
            Add files
          </Button>
          <input
            ref={fileInput}
            type="file"
            multiple
            hidden
            aria-label="Files to upload"
            data-testid="upload-input"
            onChange={(e) => {
              if (e.target.files) add(e.target.files);
              e.target.value = '';
            }}
          />
        </div>
      </div>
      {workspaces.isSuccess && !workspace ? (
        <p className={styles.warn}>Uploads are saved into an allowed folder. Add one in Files first.</p>
      ) : null}
      <div
        className={`${styles.drop} ${over ? styles.dropOn : ''}`}
        onDragOver={(e) => {
          e.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={onDrop}
      >
        Drop files here{workspace ? ` to save them into ${workspace}` : ''}. Every file is checked before it
        is kept.
      </div>
      <ul className={styles.rows} aria-label="Uploads">
        {views.map((v) => (
          <UploadRow
            key={v.key}
            view={v}
            onPause={() => controllers.current.get(v.key)?.pause()}
            onResume={() => controllers.current.get(v.key)?.resume()}
            onCancel={() => void controllers.current.get(v.key)?.cancel()}
          />
        ))}
        {earlier.map((u) => (
          <li key={u.id} className={styles.row}>
            <div className={styles.rowMain}>
              <span className={styles.rowTitle}>{u.filename}</span>
              <span className={u.status === 'rejected' ? styles.why : styles.muted}>
                {u.status === 'stored'
                  ? `Saved in ${u.workspace}${u.stored_path ? ` as ${u.stored_path}` : ''}`
                  : u.status === 'rejected'
                    ? `Blocked: ${u.reason ?? 'refused by the safety check'}`
                    : u.status === 'receiving'
                      ? `Unfinished (${Math.round((u.received / Math.max(1, u.size)) * 100)}%). Add the same file again to send it anew.`
                      : u.status}
              </span>
            </div>
          </li>
        ))}
      </ul>
      {imports.map((j) => (
        <div key={j.id} className={styles.row}>
          <div className={styles.rowMain}>
            <span className={styles.rowTitle}>
              Importing {j.progress?.total ?? ''} events{percent(j) !== null ? ` · ${percent(j)}%` : ''}
            </span>
            <span className={styles.muted}>
              {j.progress?.message ?? (j.status === 'queued' ? 'Waiting to start' : 'Working…')}
            </span>
          </div>
          <Button
            size="small"
            variant="ghost"
            onClick={() =>
              void cancelJob(j.id)
                .unwrap()
                .then(
                  () =>
                    toast({
                      tone: 'success',
                      text: 'The import stops at its next step. Retry it from Jobs to go on.',
                    }),
                  (p: ApiProblem) => toast({ tone: 'error', text: p.message }),
                )
            }
          >
            Cancel import
          </Button>
        </div>
      ))}
    </section>
  );
}

function UploadRow({
  view,
  onPause,
  onResume,
  onCancel,
}: {
  view: UploadView;
  onPause: () => void;
  onResume: () => void;
  onCancel: () => void;
}) {
  const pct = view.size ? Math.round((view.sent / view.size) * 100) : 100;
  const status: Record<UploadView['phase'], string> = {
    starting: 'Starting',
    sending: `${pct}%`,
    paused: `Paused at ${pct}%`,
    checking: 'Safety check…',
    stored: 'Saved',
    rejected: 'Blocked',
    cancelled: 'Cancelled',
  };
  const active = view.phase === 'starting' || view.phase === 'sending' || view.phase === 'paused';
  return (
    <li className={styles.row} aria-label={`Upload ${view.filename}`}>
      <div className={styles.rowMain}>
        <span className={styles.rowTitle}>{view.filename}</span>
        {view.phase === 'rejected' ? (
          <span className={styles.why}>Blocked: {view.reason ?? 'refused by the safety check'}</span>
        ) : view.reason ? (
          <span className={styles.warn}>{view.reason}</span>
        ) : view.phase === 'stored' && view.upload?.stored_path ? (
          <span className={styles.muted}>Saved as {view.upload.stored_path}</span>
        ) : null}
        {active ? (
          <div className={styles.progress}>
            <div
              className={styles.bar}
              role="progressbar"
              aria-label={`${view.filename} upload`}
              aria-valuenow={pct}
              aria-valuemin={0}
              aria-valuemax={100}
            >
              <span style={{ width: `${pct}%` }} />
            </div>
          </div>
        ) : null}
      </div>
      <span className={styles.muted} role="status">
        {status[view.phase]}
      </span>
      {view.phase === 'sending' || view.phase === 'starting' ? (
        <Button size="small" variant="ghost" onClick={onPause}>
          Pause
        </Button>
      ) : null}
      {view.phase === 'paused' ? (
        <Button size="small" onClick={onResume}>
          Resume
        </Button>
      ) : null}
      {active ? <IconButton icon="x" label={`Cancel upload ${view.filename}`} onClick={onCancel} /> : null}
    </li>
  );
}
