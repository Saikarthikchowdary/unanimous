/**
 * A pretend backend for M7: runs with their steps (parallel parts included), resume, replay,
 * branch and compare; the presentation page; meetings and trends; and memories with "why".
 * `seedFailedMeetingRun()` sets up the brief's scenario: a meeting run failed halfway, in one of
 * three parts that ran side by side.
 */
import { http, HttpResponse } from 'msw';
import type {
  Commitment,
  MeetingDetail,
  MeetingTrends,
  Memory,
  Run,
  RunCompare,
  RunStep,
} from '../api/types';
import { BACKEND } from './fixtures';

const V2 = `${BACKEND}/api/v2`;
const at = (s: number) => new Date(Date.UTC(2026, 11, 26, 9, 0, s)).toISOString();
const PARALLEL = ['analyze_segment', 'analyze_segment', 'analyze_segment'];
const problem = (status: number, code: string, message: string) =>
  HttpResponse.json({ error: { code, message, details: {}, request_id: 'r' } }, { status });

export const wf = {
  runs: new Map<string, Run>(),
  steps: new Map<string, RunStep[]>(),
  artifact: '',
  meetings: [] as MeetingDetail[],
  trends: null as MeetingTrends | null,
  memories: [] as Memory[],
  replays: [] as Record<string, unknown>[],
  started: [] as Record<string, unknown>[],
  patches: [] as { id: string; body: unknown; ifMatch: string | null }[],
  deletes: [] as { id: string; forever: boolean }[],
  seq: 0,
  reset() {
    this.runs.clear();
    this.steps.clear();
    this.artifact = '';
    this.meetings = [];
    this.trends = null;
    this.memories = [];
    this.replays = [];
    this.started = [];
    this.patches = [];
    this.deletes = [];
    this.seq = 0;
  },
};

const step = (
  number: number,
  after: string[],
  next: string[],
  s: number,
  extra: Partial<RunStep> = {},
): RunStep => ({
  number,
  checkpoint_id: `cp${number}`,
  after,
  next,
  created_at: at(s),
  source: 'loop',
  keys: [],
  ...extra,
});

export function seedRun(values: Partial<Run> & { id: string }, steps: RunStep[] = []): Run {
  const run: Run = {
    kind: 'meeting',
    status: 'succeeded',
    mode: 'new',
    thread_id: values.id,
    parent_run_id: null,
    from_checkpoint_id: null,
    apply: true,
    label: '',
    variant: {},
    input: {
      transcript: 'Asha: We ship on Friday.\nRavi: I will write the release notes.',
      title: 'Weekly sync',
    },
    changes: null,
    output: null,
    issues: [],
    progress: { model_calls: 4, cost_usd: '0.0120' },
    error: null,
    error_kind: null,
    created_at: at(0),
    started_at: at(0),
    finished_at: at(6),
    ...values,
  };
  wf.runs.set(run.id, run);
  wf.steps.set(run.id, steps);
  return run;
}

const firstHalf = () => [
  step(0, ['(start)'], ['__start__'], 0),
  step(1, ['__start__'], ['parse'], 0),
  step(2, ['parse'], PARALLEL, 1),
  step(3, PARALLEL, ['gather'], 5, {
    parts: [
      { index: 0, ok: true, error: null, kind: null, attempts: 1 },
      {
        index: 1,
        ok: false,
        error: 'the model did not answer within 30 seconds',
        kind: 'timeout',
        attempts: 2,
      },
      { index: 2, ok: true, error: null, kind: null, attempts: 1 },
    ],
  }),
];
const secondHalf = (from: number, s: number) => [
  step(from, ['gather'], ['summarize'], s),
  step(from + 1, ['summarize'], ['save'], s + 2),
  step(from + 2, ['save'], [], s + 3),
];

export function seedFailedMeetingRun(): Run {
  return seedRun(
    {
      id: 'run1aaaa',
      status: 'failed',
      error: 'only 2 of 3 parts of the transcript were analysed',
      finished_at: at(5),
    },
    firstHalf(),
  );
}

