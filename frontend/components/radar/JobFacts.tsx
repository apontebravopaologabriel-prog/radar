import { formatSalary, sourceName } from "../../lib/radar-format";
import { formatPublicationDate } from "../../lib/tracking-dates";
import type { Job } from "../../types";

type OfferFacts = Pick<Job, "district" | "location" | "work_mode" | "salary_min" | "salary_max" | "salary_currency" | "published_at" | "seniority" | "url" | "worksite_evidence">;

export default function JobFacts({ job }: { job: OfferFacts }) {
  const mode = job.work_mode === "hybrid" ? "Híbrido" : job.work_mode === "remote" ? "Remoto" : job.work_mode === "onsite" ? "Presencial" : "No indicada";
  const seniority = job.seniority === "intern" ? "Practicante" : job.seniority === "junior" ? "Junior" : job.seniority === "mid" ? "Intermedio" : job.seniority === "senior" ? "Senior" : job.seniority ? job.seniority : "No indicado";

  return <><div className="popover-grid">
    <div><span>Ubicación</span><strong>{job.district || job.location || "Pendiente"}</strong></div>
    <div><span>Modalidad</span><strong>{mode}</strong></div>
    <div><span>Salario</span><strong>{formatSalary(job)}</strong></div>
    <div><span>Publicado</span><strong>{formatPublicationDate(job.published_at)}</strong></div>
    <div><span>Nivel</span><strong>{seniority}</strong></div>
    <div><span>Portal</span><strong>{job.url ? sourceName(job.url) : "No indicado"}</strong></div>
  </div>
  {job.worksite_evidence && <p className="popover-company"><strong>Sede adicional / traslado:</strong> {job.worksite_evidence}</p>}
  </>;
}
