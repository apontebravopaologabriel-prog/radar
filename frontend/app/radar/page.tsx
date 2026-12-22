"use client";

import "../perf.css";
import AuthGate from "../../components/AuthGate";
import AgentDock from "../../components/agent/AgentDock";
import RadarClient from "../../components/RadarClient";
import { useEffect, useState } from "react";
import type { AgentContext } from "../../lib/desktop-api";
import { loadDistrictGeoJson } from "../../lib/districts";

export default function RadarPage() {
  const [agentContext, setAgentContext] = useState<AgentContext>({ screen: "map", mode: "districts" });
  useEffect(() => {
    // Preload public map chunks while AuthGate checks /api/auth/status.
    void import("../../components/MapView");
    void loadDistrictGeoJson();
  }, []);
  return (
    <AuthGate>
      <div className="radar-stage">
        <RadarClient onAgentContextChange={setAgentContext} />
      </div>
      <AgentDock context={agentContext} />
    </AuthGate>
  );
}
