import { render } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Provider } from 'react-redux';
import { MemoryRouter } from 'react-router';
import { App } from '../App';
import { makeStore } from '../app/store';
import { initialConnection } from '../features/connection/connectionSlice';
import { BACKEND, TOKEN } from './fixtures';

export function renderApp(route: string, { connected = true } = {}) {
  const store = makeStore(
    connected ? { connection: { ...initialConnection(BACKEND, TOKEN), health: 'connected' } } : {},
  );
  const user = userEvent.setup();
  const view = render(
    <Provider store={store}>
      <MemoryRouter initialEntries={[route]}>
        <App />
      </MemoryRouter>
    </Provider>,
  );
  return { ...view, store, user };
}
