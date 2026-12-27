"use client";

import { useEffect, useRef, useState } from "react";
import { requestJson } from "../lib/http";

type InstallState = {
  status: "idle" | "downloading" | "verifying" | "installing" | "failed";
  progress: number;
  version: string | null;
  error: string | null;
};

type UpdateInfo = {
  current: string;
  latest: string | null;
  update_available: boolean;
  url: string | null;
  can_self_update?: boolean;
  install?: InstallState;
};

const DISMISSED_KEY = "radar.dismissed_release";
const ACTIVE_STATES = new Set<InstallState["status"]>(["downloading", "verifying", "installing"]);

export default function ReleaseNotice() {
  const [release, setRelease] = useState<{ version: string; url: string; canSelfUpdate: boolean } | null>(null);
  const [install, setInstall] = useState<InstallState | null>(null);
  const lastCheckedRef = useRef(0);

  useEffect(() => {
    const controller = new AbortController();
    const check = () => {
      const now = Date.now();
      if (now - lastCheckedRef.current < 60_000) return;
      lastCheckedRef.current = now;
      requestJson<UpdateInfo>("/api/updates/check", { signal: controller.signal })
        .then((info) => {
          if (!info.update_available || !info.latest || !info.url) return;
          const active = info.install && ACTIVE_STATES.has(info.install.status);
          try {
            if (!active && localStorage.getItem(DISMISSED_KEY) === info.latest) return;
          } catch { /* Storage is optional. */ }
          setRelease({ version: info.latest, url: info.url, canSelfUpdate: Boolean(info.can_self_update) });
          if (active && info.install) setInstall(info.install);
        })
        .catch(() => undefined);
    };
    check();
    const onVisible = () => { if (document.visibilityState === "visible") check(); };
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      document.removeEventListener("visibilitychange", onVisible);
      controller.abort();
    };
  }, []);

  useEffect(() => {
    if (!install || !ACTIVE_STATES.has(install.status)) return;
    let active = true;
    const timer = window.setInterval(() => {
      requestJson<InstallState>("/api/updates/status")
        .then((next) => { if (active) setInstall(next); })
        .catch(() => {
          // Connection drops while Radar closes for the silent installer.
          if (active && install.status === "installing") return;
        });
    }, 500);
    return () => { active = false; window.clearInterval(timer); };
  }, [install]);

  if (!release) return null;

  const busy = Boolean(install && ACTIVE_STATES.has(install.status));

  const startUpdate = () => {
    setInstall({ status: "downloading", progress: 0, version: release.version, error: null });
    requestJson<InstallState>("/api/updates/install", { method: "POST" })
      .then(setInstall)
      .catch((reason) => {
        setInstall({
          status: "failed",
          progress: 0,
          version: release.version,
          error: reason instanceof Error ? reason.message : "No se pudo iniciar la actualización.",
        });
      });
  };

  const dismiss = () => {
    try { localStorage.setItem(DISMISSED_KEY, release.version); } catch { /* Storage is optional. */ }
    setRelease(null);
  };

  const statusText = !install || install.status === "idle"
    ? `Nueva versión · Radar v${release.version}`
    : install.status === "downloading"
      ? `Descargando v${release.version}… ${install.progress > 0 ? `${install.progress} %` : ""}`.trim()
      : install.status === "verifying"
        ? `Verificando SHA-256 de v${release.version}…`
        : install.status === "installing"
          ? `Instalando v${release.version}… Radar se reiniciará`
          : install.error || "No se pudo actualizar automáticamente.";

  return (
    <aside className="release-notice" role="status">
      <div className="release-notice-copy">
        <strong>{statusText}</strong>
        {(!install || install.status === "idle") && (
          <span>{release.canSelfUpdate ? "Actualiza en 1 clic sin perder tus ofertas ni tus datos." : "Disponible en GitHub Releases."}</span>
        )}
      </div>
      <div className="release-notice-actions">
        {release.canSelfUpdate && !busy && (
          <button type="button" className="release-primary" onClick={startUpdate}>
            {install?.status === "failed" ? "Reintentar" : "Actualizar ahora"}
          </button>
        )}
        {(!release.canSelfUpdate || install?.status === "failed") && (
          <a href={release.url} target="_blank" rel="noreferrer">Descargar</a>
        )}
        {!busy && (
          <button type="button" onClick={dismiss} aria-label="Cerrar aviso de versión">Más tarde</button>
        )}
      </div>
    </aside>
  );
}
