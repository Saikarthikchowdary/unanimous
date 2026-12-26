/**
 * A small in-memory copy of the backend's task and note rules, for tests: versions, If-Match,
 * the merge rule (different fields merge, the same field is a 409), Idempotency-Key replay,
 * trash, history and restore. Search/sort/paging are kept simple.
 */
import { http, HttpResponse } from 'msw';
import { BACKEND } from './fixtures';

type Rec = Record<string, unknown> & {
  id: string;
  version: number;
  updated_at: string;
  deleted_at: string | null;
};
interface Hist {
  version: number;
  action: string;
  changed_fields: string[];
  actor: string;
  changed_at: string;
  snapshot: Rec;
}

export const db = {
  tasks: new Map<string, Rec>(),
  notes: new Map<string, Rec>(),
  history: new Map<string, Hist[]>(),
  keys: new Map<string, { status: number; body: Record<string, unknown> }>(),
  /** count of writes that really happened (a replay does not count) */
  writes: 0,
  seq: 0,
  reset() {
    this.tasks.clear();
    this.notes.clear();
    this.history.clear();
    this.keys.clear();
    this.writes = 0;
    this.seq = 0;
  },
};

const clock = { now: Date.parse('2026-03-03T10:00:00Z') };
const stamp = () => new Date((clock.now += 1000)).toISOString();
const defaults = {
  tasks: {
    notes: '',
    status: 'todo',
    priority: 'normal',
    due_at: null,
    completed_at: null,
    project_id: null,
  },
  notes: { body: '', tags: [], pinned: false, project_id: null },
};
const err = (status: number, code: string, message: string, details: object = {}) =>
  HttpResponse.json({ error: { code, message, details, request_id: 'test' } }, { status });

function remember(id: string, record: Rec, action: string, fields: string[]) {
  const list = db.history.get(id) ?? [];
  list.push({
    version: record.version,
    action,
    changed_fields: fields,
    actor: 'user',
    changed_at: record.updated_at,
    snapshot: { ...record },
  });
  db.history.set(id, list);
}

export function seed(kind: 'tasks' | 'notes', values: Record<string, unknown>): Rec {
  const id = `${kind[0]}${++db.seq}`;
  const at = stamp();
  const record: Rec = {
    ...defaults[kind],
    ...values,
    id,
    version: 1,
    created_at: at,
    updated_at: at,
    deleted_at: null,
  };
  db[kind].set(id, record);
  remember(id, record, 'create', Object.keys(values));
  return record;
}

/** Someone else saves a change (another tab, another device). */
export function changeElsewhere(kind: 'tasks' | 'notes', id: string, changes: Record<string, unknown>): Rec {
  const current = db[kind].get(id)!;
  const next: Rec = { ...current, ...changes, version: current.version + 1, updated_at: stamp() };
  db[kind].set(id, next);
  remember(id, next, 'update', Object.keys(changes));
  return next;
}

function withKey(request: Request, body: unknown, run: () => Response | Promise<Response>) {
  const key = request.headers.get('Idempotency-Key');
  const fingerprint = `${request.method} ${new URL(request.url).pathname} ${JSON.stringify(body)}`;
  if (key) {
    const saved = db.keys.get(`${key}|${fingerprint}`);
    if (saved)
      return HttpResponse.json(saved.body, {
        status: saved.status,
        headers: { 'Idempotent-Replayed': 'true' },
      });
  }
  return Promise.resolve(run()).then(async (response) => {
    if (key && response.status < 300)
      db.keys.set(`${key}|${fingerprint}`, {
        status: response.status,
        body: (await response.clone().json()) as Record<string, unknown>,
      });
    return response;
  });
}

