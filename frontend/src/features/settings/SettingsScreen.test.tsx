import { screen, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { renderApp } from '../../test/render';
import { server } from '../../test/server';
import { BACKEND, settingsView } from '../../test/fixtures';

describe('Settings screen', () => {
  it('shows where each value comes from and when it applies; locked and secret ones cannot be edited', async () => {
    renderApp('/settings');
    const row = (await screen.findByText('Port')).closest('tr') as HTMLElement;
    expect(within(row).getByText('After restart')).toBeInTheDocument();
    const host = screen.getByText('Host').closest('tr') as HTMLElement;
    expect(within(host).getByText(/only listens on this computer/)).toBeInTheDocument();
    expect(within(host).queryByRole('textbox')).not.toBeInTheDocument();
    expect(screen.getByText('Set (hidden)')).toBeInTheDocument();
    expect(
      within(screen.getByText('Time zone').closest('tr') as HTMLElement).getByText('.env'),
    ).toBeInTheDocument();
  });

  it('sends only what changed, with If-Match, and says what needs a restart', async () => {
    let sent: unknown;
    let ifMatch: string | null = null;
    server.use(
      http.patch(`${BACKEND}/api/v2/settings`, async ({ request }) => {
        sent = await request.json();
        ifMatch = request.headers.get('If-Match');
        return HttpResponse.json(
          { ...settingsView(), saved: ['port'], applied_now: [], needs_restart: ['port'] },
          { headers: { ETag: '"v2"' } },
        );
      }),
    );
    const { user } = renderApp('/settings');
    const port = await screen.findByRole('spinbutton', { name: 'Port' });
    await user.clear(port);
    await user.type(port, '9000');
    await user.click(screen.getByRole('button', { name: /save changes/i }));
    expect(await screen.findByText(/need.? a backend restart: port/i)).toBeInTheDocument();
    expect(sent).toEqual({ changes: { port: 9000 } });
    expect(ifMatch).toBe('"v1"');
  });

  it("catches a bad value before sending, and shows the backend's own field errors", async () => {
    server.use(
      http.patch(`${BACKEND}/api/v2/settings`, () =>
        HttpResponse.json(
          {
            error: {
              code: 'validation_error',
              message: 'invalid',
              request_id: null,
              details: { problems: [{ field: 'user_name', problem: 'too long' }] },
            },
          },
          { status: 422 },
        ),
      ),
    );
    const { user } = renderApp('/settings');
    const port = await screen.findByRole('spinbutton', { name: 'Port' });
    await user.clear(port);
    await user.type(port, '70000');
    await user.click(screen.getByRole('button', { name: /save changes/i }));
    expect(await screen.findByText(/use 65535 or less/i)).toBeInTheDocument();

    await user.clear(port);
    await user.type(port, '8765');
    const name = screen.getByRole('textbox', { name: 'Your name' });
    await user.type(name, 'x');
    await user.click(screen.getByRole('button', { name: /save changes/i }));
    expect(await screen.findByText('too long')).toBeInTheDocument();
  });

  it('a change made elsewhere is not overwritten', async () => {
    server.use(
      http.patch(`${BACKEND}/api/v2/settings`, () =>
        HttpResponse.json(
          { error: { code: 'conflict', message: 'settings changed', request_id: null, details: {} } },
          { status: 409 },
        ),
      ),
    );
    const { user } = renderApp('/settings');
    await user.type(await screen.findByRole('textbox', { name: 'Your name' }), 'x');
    await user.click(screen.getByRole('button', { name: /save changes/i }));
    expect(await screen.findByText(/changed elsewhere/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Reload' })).toBeInTheDocument();
  });
});
