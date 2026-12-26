/**
 * A pretend backend for M5: providers and models with prices, the default model and its checks,
 * the assistants, usage totals and model calls with every try. Prices and costs are exact text.
 */
import { http, HttpResponse } from 'msw';
import type { AssistantInfo, LlmModel, LlmProvider, LlmRequest, LlmTry } from '../api/types';
import { BACKEND } from './fixtures';

const V2 = `${BACKEND}/api/v2`;

const model = (
  id: string,
  provider: string,
  tier: number,
  input: string,
  output: string,
  extra: Partial<LlmModel> = {},
): LlmModel => ({
  id,
  provider,
  display_name: id,
  tier,
  input_price: input,
  output_price: output,
  cache_read_price: null,
  cache_write_price: null,
  context_window: 200_000,
  enabled: true,
  price_checked_on: '2026-11-03',
  notes: '',
  available: true,
  problem: null,
  ...extra,
});

const attempt = (values: Partial<LlmTry> & { n: number; model: string }): LlmTry => ({
  provider: 'openai',
  reason: 'the default model',
  status: 'ok',
  error_kind: null,
  error: null,
  input_tokens: 0,
  output_tokens: 0,
  cost_usd: '0',
  duration_ms: 1000,
  waited_ms: null,
  ...values,
});

export const llm = {
  models: [] as LlmModel[],
  defaultModel: 'gpt-4o',
  fallback: ['claude-sonnet', 'gpt-4o-mini'],
  assistantModels: {} as Record<string, string>,
  requests: [] as LlmRequest[],
  puts: [] as { path: string; body: unknown }[],
  reset() {
    this.models = [
      model('gpt-4o', 'openai', 3, '2.50', '10.00'),
      model('gpt-4o-mini', 'openai', 1, '0.15', '0.60'),
      model('claude-sonnet', 'anthropic', 3, '3.00', '15.00'),
      model('claude-opus', 'anthropic', 4, '15.00', '75.00'),
      model('llama-3-8b', 'local', 1, '0', '0', {
        available: false,
        problem: 'the local server did not answer',
      }),
    ];
    this.defaultModel = 'gpt-4o';
    this.fallback = ['claude-sonnet', 'gpt-4o-mini'];
    this.assistantModels = {};
    this.requests = [];
    this.puts = [];
  },
};
llm.reset();

/** The scenario: the first model times out, the fallback answers. */
export function seedFallbackRequest(id = 'q1'): LlmRequest {
  const r: LlmRequest = {
    id,
    started_at: '2026-12-26T15:35:00Z',
    finished_at: '2026-12-26T15:35:23Z',
    status: 'ok',
    purpose: 'chat',
    assistant: 'calendar',
    conversation_id: 'c1',
    turn_id: 't1',
    requested_model: 'gpt-4o',
    model_reason: 'the default model',
    final_model: 'claude-sonnet',
    input_tokens: 400,
    output_tokens: 12,
    cost_usd: '0.00138',
    attempts: 2,
    error_kind: null,
    error: null,
    duration_ms: 23100,
    tries: [
      attempt({
        n: 1,
        model: 'gpt-4o',
        status: 'failed',
        error_kind: 'timeout',
        error: 'timed out after 20 s',
        duration_ms: 20000,
      }),
      attempt({
        n: 2,
        model: 'claude-sonnet',
        provider: 'anthropic',
        reason: 'fallback 1 after timeout',
        input_tokens: 400,
        output_tokens: 12,
        cost_usd: '0.00138',
        duration_ms: 3100,
      }),
    ],
  };
  llm.requests.push(r);
  return r;
}

const ASSISTANTS: AssistantInfo[] = [
  ['general', 'General chatbot.', false],
  ['personal', 'Personal assistant.', false],
  ['calendar', 'Calendar assistant: finds, creates, moves and cancels events.', true],
  ['tasks', 'Task assistant: finds, creates, changes, completes and deletes tasks.', true],
].map(([name, description, changes]) => ({
  name: name as string,
  description: description as string,
  changes_data: changes as boolean,
  model: 'gpt-4o',
  model_reason: 'the default model',
  prompt_version: 'abc',
  prompt_source: 'built-in',
}));

function check(to: string, from: string) {
  const m = llm.models.find((x) => x.id === to);
  const old = llm.models.find((x) => x.id === from);
  const errors = !m
    ? [{ kind: 'unknown', message: `'${to}' is not in the catalog` }]
    : m.problem
      ? [{ kind: 'unavailable', message: m.problem }]
      : [];
  const warnings =
    m && old && m.tier > old.tier
      ? [{ kind: 'stronger', message: `${to} is a stronger model than ${from}: it usually costs more` }]
      : [];
  return { from, to, ok: errors.length === 0, errors, warnings };
}

