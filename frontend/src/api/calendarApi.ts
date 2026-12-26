/**
 * Calendar endpoints. The backend expands repeating events and works out clashes; the screen asks for
 * one window (the month, week or day shown) at a time.
 */
import { lumiApi } from './lumiApi';
import type { CalendarEvent, Clash, EventValues, Occurrence, ParsedTime, SplitResult } from './types';

export interface Window {
  start: string;
  end: string;
}

const ifMatch = (version: number) => ({ 'If-Match': `"${version}"` });
const eventPath = (id: string) => `/api/v2/events/${encodeURIComponent(id)}`;
const occPath = (id: string, occ: string) => `${eventPath(id)}/occurrences/${encodeURIComponent(occ)}`;

/** Every change to an event changes what the grid shows. */
const changed = (id?: string) => [
  { type: 'Event' as const, id: 'LIST' },
  ...(id ? [{ type: 'Event' as const, id }] : []),
];

export const calendarApi = lumiApi.injectEndpoints({
  endpoints: (build) => ({
    listOccurrences: build.query<Occurrence[], Window>({
      query: (w) => ({ path: '/api/v2/events/occurrences', query: { ...w } }),
      providesTags: [{ type: 'Event', id: 'LIST' }],
    }),
    listClashes: build.query<Clash[], Window>({
      query: (w) => ({ path: '/api/v2/events/clashes', query: { ...w } }),
      providesTags: [{ type: 'Event', id: 'LIST' }],
    }),
    getEvent: build.query<CalendarEvent, string>({
      query: (id) => ({ path: eventPath(id) }),
      providesTags: (_r, _e, id) => [{ type: 'Event', id }],
    }),
    saveEvent: build.mutation<
      CalendarEvent,
      { id?: string; version?: number; values: Partial<EventValues>; idempotencyKey: string }
    >({
      query: ({ id, version, values, idempotencyKey }) => ({
        path: id ? eventPath(id) : '/api/v2/events',
        method: id ? 'PATCH' : 'POST',
        body: values,
        headers: {
          'Idempotency-Key': idempotencyKey,
          ...(id && version !== undefined ? ifMatch(version) : {}),
        },
      }),
      invalidatesTags: (r, _e, { id }) => (r ? changed(id ?? r.id) : []),
    }),
    deleteEvent: build.mutation<CalendarEvent, { id: string; version: number }>({
      query: ({ id, version }) => ({ path: eventPath(id), method: 'DELETE', headers: ifMatch(version) }),
      invalidatesTags: (_r, _e, { id }) => changed(id),
    }),
    undeleteEvent: build.mutation<CalendarEvent, string>({
      query: (id) => ({ path: `${eventPath(id)}/undelete`, method: 'POST' }),
      invalidatesTags: (_r, _e, id) => changed(id),
    }),
    /** "Only this event": move one event of a series (it becomes an exception). */
    moveOccurrence: build.mutation<
      CalendarEvent,
      { id: string; version: number; occurrence: string; start_at: string; end_at: string }
    >({
      query: ({ id, version, occurrence, start_at, end_at }) => ({
        path: occPath(id, occurrence),
        method: 'PUT',
        body: { start_at, end_at },
        headers: ifMatch(version),
      }),
      invalidatesTags: (_r, _e, { id }) => changed(id),
    }),
    cancelOccurrence: build.mutation<CalendarEvent, { id: string; version: number; occurrence: string }>({
      query: ({ id, version, occurrence }) => ({
        path: occPath(id, occurrence),
        method: 'DELETE',
        headers: ifMatch(version),
      }),
      invalidatesTags: (_r, _e, { id }) => changed(id),
    }),
    restoreOccurrence: build.mutation<CalendarEvent, { id: string; version: number; occurrence: string }>({
      query: ({ id, version, occurrence }) => ({
        path: `${occPath(id, occurrence)}/restore`,
        method: 'POST',
        headers: ifMatch(version),
      }),
      invalidatesTags: (_r, _e, { id }) => changed(id),
    }),
    /** "This and following": ends the series before `occurrence`, starts a new one there (one transaction). */
    splitEvent: build.mutation<
      SplitResult,
      {
        id: string;
        version: number;
        occurrence: string;
        changes: Partial<EventValues>;
        idempotencyKey: string;
      }
    >({
      query: ({ id, version, occurrence, changes, idempotencyKey }) => ({
        path: `${eventPath(id)}/split`,
        method: 'POST',
        body: { occurrence, changes },
        headers: { ...ifMatch(version), 'Idempotency-Key': idempotencyKey },
      }),
      invalidatesTags: (r, _e, { id }) => (r ? [...changed(id), { type: 'Event', id: r.series.id }] : []),
    }),
    parseTime: build.query<ParsedTime, { text: string; timezone: string; reference?: string }>({
      query: (args) => ({ path: '/api/v2/time/parse', query: { ...args }, timeoutMs: 8_000 }),
      keepUnusedDataFor: 30,
    }),
  }),
});

export const {
  useListOccurrencesQuery,
  useListClashesQuery,
  useGetEventQuery,
  useSaveEventMutation,
  useDeleteEventMutation,
  useUndeleteEventMutation,
  useMoveOccurrenceMutation,
  useCancelOccurrenceMutation,
  useRestoreOccurrenceMutation,
  useSplitEventMutation,
  useParseTimeQuery,
} = calendarApi;
