"""Install a source checkout locally and launch Radar without shell activation."""

import os
import shutil
import subprocess
import sys
from pathlib import Path


def main():
    if sys.version_info < (3, 11):  # noqa: UP036 - runs before installing the project
        sys.exit("Necesitas Python 3.11 o posterior. Se recomienda Python 3.12.")
    try:
        import sqlite3
    except ImportError:
        sys.exit("Este Python no incluye sqlite3. Instala la distribución oficial de Python.")
    windows = os.name == "nt"
    npm = shutil.which("npm.cmd" if windows else "npm")
    if not npm or not shutil.which("node"):
        sys.exit("Instala Node.js 22 con npm y vuelve a abrir la terminal.")

    root = Path(__file__).resolve().parent
    scripts = root / ".venv" / ("Scripts" if windows else "bin")
    python = scripts / ("python.exe" if windows else "python")
    app = scripts / ("radar-app.exe" if windows else "radar-app")
    print(f"Preparando Radar con SQLite {sqlite3.sqlite_version}…", flush=True)
    if not python.is_file():
        subprocess.run([sys.executable, "-m", "venv", ".venv"], cwd=root, check=True)
    package = ".[desktop,jobspy]" if windows else "."
    subprocess.run([python, "-m", "pip", "install", "-e", package], cwd=root, check=True)
    subprocess.run([npm, "ci"], cwd=root / "frontend", check=True)
    subprocess.run([npm, "run", "build"], cwd=root / "frontend", check=True)
    print(f"Para volver a abrir Radar: {app.relative_to(root)}", flush=True)
    args = ["--smoke"] if "--smoke" in sys.argv else []
    subprocess.run([app, *args], cwd=root, check=True)


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as error:
        sys.exit(f"Falló el paso {error.cmd[0]}. Revisa el mensaje anterior.")
    except KeyboardInterrupt:
        pass
