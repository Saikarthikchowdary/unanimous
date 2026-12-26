import { screen, waitFor, within } from '@testing-library/react';
import { cal } from '../../test/fakeCalendar';
import { bg, seedJob } from '../../test/fakeJobs';
import { BUDGET_SENTENCE, kb, seedKnowledge } from '../../test/fakeKnowledge';
import { renderApp } from '../../test/render';
import type { TurnData } from '../../api/types';
import { newerSide, sourceName } from './logic';

const side = (modified: string, version_label = '') => ({
  document_id: 'd',
  workspace: 'w',
  path: 'p',
  location: '',
  version_label,
  modified,
});

describe('small rules', () => {
  it('says which document is newer, and makes a source name the backend accepts', () => {
    expect(newerSide(side('2026-03-03'), side('2026-01-12'))).toBe('a');
    expect(newerSide(side('2026-01-12', 'v2'), side('2026-01-12', 'v10'))).toBe('b');
    expect(newerSide(side('2026-01-12'), side('2026-01-12'))).toBeNull();
    expect(sourceName('work', 'Clients/Beacon Ltd', ['beacon-ltd'])).toBe('beacon-ltd-2');
  });
});

describe('Documents · folders', () => {
  it('indexes only an allowed folder, shows progress, what changed, what failed, and repairs', async () => {
    seedKnowledge();
    cal.folders.set('work:', [
      { name: 'Alpha', path: 'Alpha', type: 'folder', size: null },
      { name: 'Beacon', path: 'Beacon', type: 'folder', size: null },
    ] as never);
    cal.folders.set('work:Beacon', [] as never);
    const done = seedJob({
      kind: 'knowledge.index',
      status: 'succeeded',
      finished_at: '2026-12-26T05:00:00Z',
      payload: { source: 'alpha' },
      attempt_log: [
        {
          attempt: 1,
          started_at: '',
          finished_at: '',
          outcome: 'interrupted',
          error: 'the app was closed',
          duration_ms: 1,
        },
        { attempt: 2, started_at: '', finished_at: '', outcome: 'succeeded', error: null, duration_ms: 1 },
      ] as never,
      result: {
        source: 'alpha',
        files: 214,
        indexed: 3,
        unchanged: 205,
        time_only: 0,
        moved: 0,
        removed: 0,
        copies: 0,
        problems: [{ path: 'Alpha/old-scan.pdf', status: 'scanned' }],
        changed_while_reading: [],
        passages: 9,
        conflicts: 1,
      },
    });
    kb.sources[0]!.last_job_id = done.id;
    kb.check = { ok: false, problems: [{ problem: 'broken_vectors', count: 2 }] };
    const { user } = renderApp('/documents');

    expect(await screen.findByText('work/Alpha')).toBeInTheDocument();
    expect(await screen.findByText('Indexing was interrupted')).toBeInTheDocument();
    const lastRun = screen.getByRole('region', { name: 'Last run' });
    expect(within(lastRun).getByText('214 files')).toBeInTheDocument();
    expect(screen.getByRole('region', { name: 'Could not read' })).toHaveTextContent('old-scan.pdf');

    // repair
    expect(await screen.findByText('Needs repair')).toBeInTheDocument();
    expect(screen.getByText('some meaning vectors are broken (2)')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Repair index' }));
    expect(await screen.findByText('No damage found')).toBeInTheDocument();
    expect(kb.repaired).toEqual([false]);

    // add a folder: only allowed folders are offered, then it indexes with progress
    await user.click(screen.getByRole('button', { name: 'Add folder to index' }));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByRole('combobox')).toHaveDisplayValue('work (D:\\Work)');
    await user.click(await within(dialog).findByRole('button', { name: /Beacon/ }));
    await user.click(within(dialog).getByRole('button', { name: 'Index this folder' }));
    await waitFor(() =>
      expect(bg.requests.find((r) => r.path.endsWith('/knowledge/sources'))?.body).toEqual({
        name: 'beacon',
        workspace: 'work',
        path: 'Beacon',
        exclude: [],
      }),
    );
    expect(await screen.findByText('Indexing 128 of 214 files')).toBeInTheDocument();
    expect(screen.getByRole('progressbar', { name: 'Indexing beacon' })).toHaveAttribute(
      'aria-valuenow',
      '60',
    );
  });
});

const scenario: Partial<TurnData> = {
  assistant: 'documents',
  cost_usd: '0.0031',
  cited: [1, 2],
  searches: [
    { query: 'Alpha budget', enough: true, best_relevance: 0.91, min_relevance: 0.2, no_access: false },
  ],
  sources: [
    {
      n: 1,
      chunk_id: 11,
      document_id: 'd-budget',
      workspace: 'work',
      path: 'Alpha/Alpha budget v3.xlsx',
      location: 'sheet Summary, rows 2-9',
      version_label: 'v3',
      modified: '2026-03-03',
      freshness: 'current',
      cited: true,
      relevance: 0.91,
      why: 'keyword #1, meaning #2, re-ranker relevance 0.91',
    },
    {
      n: 2,
      chunk_id: 21,
      document_id: 'd-plan',
      workspace: 'work',
      path: 'Alpha/Alpha plan (draft).docx',
      location: 'page 4',
      version_label: 'draft',
      modified: '2026-01-12',
      freshness: 'current',
      cited: true,
    },
    {
      n: 3,
      chunk_id: 31,
      document_id: 'd-secret',
      workspace: 'old',
      path: 'private/salary.md',
      location: 'section: Pay',
      version_label: '',
      modified: '2026-01-01',
      freshness: 'current',
      cited: false,
    },
  ],
};

