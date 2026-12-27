"use client";

import { useEffect, useState, type FormEvent, type MouseEvent } from "react";
import type { components } from "../../lib/api-schema";
import { api, type Career, type Doctor } from "../../lib/desktop-api";
import { requestJson } from "../../lib/http";
import { fetchCaptureCoverage } from "../../lib/refresh-api";
import MarketProfileEditor from "../MarketProfileEditor";
import MyCvProfile from "../MyCvProfile";
import ProfileTab from "./ProfileTab";
import AgentSettingsPanel from "./AgentSettingsPanel";
import CustomCareerForm from "./CustomCareerForm";
import McpConnect from "./McpConnect";
import { SettingsRefresh } from "./RefreshPanel";
import RefreshSchedule from "./RefreshSchedule";
import AppUpdates from "./AppUpdates";
import CaptureAudit from "./CaptureAudit";
import "./settings.css";

const STOP_LABELS: Record<string, string> = { exhausted: "Páginas agotadas", repeated: "Página repetida", budget: "Al límite", stale: "Página antigua", restricted: "Restricción", failed: "Falló", empty: "Sin resultados", sparse: "Pocos resultados", unverified: "Fin no verificado" };
const TABS = { perfil: "Mi CV", busqueda: "Búsqueda", actualizaciones: "Actualizaciones", ia: "IA", mcp: "Clientes MCP", datos: "Datos" } as const;
type SettingsTab = keyof typeof TABS;
const WEIGHT_LABELS: Record<string, string> = {
  area: "Área", skills: "Competencias", seniority: "Nivel", education: "Formación", location: "Ubicación", preference: "Modalidad",
};

function DataSettings({ onError }: { onError: (error: unknown) => void }) {
  const [info, setInfo] = useState<Doctor | null>(null);
  const [backup, setBackup] = useState("");
  const [working, setWorking] = useState(false);
  const [coverage, setCoverage] = useState<Awaited<ReturnType<typeof fetchCaptureCoverage>> | null>(null);
  const [loadingCoverage, setLoadingCoverage] = useState(false);
  async function loadCoverage() {
    setLoadingCoverage(true);
    try { setCoverage(await fetchCaptureCoverage()); } catch (error) { onError(error); }
    finally { setLoadingCoverage(false); }
  }
  useEffect(() => { api.doctor().then(setInfo).catch(() => undefined); }, []);
  const createBackup = async () => {
    setWorking(true);
    setBackup("");
    try {
      const result = await api.backupDatabase();
      setBackup(`Respaldo creado (${result.size_mb} MB).`);
      setInfo(await api.doctor().catch(() => null));
    } catch (error) {
      onError(error);
    } finally {
      setWorking(false);
    }
  };

  return <><section className="set-section">
    <h2>Respaldo de la base de datos</h2>
    <p className="m-sub">Guarda una copia en <code>backups/</code> en este equipo. Radar conserva las últimas tres. No incluye los archivos de Mi CV ni las claves.</p>
    {info && <p className="m-sub">Base de datos: {info.database.size_mb} MB · {info.jobs.active.toLocaleString("es-PE")} ofertas activas.</p>}
    {info?.database.backups?.at(-1) && <p className="m-sub">Último respaldo: <code>{info.database.backups.at(-1)}</code></p>}
    <div className="set-actions">
      <button type="button" className="m-primary" disabled={working} onClick={() => void createBackup()}>{working ? "Creando respaldo…" : "Crear respaldo"}</button>
      {backup && <span className="m-sub" role="status">{backup}</span>}
    </div>
  </section><section className="set-section">
    <h2>Cobertura de captura</h2>
    <p className="m-sub">Últimos 30 días, por portal, ámbito solicitado y consulta. Los resultados recuperados pueden repetirse; una búsqueda omitida no significa que no haya ofertas.</p>
    <button type="button" disabled={loadingCoverage} onClick={() => void loadCoverage()}>{loadingCoverage ? "Cargando…" : "Consultar cobertura"}</button>
    {coverage && (coverage.length ? <div className="set-coverage-scroll"><table className="set-coverage"><thead><tr><th>Portal</th><th>Ámbito</th><th>Consulta</th><th>Completadas</th><th>Fallidas</th><th>Omitidas</th><th>Recuperadas</th><th>Nuevas</th><th>Actualizadas</th><th>Afines a mercados pedidos</th><th>Descartes por fecha</th><th>Detalles reutilizados</th><th>Páginas</th><th>Al límite</th><th>Último cierre</th></tr></thead>
      <tbody>{coverage.map(row => <tr key={JSON.stringify([row.source, row.location, row.query])}><td>{row.source}</td><td>{row.location || "Perú"}</td><td>{row.query}</td><td>{row.succeeded}</td><td>{row.failed}</td><td>{row.skipped}</td><td>{row.found}</td><td>{row.created}</td><td>{row.updated}</td><td>{row.relevant ?? "—"}</td><td>{row.discarded}</td><td>{row.reused}</td><td>{row.pages ?? "—"}</td><td>{row.saturated}</td><td>{STOP_LABELS[row.last_stop] || row.last_stop}</td></tr>)}</tbody></table></div> : <p className="m-sub">No hay búsquedas con ámbito registrado en este periodo.</p>)}
    <p className="m-sub">Para ver la cobertura de cargos, departamentos y salarios de las ofertas guardadas, usa Análisis.</p>
  </section><CaptureAudit onError={onError} /></>;
}

