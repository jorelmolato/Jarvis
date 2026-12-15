import shutil
import sys
from importlib.metadata import distributions
from pathlib import Path


def main(output):
    root = Path(output)
    root.mkdir(parents=True, exist_ok=True)
    for distribution in distributions():
        name = distribution.metadata.get("Name")
        if not name:
            continue
        folder = root / f"{name}-{distribution.version}"
        folder.mkdir(exist_ok=True)
        metadata = distribution.read_text("METADATA")
        if metadata:
            (folder / "METADATA.txt").write_text(metadata, encoding="utf-8")
        for item in distribution.files or []:
            parts = item.parts
            info_index = next((i for i, part in enumerate(parts) if part.endswith(".dist-info")), None)
            if info_index is None:
                continue
            relative = Path(*parts[info_index + 1:])
            if not any(term in str(relative).lower() for term in ("license", "copying", "notice")):
                continue
            source = Path(distribution.locate_file(item))
            if source.is_file():
                target = folder / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, target)


if __name__ == "__main__":
    main(sys.argv[1])
