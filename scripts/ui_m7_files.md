# UI M7 files for laptop2 (32 files, commit 6c8ec36)

Easy way: paste `scripts/laptop2_ui_m7_bundle.py` into `ui_m7_bundle.py` in the project folder and run `python ui_m7_bundle.py` (it checks every file). The one-line download in `scripts/laptop2_ui_m7_download.txt` also works.

After that: Backend: .venv\Scripts\python -m pytest tests/test_ui_m7_api.py -q. Frontend: cd frontend, npm install, npm test, npm run dev, then open Runs, Assistants (Meeting notes, Presentation & email) and Memory.

- `README.md`
- `docs/ui/gap-log.md`
- `docs/ui/m7-design.md`
- `frontend/README.md`
- `frontend/src/App.tsx`
- `frontend/src/api/lumiApi.ts`
- `frontend/src/api/types.ts`
- `frontend/src/api/workflowsApi.ts`
- `frontend/src/features/assistants/AssistantsLayout.tsx`
- `frontend/src/features/assistants/MeetingsPage.tsx`
- `frontend/src/features/assistants/PresentPage.tsx`
- `frontend/src/features/assistants/sandbox.ts`
- `frontend/src/features/jobs/useFeed.ts`
- `frontend/src/features/memory/MemoryScreen.tsx`
- `frontend/src/features/memory/memoryWords.ts`
- `frontend/src/features/models/M5.test.tsx`
- `frontend/src/features/runs/CompareView.tsx`
- `frontend/src/features/runs/M7.test.tsx`
- `frontend/src/features/runs/RunView.tsx`
- `frontend/src/features/runs/Runs.module.scss`
- `frontend/src/features/runs/RunsScreen.tsx`
- `frontend/src/features/runs/runWords.ts`
- `frontend/src/features/runs/timeline.test.ts`
- `frontend/src/features/runs/timeline.ts`
- `frontend/src/features/shell/AppShell.test.tsx`
- `frontend/src/features/shell/navigation.ts`
- `frontend/src/test/fakeWorkflows.ts`
- `frontend/src/test/server.ts`
- `frontend/src/test/setup.ts`
- `src/assistant/api/routes/workflows.py`
- `src/assistant/workflows/runtime.py`
- `tests/test_ui_m7_api.py`
