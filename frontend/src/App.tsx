import { lazy, Suspense } from 'react';
import { Navigate, Route, Routes } from 'react-router';
import { ErrorBoundary } from './app/ErrorBoundary';
import { useTheme } from './app/useTheme';
import { ToastProvider } from './components/Toaster';
import { RequireConnection } from './features/connection/RequireConnection';
import { AppShell } from './features/shell/AppShell';
import { NotBuiltYet } from './features/shell/NotBuiltYet';
import { ALL_ITEMS } from './features/shell/navigation';
import { SkeletonRows } from './components/Panel';

// Each screen loads when first opened, so the first page is small.
const ConnectScreen = lazy(() =>
  import('./features/connection/ConnectScreen').then((m) => ({ default: m.ConnectScreen })),
);
const SettingsScreen = lazy(() =>
  import('./features/settings/SettingsScreen').then((m) => ({ default: m.SettingsScreen })),
);

export function App() {
  useTheme();
  return (
    <ToastProvider>
      <ErrorBoundary>
        <Suspense fallback={<SkeletonRows rows={4} label="Loading" />}>
          <Routes>
            <Route path="/connect" element={<ConnectScreen />} />
            <Route
              element={
                <RequireConnection>
                  <AppShell />
                </RequireConnection>
              }
            >
              {/* Until Chat arrives (M4), Settings is the first screen. */}
              <Route index element={<Navigate to="/settings" replace />} />
              <Route path="/settings" element={<SettingsScreen />} />
              {ALL_ITEMS.filter((item) => item.milestone > 1).map((item) => (
                <Route key={item.path} path={`${item.path}/*`} element={<NotBuiltYet item={item} />} />
              ))}
              <Route path="*" element={<Navigate to="/settings" replace />} />
            </Route>
          </Routes>
        </Suspense>
      </ErrorBoundary>
    </ToastProvider>
  );
}
