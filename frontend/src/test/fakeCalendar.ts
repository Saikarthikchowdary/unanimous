/**
 * A small in-memory copy of the backend's calendar and allowed-folder rules, for tests.
 * Repeats: FREQ=DAILY/WEEKLY (BYDAY, COUNT, UNTIL) on the wall clock of the event's own zone, like the
 * backend. Exceptions, clashes, the series split and a fixed phrase table for /time/parse.
 */
import { http, HttpResponse } from 'msw';
import { BACKEND } from './fixtures';
import { wallAt, wallToUtc } from '../lib/tz';

export interface Ev {
  id: string;
  version: number;
  title: string;
  start_at: string;
  end_at: string;
  timezone: string;
  location: string;
  recurrence: string | null;
  exceptions: Record<string, { cancelled: true } | { start_at: string; end_at: string }>;
  project_id: string | null;
  created_at: string;
  updated_at: string;
}

export const cal = {
  events: new Map<string, Ev>(),
  requests: [] as { method: string; path: string; body: unknown; headers: Record<string, string> }[],
  /** text -> answer for GET /time/parse */
  phrases: new Map<string, string>(),
  workspaces: new Map<string, string>(),
  folders: new Map<string, { name: string; path: string; type: 'file' | 'folder'; size: number | null }[]>(),
  seq: 0,
  reset() {
    this.events.clear();
    this.requests.length = 0;
    this.phrases.clear();
    this.workspaces.clear();
    this.folders.clear();
    this.seq = 0;
  },
};

const pad = (n: number) => String(n).padStart(2, '0');
const keyOf = (ms: number, zone: string) => {
  const w = wallAt(ms, zone);
  return `${w.year}-${pad(w.month)}-${pad(w.day)}T${pad(w.hour)}:${pad(w.minute)}`;
};
const CODES = ['SU', 'MO', 'TU', 'WE', 'TH', 'FR', 'SA'];

export function seedEvent(values: Partial<Ev> & { title: string; start_at: string; end_at: string }): Ev {
  const id = `e${++cal.seq}`;
  const ev: Ev = {
    id,
    version: 1,
    timezone: 'Asia/Kolkata',
    location: '',
    recurrence: null,
    exceptions: {},
    project_id: null,
    created_at: '2026-03-01T00:00:00Z',
    updated_at: '2026-03-01T00:00:00Z',
    ...values,
  };
  cal.events.set(id, ev);
  return ev;
}

/** Original starts (UTC ms) of an event's series, up to `limit`. */
function starts(ev: Ev, limit: number): number[] {
  const first = Date.parse(ev.start_at);
  if (!ev.recurrence) return [first];
  const rule = new Map(ev.recurrence.split(';').map((p) => p.split('=') as [string, string]));
  const w0 = wallAt(first, ev.timezone);
  const until = rule.get('UNTIL');
  const untilMs = until
    ? Date.parse(until.replace(/^(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})Z$/, '$1-$2-$3T$4:$5:$6Z'))
    : Infinity;
  const count = Number(rule.get('COUNT') ?? Infinity);
  const days = (
    rule.get('BYDAY') ??
    CODES[new Date(Date.UTC(w0.year, w0.month - 1, w0.day)).getUTCDay()] ??
    'MO'
  ).split(',');
  const daily = rule.get('FREQ') === 'DAILY';
  const out: number[] = [];
  for (let i = 0; i < 800 && out.length < Math.min(count, 400); i += 1) {
    const day = new Date(Date.UTC(w0.year, w0.month - 1, w0.day + i));
    if (!daily && !days.includes(CODES[day.getUTCDay()] ?? '')) continue;
    const ms = wallToUtc(
      {
        year: day.getUTCFullYear(),
        month: day.getUTCMonth() + 1,
        day: day.getUTCDate(),
        hour: w0.hour,
        minute: w0.minute,
      },
      ev.timezone,
    );
    if (ms > untilMs || ms > limit) break;
    out.push(ms);
  }
  return out;
}

function occurrences(ev: Ev, from: number, to: number) {
  const length = Date.parse(ev.end_at) - Date.parse(ev.start_at);
  const found = [];
  for (const s of starts(ev, to + 86_400_000 * 2)) {
    const key = keyOf(s, ev.timezone);
    const change = ev.exceptions[key];
    if (change && 'cancelled' in change) continue;
    const start = change ? Date.parse(change.start_at) : s;
    const end = change ? Date.parse(change.end_at) : s + length;
    if (start < to && end > from) {
      found.push({
        event_id: ev.id,
        title: ev.title,
        location: ev.location,
        start_at: new Date(start).toISOString(),
        end_at: new Date(end).toISOString(),
        start_local: keyOf(start, ev.timezone) + ':00',
        end_local: keyOf(end, ev.timezone) + ':00',
        timezone: ev.timezone,
        recurring: Boolean(ev.recurrence),
        occurrence: key,
        moved: Boolean(change),
      });
    }
  }
  return found;
}

