import { screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { renderApp } from '../../test/render';
import { seedFailedMeetingRun, seedMeeting, seedMemory, seedRun, wf } from '../../test/fakeWorkflows';
import { FRAME_CSP, sandboxDoc } from '../assistants/sandbox';

describe('UI M7: runs, assistants and memory', () => {
  it('the scenario: a run fails halfway, is resumed, replayed with another model, and compared', async () => {
    seedFailedMeetingRun();
    const { user } = renderApp('/runs/run1aaaa');

    // the parallel step is one row with three parts; the failed part is shown, the others are done
    const group = await screen.findByRole('group', { name: /3 parts side by side/i });
    const parts = within(group).getAllByRole('button');
    expect(parts.map((b) => b.textContent)).toEqual([
      expect.stringContaining('Done'),
      expect.stringContaining('30 seconds'),
      expect.stringContaining('Done'),
    ]);
    expect(screen.getByText(/one failed; the others kept going/i)).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /resume from the failed step/i }));
    await waitFor(() =>
      expect(screen.getByRole('button', { name: /write the summary/i })).toBeInTheDocument(),
    );
    expect(screen.queryByRole('button', { name: /resume/i })).not.toBeInTheDocument();

    // replay from "Gather decisions and actions" with a different model
    await user.click(screen.getByRole('button', { name: /gather decisions and actions/i }));
    await user.selectOptions(screen.getByLabelText(/replay from/i), 'claude-sonnet');
    await user.click(screen.getByRole('button', { name: /replay run/i }));
    await screen.findByText(/model claude-sonnet/i);
    expect(wf.replays[0]).toMatchObject({ id: 'run1aaaa', checkpoint_id: 'cp3', model: 'claude-sonnet' });
    expect(screen.getByText('A preview')).toBeInTheDocument();

    // compare the two
    await user.click(screen.getAllByRole('link', { name: /run1aa/i })[0]!);
    await user.click(await screen.findByRole('link', { name: /compare/i }));
    expect(await screen.findByRole('heading', { name: /compare runs/i })).toBeInTheDocument();
    expect(screen.getByText('The team will ship soon.')).toBeInTheDocument();
    expect(screen.getByText('The team agreed to ship on Friday.')).toBeInTheDocument();
    expect(screen.getByText(/1 changed, 1 new, 0 gone/i)).toBeInTheDocument();
    const table = screen.getByRole('table', { name: /step by step/i });
    expect(within(table).getAllByText('Reused').length).toBeGreaterThan(0);
  });

  it('shows the presentation in a sealed frame that cannot reach the app, and emails as drafts only', async () => {
    wf.artifact =
      '<html><head><title>Q4</title></head><body><script>parent.localStorage</script>Slides</body></html>';
    seedRun({ id: 'deck1aaa', kind: 'presentation', output: { title: 'Q4 review', slides: [] } });
    seedRun({
      id: 'mail1aaa',
      kind: 'email',
      output: {
        draft: { subject: 'Re: budget', body: 'Hi Meera, yes.' },
        asks: [{ ask: 'Confirm the budget', from: 'Meera', quote: 'can you confirm' }],
        proposed_actions: [
          { action: 'Add a task to check the numbers', why: '', status: 'proposed - not done' },
        ],
        sent: false,
      },
    });
    renderApp('/assistants/present');
    const frame = await screen.findByTitle(/presentation: q4 review/i);
    expect(frame.getAttribute('sandbox')).toBe('allow-scripts'); // no allow-same-origin
    expect(frame.getAttribute('srcdoc')).toContain(FRAME_CSP);
    expect(sandboxDoc('<p>x</p>')).toContain("default-src 'none'");

    expect(screen.getByText(/nothing is ever sent from here/i)).toBeInTheDocument();
    expect(screen.getByText('Hi Meera, yes.')).toBeInTheDocument();
    expect(screen.getByText(/suggested, not done/i)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /send/i })).not.toBeInTheDocument();
  });

  it('meeting notes show the tasks made, who said what and the trend', async () => {
    seedMeeting();
    renderApp('/assistants/meetings');
    expect(await screen.findByText('The team agreed to ship on Friday.')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /added to tasks/i })).toHaveAttribute('href', '/tasks/task9');
    expect(
      within(screen.getByRole('region', { name: /who said what/i })).getByText(/Ravi \(1\)/),
    ).toBeInTheDocument();
    expect(await screen.findByText(/keeps coming up: release/i)).toBeInTheDocument();
    expect(screen.getByText(/fix the login page/i)).toBeInTheDocument();
  });

  it('memory: search, see conflicts, ask why, correct and delete', async () => {
    seedMemory({ id: 'm1', content: 'Works at Acme', source_quote: 'I work at Acme' });
    seedMemory({
      id: 'm2',
      content: 'Lives in Pune',
      status: 'needs_review',
      flags: [{ kind: 'conflicting_fact', other_id: 'm3', other: 'Lives in Mumbai' }],
    });
    seedMemory({ id: 'm4', content: 'Old phone number', status: 'expired' });
    const { user } = renderApp('/memory');

    await user.type(await screen.findByRole('searchbox', { name: /search memories/i }), 'pune');
    const list = screen.getByRole('complementary', { name: 'Memories' });
    expect(within(list).getByRole('button', { name: /lives in pune/i })).toHaveAttribute(
      'aria-pressed',
      'true',
    );
    expect(within(list).queryByText('Works at Acme')).not.toBeInTheDocument();
    expect(screen.getByText(/conflicts with: “lives in mumbai”/i)).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /edit/i }));
    const box = screen.getByLabelText(/what is true/i);
    await user.clear(box);
    await user.type(box, 'Lives in Mumbai');
    await user.click(screen.getByRole('button', { name: /^save$/i }));
    await waitFor(() =>
      expect(wf.patches[0]).toMatchObject({ id: 'm2', body: { content: 'Lives in Mumbai' }, ifMatch: '"1"' }),
    );

    await user.clear(screen.getByRole('searchbox', { name: /search memories/i }));
    await user.click(screen.getByRole('button', { name: 'Dropped' }));
    expect((await screen.findAllByText(/dropped: out of date/i)).length).toBeGreaterThan(0);
    await user.click(screen.getByRole('button', { name: 'All' }));
    await user.click(screen.getByRole('button', { name: /works at acme/i }));
    await user.click(screen.getByRole('button', { name: /why do you know this/i }));
    expect(await screen.findByText(/you said it in a chat/i)).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /delete/i }));
    await user.click(screen.getByRole('button', { name: /forget for good/i }));
    await waitFor(() => expect(wf.deletes).toEqual([{ id: 'm1', forever: true }]));
  });
});
