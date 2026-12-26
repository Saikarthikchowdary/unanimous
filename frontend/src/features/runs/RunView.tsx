/**
 * One run as a timeline, with what you can do about it:
 *
 *   Resume       a failed or stopped run carries on from its last saved step (nothing done twice);
 *   Replay       run again from the chosen step, as a new run, optionally with another model;
 *                a preview that changes nothing unless you ask to save its result;
 *   Branch       the same, but with part of the state changed first (edited as JSON);
 *   Compare      any two runs of the same thread side by side.
 */
import { useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router';
import { useListModelsQuery } from '../../api/llmApi';
import type { ApiProblem } from '../../api/problems';
import type { Run, RunStep } from '../../api/types';
import {
  useBranchRunMutation,
  useCancelRunMutation,
  useGetRunQuery,
  useGetRunStateQuery,
  useGetRunStepsQuery,
  useListRunsQuery,
  useReplayRunMutation,
  useResumeRunMutation,
} from '../../api/workflowsApi';
import { Badge } from '../../components/Badge';
import { Banner } from '../../components/Banner';
import { Button } from '../../components/Button';
import { Dialog } from '../../components/Dialog';
import { SkeletonRows } from '../../components/Panel';
import { useToast } from '../../components/toast';
import { formatUsdExact } from '../../lib/money';
import { ListError } from '../records/ListStates';
import { KIND_LABEL, STATUS_WORDS, inputPreview, runTitle, shortId } from './runWords';
import { buildTimeline, formatDuration, type TimelineRow } from './timeline';
import styles from './Runs.module.scss';

const ROW_STATUS: Record<TimelineRow['status'], [string, 'success' | 'warn' | 'error' | 'info' | 'neutral']> =
  {
    done: ['Done', 'success'],
    partial: ['Partly failed', 'warn'],
    failed: ['Failed', 'error'],
    running: ['Running', 'info'],
    stopped: ['Stopped', 'neutral'],
    waiting: ['Waiting', 'neutral'],
  };

function StepButton({
  row,
  selected,
  onSelect,
  label,
  status,
  meta,
}: {
  row: TimelineRow;
  selected: boolean;
  onSelect: () => void;
  label: string;
  status: TimelineRow['status'];
  meta: string;
}) {
  const [words, tone] = ROW_STATUS[status];
  return (
    <button
      type="button"
      className={`${styles.step} ${styles[status] ?? ''} ${selected ? styles.stepOn : ''}`}
      aria-pressed={selected}
      onClick={onSelect}
      disabled={row.status === 'waiting'}
    >
      <span>
        <span className={styles.stepName}>{label}</span>
        {meta ? <span className={styles.stepMeta}>{meta}</span> : null}
      </span>
      <Badge tone={tone}>{words}</Badge>
    </button>
  );
}

function Timeline({
  rows,
  selected,
  onSelect,
}: {
  rows: TimelineRow[];
  selected: string | null;
  onSelect: (k: string) => void;
}) {
  return (
    <ol className={styles.timeline} aria-label="Steps">
      {rows.map((row) => {
        if (!row.parts) {
          return (
            <li key={row.key}>
              <StepButton
                row={row}
                selected={selected === row.key}
                onSelect={() => onSelect(row.key)}
                label={row.label}
                status={row.status}
                meta={[formatDuration(row.durationMs), row.note ?? ''].filter(Boolean).join(' · ')}
              />
            </li>
          );
        }
        const failed = row.parts.filter((p) => p.status === 'failed').length;
        return (
          <li key={row.key} aria-label={row.label}>
            <div className={styles.group}>
              <div
                className={styles.lanes}
                role="group"
                aria-label={`${row.parts.length} parts side by side`}
              >
                <span className={styles.groupHead}>{row.label}</span>
                {row.parts.map((part) => (
                  <StepButton
                    key={part.index}
                    row={row}
                    selected={selected === `${row.key}:${part.index}`}
                    onSelect={() => onSelect(`${row.key}:${part.index}`)}
                    label={`Part ${part.index + 1}`}
                    status={part.status}
                    meta={
                      part.status === 'failed'
                        ? `${part.error ?? 'failed'}${part.attempts > 1 ? ` (${part.attempts} tries)` : ''}`
                        : ''
                    }
                  />
                ))}
              </div>
              <p className={styles.muted}>
                {row.parts.length} parts ran side by side
                {row.status === 'running'
                  ? '.'
                  : failed === 0
                    ? '; all worked.'
                    : failed === row.parts.length
                      ? '; none worked.'
                      : `. ${failed === 1 ? 'One' : failed} failed; the others kept going.`}
                {row.durationMs !== null ? ` Together: ${formatDuration(row.durationMs)}.` : ''}
              </p>
            </div>
          </li>
        );
      })}
    </ol>
  );
}

function BranchDialog({ run, row, onClose }: { run: Run; row: TimelineRow; onClose: () => void }) {
  const state = useGetRunStateQuery({ id: run.id, checkpoint: row.fromCheckpoint ?? '' });
  const keys = Object.keys(state.data?.values ?? {}).filter((k) => k !== 'input');
  const [key, setKey] = useState('');
  const [text, setText] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [branch, branching] = useBranchRunMutation();
  const navigate = useNavigate();
  const chosen = key || keys[0] || '';
  const shown = text ?? JSON.stringify(state.data?.values[chosen] ?? null, null, 2);
  const submit = async () => {
    let value: unknown;
    try {
      value = JSON.parse(shown);
    } catch {
      setProblem('This is not valid JSON. Check the brackets and quotes.');
      return;
    }
    const result = await branch({
      id: run.id,
      checkpoint_id: row.fromCheckpoint!,
      changes: { [chosen]: value },
      label: `branch: ${chosen} changed`,
    });
    if ('error' in result) setProblem((result.error as ApiProblem).message);
    else void navigate(`/runs/${result.data.id}`);
  };
  return (
    <Dialog
      open
      title={`Branch from “${row.label}”`}
      onClose={onClose}
      actions={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button
            variant="primary"
            onClick={() => void submit()}
            loading={branching.isLoading}
            disabled={!chosen}
          >
            Branch with this change
          </Button>
        </>
      }
    >
      <div className={styles.form}>
        <p className={styles.muted}>
          A new run starts at this step with the value below changed. This run is not touched. It is a
          preview: nothing is saved to your meetings or tasks.
        </p>
        {state.isLoading ? <SkeletonRows rows={2} label="Loading the state" /> : null}
        <label>
          Value to change
          <select
            className={styles.select}
            value={chosen}
            onChange={(e) => {
              setKey(e.target.value);
              setText(null);
            }}
          >
            {keys.map((k) => (
              <option key={k}>{k}</option>
            ))}
          </select>
        </label>
        <label>
          New value (JSON)
          <textarea className={styles.textarea} value={shown} onChange={(e) => setText(e.target.value)} />
        </label>
        {problem ? (
          <Banner tone="error" title="The branch could not start" role="alert">
            {problem}
          </Banner>
        ) : null}
      </div>
    </Dialog>
  );
}

function Detail({
  run,
  row,
  partIndex,
  steps,
}: {
  run: Run;
  row: TimelineRow | null;
  partIndex: number | null;
  steps: RunStep[];
}) {
  const models = useListModelsQuery();
  const [model, setModel] = useState('');
  const [save, setSave] = useState(false);
  const [branching, setBranching] = useState(false);
  const [resume, resuming] = useResumeRunMutation();
  const [replay, replaying] = useReplayRunMutation();
  const navigate = useNavigate();
  const toast = useToast();
  const part = row?.parts && partIndex !== null ? row.parts[partIndex] : null;
  const status = part?.status ?? row?.status;
  const stopped = run.status === 'failed' || run.status === 'cancelled';
  const from = row?.fromCheckpoint ?? steps[0]?.checkpoint_id;

  const doResume = async () => {
    const result = await resume(run.id);
    if ('error' in result) toast({ tone: 'error', text: (result.error as ApiProblem).message });
    else toast({ tone: 'success', text: 'Resumed from the last saved step.' });
  };
  const doReplay = async () => {
    const result = await replay({
      id: run.id,
      checkpoint_id: from,
      ...(model ? { model } : {}),
      ...(save ? { apply: true } : {}),
      label: model ? `replay with ${model}` : '',
    });
    if ('error' in result) toast({ tone: 'error', text: (result.error as ApiProblem).message });
    else void navigate(`/runs/${result.data.id}`);
  };

  return (
    <aside className={styles.card} aria-label="Step details">
      {row ? (
        <>
          <div className={styles.cardTop}>
            <span className={styles.cardH}>{part ? `${row.label}: part ${part.index + 1}` : row.label}</span>
            {status ? <Badge tone={ROW_STATUS[status][1]}>{ROW_STATUS[status][0]}</Badge> : null}
          </div>
          <span className={styles.muted}>
            Run #{shortId(run.id)}
            {row.durationMs !== null ? ` · ${formatDuration(row.durationMs)}` : ''}
          </span>
          {(part?.status === 'failed' && part.error) || (row.status === 'failed' && row.note) ? (
            <div className={styles.error} role="alert">
              <strong>Error: </strong>
              {part?.error ?? row.note}
              {part && part.attempts > 1 ? ` (${part.attempts} tries)` : ''}
            </div>
          ) : null}
        </>
      ) : (
        <span className={styles.cardH}>Choose a step</span>
      )}
      <span className={styles.muted}>Input (first lines)</span>
      <pre className={styles.code}>{inputPreview(run) || '—'}</pre>
      <div className={styles.actions}>
        {stopped ? (
          <Button
            variant="primary"
            icon="arrow-right"
            onClick={() => void doResume()}
            loading={resuming.isLoading}
          >
            Resume from the failed step
          </Button>
        ) : null}
      </div>
      <div className={styles.form}>
        <label>
          Replay from {row ? `“${row.label}”` : 'the start'} with
          <select className={styles.select} value={model} onChange={(e) => setModel(e.target.value)}>
            <option value="">the same model{run.variant.model ? ` (${run.variant.model})` : ''}</option>
            {(models.data ?? [])
              .filter((m) => m.available && m.id !== run.variant.model)
              .map((m) => (
                <option key={m.id} value={m.id}>
                  {m.id}
                </option>
              ))}
          </select>
        </label>
        <label className={styles.actions}>
          <input type="checkbox" checked={save} onChange={(e) => setSave(e.target.checked)} />
          Save its result (otherwise it is a preview that changes nothing)
        </label>
        <div className={styles.actions}>
          <Button
            variant="secondary"
            icon="rotate-ccw"
            onClick={() => void doReplay()}
            loading={replaying.isLoading}
            disabled={!from}
          >
            Replay run
          </Button>
          <Button variant="ghost" onClick={() => setBranching(true)} disabled={!row?.fromCheckpoint}>
            Branch with changes
          </Button>
        </div>
      </div>
      {branching && row ? <BranchDialog run={run} row={row} onClose={() => setBranching(false)} /> : null}
    </aside>
  );
}

export function RunView() {
  const { runId = '' } = useParams();
  const run = useGetRunQuery(runId);
  const steps = useGetRunStepsQuery(runId);
  const related = useListRunsQuery();
  const [cancel] = useCancelRunMutation();
  const [selected, setSelected] = useState<string | null>(null);

  if (run.isLoading || steps.isLoading) return <SkeletonRows rows={6} label="Loading the run" />;
  if (run.isError)
    return <ListError problem={run.error as ApiProblem} what="this run" onRetry={() => void run.refetch()} />;
  const data = run.data!;
  const rows = buildTimeline(data, steps.data ?? []);
  const fallback = rows.find((r) => r.status === 'failed' || r.status === 'partial') ?? rows[rows.length - 1];
  const [rowKey, part] = (selected ?? fallback?.key ?? '').split(':');
  const row = rows.find((r) => r.key === rowKey) ?? null;
  const partIndex =
    part !== undefined
      ? Number(part)
      : row?.parts
        ? (row.parts.findIndex((p) => p.status === 'failed') ?? null)
        : null;
  const [words, tone] = STATUS_WORDS[data.status];
  const family = (related.data ?? []).filter((r) => r.thread_id === data.thread_id && r.id !== data.id);
  const going = ['queued', 'running', 'retrying'].includes(data.status);

  return (
    <div className={styles.page}>
      <header className={styles.head}>
        <div>
          <h1>Run #{shortId(data.id)}</h1>
          <p className={styles.muted}>
            {KIND_LABEL[data.kind]} · {runTitle(data)}
            {data.variant.model ? ` · model ${data.variant.model}` : ''}
            {data.parent_run_id ? (
              <>
                {' · '}
                {data.mode} of <Link to={`/runs/${data.parent_run_id}`}>#{shortId(data.parent_run_id)}</Link>
              </>
            ) : null}
          </p>
        </div>
        <div className={styles.actions}>
          <Link to="/runs">All runs</Link>
          <Badge tone={tone}>{words}</Badge>
          {going ? (
            <Button size="small" variant="ghost" onClick={() => void cancel(data.id)}>
              Stop
            </Button>
          ) : null}
        </div>
      </header>
      {!data.apply ? (
        <Banner tone="info" title="A preview">
          This run saved nothing to your meetings, tasks or files. Compare it with the original to decide.
        </Banner>
      ) : null}
      {(data.issues ?? []).length ? (
        <Banner tone="warn" title="What is missing from the result">
          {(data.issues ?? []).join(' · ')}
        </Banner>
      ) : null}
      <div className={styles.layout}>
        <div className={styles.column}>
          <section className={styles.card} aria-label="Timeline">
            {rows.length ? (
              <Timeline rows={rows} selected={selected ?? fallback?.key ?? null} onSelect={setSelected} />
            ) : (
              <p className={styles.muted}>No step has finished yet.</p>
            )}
            <dl className={styles.facts}>
              <div>
                <dt>Model calls</dt>
                <dd>{data.progress?.model_calls ?? 0}</dd>
              </div>
              <div>
                <dt>Cost</dt>
                <dd>{data.progress?.cost_usd ? formatUsdExact(data.progress.cost_usd) : '$0.00'}</dd>
              </div>
            </dl>
          </section>
          {family.length ? (
            <section className={styles.card} aria-label="Related runs">
              <span className={styles.cardH}>Replays and branches of this run</span>
              <ul className={styles.list}>
                {family.map((r) => (
                  <li key={r.id} className={styles.listItem}>
                    <span className={styles.rowLink}>
                      <Link to={`/runs/${r.id}`}>
                        #{shortId(r.id)} · {r.label || r.mode}
                      </Link>
                      <span className={styles.actions}>
                        <Badge tone={STATUS_WORDS[r.status][1]}>{STATUS_WORDS[r.status][0]}</Badge>
                        <Link to={`/runs/${data.id}/compare/${r.id}`}>Compare</Link>
                      </span>
                    </span>
                  </li>
                ))}
              </ul>
            </section>
          ) : null}
        </div>
        <Detail
          run={data}
          row={row}
          partIndex={partIndex === -1 ? null : partIndex}
          steps={steps.data ?? []}
        />
      </div>
    </div>
  );
}
