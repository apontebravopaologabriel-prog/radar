"use client";

import { useEffect, useState } from "react";
import { requestJson } from "../../lib/http";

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

const ACTIVE_STATES = new Set<InstallState["status"]>(["downloading", "verifying", "installing"]);

export default function AppUpdates() {
  const [info, setInfo] = useState<UpdateInfo | null>(null);
  const [install, setInstall] = useState<InstallState | null>(null);
  const [checking, setChecking] = useState(false);
  const [checkedNow, setCheckedNow] = useState(false);
  const [error, setError] = useState("");

  async function check(force: boolean) {
    setChecking(true);
    setError("");
    try {
      const result = await requestJson<UpdateInfo>(force ? "/api/updates/check?force=true" : "/api/updates/check");
      setInfo(result);
      if (result.install && ACTIVE_STATES.has(result.install.status)) setInstall(result.install);
      if (force) setCheckedNow(true);
    } catch {
      setError("No se pudo comprobar si hay una versión nueva.");
    } finally {
      setChecking(false);
    }
  }

  useEffect(() => { void check(false); }, []);

  useEffect(() => {
    if (!install || !ACTIVE_STATES.has(install.status)) return;
    let active = true;
    const timer = window.setInterval(() => {
      requestJson<InstallState>("/api/updates/status")
        .then((next) => { if (active) setInstall(next); })
        .catch(() => { if (active && install.status === "installing") return; });
    }, 500);
    return () => { active = false; window.clearInterval(timer); };
  }, [install]);

  async function startUpdate() {
    if (!info?.latest) return;
    setError("");
    setInstall({ status: "downloading", progress: 0, version: info.latest, error: null });
    try {
      setInstall(await requestJson<InstallState>("/api/updates/install", { method: "POST" }));
    } catch (e) {
      setInstall({
        status: "failed",
        progress: 0,
        version: info.latest,
        error: e instanceof Error ? e.message : "No se pudo iniciar la actualización.",
      });
    }
  }

  const busy = Boolean(install && ACTIVE_STATES.has(install.status));
  const installText = !install || install.status === "idle"
    ? ""
    : install.status === "downloading"
      ? `Descargando v${install.version}… ${install.progress > 0 ? `${install.progress} %` : ""}`.trim()
      : install.status === "verifying"
        ? `Verificando SHA-256 de v${install.version}…`
        : install.status === "installing"
          ? `Instalando v${install.version}… Radar se reiniciará.`
          : install.error || "No se pudo actualizar automáticamente.";

  return <section className="set-section">
    <h2>Versión de Radar</h2>
    <p className="m-sub">
      {info ? `Versión instalada: v${info.current}.` : "Consultando versión…"} Se comprueban releases oficiales cada 15 minutos al abrir Radar.
    </p>
    <div className="set-actions">
      <button type="button" disabled={checking || busy} onClick={() => void check(true)}>
        {checking ? "Buscando…" : "Buscar actualizaciones"}
      </button>
      {info?.update_available && info.can_self_update && !busy && (
        <button type="button" className="m-primary" onClick={() => void startUpdate()}>
          {install?.status === "failed" ? "Reintentar actualización" : `Actualizar a v${info.latest}`}
        </button>
      )}
      {info?.update_available && info.url && (!info.can_self_update || install?.status === "failed") && (
        <a className="m-link" href={info.url} target="_blank" rel="noreferrer">Descargar v{info.latest} en GitHub →</a>
      )}
    </div>
    {installText && <p className="m-sub" role="status">{installText}</p>}
    {!installText && info?.update_available && info.latest && (
      <p className="m-sub" role="status">
        Hay una nueva versión disponible: <strong>v{info.latest}</strong>. {info.can_self_update ? "Se descarga, verifica SHA-256 e instala sin borrar tus datos." : ""}
      </p>
    )}
    {!installText && info && !info.update_available && checkedNow && (
      <p className="m-sub" role="status">Ya tienes la última versión disponible.</p>
    )}
    {error && <p role="alert">{error}</p>}
  </section>;
}
