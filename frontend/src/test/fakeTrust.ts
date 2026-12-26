/**
 * A pretend backend for M8: rules, dry run, approvals, the audit record (as long as a test wants),
 * Verify, hidden details, alerts, export and erase. Every screen polls the approvals, so these
 * handlers are always on.
 */
import { http, HttpResponse } from 'msw';
import type {
  Approval,
  AuditEntry,
  AuditVerify,
  HiddenConversation,
  TrustAlert,
  TrustRule,
} from '../api/types';
import { BACKEND } from './fixtures';

const V2 = `${BACKEND}/api/v2`;
const NOW = '2026-12-26T09:00:00Z';
const problem = (status: number, message: string, fields?: { field: string; problem: string }[]) =>
  HttpResponse.json(
    { error: { code: 'x', message, details: fields ? { problems: fields } : {}, request_id: 'r' } },
    { status },
  );

const DEFAULT_RULES: TrustRule[] = [
  { id: 'R1', who: '*', action: 'read', where: '*', decision: 'allow', limit_usd: null },
  { id: 'R2', who: '*', action: 'write', where: '*', decision: 'allow', limit_usd: null },
  { id: 'R3', who: '*', action: 'send', where: '*', decision: 'ask', limit_usd: null },
  { id: 'R4', who: 'tasks', action: 'delete', where: 'tasks', decision: 'block', limit_usd: null },
  { id: 'R5', who: '*', action: 'spend', where: 'models', decision: 'ask', limit_usd: '2.00' },
];

export const tr = {
  rules: [] as TrustRule[],
  version: 1,
  dryRun: false,
  approvals: [] as Approval[],
  audit: [] as AuditEntry[],
  verify: { ok: true, checked: 0, problems: [], first_bad: null } as AuditVerify,
  hidden: [] as HiddenConversation[],
  alerts: [] as TrustAlert[],
  decided: [] as { id: string; approve: boolean }[],
  saves: [] as { ifMatch: string | null; rules: TrustRule[] }[],
  auditQueries: [] as Record<string, string>[],
  unhides: [] as { id: string; unhide: boolean }[],
  erases: [] as string[],
  exports: 0,
  reset() {
    this.rules = DEFAULT_RULES.map((r) => ({ ...r }));
    this.version = 1;
    this.dryRun = false;
    this.approvals = [];
    this.audit = [];
    this.verify = { ok: true, checked: 0, problems: [], first_bad: null };
    this.hidden = [];
    this.alerts = [];
    this.decided = [];
    this.saves = [];
    this.auditQueries = [];
    this.unhides = [];
    this.erases = [];
    this.exports = 0;
  },
};
tr.reset();

export function seedApproval(values: Partial<Approval> = {}): Approval {
  const approval: Approval = {
    id: `ap${tr.approvals.length + 1}`,
    assistant: 'tasks',
    tool: 'delete_task',
    action: 'delete',
    args: { task: 'Call dentist' },
    preview: 'Delete task “Call dentist”',
    asked_by_user: 'Clear out old tasks',
    rule_id: 'R4',
    rule_text: 'R4 · Tasks assistant: delete tasks → Ask first',
    risk: 'medium',
    conversation_id: 'c1',
    status: 'pending',
    result: '',
    created_at: NOW,
    expires_at: NOW,
    decided_at: null,
    seconds_left: 272,
    ...values,
  };
  tr.approvals.push(approval);
  return approval;
}

export function seedAudit(count: number): void {
  const actors = ['calendar assistant', 'tasks assistant', 'email assistant'];
  for (let i = 1; i <= count; i++) {
    tr.audit.push({
      id: i,
      at: `2026-12-26T09:${String(Math.floor(i / 60) % 60).padStart(2, '0')}:${String(i % 60).padStart(2, '0')}Z`,
      actor: actors[i % 3]!,
      action: i === 7 ? 'Blocked hidden instructions in an email' : `Create task “Task ${i}”`,
      target: 'tasks',
      decision: i === 7 ? 'blocked' : 'allowed',
      rule: i === 7 ? 'hidden-instruction check' : 'R2',
      details: {},
    });
  }
  tr.verify = { ok: true, checked: count, problems: [], first_bad: null };
}

const view = () => ({
  rules: tr.rules.map((r) => ({ ...r, text: `${r.id} · ${r.who}` })),
  approval_timeout_seconds: 300,
  version: tr.version,
  changed_at: NOW,
  actions: {
    read: 'Read',
    write: 'Create and change',
    delete: 'Delete',
    send: 'Send to other people',
    spend: 'Spend on models',
  },
  decisions: { allow: 'Allow', ask: 'Ask first', block: 'Block' },
  assistants: ['general', 'calendar', 'tasks', 'documents', 'email'],
  summary: { daily_spend_limit_usd: '2.00', folders: ['work', 'personal'] },
});

const checkRule = (rule: TrustRule): Record<string, string> => {
  const problems: Record<string, string> = {};
  const where = rule.where ?? '';
  if (where.split('[').length !== where.split(']').length) {
    problems.where = 'This pattern is not valid. Close the bracket or remove it.';
  }
  return problems;
};

