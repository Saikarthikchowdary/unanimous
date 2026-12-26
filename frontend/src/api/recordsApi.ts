/**
 * Tasks, notes, their history and the trash. Lists are paged by the backend (offset pages) and
 * loaded as the user scrolls; search, filters and sorting are all done by the backend.
 */
import { lumiApi } from './lumiApi';
import type { HistoryEntry, ListArgs, Note, NoteValues, Page, Project, Task, TaskValues } from './types';

export type Kind = 'tasks' | 'notes';
export type RecordOf<K extends Kind> = K extends 'tasks' ? Task : Note;
export type ValuesOf<K extends Kind> = K extends 'tasks' ? TaskValues : NoteValues;

export const PAGE_SIZE = 50;
const TAG = { tasks: 'Task', notes: 'Note' } as const;

const ifMatch = (version: number) => ({ 'If-Match': `"${version}"` });

function listEndpoint<K extends Kind>(kind: K) {
  return {
    infiniteQueryOptions: {
      initialPageParam: 0,
      getNextPageParam: (last: Page<RecordOf<K>>) => last.next_offset ?? undefined,
    },
    query: ({ queryArg, pageParam }: { queryArg: ListArgs; pageParam: number }) => ({
      path: `/api/v2/${kind}`,
      query: { ...queryArg, limit: PAGE_SIZE, offset: pageParam },
    }),
    providesTags: [{ type: TAG[kind], id: 'LIST' }],
  };
}

export interface SaveArgs<K extends Kind> {
  kind: K;
  /** missing: create */
  id?: string;
  /** the version this change starts from (If-Match). Required when id is given. */
  version?: number;
  values: Partial<ValuesOf<K>>;
  /** the same key on every retry of one save, so the backend never does it twice */
  idempotencyKey: string;
}

export const recordsApi = lumiApi.injectEndpoints({
  endpoints: (build) => ({
    listTasks: build.infiniteQuery<Page<Task>, ListArgs, number>(listEndpoint('tasks')),
    listNotes: build.infiniteQuery<Page<Note>, ListArgs, number>(listEndpoint('notes')),
    countRecords: build.query<number, { kind: Kind; args: ListArgs }>({
      query: ({ kind, args }) => ({ path: `/api/v2/${kind}`, query: { ...args, limit: 1 } }),
      transformResponse: (page: Page<unknown>) => page.total ?? page.count,
      providesTags: (_r, _e, { kind }) => [{ type: TAG[kind], id: 'LIST' }],
    }),
    getTask: build.query<Task, string>({
      query: (id) => ({ path: `/api/v2/tasks/${encodeURIComponent(id)}` }),
      providesTags: (_r, _e, id) => [{ type: 'Task', id }],
    }),
    getNote: build.query<Note, string>({
      query: (id) => ({ path: `/api/v2/notes/${encodeURIComponent(id)}` }),
      providesTags: (_r, _e, id) => [{ type: 'Note', id }],
    }),
    getHistory: build.query<HistoryEntry[], { kind: Kind; id: string }>({
      query: ({ kind, id }) => ({ path: `/api/v2/${kind}/${encodeURIComponent(id)}/history` }),
      providesTags: (_r, _e, { kind, id }) => [{ type: TAG[kind], id: `history-${id}` }],
    }),
    listProjects: build.query<Project[], void>({
      query: () => ({ path: '/api/v2/projects' }),
      providesTags: ['Project'],
    }),
    saveRecord: build.mutation<Task | Note, SaveArgs<Kind>>({
      query: ({ kind, id, version, values, idempotencyKey }) => ({
        path: id ? `/api/v2/${kind}/${encodeURIComponent(id)}` : `/api/v2/${kind}`,
        method: id ? 'PATCH' : 'POST',
        body: values,
        headers: {
          'Idempotency-Key': idempotencyKey,
          ...(id && version !== undefined ? ifMatch(version) : {}),
        },
        // A save may wait on a slow disk; the retry logic decides what to do after this.
        timeoutMs: 15_000,
      }),
      invalidatesTags: (result, _e, { kind }) =>
        result
          ? [
              { type: TAG[kind], id: 'LIST' },
              { type: TAG[kind], id: `history-${result.id}` },
            ]
          : [],
      async onQueryStarted({ kind }, { dispatch, queryFulfilled }) {
        const { data } = await queryFulfilled.catch(() => ({ data: null }));
        if (!data) return;
        if (kind === 'tasks') dispatch(recordsApi.util.upsertQueryData('getTask', data.id, data as Task));
        else dispatch(recordsApi.util.upsertQueryData('getNote', data.id, data as Note));
      },
    }),
    deleteRecord: build.mutation<Task | Note, { kind: Kind; id: string; version: number }>({
      query: ({ kind, id, version }) => ({
        path: `/api/v2/${kind}/${encodeURIComponent(id)}`,
        method: 'DELETE',
        headers: ifMatch(version),
      }),
      invalidatesTags: (_r, _e, { kind, id }) => [
        { type: TAG[kind], id: 'LIST' },
        { type: TAG[kind], id },
      ],
    }),
    undeleteRecord: build.mutation<Task | Note, { kind: Kind; id: string }>({
      query: ({ kind, id }) => ({
        path: `/api/v2/${kind}/${encodeURIComponent(id)}/undelete`,
        method: 'POST',
      }),
      invalidatesTags: (_r, _e, { kind, id }) => [
        { type: TAG[kind], id: 'LIST' },
        { type: TAG[kind], id },
      ],
    }),
    restoreVersion: build.mutation<Task | Note, { kind: Kind; id: string; target: number; current: number }>({
      query: ({ kind, id, target, current }) => ({
        path: `/api/v2/${kind}/${encodeURIComponent(id)}/history/${target}/restore`,
        method: 'POST',
        headers: ifMatch(current),
      }),
      invalidatesTags: (_r, _e, { kind, id }) => [
        { type: TAG[kind], id: 'LIST' },
        { type: TAG[kind], id },
        { type: TAG[kind], id: `history-${id}` },
      ],
    }),
    setTaskDone: build.mutation<Task, { id: string; version: number; done: boolean; idempotencyKey: string }>(
      {
        query: ({ id, version, done, idempotencyKey }) => ({
          path: `/api/v2/tasks/${encodeURIComponent(id)}/${done ? 'complete' : 'reopen'}`,
          method: 'POST',
          headers: { ...ifMatch(version), 'Idempotency-Key': idempotencyKey },
        }),
        invalidatesTags: (_r, _e, { id }) => [
          { type: 'Task', id: 'LIST' },
          { type: 'Task', id },
        ],
      },
    ),
  }),
});

export const {
  useListTasksInfiniteQuery,
  useListNotesInfiniteQuery,
  useCountRecordsQuery,
  useGetTaskQuery,
  useGetNoteQuery,
  useGetHistoryQuery,
  useListProjectsQuery,
  useSaveRecordMutation,
  useDeleteRecordMutation,
  useUndeleteRecordMutation,
  useRestoreVersionMutation,
  useSetTaskDoneMutation,
} = recordsApi;
