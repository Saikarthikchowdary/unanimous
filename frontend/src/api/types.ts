/**
 * Request and response types for the Lumi backend, written by hand from our own API
 * (src/assistant/api/routes/*.py). Only what the screens use is described.
 */

/** Every error from the backend has this shape (api/errors.py). */
export interface ErrorBody {
  error: {
    code: string;
    message: string;
    details: { problems?: FieldProblem[]; [key: string]: unknown };
    request_id: string | null;
  };
}

export interface FieldProblem {
  field: string;
  problem: string;
}

/** GET /health (no token). */
export interface Health {
  status: 'ok';
}

/** GET /api/v2/status: what the app shell shows. */
export interface BackendStatus {
  version: string;
  api: string;
  time_zone: string;
  user_name: string;
  llm: { key_present: boolean; key_env: string; default_model: string | null };
  /** Exact decimal as text, e.g. "0.4213" (never a float). */
  cost_today_usd: string;
  today: string;
}

export type SettingSource = 'default' | 'file' | '.env' | 'environment' | 'command line';
export type SettingKind =
  'integer' | 'number' | 'boolean' | 'choice' | 'list' | 'text' | 'structured' | 'secret';
export type SettingValue = string | number | boolean | null | string[] | Record<string, unknown> | unknown[];

/** One row of GET /api/v2/settings. */
export interface SettingItem {
  name: string;
  label: string;
  group: string;
  value: SettingValue;
  source: SettingSource;
  applies: 'now' | 'restart';
  editable: boolean;
  locked_reason: string | null;
  kind: SettingKind;
  min?: number;
  max?: number;
  choices?: string[];
  nullable?: boolean;
  /** secrets only: is it set? */
  present?: boolean;
  /** saved to the file but the running backend still uses the old value until a restart */
  pending_restart?: boolean;
  saved_value?: SettingValue;
}

export interface SettingsView {
  settings: SettingItem[];
  config_file: string;
  precedence: string[];
  file_problem: string | null;
}

/** PATCH /api/v2/settings. null puts a setting back to its built-in default. */
export interface SettingsChangeRequest {
  changes: Record<string, SettingValue>;
}

export interface SettingsChangeResult extends SettingsView {
  saved: string[];
  applied_now: string[];
  needs_restart: string[];
}
