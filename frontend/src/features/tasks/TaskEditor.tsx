import { useState } from 'react';
import { useForm, useWatch } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { z } from 'zod';
import { useNavigate } from 'react-router';
import type { ApiProblem } from '../../api/problems';
import {
  useDeleteRecordMutation,
  useGetTaskQuery,
  useListProjectsQuery,
  useUndeleteRecordMutation,
} from '../../api/recordsApi';
import type { Priority, Task, TaskStatus, TaskValues } from '../../api/types';
import { Banner } from '../../components/Banner';
import { Button, IconButton } from '../../components/Button';
import { Field, TextInput } from '../../components/Field';
import { SkeletonRows, StatePanel } from '../../components/Panel';
import { useToast } from '../../components/toast';
import { timeAgo } from '../../lib/time';
import { fromLocalInput, fullDateTime, toLocalInput } from '../../lib/tz';
import { useTimeZone } from '../../lib/useTimeZone';
import { ConflictDialog, type FieldSpec } from '../records/ConflictDialog';
import { SaveStatus } from '../records/SaveStatus';
import { useConflictLoader } from '../records/useConflict';
import { useSaver } from '../records/useSaver';
import { PRIORITY_LABEL, STATUS_LABEL } from './taskLabels';
import styles from './TaskEditor.module.scss';

export const NOTES_LIMIT = 2000;

const schema = z.object({
  title: z.string().trim().min(1, 'Give the task a title.').max(500, 'Keep the title under 500 characters.'),
  due: z
    .string()
    .refine(
      (v) => v === '' || /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(v),
      'Pick a date and time, or leave it empty.',
    ),
  project_id: z.string(),
  priority: z.enum(['low', 'normal', 'high', 'urgent']),
  status: z.enum(['todo', 'in_progress', 'done', 'cancelled']),
  notes: z.string().max(NOTES_LIMIT, `Notes are limited to ${NOTES_LIMIT} characters.`),
});
type Form = z.infer<typeof schema>;

const toForm = (task: Task | null, tz: string): Form => ({
  title: task?.title ?? '',
  due: toLocalInput(task?.due_at ?? null, tz),
  project_id: task?.project_id ?? '',
  priority: task?.priority ?? 'normal',
  status: task?.status ?? 'todo',
  notes: task?.notes ?? '',
});

const toValues = (form: Form, tz: string): TaskValues => ({
  title: form.title.trim(),
  due_at: form.due ? fromLocalInput(form.due, tz) : null,
  project_id: form.project_id || null,
  priority: form.priority as Priority,
  status: form.status as TaskStatus,
  notes: form.notes,
});

/** Only what changed is sent, so a change made elsewhere to another field is kept (the backend merges). */
function changed(before: Task, values: TaskValues): Partial<TaskValues> {
  const out: Partial<TaskValues> = {};
  for (const key of Object.keys(values) as (keyof TaskValues)[]) {
    const now = values[key];
    const was = key === 'due_at' && before.due_at ? new Date(before.due_at).toISOString() : before[key];
    if (JSON.stringify(now ?? null) !== JSON.stringify(was ?? null))
      (out as Record<string, unknown>)[key] = now;
  }
  return out;
}

export function TaskEditor({ id, onClose }: { id: string | null; onClose: () => void }) {
  const tz = useTimeZone();
  const task = useGetTaskQuery(id ?? '', { skip: !id });
  if (id && task.isLoading)
    return (
      <aside className={styles.panel}>
        <SkeletonRows rows={5} label="Loading task" />
      </aside>
    );
  if (id && !task.data) {
    const problem = task.error as ApiProblem | undefined;
    return (
      <aside className={styles.panel}>
        <StatePanel
          role="alert"
          illustration={problem?.kind === 'not_found' ? 'not-found' : 'error'}
          title={
            problem?.kind === 'not_found' ? 'This task is not there any more' : 'Could not load the task'
          }
          action={<Button onClick={onClose}>Close</Button>}
        >
          {problem?.message}
        </StatePanel>
      </aside>
    );
  }
  return <TaskForm key={id ?? 'new'} task={task.data ?? null} tz={tz} onClose={onClose} />;
}

