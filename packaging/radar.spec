# Build from a clean checkout after the static export. Never package an app data directory.
from pathlib import Path
import sys

from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH).parent
FRONTEND = ROOT / 'frontend' / 'out'
PACKAGE = ROOT / 'src' / 'radar'
ICON = ROOT / 'packaging' / 'radar.ico'
for asset in ('radar.html', 'ajustes.html', 'maplibre/maplibre-gl-worker.mjs'):
    if not (FRONTEND / asset).is_file():
        raise SystemExit(f'Missing {asset}. Build the frontend first.')

assets = [
    'places_lima.json', 'places_peru.json', 'places_peru_departments.json', 'places_countries.json',
    'help.md', 'agent/soul.md', 'db/schema_sqlite.sql', 'careers/qualifications.json',
    'careers/packs/industrial_engineering.json', 'careers/packs/sistemas_software.json',
]
datas = [(str(PACKAGE / item), str(Path('radar') / Path(item).parent)) for item in assets]
datas.append((str(FRONTEND), 'frontend_out'))
hidden = collect_submodules('uvicorn') + ['radar.api', 'radar.mcp.server', 'jobspy', 'pypdfium2_raw']
if sys.platform == 'win32':
    hidden += collect_submodules('keyring.backends') + ['webview']


def program(entry, name, console):
    script = ROOT / 'packaging' / f'entry_{entry}.py'
    analysis = Analysis([str(script)], pathex=[str(ROOT / 'src')], datas=datas, hiddenimports=hidden,
                        excludes=['tkinter', 'matplotlib', 'pytest', 'ruff'])
    exe_icon = str(ICON) if (not console and ICON.is_file()) else None
    exe = EXE(PYZ(analysis.pure), analysis.scripts, [], exclude_binaries=True, name=name, console=console, icon=exe_icon)
    return exe, analysis.binaries, analysis.datas


COLLECT(*program('desktop', 'Radar', False), *program('mcp', 'radar-mcp', True),
        *program('cli', 'radar-cli', True), name='Radar')
