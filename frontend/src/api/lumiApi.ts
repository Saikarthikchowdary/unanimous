import { createApi } from '@reduxjs/toolkit/query/react';
import { lumiBaseQuery, type ResponseMeta } from './baseQuery';
import type { BackendStatus, SettingsChangeResult, SettingsView, SettingValue } from './types';

export type SettingsWithTag = SettingsView & { etag: string | null };

export const lumiApi = createApi({
  reducerPath: 'lumiApi',
  baseQuery: lumiBaseQuery,
  tagTypes: [
    'Status',
    'Settings',
    'Task',
    'Note',
    'Project',
    'Event',
    'Workspace',
    'Folder',
    'Conversation',
    'Job',
    'JobKind',
    'Schedule',
    'Notification',
    'Upload',
    'Model',
    'Assistant',
    'Usage',
    'Knowledge',
    'Conflict',
    'Eval',
    'Run',
    'Meeting',
    'Memory',
    'Approval',
    'Rules',
    'Audit',
    'Privacy',
    'Alert',
  ],
  endpoints: (build) => ({
    getStatus: build.query<BackendStatus, void>({
      query: () => ({ path: '/api/v2/status', timeoutMs: 8_000 }),
      providesTags: ['Status'],
    }),
    getSettings: build.query<SettingsWithTag, void>({
      query: () => ({ path: '/api/v2/settings' }),
      transformResponse: (data: SettingsView, meta: ResponseMeta | undefined) => ({
        ...data,
        etag: meta?.etag ?? null,
      }),
      providesTags: ['Settings'],
    }),
    updateSettings: build.mutation<
      SettingsChangeResult & { etag: string | null },
      { changes: Record<string, SettingValue>; etag: string | null }
    >({
      query: ({ changes, etag }) => ({
        path: '/api/v2/settings',
        method: 'PATCH',
        body: { changes },
        headers: etag ? { 'If-Match': etag } : undefined,
      }),
      transformResponse: (data: SettingsChangeResult, meta: ResponseMeta | undefined) => ({
        ...data,
        etag: meta?.etag ?? null,
      }),
      async onQueryStarted(_args, { dispatch, queryFulfilled }) {
        // The answer holds the new settings: put them straight into the cache (no second request).
        const { data } = await queryFulfilled.catch(() => ({ data: null }));
        if (data) {
          dispatch(
            lumiApi.util.upsertQueryData('getSettings', undefined, {
              settings: data.settings,
              config_file: data.config_file,
              precedence: data.precedence,
              file_problem: data.file_problem,
              etag: data.etag,
            }),
          );
          dispatch(lumiApi.util.invalidateTags(['Status']));
        }
      },
    }),
  }),
});

export const { useGetStatusQuery, useGetSettingsQuery, useUpdateSettingsMutation } = lumiApi;
