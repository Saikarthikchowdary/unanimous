/**
 * Meeting notes: pick a transcript, see the summary, decisions, the tasks it created, who said what,
 * and how things move over many meetings.
 */
import { useState } from 'react';
import { Link } from 'react-router';
import type { ApiProblem } from '../../api/problems';
import type { MeetingDetail } from '../../api/types';
import {
  useGetMeetingQuery,
  useGetTrendsQuery,
  useListMeetingsQuery,
  useStartRunMutation,
} from '../../api/workflowsApi';
import { Badge } from '../../components/Badge';
import { Banner } from '../../components/Banner';
import { Button } from '../../components/Button';
import { Dialog } from '../../components/Dialog';
import { LineChart } from '../../components/LineChart';
import { SkeletonRows, StatePanel } from '../../components/Panel';
import { ListError } from '../records/ListStates';
import styles from '../runs/Runs.module.scss';

function ChooseTranscript({ onClose }: { onClose: () => void }) {
  const [how, setHow] = useState<'paste' | 'file'>('paste');
  const [title, setTitle] = useState('');
  const [text, setText] = useState('');
  const [workspace, setWorkspace] = useState('');
  const [path, setPath] = useState('');
  const [start, starting] = useStartRunMutation();
  const [problem, setProblem] = useState<string | null>(null);
  const ready = how === 'paste' ? text.trim() !== '' : workspace.trim() !== '' && path.trim() !== '';
  const submit = async () => {
    const input = how === 'paste' ? { transcript: text, title } : { workspace, path, title };
    const result = await start({ kind: 'meeting', input });
    if ('error' in result) setProblem((result.error as ApiProblem).message);
    else onClose();
  };
  return (
    <Dialog
      open
      title="Choose a transcript"
      onClose={onClose}
      actions={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button
            variant="primary"
            onClick={() => void submit()}
            disabled={!ready}
            loading={starting.isLoading}
          >
            Make the notes
          </Button>
        </>
      }
    >
      <div className={styles.form}>
        <div className={styles.actions} role="radiogroup" aria-label="Where the transcript is">
          <label>
            <input type="radio" checked={how === 'paste'} onChange={() => setHow('paste')} /> Paste the text
          </label>
          <label>
            <input type="radio" checked={how === 'file'} onChange={() => setHow('file')} /> A file in an
            allowed folder
          </label>
        </div>
        <label>
          Title (optional)
          <input className={styles.input} value={title} onChange={(e) => setTitle(e.target.value)} />
        </label>
        {how === 'paste' ? (
          <label>
            Transcript
            <textarea
              className={styles.textarea}
              value={text}
              onChange={(e) => setText(e.target.value)}
              placeholder={'Asha: Let us ship on Friday.\nRavi: I will write the release notes.'}
            />
          </label>
        ) : (
          <>
            <label>
              Folder name
              <input
                className={styles.input}
                value={workspace}
                onChange={(e) => setWorkspace(e.target.value)}
              />
            </label>
            <label>
              File path in it
              <input className={styles.input} value={path} onChange={(e) => setPath(e.target.value)} />
            </label>
          </>
        )}
        {problem ? (
          <Banner tone="error" title="The notes could not start" role="alert">
            {problem}
          </Banner>
        ) : null}
      </div>
    </Dialog>
  );
}