const version = (request: Request) => {
  const value = request.headers.get('If-Match');
  return value ? Number(value.replace(/[W/"]/g, '')) : null;
};

function list(kind: 'tasks' | 'notes', url: URL) {
  const p = url.searchParams;
  const trash = p.get('trash') === 'true';
  const q = (p.get('q') ?? '').toLowerCase().split(/\s+/).filter(Boolean);
  let items = [...db[kind].values()].filter((r) => (trash ? r.deleted_at !== null : r.deleted_at === null));
  items = items.filter((r) =>
    q.every((w) => `${r.title} ${r.notes ?? ''} ${r.body ?? ''}`.toLowerCase().includes(w)),
  );
  const status = p.get('status');
  if (status) items = items.filter((r) => status.split(',').includes(String(r.status)));
  if (p.get('pinned')) items = items.filter((r) => String(r.pinned) === p.get('pinned'));
  const sort = p.get('sort') ?? 'updated';
  items.sort((a, b) =>
    sort === 'title'
      ? String(a.title).localeCompare(String(b.title))
      : String(b.updated_at).localeCompare(String(a.updated_at)),
  );
  const limit = Number(p.get('limit') ?? 100);
  const offset = Number(p.get('offset') ?? 0);
  const page = items.slice(offset, offset + limit);
  return {
    items: page,
    count: page.length,
    limit,
    offset,
    next_offset: offset + limit < items.length ? offset + limit : null,
    total: items.length,
  };
}

export const recordHandlers = (['tasks', 'notes'] as const)
  .flatMap((kind) => [
    http.get(`${BACKEND}/api/v2/${kind}`, ({ request }) =>
      HttpResponse.json(list(kind, new URL(request.url))),
    ),
    http.get(`${BACKEND}/api/v2/${kind}/:id`, ({ params }) => {
      const record = db[kind].get(String(params.id));
      return record && !record.deleted_at
        ? HttpResponse.json(record, { headers: { ETag: `"${record.version}"` } })
        : err(404, 'not_found', `${kind} not found`);
    }),
    http.get(`${BACKEND}/api/v2/${kind}/:id/history`, ({ params }) =>
      HttpResponse.json(db.history.get(String(params.id)) ?? []),
    ),
    http.post(`${BACKEND}/api/v2/${kind}`, async ({ request }) => {
      const body = (await request.json()) as Record<string, unknown>;
      return withKey(request, body, () => {
        db.writes++;
        return HttpResponse.json(seed(kind, body), { status: 201 });
      });
    }),
    http.patch(`${BACKEND}/api/v2/${kind}/:id`, async ({ request, params }) => {
      const body = (await request.json()) as Record<string, unknown>;
      return withKey(request, body, () => {
        const id = String(params.id);
        const current = db[kind].get(id);
        if (!current) return err(404, 'not_found', 'not found');
        const seen = version(request);
        if (seen === null) return err(428, 'precondition_required', 'say which version');
        if (seen !== current.version) {
          const since = (db.history.get(id) ?? [])
            .filter((h) => h.version > seen)
            .flatMap((h) => h.changed_fields);
          const clash = Object.keys(body).filter((f) => since.includes(f));
          if (clash.length)
            return err(409, 'conflict', 'changed since you read it', {
              fields: clash,
              current_version: current.version,
            });
        }
        db.writes++;
        return HttpResponse.json(changeElsewhere(kind, id, body));
      });
    }),
    http.delete(`${BACKEND}/api/v2/${kind}/:id`, ({ request, params }) => {
      const current = db[kind].get(String(params.id))!;
      if (version(request) !== current.version)
        return err(412, 'precondition_failed', 'changed since you read it');
      return HttpResponse.json(changeElsewhere(kind, current.id, { deleted_at: stamp() }));
    }),
    http.post(`${BACKEND}/api/v2/${kind}/:id/undelete`, ({ params }) =>
      HttpResponse.json(changeElsewhere(kind, String(params.id), { deleted_at: null })),
    ),
    http.post(`${BACKEND}/api/v2/${kind}/:id/history/:v/restore`, ({ params }) => {
      const old = (db.history.get(String(params.id)) ?? []).find((h) => h.version === Number(params.v))!;
      const { id: _i, version: _v, updated_at: _u, created_at: _c, deleted_at: _d, ...values } = old.snapshot;
      return HttpResponse.json(changeElsewhere(kind, String(params.id), values));
    }),
  ])
  .concat([
    http.get(`${BACKEND}/api/v2/projects`, () =>
      HttpResponse.json([
        { id: 'p1', name: 'Alpha' },
        { id: 'p2', name: 'Beacon' },
      ]),
    ),
    http.post(`${BACKEND}/api/v2/tasks/:id/complete`, ({ params }) =>
      HttpResponse.json(changeElsewhere('tasks', String(params.id), { status: 'done' })),
    ),
    http.post(`${BACKEND}/api/v2/tasks/:id/reopen`, ({ params }) =>
      HttpResponse.json(changeElsewhere('tasks', String(params.id), { status: 'todo' })),
    ),
  ]);
