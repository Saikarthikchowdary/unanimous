/** UI M7: runs of the multi-step assistants, meetings, and long-term memory. */
import { lumiApi } from './lumiApi';
import type {
  Commitment,
  Job,
  Meeting,
  MeetingDetail,
  MeetingTrends,
  Memory,
  MemoryWhy,
  Run,
  RunCompare,
  RunState,
  RunStep,
} from './types';

const V2 = '/api/v2';

export interface RunStart {
  kind: Run['kind'];
  input: Record<string, unknown>;
  apply?: boolean;
  label?: string;
  model?: string | null;
}

export const workflowsApi = lumiApi.injectEndpoints({
  endpoints: (build) => ({
    listRuns: build.query<Run[], { kind?: string } | void>({
      query: (arg) => ({ path: `${V2}/runs`, query: { kind: arg?.kind, limit: 100 } }),
      providesTags: ['Run'],
    }),
    getRun: build.query<Run, string>({
      query: (id) => ({ path: `${V2}/runs/${encodeURIComponent(id)}` }),
      providesTags: ['Run'],
    }),
    getRunSteps: build.query<RunStep[], string>({
      query: (id) => ({ path: `${V2}/runs/${encodeURIComponent(id)}/steps` }),
      providesTags: ['Run'],
    }),
    getRunState: build.query<RunState, { id: string; checkpoint: string }>({
      query: ({ id, checkpoint }) => ({
        path: `${V2}/runs/${encodeURIComponent(id)}/state`,
        query: { checkpoint_id: checkpoint },
      }),
    }),
    startRun: build.mutation<Run, RunStart>({
      query: (body) => ({ path: `${V2}/runs`, method: 'POST', body }),
      invalidatesTags: ['Run'],
    }),
    resumeRun: build.mutation<Run, string>({
      query: (id) => ({ path: `${V2}/runs/${encodeURIComponent(id)}/resume`, method: 'POST' }),
      invalidatesTags: ['Run'],
    }),
    cancelRun: build.mutation<Run, string>({
      query: (id) => ({ path: `${V2}/runs/${encodeURIComponent(id)}/cancel`, method: 'POST' }),
      invalidatesTags: ['Run'],
    }),
    replayRun: build.mutation<
      Run,
      { id: string; checkpoint_id?: string; model?: string; label?: string; apply?: boolean }
    >({
      query: ({ id, ...body }) => ({
        path: `${V2}/runs/${encodeURIComponent(id)}/replay`,
        method: 'POST',
        body,
      }),
      invalidatesTags: ['Run'],
    }),
    branchRun: build.mutation<
      Run,
      { id: string; checkpoint_id: string; changes: Record<string, unknown>; model?: string; label?: string }
    >({
      query: ({ id, ...body }) => ({
        path: `${V2}/runs/${encodeURIComponent(id)}/branch`,
        method: 'POST',
        body,
      }),
      invalidatesTags: ['Run'],
    }),
    compareRuns: build.query<RunCompare, { first: string; second: string }>({
      query: (q) => ({ path: `${V2}/runs/compare`, query: q }),
      providesTags: ['Run'],
    }),
    /** the presentation: one self-contained HTML page, as text */
    getArtifact: build.query<string, string>({
      query: (id) => ({
        path: `${V2}/runs/${encodeURIComponent(id)}/artifact`,
        headers: { Accept: 'text/html' },
      }),
    }),

    listMeetings: build.query<Meeting[], void>({
      query: () => ({ path: `${V2}/meetings` }),
      providesTags: ['Meeting'],
    }),
    getMeeting: build.query<MeetingDetail, string>({
      query: (id) => ({ path: `${V2}/meetings/${encodeURIComponent(id)}` }),
      providesTags: ['Meeting'],
    }),
    getTrends: build.query<MeetingTrends, void>({
      query: () => ({ path: `${V2}/meetings/trends` }),
      providesTags: ['Meeting'],
    }),
    listCommitments: build.query<Commitment[], void>({
      query: () => ({ path: `${V2}/commitments` }),
      providesTags: ['Meeting'],
    }),

    listMemories: build.query<Memory[], void>({
      query: () => ({ path: `${V2}/memories` }),
      providesTags: ['Memory'],
    }),
    whyMemory: build.query<MemoryWhy, string>({
      query: (id) => ({ path: `${V2}/memories/${encodeURIComponent(id)}/why` }),
      providesTags: ['Memory'],
    }),
    confirmMemory: build.mutation<Memory, Memory>({
      query: (m) => ({
        path: `${V2}/memories/${encodeURIComponent(m.id)}/confirm`,
        method: 'POST',
        headers: { 'If-Match': `"${m.version}"` },
      }),
      invalidatesTags: ['Memory'],
    }),
    updateMemory: build.mutation<Memory, { memory: Memory; content: string }>({
      query: ({ memory, content }) => ({
        path: `${V2}/memories/${encodeURIComponent(memory.id)}`,
        method: 'PATCH',
        body: { content },
        headers: { 'If-Match': `"${memory.version}"` },
      }),
      invalidatesTags: ['Memory'],
    }),
    deleteMemory: build.mutation<unknown, { memory: Memory; forever: boolean }>({
      query: ({ memory, forever }) => ({
        path: `${V2}/memories/${encodeURIComponent(memory.id)}`,
        method: 'DELETE',
        query: forever ? { forever: 'true' } : {},
        headers: { 'If-Match': `"${memory.version}"` },
      }),
      invalidatesTags: ['Memory'],
    }),
    tidyMemories: build.mutation<Job, void>({
      query: () => ({ path: `${V2}/memories/tidy`, method: 'POST' }),
      invalidatesTags: ['Memory', 'Job'],
    }),
  }),
});

export const {
  useListRunsQuery,
  useGetRunQuery,
  useGetRunStepsQuery,
  useGetRunStateQuery,
  useStartRunMutation,
  useResumeRunMutation,
  useCancelRunMutation,
  useReplayRunMutation,
  useBranchRunMutation,
  useCompareRunsQuery,
  useGetArtifactQuery,
  useListMeetingsQuery,
  useGetMeetingQuery,
  useGetTrendsQuery,
  useListCommitmentsQuery,
  useListMemoriesQuery,
  useWhyMemoryQuery,
  useConfirmMemoryMutation,
  useUpdateMemoryMutation,
  useDeleteMemoryMutation,
  useTidyMemoriesMutation,
} = workflowsApi;
