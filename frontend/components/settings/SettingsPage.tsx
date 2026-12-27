"use client";

import { useCallback, useState } from "react";
import "./terminal.css";
import AuthGate from "../AuthGate";
import SettingsView from "./SettingsView";

export default function SettingsPage() {
  const [error, setError] = useState("");
  const onError = useCallback((e: unknown) => setError(e instanceof Error ? e.message : "Error desconocido"), []);
  return (
    <AuthGate>
    <div className="m-app">
      <main className="m-main">
        <a className="set-back" href="/radar">← Volver al mapa</a>
        <SettingsView onError={onError} />
      </main>
      {error && <p className="m-toast" role="alert" onClick={() => setError("")}>{error}</p>}
    </div>
    </AuthGate>
  );
}
