/** Two runs side by side: the changed lines marked, time and cost, and step by step. */
import { Link, useParams } from 'react-router';
import type { ApiProblem } from '../../api/problems';
import { useCompareRunsQuery, useGetRunQuery, useGetRunStepsQuery } from '../../api/workflowsApi';
import { Badge } from '../../components/Badge';
import { SkeletonRows } from '../../components/Panel';
import { formatUsdExact } from '../../lib/money';
import { ListError } from '../records/ListStates';
import { runSeconds, shortId } from './runWords';
import { buildTimeline, compareTimelines, formatDuration, type CompareRow } from './timeline';
import styles from './Runs.module.scss';

const RESULT: Record<CompareRow['result'], [string, 'success' | 'warn' | 'info' | 'neutral' | 'error']> = {
  same: ['Same', 'success'],
  changed: ['Changed', 'warn'],
  only_second: ['New', 'info'],
  only_first: ['Not run again', 'neutral'],
  reused: ['Reused', 'neutral'],
};

const SECTION: Record<string, string> = {
  summary: 'Summary',
  decisions: 'Decisions',
  actions: 'Actions',
  topics: 'Topics',
};

function cell(row: CompareRow['first']): string {
  if (!row) return '—';
  if (row.status === 'failed') return row.note?.includes('time') ? 'time-out' : 'failed';
  if (row.status === 'stopped') return 'stopped';
  if (row.status === 'partial') return `${formatDuration(row.durationMs)} (partly failed)`;
  return formatDuration(row.durationMs) || 'done';
}

export function CompareView() {
  const { runId = '', otherId = '' } = useParams();
  const compare = useCompareRunsQuery({ first: runId, second: otherId });
  const first = useGetRunQuery(runId);
  const second = useGetRunQuery(otherId);
  const firstSteps = useGetRunStepsQuery(runId);
  const secondSteps = useGetRunStepsQuery(otherId);
  if (compare.isLoading || first.isLoading || second.isLoading)
    return <SkeletonRows rows={6} label="Comparing" />;
  if (compare.isError || !first.data || !second.data) {
    return (
      <ListError
        problem={compare.error as ApiProblem}
        what="the comparison"
        onRetry={() => void compare.refetch()}
      />
    );
  }
  const c = compare.data!;
  const a = first.data;
  const b = second.data;
  const sections = Object.entries(c.sections);
  const changed = sections.reduce((n, [, s]) => n + Math.min(s.only_first.length, s.only_second.length), 0);
  const added = sections.reduce((n, [, s]) => n + Math.max(0, s.only_second.length - s.only_first.length), 0);
  const removed = sections.reduce(
    (n, [, s]) => n + Math.max(0, s.only_first.length - s.only_second.length),
    0,
  );
  const steps = compareTimelines(
    buildTimeline(a, firstSteps.data ?? []),
    buildTimeline(b, secondSteps.data ?? []),
    b.parent_run_id === a.id,
  );
  const side = (which: 'first' | 'second') => {
    const run = which === 'first' ? a : b;
    const info = c[which];
    return (
      <section
        className={styles.card}
        aria-label={`${which === 'first' ? 'Original' : 'Other'} run #${shortId(run.id)}`}
      >
        <div className={styles.cardTop}>
          <span className={styles.cardH}>
            {which === 'first'
              ? 'Original'
              : run.mode === 'new'
                ? 'Run'
                : run.mode === 'replay'
                  ? 'Replay'
                  : 'Branch'}{' '}
            #{shortId(run.id)}
            {info.label && which === 'second' ? ` (${info.label})` : ''}
          </span>
          <span className={styles.muted}>model {info.variant?.model ?? 'the default'}</span>
        </div>
        {sections.map(([name, s]) => (
          <div key={name}>
            <span className={styles.muted}>{SECTION[name] ?? name}</span>
            <ul className={styles.lines}>
              {s.both.map((line) => (
                <li key={`b-${line}`}>{line}</li>
              ))}
              {(which === 'first' ? s.only_first : s.only_second).map((line) => (
                <li key={`o-${line}`} className={which === 'first' ? styles.removed : styles.added}>
                  <span className={styles.muted}>{which === 'first' ? 'only here: ' : 'new: '}</span>
                  {line}
                </li>
              ))}
            </ul>
          </div>
        ))}
        {info.issues.length ? <p className={styles.muted}>Missing: {info.issues.join(' · ')}</p> : null}
        <Badge tone={info.status === 'succeeded' ? 'success' : info.status === 'failed' ? 'error' : 'warn'}>
          {info.status}
        </Badge>
      </section>
    );
  };
  const secs = (run: typeof a) => {
    const s = runSeconds(run);
    return s === null ? '—' : `${s.toFixed(1)} s`;
  };
  return (
    <div className={styles.page}>
      <header className={styles.head}>
        <div>
          <h1>Compare runs</h1>
          <p className={styles.muted}>
            Run #{shortId(a.id)} and #{shortId(b.id)}, side by side
          </p>
        </div>
        <Link to={`/runs/${a.id}`}>Back to the run</Link>
      </header>
      <div className={styles.versus}>
        {side('first')}
        {side('second')}
      </div>
      <section className={styles.card} aria-label="Time, cost and differences">
        <dl className={styles.facts}>
          <div>
            <dt>Time</dt>
            <dd>
              {secs(a)} → {secs(b)}
            </dd>
          </div>
          <div>
            <dt>Cost</dt>
            <dd>
              {formatUsdExact(c.first.cost_usd ?? '0')} → {formatUsdExact(c.second.cost_usd ?? '0')}
            </dd>
          </div>
          <div>
            <dt>Differences</dt>
            <dd>
              {c.identical
                ? 'none: the results are the same'
                : `${changed} changed, ${added} new, ${removed} gone`}
            </dd>
          </div>
        </dl>
        {!b.apply ? (
          <p className={styles.muted}>
            The {b.mode} is a preview: nothing of it was saved. To keep its result, replay it from the same
            step with “Save its result” ticked.
          </p>
        ) : null}
      </section>
      <section className={styles.card}>
        <table className={styles.table} aria-label="Step by step">
          <thead>
            <tr>
              <th>Step</th>
              <th>#{shortId(a.id)}</th>
              <th>#{shortId(b.id)}</th>
              <th>Result</th>
            </tr>
          </thead>
          <tbody>
            {steps.map((row, i) => (
              <tr key={i}>
                <td>{row.label}</td>
                <td>{cell(row.first)}</td>
                <td>{row.result === 'reused' ? 'reused' : cell(row.second)}</td>
                <td>
                  <Badge tone={RESULT[row.result][1]}>{RESULT[row.result][0]}</Badge>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </div>
  );
}
