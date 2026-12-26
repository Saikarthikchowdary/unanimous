import { screen } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { renderApp } from '../../test/render';
import { server } from '../../test/server';
import { BACKEND, status } from '../../test/fixtures';

describe('App shell', () => {
  it("shows the navigation, the user, today's cost and a green status", async () => {
    renderApp('/settings');
    expect(screen.getByRole('navigation', { name: 'Main' })).toBeInTheDocument();
    expect(await screen.findByText('Priya')).toBeInTheDocument();
    await screen.findByText('Port');
    expect(screen.getByText(/today \$0\.42/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /connected/i })).toBeInTheDocument();
  });

  it('says plainly when the LLM key is missing, with how to fix it', async () => {
    server.use(
      http.get(`${BACKEND}/api/v2/status`, () =>
        HttpResponse.json(
          status({ llm: { key_present: false, key_env: 'ANTHROPIC_API_KEY', default_model: null } }),
        ),
      ),
    );
    const { user } = renderApp('/settings');
    expect(await screen.findByText(/no llm api key/i)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /how to fix/i }));
    expect(screen.getByText(/ANTHROPIC_API_KEY=your-key/)).toBeInTheDocument();
  });

  it('shows a rose "not reachable" banner when the backend is off', async () => {
    server.use(
      http.get(`${BACKEND}/api/v2/status`, () => HttpResponse.error()),
      http.get(`${BACKEND}/api/v2/settings`, () => HttpResponse.error()),
    );
    renderApp('/settings');
    expect(await screen.findByText(/lost the backend|backend not reachable/i)).toBeInTheDocument();
    expect(screen.getAllByRole('button', { name: /retry now/i }).length).toBeGreaterThan(0);
  });

  it('shows an amber "token rejected" banner with a way to fix it', async () => {
    const refused = () =>
      HttpResponse.json(
        { error: { code: 'unauthorized', message: 'missing or wrong token', details: {}, request_id: null } },
        { status: 401 },
      );
    server.use(
      http.get(`${BACKEND}/api/v2/status`, refused),
      http.get(`${BACKEND}/api/v2/settings`, refused),
    );
    renderApp('/settings');
    expect(await screen.findByRole('button', { name: /update token/i })).toBeInTheDocument();
  });

  it('screens not built yet say which milestone brings them', async () => {
    renderApp('/approvals');
    expect(await screen.findByText(/approvals arrives in milestone 8/i)).toBeInTheDocument();
  });
});
