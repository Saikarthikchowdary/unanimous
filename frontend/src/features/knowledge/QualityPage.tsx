/**
 * Documents · Contradictions & quality.
 *
 * Left: every contradiction found between documents, side by side. Open ones first; decided and
 * ignored ones stay listed with the decision (and can be reopened): they are never hidden.
 *
 * Right: the user's own question set, kept in the app. "Run my question set" scores retrieval on it
 * (no model call: free and repeatable) and the chart shows the score after each run, so you can see
 * whether a change made search better or worse. Each question says whether the right document was
 * found (or, for "should not be answered" questions, that nothing was).
 */
import { useState, type FormEvent } from 'react';
import {
  useDecideConflictMutation,
  useDismissConflictMutation,
  useGetEvalRunQuery,
  useGetQuestionSetQuery,
  useListConflictsQuery,
  useListEvalRunsQuery,
  useReopenConflictMutation,
  useRunEvalMutation,
  useSaveQuestionSetMutation,
} from '../../api/knowledgeApi';
import { useListWorkspacesQuery } from '../../api/filesApi';
import type { ApiProblem } from '../../api/problems';
import type { Conflict, EvalRun, SavedQuestion } from '../../api/types';
import { Badge } from '../../components/Badge';
import { Banner } from '../../components/Banner';
import { Button, IconButton } from '../../components/Button';
import { LineChart } from '../../components/LineChart';
import { SkeletonRows, StatePanel } from '../../components/Panel';
import { useToast } from '../../components/toast';
import { ConflictCard } from './ConflictCard';
import { allowedNames, fileName, inReach } from './reach';
import { found } from './logic';
import styles from './Knowledge.module.scss';

const SETTING_WORDS: Record<string, string> = {
  reranker_model: 'the re-ranker',
  embedding_model: 'the meaning model',
  kb_top_k: 'how many passages are given',
  kb_candidates: 'how many candidates are compared',
  kb_min_relevance: 'the relevance needed',
  kb_chunk_chars: 'the passage size',
  kb_chunk_overlap: 'the passage overlap',
  index_generation: 'the indexed documents',
};

function ConflictActions({ conflict }: { conflict: Conflict }) {
  const [decide, deciding] = useDecideConflictMutation();
  const [dismiss] = useDismissConflictMutation();
  const [reopen] = useReopenConflictMutation();
  const toast = useToast();
  const done = (result: { error?: unknown }, text: string) =>
    toast(
      result.error
        ? { tone: 'error', text: (result.error as ApiProblem).message }
        : {
            tone: 'success',
            text,
            action: { label: 'Undo', onClick: () => void reopen(conflict.id) },
          },
    );
  if (conflict.status !== 'open') {
    const right = conflict.status === 'a_correct' ? 'A' : conflict.status === 'b_correct' ? 'B' : null;
    return (
      <div className={styles.actions}>
        <span className={styles.muted}>
          {right
            ? `You marked ${right} (${fileName(right === 'A' ? conflict.a.path : conflict.b.path)}) as correct. Answers now use it and still mention the other.`
            : `You chose to ignore this${conflict.note ? `: ${conflict.note}` : ''}. Answers no longer mention it.`}
        </span>
        <Button size="small" variant="ghost" onClick={() => void reopen(conflict.id)}>
          Reopen
        </Button>
      </div>
    );
  }
  return (
    <div className={styles.actions}>
      <Button
        size="small"
        variant="secondary"
        disabled={deciding.isLoading}
        onClick={async () => done(await decide({ id: conflict.id, correct: 'a' }), 'Marked A as correct.')}
      >
        Mark A as correct
      </Button>
      <Button
        size="small"
        variant="secondary"
        disabled={deciding.isLoading}
        onClick={async () => done(await decide({ id: conflict.id, correct: 'b' }), 'Marked B as correct.')}
      >
        Mark B as correct
      </Button>
      <Button
        size="small"
        variant="ghost"
        onClick={async () =>
          done(await dismiss({ id: conflict.id, note: '' }), 'Ignored this contradiction.')
        }
      >
        Ignore
      </Button>
    </div>
  );
}

