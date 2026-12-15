"""Monta a distribuição por lista positiva, sem copiar o ambiente do desenvolvedor."""

import base64
import hashlib
import importlib.metadata as metadata
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile


def stage(root, dest):
    if sys.version_info[:2] != (3, 14) or sys.maxsize < 2**32:
        raise RuntimeError("Use Python 3.14 x64.")
    dest.mkdir(parents=True, exist_ok=False)
    runtime = dest / "runtime"
    with zipfile.ZipFile(root / "build/tools/python.zip") as package:
        package.extractall(runtime)
    (runtime / "python314._pth").write_text("python314.zip\n.\npackages\n..\n", encoding="ascii")
    for line in (root / "windows/requirements.lock").read_text().splitlines():
        name, version = line.split("==")
        dist = metadata.distribution(name)
        if dist.version != version:
            raise ValueError(f"Confira windows/requirements.lock · {name}")
        for file in dist.files:
            if (file.is_absolute() or ".." in file.parts or "__pycache__" in file.parts
                    or file.suffix in (".pyc", ".pth") or file.name in ("direct_url.json", "RECORD")):
                continue
            source = Path(dist.locate_file(file))
            if not file.hash or file.hash.mode != "sha256":
                raise ValueError(f"Sem hash de instalação · {file}")
            actual = base64.urlsafe_b64encode(hashlib.sha256(source.read_bytes()).digest()).decode().rstrip("=")
            if actual != file.hash.value:
                raise ValueError(f"Pacote local alterado · {file}")
            target = runtime / "packages" / file
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)

    modules = subprocess.check_output(["git", "ls-files", "-z", "core", "bot"], cwd=root).decode().split("\0")
    for item in ["CHANGELOG.md", "config.py", "run.py", *modules]:
        if item == "CHANGELOG.md" or item.endswith(".py"):
            target = dest / item
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(root / item, target)
    for item in ("scripts/desktop_alert_hook.py", "windows/bridge.py"):
        shutil.copyfile(root / item, dest / Path(item).name)
    for item in dest.rglob("*"):
        if item.name in (".env", "auth.json", "access_key.json", "hooks.json") or item.suffix in (".log", ".sqlite", ".db"):
            raise ValueError("Pacote com dados locais")


if __name__ == "__main__":
    stage(Path(__file__).resolve().parents[1], Path(sys.argv[1]))
