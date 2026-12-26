# UI M8 files for laptop2 (47 files, commit c8d94c7)

Easy way: paste `scripts/laptop2_ui_m8_bundle.py` into `ui_m8_bundle.py` in the project folder and run `python ui_m8_bundle.py` (it checks every file). The one-line download in `scripts/laptop2_ui_m8_download.txt` also works.

After that: Run the backend tests (pytest) and the frontend tests (cd frontend && npm test). Migration 0008 runs on the next start.

- `README.md`
- `docs/ui/gap-log.md`
- `docs/ui/m8-design.md`
- `frontend/README.md`
- `frontend/src/App.tsx`
- `frontend/src/api/lumiApi.ts`
- `frontend/src/api/trustApi.ts`
- `frontend/src/api/types.ts`
- `frontend/src/features/assistants/PresentPage.tsx`
- `frontend/src/features/jobs/useFeed.ts`
- `frontend/src/features/shell/AppShell.test.tsx`
- `frontend/src/features/shell/AppShell.tsx`
- `frontend/src/features/shell/navigation.ts`
- `frontend/src/features/trust/ApprovalPopup.tsx`
- `frontend/src/features/trust/ApprovalsScreen.tsx`
- `frontend/src/features/trust/AuditScreen.tsx`
- `frontend/src/features/trust/DryRunBanner.tsx`
- `frontend/src/features/trust/M8.test.tsx`
- `frontend/src/features/trust/PrivacyScreen.tsx`
- `frontend/src/features/trust/RulesScreen.tsx`
- `frontend/src/features/trust/Trust.module.scss`
- `frontend/src/features/trust/words.ts`
- `frontend/src/lib/download.ts`
- `frontend/src/test/fakeTrust.ts`
- `frontend/src/test/server.ts`
- `frontend/src/test/setup.ts`
- `src/assistant/api/__init__.py`
- `src/assistant/api/errors.py`
- `src/assistant/api/routes/system.py`
- `src/assistant/api/routes/trust.py`
- `src/assistant/assistants/service.py`
- `src/assistant/assistants/tools.py`
- `src/assistant/boundary.py`
- `src/assistant/knowledge/indexer.py`
- `src/assistant/services/container.py`
- `src/assistant/services/errors.py`
- `src/assistant/services/files.py`
- `src/assistant/services/privacy.py`
- `src/assistant/services/trust.py`
- `src/assistant/storage/__init__.py`
- `src/assistant/storage/migrations/versions/0008_trust.py`
- `src/assistant/storage/models.py`
- `src/assistant/storage/trust.py`
- `src/assistant/workflows/email.py`
- `tests/test_cli.py`
- `tests/test_migrations.py`
- `tests/test_ui_m8_api.py`
