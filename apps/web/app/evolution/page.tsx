"use client";

import { useCallback, useEffect, useState } from "react";
import { api, ApiError, FrameworkHealth, Proposal } from "@/lib/api";

const KIND_LABEL: Record<string, string> = {
  promote_lesson: "Lesson → rule",
  absorb_lesson: "Lesson → playbook",
  hot_gate: "Gate keeps failing",
  cr_churn: "Requirements churn",
  stale_pack: "Pack review due",
  stale_standards: "Standards check due",
};
const STATUS_BADGE: Record<string, string> = { open: "waiting", accepted: "running", done: "passed", rejected: "skipped" };

/** Framework health: is SpecLoom current, and what have its runs taught it? See docs/specs/evolution.md. */
export default function Evolution() {
  const [health, setHealth] = useState<FrameworkHealth | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    api<FrameworkHealth>("/evolution").then(setHealth).catch((e: Error) => setError(e.message));
  }, []);
  useEffect(load, [load]);

  async function run(fn: () => Promise<unknown>) {
    setBusy(true);
    setError(null);
    try {
      await fn();
      load();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function downloadChanges() {
    const text = await api<string>("/evolution/changes.md");
    const url = URL.createObjectURL(new Blob([text], { type: "text/markdown" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = "framework-changes.md";
    a.click();
    URL.revokeObjectURL(url);
  }

  const open = health?.proposals.filter((p) => p.status === "open") ?? [];
  const decided = health?.proposals.filter((p) => p.status !== "open") ?? [];
  const overdue = (health?.freshness.packs.filter((p) => p.overdue).length ?? 0) + (health?.freshness.standards.overdue ? 1 : 0);

  return (
    <div className="stack">
      <div className="page-head">
        <div>
          <h1>Framework health</h1>
          <p>
            SpecLoom improves in two ways: the <b>world changes</b> (new OWASP editions, new tool versions) and its <b>own runs teach
            it</b> (lessons that keep coming back, gates that keep failing, requirements that keep changing). Both become
            proposals here. <b>What to do next:</b> read each open proposal, accept or reject it, then download the accepted
            changes and open a pull request to the packs — CI checks the benchmark does not get worse.
          </p>
        </div>
      </div>
      <div className="row">
        <button className="btn btn-primary" disabled={busy} onClick={() => run(() => api("/evolution/scan", { method: "POST" }))}>
          🔍 Check now
        </button>
        <button className="btn" onClick={() => downloadChanges().catch((e: Error) => setError(e.message))}>
          Download accepted changes (markdown)
        </button>
        <span className="spacer" />
        {health && (
          <span className="muted">
            {open.length} open proposal(s) · {overdue} review(s) due
          </span>
        )}
      </div>
      {error && <div className="alert alert-err">{error}</div>}

      <div className="card">
        <h2>Open proposals</h2>
        {!open.length && <p className="muted">Nothing to decide. The worker checks every day; press “Check now” to look again.</p>}
        {open.map((p) => (
          <ProposalCard key={p.id} p={p} busy={busy} onDecide={(status, note) =>
            run(() => api(`/evolution/proposals/${p.id}`, { method: "POST", body: JSON.stringify({ status, note }) }))} />
        ))}
      </div>

      {health && (
        <div className="card">
          <h2>Are the guidelines current?</h2>
          <table className="tbl">
            <thead>
              <tr><th>Guardrail pack</th><th>Version</th><th>Reviewed</th><th>Next review</th><th>Standards</th></tr>
            </thead>
            <tbody>
              {health.freshness.packs.map((p) => (
                <tr key={p.id}>
                  <td>{p.id}</td>
                  <td>{p.version}</td>
                  <td>{p.reviewed ?? "never"}</td>
                  <td><span className={`badge ${p.overdue ? "failed" : "passed"}`}>{p.overdue ? `overdue (${p.due ?? "now"})` : p.due}</span></td>
                  <td className="muted">{p.standards.join(" · ")}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="muted">
            Standards list checked {health.freshness.standards.checked ?? "never"}
            {health.freshness.standards.overdue ? " — overdue, check for new editions" : `, next check ${health.freshness.standards.due}`}.
          </p>
          <table className="tbl">
            <thead><tr><th>Standard</th><th>Edition we build against</th></tr></thead>
            <tbody>
              {health.freshness.standards.items.map((s) => (
                <tr key={s.id}><td><a href={s.source} target="_blank" rel="noreferrer">{s.name}</a></td><td>{s.current}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {health && Object.keys(health.gates).length > 0 && (
        <div className="card">
          <h2>Which checks fail first time?</h2>
          <p className="muted">Over the last 50 finished runs. A high rate means the tasks before the gate need better instructions.</p>
          <table className="tbl">
            <thead><tr><th>Gate</th><th>Runs</th><th>Failed first time</th><th>Fix loops</th><th>Sent back to</th></tr></thead>
            <tbody>
              {Object.entries(health.gates).sort((a, b) => b[1].rate - a[1].rate).map(([check, g]) => (
                <tr key={check}>
                  <td>{check}</td>
                  <td>{g.runs}</td>
                  <td><span className={`badge ${g.rate >= 0.3 ? "failed" : "passed"}`}>{Math.round(g.rate * 100)}%</span></td>
                  <td>{g.loops}</td>
                  <td className="muted">{Object.entries(g.playbooks).map(([b, n]) => `${b} ×${n}`).join(", ")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {decided.length > 0 && (
        <div className="card">
          <h2>Decided</h2>
          <table className="tbl">
            <thead><tr><th>Proposal</th><th>Status</th><th>By</th><th>Note</th></tr></thead>
            <tbody>
              {decided.map((p) => (
                <tr key={p.id}>
                  <td>{p.title}</td>
                  <td><span className={`badge ${STATUS_BADGE[p.status]}`}>{p.status}</span></td>
                  <td>{p.decided_by}</td>
                  <td className="muted">{p.note}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

function ProposalCard({ p, busy, onDecide }: { p: Proposal; busy: boolean; onDecide: (s: Proposal["status"], note: string) => void }) {
  const [note, setNote] = useState("");
  return (
    <div className="card" style={{ marginTop: 12 }}>
      <div className="row">
        <span className="badge waiting">{KIND_LABEL[p.kind] ?? p.kind}</span>
        <b>{p.title}</b>
      </div>
      <p>{p.rationale}</p>
      <pre style={{ whiteSpace: "pre-wrap" }}>{p.change}</pre>
      <p className="muted">Files to change: {p.targets.join(", ") || "—"}</p>
      <div className="row">
        <input type="text" placeholder="Note (optional)" value={note} onChange={(e) => setNote(e.target.value)} />
        <button className="btn btn-primary" disabled={busy} onClick={() => onDecide("accepted", note)}>Accept</button>
        <button className="btn" disabled={busy} onClick={() => onDecide("rejected", note)}>Reject</button>
      </div>
    </div>
  );
}