export const trustHandlers = [
  http.get(`${V2}/trust/rules`, () => HttpResponse.json(view(), { headers: { ETag: `"${tr.version}"` } })),
  http.put(`${V2}/trust/rules`, async ({ request }) => {
    const body = (await request.json()) as { rules: TrustRule[] };
    tr.saves.push({ ifMatch: request.headers.get('If-Match'), rules: body.rules });
    tr.rules = body.rules.map((r, i) => ({ ...r, id: r.id || `R${i + 1}` }));
    tr.version += 1;
    return HttpResponse.json(view());
  }),
  http.post(`${V2}/trust/rules/check`, async ({ request }) => {
    const problems = checkRule((await request.json()) as TrustRule);
    return HttpResponse.json({ ok: !Object.keys(problems).length, problems });
  }),
  http.post(`${V2}/trust/rules/test`, async ({ request }) => {
    const { rule } = (await request.json()) as { rule: TrustRule };
    return HttpResponse.json({
      decision: rule.decision,
      rule_id: rule.id || 'new',
      rule: `${rule.id} rule`,
      reason: 'test',
      this_rule_decided: true,
    });
  }),
  http.get(`${V2}/trust/dry-run`, () => HttpResponse.json({ on: tr.dryRun, since: null })),
  http.put(`${V2}/trust/dry-run`, async ({ request }) => {
    tr.dryRun = ((await request.json()) as { on: boolean }).on;
    return HttpResponse.json({ on: tr.dryRun, since: null });
  }),
  http.get(`${V2}/trust/would-do`, () =>
    HttpResponse.json(tr.audit.filter((e) => e.decision === 'would_do')),
  ),
  http.get(`${V2}/approvals`, ({ request }) => {
    const status = new URL(request.url).searchParams.get('status');
    return HttpResponse.json(tr.approvals.filter((a) => !status || a.status === status));
  }),
  http.post(`${V2}/approvals/:id/:verb`, ({ params }) => {
    const approval = tr.approvals.find((a) => a.id === params.id);
    if (!approval) return problem(404, 'no such approval');
    if (approval.status !== 'pending') return problem(409, `this request is already ${approval.status}`);
    const approve = params.verb === 'approve';
    tr.decided.push({ id: approval.id, approve });
    Object.assign(approval, {
      status: approve ? 'approved' : 'denied',
      result: approve ? "Deleted 'Call dentist' (it is in the trash)." : 'Denied by you. Nothing was done.',
    });
    return HttpResponse.json(approval);
  }),
  http.get(`${V2}/audit`, ({ request }) => {
    const url = new URL(request.url);
    const q = Object.fromEntries(url.searchParams.entries());
    tr.auditQueries.push(q);
    let items = [...tr.audit].reverse();
    if (q.q) items = items.filter((e) => e.action.toLowerCase().includes(q.q!.toLowerCase()));
    if (q.decision) items = items.filter((e) => e.decision === q.decision);
    if (q.actor) items = items.filter((e) => e.actor === q.actor);
    const total = items.length;
    if (q.before_id) items = items.filter((e) => e.id < Number(q.before_id));
    const page = items.slice(0, 100);
    return HttpResponse.json({
      items: page,
      total,
      next_before_id: page.length === 100 ? page.at(-1)!.id : null,
      actors: ['calendar assistant', 'email assistant', 'tasks assistant'],
    });
  }),
  http.post(`${V2}/audit/verify`, () => HttpResponse.json(tr.verify)),
  http.get(`${V2}/privacy/hidden`, () => HttpResponse.json({ conversations: tr.hidden })),
  http.post(`${V2}/privacy/hidden/:id/:verb`, ({ params }) => {
    const unhide = params.verb === 'unhide';
    tr.unhides.push({ id: String(params.id), unhide });
    const item = tr.hidden.flatMap((c) => c.items).find((i) => i.id === params.id)!;
    item.unhidden = unhide;
    return HttpResponse.json(item);
  }),
  http.get(`${V2}/alerts`, () => HttpResponse.json(tr.alerts)),
  http.post(`${V2}/alerts/:id/dismiss`, ({ params }) => {
    const alert = tr.alerts.find((a) => a.id === params.id);
    if (alert) alert.dismissed = true;
    return HttpResponse.json({ id: params.id, dismissed: true });
  }),
  http.get(`${V2}/data/summary`, () =>
    HttpResponse.json({
      counts: { tasks: 143, notes: 86, kb_documents: 214, audit_log: 0 },
      confirm_word: 'ERASE',
    }),
  ),
  http.get(`${V2}/data/export`, () => {
    tr.exports += 1;
    return HttpResponse.json({ format: 'local-assistant-export', tables: { tasks: [] } });
  }),
  http.post(`${V2}/data/erase`, async ({ request }) => {
    const { confirm } = (await request.json()) as { confirm: string };
    tr.erases.push(confirm);
    if (confirm !== 'ERASE') return problem(422, 'type ERASE to confirm');
    return HttpResponse.json({ erased: { tasks: 143 } });
  }),
];