function allIn(from: number, to: number) {
  return [...cal.events.values()]
    .flatMap((e) => occurrences(e, from, to))
    .sort((a, b) => a.start_at.localeCompare(b.start_at));
}

function clashes(from: number, to: number) {
  const occ = allIn(from, to);
  const out = [];
  for (let i = 0; i < occ.length; i += 1) {
    for (let j = i + 1; j < occ.length; j += 1) {
      const a = occ[i]!;
      const b = occ[j]!;
      const overlap =
        Math.min(Date.parse(a.end_at), Date.parse(b.end_at)) -
        Math.max(Date.parse(a.start_at), Date.parse(b.start_at));
      if (overlap > 0 && a.event_id !== b.event_id) {
        const side = (o: typeof a) => ({
          event_id: o.event_id,
          title: o.title,
          occurrence: o.occurrence,
          start_at: o.start_at,
          end_at: o.end_at,
        });
        out.push({ first: side(a), second: side(b), overlap_minutes: overlap / 60_000 });
      }
    }
  }
  return out;
}

const fail = (status: number, code: string, message: string) =>
  HttpResponse.json({ error: { code, message, details: {}, request_id: 'r' } }, { status });

async function log(request: Request) {
  const body =
    request.method === 'GET' || request.method === 'DELETE'
      ? null
      : await request
          .clone()
          .json()
          .catch(() => null);
  cal.requests.push({
    method: request.method,
    path: new URL(request.url).pathname,
    body,
    headers: Object.fromEntries(request.headers.entries()),
  });
  return body as Record<string, unknown> | null;
}

const withClashes = (ev: Ev) => ({ ...ev, clashes: [] });
const checkVersion = (ev: Ev, request: Request) => request.headers.get('If-Match') === `"${ev.version}"`;
const V2 = `${BACKEND}/api/v2`;

