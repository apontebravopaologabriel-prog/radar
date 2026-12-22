# Release checklist

Use a **clean checkout** for every distributable build, never a working copy containing personal data. A source ZIP is not a history cleanup. Do not distribute the data directory, logs, browser storage, CVs, portal profiles, local configuration or an existing virtual environment.

## Preflight

1. Run `python scripts/check-public.py` from a Git checkout. It checks version consistency, common private file names and selected text patterns, not binary contents, old commits or remote release assets. Review all new assets manually. README screenshots must come from an isolated database with fictitious listings and a fresh browser profile.
2. Run the [verification commands](operations.md#verification), including `npm run api:check` with the project Python environment active. Update the version in `pyproject.toml`, `src/radar/__init__.py` and both frontend manifests together.
3. Review Git author/committer metadata, branches, tags and downloadable releases separately. Use a GitHub-provided no-reply address for public commits. If an old revision contains personal data, coordinate a backup and explicit approval before replacing refs or removing releases. A history rewrite cannot recall downloads, forks or caches. Rotate any exposed credentials first.

## Source installation

Run **Actions → CI → Run workflow** to exercise `python instalar.py --smoke` on Windows and macOS runners with isolated data and automatic refresh disabled. This checks installation, API startup, static HTML and MCP registration. It does not test a graphical window, macOS Gatekeeper or Windows 10/11 compatibility on a clean desktop.

## Windows x64

Run **Actions → Windows installer → Run workflow** for a preview artifact. Python 3.12, Node 22, PyInstaller and Inno Setup 6 build a per-user installer with the existing AppId. The job installs it in a temporary directory and runs `Radar.exe --smoke` against isolated local storage. The CLI, MCP server and desktop share one application directory. No signing certificate is used.

For a local packaging test, build the static frontend and install `python -m pip install -e ".[desktop,jobspy]"` in a fresh environment. Run `pyinstaller packaging/radar.spec` from the repository root. `dist/Radar/` is the **whole** application, not just the executable. On Windows run `iscc /DAppVersion=1.1.0 packaging\radar.iss`. Keep the product version in sync with the source.

Before publishing, test on a clean Windows account with WebView2: verify the checksum, open the app, select the non-default market, skip CV import and replay the five-step guide. Confirm that the same market persists on restart, the welcome does not repeat, and the active map remains visible without WebGL. Check offline errors and that an unsuccessful update is not presented as success. Verify an upgrade and uninstall using **only synthetic data**. The uninstaller must not remove user data.

A matching `vX.Y.Z` tag builds a **draft**, not a public release. Review the installer, SHA256SUMS.txt, SmartScreen warning, known limitations and upgrade notes before publishing from GitHub. A checksum checks integrity, not publisher identity. Never point users at a previous installer as a preview of the new UI.
