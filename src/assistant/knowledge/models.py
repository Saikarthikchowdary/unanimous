"""The two local models: one turns text into a meaning vector (embedder), one scores how well a
passage answers a question (re-ranker). Both run on this computer, from files in data/models/.

Nothing is downloaded while the app runs: Hugging Face's offline mode is forced on and its
telemetry off before any of its code is imported. The model files get onto the computer ONCE, by
the user's own command  `python -m assistant knowledge download-models`  (see download.py and
gap log G84) - exactly like `pip install` gets the packages.

Tests use FakeModels (below): word vectors, no torch, no files, the same answers every time.
"""

import hashlib
import math
import os
import re
import threading
from pathlib import Path

import numpy as np

# Before transformers / huggingface_hub are ever imported: never go online, never send telemetry.
for _name, _value in {"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "HF_DATASETS_OFFLINE": "1",
                      "HF_HUB_DISABLE_TELEMETRY": "1", "HF_HUB_DISABLE_IMPLICIT_TOKEN": "1",
                      "DO_NOT_TRACK": "1", "TOKENIZERS_PARALLELISM": "false"}.items():
    os.environ[_name] = _value


class ModelsMissing(Exception):
    """The model files are not on this computer yet."""


def model_dir(models_root: Path, name: str) -> Path:
    return Path(models_root) / name.replace("/", "__")


def is_downloaded(models_root: Path, name: str) -> bool:
    folder = model_dir(models_root, name)
    return folder.is_dir() and (folder / "config.json").exists()


def _normalise(matrix: np.ndarray) -> np.ndarray:
    matrix = np.asarray(matrix, dtype=np.float32)
    if matrix.ndim == 1:
        matrix = matrix[None, :]
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return matrix / norms


class LocalModels:
    """Loads each model the first time it is needed (torch is slow to import: `serve` stays fast)."""

    def __init__(self, models_root: Path, embedding_model: str, reranker_model: str):
        self.root = Path(models_root)
        self.embedding_name = embedding_model
        self.reranker_name = reranker_model
        self._embedder = None
        self._reranker = None
        self._lock = threading.Lock()

    def problem(self) -> str | None:
        missing = [n for n in (self.embedding_name, self.reranker_name) if not is_downloaded(self.root, n)]
        if missing:
            return (f"the local model(s) {', '.join(missing)} are not on this computer yet: run "
                    "`python -m assistant knowledge download-models` once (it is the only step that downloads)")
        return None

    def describe(self) -> dict:
        return {"embedding_model": self.embedding_name, "reranker_model": self.reranker_name,
                "folder": str(self.root), "ready": self.problem() is None, "problem": self.problem()}

    @property
    def embedder(self):
        with self._lock:
            if self._embedder is None:
                problem = self.problem()
                if problem:
                    raise ModelsMissing(problem)
                self._embedder = SentenceTransformerEmbedder(self.embedding_name,
                                                             model_dir(self.root, self.embedding_name))
            return self._embedder

    @property
    def reranker(self):
        with self._lock:
            if self._reranker is None:
                problem = self.problem()
                if problem:
                    raise ModelsMissing(problem)
                self._reranker = CrossEncoderReranker(self.reranker_name, model_dir(self.root, self.reranker_name))
            return self._reranker


class SentenceTransformerEmbedder:
    def __init__(self, name: str, folder: Path):
        from sentence_transformers import SentenceTransformer

        self.name = name
        self.model = SentenceTransformer(str(folder), device="cpu", local_files_only=True)
        size = getattr(self.model, "get_embedding_dimension", None) or self.model.get_sentence_embedding_dimension
        self.dims = int(size())

    def embed(self, texts: list[str]) -> np.ndarray:
        vectors = self.model.encode(list(texts), batch_size=32, convert_to_numpy=True,
                                    normalize_embeddings=True, show_progress_bar=False)
        return np.asarray(vectors, dtype=np.float32)


