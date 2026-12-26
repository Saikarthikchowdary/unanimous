import { render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { SafeMarkdown } from '../../components/SafeMarkdown';
import { bg } from '../../test/fakeJobs';
import { llm, seedFallbackRequest } from '../../test/fakeLlm';
import { renderApp } from '../../test/render';

const md = (text: string) =>
  render(
    <MemoryRouter>
      <SafeMarkdown text={text} />
    </MemoryRouter>,
  );

describe('Safe display of model text', () => {
  it('shows Markdown, but scripts, risky links and images cannot run or load', () => {
    const { container } = md(
      [
        'The budget is **mostly** spent:',
        '',
        '| Line | Left |',
        '|---|---|',
        '| Cloud | $38k |',
        '',
        '<script>window.hacked = true</script><img src=x onerror="alert(1)">',
        '[click me](javascript:alert(1)) [data](data:text/html,hi) [docs](https://example.com/a) [safe](https://evil.example)',
        '![tracker](https://tracker.example/pixel.png)',
        '`select line from budget`',
      ].join('\n'),
    );
    expect(screen.getByText('mostly').tagName).toBe('STRONG');
    expect(screen.getByRole('table')).toHaveTextContent('Cloud$38k');
    expect(container.querySelector('script, img, iframe, [onerror]')).toBeNull();
    expect(screen.getAllByText('link blocked: this type of link is not allowed')).toHaveLength(2);
    expect(container.querySelector('a[href^="javascript"], a[href^="data"]')).toBeNull();
    const docs = screen.getByRole('link', { name: 'docs' });
    expect(docs).toHaveAttribute('rel', 'noopener noreferrer nofollow');
    expect(screen.getByText('(evil.example)')).toBeInTheDocument(); // the words hid where it goes
    expect(screen.getByText('image not loaded: tracker')).toBeInTheDocument();
    expect(screen.getByText('select line from budget').tagName).toBe('CODE');
  });
});

describe('Assistants in chat', () => {
  it('the calendar assistant moves an event: a card says what changed and links to it', async () => {
    bg.chatScripts.push({
      pieces: ['I moved the meeting. The budget is **mostly** spent.'],
      end: 'done',
      turn: {
        assistant: 'calendar',
        model: 'gpt-4o-mini',
        cost_usd: '0.004',
        actions: [
          {
            op: 'update',
            kind: 'event',
            id: 'e7',
            summary: "moved 'Alpha sync' from Tue 10:00 to Thu 15:00",
          },
        ],
      },
    });
    const { user } = renderApp('/chat');
    await user.click(await screen.findByRole('button', { name: /Calendar/, pressed: false }));
    expect(await screen.findByRole('button', { name: /Calendar/, pressed: true })).toBeInTheDocument();
    await user.click(screen.getByRole('textbox', { name: 'Message' }));
    await user.keyboard('Move my Alpha sync to Thursday afternoon{Enter}');

    const cards = await screen.findByRole('list', { name: 'What this reply changed' });
    expect(within(cards).getByText("Moved 'Alpha sync' from Tue 10:00 to Thu 15:00")).toBeInTheDocument();
    expect(within(cards).getByRole('link', { name: 'View event' })).toHaveAttribute(
      'href',
      '/calendar?event=e7',
    );
    expect(within(cards).getByText('Done')).toBeInTheDocument();
    expect(bg.chatAssistants).toEqual(['calendar']);
    expect((await screen.findAllByText('mostly'))[0]!.tagName).toBe('STRONG');
    expect(screen.getAllByText('Calendar assistant').length).toBeGreaterThan(0);
  });

  it('the first model times out and the fallback answers: what it cost, and why', async () => {
    seedFallbackRequest('q1');
    bg.chatScripts.push({
      pieces: ['Thursday works.'],
      end: 'done',
      turn: {
        assistant: 'general',
        model: 'claude-sonnet',
        fallback_used: true,
        cost_usd: '0.00138',
        request_ids: ['q1'],
      },
    });
    const { user } = renderApp('/chat');
    await user.click(await screen.findByRole('textbox', { name: 'Message' }));
    await user.keyboard('When can we meet?{Enter}');
    // wait until the saved reply has replaced the live one, then open its cost detail
    await screen.findByRole('heading', { name: 'When can we meet?', level: 1 });
    await screen.findByRole('article', { name: 'Lumi' });
    await waitFor(() => expect(screen.queryByRole('article', { name: /not finished/ })).toBeNull());
    await user.click((await screen.findAllByRole('button', { name: 'Show cost detail' }))[0]!);
    const detail = await screen.findByLabelText('Cost detail');
    expect(
      within(detail).getByText(/Try 1 · gpt-4o · failed: timeout \(timed out after 20 s\) · \$0\.00/),
    ).toBeInTheDocument();
    expect(
      within(detail).getByText(/Try 2 · claude-sonnet · answered in 3\.1 s · \$0\.00138/),
    ).toBeInTheDocument();
    expect(within(detail).getByText(/why this model: fallback 1 after timeout/)).toBeInTheDocument();
    expect(
      within(detail).getByText(/All tries together: \$0\.00138 = the cost of this reply/),
    ).toBeInTheDocument();
    expect(screen.getAllByText(/model claude-sonnet \(fallback\)/).length).toBeGreaterThan(0);
  });

  it('when every model fails, shows every try in one place and lets you send again', async () => {
    bg.chatScripts.push({
      pieces: [],
      end: 'error',
      errorMessage: 'no model could answer',
      errorDetails: {
        tried: [
          {
            n: 1,
            model: 'gpt-4o',
            provider: 'openai',
            status: 'failed',
            error_kind: 'timeout',
            error: 'after 20 s',
          },
          {
            n: 2,
            model: 'claude-sonnet',
            provider: 'anthropic',
            status: 'failed',
            error_kind: 'rate_limit',
            error: '429',
          },
          {
            n: 3,
            model: 'gpt-4o-mini',
            provider: 'openai',
            status: 'failed',
            error_kind: 'connection',
            error: 'no network',
          },
        ],
      },
    });
    bg.chatScripts.push({ pieces: ['Back now.'], end: 'done' });
    const { user } = renderApp('/chat');
    await user.click(await screen.findByRole('textbox', { name: 'Message' }));
    await user.keyboard('Hello{Enter}');
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('None of the models could answer.');
    const tried = within(alert).getByRole('list', { name: 'What was tried' });
    expect(
      within(tried)
        .getAllByRole('listitem')
        .map((li) => li.textContent),
    ).toEqual([
      'gpt-4o: timeout (after 20 s)',
      'claude-sonnet: rate_limit (429)',
      'gpt-4o-mini: connection (no network)',
    ]);
    expect(alert).toHaveTextContent('Failed tries are not charged. Your message is kept');
    await user.click(within(alert).getByRole('button', { name: 'Send again' }));
    await screen.findByText('Back now.');
    expect(bg.chatBodies.map((b) => b.message)).toEqual(['Hello', 'Hello']);
  });
});

describe('Models', () => {
  it('shows providers, prices and roles; an unavailable model cannot become the default, and says why', async () => {
    const { user } = renderApp('/models');
    const table = await screen.findByRole('table', { name: 'Models' });
    const row = (id: string) => within(table).getAllByText(id)[0]!.closest('tr') as HTMLElement;
    expect(within(row('gpt-4o')).getByText('Default')).toBeInTheDocument();
    expect(within(row('gpt-4o')).getByText('$2.50')).toBeInTheDocument();
    expect(within(row('claude-sonnet')).getByText('Fallback 1')).toBeInTheDocument();
    expect(within(row('llama-3-8b')).getByText('the local server did not answer')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Make llama-3-8b the default' }));
    const dialog = await screen.findByRole('dialog', { name: 'Cannot make llama-3-8b the default' });
    expect(dialog).toHaveTextContent('The default stays gpt-4o');
    expect(within(dialog).getByText('the local server did not answer')).toBeInTheDocument();
    expect(within(dialog).getByText(/Price known: \$0\.00 in/)).toBeInTheDocument();
    expect(llm.puts).toHaveLength(0); // nothing was changed
    await user.click(within(dialog).getByRole('button', { name: 'Close' }));
  });

  it('a stronger model needs a yes; a plain switch just happens', async () => {
    const { user } = renderApp('/models');
    await user.click(await screen.findByRole('button', { name: 'Make claude-opus the default' }));
    const dialog = await screen.findByRole('dialog', { name: 'Make claude-opus the default?' });
    expect(dialog).toHaveTextContent('claude-opus is a stronger model than gpt-4o');
    await user.click(within(dialog).getByRole('button', { name: 'Yes, use claude-opus' }));
    expect(await screen.findByText('claude-opus is now the default.')).toBeInTheDocument();
    expect(llm.puts.at(-1)).toEqual({
      path: '/llm/default-model',
      body: { model: 'claude-opus', confirm: true },
    });

    await user.click(await screen.findByRole('button', { name: 'Make gpt-4o-mini the default' }));
    expect(await screen.findByText('gpt-4o-mini is now the default.')).toBeInTheDocument();
    expect(llm.puts.at(-1)).toEqual({
      path: '/llm/default-model',
      body: { model: 'gpt-4o-mini', confirm: false },
    });
  });

  it('each assistant can get its own model', async () => {
    const { user } = renderApp('/assistants');
    const card = await screen.findByRole('region', { name: 'calendar assistant' });
    expect(within(card).getByText('Can change your data')).toBeInTheDocument();
    await user.selectOptions(within(card).getByLabelText('Model for the calendar assistant'), 'gpt-4o-mini');
    await waitFor(() => expect(llm.assistantModels.calendar).toBe('gpt-4o-mini'));
    expect(await within(card).findByText('Model: gpt-4o-mini (its own model)')).toBeInTheDocument();
  });
});

describe('Usage & cost', () => {
  it('totals are exact, the rows add up, and each call shows its tries', async () => {
    seedFallbackRequest('q1');
    const { user } = renderApp('/usage');
    // the day chart also says "Today": the stat cards come first
    const stat = async (label: string) =>
      (await screen.findAllByText(label))[0]!.parentElement as HTMLElement;
    await waitFor(async () => expect(await stat('Today')).toHaveTextContent('Today$0.00138')); // exact, not $0.00
    await waitFor(async () => expect(await stat('This week')).toHaveTextContent('$0.42138'));
    await waitFor(async () => expect(await stat('This month')).toHaveTextContent('$0.42138'));
    const byModel = screen.getByRole('table', { name: 'Cost by model this month' });
    expect(byModel).toHaveTextContent('Total (the rows add up exactly)$0.42138');

    const calls = await screen.findByRole('table', { name: 'Model calls' });
    expect(within(calls).getByText('fallback')).toBeInTheDocument();
    await user.click(within(calls).getByRole('button', { name: 'claude-sonnet' }));
    expect(
      await within(calls).findByText(/Try 1: gpt-4o — failed: timeout \(timed out after 20 s\)/),
    ).toBeInTheDocument();
    expect(within(calls).getByText(/Total time with waits: 23\.1 s/)).toBeInTheDocument();
  });
});
