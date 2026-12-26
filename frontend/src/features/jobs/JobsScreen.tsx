import { useState } from 'react';
import { NavLink, Outlet } from 'react-router';
import {
  useCancelJobMutation,
  useGetActivityQuery,
  useGetJobQuery,
  useListJobKindsQuery,
  useListJobsQuery,
  useRetryJobMutation,
  useSetKindPausedMutation,
} from '../../api/jobsApi';
import type { ApiProblem } from '../../api/problems';
import type { Job, JobKind } from '../../api/types';
import { Badge } from '../../components/Badge';
import { Button } from '../../components/Button';
import { Dialog } from '../../components/Dialog';
import { SkeletonRows, StatePanel } from '../../components/Panel';
import { useToast } from '../../components/toast';
import { fullDateTime, startOfDay } from '../../lib/tz';
import { useNow } from '../../lib/useNow';
import { useTimeZone } from '../../lib/useTimeZone';
import { ListError, StaleBanner } from '../records/ListStates';
import {
  canCancel,
  canRetry,
  duration,
  inTab,
  isRetrying,
  jobSubline,
  kindName,
  percent,
  priorityLabel,
  statusLabel,
  TABS,
  timeLeft,
  type JobTab,
} from './jobLabels';
import styles from './Jobs.module.scss';
import { useFeed, type FeedState } from './useFeed';

/** /jobs and /jobs/schedule share the header and the live feed. */
export function JobsLayout() {
  const feed = useFeed();
  return (
    <div className={styles.page}>
      <header className={styles.head}>
        <div>
          <h1>Jobs</h1>
          <p className={styles.muted}>Background work. You can keep using Lumi while it runs.</p>
        </div>
        <FeedBadge state={feed} />
      </header>
      <nav className={styles.subnav} aria-label="Jobs pages">
        <NavLink end to="/jobs" className={({ isActive }) => (isActive ? styles.subOn : styles.sub)}>
          Queue
        </NavLink>
        <NavLink to="/jobs/schedule" className={({ isActive }) => (isActive ? styles.subOn : styles.sub)}>
          Reminders, briefing &amp; uploads
        </NavLink>
      </nav>
      <Outlet />
    </div>
  );
}

function FeedBadge({ state }: { state: FeedState }) {
  if (state === 'live') return <Badge tone="success">Live updates on</Badge>;
  if (state === 'reconnecting') return <Badge tone="warn">Live updates lost · reconnecting</Badge>;
  return <Badge tone="neutral">Connecting to live updates</Badge>;
}

