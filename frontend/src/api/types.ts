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
  /** UI M8: dry run is on (a banner on every screen) */
  dry_run?: boolean;
  /** UI M8: actions waiting for the user */
  pending_approvals?: number;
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
  data?: TurnData | null;
}

/** What one assistant turn changed (M5): one record, with a summary in words. */
export interface ChatAction {
  uid?: string;
  op: string;
  kind: string;
  id: string | null;
  before_version?: number | null;
  after_version?: number | null;
  summary: string;
}

/** Kept with each assistant message: who answered, with which models, what it cost and changed. */
export interface TurnData {
  assistant?: string;
  model?: string | null;
  models?: string[];
  cost_usd?: string;
  fallback_used?: boolean;
  request_ids?: string[];
  model_calls?: number;
  failed?: string;
  actions?: ChatAction[];
  /** UI M6: documents the answer was given, which it cited, what each search found, contradictions */
  sources?: TurnSource[];
  cited?: number[];
  searches?: TurnSearch[];
  conflicts?: TurnConflict[];
  warnings?: { kind: string; message: string }[];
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
  actions: ChatAction[];
  assistant?: string;
  models?: string[];
  request_ids?: string[];
  model_calls?: number;
  sources?: TurnSource[];
  cited?: number[];
  searches?: TurnSearch[];
  conflicts?: TurnConflict[];
}

// ---------- UI M5: models, assistants, cost ----------

export interface LlmModel {
  id: string;
  provider: string;
  display_name: string;
  tier: number;
  /** US$ per million tokens, exact decimal text */
  input_price: string;
  output_price: string;
  cache_read_price: string | null;
  cache_write_price: string | null;
  context_window: number | null;
  enabled: boolean;
  price_checked_on: string | null;
  notes: string;
  available: boolean;
  problem: string | null;
}

export interface LlmProvider {
  name: string;
  kind: string;
  package: string;
  key_env: string | null;
  key_present: boolean | null;
  enabled: boolean;
  available: boolean;
  problem: string | null;
  models: LlmModel[];
}

export interface DefaultModelView {
  model: string;
  details: LlmModel | null;
  fallback_order: string[];
  assistant_models: Record<string, string>;
}

export interface SwitchCheck {
  from: string | null;
  to: string;
  ok: boolean;
  errors: { kind: string; message: string }[];
  warnings: { kind: string; message: string }[];
}

export interface LlmSettings {
  llm_max_retries: number;
  llm_timeout_seconds: number;
  llm_fallback_order: string[];
  llm_fallback_on: string[];
}

export interface AssistantInfo {
  name: string;
  description: string;
  changes_data: boolean;
  model: string;
  model_reason: string;
  prompt_version: string;
  prompt_source: string;
}

export interface UsageTotals {
  attempts: number;
  failed_attempts: number;
  skipped_attempts: number;
  input_tokens: number;
  output_tokens: number;
  requests: number;
  failed_requests: number;
}

export interface UsageReport extends UsageTotals {
  since: string | null;
  until: string | null;
  total_cost_usd: string;
  group_by: string;
  groups: (UsageTotals & { cost_usd: string; [key: string]: unknown })[];
}

/** One try at a model inside a request (a retry or a fallback is another try). */
export interface LlmTry {
  n: number;
  model: string;
  provider: string;
  reason: string;
  status: string;
  error_kind: string | null;
  error: string | null;
  input_tokens: number;
  output_tokens: number;
  cost_usd: string;
  duration_ms: number | null;
  waited_ms: number | null;
}

export interface LlmRequest {
  id: string;
  started_at: string;
  finished_at: string | null;
  status: string;
  purpose: string;
  assistant: string | null;
  conversation_id: string | null;
  turn_id: string | null;
  requested_model: string;
  model_reason: string;
  final_model: string | null;
  input_tokens: number;
  output_tokens: number;
  cost_usd: string;
  attempts: number;
  error_kind: string | null;
  error: string | null;
  duration_ms: number | null;
  tries?: LlmTry[];
}

