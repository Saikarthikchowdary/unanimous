import { useCallback, useMemo } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router';
import { useGetSettingsQuery } from '../../api/lumiApi';
import type { ApiProblem } from '../../api/problems';
import {
  useCountRecordsQuery,
  useListNotesInfiniteQuery,
  useUndeleteRecordMutation,
} from '../../api/recordsApi';
import type { ListArgs, Note } from '../../api/types';
import { Button } from '../../components/Button';
import { Highlight } from '../../components/Highlight';
import { snippet } from '../../lib/snippet';
import { Icon } from '../../components/Icon';
import { SkeletonRows, StatePanel } from '../../components/Panel';
import { useToast } from '../../components/toast';
import { VirtualList } from '../../components/VirtualList';
import { timeAgo } from '../../lib/time';
import { friendlyDay } from '../../lib/tz';
import { useDebounced } from '../../lib/useDebounced';
import { useTimeZone } from '../../lib/useTimeZone';
import { Empty, ListError, NoResults, StaleBanner } from '../records/ListStates';
import { useSaver } from '../records/useSaver';
import { NoteEditor } from './NoteEditor';
import { NoteHistory } from './NoteHistory';
import styles from './NotesScreen.module.scss';

type Tab = 'all' | 'pinned' | 'trash';
export const NOTE_ROW_HEIGHT = 84;