export function JobsScreen() {
  const toast = useToast();
  const zone = useTimeZone();
  const now = useNow(1_000);
  const [tab, setTab] = useState<JobTab>('all');
  const [open, setOpen] = useState<number | null>(null);
  const jobs = useListJobsQuery({ limit: 200 });
  const kinds = useListJobKindsQuery();
  const activity = useGetActivityQuery();
  const [cancel] = useCancelJobMutation();
  const [retry] = useRetryJobMutation();
  const [setPaused, pausing] = useSetKindPausedMutation();

  const all = jobs.data?.items ?? [];
  const shown = all.filter((j) => inTab(j, tab));
  const allPaused = Boolean(kinds.data?.length) && kinds.data!.every((k) => k.paused);

  const togglePause = async () => {
    const list = kinds.data ?? [];
    try {
      for (const k of list)
        if (k.paused !== !allPaused) await setPaused({ kind: k.kind, paused: !allPaused }).unwrap();
      toast({
        tone: 'success',
        text: allPaused
          ? 'New jobs can start again.'
          : 'New jobs wait. Running ones finish what they are doing.',
      });
    } catch (caught) {
      toast({ tone: 'error', text: (caught as ApiProblem).message });
    }
  };

  const act = async (job: Job, what: 'cancel' | 'retry') => {
    try {
      const after = await (what === 'cancel' ? cancel(job.id) : retry(job.id)).unwrap();
      toast({
        tone: 'success',
        text:
          what === 'retry'
            ? `Job #${job.id} will be tried again.`
            : after.status === 'running'
              ? `Job #${job.id} stops at its next step.`
              : `Job #${job.id} was cancelled.`,
      });
    } catch (caught) {
      toast({ tone: 'error', text: (caught as ApiProblem).message });
    }
  };

  if (jobs.isLoading) return <SkeletonRows rows={6} label="Loading background jobs" />;
  if (jobs.isError && !jobs.data) {
    return (
      <ListError
        problem={jobs.error as ApiProblem}
        what="background jobs"
        onRetry={() => void jobs.refetch()}
      />
    );
  }

  const counts = activity.data?.jobs.counts;
  const today = Date.parse(startOfDay(now, zone));
  const finishedToday = all.filter(
    (j) => j.status === 'succeeded' && j.finished_at && Date.parse(j.finished_at) >= today,
  ).length;
  const retrying = all.filter(isRetrying).length;

  return (
    <>
      {jobs.isError ? (
        <StaleBanner since={jobs.fulfilledTimeStamp ?? null} onRetry={() => void jobs.refetch()} />
      ) : null}
      <div className={styles.stats}>
        <Stat label="Running" value={counts?.running ?? all.filter((j) => j.status === 'running').length}>
          {activity.data
            ? `${activity.data.jobs.counts.running} of ${activity.data.workers.limit} allowed`
            : ''}
        </Stat>
        <Stat label="Waiting" value={counts?.queued ?? all.filter((j) => j.status === 'queued').length}>
          {counts ? `${counts.due} ready · ${counts.waiting} not due yet` : ''}
        </Stat>
        <Stat
          label="Failed"
          value={retrying + (counts?.dead ?? all.filter((j) => j.status === 'dead').length)}
        >
          {`${retrying} retrying · ${counts?.dead ?? 0} gave up`}
        </Stat>
        <Stat label="Finished today" value={finishedToday} />
        <div className={styles.pauseBox}>
          <Button
            icon={allPaused ? 'arrow-right' : 'clock'}
            loading={pausing.isLoading}
            onClick={() => void togglePause()}
            disabled={!kinds.data?.length}
          >
            {allPaused ? 'Let new jobs start' : 'Pause new jobs'}
          </Button>
          {allPaused ? <span className={styles.muted}>New jobs wait until you let them start.</span> : null}
        </div>
      </div>

      <div className={styles.card}>
        <div role="tablist" aria-label="Which jobs" className={styles.tabs}>
          {TABS.map((t) => {
            const n = all.filter((j) => inTab(j, t.id)).length;
            return (
              <button
                key={t.id}
                type="button"
                role="tab"
                aria-selected={tab === t.id}
                className={tab === t.id ? styles.tabOn : styles.tab}
                onClick={() => setTab(t.id)}
              >
                {t.label} <span className={styles.count}>{n}</span>
              </button>
            );
          })}
        </div>
        {shown.length === 0 ? (
          <StatePanel
            illustration="empty-list"
            title={tab === 'all' ? 'No background work yet' : 'Nothing here'}
          >
            {tab === 'dead'
              ? 'No job has given up. Jobs that fail every try end up here, with the reason.'
              : 'Reminders, imports and uploads show up here while they run.'}
          </StatePanel>
        ) : (
          <table className={styles.table} aria-label="Background jobs">
            <thead>
              <tr>
                <th scope="col">Job #</th>
                <th scope="col">What</th>
                <th scope="col">Priority</th>
                <th scope="col">Status</th>
                <th scope="col">Progress</th>
                <th scope="col">Tries</th>
                <th scope="col">
                  <span className={styles.srOnly}>Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {shown.map((job) => (
                <JobRow
                  key={job.id}
                  job={job}
                  kinds={kinds.data}
                  now={now}
                  onOpen={() => setOpen(job.id)}
                  onCancel={() => void act(job, 'cancel')}
                  onRetry={() => void act(job, 'retry')}
                />
              ))}
            </tbody>
          </table>
        )}
      </div>
      {open !== null ? <JobDetail id={open} kinds={kinds.data} onClose={() => setOpen(null)} /> : null}
    </>
  );
}

function Stat({ label, value, children }: { label: string; value: number; children?: string }) {
  return (
    <div className={styles.stat}>
      <span className={styles.statLabel}>{label}</span>
      <span className={styles.statValue}>{value}</span>
      {children ? <span className={styles.muted}>{children}</span> : null}
    </div>
  );
}

