import { useCallback, useEffect, useRef, useState } from 'react';
import { Link } from 'react-router';
import type { ApiProblem } from '../../api/problems';
import { useDeleteRecordMutation, useGetNoteQuery, useUndeleteRecordMutation } from '../../api/recordsApi';
import type { Note, NoteValues } from '../../api/types';
import { Banner } from '../../components/Banner';
import { Button, IconButton } from '../../components/Button';
import { Icon } from '../../components/Icon';
import { SkeletonRows, StatePanel } from '../../components/Panel';
import { useToast } from '../../components/toast';
import { fullDateTime } from '../../lib/tz';
import { useTimeZone } from '../../lib/useTimeZone';
import { ConflictDialog, type FieldSpec } from '../records/ConflictDialog';
import { SaveStatus } from '../records/SaveStatus';
import { useConflictLoader } from '../records/useConflict';
import { useSaver } from '../records/useSaver';
import { drafts } from './draftStore';
import styles from './NoteEditor.module.scss';

export const AUTOSAVE_MS = 1_000;
const MARKER = '<<<<<<< elsewhere';

const valuesOf = (note: Note): NoteValues => ({
  title: note.title,
  body: note.body,
  tags: note.tags,
  pinned: note.pinned,
  project_id: note.project_id,
});

function changes(base: Note, draft: NoteValues): Partial<NoteValues> {
  const out: Record<string, unknown> = {};
  for (const [name, value] of Object.entries(draft)) {
    if (JSON.stringify(value) !== JSON.stringify(base[name as keyof Note])) out[name] = value;
  }
  return out as Partial<NoteValues>;
}

const FIELDS: FieldSpec[] = [
  { name: 'title', label: 'Title' },
  { name: 'body', label: 'Text', text: true },
  { name: 'tags', label: 'Tags', show: (v) => (Array.isArray(v) && v.length ? v.join(', ') : '(none)') },
  { name: 'pinned', label: 'Pinned', show: (v) => (v ? 'yes' : 'no') },
];

export function NoteEditor({ id, onGone }: { id: string; onGone: () => void }) {
  const note = useGetNoteQuery(id);
  if (note.isLoading)
    return (
      <div className={styles.panel}>
        <SkeletonRows rows={6} label="Loading note" />
      </div>
    );
  if (!note.data) {
    const problem = note.error as ApiProblem | undefined;
    return (
      <div className={styles.panel}>
        <StatePanel
          role="alert"
          illustration={problem?.kind === 'not_found' ? 'not-found' : 'error'}
          title={
            problem?.kind === 'not_found' ? 'This note is not there any more' : 'Could not load the note'
          }
          action={
            <Button icon="refresh-cw" onClick={() => void note.refetch()}>
              Try again
            </Button>
          }
        >
          {problem?.message}
        </StatePanel>
      </div>
    );
  }
  return <Editor initial={note.data} onGone={onGone} />;
}

