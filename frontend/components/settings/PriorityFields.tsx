import type { ReactNode } from "react";
import type { Priorities } from "../../lib/markets-api";

export default function PriorityFields({ value, onChange, extra, extraCount = 0 }: {
  value: Priorities; onChange: (next: Priorities) => void; extra?: ReactNode; extraCount?: number;
}) {
  const patch = (change: Priorities) => onChange({ ...value, ...change });
  const activeCount = Number(!!value.avoid_temporary) + Number(!!value.avoid_license)
    + Number((value.mype_percent ?? 100) < 100) + Number((value.fees_percent ?? 100) < 100) + extraCount;
  return <div className="priority-fields">
    <div className="priority-grid">
      <label>Sueldo mínimo (S/ mes)<input type="number" min={0} max={1000000} step="any" placeholder="Sin mínimo" value={value.min_salary ?? ""} onChange={e => patch({ min_salary: e.target.value ? e.target.valueAsNumber : undefined })} /></label>
      <label title="Distancia aproximada entre centros de distrito desde tu distrito en Mi CV. No aplica a trabajo remoto.">Distancia máxima (km)<input type="number" min={0.1} max={500} step="any" placeholder="Sin límite" value={value.max_km ?? ""} onChange={e => patch({ max_km: e.target.value ? e.target.valueAsNumber : undefined })} /></label>
      <label>Régimen<select value={value.regime ?? "any"} onChange={e => patch({ regime: e.target.value as Priorities["regime"] })}>
        <option value="any">Cualquiera</option><option value="general">General explícito</option><option value="avoid_mype">Evitar MYPE</option>
      </select></label>
      <label>Jornada<select value={value.schedule ?? "any"} onChange={e => patch({ schedule: e.target.value as Priorities["schedule"] })}>
        <option value="any">Cualquiera</option><option value="weekdays">Lunes a viernes</option><option value="daytime">Lunes a sábado sin turnos rotativos</option>
      </select></label>
      {value.schedule === "daytime" && <>
        <label>Salida máx. lun–vie<input type="time" value={value.weekday_end ?? ""} onChange={e => patch({ weekday_end: e.target.value || undefined })} /></label>
        <label>Salida máx. sábado<input type="time" value={value.saturday_end ?? ""} onChange={e => patch({ saturday_end: e.target.value || undefined })} /></label>
      </>}
    </div>
    <details className="set-inline-details">
      <summary>Exclusiones y reglas adicionales{activeCount > 0 ? ` · ${activeCount} ${activeCount === 1 ? "activa" : "activas"}` : ""}</summary>
      <div className="priority-fields">
        <div className="priority-checks">
          <label className="priority-check"><input type="checkbox" checked={!!value.avoid_temporary} onChange={e => patch({ avoid_temporary: e.target.checked })} /><span>Evitar contratos temporales</span></label>
          <label className="priority-check"><input type="checkbox" checked={!!value.avoid_license} onChange={e => patch({ avoid_license: e.target.checked })} /><span>Evitar puestos que exigen licencia de conducir</span></label>
        </div>
        <div>
          <p className="m-sub">Valoración personal del sueldo: porcentaje del mínimo anunciado que deseas comparar con tu piso (estimación propia, no sueldo neto).</p>
          <div className="priority-grid priority-grid-two">{([['mype_percent', 'MYPE (%)'], ['fees_percent', 'Honorarios (%)']] as const).map(([key, label]) =>
            <label key={key}>{label}<input type="number" min={0} max={100} placeholder="100" value={value[key] ?? ""} onChange={e => patch({ [key]: e.target.value ? e.target.valueAsNumber : undefined })} /></label>)}
          </div>
        </div>
        {extra}
      </div>
    </details>
  </div>;
}
