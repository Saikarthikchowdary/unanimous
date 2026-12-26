/**
 * A pretend backend for M6: indexed folders, documents with passages, contradictions, the index
 * check and repair, and the question set with its scored runs. `seedKnowledge()` sets up the brief's
 * scenario: two Alpha documents give different budget numbers.
 */
import { http, HttpResponse } from 'msw';
import type {
  Conflict,
  EvalRun,
  IndexCheck,
  KnowledgeDocument,
  KnowledgeSource,
  QuestionSet,
  SavedQuestion,
  UnusableFile,
} from '../api/types';
import { cal } from './fakeCalendar';
import { bg, seedJob } from './fakeJobs';
import { BACKEND } from './fixtures';

const V2 = `${BACKEND}/api/v2/knowledge`;
const NOW = '2026-12-26T06:00:00Z';

export const LONG_FILLER =
  'The steering group met on Monday to talk about hiring, the office move and travel. '.repeat(30);
export const BUDGET_SENTENCE =
  'After the February review the total approved budget is $1.4M, of which cloud is $420k.';

export const kb = {
  sources: [] as KnowledgeSource[],
  documents: new Map<string, KnowledgeDocument>(),
  conflicts: [] as Conflict[],
  unusable: [] as UnusableFile[],
  check: { ok: true, problems: [] } as IndexCheck,
  questionSet: { name: 'my-questions', questions: [], hash: null } as QuestionSet,
  runs: [] as EvalRun[],
  repaired: [] as boolean[],
  reset() {
    this.sources.length = 0;
    this.documents.clear();
    this.conflicts.length = 0;
    this.unusable.length = 0;
    this.check = { ok: true, problems: [] };
    this.questionSet = { name: 'my-questions', questions: [], hash: null };
    this.runs.length = 0;
    this.repaired.length = 0;
  },
};

export function source(
  values: Partial<KnowledgeSource> & { name: string; workspace: string },
): KnowledgeSource {
  const s: KnowledgeSource = {
    path: '',
    exclude: [],
    created_at: NOW,
    updated_at: NOW,
    last_indexed_at: NOW,
    last_job_id: null,
    documents: { indexed: 2 },
    workspace_configured: true,
    pending: { new: 0, changed: 0, gone: 0, up_to_date: true },
    ...values,
  };
  kb.sources.push(s);
  return s;
}

function doc(id: string, workspace: string, path: string, passages: [number, string, string][]) {
  kb.documents.set(id, {
    id,
    source: workspace,
    workspace,
    path,
    kind: path.split('.').pop() ?? '',
    status: 'indexed',
    problem: null,
    title: path,
    version_label: '',
    chunk_count: passages.length,
    indexed_at: NOW,
    passages: passages.map(([pid, location, text], ordinal) => ({
      id: pid,
      document_id: id,
      ordinal,
      location,
      text,
    })),
  });
}

/** The brief's scenario: Alpha budget v3 says $1.4M, the older draft plan says $1.2M. */
export function seedKnowledge() {
  cal.workspaces.set('work', 'D:\\Work');
  doc('d-budget', 'work', 'Alpha/Alpha budget v3.xlsx', [
    [10, 'sheet Notes', 'Columns: owner, note\nowner: Meera; note: travel is booked'],
    [11, 'sheet Summary, rows 2-9', `${LONG_FILLER}${BUDGET_SENTENCE} Contractors are $310k. ${LONG_FILLER}`],
  ]);
  doc('d-plan', 'work', 'Alpha/Alpha plan (draft).docx', [
    [21, 'page 4', 'For the first year we are planning with a total of $1.2M for the platform.'],
  ]);
  // in a folder that is NOT allowed any more: its text must never be shown
  doc('d-secret', 'old', 'private/salary.md', [[31, 'section: Pay', 'My salary is 90,000 a year.']]);
  source({ name: 'alpha', workspace: 'work', path: 'Alpha', documents: { indexed: 2, scanned: 1 } });
  kb.unusable.push({
    path: 'Alpha/old-scan.pdf',
    workspace: 'work',
    status: 'scanned',
    reason: 'scanned image, no text (not OCR’d)',
  });
  kb.conflicts.push({
    id: 1,
    statement_a: 'After the February review the total approved budget is $1.4M.',
    statement_b: 'We are planning with a total of $1.2M for the platform.',
    values_a: ['$1.4m'],
    values_b: ['$1.2m'],
    subject: 'alpha total budget',
    status: 'open',
    note: '',
    found_at: '2026-03-03T09:00:00Z',
    a: {
      document_id: 'd-budget',
      workspace: 'work',
      path: 'Alpha/Alpha budget v3.xlsx',
      location: 'sheet Summary',
      version_label: 'v3',
      modified: '2026-03-03',
    },
    b: {
      document_id: 'd-plan',
      workspace: 'work',
      path: 'Alpha/Alpha plan (draft).docx',
      location: 'page 4',
      version_label: 'draft',
      modified: '2026-01-12',
    },
  });
}

const fail = (status: number, code: string, message: string) =>
  HttpResponse.json({ error: { code, message, details: {}, request_id: 'r' } }, { status });

const log = async (request: Request) => {
  const text = await request.clone().text();
  const body = text ? (JSON.parse(text) as unknown) : null;
  bg.requests.push({ method: request.method, path: new URL(request.url).pathname, body });
  return body;
};

