"""The ONE step that downloads: fetch the two local models into data/models/ (run by the user).

    python -m assistant knowledge download-models

Runs in its own process with Hugging Face's online mode allowed only there (the app itself forces
offline mode, see models.py). Telemetry stays off. After this, indexing and searching need no
network at all. To work fully offline from the start, copy an existing data/models/ folder instead.
"""

import os
import sys
from pathlib import Path


def download(models_root: str, names: list[str]) -> int:
    os.environ["HF_HUB_OFFLINE"] = "0"
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    os.environ["HF_HUB_DISABLE_IMPLICIT_TOKEN"] = "1"
    os.environ["DO_NOT_TRACK"] = "1"
    from huggingface_hub import snapshot_download

    for name in names:
        target = Path(models_root) / name.replace("/", "__")
        print(f"downloading {name} -> {target}", flush=True)
        snapshot_download(repo_id=name, local_dir=str(target),
                          allow_patterns=["*.json", "*.txt", "*.safetensors", "*.model", "sentence_*",
                                          "1_Pooling/*", "2_Normalize/*", "modules.json", "vocab*", "*tokenizer*"])
        print(f"  ok: {sum(1 for _ in target.rglob('*') if _.is_file())} files", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(download(sys.argv[1], sys.argv[2:]))
