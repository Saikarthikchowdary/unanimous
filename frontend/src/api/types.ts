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

// ---------- M2: tasks, notes, history ----------

/** v2 list answer. `total` is how many match the filters in all (tasks and notes). */
export interface Page<T> {
  items: T[];
  count: number;
  limit: number;
  offset: number;
  next_offset: number | null;
  total?: number | null;
}

interface RecordBase {
  id: string;
  version: number;
  created_at: string;
  updated_at: string;
  deleted_at: string | null;
}

export type TaskStatus = 'todo' | 'in_progress' | 'done' | 'cancelled';
export type Priority = 'low' | 'normal' | 'high' | 'urgent';

export interface Task extends RecordBase {
  title: string;
  notes: string;
  status: TaskStatus;
  priority: Priority;
  /** UTC, ISO text */
  due_at: string | null;
  completed_at: string | null;
  project_id: string | null;
}

export interface Note extends RecordBase {
  title: string;
  body: string;
  tags: string[];
  pinned: boolean;
  project_id: string | null;
}

export type TaskValues = Pick<Task, 'title' | 'notes' | 'status' | 'priority' | 'due_at' | 'project_id'>;
export type NoteValues = Pick<Note, 'title' | 'body' | 'tags' | 'pinned' | 'project_id'>;

export interface Project {
  id: string;
  name: string;
}

/** One saved version of a record: a full copy of it right after the change. */
export interface HistoryEntry {
  version: number;
  action: string;
  changed_fields: string[];
  actor: string;
  changed_at: string;
  snapshot: Record<string, unknown>;
}

export type TaskSort = 'updated' | 'created' | 'title' | 'due' | 'priority' | 'status';
export type NoteSort = 'updated' | 'created' | 'title';

export interface ListArgs {
  q?: string;
  sort?: TaskSort | NoteSort;
  order?: 'asc' | 'desc';
  trash?: boolean;
  project_id?: string;
  status?: TaskStatus;
  priority?: Priority;
  due_before?: string;
  due_after?: string;
  tag?: string;
  pinned?: boolean;
}
