import { screen } from '@testing-library/react';
import { delay, http, HttpResponse } from 'msw';
import { renderApp } from '../../test/render';
import { server } from '../../test/server';
import { TOKEN } from '../../test/fixtures';

async function fill(user: ReturnType<typeof renderApp>['user'], address: string, token: string) {
  const addressBox = await screen.findByLabelText(/backend address/i);
  await user.clear(addressBox);
  await user.type(addressBox, address);
  const tokenBox = screen.getByLabelText(/api token/i);
  await user.clear(tokenBox);
  await user.click(tokenBox);
  await user.paste(token);
  await user.click(screen.getByRole('button', { name: /^connect$/i }));
}

describe('Connect screen (Priya)', () => {
  it('sends you to Connect when there is no token', async () => {
    renderApp('/settings', { connected: false });
    expect(await screen.findByRole('heading', { name: 'Connect to Lumi' })).toBeInTheDocument();
  });

  it('wrong port: says nothing answered, with steps to try', async () => {
    server.use(http.get('http://127.0.0.1:8766/health', () => HttpResponse.error()));
    const { user } = renderApp('/connect', { connected: false });
    await fill(user, '127.0.0.1:8766', TOKEN);
    expect(await screen.findByText(/nothing answered at 127.0.0.1:8766/i)).toBeInTheDocument();
    expect(screen.getByText(/check the port/i)).toBeInTheDocument();
  });

  it('a token with a trailing space is caught before anything is sent', async () => {
    const { user } = renderApp('/connect', { connected: false });
    await fill(user, '127.0.0.1:8765', `${TOKEN} `);
    expect(await screen.findByText(/the token ends with a space/i)).toBeInTheDocument();
  });

  it('a wrong token looks different from a backend that is off', async () => {
    const { user } = renderApp('/connect', { connected: false });
    await fill(user, '127.0.0.1:8765', 'wrong-token-0123456789');
    expect(await screen.findByText(/token rejected/i)).toBeInTheDocument();
    expect(screen.queryByText(/nothing answered/i)).not.toBeInTheDocument();
  });

  it('a slow backend gets its own message', async () => {
    server.use(
      http.get('http://127.0.0.1:8765/health', async () => {
        await delay(10_000);
        return HttpResponse.json({ status: 'ok' });
      }),
    );
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const { user } = renderApp('/connect', { connected: false });
    await fill(user, '127.0.0.1:8765', TOKEN);
    await vi.advanceTimersByTimeAsync(8_100);
    expect(await screen.findByText(/slow to answer/i)).toBeInTheDocument();
    vi.useRealTimers();
  });

  it('connects, keeps the token in sessionStorage only, and never puts it in the URL or the console', async () => {
    const log = vi.spyOn(console, 'log');
    const warn = vi.spyOn(console, 'warn');
    const { user } = renderApp('/connect', { connected: false });
    await fill(user, '127.0.0.1:8765', TOKEN);
    expect(await screen.findByRole('heading', { name: 'New chat', level: 1 })).toBeInTheDocument();
    expect(sessionStorage.getItem('lumi.token')).toBe(TOKEN);
    expect(JSON.stringify({ ...localStorage })).not.toContain(TOKEN);
    expect(window.location.href).not.toContain(TOKEN);
    for (const call of [...log.mock.calls, ...warn.mock.calls])
      expect(JSON.stringify(call)).not.toContain(TOKEN);
  });
});
