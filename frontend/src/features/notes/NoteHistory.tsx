import { useMemo, useState } from 'react';
import { Link, useNavigate } from 'react-router';
import type { ApiProblem } from '../../api/problems';
import { useGetHistoryQuery, useGetNoteQuery, useRestoreVersionMutation } from '../../api/recordsApi';
import type { HistoryEntry } from '../../api/types';
import { Banner } from '../../components/Banner';
import { Button } from '../../components/Button';
import { Icon } from '../../components/Icon';
import { SkeletonRows, StatePanel } from '../../components/Panel';
import { useToast } from '../../components/toast';
import { countChanges, diffLines } from '../../lib/diff';
import { friendlyDay } from '../../lib/tz';
import { useTimeZone } from '../../lib/useTimeZone';
import styles from './NoteHistory.module.scss';

const who = (actor: string) =>
  actor === 'user' ? 'You' : actor.startsWith('assistant') || actor.startsWith('lumi') ? 'Lumi' : actor;
const textOf = (entry: HistoryEntry) => {
  const s = entry.snapshot as { title?: string; body?: string; tags?: string[] };
  return `# ${s.title ?? ''}\n${s.tags?.length ? `tags: ${s.tags.join(', ')}\n` : ''}\n${s.body ?? ''}`;
};

/** Every saved version of a note; compare any two side by side; restore one as a new version. */
export function NoteHistory({ id }: { id: string }) {
  const tz = useTimeZone();
  const toast = useToast();
  const navigate = useNavigate();
  const note = useGetNoteQuery(id);
  const history = useGetHistoryQuery({ kind: 'notes', id });
  const [restore, restoring] = useRestoreVersionMutation();
  const versions = useMemo(() => [...(history.data ?? [])].reverse(), [history.data]);
  const current = versions[0]?.version ?? 0;
  const [from, setFrom] = useState<number | null>(null);
  const [to, setTo] = useState<number | null>(null);
  const a = versions.find((v) => v.version === (from ?? versions[1]?.version ?? current));
  const b = versions.find((v) => v.version === (to ?? current));
  const lines = useMemo(() => (a && b ? diffLines(textOf(a), textOf(b)) : []), [a, b]);
  const counted = countChanges(lines);

  if (history.isLoading || note.isLoading) return <SkeletonRows rows={6} label="Loading history" />;
  if (!history.data || !note.data) {
    return (
      <StatePanel
        role="alert"
        illustration="error"
        title="Could not load the history"
        action={
          <Button icon="refresh-cw" onClick={() => void history.refetch()}>
            Try again
          </Button>
        }
      >
        {(history.error as ApiProblem | undefined)?.message}
      </StatePanel>
    );
  }

  const doRestore = async () => {
    if (!a || !note.data) return;
    try {
      const saved = await restore({
        kind: 'notes',
        id,
        target: a.version,
        current: note.data.version,
      }).unwrap();
      toast({ tone: 'success', text: `Restored version ${a.version} as version ${saved.version}.` });
      void navigate(`/notes/${id}`);
    } catch (caught) {
      toast({ tone: 'error', text: (caught as ApiProblem).message });
    }
  };

  const option = (v: HistoryEntry) => (
    <option key={v.version} value={v.version}>
      v{v.version} · {friendlyDay(v.changed_at, tz)}{' '}
      {new Date(v.changed_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}
      {v.version === current ? ' (current)' : ''}
    </option>
  );

  return (
    <div className={styles.page}>
      <div className={styles.head}>
        <div>
          <h2 className={styles.h}>Note history</h2>
          <p className={styles.sub}>{note.data.title}</p>
        </div>
        <Link to={`/notes/${id}`} className={styles.back}>
          <Icon name="arrow-left" /> Back to note
        </Link>
      </div>
      <div className={styles.grid}>
        <section className={styles.card} aria-label="Versions">
          <h3 className={styles.cardTitle}>Versions</h3>
          <ol className={styles.versions}>
            {versions.map((v) => (
              <li key={v.version}>
                <button
                  type="button"
                  className={`${styles.version} ${a?.version === v.version ? styles.picked : ''}`}
                  onClick={() => setFrom(v.version)}
                >
                  <span className={styles.vnum}>v{v.version}</span>
                  <span className={styles.vtext}>
                    <b>
                      {friendlyDay(v.changed_at, tz)}{' '}
                      {new Date(v.changed_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}
                    </b>
                    <small>
                      {who(v.actor)} ·{' '}
                      {v.action === 'create'
                        ? 'created'
                        : v.action === 'restore'
                          ? 'restored'
                          : v.changed_fields.join(', ') || v.action}
                    </small>
                  </span>
                  {v.version === current ? <span className={styles.current}>current</span> : null}
                </button>
              </li>
            ))}
          </ol>
        </section>
        <section className={styles.card} aria-label="Compare">
          <div className={styles.compareBar}>
            <b>Compare</b>
            <select
              aria-label="Older version"
              value={a?.version}
              onChange={(e) => setFrom(Number(e.target.value))}
            >
              {versions.map(option)}
            </select>
            <Icon name="arrow-right" />
            <select
              aria-label="Newer version"
              value={b?.version}
              onChange={(e) => setTo(Number(e.target.value))}
            >
              {versions.map(option)}
            </select>
            <span className={styles.spacer} />
            <Button
              icon="rotate-ccw"
              loading={restoring.isLoading}
              disabled={!a || a.version === current}
              onClick={() => void doRestore()}
            >
              Restore v{a?.version}
            </Button>
          </div>
          <p className={styles.counts}>
            <span className={styles.addText}>+{counted.added} added</span>{' '}
            <span className={styles.delText}>−{counted.removed} removed</span>
          </p>
          <pre
            className={styles.diff}
            aria-label={`Changes from version ${a?.version} to version ${b?.version}`}
          >
            {lines.map((line, i) => (
              <span
                key={i}
                className={line.type === 'add' ? styles.add : line.type === 'del' ? styles.del : undefined}
              >
                <span className="visually-hidden">
                  {line.type === 'add' ? 'added: ' : line.type === 'del' ? 'removed: ' : ''}
                </span>
                {line.type === 'add' ? '+ ' : line.type === 'del' ? '− ' : '  '}
                {line.text}
                {'\n'}
              </span>
            ))}
          </pre>
          <Banner tone="info" title="">
            Restoring makes a new version (v{current + 1}) with the old text. Nothing is deleted from the
            history.
          </Banner>
        </section>
      </div>
    </div>
  );
}