const FIELDS: FieldSpec[] = [
  { name: 'title', label: 'Title' },
  { name: 'notes', label: 'Notes', text: true },
  { name: 'due_at', label: 'Due', show: (v) => (v ? new Date(String(v)).toLocaleString() : '(none)') },
  { name: 'priority', label: 'Priority' },
  { name: 'status', label: 'Status' },
  { name: 'project_id', label: 'Project' },
];

function TaskForm({ task, tz, onClose }: { task: Task | null; tz: string; onClose: () => void }) {
  const navigate = useNavigate();
  const toast = useToast();
  const projects = useListProjectsQuery();
  const saver = useSaver();
  const conflict = useConflictLoader('tasks');
  const [conflictOpen, setConflictOpen] = useState(false);
  const [combinedNote, setCombinedNote] = useState<number | null>(null);
  const [base, setBase] = useState<Task | null>(task);
  const [remove] = useDeleteRecordMutation();
  const [undelete] = useUndeleteRecordMutation();
  const {
    register,
    handleSubmit,
    formState: { errors, isDirty },
    reset,
    setError,
    control,
  } = useForm<Form>({
    resolver: zodResolver(schema),
    defaultValues: toForm(task, tz),
  });
  const notesLength = useWatch({ control, name: 'notes' }).length;

  const submit = async (form: Form) => {
    const values = toValues(form, tz);
    if (!base) {
      const result = await saver.save({ kind: 'tasks', values });
      if (result.ok) {
        toast({ tone: 'success', text: 'Task created.' });
        void navigate(
          { pathname: `/tasks/${result.record.id}`, search: window.location.search },
          { replace: true },
        );
      } else showProblem(result.problem);
      return;
    }
    const changes = changed(base, values);
    if (!Object.keys(changes).length) return;
    const result = await saver.save({ kind: 'tasks', id: base.id, version: base.version, values: changes });
    if (result.ok) {
      setCombinedNote(null);
      reset(toForm(result.record as Task, tz));
      setBase(result.record as Task);
    } else if (result.conflict) {
      await conflict.load(base.id, base.version, changes as Record<string, unknown>);
      setConflictOpen(true);
    } else showProblem(result.problem);
  };

  const showProblem = (problem: ApiProblem) => {
    if (problem.kind === 'validation' && problem.fields) {
      for (const f of problem.fields) {
        const name = (f.field === 'due_at' ? 'due' : f.field) as keyof Form;
        if (name in schema.shape) setError(name, { message: f.problem });
      }
    }
  };

  const keepMine = async () => {
    const info = conflict.info;
    if (!info || !base) return;
    const result = await saver.save({
      kind: 'tasks',
      id: base.id,
      version: info.theirs.version,
      values: info.mine as Partial<TaskValues>,
    });
    setConflictOpen(false);
    if (result.ok) {
      reset(toForm(result.record as Task, tz));
      setBase(result.record as Task);
      toast({ tone: 'success', text: 'Saved your version.' });
    }
  };

  const takeTheirs = () => {
    const theirs = conflict.info?.theirs as unknown as Task | undefined;
    if (theirs) {
      reset(toForm(theirs, tz));
      setBase(theirs);
    }
    saver.setState({ phase: 'idle' });
    setConflictOpen(false);
  };

  const combine = (values: Record<string, unknown>, linesToCheck: number) => {
    const theirs = conflict.info?.theirs as unknown as Task | undefined;
    if (!theirs) return;
    setBase(theirs);
    reset(toForm(theirs, tz));
    reset({ ...toForm({ ...theirs, ...values } as Task, tz) }, { keepDefaultValues: true });
    setCombinedNote(linesToCheck);
    saver.setState({ phase: 'idle' });
    setConflictOpen(false);
  };

  const deleteTask = async () => {
    if (!base) return;
    try {
      await remove({ kind: 'tasks', id: base.id, version: base.version }).unwrap();
      onClose();
      toast({
        tone: 'info',
        text: `"${base.title}" moved to the trash.`,
        action: { label: 'Undo', onClick: () => void undelete({ kind: 'tasks', id: base.id }) },
      });
    } catch (caught) {
      toast({ tone: 'error', text: (caught as ApiProblem).message });
    }
  };

  const busy = saver.state.phase === 'saving' || saver.state.phase === 'retrying';

  return (
    <aside className={styles.panel} aria-label={base ? 'Edit task' : 'New task'}>
      <div className={styles.top}>
        <h2 className={styles.h}>{base ? 'Edit task' : 'New task'}</h2>
        <div className={styles.topActions}>
          {base ? <IconButton icon="x" label="Close editor" onClick={onClose} /> : null}
        </div>
      </div>
      {combinedNote !== null ? (
        <Banner tone="info" title="Combined.">
          {combinedNote
            ? `Check the ${combinedNote} marked place${combinedNote > 1 ? 's' : ''} in the notes, then save.`
            : 'Check it, then save.'}
        </Banner>
      ) : null}
      <form className={styles.form} noValidate onSubmit={(event) => void handleSubmit(submit)(event)}>
        <fieldset disabled={busy} className={styles.fieldset}>
          <Field label="Title" required error={errors.title?.message}>
            {({ inputId, describedBy, invalid }) => (
              <TextInput
                id={inputId}
                aria-describedby={describedBy}
                invalid={invalid}
                autoFocus={!base}
                {...register('title')}
              />
            )}
          </Field>
          <Field label="Due" error={errors.due?.message} help={`In your time zone, ${tz}.`}>
            {({ inputId, describedBy, invalid }) => (
              <TextInput
                id={inputId}
                type="datetime-local"
                icon="calendar"
                aria-describedby={describedBy}
                invalid={invalid}
                {...register('due')}
              />
            )}
          </Field>
          <div className={styles.pair}>
            <label className={styles.small}>
              Project
              <select className={styles.select} {...register('project_id')}>
                <option value="">None</option>
                {(projects.data ?? []).map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
            </label>
            <label className={styles.small}>
              Priority
              <select className={styles.select} {...register('priority')}>
                {(Object.keys(PRIORITY_LABEL) as Priority[]).map((p) => (
                  <option key={p} value={p}>
                    {PRIORITY_LABEL[p]}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <label className={styles.small}>
            Status
            <select className={styles.select} {...register('status')}>
              {(Object.keys(STATUS_LABEL) as TaskStatus[]).map((s) => (
                <option key={s} value={s}>
                  {STATUS_LABEL[s]}
                </option>
              ))}
            </select>
          </label>
          <Field label="Notes" error={errors.notes?.message} help={`${notesLength} / ${NOTES_LIMIT}`}>
            {({ inputId, describedBy, invalid }) => (
              <textarea
                id={inputId}
                rows={5}
                placeholder="Add details…"
                aria-describedby={describedBy}
                aria-invalid={invalid || undefined}
                className={`${styles.textarea} ${invalid ? styles.invalid : ''}`}
                {...register('notes')}
              />
            )}
          </Field>
        </fieldset>
        <div className={styles.status}>
          <SaveStatus state={saver.state} dirty={isDirty} onRetry={() => void handleSubmit(submit)()} />
        </div>
        <div className={styles.foot}>
          <span className={styles.version}>
            {base ? (
              <>
                Version {base.version} · saved {timeAgo(Date.parse(base.updated_at))}
              </>
            ) : (
              'Not saved yet'
            )}
            {base?.due_at ? (
              <>
                <br />
                Due {fullDateTime(base.due_at, tz)}
              </>
            ) : null}
          </span>
          {base ? (
            <IconButton
              icon="trash-2"
              label="Move to trash"
              onClick={() => void deleteTask()}
              className={styles.danger}
            />
          ) : null}
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button
            type="submit"
            variant="primary"
            loading={busy}
            loadingText="Saving…"
            disabled={!!base && !isDirty}
          >
            Save
          </Button>
        </div>
      </form>
      <ConflictDialog
        open={conflictOpen}
        what="task"
        fields={FIELDS}
        info={conflict.info}
        busy={busy}
        onKeepMine={() => void keepMine()}
        onTakeTheirs={takeTheirs}
        onCombine={combine}
        onClose={() => setConflictOpen(false)}
      />
    </aside>
  );
}
