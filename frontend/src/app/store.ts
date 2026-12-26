import { combineReducers, configureStore } from '@reduxjs/toolkit';
import { lumiApi } from '../api/lumiApi';
import { connectionReducer, initialConnection } from '../features/connection/connectionSlice';
import { connectionStorage } from '../features/connection/storage';
import { loadTheme, saveTheme, uiReducer } from './uiSlice';

const rootReducer = combineReducers({
  connection: connectionReducer,
  ui: uiReducer,
  [lumiApi.reducerPath]: lumiApi.reducer,
});

export type RootState = ReturnType<typeof rootReducer>;

export function makeStore(preloaded?: Partial<RootState>) {
  const store = configureStore({
    reducer: rootReducer,
    preloadedState: {
      connection: initialConnection(connectionStorage.loadAddress(), connectionStorage.loadToken()),
      ui: { theme: loadTheme() },
      ...preloaded,
    } as RootState,
    middleware: (getDefault) => getDefault().concat(lumiApi.middleware),
  });

  // Keep the address, token and theme where storage.ts / uiSlice.ts say, whenever they change.
  let last = store.getState();
  store.subscribe(() => {
    const next = store.getState();
    if (next.connection.origin !== last.connection.origin && next.connection.origin) {
      connectionStorage.saveAddress(next.connection.origin);
    }
    if (next.connection.token !== last.connection.token) {
      if (next.connection.token) connectionStorage.saveToken(next.connection.token);
      else connectionStorage.forgetToken();
    }
    if (next.ui.theme !== last.ui.theme) saveTheme(next.ui.theme);
    last = next;
  });
  return store;
}

export type AppStore = ReturnType<typeof makeStore>;
export type AppDispatch = AppStore['dispatch'];
