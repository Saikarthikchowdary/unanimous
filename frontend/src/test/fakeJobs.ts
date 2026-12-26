/**
 * A pretend backend for M4: conversations and the chat stream, jobs, reminders, the briefing,
 * notifications, uploads and the live feed. Each test sets up what it needs through `bg`.
 *
 * The chat stream follows a script: pieces of bytes (so a character can be split across two
 * pieces), then an ending: 'done' (finished and saved), 'cut' (the connection breaks), 'hang' (it
 * keeps going until the app stops it), or 'error' (an error event).
 */
import { http, HttpResponse } from 'msw';
import type {
  ChatMessage,
  Conversation,
  Job,
  JobKind,
  Notification,
  Schedule,
  TurnData,
  Upload,
} from '../api/types';
import { BACKEND } from './fixtures';

const V2 = `${BACKEND}/api/v2`;
const enc = new TextEncoder();

export interface ChatScript {
  /** text pieces, or raw bytes (to split a character) */
  pieces: (string | Uint8Array)[];
  end: 'done' | 'cut' | 'hang' | 'error';
  errorMessage?: string;
  /** the finished reply, when the pieces are raw bytes */
  reply?: string;
  /** milliseconds between pieces */
  gap?: number;
  /** M5: what the finished turn says (model, cost, actions, request ids...) */
  turn?: Partial<TurnData>;
  /** M5: the error event's details (e.g. every try when no model could answer) */
  errorDetails?: Record<string, unknown>;
}

export const bg = {
  conversations: new Map<string, Conversation & { messages: ChatMessage[] }>(),
  chatScripts: [] as ChatScript[],
  chatBodies: [] as { message: string; conversation_id?: string }[],
  chatAborted: 0,
  chatAssistants: [] as string[],
  jobs: [] as Job[],
  kinds: [] as JobKind[],
  reminders: [] as Schedule[],
  briefing: null as Schedule | null,
  notifications: [] as Notification[],
  uploads: new Map<string, Upload & { data: Uint8Array }>(),
  pieces: [] as { id: string; range: string; bytes: number }[],
  /** upload ids whose next piece should hang until aborted (to pause in the middle) */
  slowPieces: false,
  rejectOnCheck: null as string | null,
  requests: [] as { method: string; path: string; body: unknown }[],
  seq: 0,
  reset() {
    this.conversations.clear();
    this.chatScripts.length = 0;
    this.chatBodies.length = 0;
    this.chatAborted = 0;
    this.chatAssistants.length = 0;
    this.jobs.length = 0;
    this.kinds.length = 0;
    this.reminders.length = 0;
    this.briefing = null;
    this.notifications.length = 0;
    this.uploads.clear();
    this.pieces.length = 0;
    this.slowPieces = false;
    this.rejectOnCheck = null;
    this.requests.length = 0;
    this.seq = 0;
  },
};

const NOW = '2026-12-26T06:00:00Z';

export function seedConversation(title: string, messages: [ChatMessage['role'], string][]): string {
  const id = `c${++bg.seq}`;
  bg.conversations.set(id, {
    id,
    title,
    pinned: false,
    last_activity_at: NOW,
    created_at: NOW,
    version: 1,
    messages: messages.map(([role, content], i) => ({
      id: `${id}m${i}`,
      conversation_id: id,
      role,
      content,
      created_at: NOW,
      data: role === 'assistant' ? { model: 'claude-sonnet', cost_usd: '0.0021' } : null,
    })),
  });
  return id;
}

export function seedJob(values: Partial<Job> & { kind: string }): Job {
  const job: Job = {
    id: ++bg.seq,
    status: 'queued',
    priority: 50,
    attempts: 0,
    max_attempts: 3,
    run_at: NOW,
    created_at: NOW,
    started_at: null,
    finished_at: null,
    cancel_requested: false,
    progress: null,
    result: null,
    last_error: null,
    note: null,
    schedule_id: null,
    payload: {},
    attempt_log: [],
    ...values,
  };
  bg.jobs.push(job);
  return job;
}

export function seedKind(values: Partial<JobKind> & { kind: string }): JobKind {
  const kind: JobKind = {
    description: values.kind,
    priority: 50,
    max_attempts: 3,
    concurrency: null,
    missed_once: 'run_late',
    missed_repeating: 'merge',
    why: '',
    paused: false,
    running: 0,
    ...values,
  };
  bg.kinds.push(kind);
  return kind;
}

