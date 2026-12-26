/**
 * Turning a setting into text for an input, and the typed-in text back into a value, with a plain message
 * when it cannot be. The backend checks everything again; this just catches mistakes early.
 */
import type { SettingItem, SettingValue } from '../../api/types';

export type Draft = string | boolean;

export function toDraft(item: SettingItem): Draft {
  const value = item.value;
  if (item.kind === 'boolean') return Boolean(value);
  if (value === null || value === undefined) return '';
  if (item.kind === 'list' && Array.isArray(value)) return value.join(', ');
  if (item.kind === 'structured') return JSON.stringify(value, null, 2);
  return String(value);
}

export type Parsed = { ok: true; value: SettingValue } | { ok: false; problem: string };

export function fromDraft(item: SettingItem, draft: Draft): Parsed {
  if (item.kind === 'boolean') return { ok: true, value: Boolean(draft) };
  const text = String(draft).trim();
  if (text === '' && item.nullable) return { ok: true, value: null };
  switch (item.kind) {
    case 'integer':
    case 'number': {
      if (text === '') return { ok: false, problem: 'Enter a number.' };
      const value = Number(text);
      if (!Number.isFinite(value)) return { ok: false, problem: 'Enter a number.' };
      if (item.kind === 'integer' && !Number.isInteger(value))
        return { ok: false, problem: 'Enter a whole number.' };
      if (item.min !== undefined && value < item.min)
        return { ok: false, problem: `Use ${item.min} or more.` };
      if (item.max !== undefined && value > item.max)
        return { ok: false, problem: `Use ${item.max} or less.` };
      return { ok: true, value };
    }
    case 'choice':
      if (item.choices && !item.choices.includes(text))
        return { ok: false, problem: 'Pick one of the choices.' };
      return { ok: true, value: text };
    case 'list':
      return {
        ok: true,
        value: text
          ? text
              .split(',')
              .map((part) => part.trim())
              .filter(Boolean)
          : [],
      };
    case 'structured':
      try {
        return { ok: true, value: JSON.parse(text || 'null') as SettingValue };
      } catch {
        return { ok: false, problem: 'This must be valid JSON.' };
      }
    default:
      return { ok: true, value: text };
  }
}

export function displayValue(item: SettingItem): string {
  if (item.kind === 'secret') return item.present ? 'Set (hidden)' : 'Not set';
  const draft = toDraft(item);
  if (typeof draft === 'boolean') return draft ? 'On' : 'Off';
  return draft === '' ? '—' : draft;
}