function Contradictions() {
  const conflicts = useListConflictsQuery();
  const workspaces = useListWorkspacesQuery();
  const allowed = allowedNames(workspaces.data);
  if (conflicts.isLoading) return <SkeletonRows rows={3} label="Loading contradictions" />;
  if (conflicts.isError) {
    return (
      <Banner tone="error" title="Contradictions could not be loaded" role="alert">
        {(conflicts.error as ApiProblem).message}
      </Banner>
    );
  }
  const all = (conflicts.data ?? []).filter(
    (c) => inReach(c.a.workspace, allowed) && inReach(c.b.workspace, allowed),
  );
  const open = all.filter((c) => c.status === 'open');
  const closed = all.filter((c) => c.status !== 'open');
  return (
    <div className={styles.column}>
      {!all.length ? (
        <StatePanel illustration="success" title="No contradictions found">
          When two documents give different numbers or dates for the same thing, they appear here side by
          side.
        </StatePanel>
      ) : null}
      {open.map((c) => (
        <ConflictCard key={c.id} conflict={c} actions={<ConflictActions conflict={c} />} />
      ))}
      {closed.length ? (
        <>
          <h2 className={styles.cardH}>Decided or ignored ({closed.length})</h2>
          {closed.map((c) => (
            <ConflictCard key={c.id} conflict={c} actions={<ConflictActions conflict={c} />} />
          ))}
        </>
      ) : null}
    </div>
  );
}

function changeNote(run: EvalRun, previous: EvalRun | undefined): string {
  if (!previous) return '';
  const changed = Object.keys(run.settings_used).filter(
    (k) => JSON.stringify(run.settings_used[k]) !== JSON.stringify(previous.settings_used[k]),
  );
  return changed.length ? `changed ${changed.map((k) => SETTING_WORDS[k] ?? k).join(', ')}` : '';
}

function QualityChart({ runs }: { runs: EvalRun[] }) {
  const ordered = [...runs].reverse(); // oldest first
  const latest = ordered[ordered.length - 1];
  const before = ordered[ordered.length - 2];
  const change = latest && before ? latest.scores.score - before.scores.score : null;
  const notes = ordered
    .map((run, i) => ({ n: i + 1, note: changeNote(run, ordered[i - 1]) }))
    .filter((x) => x.note && !x.note.endsWith('the indexed documents'));
  return (
    <>
      <div className={styles.cardTop}>
        <span className={styles.cardH}>Retrieval quality over time</span>
        {latest ? (
          <span className={styles.muted}>
            {latest.scores.score.toFixed(1)} latest
            {change !== null ? ` ${change >= 0 ? '▲' : '▼'} ${Math.abs(change).toFixed(1)}` : ''}
          </span>
        ) : null}
      </div>
      {ordered.length ? (
        <LineChart
          label="Quality score per run"
          max={100}
          points={ordered.map((run, i) => ({
            key: String(run.id),
            label: `Run ${i + 1}`,
            value: run.scores.score,
            shown: `${run.scores.score.toFixed(1)} of 100${run.label ? ` (${run.label})` : ''}`,
          }))}
        />
      ) : (
        <p className={styles.muted}>No runs yet. Add questions, then run them to get the first score.</p>
      )}
      {latest ? (
        <p className={styles.muted}>
          Score on your own {latest.scores.questions} questions (0-100).
          {notes.length ? ` ${notes.map((x) => `Run ${x.n} ${x.note}.`).join(' ')}` : ''}
          {latest.scores.leaks
            ? ` Warning: ${latest.scores.leaks} passages came from places they must not.`
            : ''}
        </p>
      ) : null}
    </>
  );
}

const blank = { question: '', file: '', words: '', none: false };

function QuestionForm({ onAdd }: { onAdd: (q: SavedQuestion) => Promise<boolean> }) {
  const [form, setForm] = useState(blank);
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const question = form.question.trim();
    if (!question) return;
    const id =
      question
        .toLowerCase()
        .replace(/[^a-z0-9]+/g, '-')
        .replace(/^-|-$/g, '')
        .slice(0, 40) || 'question';
    const list = (text: string) =>
      text
        .split(',')
        .map((x) => x.trim())
        .filter(Boolean);
    const expect = form.none ? { none: true } : { sources: list(form.file), contains: list(form.words) };
    if (await onAdd({ id: `${id}-${Date.now().toString(36)}`, question, expect })) setForm(blank);
  };
  return (
    <form className={styles.form} onSubmit={(e) => void submit(e)} aria-label="Add a question">
      <span className={styles.cardH}>Add a question</span>
      <label>
        Question
        <input
          className={styles.input}
          value={form.question}
          onChange={(e) => setForm({ ...form, question: e.target.value })}
        />
      </label>
      <label className={styles.check}>
        <input
          type="checkbox"
          checked={form.none}
          onChange={(e) => setForm({ ...form, none: e.target.checked })}
        />
        The documents do not answer this (the right result is “not found”)
      </label>
      {!form.none ? (
        <>
          <label>
            The right file (end of its name, e.g. alpha-budget-v3.xlsx)
            <input
              className={styles.input}
              value={form.file}
              onChange={(e) => setForm({ ...form, file: e.target.value })}
            />
          </label>
          <label>
            Words the right passage holds (optional, separated by commas)
            <input
              className={styles.input}
              value={form.words}
              onChange={(e) => setForm({ ...form, words: e.target.value })}
            />
          </label>
        </>
      ) : null}
      <div>
        <Button type="submit" size="small" variant="secondary" icon="plus" disabled={!form.question.trim()}>
          Add question
        </Button>
      </div>
    </form>
  );
}

