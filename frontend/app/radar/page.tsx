"use client";

import "../perf.css";
import AuthGate from "../../components/AuthGate";
import AgentDock from "../../components/agent/AgentDock";
import QuickTips from "../../components/QuickTips";
import FirstRun from "../../components/settings/FirstRun";
import RadarClient from "../../components/RadarClient";
import { useState } from "react";
import type { AgentContext } from "../../lib/desktop-api";

export default function RadarPage() {
  const [agentContext, setAgentContext] = useState<AgentContext>({ screen: "map", mode: "districts" });
  return (
    <AuthGate>
      <div className="radar-stage">
        <RadarClient onAgentContextChange={setAgentContext} />
      </div>
      <QuickTips />
      <FirstRun />
      <AgentDock context={agentContext} />
    </AuthGate>
  );
}
