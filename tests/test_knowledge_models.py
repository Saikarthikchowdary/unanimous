"""M6 and the ground rule 'only LLM API calls leave the machine': the embedding and re-ranking models
run locally, Hugging Face is forced offline (no downloads, no telemetry) whatever the computer says,
and indexing + searching + answering open no connection at all.

The last test uses the real downloaded models; it is skipped until
`python -m assistant knowledge download-models` has been run on this computer."""

import subprocess
import sys
from pathlib import Path

import pytest

from assistant.knowledge.models import FakeModels, LocalModels, ModelsMissing, is_downloaded
from assistant.llm.fake import ToolCall
from tests.m6_helpers import V2, build_library
from tests.test_llm_network import no_network  # noqa: F401 - the socket guard fixture

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def test_hugging_face_is_forced_offline_even_when_the_computer_allows_it():
    code = ("import os\n"
            "os.environ['HF_HUB_OFFLINE'] = '0'; os.environ['HF_HUB_DISABLE_TELEMETRY'] = '0'\n"
            "import assistant.knowledge.service\n"
            "import huggingface_hub.constants as c\n"
            "print(c.HF_HUB_OFFLINE, c.HF_HUB_DISABLE_TELEMETRY, os.environ['TRANSFORMERS_OFFLINE'])\n")
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=300)
    assert result.returncode == 0, result.stderr
    assert result.stdout.split() == ["True", "True", "1"]


def test_missing_models_are_reported_with_the_command_to_get_them_and_nothing_is_fetched(tmp_path, no_network):
    models = LocalModels(tmp_path / "models", "sentence-transformers/all-MiniLM-L6-v2",
                         "cross-encoder/ms-marco-MiniLM-L-6-v2")
    assert "python -m assistant knowledge download-models" in models.problem()
    with pytest.raises(ModelsMissing):
        models.embedder.embed(["hello"])


def test_indexing_searching_and_answering_open_no_connection(make_llm, tmp_path, no_network):
    docs = build_library(tmp_path / "files" / "docs")
    api = make_llm(knowledge_models=FakeModels(), workspaces={"docs": docs})
    api.client.post(f"{V2}/knowledge/sources", json={"name": "docs", "workspace": "docs"})
    api.client.post(f"{V2}/knowledge/sources/docs/index")
    api.services.jobs.run_due()
    api.script.add("fake-big", ToolCall("search_documents", {"query": "refunds"}), "7 days [S1].")
    assert api.client.post(f"{V2}/assistants/documents/chat", json={"message": "refunds?"}).status_code == 200
    api.client.post(f"{V2}/knowledge/check")


REAL_ROOT = PROJECT_ROOT / "data" / "models"
REAL = ("sentence-transformers/all-MiniLM-L6-v2", "cross-encoder/ms-marco-MiniLM-L-6-v2")


@pytest.mark.skipif(not all(is_downloaded(REAL_ROOT, name) for name in REAL),
                    reason="real models not downloaded (python -m assistant knowledge download-models)")
def test_the_real_models_find_a_passage_by_meaning_offline(no_network):
    models = LocalModels(REAL_ROOT, *REAL)
    vectors = models.embedder.embed(["How many holidays do staff get?", "Employees get 24 days of paid annual leave.",
                                     "The office wifi password is on the fridge."])
    assert vectors.shape[1] == models.embedder.dims
    assert float(vectors[0] @ vectors[1]) > float(vectors[0] @ vectors[2])
    scores = models.reranker.score("How many holidays do staff get?",
                                   ["Employees get 24 days of paid annual leave.", "Refunds take 7 days."])
    assert 0 <= scores[1] < scores[0] <= 1