const usage = (cost: string, extra: Record<string, unknown> = {}) => ({
  since: null,
  until: null,
  total_cost_usd: cost,
  attempts: 3,
  failed_attempts: 1,
  skipped_attempts: 0,
  input_tokens: 400,
  output_tokens: 12,
  cache_read_tokens: 0,
  cache_write_tokens: 0,
  requests: 2,
  failed_requests: 0,
  group_by: 'status',
  groups: [],
  ...extra,
});

export const llmHandlers = [
  http.get(`${V2}/llm/providers`, () => {
    const names = [...new Set(llm.models.map((m) => m.provider))];
    const providers: LlmProvider[] = names.map((name) => ({
      name,
      kind: name,
      package: `langchain_${name}`,
      key_env: null,
      key_present: null,
      enabled: true,
      available: true,
      problem: null,
      models: llm.models.filter((m) => m.provider === name),
    }));
    return HttpResponse.json(providers);
  }),
  http.get(`${V2}/llm/models`, () => HttpResponse.json(llm.models)),
  http.get(`${V2}/llm/default-model`, () =>
    HttpResponse.json({
      model: llm.defaultModel,
      details: llm.models.find((m) => m.id === llm.defaultModel) ?? null,
      fallback_order: llm.fallback,
      assistant_models: llm.assistantModels,
    }),
  ),
  http.get(`${V2}/llm/check`, ({ request }) => {
    const url = new URL(request.url);
    const assistant = url.searchParams.get('assistant');
    const from = (assistant && llm.assistantModels[assistant]) || llm.defaultModel;
    return HttpResponse.json(check(url.searchParams.get('model') ?? '', from));
  }),
  http.put(`${V2}/llm/default-model`, async ({ request }) => {
    const body = (await request.json()) as { model: string; confirm: boolean };
    llm.puts.push({ path: '/llm/default-model', body });
    const c = check(body.model, llm.defaultModel);
    if (!c.ok)
      return HttpResponse.json(
        {
          error: {
            code: 'model_unavailable',
            message: c.errors[0]!.message,
            details: { check: c },
            request_id: 'r',
          },
        },
        { status: 422 },
      );
    if (c.warnings.length && !body.confirm)
      return HttpResponse.json(
        {
          error: {
            code: 'confirmation_required',
            message: 'please confirm',
            details: { check: c },
            request_id: 'r',
          },
        },
        { status: 409 },
      );
    const previous = llm.defaultModel;
    llm.defaultModel = body.model;
    return HttpResponse.json({ default_model: body.model, previous, warnings: c.warnings });
  }),
  http.get(`${V2}/llm/settings`, () =>
    HttpResponse.json({
      llm_max_retries: 2,
      llm_timeout_seconds: 20,
      llm_fallback_order: llm.fallback,
      llm_fallback_on: ['timeout'],
    }),
  ),
  http.get(`${V2}/assistants`, () =>
    HttpResponse.json(
      ASSISTANTS.map((a) => ({
        ...a,
        model: llm.assistantModels[a.name] ?? llm.defaultModel,
        model_reason: llm.assistantModels[a.name] ? 'its own model' : 'the default model',
      })),
    ),
  ),
  http.put(`${V2}/assistants/:name/model`, async ({ request, params }) => {
    const body = (await request.json()) as { model: string | null; confirm: boolean };
    llm.puts.push({ path: `/assistants/${String(params.name)}/model`, body });
    if (body.model) llm.assistantModels[String(params.name)] = body.model;
    else delete llm.assistantModels[String(params.name)];
    return HttpResponse.json({ assistant: params.name, model: body.model });
  }),
  http.get(`${V2}/llm/usage`, ({ request }) => {
    const url = new URL(request.url);
    const group = url.searchParams.get('group_by');
    if (group === 'model') {
      return HttpResponse.json(
        usage('0.42138', {
          group_by: 'model',
          groups: [
            { model: 'gpt-4o', attempts: 2, failed_attempts: 1, cost_usd: '0.42' },
            { model: 'claude-sonnet', attempts: 1, failed_attempts: 0, cost_usd: '0.00138' },
          ],
        }),
      );
    }
    if (group === 'day') {
      return HttpResponse.json(
        usage('0.42138', {
          group_by: 'day',
          groups: [{ day: '2026-12-26', cost_usd: '0.42138', attempts: 3, failed_attempts: 1 }],
        }),
      );
    }
    return HttpResponse.json(
      usage(url.searchParams.get('since') === url.searchParams.get('until') ? '0.00138' : '0.42138'),
    );
  }),
  http.get(`${V2}/llm/requests`, () => HttpResponse.json(llm.requests.map(({ tries: _t, ...r }) => r))),
  http.get(`${V2}/llm/requests/:id`, ({ params }) => {
    const r = llm.requests.find((x) => x.id === params.id);
    return r
      ? HttpResponse.json(r)
      : HttpResponse.json(
          { error: { code: 'not_found', message: 'no request', details: {}, request_id: 'r' } },
          { status: 404 },
        );
  }),
];
