/**
 * Checks an address and token before the app uses them, in two steps so each failure can be told apart:
 *  1. GET /health (no token): does anything answer, quickly, and is it Lumi?
 *  2. GET /api/v2/status (with the token): is the token right, and is the backend new enough?
 */
import { request } from '../../api/client';
import { friendlyMessage, type ApiProblem } from '../../api/problems';
import { displayAddress } from '../../api/address';
import type { BackendStatus, Health } from '../../api/types';

export const CONNECT_TIMEOUT_MS = 8_000;

export type ConnectResult = { ok: true; status: BackendStatus } | { ok: false; problem: ApiProblem };

export async function testConnection(
  origin: string,
  token: string,
  signal?: AbortSignal,
): Promise<ConnectResult> {
  const address = displayAddress(origin);
  try {
    const health = await request<Health>(
      { origin, token: null },
      { path: '/health', timeoutMs: CONNECT_TIMEOUT_MS, signal },
    );
    if (!health.data || typeof health.data !== 'object' || (health.data as Health).status !== 'ok') {
      return { ok: false, problem: { kind: 'not_lumi', message: friendlyMessage('not_lumi', { address }) } };
    }
  } catch (caught) {
    const problem = caught as ApiProblem;
    // Something answered /health with an error page: it is a server, but not ours.
    if (problem.status !== undefined) {
      return {
        ok: false,
        problem: { ...problem, kind: 'not_lumi', message: friendlyMessage('not_lumi', { address }) },
      };
    }
    return { ok: false, problem };
  }
  try {
    const status = await request<BackendStatus>(
      { origin, token },
      { path: '/api/v2/status', timeoutMs: CONNECT_TIMEOUT_MS, signal },
    );
    return { ok: true, status: status.data };
  } catch (caught) {
    const problem = caught as ApiProblem;
    if (problem.kind === 'not_found') {
      return {
        ok: false,
        problem: {
          ...problem,
          message: `The backend at ${address} is too old for this app: it has no /api/v2/status. Update it and try again.`,
        },
      };
    }
    return { ok: false, problem };
  }
}
