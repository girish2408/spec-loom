"use client";

import { useEffect, useState } from "react";

const WAVES = [
  { w: "T01", title: "Clarify", text: "Asks what it cannot infer. Logs every assumption.", lanes: 1 },
  { w: "T02–T07", title: "Business & design", text: "BRD, stories, UX, architecture, threat model, infra plan.", lanes: 5 },
  { w: "GATE", title: "Approve spec", text: "Consistency check, then your sign-off.", lanes: 1 },
  { w: "T08–T11", title: "Contracts", text: "API, data schema, design tokens, IaC. Frozen at v1.0.", lanes: 4 },
  { w: "T12–T15", title: "Build + review", text: "Backend, web, mobile in parallel, then code review.", lanes: 4 },
  { w: "T16", title: "Quality", text: "E2E, full test suite, security and policy scans.", lanes: 3 },
  { w: "T17–T19", title: "Release", text: "Deploy, smoke/scalability/latency tests, traceability.", lanes: 3 },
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
        19 tasks, run by themselves. Each bar is a lane working in parallel. Every task loops — do → check → fix, up
        to 3 times — until its own checks pass, and every gate can send work back to be fixed. You only step in at
        approvals.
      </p>
    </div>
  );
}
