/**
 * The one way the app talks to the backend. Every call:
 *  - goes only to the user's own backend (any other address is refused before a request is made),
 *  - carries the token in the Authorization header (never in the URL),
 *  - is stopped when it takes too long, and can be cancelled by the caller,
 *  - turns every failure into an ApiProblem with a plain-words message.
 * Nothing here logs: the token must never reach a log.
 */
import { displayAddress, isLocalOrigin } from './address';
import { friendlyMessage, kindForStatus, type ApiProblem } from './problems';
import type { ErrorBody } from './types';

export const DEFAULT_TIMEOUT_MS = 15_000;

export interface Connection {
  origin: string;
  token: string | null;
}

export interface RequestOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';
  /** Always a path on the backend, e.g. "/api/v2/tasks". Full URLs are refused. */
  path: string;
  query?: Record<string, string | number | boolean | undefined | null>;
  body?: unknown;
  /** bytes sent as they are (an upload piece), instead of a JSON body */
  raw?: Blob | ArrayBuffer;
  headers?: Record<string, string>;
  signal?: AbortSignal;
  timeoutMs?: number;
}

export interface ApiResponse<T> {
  data: T;
  status: number;
  headers: Headers;
}

function problem(p: ApiProblem): ApiProblem {
  return p;
}

export function buildUrl(connection: Connection, path: string, query?: RequestOptions['query']): URL {
  if (!path.startsWith('/') || path.startsWith('//')) {
    throw problem({ kind: 'blocked', message: friendlyMessage('blocked'), detail: 'not a backend path' });
  }
  if (!isLocalOrigin(connection.origin)) {
    throw problem({ kind: 'blocked', message: friendlyMessage('blocked') });
  }
  const url = new URL(path, connection.origin);
  if (url.origin !== new URL(connection.origin).origin) {
    throw problem({ kind: 'blocked', message: friendlyMessage('blocked') });
  }
  for (const [key, value] of Object.entries(query ?? {})) {
    if (value !== undefined && value !== null && value !== '') url.searchParams.set(key, String(value));
  }
  return url;
}

async function readBody(response: Response): Promise<unknown> {
  const text = await response.text();
  if (!text) return null;
  try {
    return JSON.parse(text) as unknown;
  } catch {
    return text;
  }
}

function isErrorBody(value: unknown): value is ErrorBody {
  return (
    typeof value === 'object' &&
    value !== null &&
    'error' in value &&
    typeof (value as ErrorBody).error?.message === 'string'
  );
}

export function problemFromResponse(
  status: number,
  body: unknown,
  headers: Headers,
  origin: string,
): ApiProblem {
  const kind = kindForStatus(status);
  const retryAfter = Number(headers.get('Retry-After'));
  const seconds = Number.isFinite(retryAfter) && retryAfter > 0 ? retryAfter : undefined;
  const result: ApiProblem = {
    kind,
    status,
    message: friendlyMessage(kind, { address: displayAddress(origin), seconds }),
    requestId: headers.get('X-Request-ID'),
  };
  if (seconds !== undefined) result.retryAfterSeconds = seconds;
  if (isErrorBody(body)) {
    result.code = body.error.code;
    result.detail = body.error.message;
    result.requestId = body.error.request_id ?? result.requestId ?? null;
    if (body.error.details?.problems) result.fields = body.error.details.problems;
    // Messages the backend writes for people are better than our generic ones for these kinds.
    if (kind === 'conflict' || kind === 'not_found' || kind === 'unavailable' || kind === 'unknown') {
      result.message = `${capitalise(body.error.message)}.`.replace(/\.\.$/, '.');
    }
  } else if (typeof body === 'string' && body) {
    result.detail = body.slice(0, 300);
  }
  return result;
}

function capitalise(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/** Send one request. Resolves with the data, or rejects with an ApiProblem (never a raw Error). */
export async function request<T>(connection: Connection, options: RequestOptions): Promise<ApiResponse<T>> {
  const url = buildUrl(connection, options.path, options.query);
  const timeoutMs = options.timeoutMs ?? DEFAULT_TIMEOUT_MS;
  const controller = new AbortController();
  let timedOut = false;
  const timer = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeoutMs);
  const onCallerAbort = () => controller.abort();
  if (options.signal) {
    if (options.signal.aborted) controller.abort();
    else options.signal.addEventListener('abort', onCallerAbort, { once: true });
  }

  const headers: Record<string, string> = { Accept: 'application/json', ...options.headers };
  if (connection.token) headers.Authorization = `Bearer ${connection.token}`;
  let body: BodyInit | undefined;
  if (options.raw !== undefined) {
    headers['Content-Type'] = 'application/octet-stream';
    body = options.raw;
  } else if (options.body !== undefined) {
    headers['Content-Type'] = 'application/json';
    body = JSON.stringify(options.body);
  }

  const address = displayAddress(connection.origin);
  try {
    const response = await fetch(url, {
      method: options.method ?? 'GET',
      headers,
      body,
      signal: controller.signal,
      credentials: 'omit',
      cache: 'no-store',
      referrerPolicy: 'no-referrer',
    });
    const data = await readBody(response);
    if (!response.ok) throw problemFromResponse(response.status, data, response.headers, connection.origin);
    return { data: data as T, status: response.status, headers: response.headers };
  } catch (error) {
    if (typeof error === 'object' && error !== null && 'kind' in error) throw error;
    if (timedOut) {
      throw problem({
        kind: 'timeout',
        message: friendlyMessage('timeout', { address, seconds: timeoutMs / 1000 }),
      });
    }
    if (controller.signal.aborted)
      throw problem({ kind: 'cancelled', message: friendlyMessage('cancelled') });
    // fetch rejects with a TypeError when nothing answers: backend off, wrong port, or CORS refused.
    throw problem({ kind: 'unreachable', message: friendlyMessage('unreachable', { address }) });
  } finally {
    clearTimeout(timer);
    options.signal?.removeEventListener('abort', onCallerAbort);
  }
}
