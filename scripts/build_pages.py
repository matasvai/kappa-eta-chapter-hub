"""Build the shareable demo into a dedicated static artifact directory."""

import hashlib
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    output = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT / "_site"
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        raise SystemExit("Choose an empty output directory for the Pages site.")
    shutil.copytree(ROOT / "pages", output, dirs_exist_ok=True)
    for script in ("build_runtime.py", "build_assets.py"):
        subprocess.run([sys.executable, ROOT / "scripts" / script, output], check=True)
    # Update dependencies first so each parent references its new content.
    for asset, parent in (
        ("runtime/application.zip", "engine.js"),
        ("engine.js", "client.js"),
        ("client.js", "index.html"),
    ):
        file = output / asset
        digest = hashlib.sha256(file.read_bytes()).hexdigest()[:16]
        versioned = file.with_stem(f"{file.stem}-{digest}")
        file.rename(versioned)
        source = output / parent
        content = source.read_text()
        if file.name not in content:
            raise ValueError(f"{parent} is missing its reference to {file.name}")
        source.write_text(content.replace(file.name, versioned.name))
    (output / ".nojekyll").touch()


if __name__ == "__main__":
    main()