function MeetingResult({ meeting }: { meeting: MeetingDetail }) {
  const people = Object.entries(meeting.by_person);
  return (
    <>
      <section className={styles.card} aria-label="Summary">
        <div className={styles.cardTop}>
          <span className={styles.cardH}>{meeting.title}</span>
          <span className={styles.muted}>
            {meeting.held_on} · {meeting.participants.length} people
            {meeting.run_id ? (
              <>
                {' · '}
                <Link to={`/runs/${meeting.run_id}`}>See the run</Link>
              </>
            ) : null}
          </span>
        </div>
        <p>{meeting.summary}</p>
        {meeting.decisions.length ? (
          <>
            <span className={styles.muted}>Decisions</span>
            <ul className={styles.lines}>
              {meeting.decisions.map((d) => (
                <li key={d.text}>
                  {d.text} <span className={styles.quote}>({d.speaker})</span>
                </li>
              ))}
            </ul>
          </>
        ) : null}
      </section>
      <section className={styles.card} aria-label="Actions and tasks">
        <span className={styles.cardH}>Actions</span>
        {!meeting.commitments.length ? <p className={styles.muted}>Nobody promised anything.</p> : null}
        <ul className={styles.list}>
          {meeting.commitments.map((c) => (
            <li key={c.id} className={styles.listItem}>
              <span className={styles.rowLink}>
                <span>
                  {c.text} · <strong>{c.owner}</strong>
                  {c.due_phrase ? <span className={styles.muted}> · {c.due_phrase}</span> : null}
                </span>
                {c.task_id ? (
                  <Link to={`/tasks/${c.task_id}`}>
                    <Badge tone="success">Added to Tasks</Badge>
                  </Link>
                ) : (
                  <Badge tone="neutral">{c.mine ? 'Not a task yet' : 'Someone else’s'}</Badge>
                )}
              </span>
              <span className={styles.quote}>“{c.quote}”</span>
            </li>
          ))}
        </ul>
      </section>
      <section className={styles.card} aria-label="Who said what">
        <span className={styles.cardH}>Who said what</span>
        {people.map(([person, said]) => (
          <details key={person}>
            <summary>
              {person} ({said.length})
            </summary>
            <ul className={styles.lines}>
              {said.map((s) => (
                <li key={s.turn}>
                  <span className={styles.muted}>#{s.turn} </span>
                  {s.quote}
                </li>
              ))}
            </ul>
          </details>
        ))}
      </section>
    </>
  );
}

function Trends() {
  const trends = useGetTrendsQuery();
  if (!trends.data || trends.data.meetings.length < 2) return null;
  const t = trends.data;
  return (
    <section className={styles.card} aria-label="Over many meetings">
      <span className={styles.cardH}>Over many meetings</span>
      <LineChart
        label="New actions per meeting"
        points={t.meetings.map((m) => ({
          key: m.id,
          label: m.date.slice(5),
          value: m.new_commitments,
          shown: `${m.new_commitments} new actions`,
        }))}
      />
      {t.recurring_topics.length ? <p>Keeps coming up: {t.recurring_topics.join(', ')}</p> : null}
      {t.slipping.length ? (
        <>
          <span className={styles.muted}>Slipping (promised again and again)</span>
          <ul className={styles.lines}>
            {t.slipping.map((s) => (
              <li key={s.id}>
                {s.text} · {s.owner} · in {s.meetings} meetings
              </li>
            ))}
          </ul>
        </>
      ) : null}
    </section>
  );
}

export function MeetingsPage() {
  const meetings = useListMeetingsQuery();
  const [chosen, setChosen] = useState<string | null>(null);
  const [choosing, setChoosing] = useState(false);
  const list = meetings.data ?? [];
  const id = chosen ?? list[0]?.id ?? '';
  const meeting = useGetMeetingQuery(id, { skip: !id });

  if (meetings.isLoading) return <SkeletonRows rows={4} label="Loading meetings" />;
  if (meetings.isError) {
    return (
      <ListError
        problem={meetings.error as ApiProblem}
        what="the meetings"
        onRetry={() => void meetings.refetch()}
      />
    );
  }
  return (
    <>
      <header className={styles.head}>
        <div>
          <h1>Meeting notes</h1>
          <p className={styles.muted}>Summaries, decisions and the tasks they create, with the exact words</p>
        </div>
        <Button variant="primary" icon="plus" onClick={() => setChoosing(true)}>
          Choose transcript
        </Button>
      </header>
      {!list.length ? (
        <StatePanel illustration="empty-list" title="No meetings yet">
          Choose a transcript and the assistant writes the notes.
        </StatePanel>
      ) : (
        <div className={styles.layout}>
          <div className={styles.column}>
            {meeting.data ? (
              <MeetingResult meeting={meeting.data} />
            ) : (
              <SkeletonRows rows={4} label="Loading the meeting" />
            )}
            <Trends />
          </div>
          <aside className={styles.card} aria-label="Meetings">
            <span className={styles.cardH}>Meetings</span>
            <ul className={styles.list}>
              {list.map((m) => (
                <li key={m.id} className={styles.listItem}>
                  <button
                    type="button"
                    className={`${styles.step} ${m.id === id ? styles.stepOn : ''}`}
                    aria-pressed={m.id === id}
                    onClick={() => setChosen(m.id)}
                  >
                    <span className={styles.stepName}>{m.title}</span>
                    <span className={styles.stepMeta}>{m.held_on}</span>
                  </button>
                </li>
              ))}
            </ul>
          </aside>
        </div>
      )}
      {choosing ? <ChooseTranscript onClose={() => setChoosing(false)} /> : null}
    </>
  );
}