function Quality() {
  const set = useGetQuestionSetQuery();
  const runs = useListEvalRunsQuery();
  const latestId = runs.data?.[0]?.id;
  const latest = useGetEvalRunQuery(latestId ?? 0, { skip: latestId === undefined });
  const [save] = useSaveQuestionSetMutation();
  const [run, running] = useRunEvalMutation();
  const toast = useToast();
  const questions = set.data?.questions ?? [];
  const results = new Map((latest.data?.results ?? []).map((r) => [r.id, r]));

  const store = async (next: SavedQuestion[]) => {
    const result = await save({ name: set.data?.name ?? 'my-questions', questions: next });
    if ('error' in result) {
      toast({ tone: 'error', text: (result.error as ApiProblem).message });
      return false;
    }
    return true;
  };

  const runNow = async () => {
    const result = await run({ label: '' });
    if ('error' in result) {
      toast({ tone: 'error', text: (result.error as ApiProblem).message });
      return;
    }
    const compared = result.data.compared_with_previous;
    toast({
      tone: 'success',
      text: `Score ${result.data.scores.score.toFixed(1)}${compared ? `: ${compared.verdict} than the run before` : ''}.`,
    });
  };

  if (set.isLoading || runs.isLoading) return <SkeletonRows rows={4} label="Loading the quality score" />;
  return (
    <section className={styles.card} aria-label="Retrieval quality">
      <QualityChart runs={runs.data ?? []} />
      <div className={styles.actions}>
        <Button
          variant="primary"
          size="small"
          icon="chart-line"
          onClick={() => void runNow()}
          loading={running.isLoading}
          loadingText="Running"
          disabled={!questions.length}
        >
          Run my question set
        </Button>
        <span className={styles.muted}>
          No model is called: running is free and gives the same result twice.
        </span>
      </div>
      {questions.length ? (
        <table className={styles.table} aria-label="Your question set">
          <thead>
            <tr>
              <th>Question in your set</th>
              <th>Found?</th>
              <th>
                <span className={styles.muted}>Remove</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {questions.map((q) => {
              const row = results.get(q.id);
              return (
                <tr key={q.id}>
                  <td>
                    {q.question}
                    <span className={styles.where}>
                      {' '}
                      {q.expect.none
                        ? 'should not be answered'
                        : q.expect.sources?.length
                          ? `expects ${q.expect.sources.join(', ')}`
                          : ''}
                    </span>
                  </td>
                  <td>
                    {!row ? (
                      <span className={styles.muted}>not run yet</span>
                    ) : found(row) ? (
                      <Badge tone="success">Yes</Badge>
                    ) : (
                      <Badge tone="error">No</Badge>
                    )}
                  </td>
                  <td>
                    <IconButton
                      icon="trash-2"
                      label={`Remove “${q.question}”`}
                      onClick={() => void store(questions.filter((x) => x.id !== q.id))}
                    />
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      ) : (
        <p className={styles.muted}>
          Your question set is empty. Write questions you know the answer to, from your own documents.
        </p>
      )}
      <QuestionForm onAdd={(q) => store([...questions, q])} />
    </section>
  );
}

export function QualityPage() {
  return (
    <>
      <header className={styles.head}>
        <div>
          <h1>Contradictions &amp; quality</h1>
          <p className={styles.muted}>Where the documents disagree, and how good retrieval is</p>
        </div>
      </header>
      <div className={styles.layout} style={{ gridTemplateColumns: 'minmax(0, 1.1fr) minmax(0, 1fr)' }}>
        <Contradictions />
        <Quality />
      </div>
    </>
  );
}
