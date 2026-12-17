import shutil
import sys
from pathlib import Path

from huggingface_hub import hf_hub_download

from .app import ROOT


REPOSITORY = "Systran/faster-whisper-small.en"
REVISION = "d1d751a5f8271d482d14ca55d9e2deeebbae577f"
FILES = ("config.json", "model.bin", "tokenizer.json", "vocabulary.txt", "README.md")


def main():
    destination = ROOT / "models" / "faster-whisper-small.en"
    if destination.exists():
        raise RuntimeError(f"Model directory already exists: {destination}. Remove or move it before reinstalling.")
    downloaded = [(name, Path(hf_hub_download(REPOSITORY, name, revision=REVISION))) for name in FILES]
    destination.mkdir(parents=True)
    for name, source in downloaded:
        shutil.copyfile(source, destination / name)
    print(f"Installed command speech model: {destination}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError) as exc:
        print(f"Command speech model setup failed: {exc}", file=sys.stderr)
        sys.exit(1)