class CrossEncoderReranker:
    """Reads the question and the passage TOGETHER (unlike the embedder, which reads them apart),
    so it judges "does this passage answer this question" much better. Score: 0 (no) to 1 (yes)."""

    def __init__(self, name: str, folder: Path):
        from sentence_transformers import CrossEncoder

        self.name = name
        self.model = CrossEncoder(str(folder), device="cpu", local_files_only=True)

    def score(self, question: str, passages: list[str]) -> list[float]:
        if not passages:
            return []
        import torch

        scores = self.model.predict([(question, p) for p in passages], batch_size=32, show_progress_bar=False,
                                    activation_fn=torch.nn.Sigmoid())
        return [float(s) for s in np.asarray(scores).reshape(-1)]


# ---------------------------------------------------------------- fakes for tests and demos

_WORD = re.compile(r"[0-9a-zA-ZÀ-ɏऀ-ॿ]+")
# A few words that mean the same thing, so the fake "meaning" search can find what keywords miss.
SYNONYMS = {"holiday": "leave", "holidays": "leave", "vacation": "leave", "pto": "leave", "time-off": "leave",
            "salary": "pay", "salaries": "pay", "compensation": "pay", "wage": "pay", "wages": "pay",
            "price": "cost", "prices": "cost", "pricing": "cost", "costs": "cost", "expense": "cost",
            "expenses": "cost", "budget": "cost", "car": "vehicle", "automobile": "vehicle",
            "boss": "manager", "lead": "manager", "staff": "employee", "staffers": "employee",
            "employees": "employee", "workers": "employee", "deadline": "due", "due-date": "due"}
FAKE_STOP = {"the", "a", "an", "of", "to", "in", "and", "or", "is", "are", "for", "on", "what", "how", "many",
             "much", "does", "do", "with", "at", "by", "it", "be", "this", "that", "which", "who", "our", "my"}


def fake_words(text: str) -> list[str]:
    words = []
    for raw in _WORD.findall(text.lower()):
        word = SYNONYMS.get(raw, raw)
        if word.endswith("s") and len(word) > 4 and not word.endswith("ss"):
            word = SYNONYMS.get(word[:-1], word[:-1])
        if word not in FAKE_STOP:
            words.append(word)
    return words


class FakeEmbedder:
    """Hashed bag of (synonym-merged) words: similar wording -> similar vectors. Deterministic."""

    name = "fake/hash-embedder"
    dims = 256

    def embed(self, texts: list[str]) -> np.ndarray:
        matrix = np.zeros((len(texts), self.dims), dtype=np.float32)
        for row, text in enumerate(texts):
            for word in fake_words(text):
                slot = int(hashlib.md5(word.encode()).hexdigest()[:8], 16) % self.dims
                matrix[row, slot] += 1.0
        return _normalise(matrix) if len(texts) else matrix


class FakeReranker:
    """Share of the question's words found in the passage, squashed to 0..1."""

    name = "fake/overlap-reranker"

    def score(self, question: str, passages: list[str]) -> list[float]:
        wanted = set(fake_words(question))
        scores = []
        for passage in passages:
            if not wanted:
                scores.append(0.0)
                continue
            have = set(fake_words(passage))
            share = len(wanted & have) / len(wanted)
            # the same scale as the real cross-encoder: unrelated ~0.001, a paraphrase ~0.05, a match ~1
            scores.append(round(1 / (1 + math.exp(-16 * (share - 0.65))), 4))
        return scores


class FakeModels:
    def __init__(self):
        self.embedder = FakeEmbedder()
        self.reranker = FakeReranker()
        self.embedding_name = self.embedder.name
        self.reranker_name = self.reranker.name

    def problem(self) -> str | None:
        return None

    def describe(self) -> dict:
        return {"embedding_model": self.embedding_name, "reranker_model": self.reranker_name, "folder": None,
                "ready": True, "problem": None, "fake": True}
