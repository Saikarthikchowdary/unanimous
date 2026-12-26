/**
 * Background work: jobs, the kinds of job (limits and what happens to missed work), reminders, the
 * daily briefing, notifications and uploads. The live feed (useFeed) marks these tags stale when
 * something changes, so the lists refresh by themselves.
 */
import { lumiApi } from './lumiApi';
import type { Job, JobKind, JobStatus, Notification, Page, Schedule, Upload } from './types';

export interface ActivityView {
  seq: number;
  now: string;
  workers: { limit: number; busy_here: number };
  jobs: {
    counts: Record<JobStatus | 'due' | 'waiting', number>;
    running: Job[];
    next: Job[];
    failing: Job[];
  };
  paused_kinds: string[];
}

export interface ReminderInput {
  title: string;
  at?: string;
  when?: string;
  repeat?: string | null;
  timezone?: string | null;
  floating?: boolean;
  note?: string;
  enabled?: boolean;
}

export const jobsApi = lumiApi.injectEndpoints({
  endpoints: (build) => ({
    getActivity: build.query<ActivityView, void>({
      query: () => ({ path: '/api/v2/activity' }),
      providesTags: ['Job', 'JobKind'],
    }),
    listJobs: build.query<Page<Job>, { status?: JobStatus; limit?: number }>({
      query: ({ status, limit = 100 }) => ({ path: '/api/v2/jobs', query: { status, limit } }),
      providesTags: ['Job'],
    }),
    getJob: build.query<Job, number>({
      query: (id) => ({ path: `/api/v2/jobs/${id}` }),
      providesTags: ['Job'],
    }),
    cancelJob: build.mutation<Job, number>({
      query: (id) => ({ path: `/api/v2/jobs/${id}/cancel`, method: 'POST' }),
      invalidatesTags: ['Job'],
    }),
    retryJob: build.mutation<Job, number>({
      query: (id) => ({ path: `/api/v2/jobs/${id}/retry`, method: 'POST' }),
      invalidatesTags: ['Job'],
    }),
    listJobKinds: build.query<JobKind[], void>({
      query: () => ({ path: '/api/v2/jobs/kinds' }),
      providesTags: ['JobKind'],
    }),
    setKindPaused: build.mutation<JobKind[], { kind: string; paused: boolean }>({
      query: ({ kind, paused }) => ({
        path: `/api/v2/jobs/kinds/${encodeURIComponent(kind)}/${paused ? 'pause' : 'resume'}`,
        method: 'POST',
      }),
      invalidatesTags: ['JobKind', 'Job'],
    }),

    listReminders: build.query<Schedule[], void>({
      query: () => ({ path: '/api/v2/reminders' }),
      providesTags: ['Schedule'],
    }),
    createReminder: build.mutation<Schedule, ReminderInput>({
      query: (body) => ({ path: '/api/v2/reminders', method: 'POST', body }),
      invalidatesTags: ['Schedule'],
    }),
    updateReminder: build.mutation<Schedule, { id: string; changes: Partial<ReminderInput> }>({
      query: ({ id, changes }) => ({
        path: `/api/v2/reminders/${encodeURIComponent(id)}`,
        method: 'PATCH',
        body: changes,
      }),
      invalidatesTags: ['Schedule'],
    }),
    deleteSchedule: build.mutation<void, string>({
      query: (id) => ({ path: `/api/v2/schedules/${encodeURIComponent(id)}`, method: 'DELETE' }),
      invalidatesTags: ['Schedule'],
    }),
    /** null when there is no daily briefing (the backend answers 404) */
    getBriefingSchedule: build.query<Schedule | null, void>({
      queryFn: async (_arg, _api, _extra, baseQuery) => {
        const result = await baseQuery({ path: '/api/v2/briefing/schedule' });
        if (result.error) {
          const problem = result.error as { kind?: string };
          return problem.kind === 'not_found' ? { data: null } : { error: result.error };
        }
        return { data: result.data as Schedule };
      },
      providesTags: ['Schedule'],
    }),
    setBriefing: build.mutation<Schedule, { time: string; timezone?: string | null }>({
      query: (body) => ({ path: '/api/v2/briefing/schedule', method: 'PUT', body }),
      invalidatesTags: ['Schedule'],
    }),
    stopBriefing: build.mutation<void, void>({
      query: () => ({ path: '/api/v2/briefing/schedule', method: 'DELETE' }),
      invalidatesTags: ['Schedule'],
    }),

    listNotifications: build.query<Page<Notification>, void>({
      query: () => ({ path: '/api/v2/notifications', query: { limit: 100 } }),
      providesTags: ['Notification'],
    }),

    listUploads: build.query<Upload[], void>({
      query: () => ({ path: '/api/v2/uploads', query: { limit: 50 } }),
      providesTags: ['Upload'],
    }),
  }),
});

export const {
  useGetActivityQuery,
  useListJobsQuery,
  useGetJobQuery,
  useCancelJobMutation,
  useRetryJobMutation,
  useListJobKindsQuery,
  useSetKindPausedMutation,
  useListRemindersQuery,
  useCreateReminderMutation,
  useUpdateReminderMutation,
  useDeleteScheduleMutation,
  useGetBriefingScheduleQuery,
  useSetBriefingMutation,
  useStopBriefingMutation,
  useListNotificationsQuery,
  useListUploadsQuery,
} = jobsApi;
