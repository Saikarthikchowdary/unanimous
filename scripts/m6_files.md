# M6 files to copy to laptop2 (54 files)

## The easy way (no copying 54 files)

In PowerShell, in the **project folder** (where `pyproject.toml` is):

**Way 1: one line (needs Python to reach GitHub, like pip does).** Open
[laptop2_m6_download.txt](https://raw.githubusercontent.com/Saikarthikchowdary/unanimous/main/scripts/laptop2_m6_download.txt),
copy the one line, paste it, press Enter. It ends with `done 54`.

**Way 2: one paste, no network.** Open
[laptop2_m6_bundle.py](https://raw.githubusercontent.com/Saikarthikchowdary/unanimous/main/scripts/laptop2_m6_bundle.py),
press Ctrl+A, Ctrl+C, and paste it into a new file `m6_bundle.py` in the project folder. Then:
```powershell
python m6_bundle.py
```
It writes all 54 files and ends with `ALL 54 M6 FILES OK`. Delete `m6_bundle.py` afterwards.

Either way, then: `python -m pip install -r requirements.txt`, `python -m pip install -e .`,
`python -m assistant knowledge download-models`.

## The manual way (one file at a time)

Open each link, select all (Ctrl+A), copy, and paste into the same path on laptop2.
NEW = the file does not exist yet on laptop2; create it (and its folder).
Then install the new packages and models (docs/m6-output-testing.md, step 0a) and run the check:
paste the one line from `scripts/check_m6_files.txt` into PowerShell in the project folder. It must print `ALL 54 M6 FILES OK`.

1. `README.md` - changed - [raw](https://raw.githubusercontent.com/Saikarthikchowdary/unanimous/main/README.md)
2. `config.example.toml` - changed - [raw](https://raw.githubusercontent.com/Saikarthikchowdary/unanimous/main/config.example.toml)
3. `docs/gap-log.md` - changed - [raw](https://raw.githubusercontent.com/Saikarthikchowdary/unanimous/main/docs/gap-log.md)
4. `docs/m6-design.md` - **NEW** - [raw](https://raw.githubusercontent.com/Saikarthikchowdary/unanimous/main/docs/m6-design.md)
5. `docs/m6-output-testing.md` - **NEW** - [raw](https://raw.githubusercontent.com/Saikarthikchowdary/unanimous/main/docs/m6-output-testing.md)
6. `docs/m6-plan.md` - **NEW** - [raw](https://raw.githubusercontent.com/Saikarthikchowdary/unanimous/main/docs/m6-plan.md)
7. `docs/seed-tests.md` - changed - [raw](https://raw.githubusercontent.com/Saikarthikchowdary/unanimous/main/docs/seed-tests.md)
8. `pyproject.toml` - changed - [raw](https://raw.githubusercontent.com/Saikarthikchowdary/unanimous/main/pyproject.toml)
9. `requirements.txt` - changed - [raw](https://raw.githubusercontent.com/Saikarthikchowdary/unanimous/main/requirements.txt)
10. `scripts/demo_m6.py` - **NEW** - [raw](https://raw.githubusercontent.com/Saikarthikchowdary/unanimous/main/scripts/demo_m6.py)
11. `src/assistant/api/__init__.py` - changed - [raw](https://raw.githubusercontent.com/Saikarthikchowdary/unanimous/main/src/assistant/api/__init__.py)
12. `src/assistant/api/errors.py` - changed - [raw](https://raw.githubusercontent.com/Saikarthikchowdary/unanimous/main/src/assistant/api/errors.py)
13. `src/assistant/api/routes/knowledge.py` - **NEW** - [raw](https://raw.githubusercontent.com/Saikarthikchowdary/unanimous/main/src/assistant/api/routes/knowledge.py)
14. `src/assistant/assistants/knowledge_tools.py` - **NEW** - [raw](https://raw.githubusercontent.com/Saikarthikchowdary/unanimous/main/src/assistant/assistants/knowledge_tools.py)
15. `src/assistant/assistants/prompts/documents.md` - **NEW** - [raw](https://raw.githubusercontent.com/Saikarthikchowdary/unanimous/main/src/assistant/assistants/prompts/documents.md)
16. `src/assistant/assistants/prompts/research.md` - **NEW** - [raw](https://raw.githubusercontent.com/Saikarthikchowdary/unanimous/main/src/assistant/assistants/prompts/research.md)
17. `src/assistant/assistants/prompts/tables.md` - **NEW** - [raw](https://raw.githubusercontent.com/Saikarthikchowdary/unanimous/main/src/assistant/assistants/prompts/tables.md)
18. `src/assistant/assistants/service.py` - changed - [raw](https://raw.githubusercontent.com/Saikarthikchowdary/unanimous/main/src/assistant/assistants/service.py)
19. `src/assistant/assistants/tools.py` - changed - [raw](https://raw.githubusercontent.com/Saikarthikchowdary/unanimous/main/src/assistant/assistants/tools.py)
20. `src/assistant/cli.py` - changed - [raw](https://raw.githubusercontent.com/Saikarthikchowdary/unanimous/main/src/assistant/cli.py)
21. `src/assistant/jobs/handlers.py` - changed - [raw](https://raw.githubusercontent.com/Saikarthikchowdary/unanimous/main/src/assistant/jobs/handlers.py)
22. `src/assistant/jobs/system.py` - changed - [raw](https://raw.githubusercontent.com/Saikarthikchowdary/unanimous/main/src/assistant/jobs/system.py)
23. `src/assistant/jobs/worker.py` - changed - [raw](https://raw.githubusercontent.com/Saikarthikchowdary/unanimous/main/src/assistant/jobs/worker.py)
24. `src/assistant/knowledge/__init__.py` - **NEW** - [raw](https://raw.githubusercontent.com/Saikarthikchowdary/unanimous/main/src/assistant/knowledge/__init__.py)
25. `src/assistant/knowledge/chunking.py` - **NEW** - [raw](https://raw.githubusercontent.com/Saikarthikchowdary/unanimous/main/src/assistant/knowledge/chunking.py)
26. `src/assistant/knowledge/conflicts.py` - **NEW** - [raw](https://raw.githubusercontent.com/Saikarthikchowdary/unanimous/main/src/assistant/knowledge/conflicts.py)
27. `src/assistant/knowledge/download.py` - **NEW** - [raw](https://raw.githubusercontent.com/Saikarthikchowdary/unanimous/main/src/assistant/knowledge/download.py)
28. `src/assistant/knowledge/evaluate.py` - **NEW** - [raw](https://raw.githubusercontent.com/Saikarthikchowdary/unanimous/main/src/assistant/knowledge/evaluate.py)
29. `src/assistant/knowledge/indexer.py` - **NEW** - [raw](https://raw.githubusercontent.com/Saikarthikchowdary/unanimous/main/src/assistant/knowledge/indexer.py)
30. `src/assistant/knowledge/models.py` - **NEW** - [raw](https://raw.githubusercontent.com/Saikarthikchowdary/unanimous/main/src/assistant/knowledge/models.py)
31. `src/assistant/knowledge/parsers.py` - **NEW** - [raw](https://raw.githubusercontent.com/Saikarthikchowdary/unanimous/main/src/assistant/knowledge/parsers.py)
32. `src/assistant/knowledge/retrieval.py` - **NEW** - [raw](https://raw.githubusercontent.com/Saikarthikchowdary/unanimous/main/src/assistant/knowledge/retrieval.py)
33. `src/assistant/knowledge/service.py` - **NEW** - [raw](https://raw.githubusercontent.com/Saikarthikchowdary/unanimous/main/src/assistant/knowledge/service.py)
34. `src/assistant/knowledge/tables.py` - **NEW** - [raw](https://raw.githubusercontent.com/Saikarthikchowdary/unanimous/main/src/assistant/knowledge/tables.py)
35. `src/assistant/services/container.py` - changed - [raw](https://raw.githubusercontent.com/Saikarthikchowdary/unanimous/main/src/assistant/services/container.py)
36. `src/assistant/services/errors.py` - changed - [raw](https://raw.githubusercontent.com/Saikarthikchowdary/unanimous/main/src/assistant/services/errors.py)
37. `src/assistant/settings.py` - changed - [raw](https://raw.githubusercontent.com/Saikarthikchowdary/unanimous/main/src/assistant/settings.py)
38. `src/assistant/storage/__init__.py` - changed - [raw](https://raw.githubusercontent.com/Saikarthikchowdary/unanimous/main/src/assistant/storage/__init__.py)
39. `src/assistant/storage/knowledge.py` - **NEW** - [raw](https://raw.githubusercontent.com/Saikarthikchowdary/unanimous/main/src/assistant/storage/knowledge.py)
40. `src/assistant/storage/migrations/env.py` - changed - [raw](https://raw.githubusercontent.com/Saikarthikchowdary/unanimous/main/src/assistant/storage/migrations/env.py)
41. `src/assistant/storage/migrations/versions/0006_knowledge.py` - **NEW** - [raw](https://raw.githubusercontent.com/Saikarthikchowdary/unanimous/main/src/assistant/storage/migrations/versions/0006_knowledge.py)
42. `src/assistant/storage/models.py` - changed - [raw](https://raw.githubusercontent.com/Saikarthikchowdary/unanimous/main/src/assistant/storage/models.py)
43. `tests/conftest.py` - changed - [raw](https://raw.githubusercontent.com/Saikarthikchowdary/unanimous/main/tests/conftest.py)
44. `tests/m6_helpers.py` - **NEW** - [raw](https://raw.githubusercontent.com/Saikarthikchowdary/unanimous/main/tests/m6_helpers.py)
45. `tests/seed/m6_questions.json` - **NEW** - [raw](https://raw.githubusercontent.com/Saikarthikchowdary/unanimous/main/tests/seed/m6_questions.json)
46. `tests/seed/test_m6_seed.py` - **NEW** - [raw](https://raw.githubusercontent.com/Saikarthikchowdary/unanimous/main/tests/seed/test_m6_seed.py)
47. `tests/test_assistants.py` - changed - [raw](https://raw.githubusercontent.com/Saikarthikchowdary/unanimous/main/tests/test_assistants.py)
48. `tests/test_cli.py` - changed - [raw](https://raw.githubusercontent.com/Saikarthikchowdary/unanimous/main/tests/test_cli.py)
49. `tests/test_knowledge.py` - **NEW** - [raw](https://raw.githubusercontent.com/Saikarthikchowdary/unanimous/main/tests/test_knowledge.py)
50. `tests/test_knowledge_api.py` - **NEW** - [raw](https://raw.githubusercontent.com/Saikarthikchowdary/unanimous/main/tests/test_knowledge_api.py)
51. `tests/test_knowledge_models.py` - **NEW** - [raw](https://raw.githubusercontent.com/Saikarthikchowdary/unanimous/main/tests/test_knowledge_models.py)
52. `tests/test_knowledge_parsers.py` - **NEW** - [raw](https://raw.githubusercontent.com/Saikarthikchowdary/unanimous/main/tests/test_knowledge_parsers.py)
53. `tests/test_migrations.py` - changed - [raw](https://raw.githubusercontent.com/Saikarthikchowdary/unanimous/main/tests/test_migrations.py)
54. `tests/test_settings.py` - changed - [raw](https://raw.githubusercontent.com/Saikarthikchowdary/unanimous/main/tests/test_settings.py)
