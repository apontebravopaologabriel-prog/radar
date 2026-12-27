import { STAGES, type ActiveStage } from "../lib/processes-api";

export type StageAction = ActiveStage | "applied" | "archive" | "rejected";

export default function StageSelect({ title, stage, linked, pending, onChange }: {
  title: string;
  stage: ActiveStage | "applied";
  linked: boolean;
  pending: boolean;
  onChange: (action: StageAction) => void;
}) {
  return <select className="tracking-stage" aria-label={`Etapa de ${title}`} value={stage} disabled={pending}
    onChange={(event) => onChange(event.target.value as StageAction)}>
    {linked && <option value="applied">Postulé</option>}
    {Object.entries(STAGES).filter(([key]) => key !== "closed").map(([key, label]) => <option key={key} value={key}>{label}</option>)}
    <optgroup label="Finalizar">
      <option value="rejected">Rechazo recibido</option>
      <option value="archive">Archivar</option>
    </optgroup>
  </select>;
}
