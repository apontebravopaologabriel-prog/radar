"use client";

import { useEffect, useState } from "react";
import { api, type AgentSettings } from "../../lib/desktop-api";

export default function AgentSettingsPanel({ onError }: { onError: (error: unknown) => void }) {
  const [settings, setSettings] = useState<AgentSettings | null>(null);
  const [apiKey, setApiKey] = useState("");
  const [saved, setSaved] = useState<AgentSettings | null>(null);
  const [working, setWorking] = useState(false);
  const [loadError, setLoadError] = useState(false);
  const [note, setNote] = useState("");

  useEffect(() => {
    let active = true;
    api.agentSettings().then((value) => {
      if (active) { setSettings(value); setSaved(value); }
    }).catch((error) => {
      if (active) { setLoadError(true); onError(error); }
    });
    return () => { active = false; };
  }, [onError]);

  const update = (patch: Partial<AgentSettings>) => {
    setSettings((value) => value && { ...value, ...patch });
    setNote("");
  };
  const save = async () => {
    if (!settings || working) return;
    const { provider, model, base_url, reasoning_effort, monthly_token_cap, context_window, autocompact_pct, enabled, read_only } = settings;
    setWorking(true);
    setNote("");
    try {
      const next = await api.saveAgentSettings(enabled ? { provider, model: model.trim() || undefined,
        base_url: provider === "custom" ? base_url.trim() || undefined : undefined,
        reasoning_effort, api_key: apiKey.trim() || undefined, monthly_token_cap, context_window, autocompact_pct, enabled, read_only }
        : { provider: saved?.provider ?? provider, enabled: false });
      setSettings(next); setSaved(next); setApiKey(""); setNote("Cambios guardados.");
    } catch (error) {
      onError(error);
    } finally {
      setWorking(false);
    }
  };

  const config = settings?.providers[settings.provider];
  const hasKey = saved?.provider === settings?.provider && saved?.has_key;
  const needsKey = settings?.provider === saved?.provider ? saved?.needs_key : settings?.provider !== "ollama";

  return <section className="set-section" aria-labelledby="agent-settings-title">
    <h2 id="agent-settings-title">Agente interno</h2>
    <p className="m-sub">Chat opcional que conoce la oferta y los filtros abiertos en Radar. Si lo activas, el proveedor procesa tus consultas.</p>
    {!settings ? <p className="m-sub" role={loadError ? "alert" : "status"}>{loadError ? "No se pudieron cargar los ajustes del agente." : "Cargando agente…"}</p> :
      <form onSubmit={(event) => { event.preventDefault(); void save(); }}>
        <fieldset className="set-fields" disabled={working} aria-label="Configuración del agente interno">
          <label className="m-check"><input type="checkbox" checked={settings.enabled} onChange={(e) => update({ enabled: e.target.checked })} />Activar agente interno</label>
          {settings.enabled && <>
            <div className="settings-agent-fields">
              <label>Proveedor<select value={settings.provider} onChange={(e) => {
                const provider = e.target.value;
                const preset = settings.providers[provider];
                setApiKey("");
                update({ provider, model: provider === saved?.provider ? saved.model : preset.model,
                  base_url: provider === saved?.provider ? saved.base_url : preset.base_url,
                  reasoning_effort: provider === saved?.provider ? saved.reasoning_effort : "auto" });
              }}>
                {Object.keys(settings.providers).map((provider) => <option key={provider} value={provider}>{provider}</option>)}
              </select></label>
              <label>Modelo
                {config?.models?.length ? <select value={settings.model} onChange={(e) => update({ model: e.target.value })}>
                  {config.models.map((model) => <option key={model} value={model}>{config.model_names?.[model] ?? model}</option>)}
                  {!config.models.includes(settings.model) && settings.model && <option value={settings.model}>{settings.model} (actual)</option>}
                </select> : <input value={settings.model} onChange={(e) => update({ model: e.target.value })} />}
              </label>
              {settings.provider === "custom" && <label>URL del proveedor<input type="url" value={settings.base_url} onChange={(e) => update({ base_url: e.target.value })} placeholder="https://…" /></label>}
              {needsKey && <label>Clave API {hasKey && <span>· guardada</span>}
                <input type="password" autoComplete="off" value={apiKey} onChange={(e) => { setApiKey(e.target.value); setNote(""); }} placeholder={hasKey ? "Dejar vacía para conservar" : "Pega tu clave"} />
              </label>}
            </div>
            {needsKey && <p className="m-sub">La clave se guarda en este equipo y no se muestra de nuevo.</p>}
            <details className="set-advanced">
              <summary>Opciones avanzadas</summary>
              <label className="m-check"><input type="checkbox" checked={settings.read_only} onChange={(e) => update({ read_only: e.target.checked })} />Solo lectura</label>
              <div className="settings-agent-fields">
                {Boolean(config?.reasoning_efforts?.length) && <label>Razonamiento<select value={settings.reasoning_effort} onChange={(e) => update({ reasoning_effort: e.target.value as AgentSettings["reasoning_effort"] })}>
                  <option value="auto">Automático (recomendado)</option><option value="none">Desactivado</option><option value="low">Bajo</option><option value="high">Alto</option><option value="max">Máximo</option>
                </select></label>}
                <label>Límite mensual de tokens<input type="number" min={1000} value={settings.monthly_token_cap} onChange={(e) => update({ monthly_token_cap: e.target.valueAsNumber })} required /></label>
                <label>Ventana de contexto (tokens)<input type="number" min={2000} value={settings.context_window} onChange={(e) => update({ context_window: e.target.valueAsNumber })} required /></label>
                <label>Compactar al alcanzar (%)<input type="number" min={0} max={90} value={settings.autocompact_pct} onChange={(e) => update({ autocompact_pct: e.target.valueAsNumber })} required /></label>
              </div>
              <p className="m-sub">Usados este mes: {settings.tokens_used_this_month.toLocaleString("es-PE")} tokens. Compactación: 0 la desactiva.</p>
            </details>
          </>}
          <div className="set-actions"><button type="submit" className="m-primary" disabled={settings === saved && !apiKey.trim()}>{working ? "Guardando…" : "Guardar cambios"}</button>
            {note && <span className="m-sub" role="status">{note}</span>}
          </div>
        </fieldset>
      </form>}
  </section>;
}