export function seedReminder(values: Partial<Schedule> & { title: string }): Schedule {
  const r: Schedule = {
    id: `r${++bg.seq}`,
    type: 'reminder',
    kind: 'reminder.fire',
    note: '',
    start_local: '2026-12-27T09:00:00',
    timezone: 'Asia/Kolkata',
    floating: false,
    zone_now: 'Asia/Kolkata',
    rule: null,
    enabled: true,
    next_run_at: '2026-12-27T03:30:00Z',
    next_run_local: '2026-12-27T09:00:00',
    last_run_at: null,
    last_occurrence: null,
    fired_count: 0,
    created_at: NOW,
    ...values,
  };
  bg.reminders.push(r);
  return r;
}

const sse = (event: string, data: unknown) =>
  enc.encode(`event: ${event}\ndata: ${JSON.stringify(data)}\n\n`);
const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));

function chatStream(request: Request, script: ChatScript, conversationId: string, message: string) {
  let stopped = false;
  const onAbort = () => {
    if (!stopped) bg.chatAborted += 1;
    stopped = true;
  };
  request.signal.addEventListener('abort', onAbort);
  return new ReadableStream<Uint8Array>({
    async start(controller) {
      let n = 0;
      let reply = '';
      for (const piece of script.pieces) {
        if (stopped) return;
        n += 1;
        if (typeof piece === 'string') {
          reply += piece;
          controller.enqueue(sse('chunk', { n, text: piece }));
        } else {
          controller.enqueue(piece);
        }
        await wait(script.gap ?? 5);
      }
      if (stopped) return;
      if (script.end === 'done') {
        const convo = bg.conversations.get(conversationId)!;
        const id = `${conversationId}m${convo.messages.length}`;
        convo.messages.push({
          id,
          conversation_id: conversationId,
          role: 'assistant',
          content: script.reply ?? reply,
          created_at: NOW,
          data: { model: 'claude-sonnet', cost_usd: '0.0020', ...script.turn },
        });
        controller.enqueue(
          sse('done', {
            chunks: n,
            result: {
              conversation_id: conversationId,
              message_id: id,
              reply: script.reply ?? reply,
              model: 'claude-sonnet',
              cost_usd: '0.0020',
              fallback_used: false,
              warnings: [],
              actions: [],
              ...script.turn,
            },
          }),
        );
        controller.close();
      } else if (script.end === 'error') {
        controller.enqueue(
          sse('error', {
            code: 'llm_unavailable',
            message: script.errorMessage ?? 'Every model failed.',
            details: script.errorDetails ?? {},
          }),
        );
        controller.close();
      } else if (script.end === 'cut') {
        await wait(40); // let the app read what was sent (an error throws away unread pieces)
        controller.error(new Error('connection reset'));
      } else {
        // 'hang': keep the stream open, sending a piece now and then, until the app stops it
        while (!stopped) {
          await wait(20);
          if (stopped) break;
          try {
            controller.enqueue(sse('chunk', { n: ++n, text: '.' }));
          } catch {
            onAbort();
          }
        }
      }
      void message;
    },
    cancel() {
      onAbort();
    },
  });
}

const json = async (request: Request) => {
  const text = await request.clone().text();
  const body = text ? (JSON.parse(text) as unknown) : null;
  bg.requests.push({ method: request.method, path: new URL(request.url).pathname, body });
  return body;
};

const notFound = (what: string) =>
  HttpResponse.json(
    { error: { code: 'not_found', message: `${what} not found`, details: {}, request_id: 'r' } },
    { status: 404 },
  );

const page = <T>(items: T[]) => ({ items, count: items.length, limit: 200, offset: 0, next_offset: null });