function JobRow({
  job,
  kinds,
  now,
  onOpen,
  onCancel,
  onRetry,
}: {
  job: Job;
  kinds: JobKind[] | undefined;
  now: number;
  onOpen: () => void;
  onCancel: () => void;
  onRetry: () => void;
}) {
  const status = statusLabel(job);
  const pct = percent(job);
  const left = timeLeft(job, now);
  const sub = jobSubline(job, now);
  const why = job.status === 'dead' || isRetrying(job) ? job.last_error : null;
  return (
    <tr>
      <td className={styles.mono}>#{job.id}</td>
      <td>
        <button type="button" className={styles.what} onClick={onOpen}>
          {kindName(job.kind, kinds)}
        </button>
        {sub ? <span className={styles.sub}>{sub}</span> : null}
        {why ? <span className={styles.why}>Why: {why}</span> : null}
      </td>
      <td>
        <span className={styles[`p${priorityLabel(job.priority)}`]}>{priorityLabel(job.priority)}</span>
      </td>
      <td>
        <Badge tone={status.tone}>{status.text}</Badge>
      </td>
      <td>
        {pct === null ? (
          <span className={styles.muted}>{job.status === 'running' ? 'working…' : '—'}</span>
        ) : (
          <div className={styles.progress}>
            <div
              className={styles.bar}
              role="progressbar"
              aria-label={`Job ${job.id} progress`}
              aria-valuenow={pct}
              aria-valuemin={0}
              aria-valuemax={100}
            >
              <span style={{ width: `${pct}%` }} />
            </div>
            <span className={styles.pct}>{pct}%</span>
          </div>
        )}
        {left ? <span className={styles.sub}>{left}</span> : null}
      </td>
      <td>
        {job.attempts} of {job.max_attempts}
      </td>
      <td className={styles.actionsCell}>
        {canCancel(job) ? (
          <Button size="small" variant="ghost" onClick={onCancel} aria-label={`Cancel job ${job.id}`}>
            Cancel
          </Button>
        ) : null}
        {canRetry(job) ? (
          <Button size="small" icon="rotate-ccw" onClick={onRetry} aria-label={`Retry job ${job.id}`}>
            Retry
          </Button>
        ) : null}
      </td>
    </tr>
  );
}

function JobDetail({
  id,
  kinds,
  onClose,
}: {
  id: number;
  kinds: JobKind[] | undefined;
  onClose: () => void;
}) {
  const zone = useTimeZone();
  const job = useGetJobQuery(id);
  const kind = kinds?.find((k) => k.kind === job.data?.kind);
  return (
    <Dialog open title={`Job #${id}`} onClose={onClose} actions={<Button onClick={onClose}>Close</Button>}>
      {job.isLoading ? <SkeletonRows rows={3} label="Loading the job" /> : null}
      {job.isError ? <p className={styles.why}>{(job.error as ApiProblem).message}</p> : null}
      {job.data ? (
        <div className={styles.detail}>
          <p>
            <strong>{kindName(job.data.kind, kinds)}</strong> · {priorityLabel(job.data.priority)} priority ·{' '}
            {statusLabel(job.data).text}
          </p>
          {job.data.note ? <p>{job.data.note}</p> : null}
          {job.data.last_error ? <p className={styles.why}>Last error: {job.data.last_error}</p> : null}
          {kind ? (
            <p className={styles.muted}>
              If it is missed while the computer is off: {kind.missed_once.replace('_', ' ')}. {kind.why}
            </p>
          ) : null}
          <h3 className={styles.h3}>Tries</h3>
          {job.data.attempt_log?.length ? (
            <ol className={styles.attempts}>
              {job.data.attempt_log.map((a) => (
                <li key={a.attempt}>
                  Try {a.attempt}: {fullDateTime(a.started_at, zone)} · {a.outcome ?? 'running'}
                  {a.duration_ms !== null ? ` · ${duration(a.duration_ms)}` : ''}
                  {a.error ? <span className={styles.why}> — {a.error}</span> : null}
                </li>
              ))}
            </ol>
          ) : (
            <p className={styles.muted}>Not tried yet.</p>
          )}
        </div>
      ) : null}
    </Dialog>
  );
}
