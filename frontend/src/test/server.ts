import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { BACKEND, TOKEN, settingsView, status } from './fixtures';
import { recordHandlers } from './fakeRecords';
import { calendarHandlers } from './fakeCalendar';
import { jobsHandlers } from './fakeJobs';
import { llmHandlers } from './fakeLlm';
import { knowledgeHandlers } from './fakeKnowledge';
import { workflowHandlers } from './fakeWorkflows';

const authed = (request: Request) => request.headers.get('Authorization') === `Bearer ${TOKEN}`;
const refused = () =>
  HttpResponse.json(
    { error: { code: 'unauthorized', message: 'missing or wrong token', details: {}, request_id: 'r1' } },
    { status: 401 },
  );

/** A pretend backend at 127.0.0.1:8765 with the right token TOKEN. Tests change it with server.use(...). */
export const handlers = [
  http.get(`${BACKEND}/health`, () => HttpResponse.json({ status: 'ok' })),
  http.get(`${BACKEND}/api/v2/status`, ({ request }) =>
    authed(request) ? HttpResponse.json(status()) : refused(),
  ),
  http.get(`${BACKEND}/api/v2/settings`, ({ request }) =>
    authed(request) ? HttpResponse.json(settingsView(), { headers: { ETag: '"v1"' } }) : refused(),
  ),
];

export const server = setupServer(
  ...handlers,
  ...recordHandlers,
  ...calendarHandlers,
  ...jobsHandlers,
  ...llmHandlers,
  ...knowledgeHandlers,
  ...workflowHandlers,
);

/** Every URL the app asked for during a test. */
export const seenUrls: string[] = [];
server.events.on('request:start', ({ request }) => {
  seenUrls.push(request.url);
});