function ExcludedCompaniesSection({ onError }: { onError: (error: unknown) => void }) {
  const [items, setItems] = useState<components["schemas"]["ExcludedCompany"][] | null>(null);
  const [name, setName] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let active = true;
    requestJson<components["schemas"]["ExcludedCompany"][]>("/api/me/excluded-companies")
      .then((rows) => { if (active) setItems(rows); })
      .catch(onError);
    return () => { active = false; };
  }, [onError]);

  async function add(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!name.trim() || busy) return;
    setBusy(true);
    try {
      const saved = await requestJson<components["schemas"]["ExcludedCompany"]>("/api/me/excluded-companies", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: name.trim(), reason: reason.trim() || undefined }),
      });
      setItems((prev) => [saved, ...(prev ?? []).filter((item) => item.key !== saved.key)]);
      setName("");
      setReason("");
      window.dispatchEvent(new CustomEvent("radar:jobs-changed"));
    } catch (error) { onError(error); } finally { setBusy(false); }
  }

  async function remove(key: string) {
    setBusy(true);
    try {
      await requestJson(`/api/me/excluded-companies/${encodeURIComponent(key)}`, { method: "DELETE" });
      setItems((prev) => (prev ?? []).filter((item) => item.key !== key));
      window.dispatchEvent(new CustomEvent("radar:jobs-changed"));
    } catch (error) { onError(error); } finally { setBusy(false); }
  }

  return <section className="set-section">
    <div className="set-section-head">
      <h2>Empresas vetadas</h2>
      <details className="set-info"><summary aria-label="Cómo funcionan las empresas vetadas">ⓘ</summary><p>Oculta futuras ofertas de estas empresas en tu Mapa, Favoritos y Hoy (por nombre normalizado y RUC). No borra ofertas ni cambia las cifras de Análisis.</p></details>
    </div>
    <form className="set-veto-form" onSubmit={(e) => void add(e)}>
      <input value={name} maxLength={200} placeholder="Nombre de empresa" aria-label="Empresa a vetar" onChange={(e) => setName(e.target.value)} />
      <input value={reason} maxLength={240} placeholder="Motivo (opcional)" aria-label="Motivo del veto" onChange={(e) => setReason(e.target.value)} />
      <button type="submit" className="set-secondary" disabled={busy || !name.trim()}>Vetar</button>
    </form>
    {items && (items.length > 0 ? <ul className="set-veto-list">
      {items.map((item) => <li key={item.key}>
        <div><strong>{item.name}</strong>{(item.ruc || item.reason) && <small>{[item.ruc && `RUC ${item.ruc}`, item.reason].filter(Boolean).join(" · ")}</small>}</div>
        <button type="button" className="set-veto-remove" disabled={busy} onClick={() => void remove(item.key)}>Quitar</button>
      </li>)}
    </ul> : <p className="m-sub">No tienes empresas vetadas.</p>)}
  </section>;
}

