import { formatSalary, sourceName } from "../../lib/radar-format";
import { formatPublicationDate } from "../../lib/tracking-dates";
import type { Job } from "../../types";

type OfferFacts = Pick<Job, "district" | "location" | "work_mode" | "salary_min" | "salary_max" | "salary_currency" | "salary_period" | "published_at" | "seniority" | "url" | "worksite_evidence" | "company_registry" | "labor_evidence"> & Partial<Pick<Job, "company" | "client_company" | "client_source" | "is_intermediary" | "company_evidence">>;

export default function JobFacts({ job, includeEvidence = true }: { job: OfferFacts; includeEvidence?: boolean }) {
  const mode = job.work_mode === "hybrid" ? "Híbrido" : job.work_mode === "remote" ? "Remoto" : job.work_mode === "onsite" ? "Presencial" : "No indicada";
  const seniority = job.seniority === "intern" ? "Practicante" : job.seniority === "junior" ? "Junior" : job.seniority === "mid" ? "Intermedio" : job.seniority === "senior" ? "Senior" : job.seniority ? job.seniority : "No indicado";
  return <><div className="popover-grid">
    <div><span>Ubicación</span><strong>{job.district || job.location || "Pendiente"}</strong></div>
    <div><span>Modalidad</span><strong>{mode}</strong></div>
    <div><span>Salario</span><strong>{formatSalary(job)}</strong></div>
    <div><span>Publicado</span><strong>{formatPublicationDate(job.published_at)}</strong></div>
    <div><span>Nivel</span><strong>{seniority}</strong></div>
    <div><span>Portal</span><strong>{job.url ? sourceName(job.url) : "No indicado"}</strong></div>
  </div>{includeEvidence && <JobEvidence job={job} />}</>;
}

export function JobEvidence({ job }: { job: OfferFacts }) {
  const company = job.company_registry;
  return <>
    {(job.client_company || job.is_intermediary) && <div className="popover-kv-row">
      <span>{job.client_company ? (job.client_source === "description_intro" ? "Empresa en el aviso" : "Cliente detectado") : "Intermediaria"}</span>
      <div>
        {job.client_company
          ? `${job.client_company}${job.client_source === "client_mention" && job.company ? ` · publica ${job.company}` : ""}`
          : `${job.company || "Consultora"} · el aviso no nombra al cliente final`}
        {job.company_evidence ? ` — «${job.company_evidence}»` : ""}
      </div>
    </div>}
    {job.worksite_evidence && <div className="popover-kv-row"><span>Lugares de trabajo</span><div>{job.worksite_evidence}</div></div>}
    {company?.ruc && <div className="popover-kv-row">
      <span>RUC · {company.match === "legal_suffix" ? "Coincidencia probable" : company.match === "confirmed" ? "Alias verificado" : "Nombre exacto"}</span>
      <div>
        {company.ruc} · {company.legal_name}
        {company.remype ? " · MYPE (MTPE)" : company.large ? " · Empresa grande (SMV)" : ""}
        {" · "}<a href="https://apps.trabajo.gob.pe/consultas-remype/app/" target="_blank" rel="noreferrer">REMYPE ↗</a>
      </div>
    </div>}
    {company?.fiscal_address && <div className="popover-kv-row">
      <span>Domicilio fiscal (no es la sede)</span>
      <div><a href={`https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(`${company.legal_name} ${company.fiscal_address}, Perú`)}`} target="_blank" rel="noreferrer">{company.fiscal_address} ↗</a></div>
    </div>}
    {company?.match === "review" && <details className="popover-kv-row">
      <summary>RUC por verificar · {company.candidates?.length ?? 0} candidatos</summary>
      <ul>{company.candidates?.map((candidate) => <li key={candidate.ruc}>{candidate.legal_name} · {candidate.ruc}</li>)}</ul>
      <small>No se usa ningún candidato como dirección o régimen de esta oferta.</small>
    </details>}
    {job.labor_evidence && <div className="popover-kv-row"><span>Según el aviso</span><div>{job.labor_evidence}</div></div>}
  </>;
}
