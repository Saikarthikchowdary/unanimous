/**
 * Every failure becomes one ApiProblem: a kind the screens can switch on, and a message in plain words
 * that says what happened and what to do. Raw server text is kept in `detail` for the details view.
 */
import type { FieldProblem } from './types';

export type ProblemKind =
  | 'unreachable' // nothing answered (backend off, wrong port, or the page is not in its CORS list)
  | 'timeout' // something is there but did not answer in time
  | 'unauthorized' // the token was refused
  | 'not_lumi' // something answered, but it is not Lumi's backend
  | 'validation' // the backend refused the input; see fields
  | 'conflict' // someone else's change got in first
  | 'precondition' // a version header is missing or old
  | 'not_found'
  | 'rate_limited'
  | 'too_large'
  | 'unavailable' // e.g. every model failed
  | 'server' // the backend broke
  | 'cancelled' // the user (or the screen) stopped the request
  | 'blocked' // the app refused to call an address that is not the user's backend
  | 'unknown';

export interface ApiProblem {
  kind: ProblemKind;
  /** One or two sentences for the user: what happened, and what to do next. */
  message: string;
  status?: number;
  code?: string;
  /** The backend's own words, for a "details" view. Never contains the token. */
  detail?: string;
  requestId?: string | null;
  fields?: FieldProblem[];
  retryAfterSeconds?: number;
}

export function isApiProblem(value: unknown): value is ApiProblem {
  return typeof value === 'object' && value !== null && 'kind' in value && 'message' in value;
}

export function friendlyMessage(
  kind: ProblemKind,
  context: { address?: string; seconds?: number } = {},
): string {
  const where = context.address ? ` at ${context.address}` : '';
  switch (kind) {
    case 'unreachable':
      return `Nothing answered${where}. Is the backend running, and is the port right?`;
    case 'timeout':
      return `The backend${where} did not answer within ${context.seconds ?? 15} seconds. It may be busy or starting up. Nothing was changed; try again.`;
    case 'unauthorized':
      return 'The token was rejected. Check for a space at the end, or copy it again from your backend settings.';
    case 'not_lumi':
      return `Something answered${where}, but it is not Lumi's backend. Check the port.`;
    case 'validation':
      return 'Some values are not valid. Nothing was saved; see the fields marked below.';
    case 'conflict':
      return 'Someone else changed this first. Nothing was overwritten.';
    case 'precondition':
      return 'This screen is out of date. Load it again before saving.';
    case 'not_found':
      return 'It is not there any more. It may have been deleted elsewhere.';
    case 'rate_limited':
      return `Too many requests at once. Wait ${context.seconds ?? 'a few'} seconds and try again.`;
    case 'too_large':
      return 'That is too large for the backend to accept.';
    case 'unavailable':
      return 'The backend cannot do this right now. Try again in a moment.';
    case 'server':
      return 'The backend hit an error. Nothing was changed. Try again; if it keeps happening, check its log.';
    case 'cancelled':
      return 'Stopped.';
    case 'blocked':
      return 'Lumi only talks to your own backend on this computer, so this address was not called.';
    default:
      return 'Something went wrong. Try again.';
  }
}

const KIND_FOR_STATUS: Record<number, ProblemKind> = {
  401: 'unauthorized',
  404: 'not_found',
  409: 'conflict',
  412: 'precondition',
  413: 'too_large',
  422: 'validation',
  428: 'precondition',
  429: 'rate_limited',
  502: 'unavailable',
  503: 'unavailable',
};

export function kindForStatus(status: number): ProblemKind {
  return KIND_FOR_STATUS[status] ?? (status >= 500 ? 'server' : 'unknown');
}
