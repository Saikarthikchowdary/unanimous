import { useCallback, useEffect, useMemo, useState } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router';
import type { ApiProblem } from '../../api/problems';
import {
  useCountRecordsQuery,
  useListProjectsQuery,
  useListTasksInfiniteQuery,
  useSetTaskDoneMutation,
  useUndeleteRecordMutation,
} from '../../api/recordsApi';
import type { ListArgs, Task, TaskSort, TaskStatus } from '../../api/types';
import { Badge } from '../../components/Badge';
import { Button } from '../../components/Button';
import { Icon } from '../../components/Icon';
import { SkeletonRows } from '../../components/Panel';
import { Highlight } from '../../components/Highlight';
import { useToast } from '../../components/toast';
import { VirtualList } from '../../components/VirtualList';
import { timeAgo } from '../../lib/time';
import { friendlyDay, startOfDay } from '../../lib/tz';
import { useDebounced } from '../../lib/useDebounced';
import { useTimeZone } from '../../lib/useTimeZone';
import { Empty, ListError, NoResults, StaleBanner } from '../records/ListStates';
import { newKey } from '../records/useSaver';
import { TaskEditor } from './TaskEditor';
import { OPEN, PRIORITY_LABEL, PRIORITY_TONE, SORT_LABEL } from './taskLabels';
import styles from './TasksScreen.module.scss';

export type TaskView = 'open' | 'today' | 'overdue' | 'done' | 'all' | 'trash';
const VIEWS: { id: TaskView; label: string }[] = [
  { id: 'open', label: 'Open' },
  { id: 'today', label: 'Due today' },
  { id: 'overdue', label: 'Overdue' },
  { id: 'done', label: 'Done' },
  { id: 'all', label: 'All' },
  { id: 'trash', label: 'Trash' },
];
export const ROW_HEIGHT = 52;

/** The filters in the address bar, so a reload or a shared link keeps them. */
function useFilters() {
  const [params, setParams] = useSearchParams();
  const view = (params.get('view') as TaskView | null) ?? 'open';
  const sort = (params.get('sort') as TaskSort | null) ?? 'due';
  const project = params.get('project') ?? '';
  const q = params.get('q') ?? '';
  const set = (changes: Record<string, string>) =>
    setParams(
      (current) => {
        const next = new URLSearchParams(current);
        for (const [key, value] of Object.entries(changes)) {
          if (value) next.set(key, value);
          else next.delete(key);
        }
        return next;
      },
      { replace: true },
    );
  return { view, sort, project, q, set };
}

function argsFor(view: TaskView, sort: TaskSort, project: string, q: string, tz: string): ListArgs {
  const now = Date.now();
  const args: ListArgs = { sort, q: q.trim() || undefined, project_id: project || undefined };
  if (view === 'open') args.status = OPEN as TaskStatus;
  if (view === 'done') args.status = 'done';
  if (view === 'trash') args.trash = true;
  if (view === 'today') {
    args.status = OPEN as TaskStatus;
    args.due_after = startOfDay(now, tz);
    args.due_before = startOfDay(now, tz, 1);
  }
  if (view === 'overdue') {
    args.status = OPEN as TaskStatus;
    args.due_before = new Date(Math.floor(now / 60_000) * 60_000).toISOString();
  }
  return args;
}

/** The current time, refreshed every minute (so "overdue" stays right without reloading). */
function useNow() {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 60_000);
    return () => clearInterval(timer);
  }, []);
  return now;
}