export const jobsHandlers = [
  // ---------- chat ----------
  http.get(`${V2}/conversations`, () =>
    HttpResponse.json([...bg.conversations.values()].reverse().map(({ messages: _m, ...c }) => c)),
  ),
  http.get(`${V2}/conversations/:id`, ({ params }) => {
    const c = bg.conversations.get(String(params.id));
    return c ? HttpResponse.json({ ...c, summary: null }) : notFound('conversation');
  }),
  http.post(`${V2}/assistants/:name/chat/stream`, async ({ request }) => {
    const body = (await json(request)) as { message: string; conversation_id?: string };
    bg.chatBodies.push(body);
    bg.chatAssistants.push(new URL(request.url).pathname.split('/')[4] ?? '');
    let id = body.conversation_id;
    if (!id) id = seedConversation(body.message.slice(0, 40), []);
    const convo = bg.conversations.get(id)!;
    const last = convo.messages.at(-1);
    if (!(last?.role === 'user' && last.content === body.message)) {
      convo.messages.push({
        id: `${id}m${convo.messages.length}`,
        conversation_id: id,
        role: 'user',
        content: body.message,
        created_at: NOW,
        data: null,
      });
    }
    const script = bg.chatScripts.shift() ?? { pieces: ['Hello'], end: 'done' };
    return new HttpResponse(chatStream(request, script, id, body.message), {
      headers: { 'Content-Type': 'text/event-stream' },
    });
  }),

  // ---------- live feed: stays open, quiet ----------
  http.get(`${V2}/feed`, ({ request }) => {
    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(enc.encode(': hello\n\n'));
        request.signal.addEventListener('abort', () => {
          try {
            controller.close();
          } catch {
            /* already closed */
          }
        });
      },
    });
    return new HttpResponse(stream, { headers: { 'Content-Type': 'text/event-stream' } });
  }),

  // ---------- jobs ----------
  http.get(`${V2}/activity`, () => {
    const count = (s: string) => bg.jobs.filter((j) => j.status === s).length;
    return HttpResponse.json({
      seq: 0,
      now: NOW,
      workers: { limit: 2, busy_here: count('running') },
      jobs: {
        counts: {
          queued: count('queued'),
          running: count('running'),
          succeeded: count('succeeded'),
          dead: count('dead'),
          cancelled: count('cancelled'),
          dropped: count('dropped'),
          due: count('queued'),
          waiting: 0,
        },
        running: [],
        next: [],
        failing: [],
      },
      paused_kinds: bg.kinds.filter((k) => k.paused).map((k) => k.kind),
    });
  }),
  http.get(`${V2}/jobs/kinds`, () => HttpResponse.json(bg.kinds)),
  http.post(`${V2}/jobs/kinds/:kind/:what`, async ({ request, params }) => {
    await json(request);
    const k = bg.kinds.find((x) => x.kind === params.kind);
    if (k) k.paused = params.what === 'pause';
    return HttpResponse.json(bg.kinds);
  }),
  http.get(`${V2}/jobs`, () => HttpResponse.json(page([...bg.jobs].reverse()))),
  http.get(`${V2}/jobs/:id`, ({ params }) => {
    const j = bg.jobs.find((x) => x.id === Number(params.id));
    return j ? HttpResponse.json(j) : notFound('job');
  }),
  http.post(`${V2}/jobs/:id/cancel`, async ({ request, params }) => {
    await json(request);
    const j = bg.jobs.find((x) => x.id === Number(params.id));
    if (!j) return notFound('job');
    if (j.status === 'running') j.cancel_requested = true;
    else j.status = 'cancelled';
    return HttpResponse.json(j, { status: j.status === 'running' ? 202 : 200 });
  }),
  http.post(`${V2}/jobs/:id/retry`, async ({ request, params }) => {
    await json(request);
    const j = bg.jobs.find((x) => x.id === Number(params.id));
    if (!j) return notFound('job');
    Object.assign(j, { status: 'queued', attempts: 0, last_error: null, note: 'tried again by you' });
    return HttpResponse.json(j);
  }),

  // ---------- reminders and briefing ----------
  http.get(`${V2}/reminders`, () => HttpResponse.json(bg.reminders)),
  http.post(`${V2}/reminders`, async ({ request }) => {
    const body = (await json(request)) as { title: string; at: string; repeat?: string; note?: string };
    const r = seedReminder({
      title: body.title,
      rule: body.repeat ?? null,
      note: body.note ?? '',
      next_run_at: body.at,
    });
    return HttpResponse.json(r, { status: 201 });
  }),
  http.patch(`${V2}/reminders/:id`, async ({ request, params }) => {
    const body = (await json(request)) as Record<string, unknown>;
    const r = bg.reminders.find((x) => x.id === params.id);
    if (!r) return notFound('reminder');
    if ('title' in body) r.title = String(body.title);
    if ('note' in body) r.note = String(body.note);
    if ('repeat' in body) r.rule = (body.repeat as string | null) ?? null;
    if ('at' in body) r.next_run_at = String(body.at);
    if ('enabled' in body) r.enabled = Boolean(body.enabled);
    return HttpResponse.json(r);
  }),
  http.delete(`${V2}/schedules/:id`, async ({ request, params }) => {
    await json(request);
    const i = bg.reminders.findIndex((x) => x.id === params.id);
    if (i >= 0) bg.reminders.splice(i, 1);
    return new HttpResponse(null, { status: 204 });
  }),
  http.get(`${V2}/briefing/schedule`, () =>
    bg.briefing ? HttpResponse.json(bg.briefing) : notFound('schedule'),
  ),
  http.put(`${V2}/briefing/schedule`, async ({ request }) => {
    const body = (await json(request)) as { time: string };
    bg.briefing = seedReminder({
      title: 'Daily briefing',
      type: 'briefing',
      kind: 'briefing.daily',
      floating: true,
      timezone: null,
      start_local: `2026-12-27T${body.time.padStart(5, '0')}:00`,
      rule: 'FREQ=DAILY',
    });
    bg.reminders.pop();
    return HttpResponse.json(bg.briefing);
  }),
  http.delete(`${V2}/briefing/schedule`, () => {
    bg.briefing = null;
    return new HttpResponse(null, { status: 204 });
  }),
  http.get(`${V2}/notifications`, () => HttpResponse.json(page(bg.notifications))),

  // ---------- uploads ----------
  http.get(`${V2}/uploads`, () => HttpResponse.json([...bg.uploads.values()].map(({ data: _d, ...u }) => u))),
  http.post(`${V2}/uploads`, async ({ request }) => {
    const body = (await json(request)) as {
      filename: string;
      size: number;
      workspace: string;
      action: string;
    };
    if (body.filename.toLowerCase().endsWith('.exe')) {
      return HttpResponse.json(
        {
          error: {
            code: 'invalid_input',
            message: 'blocked: not a document type (.exe)',
            details: {},
            request_id: 'r',
          },
        },
        { status: 422 },
      );
    }
    const id = `u${++bg.seq}`;
    const u: Upload & { data: Uint8Array } = {
      id,
      filename: body.filename,
      size: body.size,
      received: 0,
      next_offset: 0,
      remaining: body.size,
      max_chunk_bytes: 4,
      status: 'receiving',
      workspace: body.workspace,
      folder: '',
      action: body.action,
      detected: null,
      reason: null,
      notes: [],
      stored_path: null,
      job_id: null,
      created_at: NOW,
      expires_at: NOW,
      data: new Uint8Array(body.size),
    };
    bg.uploads.set(id, u);
    return HttpResponse.json(strip(u), { status: 201 });
  }),
  http.get(`${V2}/uploads/:id`, ({ params }) => {
    const u = bg.uploads.get(String(params.id));
    if (!u) return notFound('upload');
    if (u.status === 'checking') {
      if (bg.rejectOnCheck) Object.assign(u, { status: 'rejected', reason: bg.rejectOnCheck });
      else Object.assign(u, { status: 'stored', stored_path: u.filename });
    }
    return HttpResponse.json(strip(u));
  }),
  http.put(`${V2}/uploads/:id`, async ({ request, params }) => {
    const u = bg.uploads.get(String(params.id));
    if (!u) return notFound('upload');
    const range = request.headers.get('Content-Range') ?? '';
    const m = /^bytes (\d+)-(\d+)\/(\d+)$/.exec(range);
    const bytes = new Uint8Array(await request.arrayBuffer());
    if (bg.slowPieces) {
      // wait until the app gives up on this piece (pause); it never arrives
      await new Promise<void>((resolve) => request.signal.addEventListener('abort', () => resolve()));
      return HttpResponse.json(strip(u));
    }
    const first = Number(m?.[1]);
    if (!m || first !== u.received || bytes.length !== Number(m[2]) - first + 1) {
      return HttpResponse.json(
        { error: { code: 'invalid_input', message: 'bad range', details: {}, request_id: 'r' } },
        { status: 422 },
      );
    }
    bg.pieces.push({ id: u.id, range, bytes: bytes.length });
    u.data.set(bytes, first);
    u.received += bytes.length;
    u.remaining = u.size - u.received;
    u.next_offset = u.received < u.size ? u.received : null;
    if (u.received === u.size) u.status = 'checking';
    return HttpResponse.json(strip(u));
  }),
  http.delete(`${V2}/uploads/:id`, async ({ request, params }) => {
    await json(request);
    const u = bg.uploads.get(String(params.id));
    if (!u) return notFound('upload');
    Object.assign(u, { status: 'cancelled', next_offset: null });
    return HttpResponse.json(strip(u));
  }),
];

function strip(u: Upload & { data: Uint8Array }): Upload {
  const { data: _d, ...rest } = u;
  return rest;
}

/** Bytes of `text` cut into pieces of `size` bytes: characters end up split across pieces. */
export function byteSplit(eventText: string, size: number): Uint8Array[] {
  const all = enc.encode(eventText);
  const out: Uint8Array[] = [];
  for (let i = 0; i < all.length; i += size) out.push(all.slice(i, i + size));
  return out;
}
export const sseText = (event: string, data: unknown) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`;
