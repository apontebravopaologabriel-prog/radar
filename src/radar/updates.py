"""GitHub Releases check and verified 1-click self-updater for packaged Windows builds."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.error import URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from radar import __version__
from radar.notifications import notify
from radar.settings import get_json_setting, get_setting, set_json_setting, set_setting

DEFAULT_REPO = "apontebravopaologabriel-prog/radar"
CACHE_TTL_SECONDS = 15 * 60
ERROR_BACKOFF_SECONDS = 10 * 60
CHECK_TIMEOUT_SECONDS = 3
DOWNLOAD_TIMEOUT_SECONDS = 30
MAX_CHECKSUM_BYTES = 65536
MAX_INSTALLER_BYTES = 350 * 1024 * 1024
_CACHE_KEY = "update_check_cache"
_NOTIFIED_KEY = "update_notified_version"
_VERSION_RE = re.compile(r"^v?(\d+(?:\.\d+)*)$")
_SHA256_LINE_RE = re.compile(r"^\s*([0-9a-fA-F]{64})\s+\*?(.+?)\s*$")

_WIN_UPDATE_SCRIPT = (
    "$pidToWait = [int]$env:RADAR_UPDATER_PID;"
    "try { Wait-Process -Id $pidToWait -Timeout 30 -ErrorAction SilentlyContinue } catch {};"
    "$args = @('/SILENT', '/NORESTART', '/CLOSEAPPLICATIONS', \"/DIR=$($env:RADAR_UPDATER_DIR)\");"
    "$p = Start-Process -FilePath $env:RADAR_UPDATER_INSTALLER -ArgumentList $args -Wait -PassThru;"
    "if ($p -and $p.ExitCode -eq 0 -and (Test-Path $env:RADAR_UPDATER_EXE)) {"
    "  Start-Process -FilePath $env:RADAR_UPDATER_EXE;"
    "}"
)

_install_lock = threading.Lock()
_install_state: dict[str, Any] = {"status": "idle", "progress": 0, "version": None, "error": None}
_shutdown_hook: Callable[[], None] | None = None


class _HttpsOnlyRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not str(newurl).startswith("https://"):
            raise ValueError("Redirección insegura bloqueada")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_OPENER = build_opener(_HttpsOnlyRedirectHandler)


def register_shutdown(callback: Callable[[], None] | None) -> None:
    """Register the desktop process shutdown callback used right before the installer runs."""
    global _shutdown_hook
    _shutdown_hook = callback


def can_self_update() -> bool:
    """Self-update is only enabled for the packaged Windows Radar.exe desktop build."""
    return (
        sys.platform == "win32"
        and bool(getattr(sys, "frozen", False))
        and Path(sys.executable).name.lower() == "radar.exe"
    )


def _parse_version(raw: str | None) -> tuple[int, ...] | None:
    if not raw or not isinstance(raw, str):
        return None
    match = _VERSION_RE.match(raw.strip())
    return tuple(int(part) for part in match.group(1).split(".")) if match else None


def is_newer(latest: str | None, current: str = __version__) -> bool:
    a, b = _parse_version(latest), _parse_version(current)
    if a is None or b is None:
        return False
    width = max(len(a), len(b))
    return a + (0,) * (width - len(a)) > b + (0,) * (width - len(b))


def _safe_release_url(raw: str | None, repo: str) -> str | None:
    if not raw or not isinstance(raw, str):
        return None
    prefix = f"https://github.com/{repo}/releases"
    return raw if raw.startswith(prefix) else f"{prefix}/latest"


def _safe_asset_url(raw: str | None, repo: str) -> str | None:
    if not raw or not isinstance(raw, str):
        return None
    prefix = f"https://github.com/{repo}/releases/download/"
    return raw if raw.startswith(prefix) else None


def _parse_sha256_for(text: str, filename: str) -> str | None:
    target = filename.lower()
    for line in text.lstrip("\ufeff").splitlines():
        match = _SHA256_LINE_RE.match(line)
        if not match:
            continue
        digest, name = match.group(1).lower(), Path(match.group(2).strip()).name.lower()
        if name == target:
            return digest
    return None


def _fetch_latest_release(repo: str) -> dict[str, Any]:
    url = f"https://api.github.com/repos/{repo}/releases/latest"
    request = Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"Radar/{__version__}",
        },
    )
    with _OPENER.open(request, timeout=CHECK_TIMEOUT_SECONDS) as response:
        if response.status != 200:
            return {}
        payload = json.loads(response.read(65536).decode("utf-8", errors="replace"))
    if not isinstance(payload, dict) or payload.get("draft") or payload.get("prerelease"):
        return {}
    tag = str(payload.get("tag_name") or "").strip().lstrip("v")
    if _parse_version(tag) is None:
        return {}
    expected_exe = f"Radar-Setup-{tag}.exe"
    installer_url: str | None = None
    checksums_url: str | None = None
    for asset in payload.get("assets") or ():
        if not isinstance(asset, dict):
            continue
        name = str(asset.get("name") or "")
        download_url = _safe_asset_url(asset.get("browser_download_url"), repo)
        if not download_url:
            continue
        if name == expected_exe:
            installer_url = download_url
        elif name == "SHA256SUMS.txt":
            checksums_url = download_url
    return {
        "latest": tag,
        "url": _safe_release_url(payload.get("html_url"), repo),
        "installer_name": expected_exe if installer_url else None,
        "installer_url": installer_url,
        "checksums_url": checksums_url,
    }


def install_status() -> dict[str, Any]:
    with _install_lock:
        return dict(_install_state)


def _format_response(info: dict[str, Any]) -> dict[str, Any]:
    latest = info.get("latest")
    available = is_newer(latest, __version__)
    has_assets = bool(info.get("installer_url") and info.get("checksums_url"))
    return {
        "current": __version__,
        "latest": latest,
        "update_available": available,
        "url": info.get("url") if available else None,
        "can_self_update": bool(available and has_assets and can_self_update()),
        "install": install_status(),
    }


def _cached_release(repo: str, *, force: bool = False) -> dict[str, Any]:
    now = time.time()
    cached = get_json_setting(_CACHE_KEY, None)
    if not force and isinstance(cached, dict) and cached.get("repo") == repo:
        ttl = CACHE_TTL_SECONDS if cached.get("ok") else ERROR_BACKOFF_SECONDS
        if now - float(cached.get("checked_at") or 0) < ttl:
            return cached
    try:
        info = _fetch_latest_release(repo)
        entry = {"repo": repo, "checked_at": now, "ok": True, **info}
        set_json_setting(_CACHE_KEY, entry)
        return entry
    except (URLError, OSError, ValueError, TimeoutError):
        preserved = {
            k: cached.get(k)
            for k in ("latest", "url", "installer_name", "installer_url", "checksums_url")
            if isinstance(cached, dict) and cached.get("repo") == repo
        }
        entry = {"repo": repo, "checked_at": now, "ok": False, **preserved}
        set_json_setting(_CACHE_KEY, entry)
        return entry


def check_for_update(*, force: bool = False) -> dict[str, Any]:
    """Return latest release info using a 15 min cache (unless forced); notifies OS once per new version."""
    if os.getenv("RADAR_UPDATE_CHECK") == "0" or (os.getenv("PYTEST_CURRENT_TEST") and not force):
        return _format_response({})
    repo = (os.getenv("RADAR_RELEASES_REPO") or DEFAULT_REPO).strip()
    info = _cached_release(repo, force=force)
    result = _format_response(info)
    latest = result["latest"]
    if result["update_available"] and latest and get_setting(_NOTIFIED_KEY) != latest:
        set_setting(_NOTIFIED_KEY, latest)
        notify("Radar · Nueva versión", f"Radar v{latest} está disponible para descargar.")
    return result


def _download_bytes(url: str, max_bytes: int) -> bytes:
    request = Request(url, headers={"User-Agent": f"Radar/{__version__}"})
    with _OPENER.open(request, timeout=DOWNLOAD_TIMEOUT_SECONDS) as response:
        if response.status != 200:
            raise OSError(f"HTTP {response.status}")
        data = response.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ValueError("El archivo de verificación supera el tamaño permitido")
    return data


def _download_installer(url: str, dest: Path, on_progress: Callable[[int], None]) -> str:
    request = Request(url, headers={"User-Agent": f"Radar/{__version__}"})
    digest = hashlib.sha256()
    received = 0
    with _OPENER.open(request, timeout=DOWNLOAD_TIMEOUT_SECONDS) as response:
        if response.status != 200:
            raise OSError(f"HTTP {response.status}")
        total = int(response.headers.get("Content-Length") or 0)
        if total > MAX_INSTALLER_BYTES:
            raise ValueError("El instalador supera el tamaño máximo esperado")
        with dest.open("wb") as handle:
            while True:
                chunk = response.read(65536)
                if not chunk:
                    break
                received += len(chunk)
                if received > MAX_INSTALLER_BYTES:
                    raise ValueError("El instalador supera el tamaño máximo esperado")
                handle.write(chunk)
                digest.update(chunk)
                if total > 0:
                    on_progress(min(99, int(received * 100 / total)))
    return digest.hexdigest()


def _launch_windows_updater(installer: Path) -> None:
    app_exe = Path(sys.executable).resolve()
    env = {
        **os.environ,
        "RADAR_UPDATER_PID": str(os.getpid()),
        "RADAR_UPDATER_INSTALLER": str(installer),
        "RADAR_UPDATER_DIR": str(app_exe.parent),
        "RADAR_UPDATER_EXE": str(app_exe),
    }
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
    subprocess.Popen(
        ["powershell.exe", "-NoProfile", "-WindowStyle", "Hidden", "-NonInteractive", "-Command", _WIN_UPDATE_SCRIPT],
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=flags,
        close_fds=True,
    )


def _schedule_exit() -> None:
    def shutdown() -> None:
        if _shutdown_hook is not None:
            try:
                _shutdown_hook()
            except Exception:
                logging.getLogger(__name__).debug("Shutdown hook failed during update", exc_info=True)
        # Guarantee the process exits even if a GUI thread blocks teardown.
        threading.Timer(2.0, lambda: os._exit(0)).start()

    threading.Timer(0.6, shutdown).start()


def _run_install(version: str, installer_name: str, installer_url: str, checksums_url: str) -> None:
    dest_dir = Path(tempfile.gettempdir()) / "radar-updates"
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / installer_name
    try:
        checksum_text = _download_bytes(checksums_url, MAX_CHECKSUM_BYTES).decode("utf-8", errors="replace")
        expected = _parse_sha256_for(checksum_text, installer_name)
        if not expected:
            raise ValueError(f"SHA256SUMS.txt no contiene {installer_name}")

        def report(pct: int) -> None:
            with _install_lock:
                _install_state["progress"] = pct

        actual = _download_installer(installer_url, dest, report)
        with _install_lock:
            _install_state.update(status="verifying", progress=100)
        if not hmac.compare_digest(actual, expected):
            dest.unlink(missing_ok=True)
            raise ValueError("La suma SHA-256 del instalador no coincide; actualización cancelada.")

        with _install_lock:
            _install_state.update(status="installing", progress=100)
        _launch_windows_updater(dest)
        _schedule_exit()
    except Exception as exc:  # noqa: BLE001 - visible to the UI status banner
        dest.unlink(missing_ok=True)
        with _install_lock:
            _install_state.update(status="failed", error=str(exc)[:180])


def start_self_update() -> dict[str, Any]:
    """Download, verify SHA-256, and hand off to the silent Inno Setup installer on Windows."""
    if not can_self_update():
        raise ValueError("La actualización automática solo está disponible en Radar.exe para Windows.")
    repo = (os.getenv("RADAR_RELEASES_REPO") or DEFAULT_REPO).strip()
    info = _cached_release(repo, force=False)
    latest = info.get("latest")
    installer_name = info.get("installer_name")
    installer_url = _safe_asset_url(info.get("installer_url"), repo)
    checksums_url = _safe_asset_url(info.get("checksums_url"), repo)
    if not (is_newer(latest, __version__) and installer_name and installer_url and checksums_url):
        raise ValueError("No hay un instalador oficial más reciente disponible.")
    with _install_lock:
        if _install_state["status"] in {"downloading", "verifying", "installing"}:
            raise RuntimeError("Ya hay una actualización en curso.")
        _install_state.update(status="downloading", progress=0, version=latest, error=None)
        snapshot = dict(_install_state)
    threading.Thread(
        target=_run_install,
        args=(str(latest), str(installer_name), installer_url, checksums_url),
        daemon=True,
        name="radar-self-update",
    ).start()
    return snapshot