export function seedMeeting(): MeetingDetail {
  const said = { speaker: 'Ravi', turn: 2, quote: 'I will write the release notes.' };
  const commitment: Commitment = {
    id: 'cm1',
    meeting_id: 'mt1',
    text: 'Write the release notes',
    owner: 'Ravi',
    said_by: 'Ravi',
    quote: 'I will write the release notes.',
    due_phrase: 'by Friday',
    due_at: null,
    status: 'open',
    mine: true,
    task_id: 'task9',
    owner_history: [],
    seen_in: ['mt1'],
  };
  const meeting: MeetingDetail = {
    id: 'mt1',
    title: 'Weekly sync',
    held_on: '2026-12-21',
    series: 'weekly',
    participants: ['Asha', 'Ravi'],
    source: 'pasted',
    summary: 'The team agreed to ship on Friday.',
    decisions: [{ text: 'Ship on Friday', speaker: 'Asha', turn: 1, quote: 'We ship on Friday.' }],
    topics: ['release'],
    statements: [],
    run_id: 'run1aaaa',
    commitments: [commitment],
    by_person: { Asha: [{ speaker: 'Asha', turn: 1, quote: 'We ship on Friday.' }], Ravi: [said] },
  };
  wf.meetings.push(meeting);
  wf.trends = {
    series: ['weekly'],
    meetings: [
      {
        id: 'mt0',
        title: 'Weekly sync',
        date: '2026-12-14',
        decisions: [],
        topics: ['release'],
        new_commitments: 2,
      },
      {
        id: 'mt1',
        title: 'Weekly sync',
        date: '2026-12-21',
        decisions: [],
        topics: ['release'],
        new_commitments: 1,
      },
    ],
    topics: [{ topic: 'release', meetings: 2, first: '2026-12-14', last: '2026-12-21' }],
    recurring_topics: ['release'],
    slipping: [{ id: 'cm0', text: 'Fix the login page', owner: 'Asha', meetings: 3 }],
    owner_changes: [],
    open: [],
  };
  return meeting;
}

export function seedMemory(values: Partial<Memory> & { id: string; content: string }): Memory {
  const memory: Memory = {
    category: 'fact',
    confidence: 0.8,
    source: 'chat',
    conversation_id: null,
    pinned: false,
    status: 'active',
    subject: 'work',
    source_ref: null,
    source_quote: '',
    confidence_reason: '',
    valid_until: null,
    superseded_by: null,
    merged_from: [],
    flags: [],
    version: 1,
    created_at: at(0),
    updated_at: at(0),
    ...values,
  };
  wf.memories.push(memory);
  return memory;
}

const json = async (request: Request) =>
  ((await request.json().catch(() => ({}))) ?? {}) as Record<string, unknown>;

