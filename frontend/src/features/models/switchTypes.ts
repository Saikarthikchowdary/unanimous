import type { SwitchCheck } from '../../api/types';

export type SwitchTarget = { kind: 'default' } | { kind: 'assistant'; name: string };

export interface Pending {
  model: string;
  check: SwitchCheck;
}

export const targetWords = (t: SwitchTarget) =>
  t.kind === 'default' ? 'the default' : `the ${t.name} assistant's model`;
