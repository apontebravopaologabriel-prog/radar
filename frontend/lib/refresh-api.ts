import type { paths } from "./api-schema";
import { requestJson } from "./http";

type StartRefresh = paths["/api/refresh"]["post"];
type RefreshRequest = StartRefresh["requestBody"]["content"]["application/json"];
export type CaptureMode = NonNullable<RefreshRequest["mode"]>;
type RefreshAccepted = StartRefresh["responses"][202]["content"]["application/json"];
export type RefreshState = paths["/api/refresh/status"]["get"]["responses"][200]["content"]["application/json"];

export function startRefresh(body: RefreshRequest): Promise<RefreshAccepted> {
  return requestJson("/api/refresh", { method: "POST", body: JSON.stringify(body) });
}

export function fetchRefreshStatus(): Promise<RefreshState> {
  return requestJson("/api/refresh/status");
}

export function refreshMessage(state: RefreshState) {
  const count = `${state.created} ${state.created === 1 ? "oferta nueva" : "ofertas nuevas"}`;
  if (state.running) return `Actualizando${state.total ? ` ${Math.round(state.done * 100 / state.total)} %` : "…"} · ${count}`;
  if (state.status === "failed") return "No se pudo completar la actualización. Revisa los portales.";
  return `${state.status === "partial" ? "Actualización parcial" : "Actualización completada"} · ${count}`;
}

export function fetchCaptureCoverage() {
  return requestJson<paths["/api/refresh/coverage"]["get"]["responses"][200]["content"]["application/json"]>("/api/refresh/coverage");
}