export const workflowHandlers = [
  http.get(`${V2}/runs`, () => HttpResponse.json([...wf.runs.values()].reverse())),
  http.get(`${V2}/runs/compare`, ({ request }) => {
    const url = new URL(request.url);
    const a = wf.runs.get(url.searchParams.get('first') ?? '');
    const b = wf.runs.get(url.searchParams.get('second') ?? '');
    if (!a || !b) return problem(404, 'not_found', 'no such run');
    const side = (r: Run) => ({
      id: r.id,
      label: r.label,
      mode: r.mode,
      status: r.status,
      variant: r.variant,
      issues: r.issues ?? [],
      model_calls: r.progress?.model_calls ?? null,
      cost_usd: r.progress?.cost_usd ?? null,
      steps: wf.steps.get(r.id)?.length ?? 0,
    });
    const body: RunCompare = {
      kind: a.kind,
      first: side(a),
      second: side(b),
      sections: {
        summary: {
          both: [],
          only_first: ['The team will ship soon.'],
          only_second: ['The team agreed to ship on Friday.'],
          same: false,
        },
        actions: {
          both: ['Ravi writes the release notes'],
          only_first: [],
          only_second: ['Asha books the demo room'],
          same: false,
        },
      },
      identical: false,
    };
    return HttpResponse.json(body);
  }),
  http.get(`${V2}/runs/:id`, ({ params }) => {
    const run = wf.runs.get(String(params.id));
    return run ? HttpResponse.json(run) : problem(404, 'not_found', 'no such run');
  }),
  http.get(`${V2}/runs/:id/steps`, ({ params }) => HttpResponse.json(wf.steps.get(String(params.id)) ?? [])),
  http.get(`${V2}/runs/:id/state`, ({ params, request }) =>
    HttpResponse.json({
      run_id: params.id,
      checkpoint_id: new URL(request.url).searchParams.get('checkpoint_id'),
      next: [],
      values: { input: {}, summary: 'old summary' },
    }),
  ),
  http.get(`${V2}/runs/:id/artifact`, () =>
    wf.artifact
      ? new HttpResponse(wf.artifact, { headers: { 'Content-Type': 'text/html' } })
      : problem(404, 'not_found', 'no page'),
  ),
  http.post(`${V2}/runs`, async ({ request }) => {
    const body = await json(request);
    wf.started.push(body);
    const run = seedRun({
      id: `new${++wf.seq}aaa`,
      kind: body.kind as Run['kind'],
      status: 'queued',
      input: body.input as Record<string, unknown>,
    });
    return HttpResponse.json(run, { status: 202 });
  }),
  http.post(`${V2}/runs/:id/resume`, ({ params }) => {
    const run = wf.runs.get(String(params.id));
    if (!run) return problem(404, 'not_found', 'no such run');
    const done = { ...run, status: 'succeeded' as const, error: null, finished_at: at(9) };
    wf.runs.set(run.id, done);
    wf.steps.set(run.id, [...(wf.steps.get(run.id) ?? []), ...secondHalf(4, 6)]);
    return HttpResponse.json(done, { status: 202 });
  }),
  http.post(`${V2}/runs/:id/cancel`, ({ params }) => HttpResponse.json(wf.runs.get(String(params.id)))),
  http.post(`${V2}/runs/:id/replay`, async ({ params, request }) => {
    const body = await json(request);
    const origin = wf.runs.get(String(params.id));
    if (!origin) return problem(404, 'not_found', 'no such run');
    wf.replays.push({ id: origin.id, ...body });
    const id = `rep${++wf.seq}bbb`;
    const run = seedRun(
      {
        id,
        mode: 'replay',
        thread_id: origin.thread_id,
        parent_run_id: origin.id,
        from_checkpoint_id: (body.checkpoint_id as string) ?? null,
        apply: Boolean(body.apply),
        label: String(body.label ?? ''),
        variant: body.model ? { model: String(body.model) } : origin.variant,
        progress: { model_calls: 3, cost_usd: '0.0300' },
        started_at: at(20),
        finished_at: at(24),
      },
      [step(0, ['(start)'], ['gather'], 20), ...secondHalf(1, 21)],
    );
    return HttpResponse.json(run, { status: 202 });
  }),
  http.post(`${V2}/runs/:id/branch`, async ({ params, request }) => {
    const body = await json(request);
    const run = seedRun({
      id: `br${++wf.seq}ccc`,
      mode: 'branch',
      parent_run_id: String(params.id),
      changes: body.changes as Record<string, unknown>,
      apply: false,
    });
    return HttpResponse.json(run, { status: 202 });
  }),

  http.get(`${V2}/meetings`, () => HttpResponse.json(wf.meetings)),
  http.get(`${V2}/meetings/trends`, () =>
    HttpResponse.json(
      wf.trends ?? {
        series: [],
        meetings: [],
        topics: [],
        recurring_topics: [],
        slipping: [],
        owner_changes: [],
        open: [],
      },
    ),
  ),
  http.get(`${V2}/meetings/:id`, ({ params }) => {
    const m = wf.meetings.find((x) => x.id === params.id);
    return m ? HttpResponse.json(m) : problem(404, 'not_found', 'no such meeting');
  }),
  http.get(`${V2}/commitments`, () => HttpResponse.json(wf.meetings.flatMap((m) => m.commitments))),

  http.get(`${V2}/memories`, () => HttpResponse.json(wf.memories)),
  http.post(`${V2}/memories/tidy`, () =>
    HttpResponse.json({ id: 77, kind: 'memory.tidy', status: 'queued' }, { status: 202 }),
  ),
  http.get(`${V2}/memories/:id/why`, ({ params }) => {
    const m = wf.memories.find((x) => x.id === params.id);
    if (!m) return problem(404, 'not_found', 'no such memory');
    return HttpResponse.json({
      id: m.id,
      answer: `You said it in a chat on 3 March: “${m.source_quote}”.`,
      memory: m,
      history: [{ version: 1, action: 'learned', by: 'assistant', at: m.created_at, changed: [] }],
      you_can: ['correct', 'delete'],
    });
  }),
  http.post(`${V2}/memories/:id/confirm`, ({ params }) => {
    const m = wf.memories.find((x) => x.id === params.id)!;
    Object.assign(m, { confidence: 1, version: m.version + 1 });
    return HttpResponse.json(m);
  }),
  http.patch(`${V2}/memories/:id`, async ({ params, request }) => {
    const body = await json(request);
    wf.patches.push({ id: String(params.id), body, ifMatch: request.headers.get('If-Match') });
    const m = wf.memories.find((x) => x.id === params.id)!;
    Object.assign(m, { content: body.content, version: m.version + 1, flags: [], status: 'active' });
    return HttpResponse.json(m);
  }),
  http.delete(`${V2}/memories/:id`, ({ params, request }) => {
    const forever = new URL(request.url).searchParams.get('forever') === 'true';
    wf.deletes.push({ id: String(params.id), forever });
    wf.memories = wf.memories.filter((x) => x.id !== params.id);
    return HttpResponse.json({ id: params.id, deleted: true });
  }),
];
