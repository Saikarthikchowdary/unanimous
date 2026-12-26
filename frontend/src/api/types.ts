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

// ---------- UI M3: calendar ----------

/** One-off change to one event of a series, named by its original local start "YYYY-MM-DDTHH:MM". */
export type EventException = { cancelled: true } | { start_at: string; end_at: string };

/** GET/POST/PATCH /api/v2/events */
export interface CalendarEvent {
  id: string;
  version: number;
  title: string;
  start_at: string;
  end_at: string;
  timezone: string;
  location: string;
  recurrence: string | null;
  exceptions: Record<string, EventException>;
  project_id: string | null;
  created_at: string;
  updated_at: string;
  clashes?: Clash[];
}

export interface EventValues {
  title: string;
  start_at: string;
  end_at: string;
  timezone: string;
  location: string;
  recurrence: string | null;
  project_id: string | null;
}

/** GET /api/v2/events/occurrences: every event in a window, repeating ones expanded (UTC times). */
export interface Occurrence {
  event_id: string;
  title: string;
  location: string;
  start_at: string;
  end_at: string;
  start_local: string;
  end_local: string;
  timezone: string;
  recurring: boolean;
  occurrence: string;
  moved: boolean;
}

export interface ClashSide {
  event_id: string;
  title: string;
  occurrence: string;
  start_at: string;
  end_at: string;
}

export interface Clash {
  first: ClashSide;
  second: ClashSide;
  overlap_minutes: number;
}

/** GET /api/v2/time/parse */
export interface ParsedTime {
  text: string;
  understood: boolean;
  at: string | null;
  all_day: boolean | null;
}

/** POST /api/v2/events/{id}/split */
export interface SplitResult {
  previous: CalendarEvent;
  series: CalendarEvent;
  dropped_exceptions: string[];
}

// ---------- UI M3: files ----------

export interface Workspace {
  name: string;
  available: boolean;
  path: string | null;
}

export interface FileEntry {
  name: string;
  path: string;
  type: 'file' | 'folder';
  size: number | null;
  modified_at: string;
}

export type PathLocation = { inside: false } | { inside: true; workspace: string; path: string };

// ---------- UI M4: chat ----------

export interface Conversation {
  id: string;
  title: string;
  pinned: boolean;
  last_activity_at: string;
  created_at: string;
  version: number;
}

export interface ChatMessage {
  id: string;
  conversation_id: string;
  role: 'user' | 'assistant';
  content: string;
  created_at: string;
  data?: {
    assistant?: string;
    model?: string | null;
    cost_usd?: string;
    fallback_used?: boolean;
    failed?: string;
    actions?: { summary: string }[];
  } | null;
}

export interface ConversationDetail extends Conversation {
  messages: ChatMessage[];
  summary: string | null;
}

/** The "done" event's result: the finished turn. */
export interface ChatResult {
  conversation_id: string;
  message_id: string;
  reply: string;
  model: string | null;
  cost_usd: string;
  fallback_used: boolean;
  warnings: { kind: string; message: string }[];
  actions: { summary: string }[];
}

// ---------- UI M4: jobs, schedules, notifications, uploads ----------

export type JobStatus = 'queued' | 'running' | 'succeeded' | 'dead' | 'cancelled' | 'dropped';

export interface JobAttempt {
  attempt: number;
  started_at: string;
  finished_at: string | null;
  outcome: string | null;
  error: string | null;
  duration_ms: number | null;
}

export interface Job {
  id: number;
  kind: string;
  status: JobStatus;
  priority: number;
  attempts: number;
  max_attempts: number;
  run_at: string;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  cancel_requested: boolean;
  progress: { done: number; total: number | null; message: string | null } | null;
  result: Record<string, unknown> | null;
  last_error: string | null;
  note: string | null;
  schedule_id: string | null;
  payload: Record<string, unknown>;
  attempt_log?: JobAttempt[] | null;
}

export interface JobKind {
  kind: string;
  description: string;
  priority: number;
  max_attempts: number | null;
  concurrency: number | null;
  missed_once: string;
  missed_repeating: string;
  why: string;
  paused: boolean;
  running: number;
}

export interface Schedule {
  id: string;
  type: 'reminder' | 'briefing' | 'maintenance' | string;
  kind: string;
  title: string;
  note: string;
  start_local: string;
  timezone: string | null;
  floating: boolean;
  zone_now: string;
  rule: string | null;
  enabled: boolean;
  next_run_at: string | null;
  next_run_local: string | null;
  last_run_at: string | null;
  last_occurrence: string | null;
  fired_count: number;
  created_at: string;
}

export interface Notification {
  id: number;
  kind: string;
  title: string;
  body: string;
  data: Record<string, unknown>;
  due_at: string | null;
  late_seconds: number | null;
  schedule_id: string | null;
  job_id: number | null;
  created_at: string;
  read_at: string | null;
}

export type UploadStatus = 'receiving' | 'checking' | 'stored' | 'rejected' | 'cancelled' | 'expired';

export interface Upload {
  id: string;
  filename: string;
  size: number;
  received: number;
  next_offset: number | null;
  remaining: number;
  max_chunk_bytes: number;
  status: UploadStatus;
  workspace: string;
  folder: string;
  action: string;
  detected: string | null;
  reason: string | null;
  notes: string[];
  stored_path: string | null;
  job_id: number | null;
  created_at: string;
  expires_at: string;
}
