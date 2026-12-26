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
const CalendarScreen = lazy(() =>
  import('./features/calendar/CalendarScreen').then((m) => ({ default: m.CalendarScreen })),
);
const ChatScreen = lazy(() => import('./features/chat/ChatScreen').then((m) => ({ default: m.ChatScreen })));
const JobsLayout = lazy(() => import('./features/jobs/JobsScreen').then((m) => ({ default: m.JobsLayout })));
const JobsScreen = lazy(() => import('./features/jobs/JobsScreen').then((m) => ({ default: m.JobsScreen })));
const SchedulePage = lazy(() =>
  import('./features/jobs/SchedulePage').then((m) => ({ default: m.SchedulePage })),
);
const ModelsScreen = lazy(() =>
  import('./features/models/ModelsScreen').then((m) => ({ default: m.ModelsScreen })),
);
const AssistantsLayout = lazy(() =>
  import('./features/assistants/AssistantsLayout').then((m) => ({ default: m.AssistantsLayout })),
);
const MeetingsPage = lazy(() =>
  import('./features/assistants/MeetingsPage').then((m) => ({ default: m.MeetingsPage })),
);
const PresentPage = lazy(() =>
  import('./features/assistants/PresentPage').then((m) => ({ default: m.PresentPage })),
);
const RunsScreen = lazy(() => import('./features/runs/RunsScreen').then((m) => ({ default: m.RunsScreen })));
const RunView = lazy(() => import('./features/runs/RunView').then((m) => ({ default: m.RunView })));
const CompareView = lazy(() =>
  import('./features/runs/CompareView').then((m) => ({ default: m.CompareView })),
);
const ApprovalsScreen = lazy(() =>
  import('./features/trust/ApprovalsScreen').then((m) => ({ default: m.ApprovalsScreen })),
);
const RulesScreen = lazy(() =>
  import('./features/trust/RulesScreen').then((m) => ({ default: m.RulesScreen })),
);
const AuditScreen = lazy(() =>
  import('./features/trust/AuditScreen').then((m) => ({ default: m.AuditScreen })),
);
const PrivacyScreen = lazy(() =>
  import('./features/trust/PrivacyScreen').then((m) => ({ default: m.PrivacyScreen })),
);
const MemoryScreen = lazy(() =>
  import('./features/memory/MemoryScreen').then((m) => ({ default: m.MemoryScreen })),
);
const AssistantsScreen = lazy(() =>
  import('./features/models/AssistantsScreen').then((m) => ({ default: m.AssistantsScreen })),
);
const UsageScreen = lazy(() =>
  import('./features/models/UsageScreen').then((m) => ({ default: m.UsageScreen })),
);
const DocumentsLayout = lazy(() =>
  import('./features/knowledge/DocumentsLayout').then((m) => ({ default: m.DocumentsLayout })),
);
const IndexingPage = lazy(() =>
  import('./features/knowledge/IndexingPage').then((m) => ({ default: m.IndexingPage })),
);
const AskPage = lazy(() => import('./features/knowledge/AskPage').then((m) => ({ default: m.AskPage })));
const QualityPage = lazy(() =>
  import('./features/knowledge/QualityPage').then((m) => ({ default: m.QualityPage })),
);
const FilesScreen = lazy(() =>
  import('./features/files/FilesScreen').then((m) => ({ default: m.FilesScreen })),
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
              <Route index element={<Navigate to="/chat" replace />} />
              <Route path="/chat" element={<ChatScreen />} />
              <Route path="/chat/:conversationId" element={<ChatScreen />} />
              <Route path="/jobs" element={<JobsLayout />}>
                <Route index element={<JobsScreen />} />
                <Route path="schedule" element={<SchedulePage />} />
              </Route>
              <Route path="/settings" element={<SettingsScreen />} />
              <Route path="/tasks" element={<TasksScreen />} />
              <Route path="/tasks/:taskId" element={<TasksScreen />} />
              <Route path="/notes" element={<NotesScreen />} />
              <Route path="/notes/:noteId" element={<NotesScreen />} />
              <Route path="/notes/:noteId/history" element={<NotesScreen history />} />
              <Route path="/models" element={<ModelsScreen />} />
              <Route path="/assistants" element={<AssistantsLayout />}>
                <Route index element={<AssistantsScreen />} />
                <Route path="meetings" element={<MeetingsPage />} />
                <Route path="present" element={<PresentPage />} />
              </Route>
              <Route path="/runs" element={<RunsScreen />} />
              <Route path="/runs/:runId" element={<RunView />} />
              <Route path="/runs/:runId/compare/:otherId" element={<CompareView />} />
              <Route path="/memory" element={<MemoryScreen />} />
              <Route path="/approvals" element={<ApprovalsScreen />} />
              <Route path="/rules" element={<RulesScreen />} />
              <Route path="/audit" element={<AuditScreen />} />
              <Route path="/privacy" element={<PrivacyScreen />} />
              <Route path="/usage" element={<UsageScreen />} />
              <Route path="/calendar" element={<CalendarScreen />} />
              <Route path="/files" element={<FilesScreen />} />
              <Route path="/documents" element={<DocumentsLayout />}>
                <Route index element={<IndexingPage />} />
                <Route path="ask" element={<AskPage />} />
                <Route path="quality" element={<QualityPage />} />
              </Route>
              {ALL_ITEMS.filter((item) => item.milestone > BUILT).map((item) => (
                <Route key={item.path} path={`${item.path}/*`} element={<NotBuiltYet item={item} />} />
              ))}
              <Route path="*" element={<Navigate to="/chat" replace />} />
            </Route>
          </Routes>
        </Suspense>
      </ErrorBoundary>
    </ToastProvider>
  );
}