export const calendarHandlers = [
  http.get(`${V2}/events/occurrences`, ({ request }) => {
    const url = new URL(request.url);
    return HttpResponse.json(
      allIn(Date.parse(url.searchParams.get('start') ?? ''), Date.parse(url.searchParams.get('end') ?? '')),
    );
  }),
  http.get(`${V2}/events/clashes`, ({ request }) => {
    const url = new URL(request.url);
    return HttpResponse.json(
      clashes(Date.parse(url.searchParams.get('start') ?? ''), Date.parse(url.searchParams.get('end') ?? '')),
    );
  }),
  http.get(`${V2}/time/parse`, ({ request }) => {
    const text = new URL(request.url).searchParams.get('text') ?? '';
    const at = cal.phrases.get(text.toLowerCase());
    return HttpResponse.json({ text, understood: Boolean(at), at: at ?? null, all_day: at ? false : null });
  }),
  http.get(`${V2}/events/:id`, ({ params }) => {
    const ev = cal.events.get(String(params.id));
    return ev ? HttpResponse.json(ev) : fail(404, 'not_found', 'no such event');
  }),
  http.post(`${V2}/events`, async ({ request }) => {
    const body = (await log(request)) as Partial<Ev> & { title: string; start_at: string; end_at: string };
    return HttpResponse.json(withClashes(seedEvent({ ...body, timezone: body.timezone ?? 'Asia/Kolkata' })), {
      status: 201,
    });
  }),
  http.patch(`${V2}/events/:id`, async ({ request, params }) => {
    const body = (await log(request)) as Partial<Ev>;
    const ev = cal.events.get(String(params.id));
    if (!ev) return fail(404, 'not_found', 'no such event');
    if (!checkVersion(ev, request)) return fail(409, 'conflict', 'changed elsewhere');
    Object.assign(ev, body, { version: ev.version + 1 });
    return HttpResponse.json(withClashes(ev));
  }),
  http.put(`${V2}/events/:id/occurrences/:occ`, async ({ request, params }) => {
    const body = (await log(request)) as { start_at: string; end_at: string };
    const ev = cal.events.get(String(params.id));
    if (!ev) return fail(404, 'not_found', 'no such event');
    ev.exceptions = { ...ev.exceptions, [String(params.occ)]: body };
    ev.version += 1;
    return HttpResponse.json(withClashes(ev));
  }),
  http.delete(`${V2}/events/:id/occurrences/:occ`, async ({ request, params }) => {
    await log(request);
    const ev = cal.events.get(String(params.id));
    if (!ev) return fail(404, 'not_found', 'no such event');
    ev.exceptions = { ...ev.exceptions, [String(params.occ)]: { cancelled: true } };
    ev.version += 1;
    return HttpResponse.json(withClashes(ev));
  }),
  http.post(`${V2}/events/:id/occurrences/:occ/restore`, async ({ request, params }) => {
    await log(request);
    const ev = cal.events.get(String(params.id));
    if (!ev) return fail(404, 'not_found', 'no such event');
    const rest = { ...ev.exceptions };
    delete rest[String(params.occ)];
    ev.exceptions = rest;
    ev.version += 1;
    return HttpResponse.json(withClashes(ev));
  }),
  http.post(`${V2}/events/:id/split`, async ({ request, params }) => {
    const body = (await log(request)) as { occurrence: string; changes: Partial<Ev> };
    const ev = cal.events.get(String(params.id));
    if (!ev) return fail(404, 'not_found', 'no such event');
    const cut = wallToUtc(
      {
        year: Number(body.occurrence.slice(0, 4)),
        month: Number(body.occurrence.slice(5, 7)),
        day: Number(body.occurrence.slice(8, 10)),
        hour: Number(body.occurrence.slice(11, 13)),
        minute: Number(body.occurrence.slice(14, 16)),
      },
      ev.timezone,
    );
    const length = Date.parse(ev.end_at) - Date.parse(ev.start_at);
    const series = seedEvent({
      ...ev,
      start_at: new Date(cut).toISOString(),
      end_at: new Date(cut + length).toISOString(),
      exceptions: {},
      ...body.changes,
    });
    ev.recurrence = `${ev.recurrence};UNTIL=${new Date(cut - 60_000).toISOString().replace(/[-:]/g, '').slice(0, 15)}Z`;
    ev.version += 1;
    return HttpResponse.json({ previous: ev, series: withClashes(series), dropped_exceptions: [] });
  }),
  http.delete(`${V2}/events/:id`, async ({ request, params }) => {
    await log(request);
    const ev = cal.events.get(String(params.id));
    if (!ev) return fail(404, 'not_found', 'no such event');
    cal.events.delete(ev.id);
    return HttpResponse.json(ev);
  }),

  // ---------- allowed folders ----------
  http.get(`${V2}/files`, () =>
    HttpResponse.json([...cal.workspaces].sort().map(([name, path]) => ({ name, path, available: true }))),
  ),
  http.post(`${V2}/files/workspaces`, async ({ request }) => {
    const body = (await log(request)) as { path: string; name?: string };
    if (!/^[A-Za-z]:\\/.test(body.path)) {
      return HttpResponse.json(
        {
          error: {
            code: 'validation_error',
            message: 'give the full path of the folder',
            details: { problems: [{ field: 'path', problem: 'give the full path of the folder' }] },
            request_id: 'r',
          },
        },
        { status: 422 },
      );
    }
    const name = body.name ?? body.path.split('\\').pop() ?? 'folder';
    cal.workspaces.set(name, body.path);
    return HttpResponse.json([...cal.workspaces].map(([n, p]) => ({ name: n, path: p, available: true })));
  }),
  http.delete(`${V2}/files/workspaces/:name`, async ({ request, params }) => {
    await log(request);
    cal.workspaces.delete(String(params.name));
    return HttpResponse.json([...cal.workspaces].map(([n, p]) => ({ name: n, path: p, available: true })));
  }),
  http.post(`${V2}/files/locate`, async ({ request }) => {
    const { path } = (await log(request)) as { path: string };
    for (const [name, root] of cal.workspaces) {
      if (
        path.toLowerCase() === root.toLowerCase() ||
        path.toLowerCase().startsWith(root.toLowerCase() + '\\')
      ) {
        return HttpResponse.json({
          inside: true,
          workspace: name,
          path: path
            .slice(root.length + 1)
            .split('\\')
            .join('/'),
        });
      }
    }
    return HttpResponse.json({ inside: false });
  }),
  http.get(`${V2}/files/:ws`, ({ request, params }) => {
    const path = new URL(request.url).searchParams.get('path') ?? '';
    const listing = cal.folders.get(`${String(params.ws)}:${path}`);
    return listing
      ? HttpResponse.json(listing.map((e) => ({ ...e, modified_at: '2026-03-03T04:00:00Z' })))
      : fail(404, 'not_found', `'${path}' not found in workspace`);
  }),
];