describe('Documents · ask', () => {
  it('two documents disagree on the budget: the answer shows both sources, marked, side by side', async () => {
    seedKnowledge();
    scenario.conflicts = [{ ...kb.conflicts[0]! }];
    bg.chatScripts.push({
      pieces: [
        'The most recent source says the Alpha budget is $1.4M [S1]. ',
        'An earlier plan says $1.2M [S2], so the two documents disagree.',
      ],
      end: 'done',
      turn: scenario,
    });
    const { user, container } = renderApp('/documents/ask');
    await user.type(
      await screen.findByRole('textbox', { name: 'Ask about your documents' }),
      'Which budget number is right for Alpha?',
    );
    await user.click(screen.getByRole('button', { name: 'Ask' }));

    const answer = await screen.findByRole('article', { name: 'Answer' });
    expect(bg.chatAssistants).toEqual(['documents']);
    expect(within(answer).getByText(/source 1 ranked first/)).toBeInTheDocument();
    const sources = screen.getByRole('complementary', { name: 'Sources' });
    const first = within(sources).getByRole('listitem', { name: 'Source 1' });
    expect(within(first).getByText('Alpha budget v3.xlsx')).toBeInTheDocument();
    await waitFor(() => expect(first.querySelector('mark')).not.toBeNull());
    expect(within(first).getByText('$1.4M').tagName).toBe('MARK');

    // nothing from outside the allowed folders: the salary file is held back
    expect(within(sources).getByText('1 source is not shown')).toBeInTheDocument();
    expect(container.textContent).not.toContain('salary');
    expect(container.textContent).not.toContain('90,000');

    // click a citation: the passage opens with the matching text marked, in a long passage
    await user.click(within(answer).getByRole('link', { name: 'Source 1' }));
    const dialog = await screen.findByRole('dialog', { name: 'Source 1: Alpha budget v3.xlsx' });
    const passage = await within(dialog).findByLabelText('Passage');
    const sentence = [...passage.querySelectorAll('mark')].map((m) => m.textContent).join('');
    expect(sentence).toBe(BUDGET_SENTENCE);
    expect(within(dialog).getByText('Match 1 of 1')).toBeInTheDocument();
    await user.click(within(dialog).getByRole('button', { name: 'Close' }));

    // the contradiction, side by side
    await user.click(within(answer).getByRole('button', { name: 'Compare the sources' }));
    const conflict = within(answer).getByRole('region', { name: 'Contradiction 1' });
    expect(within(conflict).getByLabelText('A: Alpha budget v3.xlsx')).toHaveTextContent('Newer');
    expect(within(conflict).getByLabelText('B: Alpha plan (draft).docx')).toHaveTextContent('$1.2M');
  });

  it('says clearly when the documents do not have the answer', async () => {
    seedKnowledge();
    bg.chatScripts.push({
      pieces: ['The documents do not say.'],
      end: 'done',
      turn: {
        assistant: 'documents',
        sources: [],
        cited: [],
        searches: [
          {
            query: 'wifi password Pune',
            enough: false,
            best_relevance: 0.01,
            min_relevance: 0.02,
            no_access: false,
          },
        ],
      },
    });
    const { user } = renderApp('/documents/ask');
    await user.type(
      await screen.findByRole('textbox', { name: 'Ask about your documents' }),
      'What is the wifi password?',
    );
    await user.click(screen.getByRole('button', { name: 'Ask' }));
    const card = await screen.findByRole('region', { name: 'I could not find this' });
    expect(within(card).getByText('I could not find this in your documents')).toBeInTheDocument();
    expect(within(card).getByText('“wifi password Pune”')).toBeInTheDocument();
    expect(within(card).getByText('0.01 (an answer needs 0.02)')).toBeInTheDocument();
    expect(within(card).getByText('work')).toBeInTheDocument(); // 'old' is not allowed: not listed
  });
});

describe('Documents · contradictions and quality', () => {
  it('keeps both sides after a decision, and tracks the score of your own question set', async () => {
    seedKnowledge();
    const { user } = renderApp('/documents/quality');
    const conflict = await screen.findByRole('region', { name: 'Contradiction 1' });
    await user.click(within(conflict).getByRole('button', { name: 'Mark A as correct' }));
    await waitFor(() =>
      expect(bg.requests.find((r) => r.path.endsWith('/conflicts/1/decide'))?.body).toEqual({ correct: 'a' }),
    );
    const decided = await screen.findByText(/You marked A \(Alpha budget v3.xlsx\) as correct/);
    const card = decided.closest('section')!;
    expect(card).toHaveTextContent('$1.4M');
    expect(card).toHaveTextContent('$1.2M'); // the other side is still shown

    const quality = screen.getByRole('region', { name: 'Retrieval quality' });
    expect(within(quality).getByRole('button', { name: 'Run my question set' })).toBeDisabled();
    await user.type(within(quality).getByRole('textbox', { name: 'Question' }), 'What is the Alpha budget?');
    await user.type(within(quality).getByRole('textbox', { name: /The right file/ }), 'alpha budget v3.xlsx');
    await user.click(within(quality).getByRole('button', { name: 'Add question' }));
    expect(await within(quality).findByText('What is the Alpha budget?')).toBeInTheDocument();
    expect(kb.questionSet.questions[0]?.expect).toEqual({ sources: ['alpha budget v3.xlsx'], contains: [] });

    await user.click(within(quality).getByRole('button', { name: 'Run my question set' }));
    const table = await within(quality).findByRole('table', { name: 'Quality score per run' });
    expect(table).toHaveTextContent('Run 1100.0 of 100');
    expect(await within(quality).findByText('Yes')).toBeInTheDocument();
  });
});
