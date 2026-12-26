/**
 * The backend's live feed (GET /api/v2/feed, Server-Sent Events) keeps the Jobs screens up to date.
 *
 * - Each message names a topic (job, upload, reminder, ...). We do not copy its data into the screen:
 *   we mark the matching lists stale, and RTK Query reloads them. One source of truth.
 * - A busy import can send many progress messages a second. Stale marks are collected and sent at
 *   most every 400 ms, so the page is not reloading lists all the time.
 * - When the connection drops we wait 1 s, 2 s, 4 s ... (at most 30 s) and connect again, sending the
 *   last message number (Last-Event-ID) so nothing in between is missed. If the backend already forgot
 *   those, it says "feed.resync" and we reload everything.
 */
import { useEffect, useState } from 'react';
import { lumiApi } from '../../api/lumiApi';
import { isApiProblem } from '../../api/problems';
import { streamEvents } from '../../api/stream';
import { useAppDispatch, useAppSelector } from '../../app/hooks';

export type FeedState = 'connecting' | 'live' | 'reconnecting';

type Tag =
  | 'Job'
  | 'JobKind'
  | 'Schedule'
  | 'Notification'
  | 'Upload'
  | 'Event'
  | 'Knowledge'
  | 'Run'
  | 'Meeting'
  | 'Task'
  | 'Memory'
  | 'Approval'
  | 'Audit'
  | 'Status';

const TAGS_FOR: Record<string, Tag[]> = {
  job: ['Job', 'Knowledge'],
  queue: ['Job', 'JobKind', 'Knowledge'],
  upload: ['Upload', 'Job'],
  reminder: ['Schedule', 'Notification'],
  briefing: ['Schedule', 'Notification'],
  schedule: ['Schedule'],
  notification: ['Notification'],
  run: ['Run', 'Meeting', 'Task'],
  memory: ['Memory'],
  approval: ['Approval', 'Status'],
  audit: ['Audit'],
  trust: ['Status', 'Audit'],
};
const ALL_TAGS: Tag[] = [
  'Job',
  'JobKind',
  'Schedule',
  'Notification',
  'Upload',
  'Event',
  'Knowledge',
  'Run',
  'Meeting',
  'Task',
  'Memory',
  'Approval',
  'Audit',
  'Status',
];

export const FEED_BATCH_MS = 400;
export const backoff = (tries: number) => Math.min(30_000, 1000 * 2 ** tries);

export function useFeed(): FeedState {
  const dispatch = useAppDispatch();
  const { origin, token } = useAppSelector((s) => s.connection);
  const [state, setState] = useState<FeedState>('connecting');

  useEffect(() => {
    if (!origin) return;
    const controller = new AbortController();
    let lastId: string | null = null;
    let tries = 0;
    let pending = new Set<Tag>();
    let batch: ReturnType<typeof setTimeout> | null = null;
    let wait: ReturnType<typeof setTimeout> | null = null;

    const mark = (tags: Tag[]) => {
      tags.forEach((t) => pending.add(t));
      if (batch) return;
      batch = setTimeout(() => {
        batch = null;
        const tagsNow = [...pending];
        pending = new Set();
        if (tagsNow.length) dispatch(lumiApi.util.invalidateTags(tagsNow));
      }, FEED_BATCH_MS);
    };

    const connect = async () => {
      try {
        for await (const event of streamEvents(
          { origin, token },
          {
            path: '/api/v2/feed',
            lastEventId: lastId,
            signal: controller.signal,
            onOpen: () => {
              tries = 0;
              setState('live');
            },
          },
        )) {
          if (event.id) lastId = event.id;
          if (event.event === 'feed.resync') {
            mark(ALL_TAGS);
            continue;
          }
          const topic = event.event.split('.')[0] ?? '';
          mark(TAGS_FOR[topic] ?? []);
        }
      } catch (caught) {
        if (isApiProblem(caught) && caught.kind === 'cancelled') return;
        if (isApiProblem(caught) && caught.kind === 'unauthorized') return; // the shell shows that
      }
      if (controller.signal.aborted) return;
      setState('reconnecting');
      // After a break, things may have changed while we were away: reload once connected again.
      mark(ALL_TAGS);
      wait = setTimeout(() => void connect(), backoff(tries));
      tries += 1;
    };

    void connect();
    return () => {
      controller.abort();
      if (batch) clearTimeout(batch);
      if (wait) clearTimeout(wait);
    };
  }, [origin, token, dispatch]);

  return state;
}
