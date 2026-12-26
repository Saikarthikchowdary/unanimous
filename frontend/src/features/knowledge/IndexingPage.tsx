/**
 * Documents · Folders: what is indexed, live progress, what the last run changed, what could not be
 * read, and repairing a damaged index.
 *
 * A folder's state comes from the backend: its last indexing job (queued, running with progress,
 * failed), the changes waiting since then (new, changed, gone files: read without opening any file)
 * and whether its allowed folder still exists. The index's own health comes from POST /knowledge/check.
 */
import { useState } from 'react';
import { useGetJobQuery, useRetryJobMutation } from '../../api/jobsApi';
import {
  useCheckIndexQuery,
  useGetKnowledgeStatusQuery,
  useIndexSourceMutation,
  useRepairIndexMutation,
} from '../../api/knowledgeApi';
import type { ApiProblem } from '../../api/problems';
import type { IndexReport, Job, KnowledgeSource, UnusableFile } from '../../api/types';
import { Badge } from '../../components/Badge';
import { Banner } from '../../components/Banner';
import { Button } from '../../components/Button';
import { Dialog } from '../../components/Dialog';
import { Icon } from '../../components/Icon';
import { SkeletonRows, StatePanel } from '../../components/Panel';
import { useToast } from '../../components/toast';
import { ListError } from '../records/ListStates';
import { AddFolderDialog } from './AddFolderDialog';
import { displayPath } from './reach';
import styles from './Knowledge.module.scss';

const RUNNING = new Set(['queued', 'running']);
const PROBLEM_WORDS: Record<string, string> = {
  database_damaged: 'the database file is damaged',
  keyword_index_damaged: 'the keyword index is damaged',
  passages_missing_from_keyword_index: 'passages are missing from the keyword index',
  keyword_rows_without_passage: 'the keyword index points to passages that are gone',
  broken_vectors: 'some meaning vectors are broken',
  vectors_from_another_model: 'some passages were indexed with another model',
  documents_with_missing_passages: 'some documents are missing passages',
};

const waiting = (s: KnowledgeSource) =>
  (s.pending?.new ?? 0) + (s.pending?.changed ?? 0) + (s.pending?.gone ?? 0);
const fileCount = (s: KnowledgeSource) => Object.values(s.documents).reduce((n, c) => n + c, 0);

function FolderRow({ source }: { source: KnowledgeSource }) {
  const job = useGetJobQuery(source.last_job_id ?? 0, { skip: source.last_job_id === null });
  const [indexSource, indexing] = useIndexSourceMutation();
  const [retry] = useRetryJobMutation();
  const toast = useToast();
  const current = job.data;
  const running = current && RUNNING.has(current.status);
  const progress = current?.progress;
  const share = progress?.total ? Math.round((100 * progress.done) / progress.total) : null;

  let state;
  if (!source.workspace_configured) {
    state = <Badge tone="error">Folder no longer allowed</Badge>;
  } else if (running) {
    state = (
      <Badge tone="info">
        {current.status === 'queued'
          ? 'Waiting to index'
          : progress?.total
            ? `Indexing ${progress.done} of ${progress.total} files`
            : 'Indexing'}
      </Badge>
    );
  } else if (current?.status === 'dead') {
    state = <Badge tone="error">Indexing failed</Badge>;
  } else if (source.pending?.error) {
    state = <Badge tone="error">Cannot read the folder</Badge>;
  } else if (waiting(source) > 0) {
    state = <Badge tone="warn">{`${waiting(source)} changes waiting`}</Badge>;
  } else if (source.last_indexed_at) {
    state = <Badge tone="success">Up to date</Badge>;
  } else {
    state = <Badge tone="neutral">Not indexed yet</Badge>;
  }

  const reindex = async () => {
    const result = await indexSource({ name: source.name });
    if ('error' in result) toast({ tone: 'error', text: (result.error as ApiProblem).message });
    else if (result.data.already_queued) toast({ tone: 'info', text: 'Already indexing this folder.' });
  };

  return (
    <li className={styles.folder} aria-label={`Folder ${displayPath(source.workspace, source.path)}`}>
      <Icon name="folder" />
      <div>
        <div className={styles.folderName}>{displayPath(source.workspace, source.path)}</div>
        <div className={styles.muted}>
          {fileCount(source)} files
          {source.exclude.length ? ` · leaving out ${source.exclude.join(', ')}` : ''}
          {current?.status === 'dead' ? ` · ${current.last_error ?? ''}` : ''}
          {source.pending?.error ? ` · ${source.pending.error}` : ''}
        </div>
      </div>
      {state}
      {current?.status === 'dead' ? (
        <Button size="small" variant="secondary" icon="rotate-ccw" onClick={() => void retry(current.id)}>
          Try again
        </Button>
      ) : (
        <Button
          size="small"
          variant="ghost"
          icon="refresh-cw"
          onClick={() => void reindex()}
          loading={indexing.isLoading}
          disabled={Boolean(running) || !source.workspace_configured}
          aria-label={`Re-index ${displayPath(source.workspace, source.path)}`}
        >
          Re-index
        </Button>
      )}
      {running ? (
        <div
          className={styles.progress}
          role="progressbar"
          aria-label={`Indexing ${source.name}`}
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={share ?? undefined}
        >
          <span style={{ width: `${share ?? 5}%` }} />
        </div>
      ) : null}
    </li>
  );
}

