import type { Priorities } from "../../lib/markets-api";

export default function PriorityFields({ value, onChange }: { value: Priorities; onChange: (next: Priorities) => void }) {
  const patch = (change: Priorities) => onChange({ ...value, ...change });
  return <section className="priority-fields">
    <h3>Qué priorizar al evaluar una oferta</h3>
    <p className="m-sub">Ordena las ofertas sin ocultarlas ni cambiar el encaje de tu CV. Si falta evidencia, verás «Por verificar». Deja los campos vacíos para no limitar.</p>
    <div className="priority-actions">
      <button type="button" onClick={() => onChange({})}>Sin condiciones</button>
    </div>
    <div className="priority-grid">
      <label>Sueldo mínimo mensual (S/)<input type="number" min={0} max={1000000} step="any" value={value.min_salary ?? ""} onChange={e => patch({ min_salary: e.target.value ? e.target.valueAsNumber : undefined })} /></label>
      <label>Distancia máxima aprox. (km)<input type="number" min={0.1} max={500} step="any" value={value.max_km ?? ""} onChange={e => patch({ max_km: e.target.value ? e.target.valueAsNumber : undefined })} /></label>
      <label>Régimen<select value={value.regime ?? "any"} onChange={e => patch({ regime: e.target.value as Priorities["regime"] })}>
        <option value="any">Cualquiera</option><option value="general">General explícito</option><option value="avoid_mype">Evitar MYPE</option>
      </select></label>
      <label>Jornada<select value={value.schedule ?? "any"} onChange={e => patch({ schedule: e.target.value as Priorities["schedule"] })}>
        <option value="any">Cualquiera</option><option value="weekdays">Lunes a viernes</option><option value="daytime">Lunes a sábado sin turnos rotativos</option>
      </select></label>
      {value.schedule === "daytime" && <>
        <label>Salida máxima de lunes a viernes<input type="time" value={value.weekday_end ?? ""} onChange={e => patch({ weekday_end: e.target.value || undefined })} /></label>
        <label>Salida máxima el sábado<input type="time" value={value.saturday_end ?? ""} onChange={e => patch({ saturday_end: e.target.value || undefined })} /></label>
      </>}
    </div>
    <p className="m-sub">Distancia entre centros de distrito, no de puerta a puerta. Usa tu distrito de Mi CV o el primer lugar del perfil. No se aplica al trabajo remoto.</p>
    <label className="priority-check"><input type="checkbox" checked={!!value.avoid_license} onChange={e => patch({ avoid_license: e.target.checked })} />Evitar puestos que exigen licencia de conducir</label>
    <label className="priority-check"><input type="checkbox" checked={!!value.avoid_temporary} onChange={e => patch({ avoid_temporary: e.target.checked })} />Evitar contratos temporales</label>
    <details open={!!((value.mype_percent ?? 100) < 100 || (value.fees_percent ?? 100) < 100)}>
      <summary>Valoración personal del sueldo</summary>
      <p className="m-sub">Porcentaje del mínimo anunciado que deseas comparar con tu piso. Es una estimación tuya, no un cálculo de beneficios, descuentos ni sueldo neto.</p>
      <div className="priority-grid">{([['mype_percent', 'MYPE'], ['fees_percent', 'Honorarios']] as const).map(([key, label]) =>
        <label key={key}>{label} (%)<input type="number" min={0} max={100} placeholder="100" value={value[key] ?? ""} onChange={e => patch({ [key]: e.target.value ? e.target.valueAsNumber : undefined })} /></label>)}
      </div>
    </details>
  </section>;
}
