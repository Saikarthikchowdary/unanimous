import { lazy, Suspense } from 'react';
import { Navigate, Route, Routes } from 'react-router';
import { ErrorBoundary } from './app/ErrorBoundary';
import { useTheme } from './app/useTheme';
import { ToastProvider } from './components/Toaster';
import { SkeletonRows } from './components/Panel';
import { RequireConnection } from './features/connection/RequireConnection';
import { AppShell } from './features/shell/AppShell';
import { NotBuiltYet } from './features/shell/NotBuiltYet';
import { ALL_ITEMS, BUILT } from './features/shell/navigation';

// Each screen loads when first opened, so the first page is small.
const ConnectScreen = lazy(() =>
  import('./features/connection/ConnectScreen').then((m) => ({ default: m.ConnectScreen })),
);
const SettingsScreen = lazy(() =>
  import('./features/settings/SettingsScreen').then((m) => ({ default: m.SettingsScreen })),
);
const TasksScreen = lazy(() =>
  import('./features/tasks/TasksScreen').then((m) => ({ default: m.TasksScreen })),
);
const NotesScreen = lazy(() =>
  import('./features/notes/NotesScreen').then((m) => ({ default: m.NotesScreen })),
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
              {/* Until Chat arrives (M4), Tasks is the first screen. */}
              <Route index element={<Navigate to="/tasks" replace />} />
              <Route path="/settings" element={<SettingsScreen />} />
              <Route path="/tasks" element={<TasksScreen />} />
              <Route path="/tasks/:taskId" element={<TasksScreen />} />
              <Route path="/notes" element={<NotesScreen />} />
              <Route path="/notes/:noteId" element={<NotesScreen />} />
              <Route path="/notes/:noteId/history" element={<NotesScreen history />} />
              {ALL_ITEMS.filter((item) => item.milestone > BUILT).map((item) => (
                <Route key={item.path} path={`${item.path}/*`} element={<NotBuiltYet item={item} />} />
              ))}
              <Route path="*" element={<Navigate to="/tasks" replace />} />
            </Route>
          </Routes>
        </Suspense>
      </ErrorBoundary>
    </ToastProvider>
  );
}