/** The folder indexed most recently: its last job's report, and whether that job was interrupted. */
function LastRun({ sources }: { sources: KnowledgeSource[] }) {
  const latest = [...sources]
    .filter((s) => s.last_job_id !== null && s.last_indexed_at)
    .sort((a, b) => (b.last_indexed_at ?? '').localeCompare(a.last_indexed_at ?? ''))[0];
  const job = useGetJobQuery(latest?.last_job_id ?? 0, { skip: !latest });
  if (!job.data || RUNNING.has(job.data.status)) return null;
  return (
    <>
      <Interrupted job={job.data} />
      <Report job={job.data} />
    </>
  );
}

function Report({ job }: { job: Job }) {
  const report = job.result as IndexReport | null;
  if (!report || typeof report.files !== 'number') return null;
  return (
    <section className={styles.card} aria-label="Last run">
      <div className={styles.cardTop}>
        <span className={styles.cardH}>Last run</span>
        <span className={styles.muted}>{report.source}</span>
      </div>
      <dl className={styles.facts}>
        <dt>Looked at</dt>
        <dd>{report.files} files</dd>
        <dt>Changed (re-indexed)</dt>
        <dd>{report.indexed}</dd>
        <dt>Unchanged (skipped)</dt>
        <dd>{report.unchanged + report.time_only}</dd>
        {report.moved ? (
          <>
            <dt>Moved or renamed</dt>
            <dd>{report.moved}</dd>
          </>
        ) : null}
        <dt>Gone (removed from the index)</dt>
        <dd>{report.removed}</dd>
        <dt>Could not read</dt>
        <dd>{report.problems.length}</dd>
        <dt>Contradictions found</dt>
        <dd>{report.conflicts}</dd>
      </dl>
      {report.changed_while_reading.length ? (
        <p className={styles.muted}>
          Changed while being read (indexed again next run): {report.changed_while_reading.join(', ')}
        </p>
      ) : null}
    </section>
  );
}

/** A job that needed more than one try was interrupted: say so, and that nothing was lost. */
function Interrupted({ job }: { job: Job }) {
  const tries = job.attempt_log ?? [];
  if (job.status !== 'succeeded' || tries.length < 2) return null;
  const first = tries[0];
  const report = job.result as IndexReport | null;
  return (
    <Banner tone="warn" icon="rotate-ccw" title="Indexing was interrupted">
      The first try stopped ({first?.error ?? 'the app was closed'}). It started again on try {tries.length}
      {report ? ` and skipped the ${report.unchanged} files already indexed` : ''}. Nothing was lost or
      indexed twice: a file is only skipped when its size and time have not changed since it was read.
    </Banner>
  );
}

function CouldNotRead({ files }: { files: UnusableFile[] }) {
  const [all, setAll] = useState(false);
  if (!files.length) return null;
  const shown = all ? files : files.slice(0, 3);
  return (
    <section className={styles.card} aria-label="Could not read">
      <span className={styles.cardH}>Could not read ({files.length})</span>
      <ul className={styles.problems}>
        {shown.map((f) => (
          <li key={`${f.workspace}/${f.path}`}>
            <code>{displayPath(f.workspace, f.path)}</code> · {f.reason ?? f.status}
          </li>
        ))}
      </ul>
      {files.length > 3 ? (
        <button type="button" className={styles.linkBtn} onClick={() => setAll(!all)}>
          {all ? 'Show fewer' : `Show all ${files.length}`}
        </button>
      ) : null}
    </section>
  );
}