function Editor({ initial, onGone }: { initial: Note; onGone: () => void }) {
  const tz = useTimeZone();
  const toast = useToast();
  const saver = useSaver();
  const conflict = useConflictLoader('notes');
  const [conflictOpen, setConflictOpen] = useState(false);
  const [base, setBase] = useState<Note>(initial);
  // A draft kept from an earlier visit is restored, and the user is told (once).
  const [restored] = useState<number | null>(() => {
    const kept = drafts.load(initial.id);
    return kept && kept.version === initial.version && Object.keys(changes(initial, kept.values)).length
      ? kept.at
      : null;
  });
  const [draft, setDraft] = useState<NoteValues>(() => {
    const kept = drafts.load(initial.id);
    return kept && kept.version === initial.version ? kept.values : valuesOf(initial);
  });
  const [tagText, setTagText] = useState('');
  const [remove] = useDeleteRecordMutation();
  const [undelete] = useUndeleteRecordMutation();
  const inFlight = useRef(false);
  const latest = useRef({ base, draft });
  useEffect(() => {
    latest.current = { base, draft };
  });

  const pending = changes(base, draft);
  const dirty = Object.keys(pending).length > 0;
  const hasMarkers = draft.body.includes(MARKER);
  const paused =
    saver.state.phase === 'conflict' || saver.state.phase === 'failed' || hasMarkers || conflictOpen;

  const saveNow = useCallback(async () => {
    if (inFlight.current) return;
    const { base: from, draft: values } = latest.current;
    const change = changes(from, values);
    if (!Object.keys(change).length) return;
    inFlight.current = true;
    const result = await saver.save({ kind: 'notes', id: from.id, version: from.version, values: change });
    inFlight.current = false;
    if (result.ok) {
      const saved = result.record as Note;
      setBase(saved);
      if (!Object.keys(changes(saved, latest.current.draft)).length) drafts.clear(saved.id);
    } else if (result.conflict) {
      await conflict.load(from.id, from.version, change as Record<string, unknown>);
      setConflictOpen(true);
    }
  }, [saver, conflict]);

  // Keep the edit in this browser, and save it a moment after typing stops.
  useEffect(() => {
    if (!dirty) return;
    drafts.save(base.id, { version: base.version, values: draft, at: Date.now() });
    if (paused) return;
    const timer = setTimeout(() => void saveNow(), AUTOSAVE_MS);
    return () => clearTimeout(timer);
  }, [draft, base, dirty, paused, saveNow, saver.state.phase]);

  const edit = (change: Partial<NoteValues>) => {
    if (saver.state.phase === 'failed') saver.setState({ phase: 'idle' });
    setDraft((d) => ({ ...d, ...change }));
  };

  const addTag = () => {
    const tag = tagText.trim().replace(/,$/, '');
    if (tag && !draft.tags.includes(tag)) edit({ tags: [...draft.tags, tag] });
    setTagText('');
  };

  const keepMine = async () => {
    const info = conflict.info;
    if (!info) return;
    setConflictOpen(false);
    const result = await saver.save({
      kind: 'notes',
      id: base.id,
      version: info.theirs.version,
      values: info.mine as Partial<NoteValues>,
    });
    if (result.ok) {
      setBase(result.record as Note);
      drafts.clear(base.id);
      toast({ tone: 'success', text: 'Saved your version. The other one is still in the history.' });
    }
  };

  const takeTheirs = () => {
    const theirs = conflict.info?.theirs as unknown as Note | undefined;
    if (!theirs) return;
    setBase(theirs);
    setDraft(valuesOf(theirs));
    drafts.clear(theirs.id);
    saver.setState({ phase: 'idle' });
    setConflictOpen(false);
    toast({ tone: 'info', text: 'Took the other version. Yours was not saved.' });
  };

  const combine = (values: Record<string, unknown>) => {
    const theirs = conflict.info?.theirs as unknown as Note | undefined;
    if (!theirs) return;
    setBase(theirs);
    setDraft({ ...valuesOf(theirs), ...(values as Partial<NoteValues>) });
    saver.setState({ phase: 'idle' });
    setConflictOpen(false);
  };

  const deleteNote = async () => {
    try {
      await remove({ kind: 'notes', id: base.id, version: base.version }).unwrap();
      drafts.clear(base.id);
      onGone();
      toast({
        tone: 'info',
        text: `"${base.title}" moved to the trash.`,
        action: { label: 'Undo', onClick: () => void undelete({ kind: 'notes', id: base.id }) },
      });
    } catch (caught) {
      toast({ tone: 'error', text: (caught as ApiProblem).message });
    }
  };

  return (
    <div className={styles.panel}>
      <div className={styles.top}>
        <input
          className={styles.title}
          aria-label="Title"
          value={draft.title}
          maxLength={500}
          onChange={(e) => edit({ title: e.target.value })}
        />
        <SaveStatus
          state={saver.state}
          dirty={dirty}
          onRetry={() => {
            saver.setState({ phase: 'idle' });
            void saveNow();
          }}
        />
        <Link className={styles.history} to={`/notes/${base.id}/history`}>
          <Icon name="history" /> History ({base.version})
        </Link>
        <IconButton
          icon="pin"
          label={draft.pinned ? 'Unpin' : 'Pin'}
          aria-pressed={draft.pinned}
          className={draft.pinned ? styles.pinned : undefined}
          onClick={() => edit({ pinned: !draft.pinned })}
        />
        <IconButton icon="trash-2" label="Move to trash" onClick={() => void deleteNote()} />
      </div>
      {restored !== null ? (
        <Banner tone="info" title="Your unsaved changes are back.">
          Kept in this browser since {new Date(restored).toLocaleTimeString()}. They will be saved now.
        </Banner>
      ) : null}
      {hasMarkers ? (
        <Banner tone="warn" icon="triangle-alert" title="Combined: check the marked place.">
          Where you both changed the same lines, both versions are kept between the
          <code> {MARKER} </code> and <code>&gt;&gt;&gt;&gt;&gt;&gt;&gt; yours</code> lines. Edit it the way
          you want; saving starts again once the markers are gone.
        </Banner>
      ) : null}
      <div className={styles.meta}>
        <div className={styles.tags}>
          {draft.tags.map((tag) => (
            <span key={tag} className={styles.tag}>
              {tag}
              <button
                type="button"
                aria-label={`Remove tag ${tag}`}
                onClick={() => edit({ tags: draft.tags.filter((t) => t !== tag) })}
              >
                ×
              </button>
            </span>
          ))}
          <input
            className={styles.tagInput}
            placeholder="+ tag"
            aria-label="Add a tag"
            value={tagText}
            onChange={(e) => setTagText(e.target.value)}
            onBlur={addTag}
            onKeyDown={(e) => {
              if (e.key === 'Enter' || e.key === ',') {
                e.preventDefault();
                addTag();
              }
            }}
          />
        </div>
        <span className={styles.edited}>
          Edited {fullDateTime(base.updated_at, tz)} · version {base.version}
        </span>
      </div>
      <textarea
        className={styles.body}
        aria-label="Note text"
        value={draft.body}
        placeholder="Write here…"
        onChange={(e) => edit({ body: e.target.value })}
        onBlur={() => {
          if (!paused) void saveNow();
        }}
      />
      <ConflictDialog
        open={conflictOpen}
        what="note"
        fields={FIELDS}
        info={conflict.info}
        busy={saver.state.phase === 'saving'}
        onKeepMine={() => void keepMine()}
        onTakeTheirs={takeTheirs}
        onCombine={combine}
        onClose={() => setConflictOpen(false)}
      />
    </div>
  );
}
