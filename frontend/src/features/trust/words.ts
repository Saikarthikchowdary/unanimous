import type { AuditDecision, RuleAction, RuleDecision } from '../../api/types';
import type { Tone } from '../../components/Banner';

export const DECISION_WORDS: Record<AuditDecision, [string, Tone]> = {
  allowed: ['Allowed', 'success'],
  failed: ['Tried, failed', 'error'],
  asked: ['Asked you', 'warn'],
  approved: ['Approved by you', 'info'],
  denied: ['Denied by you', 'neutral'],
  expired: ['Not answered: denied', 'neutral'],
  blocked: ['Blocked', 'error'],
  would_do: ['Would do', 'ai'],
  done: ['Done', 'neutral'],
};

export const RULE_DECISION: Record<RuleDecision, [string, Tone]> = {
  allow: ['Allow', 'success'],
  ask: ['Ask first', 'warn'],
  block: ['Block', 'error'],
};

/** what could go wrong, in words, for the approval pop-up */
export const RISK_WORDS: Record<RuleAction, string> = {
  read: 'it reads your files',
  write: 'it changes your data (it can be undone)',
  delete: 'it removes something (it goes to the trash and can be restored)',
  send: 'it leaves your computer',
  spend: 'it costs money',
};

export const capitalise = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

export function whoLabel(who: string): string {
  return who === '*' ? 'All assistants' : `${capitalise(who)} assistant`;
}

export function countdown(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
}
