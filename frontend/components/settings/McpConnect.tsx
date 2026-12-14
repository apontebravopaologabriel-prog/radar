"use client";

import { useEffect, useState } from "react";
import { api, type McpClient } from "../../lib/desktop-api";

export default function McpConnect({ onError }: { onError: (error: unknown) => void }) {
  const [clients, setClients] = useState<McpClient[]>([]);
  const [selected, setSelected] = useState("");
  const [confirming, setConfirming] = useState(false);
  const [working, setWorking] = useState(false);
  const [loadError, setLoadError] = useState(false);
  const [message, setMessage] = useState("");

  useEffect(() => {
    let active = true;
    api.mcpConfig().then(({ clients }) => {
      if (active) setClients(clients);
    }).catch((error) => {
      if (active) { setLoadError(true); onError(error); }
    });
    return () => { active = false; };
  }, [onError]);

  const client = clients.find((item) => item.id === selected);
  const snippet = client?.snippet || client?.command;
  const copy = async () => {
    if (!snippet) return;
    try { await navigator.clipboard.writeText(snippet); setMessage("Copiado. Pégalo en tu cliente y reinícialo."); }
    catch { setMessage("No se pudo copiar. Abre «Ver configuración» para copiarla a mano."); }
  };
  const install = async () => {
    if (!client || working) return;
    setWorking(true);
    setMessage("");
    try {
      const result = await api.mcpInstall(client.id);
      setConfirming(false);
      setMessage(`Configuración guardada. ${result.restart}${result.backup ? ` Respaldo: ${result.backup}` : ""}`);
    } catch (error) {
      onError(error);
    } finally {
      setWorking(false);
    }
  };

  return <section className="set-section" aria-labelledby="mcp-settings-title">
    <h2 id="mcp-settings-title">Integración externa (MCP)</h2>
    <p className="m-sub">Conecta otro cliente a tus datos de Radar. No necesita el agente interno ni una clave en Radar. El acceso es de solo lectura por defecto; el cliente decide qué datos envía a su proveedor.</p>
    {loadError ? <p className="m-sub" role="alert">No se pudo cargar la configuración de MCP.</p> :
      <label>Cliente de IA<select value={selected} disabled={working || !clients.length} onChange={(event) => {
        setSelected(event.target.value); setConfirming(false); setMessage("");
      }}>
        <option value="">{clients.length ? "Selecciona un cliente" : "Cargando clientes…"}</option>
        {clients.map((item) => <option key={item.id} value={item.id}>{item.label}</option>)}
      </select></label>}
    {client && snippet && <>
      <div className="set-actions">
        <button type="button" className="m-primary" onClick={() => void copy()}>{client.snippet ? "Copiar configuración" : "Copiar comando"}</button>
        {client.can_install && !confirming && <button type="button" className="set-secondary" onClick={() => setConfirming(true)}>Instalar en {client.label}</button>}
      </div>
      {confirming && <div className="set-confirm">
        <p className="m-sub">Radar añadirá o actualizará su entrada en <code>{client.config_file}</code>. No cambia los otros servidores y guarda una copia del archivo anterior si existe.</p>
        <div className="set-actions">
          <button type="button" className="m-primary" disabled={working} onClick={() => void install()}>{working ? "Instalando…" : "Confirmar instalación"}</button>
          <button type="button" className="set-secondary" disabled={working} onClick={() => setConfirming(false)}>Cancelar</button>
        </div>
      </div>}
      <details key={client.id} className="set-advanced"><summary>Ver configuración</summary><pre className="m-code">{snippet}</pre></details>
    </>}
    {message && <p className="m-sub" role="status">{message}</p>}
  </section>;
}