function score(questions: SavedQuestion[]): EvalRun {
  const results = questions.map((q) => {
    const none = Boolean(q.expect.none);
    const hit = !none && (q.expect.sources ?? []).some((s) => s.toLowerCase().includes('budget'));
    return {
      id: q.id,
      question: q.question,
      kind: none ? ('none' as const) : ('answer' as const),
      score: none || hit ? 100 : 0,
      found: hit ? ['Alpha/Alpha budget v3.xlsx'] : [],
      leaks: [],
      hit: hit ? 1 : 0,
      correct_none: none ? true : undefined,
    };
  });
  const total = results.length ? results.reduce((n, r) => n + r.score, 0) / results.length : 0;
  return {
    id: kb.runs.length + 1,
    started_at: NOW,
    question_set: kb.questionSet.name,
    label: '',
    scores: {
      score: total,
      questions: results.length,
      answerable: results.filter((r) => r.kind === 'answer').length,
      unanswerable: results.filter((r) => r.kind === 'none').length,
      hit_at_k: null,
      mrr: null,
      evidence: null,
      no_answer_correct: null,
      leaks: 0,
    },
    settings_used: { reranker_model: 'cross-encoder/ms-marco-MiniLM-L-6-v2', kb_top_k: 6 },
    results,
    compared_with_previous: null,
  };
}

export const knowledgeHandlers = [
  http.get(`${V2}/status`, () =>
    HttpResponse.json({
      documents_by_status: { indexed: kb.documents.size },
      passages: 4,
      open_conflicts: kb.conflicts.filter((c) => c.status === 'open').length,
      sources: kb.sources,
      unusable_files: kb.unusable,
      models: { embedding_model: 'm', reranker_model: 'r', ready: true, problem: null },
      reach: { documents: ['work', 'old'], research: ['work'], tables: ['work'] },
    }),
  ),
  http.post(`${V2}/sources`, async ({ request }) => {
    const body = (await log(request)) as { name: string; workspace: string; path: string; exclude: string[] };
    if (kb.sources.some((s) => s.workspace === body.workspace && (s.path === body.path || !s.path))) {
      return fail(
        409,
        'conflict',
        `${body.workspace}/${body.path} overlaps source 'alpha'; use exclude on one of them`,
      );
    }
    return HttpResponse.json(
      source({
        ...body,
        last_indexed_at: null,
        documents: {},
        pending: { new: 3, changed: 0, gone: 0, up_to_date: false },
      }),
      { status: 201 },
    );
  }),
  http.post(`${V2}/sources/:name/index`, async ({ request, params }) => {
    await log(request);
    const s = kb.sources.find((x) => x.name === params.name);
    if (!s) return fail(404, 'not_found', 'no such source');
    const job = seedJob({
      kind: 'knowledge.index',
      status: 'running',
      payload: { source: s.name, full: false },
      progress: { done: 128, total: 214, message: `indexing ${s.name}` },
    });
    s.last_job_id = job.id;
    return HttpResponse.json({ ...job, already_queued: false }, { status: 202 });
  }),
  http.get(`${V2}/documents/:id`, ({ params }) => {
    const d = kb.documents.get(String(params.id));
    return d ? HttpResponse.json(d) : fail(404, 'not_found', 'no such document');
  }),
  http.post(`${V2}/check`, () => HttpResponse.json(kb.check)),
  http.post(`${V2}/repair`, async ({ request }) => {
    await log(request);
    const before = kb.check.problems;
    kb.repaired.push(new URL(request.url).searchParams.get('rebuild') === 'true');
    kb.check = { ok: true, problems: [] };
    return HttpResponse.json({
      problems_before: before,
      done: { keyword_rows_rebuilt: 4 },
      index_jobs: [99],
    });
  }),
  http.get(`${V2}/conflicts`, () => HttpResponse.json(kb.conflicts)),
  http.post(`${V2}/conflicts/:id/:action`, async ({ request, params }) => {
    const body = ((await log(request)) ?? {}) as { correct?: 'a' | 'b'; note?: string };
    const c = kb.conflicts.find((x) => x.id === Number(params.id));
    if (!c) return fail(404, 'not_found', 'no such conflict');
    c.status =
      params.action === 'decide'
        ? body.correct === 'b'
          ? 'b_correct'
          : 'a_correct'
        : params.action === 'dismiss'
          ? 'dismissed'
          : 'open';
    c.note = body.note ?? '';
    return HttpResponse.json(c);
  }),
  http.get(`${V2}/eval/questions`, () => HttpResponse.json(kb.questionSet)),
  http.put(`${V2}/eval/questions`, async ({ request }) => {
    const body = (await log(request)) as { name: string; questions: SavedQuestion[] };
    kb.questionSet = { ...body, hash: `h${body.questions.length}` };
    return HttpResponse.json(kb.questionSet);
  }),
  http.post(`${V2}/eval`, async ({ request }) => {
    await log(request);
    if (!kb.questionSet.questions.length) return fail(422, 'validation_error', 'no saved question set');
    const run = score(kb.questionSet.questions);
    kb.runs.unshift(run);
    return HttpResponse.json(run);
  }),
  http.get(`${V2}/eval/runs`, () => HttpResponse.json(kb.runs.map(({ results: _r, ...r }) => r))),
  http.get(`${V2}/eval/runs/:id`, ({ params }) => {
    const run = kb.runs.find((r) => r.id === Number(params.id));
    return run ? HttpResponse.json(run) : fail(404, 'not_found', 'no such run');
  }),
];