export function TasksScreen() {
  const now = useNow();
  const { taskId } = useParams();
  const navigate = useNavigate();
  const tz = useTimeZone();
  const filters = useFilters();
  const query = useDebounced(filters.q, 250);
  const args = useMemo(
    () => argsFor(filters.view, filters.sort, filters.project, query, tz),
    [filters.view, filters.sort, filters.project, query, tz],
  );
  const list = useListTasksInfiniteQuery(args);
  const all = useCountRecordsQuery({ kind: 'tasks', args: {} });
  const open = useCountRecordsQuery({ kind: 'tasks', args: { status: OPEN as TaskStatus } });
  const projects = useListProjectsQuery();
  const projectName = useMemo(
    () => new Map((projects.data ?? []).map((p) => [p.id, p.name])),
    [projects.data],
  );
  const [setDone] = useSetTaskDoneMutation();
  const [undelete] = useUndeleteRecordMutation();
  const toast = useToast();

  const items = useMemo(() => list.data?.pages.flatMap((page) => page.items) ?? [], [list.data]);
  const total = list.data?.pages[0]?.total ?? items.length;
  const { hasNextPage, isFetchingNextPage, fetchNextPage } = list;
  const loadMore = useCallback(() => {
    if (hasNextPage && !isFetchingNextPage) void fetchNextPage();
  }, [hasNextPage, isFetchingNextPage, fetchNextPage]);

  const toggleDone = async (task: Task) => {
    const done = task.status !== 'done';
    try {
      await setDone({ id: task.id, version: task.version, done, idempotencyKey: newKey() }).unwrap();
    } catch (caught) {
      toast({ tone: 'error', text: (caught as ApiProblem).message });
    }
  };

  const restore = async (task: Task) => {
    try {
      await undelete({ kind: 'tasks', id: task.id }).unwrap();
      toast({ tone: 'success', text: `"${task.title}" is back.` });
    } catch (caught) {
      toast({ tone: 'error', text: (caught as ApiProblem).message });
    }
  };

  const trash = filters.view === 'trash';
  const filtered = Boolean(query.trim() || filters.project || !['open', 'all'].includes(filters.view));

  const row = (task: Task) => {
    if (trash) {
      return (
        <div className={styles.row}>
          <Icon name="list-checks" />
          <span className={styles.title}>
            <Highlight text={task.title} query={query} />
          </span>
          <span className={styles.muted}>
            Deleted {task.deleted_at ? timeAgo(Date.parse(task.deleted_at)) : ''}
          </span>
          <Button size="small" icon="rotate-ccw" onClick={() => void restore(task)}>
            Restore
          </Button>
        </div>
      );
    }
    const done = task.status === 'done';
    const overdue = !done && task.due_at !== null && Date.parse(task.due_at) < now;
    return (
      <div className={`${styles.row} ${task.id === taskId ? styles.selected : ''}`}>
        <input
          type="checkbox"
          className={styles.check}
          checked={done}
          aria-label={`Done: ${task.title}`}
          onChange={() => void toggleDone(task)}
        />
        <Link to={{ pathname: `/tasks/${task.id}`, search: window.location.search }} className={styles.link}>
          <span className={`${styles.title} ${done ? styles.done : ''}`}>
            <Highlight text={task.title} query={query} />
          </span>
          <span className={styles.project}>
            {task.project_id ? (projectName.get(task.project_id) ?? '') : ''}
          </span>
          <span className={`${styles.due} ${overdue ? styles.overdue : ''}`}>
            {task.due_at ? friendlyDay(task.due_at, tz, now) : '—'}
          </span>
          <span className={styles.priority}>
            <Badge tone={PRIORITY_TONE[task.priority]}>{PRIORITY_LABEL[task.priority]}</Badge>
          </span>
          <Icon name="chevron-right" />
        </Link>
      </div>
    );
  };

  let body;
  if (list.isLoading) body = <SkeletonRows rows={6} label="Loading tasks" />;
  else if (!list.data)
    body = (
      <ListError
        problem={list.error as ApiProblem | undefined}
        what="tasks"
        onRetry={() => void list.refetch()}
      />
    );
  else if (!items.length && filtered)
    body = (
      <NoResults query={query.trim()} onClear={() => filters.set({ q: '', project: '', view: 'all' })} />
    );
  else if (!items.length) {
    body = trash ? (
      <Empty title="The trash is empty" />
    ) : (
      <Empty
        title="No tasks yet"
        action={
          <Button variant="primary" icon="plus" onClick={() => void navigate('/tasks/new')}>
            New task
          </Button>
        }
      >
        Add one, or ask Lumi in Chat.
      </Empty>
    );
  } else {
    body = (
      <VirtualList
        items={items}
        rowHeight={ROW_HEIGHT}
        getKey={(t) => t.id}
        renderRow={row}
        label="Tasks"
        total={total}
        onEndReached={loadMore}
        footer={
          <p className={styles.footer}>
            Showing {items.length} of {total} ·{' '}
            {trash ? 'in the trash' : `sorted by ${SORT_LABEL[filters.sort].toLowerCase()}`}
            {isFetchingNextPage ? ' · loading more…' : ''}
          </p>
        }
      />
    );
  }

  return (
    <div className={`${styles.layout} ${taskId ? styles.withEditor : ''}`}>
      <section className={styles.listCol} aria-label="Task list">
        <div className={styles.head}>
          <div>
            <h2 className={styles.h}>Tasks</h2>
            <p className={styles.muted}>
              {all.data ?? '…'} tasks · {open.data ?? '…'} open
            </p>
          </div>
          <Button
            variant="primary"
            icon="plus"
            onClick={() => void navigate({ pathname: '/tasks/new', search: window.location.search })}
          >
            New task
          </Button>
        </div>
        <div className={styles.toolbar}>
          <label className={styles.search}>
            <Icon name="search" />
            <input
              type="search"
              placeholder="Search tasks…"
              aria-label="Search tasks"
              value={filters.q}
              onChange={(event) => filters.set({ q: event.target.value })}
            />
          </label>
          <div className={styles.chips} role="radiogroup" aria-label="Show">
            {VIEWS.map((v) => (
              <button
                key={v.id}
                type="button"
                role="radio"
                aria-checked={filters.view === v.id}
                className={filters.view === v.id ? styles.chipOn : styles.chip}
                onClick={() => filters.set({ view: v.id === 'open' ? '' : v.id })}
              >
                {v.label}
              </button>
            ))}
          </div>
          <select
            aria-label="Project"
            className={styles.select}
            value={filters.project}
            onChange={(e) => filters.set({ project: e.target.value })}
          >
            <option value="">Project: All</option>
            {(projects.data ?? []).map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
          <select
            aria-label="Sort"
            className={styles.select}
            value={filters.sort}
            onChange={(e) => filters.set({ sort: e.target.value === 'due' ? '' : e.target.value })}
          >
            {(Object.keys(SORT_LABEL) as TaskSort[]).map((s) => (
              <option key={s} value={s}>
                Sort: {SORT_LABEL[s]}
              </option>
            ))}
          </select>
        </div>
        {list.data && list.isError ? (
          <StaleBanner since={list.fulfilledTimeStamp ?? null} onRetry={() => void list.refetch()} />
        ) : null}
        {!trash && list.data && items.length ? (
          <div className={styles.columns} aria-hidden="true">
            <span />
            <span>Task</span>
            <span>Project</span>
            <span>Due</span>
            <span>Priority</span>
          </div>
        ) : null}
        <div className={styles.listBox}>{body}</div>
      </section>
      {taskId ? (
        <TaskEditor
          key={taskId}
          id={taskId === 'new' ? null : taskId}
          onClose={() => void navigate({ pathname: '/tasks', search: window.location.search })}
        />
      ) : null}
    </div>
  );
}
