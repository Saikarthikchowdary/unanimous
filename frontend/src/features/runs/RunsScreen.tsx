/** Runs: every run of the multi-step assistants, newest first. */
import { Link } from 'react-router';
import type { ApiProblem } from '../../api/problems';
import { useListRunsQuery } from '../../api/workflowsApi';
import { Badge } from '../../components/Badge';
import { SkeletonRows, StatePanel } from '../../components/Panel';
import { formatUsdExact } from '../../lib/money';
import { ListError } from '../records/ListStates';
import { KIND_LABEL, STATUS_WORDS, runTitle, shortId } from './runWords';
import styles from './Runs.module.scss';

export function RunsScreen() {
  const runs = useListRunsQuery();
  if (runs.isLoading) return <SkeletonRows rows={5} label="Loading runs" />;
  if (runs.isError) {
    return (
      <ListError problem={runs.error as ApiProblem} what="the runs" onRetry={() => void runs.refetch()} />
    );
  }
  const list = runs.data ?? [];
  return (
    <div className={styles.page}>
      <header className={styles.head}>
        <div>
          <h1>Runs</h1>
          <p className={styles.muted}>
            What the meeting, presentation and email assistants did, step by step
          </p>
        </div>
      </header>
      {!list.length ? (
        <StatePanel illustration="empty-list" title="No runs yet">
          Start one from Assistants: meeting notes, a presentation or an email draft.
        </StatePanel>
      ) : (
        <section className={styles.card}>
          <table className={styles.table} aria-label="Runs">
            <thead>
              <tr>
                <th>Run</th>
                <th>Assistant</th>
                <th>Status</th>
                <th>Started</th>
                <th>Cost</th>
              </tr>
            </thead>
            <tbody>
              {list.map((run) => {
                const [words, tone] = STATUS_WORDS[run.status];
                return (
                  <tr key={run.id}>
                    <td>
                      <Link to={`/runs/${run.id}`}>
                        #{shortId(run.id)} · {runTitle(run)}
                      </Link>
                      {run.mode !== 'new' ? (
                        <span className={styles.muted}> ({run.mode === 'replay' ? 'replay' : 'branch'})</span>
                      ) : null}
                    </td>
                    <td>{KIND_LABEL[run.kind]}</td>
                    <td>
                      <Badge tone={tone}>{words}</Badge>
                    </td>
                    <td className={styles.muted}>
                      {(run.started_at ?? run.created_at).slice(0, 16).replace('T', ' ')}
                    </td>
                    <td>{run.progress?.cost_usd ? formatUsdExact(run.progress.cost_usd) : '—'}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </section>
      )}
    </div>
  );
}
