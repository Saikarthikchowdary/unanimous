/**
 * UI M6: documents. The backend decides what may be read: it only ever indexes and searches folders
 * inside the allowed folders (M3), per assistant. The screens add a second check before showing any
 * text (features/knowledge/reach.ts).
 */
import { lumiApi } from './lumiApi';
import type {
  Conflict,
  EvalRun,
  IndexCheck,
  Job,
  KnowledgeDocument,
  KnowledgeSource,
  KnowledgeStatus,
  QuestionSet,
  RepairResult,
  SavedQuestion,
} from './types';

const K = '/api/v2/knowledge';

export const knowledgeApi = lumiApi.injectEndpoints({
  endpoints: (build) => ({
    getKnowledgeStatus: build.query<KnowledgeStatus, void>({
      query: () => ({ path: `${K}/status` }),
      providesTags: ['Knowledge'],
    }),
    addSource: build.mutation<
      KnowledgeSource,
      { name: string; workspace: string; path: string; exclude: string[] }
    >({
      query: (body) => ({ path: `${K}/sources`, method: 'POST', body }),
      invalidatesTags: ['Knowledge'],
    }),
    indexSource: build.mutation<Job & { already_queued: boolean }, { name: string; full?: boolean }>({
      query: ({ name, full }) => ({
        path: `${K}/sources/${encodeURIComponent(name)}/index`,
        method: 'POST',
        query: full ? { full: 'true' } : {},
      }),
      invalidatesTags: ['Knowledge', 'Job'],
    }),
    getDocument: build.query<KnowledgeDocument, string>({
      query: (id) => ({ path: `${K}/documents/${encodeURIComponent(id)}` }),
      providesTags: ['Knowledge'],
    }),
    /** read-only, although it is a POST on the backend */
    checkIndex: build.query<IndexCheck, void>({
      query: () => ({ path: `${K}/check`, method: 'POST' }),
      providesTags: ['Knowledge'],
    }),
    repairIndex: build.mutation<RepairResult, { rebuild: boolean }>({
      query: ({ rebuild }) => ({
        path: `${K}/repair`,
        method: 'POST',
        query: rebuild ? { rebuild: 'true' } : {},
      }),
      invalidatesTags: ['Knowledge', 'Job'],
    }),

    listConflicts: build.query<Conflict[], void>({
      query: () => ({ path: `${K}/conflicts`, query: { status: 'all' } }),
      providesTags: ['Conflict'],
    }),
    decideConflict: build.mutation<Conflict, { id: number; correct: 'a' | 'b' }>({
      query: ({ id, correct }) => ({
        path: `${K}/conflicts/${id}/decide`,
        method: 'POST',
        body: { correct },
      }),
      invalidatesTags: ['Conflict', 'Knowledge'],
    }),
    dismissConflict: build.mutation<Conflict, { id: number; note?: string }>({
      query: ({ id, note }) => ({
        path: `${K}/conflicts/${id}/dismiss`,
        method: 'POST',
        body: { note: note ?? '' },
      }),
      invalidatesTags: ['Conflict', 'Knowledge'],
    }),
    reopenConflict: build.mutation<Conflict, number>({
      query: (id) => ({ path: `${K}/conflicts/${id}/reopen`, method: 'POST' }),
      invalidatesTags: ['Conflict', 'Knowledge'],
    }),

    getQuestionSet: build.query<QuestionSet, void>({
      query: () => ({ path: `${K}/eval/questions` }),
      providesTags: ['Eval'],
    }),
    saveQuestionSet: build.mutation<QuestionSet, { name: string; questions: SavedQuestion[] }>({
      query: (body) => ({ path: `${K}/eval/questions`, method: 'PUT', body }),
      invalidatesTags: ['Eval'],
    }),
    runEval: build.mutation<EvalRun, { label: string }>({
      query: ({ label }) => ({ path: `${K}/eval`, method: 'POST', body: { label }, timeoutMs: 120_000 }),
      invalidatesTags: ['Eval'],
    }),
    listEvalRuns: build.query<EvalRun[], void>({
      query: () => ({ path: `${K}/eval/runs`, query: { limit: 50 } }),
      providesTags: ['Eval'],
    }),
    getEvalRun: build.query<EvalRun, number>({
      query: (id) => ({ path: `${K}/eval/runs/${id}` }),
      providesTags: ['Eval'],
    }),
  }),
});

export const {
  useGetKnowledgeStatusQuery,
  useAddSourceMutation,
  useIndexSourceMutation,
  useGetDocumentQuery,
  useCheckIndexQuery,
  useRepairIndexMutation,
  useListConflictsQuery,
  useDecideConflictMutation,
  useDismissConflictMutation,
  useReopenConflictMutation,
  useGetQuestionSetQuery,
  useSaveQuestionSetMutation,
  useRunEvalMutation,
  useListEvalRunsQuery,
  useGetEvalRunQuery,
} = knowledgeApi;
