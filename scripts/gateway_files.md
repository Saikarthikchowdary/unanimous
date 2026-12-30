# Company gateway files for laptop2 (25 files, commit 007003d)

Easy way: paste `scripts/laptop2_gateway_bundle.py` into `gateway_bundle.py` in the project folder and run `python gateway_bundle.py` (it checks every file).

After that: pip install -r requirements.txt, add LLM_GATEWAY_API_KEY to .env and [llm_gateway] to config.toml (see README: A company AI gateway), restart assistant serve.

- `.env.example`
- `README.md`
- `config.example.toml`
- `docs/gap-log.md`
- `docs/study-guide.md`
- `requirements.txt`
- `scripts/m6_files.md`
- `scripts/m7_files.md`
- `scripts/ui_m1_files.md`
- `scripts/ui_m2_files.md`
- `scripts/ui_m3_files.md`
- `scripts/ui_m4_files.md`
- `scripts/ui_m5_files.md`
- `scripts/ui_m6_files.md`
- `scripts/ui_m7_files.md`
- `scripts/ui_m8_files.md`
- `src/assistant/api/routes/llm.py`
- `src/assistant/api/routes/system.py`
- `src/assistant/llm/catalog.py`
- `src/assistant/llm/providers.py`
- `src/assistant/services/container.py`
- `src/assistant/settings.py`
- `tests/test_config_example.py`
- `tests/test_llm_catalog.py`
- `tests/test_llm_company_gateway.py`
