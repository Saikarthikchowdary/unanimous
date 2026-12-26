import { screen, waitFor, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { BACKEND, status } from '../../test/fixtures';
import { bg, byteSplit, seedConversation, sseText } from '../../test/fakeJobs';
import { renderApp } from '../../test/render';
import { server } from '../../test/server';

const ODD =
  'नमस्ते! 東京の会議 🎉🇮🇳\n[2026-12-26 06:00:01] ERROR worker-3: timeout after 30000ms <script>x</script>';

const composer = () => screen.getByRole('textbox', { name: 'Message' });

describe('Chat', () => {
  it('a long message with odd characters: the reply arrives in pieces split mid-character and finishes', async () => {
    bg.chatScripts.push({
      pieces: byteSplit(sseText('chunk', { n: 1, text: ODD }), 5), // 5 bytes at a time: characters get split
      reply: ODD,
      end: 'done',
    });
    const { user } = renderApp('/chat');
    const long = `${'Plan the offsite. '.repeat(100)}नमस्ते 🎉`;
    await user.click(await screen.findByRole('textbox', { name: 'Message' }));
    await user.paste(long);
    await user.keyboard('{Enter}');

    // The reply is shown as Lumi's (finished), with the model and cost, and the page moved to the conversation.
    // Every character arrived; the reply is shown as Markdown, and the <script> in it is not an element.
    const reply = (await screen.findAllByRole('article', { name: 'Lumi' })).at(-1)!;
    await waitFor(() => expect(reply).toHaveTextContent('नमस्ते! 東京の会議 🎉🇮🇳'));
    expect(reply).toHaveTextContent('[2026-12-26 06:00:01] ERROR worker-3: timeout after 30000ms');
    expect(document.querySelector('article script')).toBeNull();
    expect((await screen.findAllByText(/model claude-sonnet/)).length).toBeGreaterThan(0);
    expect(bg.chatBodies[0]?.message).toBe(long);
    expect(screen.queryByText(/incomplete/i)).not.toBeInTheDocument();
    // The long message is folded behind "Show more".
    expect(
      await screen.findByRole('button', {
        name: `Show more (${long.length.toLocaleString('en-US')} characters)`,
      }),
    ).toBeInTheDocument();
  });

  it('Shift+Enter makes a new line; Enter sends', async () => {
    const { user } = renderApp('/chat');
    await user.click(await screen.findByRole('textbox', { name: 'Message' }));
    await user.keyboard('one{Shift>}{Enter}{/Shift}two');
    expect(composer()).toHaveValue('one\ntwo');
    expect(bg.chatBodies).toHaveLength(0);
    await user.keyboard('{Enter}');
    await waitFor(() => expect(bg.chatBodies[0]?.message).toBe('one\ntwo'));
    expect(composer()).toHaveValue('');
  });

  it('Stop really stops the reply; it is marked as stopped, and Continue asks to carry on', async () => {
    bg.chatScripts.push({ pieces: ['Here is the first part of a long answer'], end: 'hang' });
    bg.chatScripts.push({ pieces: [' and the rest.'], end: 'done' });
    const { user } = renderApp('/chat');
    await user.click(await screen.findByRole('textbox', { name: 'Message' }));
    await user.keyboard('Tell me a long story{Enter}');
    await screen.findByText(/Here is the first part/);
    // The composer still works while the reply is written.
    await user.type(composer(), 'typing meanwhile');
    expect(composer()).toHaveValue('typing meanwhile');

    await user.click(screen.getByRole('button', { name: 'Stop' }));
    expect(await screen.findByText('Stopped by you')).toBeInTheDocument();
    expect(screen.getByText(/Not finished, and not saved/)).toBeInTheDocument();
    await waitFor(() => expect(bg.chatAborted).toBe(1)); // the request was closed: the backend stops writing
    expect(screen.getByRole('article', { name: 'Lumi (reply not finished)' })).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Continue' }));
    await waitFor(() => expect(bg.chatBodies).toHaveLength(2));
    expect(bg.chatBodies[1]?.conversation_id).toBe('c1'); // found the conversation the backend made
    expect(bg.chatBodies[1]?.message).toMatch(/cut off[\s\S]*Here is the first part/);
    await screen.findByText(/and the rest\./);
  });

  it('the Wi-Fi drops halfway: the reply is marked incomplete, and Retry asks again', async () => {
    const id = seedConversation('Offsite', [
      ['user', 'Hi'],
      ['assistant', 'Hello!'],
    ]);
    bg.chatScripts.push({ pieces: ['The plan: ', 'day one is'], end: 'cut' });
    bg.chatScripts.push({ pieces: ['The plan: day one is travel.'], end: 'done' });
    const { user } = renderApp(`/chat/${id}`);
    expect(await screen.findByText('Hello!')).toBeInTheDocument();
    await user.click(composer());
    await user.keyboard('What is the plan?{Enter}');

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Connection lost. This reply is incomplete.');
    expect(screen.getByText('The plan: day one is')).toBeInTheDocument();
    expect(screen.getByRole('article', { name: 'Lumi (reply not finished)' })).toBeInTheDocument();
    expect(within(alert).getByRole('button', { name: 'Continue from here' })).toBeInTheDocument();

    await user.click(within(alert).getByRole('button', { name: 'Retry' }));
    await screen.findByText('The plan: day one is travel.'); // the live reply, then the saved one
    expect(bg.chatBodies.map((b) => b.message)).toEqual(['What is the plan?', 'What is the plan?']);
    expect(bg.conversations.get(id)!.messages.filter((m) => m.content === 'What is the plan?')).toHaveLength(
      1,
    );
    await waitFor(() => expect(screen.queryByText(/incomplete/)).not.toBeInTheDocument());
  });

  it('when every model fails, says so plainly', async () => {
    bg.chatScripts.push({
      pieces: [],
      end: 'error',
      errorMessage: 'Every model failed: the provider is overloaded.',
    });
    const { user } = renderApp('/chat');
    await user.click(await screen.findByRole('textbox', { name: 'Message' }));
    await user.keyboard('Hello{Enter}');
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('None of the models could answer.');
    expect(alert).toHaveTextContent('the provider is overloaded');
    expect(within(alert).getByRole('button', { name: 'Send again' })).toBeInTheDocument();
  });

  it('with no API key, says what to do; past conversations still open', async () => {
    server.use(
      http.get(`${BACKEND}/api/v2/status`, () =>
        HttpResponse.json(
          status({ llm: { key_present: false, key_env: 'ANTHROPIC_API_KEY', default_model: null } }),
        ),
      ),
    );
    const id = seedConversation('Old chat', [['user', 'Earlier question']]);
    renderApp(`/chat/${id}`);
    expect(await screen.findByText('No API key, so Lumi cannot write replies.')).toBeInTheDocument();
    expect(screen.getByText(/Add ANTHROPIC_API_KEY/)).toBeInTheDocument();
    expect(await screen.findByText('Earlier question')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Send' })).toBeDisabled();
  });
});