/** An entry of the error's details.tried when no model could answer. */
export interface FailedTry {
  n: number;
  model: string;
  provider: string;
  status: string;
  error_kind: string | null;
  error: string | null;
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

// ---------- UI M6: knowledge ----------

export interface PendingCounts {
  new?: number;
  changed?: number;
  gone?: number;
  up_to_date?: boolean;
  error?: string;
}

export interface KnowledgeSource {
  name: string;
  workspace: string;
  /** folder inside the workspace ('' = all of it) */
  path: string;
  exclude: string[];
  created_at: string;
  updated_at: string;
  last_indexed_at: string | null;
  last_job_id: number | null;
  /** how many documents have each status (indexed, scanned, unreadable...) */
  documents: Record<string, number>;
  /** false when its allowed folder was removed: it is then out of every assistant's reach */
  workspace_configured: boolean;
  pending?: PendingCounts;
}

export interface UnusableFile {
  path: string;
  workspace: string;
  status: string;
  reason: string | null;
}

export interface KnowledgeStatus {
  documents_by_status: Record<string, number>;
  passages: number;
  open_conflicts: number;
  sources: KnowledgeSource[];
  unusable_files: UnusableFile[];
  models: { embedding_model: string; reranker_model: string; ready: boolean; problem: string | null };
  reach: Record<string, string[]>;
}

export interface Passage {
  id: number;
  document_id: string;
  ordinal: number;
  location: string;
  text: string;
}

export interface KnowledgeDocument {
  id: string;
  source: string;
  workspace: string;
  path: string;
  kind: string;
  status: string;
  problem: string | null;
  title: string;
  version_label: string;
  chunk_count: number;
  indexed_at: string | null;
  passages?: Passage[];
}

export interface IndexCheck {
  ok: boolean;
  problems: { problem: string; count: number; detail?: string }[];
}

export interface RepairResult {
  problems_before: IndexCheck['problems'];
  done: Record<string, number | boolean>;
  index_jobs: number[];
}

/** What one indexing job did (the job's result). */
export interface IndexReport {
  source: string;
  files: number;
  indexed: number;
  unchanged: number;
  time_only: number;
  moved: number;
  removed: number;
  copies: number;
  problems: { path: string; status: string; reason?: string }[];
  changed_while_reading: string[];
  passages: number;
  conflicts: number;
}

export interface ConflictSide {
  document_id: string;
  workspace: string;
  path: string;
  location: string;
  version_label: string;
  modified: string | null;
}

export type ConflictStatus = 'open' | 'dismissed' | 'a_correct' | 'b_correct';

export interface Conflict {
  id: number;
  statement_a: string;
  statement_b: string;
  values_a: string[];
  values_b: string[];
  subject: string;
  status: ConflictStatus;
  note: string;
  found_at: string;
  a: ConflictSide;
  b: ConflictSide;
}

export interface TurnSource {
  n: number;
  chunk_id: number | null;
  document_id: string | null;
  workspace: string;
  path: string;
  location: string;
  version_label: string;
  modified: string | null;
  freshness: string | null;
  cited: boolean;
  relevance?: number | null;
  why?: string | null;
}

export interface TurnSearch {
  query: string;
  enough: boolean;
  best_relevance: number;
  min_relevance: number;
  no_access: boolean;
}

export interface TurnConflict {
  id: number;
  a: ConflictSide;
  b: ConflictSide;
  statement_a: string;
  statement_b: string;
  status?: ConflictStatus;
}

export interface SavedQuestion {
  id: string;
  question: string;
  assistant?: string;
  expect: { sources?: string[]; contains?: string[]; none?: boolean; never?: string[] };
}

export interface QuestionSet {
  name: string;
  questions: SavedQuestion[];
  hash: string | null;
}

export interface EvalScores {
  score: number;
  questions: number;
  answerable: number;
  unanswerable: number;
  hit_at_k: number | null;
  mrr: number | null;
  evidence: number | null;
  no_answer_correct: number | null;
  leaks: number;
}

export interface EvalRow {
  id: string;
  question: string;
  kind: 'answer' | 'none';
  score: number;
  found: string[];
  leaks: string[];
  hit?: number;
  correct_none?: boolean;
  first_right_rank?: number | null;
}

export interface EvalRun {
  id: number;
  started_at: string;
  question_set: string;
  label: string;
  scores: EvalScores;
  settings_used: Record<string, unknown>;
  results?: EvalRow[];
  compared_with_previous?: {
    score_change: number | null;
    verdict: string;
    settings_changed: Record<string, [unknown, unknown]>;
  } | null;
}

// ---------- UI M7: runs, meetings, memory ----------

export type RunStatus =
  'queued' | 'running' | 'retrying' | 'cancelling' | 'succeeded' | 'partial' | 'failed' | 'cancelled';

export interface Run {
  id: string;
  kind: 'meeting' | 'presentation' | 'email';
  status: RunStatus;
  mode: 'new' | 'replay' | 'branch';
  thread_id: string;
  parent_run_id: string | null;
  from_checkpoint_id: string | null;
  /** false: a preview - nothing was saved */
  apply: boolean;
  label: string;
  variant: { model?: string };
  input: Record<string, unknown>;
  changes: Record<string, unknown> | null;
  output: Record<string, unknown> | null;
  issues: string[] | null;
  progress: { steps?: string[]; model_calls?: number; cost_usd?: string; attempt?: number } | null;
  error: string | null;
  error_kind: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface RunPart {
  index: number;
  ok: boolean;
  error: string | null;
  kind: string | null;
  attempts: number;
}

export interface RunStep {
  number: number;
  checkpoint_id: string;
  /** the steps that had just finished at this point ("(start)" for the first) */
  after: string[];
  /** the steps that come next (several = side by side) */
  next: string[];
  created_at: string;
  source: string | null;
  keys: string[];
  parts?: RunPart[];
}

export interface RunState {
  run_id: string;
  checkpoint_id: string;
  next: string[];
  values: Record<string, unknown>;
}

export interface CompareSide {
  id: string;
  label: string;
  mode: Run['mode'];
  status: RunStatus;
  variant: { model?: string } | null;
  issues: string[];
  model_calls: number | null;
  cost_usd: string | null;
  steps: number;
}

export interface RunCompare {
  kind: string;
  first: CompareSide;
  second: CompareSide;
  sections: Record<string, { both: string[]; only_first: string[]; only_second: string[]; same: boolean }>;
  identical: boolean;
}

export interface Statement {
  speaker: string;
  turn: number;
  quote: string;
  point?: string;
}

export interface Meeting {
  id: string;
  title: string;
  held_on: string;
  series: string;
  participants: string[];
  source: string;
  summary: string;
  decisions: { text: string; speaker: string; turn: number; quote: string }[];
  topics: string[];
  statements: Statement[];
  run_id: string | null;
}

export interface Commitment {
  id: string;
  meeting_id: string;
  text: string;
  owner: string;
  said_by: string;
  quote: string;
  due_phrase: string | null;
  due_at: string | null;
  status: 'open' | 'done';
  mine: boolean;
  task_id: string | null;
  owner_history: { owner: string; until_turn: number; changed_by: string; quote: string }[];
  seen_in: string[];
}

export interface MeetingDetail extends Meeting {
  commitments: Commitment[];
  by_person: Record<string, Statement[]>;
}

export interface MeetingTrends {
  series: string[];
  meetings: {
    id: string;
    title: string;
    date: string;
    decisions: string[];
    topics: string[];
    new_commitments: number;
  }[];
  topics: { topic: string; meetings: number; first: string; last: string }[];
  recurring_topics: string[];
  slipping: { id: string; text: string; owner: string; meetings: number }[];
  owner_changes: { id: string; text: string; now: string; before: { owner: string }[] }[];
  open: { id: string; text: string; owner: string; meetings_ago: number }[];
}

export type MemoryStatus = 'active' | 'needs_review' | 'merged' | 'superseded' | 'expired' | 'stale';

export interface Memory {
  id: string;
  content: string;
  category: string;
  confidence: number;
  source: string;
  conversation_id: string | null;
  pinned: boolean;
  status: MemoryStatus;
  subject: string;
  source_ref: string | null;
  source_quote: string;
  confidence_reason: string;
  valid_until: string | null;
  superseded_by: string | null;
  merged_from: { id: string; content: string; source_quote: string }[];
  flags: { kind: string; other_id?: string; other?: string; on?: string }[];
  version: number;
  created_at: string;
  updated_at: string;
}

export interface MemoryWhy {
  id: string;
  answer: string;
  memory: Memory;
  history: { version: number; action: string; by: string; at: string; changed: string[] }[];
  you_can: string[];
}

// ---------- UI M8: safety, control and trust ----------

export type RuleAction = 'read' | 'write' | 'delete' | 'send' | 'spend';
export type RuleDecision = 'allow' | 'ask' | 'block';

export interface TrustRule {
  id: string;
  /** an assistant's name, or "*" for all */
  who: string;
  action: RuleAction;
  where: string;
  decision: RuleDecision;
  limit_usd: string | null;
  text?: string;
}

export interface TrustRules {
  rules: TrustRule[];
  approval_timeout_seconds: number;
  version: number;
  changed_at: string;
  actions: Record<RuleAction, string>;
  decisions: Record<RuleDecision, string>;
  assistants: string[];
  summary: { daily_spend_limit_usd: string | null; folders: string[] };
}

export interface RuleTestResult {
  decision: RuleDecision;
  rule_id: string;
  rule: string;
  reason: string;
  this_rule_decided: boolean;
}

export type ApprovalStatus = 'pending' | 'approved' | 'denied' | 'expired';

export interface Approval {
  id: string;
  assistant: string;
  tool: string;
  action: RuleAction;
  args: Record<string, unknown>;
  preview: string;
  asked_by_user: string;
  rule_id: string;
  rule_text: string;
  risk: 'low' | 'medium' | 'high';
  conversation_id: string | null;
  status: ApprovalStatus;
  result: string;
  created_at: string;
  expires_at: string;
  decided_at: string | null;
  seconds_left: number;
}

export type AuditDecision =
  'allowed' | 'failed' | 'asked' | 'approved' | 'denied' | 'expired' | 'blocked' | 'would_do' | 'done';

export interface AuditEntry {
  id: number;
  at: string;
  actor: string;
  action: string;
  target: string;
  decision: AuditDecision;
  rule: string;
  details: Record<string, unknown>;
}

export interface AuditPage {
  items: AuditEntry[];
  total: number;
  next_before_id: number | null;
  actors: string[];
}

export interface AuditVerify {
  ok: boolean;
  checked: number;
  problems: { id: number; problem: string }[];
  first_bad: { id: number; problem: string } | null;
}

export interface HiddenItem {
  id: string;
  kind: 'EMAIL' | 'PHONE' | 'CARD' | 'IBAN' | 'ACCOUNT';
  label: string;
  value: string;
  unhidden: boolean;
  may_unhide: boolean;
  created_at: string;
}

export interface HiddenConversation {
  conversation_id: string;
  title: string;
  items: HiddenItem[];
  you_wrote: string;
  model_saw: string;
}

export interface TrustAlert {
  id: string;
  kind: 'spend' | 'files';
  severity: 'warn' | 'error';
  title: string;
  detail: string;
  at: string;
  dismissed: boolean;
}

export interface DataSummary {
  counts: Record<string, number>;
  confirm_word: string;
}
