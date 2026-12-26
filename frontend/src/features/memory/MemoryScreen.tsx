/**
 * Memory: what the assistant remembers about you. Search, read, correct, confirm or delete each
 * fact; see what was merged, dropped or is in conflict; and ask "why do you know this?".
 */
import { useState } from 'react';
import type { ApiProblem } from '../../api/problems';
import type { Memory } from '../../api/types';
import {
  useConfirmMemoryMutation,
  useDeleteMemoryMutation,
  useListMemoriesQuery,
  useTidyMemoriesMutation,
  useUpdateMemoryMutation,
  useWhyMemoryQuery,
} from '../../api/workflowsApi';
import { Badge } from '../../components/Badge';
import { Button } from '../../components/Button';
import { Dialog } from '../../components/Dialog';
import { SkeletonRows, StatePanel } from '../../components/Panel';
import { useToast } from '../../components/toast';
import { useFeed } from '../jobs/useFeed';
import { ListError } from '../records/ListStates';
import styles from '../runs/Runs.module.scss';
import { matchesMemory, memoryState, type MemoryGroup } from './memoryWords';

const GROUPS: [MemoryGroup, string][] = [
  ['all', 'All'],
  ['used', 'Used'],
  ['conflict', 'In conflict'],
  ['merged', 'Merged'],
  ['dropped', 'Dropped'],
];

function Why({ memory }: { memory: Memory }) {
  const why = useWhyMemoryQuery(memory.id);
  if (why.isLoading) return <SkeletonRows rows={3} label="Finding out why" />;
  if (why.isError || !why.data)
    return (
      <ListError problem={why.error as ApiProblem} what="the reason" onRetry={() => void why.refetch()} />
    );
  return (
    <section className={styles.card} aria-label="Why do you know this?">
      <span className={styles.cardH}>Why do you know this?</span>
      <p>{why.data.answer}</p>
      {why.data.history.length ? (
        <>
          <span className={styles.muted}>History</span>
          <ul className={styles.lines}>
            {why.data.history.map((h) => (
              <li key={h.version}>
                {h.at.slice(0, 10)} · {h.action} by {h.by}
              </li>
            ))}
          </ul>
        </>
      ) : null}
    </section>
  );
}

function Detail({ memory, all }: { memory: Memory; all: Memory[] }) {
  const [editing, setEditing] = useState<string | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [why, setWhy] = useState(false);
  const [update, updating] = useUpdateMemoryMutation();
  const [confirm] = useConfirmMemoryMutation();
  const [remove, removing] = useDeleteMemoryMutation();
  const toast = useToast();
  const state = memoryState(memory);
  const done = (result: { error?: unknown }, text: string) => {
    if (result.error) toast({ tone: 'error', text: (result.error as ApiProblem).message });
    else toast({ tone: 'success', text });
  };
  const replacedBy = memory.superseded_by ? all.find((m) => m.id === memory.superseded_by) : undefined;
  return (
    <div className={styles.column}>
      <section className={styles.card} aria-label="The memory">
        <div className={styles.cardTop}>
          <span className={styles.cardH}>{memory.subject || memory.category}</span>
          <Badge tone={state.tone}>{state.words}</Badge>
        </div>
        {editing === null ? (
          <p>{memory.content}</p>
        ) : (
          <label className={styles.form}>
            What is true
            <textarea
              className={styles.textarea}
              value={editing}
              onChange={(e) => setEditing(e.target.value)}
            />
          </label>
        )}
        <dl className={styles.facts}>
          <div>
            <dt>Sure</dt>
            <dd>{Math.round(memory.confidence * 100)}%</dd>
          </div>
          <div>
            <dt>From</dt>
            <dd>{memory.source}</dd>
          </div>
          {memory.valid_until ? (
            <div>
              <dt>True until</dt>
              <dd>{memory.valid_until.slice(0, 10)}</dd>
            </div>
          ) : null}
        </dl>
        {memory.source_quote ? <p className={styles.quote}>“{memory.source_quote}”</p> : null}
        {memory.flags
          .filter((f) => f.kind === 'conflicting_fact')
          .map((f) => (
            <div key={f.other_id ?? f.other} className={styles.error} role="note">
              Conflicts with: “{f.other}”. Correct this one, or delete the wrong one.
            </div>
          ))}
        {memory.merged_from.length ? (
          <>
            <span className={styles.muted}>Merged from</span>
            <ul className={styles.lines}>
              {memory.merged_from.map((m) => (
                <li key={m.id}>{m.content}</li>
              ))}
            </ul>
          </>
        ) : null}
        {replacedBy ? <p className={styles.muted}>Replaced by: “{replacedBy.content}”</p> : null}
        <div className={styles.actions}>
          {editing === null ? (
            <>
              <Button size="small" variant="secondary" onClick={() => setEditing(memory.content)}>
                Edit
              </Button>
              {memory.confidence < 1 ? (
                <Button
                  size="small"
                  variant="ghost"
                  icon="check"
                  onClick={() => void confirm(memory).then((r) => done(r, 'Marked as right.'))}
                >
                  This is right
                </Button>
              ) : null}
              <Button
                size="small"
                variant="ghost"
                icon="circle-help"
                aria-pressed={why}
                onClick={() => setWhy((w) => !w)}
              >
                Why do you know this?
              </Button>
              <Button size="small" variant="danger" icon="trash-2" onClick={() => setDeleting(true)}>
                Delete
              </Button>
            </>
          ) : (
            <>
              <Button
                size="small"
                variant="primary"
                loading={updating.isLoading}
                disabled={!editing.trim() || editing === memory.content}
                onClick={() =>
                  void update({ memory, content: editing.trim() }).then((r) => {
                    done(r, 'Corrected.');
                    if (!r.error) setEditing(null);
                  })
                }
              >
                Save
              </Button>
              <Button size="small" variant="ghost" onClick={() => setEditing(null)}>
                Cancel
              </Button>
            </>
          )}
        </div>
      </section>
      {why ? <Why memory={memory} /> : null}
      {deleting ? (
        <Dialog
          open
          title="Forget this?"
          onClose={() => setDeleting(false)}
          actions={
            <>
              <Button variant="secondary" onClick={() => setDeleting(false)}>
                Keep it
              </Button>
              <Button
                variant="secondary"
                loading={removing.isLoading}
                onClick={() =>
                  void remove({ memory, forever: false }).then(
                    (r) => (done(r, 'Moved to the trash.'), setDeleting(false)),
                  )
                }
              >
                Move to trash
              </Button>
              <Button
                variant="danger"
                loading={removing.isLoading}
                onClick={() =>
                  void remove({ memory, forever: true }).then(
                    (r) => (done(r, 'Forgotten for good.'), setDeleting(false)),
                  )
                }
              >
                Forget for good
              </Button>
            </>
          }
        >
          <p>“{memory.content}”</p>
          <p className={styles.muted}>
            The trash can be undone. “Forget for good” also removes its history, and it is never learned again
            from the same words.
          </p>
        </Dialog>
      ) : null}
    </div>
  );
}