export function NotesScreen({ history = false }: { history?: boolean }) {
  const { noteId } = useParams();
  const navigate = useNavigate();
  const tz = useTimeZone();
  const toast = useToast();
  const [params, setParams] = useSearchParams();
  const tab = (params.get('tab') as Tab | null) ?? 'all';
  const q = params.get('q') ?? '';
  const query = useDebounced(q, 250);
  const set = (changes: Record<string, string>) =>
    setParams(
      (current) => {
        const next = new URLSearchParams(current);
        for (const [k, v] of Object.entries(changes)) {
          if (v) next.set(k, v);
          else next.delete(k);
        }
        return next;
      },
      { replace: true },
    );

  const args = useMemo<ListArgs>(
    () => ({
      q: query.trim() || undefined,
      trash: tab === 'trash' || undefined,
      pinned: tab === 'pinned' ? true : undefined,
    }),
    [query, tab],
  );
  const list = useListNotesInfiniteQuery(args);
  const counts = {
    all: useCountRecordsQuery({ kind: 'notes', args: {} }).data,
    pinned: useCountRecordsQuery({ kind: 'notes', args: { pinned: true } }).data,
    trash: useCountRecordsQuery({ kind: 'notes', args: { trash: true } }).data,
  };
  const settings = useGetSettingsQuery(undefined, { skip: tab !== 'trash' });
  const trashDays = settings.data?.settings.find((s) => s.name === 'trash_days')?.value;
  const saver = useSaver();
  const [undelete] = useUndeleteRecordMutation();

  const items = useMemo(() => list.data?.pages.flatMap((p) => p.items) ?? [], [list.data]);
  const total = list.data?.pages[0]?.total ?? items.length;
  const { hasNextPage, isFetchingNextPage, fetchNextPage } = list;
  const loadMore = useCallback(() => {
    if (hasNextPage && !isFetchingNextPage) void fetchNextPage();
  }, [hasNextPage, isFetchingNextPage, fetchNextPage]);

  const newNote = async () => {
    const result = await saver.save({
      kind: 'notes',
      values: { title: 'Untitled note', body: '', tags: [], pinned: false },
    });
    if (result.ok) void navigate({ pathname: `/notes/${result.record.id}`, search: params.toString() });
    else toast({ tone: 'error', text: `The note was not created. ${result.problem.message}` });
  };

  const restore = async (note: Note) => {
    try {
      await undelete({ kind: 'notes', id: note.id }).unwrap();
      toast({ tone: 'success', text: `"${note.title}" is back.` });
    } catch (caught) {
      toast({ tone: 'error', text: (caught as ApiProblem).message });
    }
  };

  const row = (note: Note) =>
    tab === 'trash' ? (
      <div className={styles.item}>
        <div className={styles.itemHead}>
          <span className={styles.itemTitle}>
            <Highlight text={note.title} query={query} />
          </span>
          <Button size="small" icon="rotate-ccw" onClick={() => void restore(note)}>
            Restore
          </Button>
        </div>
        <p className={styles.snippet}>
          Deleted {note.deleted_at ? timeAgo(Date.parse(note.deleted_at)) : ''}
        </p>
      </div>
    ) : (
      <Link
        to={{ pathname: `/notes/${note.id}`, search: params.toString() }}
        className={`${styles.item} ${note.id === noteId ? styles.selected : ''}`}
      >
        <div className={styles.itemHead}>
          <span className={styles.itemTitle}>
            {note.pinned ? <Icon name="pin" size={14} label="Pinned" /> : null}{' '}
            <Highlight text={note.title} query={query} />
          </span>
          <span className={styles.date}>{friendlyDay(note.updated_at, tz)}</span>
        </div>
        <p className={styles.snippet}>
          <Highlight text={snippet(note.body, query) || 'No text yet'} query={query} />
        </p>
      </Link>
    );

  let body;
  if (list.isLoading) body = <SkeletonRows rows={5} label="Loading notes" />;
  else if (!list.data)
    body = (
      <ListError
        problem={list.error as ApiProblem | undefined}
        what="notes"
        onRetry={() => void list.refetch()}
      />
    );
  else if (!items.length && query.trim())
    body = <NoResults query={query.trim()} onClear={() => set({ q: '' })} />;
  else if (!items.length) {
    body =
      tab === 'trash' ? (
        <Empty title="The trash is empty" />
      ) : tab === 'pinned' ? (
        <Empty title="No pinned notes">Pin a note to keep it at hand.</Empty>
      ) : (
        <Empty
          title="No notes yet"
          action={
            <Button variant="primary" icon="plus" onClick={() => void newNote()}>
              New note
            </Button>
          }
        >
          Write one, or ask Lumi in Chat.
        </Empty>
      );
  } else
    body = (
      <VirtualList
        items={items}
        rowHeight={NOTE_ROW_HEIGHT}
        getKey={(n) => n.id}
        renderRow={row}
        label="Notes"
        total={total}
        onEndReached={loadMore}
      />
    );

  if (history && noteId) return <NoteHistory id={noteId} />;

  return (
    <div className={styles.layout}>
      <section className={styles.listCol} aria-label="Note list">
        <div className={styles.toolbar}>
          <label className={styles.search}>
            <Icon name="search" />
            <input
              type="search"
              placeholder="Search notes"
              aria-label="Search notes"
              value={q}
              onChange={(e) => set({ q: e.target.value })}
            />
          </label>
          <Button
            variant="primary"
            icon="plus"
            loading={saver.state.phase === 'saving'}
            onClick={() => void newNote()}
          >
            New
          </Button>
        </div>
        <div className={styles.tabs} role="tablist" aria-label="Which notes">
          {(['all', 'pinned', 'trash'] as Tab[]).map((t) => (
            <button
              key={t}
              type="button"
              role="tab"
              aria-selected={tab === t}
              className={tab === t ? styles.tabOn : styles.tab}
              onClick={() => set({ tab: t === 'all' ? '' : t })}
            >
              {t === 'all' ? 'All' : t === 'pinned' ? 'Pinned' : 'Trash'} {counts[t] ?? ''}
            </button>
          ))}
        </div>
        {query.trim() && list.data ? (
          <p className={styles.results}>
            {total} result{total === 1 ? '' : 's'} for "{query.trim()}" · searched by your backend
          </p>
        ) : null}
        {tab === 'trash' && typeof trashDays === 'number' ? (
          <p className={styles.results}>
            Items are removed for good after {trashDays} days (set by your backend).
          </p>
        ) : null}
        {list.data && list.isError ? (
          <StaleBanner since={list.fulfilledTimeStamp ?? null} onRetry={() => void list.refetch()} />
        ) : null}
        <div className={styles.listBox}>{body}</div>
      </section>
      <section className={styles.editorCol} aria-label="Note">
        {noteId ? (
          <NoteEditor
            key={noteId}
            id={noteId}
            onGone={() => void navigate({ pathname: '/notes', search: params.toString() })}
          />
        ) : (
          <StatePanel illustration="empty-inbox" title="Pick a note">
            Choose one on the left, or make a new one.
          </StatePanel>
        )}
      </section>
    </div>
  );
}
