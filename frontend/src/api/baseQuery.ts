import type { BaseQueryFn } from '@reduxjs/toolkit/query';
import { request, type RequestOptions } from './client';
import { friendlyMessage, type ApiProblem } from './problems';
import { reported } from '../features/connection/connectionSlice';
import type { ConnectionState } from '../features/connection/connectionSlice';

export interface ResponseMeta {
  status?: number;
  etag?: string | null;
}

/** RTK Query uses this for every endpoint: the API layer in client.ts does the work. */
export const lumiBaseQuery: BaseQueryFn<RequestOptions, unknown, ApiProblem, object, ResponseMeta> = async (
  args,
  api,
) => {
  const { origin, token } = (api.getState() as { connection: ConnectionState }).connection;
  if (!origin) {
    return { error: { kind: 'unreachable', message: 'Not connected to a backend yet.' } };
  }
  try {
    const response = await request<unknown>({ origin, token }, { ...args, signal: api.signal });
    api.dispatch(reported({ at: Date.now() }));
    return { data: response.data, meta: { status: response.status, etag: response.headers.get('ETag') } };
  } catch (caught) {
    const problem: ApiProblem =
      typeof caught === 'object' && caught !== null && 'kind' in caught
        ? (caught as ApiProblem)
        : { kind: 'unknown', message: friendlyMessage('unknown') };
    if (problem.kind !== 'cancelled' && problem.kind !== 'blocked') {
      api.dispatch(reported({ at: Date.now(), problem }));
    }
    return { error: problem, meta: { status: problem.status } };
  }
};
