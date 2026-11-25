"""Monta o ZIP de cada plataforma a partir do instalador já exercitado no runner."""
import hashlib
import os
from pathlib import Path
import shutil
import sys


def main():
    bundle, extension, platform = sys.argv[1:]
    scripts = {"Windows": "install-windows.ps1", "macOS": "install-macos.sh", "Linux": "install-linux.sh"}
    root = Path(__file__).resolve().parents[1]
    packages = list((Path(os.environ["CARGO_TARGET_DIR"]) / "release/bundle" / bundle).glob(f"*.{extension}"))
    if len(packages) != 1:
        raise SystemExit(f"Esperado um instalador em {bundle}, encontrados {len(packages)}.")
    dest = root / "distribuicao"
    dest.mkdir()
    for source in [packages[0], root / "packaging" / scripts[platform], root / "README.md"]:
        shutil.copy2(source, dest / source.name)
    for name in ("login","painel","fila","perfis","parametros"):
        screenshot = root / "evidence" / f"{name}.png"
        if screenshot.is_file():
            shutil.copy2(screenshot, dest / f"Escritura_Sync_{name.capitalize()}.png")
    sums = []
    for path in sorted(dest.iterdir()):
        with path.open("rb") as file:
            sha = hashlib.sha256()
            for chunk in iter(lambda: file.read(1024 * 1024), b""):
                sha.update(chunk)
            digest = sha.hexdigest()
        sums.append(f"{digest}  {path.name}")
    (dest / "SHA256SUMS.txt").write_text("\n".join(sums) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