export default function SettingsView({ onError, onClose, initialTab }: { onError: (error: unknown) => void; onClose?: () => void; initialTab?: SettingsTab }) {
  const [tab, setTab] = useState<SettingsTab>(initialTab ?? "perfil");
  const [career, setCareer] = useState<Career | null>(null);
  const [loadError, setLoadError] = useState(false);
  const [weights, setWeights] = useState<Record<string, number>>({});
  const [showCustom, setShowCustom] = useState(false);
  const [note, setNote] = useState("");
  const updateCareer = (next: Career) => { setCareer(next); setWeights(next.weights); };
  const isModal = Boolean(onClose);

  useEffect(() => {
    if (isModal) return;
    const navigate = () => {
      const hash = window.location.hash.slice(1);
      setTab(hash === "mercados" ? "busqueda" : hash === "agente" ? "ia" : hash === "conectar" ? "mcp" :
        hash === "apariencia" ? "datos" : Object.hasOwn(TABS, hash) ? hash as SettingsTab : "perfil");
    };
    navigate();
    window.addEventListener("hashchange", navigate);
    return () => window.removeEventListener("hashchange", navigate);
  }, [isModal]);
  useEffect(() => {
    let active = true;
    api.career().then((next) => { if (active) updateCareer(next); }).catch((error) => {
      if (active) { setLoadError(true); onError(error); }
    });
    return () => { active = false; };
  }, [onError]);

  const selectTab = (id: SettingsTab) => (event: MouseEvent<HTMLAnchorElement>) => {
    if (!isModal) return;
    event.preventDefault();
    setTab(id);
  };

  return <div className={`m-stack settings-stack${isModal ? " is-modal" : ""}`}>
    <header className="m-head">
      <h1>Ajustes</h1>
      {onClose && <button type="button" className="set-modal-close" aria-label="Cerrar ajustes" onClick={onClose}>×</button>}
    </header>
    <div className="set-shell">
      <nav className="set-rail" aria-label="Secciones de ajustes">
        {(Object.entries(TABS) as [SettingsTab, string][]).map(([id, label]) => (
          <a key={id} href={`#${id}`} aria-current={tab === id ? "page" : undefined} onClick={selectTab(id)}>{label}</a>
        ))}
        <a className="set-rail-guide" href="/radar?guia">Guía rápida →</a>
      </nav>
      <div className="set-content">
        {(tab === "perfil" || tab === "busqueda" || tab === "actualizaciones") && !career && <p className="m-sub" role={loadError ? "alert" : "status"}>{loadError ? "No se pudo cargar la carrera." : "Cargando…"}</p>}
        {tab === "perfil" && career && <MyCvProfile career={career} />}

        {tab === "busqueda" && career && <>
          <ProfileTab key={`prefs-${career.active}`} career={career} section="preferences" onError={onError} />
          <MarketProfileEditor key={career.active} reference={career.active} />
          <ExcludedCompaniesSection onError={onError} />
          <section className="set-section">
            <div className="set-section-head">
              <h2>Carrera de referencia</h2>
              <details className="set-info"><summary aria-label="Qué es la carrera de referencia">ⓘ</summary><p>Se usa para calcular tu encaje. Para explorar otro mercado, usa los filtros del Mapa o Análisis.</p></details>
            </div>
            <div className="set-actions">
              <select className="set-market-select" value={career.active} onChange={async (e) => {
                try { updateCareer(await api.setCareer(e.target.value)); setNote("Carrera cambiada."); } catch (error) { onError(error); }
              }} aria-label="Carrera de referencia">
                {career.tracks.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
              </select>
              <button type="button" className="set-link-inline" onClick={() => setShowCustom(!showCustom)}>{showCustom ? "Cancelar" : "Mi carrera no está en la lista"}</button>
            </div>
            {showCustom && <CustomCareerForm onError={onError} onCreated={(next) => { updateCareer(next); setShowCustom(false); setNote("Carrera creada."); }} />}
          </section>
          <p className="m-sub"><a className="m-link" href="#actualizaciones" onClick={selectTab("actualizaciones")}>Actualizar ofertas o cambiar la frecuencia →</a></p>
          <details className="set-section set-advanced">
            <summary>Pesos del encaje · Avanzado</summary>
            {Object.entries(WEIGHT_LABELS).map(([key, label]) => <label className="m-slider" key={key}>
              <span>{label} <b>{Math.round((weights[key] ?? 0) * 100)}%</b></span>
              <input type="range" min={0} max={100} value={Math.round((weights[key] ?? 0) * 100)} onChange={(e) => setWeights({ ...weights, [key]: Number(e.target.value) / 100 })} />
            </label>)}
            <button className="m-primary" type="button" onClick={async () => {
              try { updateCareer(await api.setWeights(weights)); setNote("Pesos aplicados."); } catch (error) { onError(error); }
            }}>Aplicar y recalcular</button>
          </details>
          {note && <p className="m-sub" role="status">{note}</p>}
        </>}

        {tab === "actualizaciones" && <>
          <AppUpdates />
          <RefreshSchedule />
          {career && <section className="set-section">
            <h2>Actualización manual</h2>
            <SettingsRefresh key={career.active} markets={career.tracks} initialMarket={career.active} />
          </section>}
        </>}
        {tab === "ia" && <><AgentSettingsPanel onError={onError} /><a className="m-link" href="#mcp" onClick={selectTab("mcp")}>Conectar un cliente MCP →</a></>}
        {tab === "mcp" && <McpConnect onError={onError} />}
        {tab === "datos" && <DataSettings onError={onError} />}
      </div>
    </div>
  </div>;
}