function RepairCard() {
  const check = useCheckIndexQuery();
  const [repair, repairing] = useRepairIndexMutation();
  const [confirmRebuild, setConfirmRebuild] = useState(false);
  const toast = useToast();
  const run = async (rebuild: boolean) => {
    setConfirmRebuild(false);
    const result = await repair({ rebuild });
    if ('error' in result) {
      toast({ tone: 'error', text: (result.error as ApiProblem).message });
      return;
    }
    const jobs = result.data.index_jobs.length;
    toast({
      tone: 'success',
      text: rebuild
        ? `The index was emptied; ${jobs} folders are being read again.`
        : `Repaired. ${jobs} folders are being brought up to date.`,
    });
  };
  const problems = check.data?.problems ?? [];
  return (
    <section className={styles.card} aria-label="Index health">
      <div className={styles.cardTop}>
        <span className={styles.cardH}>Index health</span>
        {check.isFetching ? (
          <Badge tone="neutral">Checking</Badge>
        ) : check.data?.ok ? (
          <Badge tone="success">No damage found</Badge>
        ) : check.data ? (
          <Badge tone="error">Needs repair</Badge>
        ) : null}
      </div>
      {problems.length ? (
        <ul className={styles.problems}>
          {problems.map((p) => (
            <li key={p.problem}>
              {PROBLEM_WORDS[p.problem] ?? p.problem} ({p.count})
            </li>
          ))}
        </ul>
      ) : (
        <p className={styles.muted}>
          The files are the truth: anything in the index can be rebuilt from them, and your files are never
          changed.
        </p>
      )}
      <div className={styles.actions}>
        <Button
          size="small"
          variant={problems.length ? 'primary' : 'secondary'}
          icon="refresh-cw"
          onClick={() => void run(false)}
          loading={repairing.isLoading}
          loadingText="Repairing"
        >
          Repair index
        </Button>
        <Button size="small" variant="ghost" onClick={() => void check.refetch()}>
          Check again
        </Button>
        <Button size="small" variant="ghost" onClick={() => setConfirmRebuild(true)}>
          Rebuild from scratch…
        </Button>
      </div>
      <Dialog
        open={confirmRebuild}
        title="Rebuild the whole index?"
        onClose={() => setConfirmRebuild(false)}
        actions={
          <>
            <Button variant="secondary" onClick={() => setConfirmRebuild(false)}>
              Cancel
            </Button>
            <Button variant="danger" onClick={() => void run(true)}>
              Empty and rebuild
            </Button>
          </>
        }
      >
        <p>
          The index is emptied and every file is read again. Your files are not touched, but searching finds
          less until it has finished. Decisions about contradictions are lost.
        </p>
      </Dialog>
    </section>
  );
}

export function IndexingPage() {
  const status = useGetKnowledgeStatusQuery();
  const [adding, setAdding] = useState(false);

  if (status.isLoading) return <SkeletonRows rows={4} label="Loading folders" />;
  if (status.isError) {
    return (
      <ListError
        problem={status.error as ApiProblem}
        what="the indexed folders"
        onRetry={() => void status.refetch()}
      />
    );
  }
  const data = status.data!;

  return (
    <>
      <header className={styles.head}>
        <div>
          <h1>Documents</h1>
          <p className={styles.muted}>Your folders turned into something Lumi can search and quote</p>
        </div>
        <Button variant="primary" icon="plus" onClick={() => setAdding(true)}>
          Add folder to index
        </Button>
      </header>
      {!data.models.ready ? (
        <Banner tone="warn" title="The local search models are not ready" role="alert">
          {data.models.problem}
        </Banner>
      ) : null}
      <div className={styles.layout}>
        <div className={styles.column}>
          <section className={styles.card} aria-label="Indexed folders">
            <span className={styles.cardH}>Indexed folders</span>
            {data.sources.length === 0 ? (
              <StatePanel illustration="empty-list" title="No folder is indexed yet">
                Choose one of your allowed folders. Lumi reads it here on this computer; nothing is uploaded.
              </StatePanel>
            ) : (
              <ul className={styles.folders}>
                {data.sources.map((s) => (
                  <FolderRow key={s.name} source={s} />
                ))}
              </ul>
            )}
          </section>
          <RepairCard />
        </div>
        <div className={styles.column}>
          <LastRun sources={data.sources} />
          <CouldNotRead files={data.unusable_files} />
        </div>
      </div>
      <AddFolderDialog open={adding} onClose={() => setAdding(false)} sources={data.sources} />
    </>
  );
}
