import { delay, http, HttpResponse } from 'msw';
import { request } from './client';
import type { ApiProblem } from './problems';
import { server } from '../test/server';
import { BACKEND, TOKEN } from '../test/fixtures';

const conn = { origin: BACKEND, token: TOKEN };
const fail = (promise: Promise<unknown>) =>
  promise.then(
    () => {
      throw new Error('expected a failure');
    },
    (e: ApiProblem) => e,
  );

describe('API layer', () => {
  it('sends the token in the Authorization header, never in the URL', async () => {
    let seen: Request | undefined;
    server.use(
      http.get(`${BACKEND}/api/v2/thing`, ({ request: r }) => {
        seen = r;
        return HttpResponse.json({ ok: 1 });
      }),
    );
    await request(conn, { path: '/api/v2/thing', query: { q: 'a' } });
    expect(seen?.headers.get('Authorization')).toBe(`Bearer ${TOKEN}`);
    expect(seen?.url).not.toContain(TOKEN);
  });

  it('gives up after the timeout with a "slow" problem', async () => {
    server.use(
      http.get(`${BACKEND}/slow`, async () => {
        await delay(400);
        return HttpResponse.json({});
      }),
    );
    const problem = await fail(request(conn, { path: '/slow', timeoutMs: 50 }));
    expect(problem.kind).toBe('timeout');
    expect(problem.message).toMatch(/did not answer/);
  });

  it('can be cancelled by the caller', async () => {
    server.use(
      http.get(`${BACKEND}/slow`, async () => {
        await delay(400);
        return HttpResponse.json({});
      }),
    );
    const controller = new AbortController();
    const pending = fail(request(conn, { path: '/slow', signal: controller.signal }));
    controller.abort();
    expect((await pending).kind).toBe('cancelled');
  });

  it('tells a refused token apart from a backend that is off', async () => {
    server.use(
      http.get(`${BACKEND}/x`, () =>
        HttpResponse.json(
          {
            error: { code: 'unauthorized', message: 'missing or wrong token', details: {}, request_id: 'r9' },
          },
          { status: 401 },
        ),
      ),
    );
    const refused = await fail(request(conn, { path: '/x' }));
    expect(refused.kind).toBe('unauthorized');
    expect(refused.requestId).toBe('r9');

    server.use(http.get(`${BACKEND}/x`, () => HttpResponse.error()));
    const off = await fail(request(conn, { path: '/x' }));
    expect(off.kind).toBe('unreachable');
    expect(off.message).toContain('127.0.0.1:8765');
  });

  it('keeps the field problems from a 422', async () => {
    server.use(
      http.patch(`${BACKEND}/x`, () =>
        HttpResponse.json(
          {
            error: {
              code: 'validation_error',
              message: 'invalid',
              request_id: null,
              details: { problems: [{ field: 'port', problem: 'must be 65535 or less' }] },
            },
          },
          { status: 422 },
        ),
      ),
    );
    const problem = await fail(request(conn, { path: '/x', method: 'PATCH', body: {} }));
    expect(problem.kind).toBe('validation');
    expect(problem.fields).toEqual([{ field: 'port', problem: 'must be 65535 or less' }]);
  });

  it('refuses to call anything but a path on the local backend', async () => {
    await expect(request(conn, { path: 'https://example.com/x' })).rejects.toMatchObject({ kind: 'blocked' });
    await expect(request(conn, { path: '//example.com/x' })).rejects.toMatchObject({ kind: 'blocked' });
    await expect(
      request({ origin: 'https://example.com', token: TOKEN }, { path: '/x' }),
    ).rejects.toMatchObject({ kind: 'blocked' });
  });
});
