/**
 * Reading a Server-Sent Events answer from the backend, with fetch (so the token goes in the
 * Authorization header, and POST works). Built on lib/sse.ts. No library, no EventSource.
 *
 * The generator yields events as they complete. It ends when the backend closes the stream.
 * It throws an ApiProblem when the request is refused (401, 422...), when nothing answers, when
 * the user stops it ("cancelled"), or when the connection breaks in the middle ("unreachable").
 * The caller decides what an ending without a "done" event means: an unfinished reply.
 */
import { buildUrl, problemFromResponse, type Connection } from './client';
import { friendlyMessage, type ApiProblem } from './problems';
import { SseParser, type SseEvent } from '../lib/sse';

export interface StreamOptions {
  path: string;
  method?: 'GET' | 'POST';
  body?: unknown;
  query?: Record<string, string | number | boolean | undefined | null>;
  lastEventId?: string | null;
  signal: AbortSignal;
  /** called once the backend has accepted the stream (before the first event) */
  onOpen?: () => void;
}

const fail = (p: ApiProblem): ApiProblem => p;

export async function* streamEvents(
  connection: Connection,
  options: StreamOptions,
): AsyncGenerator<SseEvent> {
  const url = buildUrl(connection, options.path, options.query);
  const headers: Record<string, string> = { Accept: 'text/event-stream' };
  if (connection.token) headers.Authorization = `Bearer ${connection.token}`;
  if (options.lastEventId) headers['Last-Event-ID'] = options.lastEventId;
  if (options.body !== undefined) headers['Content-Type'] = 'application/json';
  let response: Response;
  try {
    response = await fetch(url, {
      method: options.method ?? 'GET',
      headers,
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
      signal: options.signal,
      credentials: 'omit',
      cache: 'no-store',
      referrerPolicy: 'no-referrer',
    });
  } catch {
    if (options.signal.aborted) throw fail({ kind: 'cancelled', message: friendlyMessage('cancelled') });
    throw fail({ kind: 'unreachable', message: friendlyMessage('unreachable', { address: url.host }) });
  }
  if (!response.ok) {
    const text = await response.text().catch(() => '');
    let body: unknown = text;
    try {
      body = JSON.parse(text);
    } catch {
      /* not JSON */
    }
    throw problemFromResponse(response.status, body, response.headers, connection.origin);
  }
  if (!response.body) throw fail({ kind: 'not_lumi', message: friendlyMessage('not_lumi') });
  options.onOpen?.();
  const reader = response.body.getReader();
  const parser = new SseParser();
  try {
    for (;;) {
      let piece: ReadableStreamReadResult<Uint8Array>;
      try {
        piece = await reader.read();
      } catch {
        if (options.signal.aborted) throw fail({ kind: 'cancelled', message: friendlyMessage('cancelled') });
        throw fail({
          kind: 'unreachable',
          message: 'The connection was lost in the middle of the answer.',
          detail: 'stream cut',
        });
      }
      if (piece.done) break;
      for (const event of parser.push(piece.value)) yield event;
    }
    parser.end();
  } finally {
    reader.releaseLock?.();
  }
}
