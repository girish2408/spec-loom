"use client";

import { useEffect, useState } from "react";

const WAVES = [
  { w: "W0", title: "Clarify", text: "Asks what it cannot infer. Logs every assumption.", lanes: 1 },
  { w: "W1", title: "Discovery", text: "PRD, UX, architecture, threat model, infra plan — in parallel.", lanes: 5 },
  { w: "GATE", title: "Approve spec", text: "Consistency check, then your sign-off.", lanes: 1 },
  { w: "W2", title: "Contracts", text: "API, data schema, design tokens, IaC. Frozen at v1.0.", lanes: 4 },
  { w: "W3", title: "Parallel build", text: "Backend, web, mobile, infra build at the same time.", lanes: 4 },
  { w: "W4", title: "Verify", text: "E2E, full test suite, security and policy scans.", lanes: 3 },
  { w: "W5–6", title: "Deploy & converge", text: "Local deploy, smoke test, traceability, v1.0.0 tag.", lanes: 2 },
];

export default function WorkflowTour() {
  const [active, setActive] = useState(0);
  const [playing, setPlaying] = useState(true);

  useEffect(() => {
    if (!playing) return;
    const t = setInterval(() => setActive((a) => (a + 1) % (WAVES.length + 1)), 1800);
    return () => clearInterval(t);
  }, [playing]);

  return (
    <div className="card">
      <div className="row" style={{ marginBottom: "0.75rem" }}>
        <h2 style={{ margin: 0 }}>How a run flows</h2>
        <span className="muted small">Example: “Clinic booking app with WhatsApp reminders”</span>
        <span className="spacer" />
        <button className="btn" onClick={() => setPlaying((p) => !p)} aria-pressed={!playing}>
          {playing ? "❚❚ Pause tour" : "▶ Play tour"}
        </button>
      </div>
      <div className="flow" role="list">
        {WAVES.map((wave, i) => (
          <div
            role="listitem"
            key={wave.w}
            className={`flow-step ${i === active ? "active" : ""} ${i < active ? "done" : ""}`}
            onMouseEnter={() => {
              setPlaying(false);
              setActive(i);
            }}
          >
            <div className="w">{wave.w}</div>
            <h4>{wave.title}</h4>
            <p>{wave.text}</p>
            <div className="lanes" aria-hidden>
              {Array.from({ length: wave.lanes }).map((_, j) => (
                <div className="lane-bar" key={j}>
                  <i style={{ transitionDelay: `${j * 120}ms` }} />
                </div>
              ))}
            </div>
          </div>
        ))}
      </div>
      <p className="muted small" style={{ marginTop: "0.75rem", marginBottom: 0 }}>
        Each bar is a lane working in parallel. A wave starts only when the one before it passes its gate. With 8
        parallel workers, 48 build tasks finish in about 6 rounds instead of 48.
      </p>
    </div>
  );
}
