import Link from "next/link";
import WorkflowTour from "@/components/WorkflowTour";

const DOORS = [
  {
    icon: "💡",
    title: "New idea",
    text: "Describe what you want. SpecLoom writes the spec, freezes the contracts and builds every platform in parallel.",
    out: "New Git repo, specs, code, tests, CI, local deploy",
  },
  {
    icon: "🛠",
    title: "Change request",
    text: "A bug or a feature on a SpecLoom-built product. Only the affected parts are rebuilt.",
    out: "Branch + regression test; bugs auto-merge when all tests pass",
  },
  {
    icon: "🏢",
    title: "Adopt existing app",
    text: "Point to a folder or Git repo — even a vibe-coded MVP. SpecLoom migrates it to your company standard stack.",
    out: "New folder, company stack, compliance score; original untouched",
  },
];

const PILLARS = [
  ["Spec first", "Every product starts as a written, versioned specification. Code is a build artifact of the spec."],
  ["Parallel by default", "Contracts freeze early, so backend, web, mobile and infra are built at the same time."],
  ["Your company's rules", "The Org Profile sets approvals, standards, clouds and budgets. Every rule is an automated gate."],
  ["Any AI agent", "Claude Code, Codex or any OpenAI-compatible model. Switch per run without changing anything else."],
];

export default function Overview() {
  return (
    <div className="stack">
      <div className="page-head">
        <div>
          <h1>Idea in. Corporate-grade product out.</h1>
          <p>
            SpecLoom is an autonomous, spec-driven software delivery framework. You describe the outcome in the browser;
            AI agents plan, build, test and package it under your organization&apos;s rules — no terminal needed.
          </p>
        </div>
        <div className="row">
          <Link className="btn btn-lg" href="/learn">
            📘 How to use it
          </Link>
          <Link className="btn btn-primary btn-lg" href="/new">
            Start a project →
          </Link>
        </div>
      </div>

      <WorkflowTour />

      <h2 style={{ marginTop: "1.75rem" }}>Three ways in, one pipeline</h2>
      <div className="grid grid-3">
        {DOORS.map((d) => (
          <div className="card" key={d.title}>
            <div style={{ fontSize: "1.6rem" }} aria-hidden>
              {d.icon}
            </div>
            <h3>{d.title}</h3>
            <p className="muted">{d.text}</p>
            <div className="badge wrap">You get: {d.out}</div>
          </div>
        ))}
      </div>

      <h2 style={{ marginTop: "1.75rem" }}>What makes it enterprise-ready</h2>
      <div className="grid grid-4">
        {PILLARS.map(([title, text]) => (
          <div className="card" key={title}>
            <h3>{title}</h3>
            <p className="muted small" style={{ margin: 0 }}>
              {text}
            </p>
          </div>
        ))}
      </div>

      <div className="card" style={{ marginTop: "1.75rem" }}>
        <h2>Your first run in 3 steps</h2>
        <ol style={{ margin: 0, paddingLeft: "1.2rem" }}>
          <li>
            Open <Link href="/learn">Learn</Link> and read the 2-minute guide.
          </li>
          <li>
            Click <Link href="/new">Start a project</Link>, pick <b>New idea</b>, keep the harness on <b>Simulated</b>.
          </li>
          <li>Watch the live board, approve the two gates, then open the generated product folder.</li>
        </ol>
      </div>
    </div>
  );
}