export function MemoryScreen() {
  useFeed();
  const memories = useListMemoriesQuery();
  const [tidy, tidying] = useTidyMemoriesMutation();
  const [search, setSearch] = useState('');
  const [group, setGroup] = useState<MemoryGroup>('all');
  const [chosen, setChosen] = useState<string | null>(null);
  const toast = useToast();
  if (memories.isLoading) return <SkeletonRows rows={5} label="Loading memories" />;
  if (memories.isError) {
    return (
      <ListError
        problem={memories.error as ApiProblem}
        what="the memories"
        onRetry={() => void memories.refetch()}
      />
    );
  }
  const all = memories.data ?? [];
  const shown = all.filter((m) => matchesMemory(m, search, group));
  const memory = shown.find((m) => m.id === chosen) ?? shown[0];
  const conflicts = all.filter((m) => memoryState(m).group === 'conflict').length;
  return (
    <div className={styles.page}>
      <header className={styles.head}>
        <div>
          <h1>Memory</h1>
          <p className={styles.muted}>
            What the assistant remembers about you{conflicts ? ` · ${conflicts} need your choice` : ''}
          </p>
        </div>
        <Button
          variant="secondary"
          icon="sparkles"
          loading={tidying.isLoading}
          onClick={() =>
            void tidy().then((r) =>
              toast(
                'error' in r
                  ? { tone: 'error', text: (r.error as ApiProblem).message }
                  : { tone: 'info', text: 'Tidying: merging duplicates and finding conflicts.' },
              ),
            )
          }
        >
          Tidy up
        </Button>
      </header>
      {!all.length ? (
        <StatePanel illustration="empty-list" title="Nothing remembered yet">
          The assistant learns facts and preferences from your chats. They show up here, with where each came
          from.
        </StatePanel>
      ) : (
        <div className={styles.layout}>
          <aside className={styles.card} aria-label="Memories">
            <input
              className={styles.input}
              type="search"
              aria-label="Search memories"
              placeholder="Search"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
            <div className={styles.actions} role="group" aria-label="Show">
              {GROUPS.map(([key, label]) => (
                <Button
                  key={key}
                  size="small"
                  variant={group === key ? 'primary' : 'ghost'}
                  aria-pressed={group === key}
                  onClick={() => setGroup(key)}
                >
                  {label}
                </Button>
              ))}
            </div>
            {!shown.length ? <p className={styles.muted}>Nothing matches.</p> : null}
            <ul className={styles.list}>
              {shown.map((m) => {
                const s = memoryState(m);
                return (
                  <li key={m.id} className={styles.listItem}>
                    <button
                      type="button"
                      className={`${styles.step} ${m.id === memory?.id ? styles.stepOn : ''}`}
                      aria-pressed={m.id === memory?.id}
                      onClick={() => setChosen(m.id)}
                    >
                      <span className={styles.stepName}>{m.content}</span>
                      <Badge tone={s.tone}>{s.words}</Badge>
                    </button>
                  </li>
                );
              })}
            </ul>
          </aside>
          {memory ? <Detail key={memory.id} memory={memory} all={all} /> : null}
        </div>
      )}
    </div>
  );
}
