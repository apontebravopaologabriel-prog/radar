"use client";

import { useEffect, useState } from "react";
import type { components } from "../../lib/api-schema";
import { requestJson } from "../../lib/http";

type Schedule = components["schemas"]["RefreshSchedule"];
const path = "/api/refresh/schedule";
const localDate = (value: string) => new Date(value).toLocaleString("es-PE", { dateStyle: "medium", timeStyle: "short" });

export default function RefreshSchedule() {
  const [schedule, setSchedule] = useState<Schedule | null>(null);
  const [days, setDays] = useState(0);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    requestJson<Schedule>(path).then(result => {
      setSchedule(result);
      setDays(result.days);
    }).catch(() => setError("No se pudo consultar la frecuencia. Reinicia Radar y vuelve a intentarlo."));
  }, []);

  async function save() {
    setSaving(true);
    setError("");
    try {
      const result = await requestJson<Schedule>(path, { method: "PUT", body: JSON.stringify({ days }) });
      setSchedule(result);
      setSaved(result.days === days);
      if (result.days !== days) setError("El planificador no aplicó la frecuencia solicitada.");
    } catch (e) {
      setError(e instanceof Error ? e.message : "No se pudo guardar la frecuencia.");
    } finally { setSaving(false); }
  }

  return <section className="set-section">
    <h2>Actualización automática</h2>
    {schedule ? <>
      <p className="m-sub">{schedule.backend === "internal" ? "Funciona mientras Radar está en ejecución." : "El temporizador de Linux (systemd) comprueba si toca actualizar, incluso con la ventana cerrada."} Por defecto usa tu carrera de referencia, no los filtros del mapa.</p>
      <label>Frecuencia<select value={days} disabled={saving} onChange={event => {
        setDays(Number(event.target.value)); setSaved(false); setError("");
      }}>
        <option value={0}>Desactivada · solo manual</option>
        <option value={1}>Cada día</option>
        {Array.from({ length: 29 }, (_, i) => <option key={i} value={i + 2}>Cada {i + 2} días</option>)}
      </select></label>
      <div className="set-actions">
        <button type="button" className="m-primary" disabled={saving || days === schedule.days} onClick={() => void save()}>{saving ? "Guardando…" : "Guardar frecuencia"}</button>
        {saved && <span role="status" className="m-sub">Frecuencia guardada.</span>}
      </div>
      {schedule.last_run && <p className="m-sub">Última ejecución: {localDate(schedule.last_run)}</p>}
      <p className="m-sub">{!schedule.days ? "Actualización automática desactivada." : schedule.state !== "active" ? "El planificador no está activo." : schedule.next_run && `Próxima actualización estimada: ${localDate(schedule.next_run)}`}</p>
    </> : !error && <p className="m-sub">Consultando frecuencia…</p>}
    {error && <p role="alert">{error}</p>}
  </section>;
}
