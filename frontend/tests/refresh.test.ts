import { describe, expect, it } from "vitest";
import { refreshMessage, type RefreshState } from "../lib/refresh-api";

const state: RefreshState = { running: true, created: 1, done: 2, total: 8, errors: [], current: null, started_at: 1, finished_at: null };

describe("refresh messages", () => {
  it("shows live progress without inventing a percentage while preparing", () => {
    expect(refreshMessage(state)).toBe("Actualizando 25 % · 1 oferta nueva");
    expect(refreshMessage({ ...state, total: 0 })).not.toContain("%");
  });
  it("does not present partial or failed results as success", () => {
    const done = { ...state, running: false, finished_at: 2, created: 0 };
    expect(refreshMessage({ ...done, status: "failed" })).toContain("No se pudo");
    expect(refreshMessage({ ...done, status: "partial" })).toContain("parcial");
    expect(refreshMessage({ ...done, status: "success" })).toContain("completada · 0 ofertas nuevas");
  });
});
