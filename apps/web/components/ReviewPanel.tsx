"use client";

import { useState } from "react";
import { api, ApiError, Approval, money } from "@/lib/api";

/** Approvals with evidence: what changed since the last approval, which gates passed, spend so far. */
export default function ReviewPanel({
  approvals,
  onDone,
  canSendBack,
}: {
  approvals: Approval[];
  onDone: () => void;
  canSendBack: (a: Approval) => boolean;
}) {
  const [comment, setComment] = useState<Record<number, string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const pending = approvals.filter((a) => a.status === "pending");
  const history = approvals.filter((a) => a.status !== "pending");
  if (!pending.length && !history.length) return null;

  async function decide(a: Approval, decision: "approved" | "changes_requested" | "rejected") {
    setBusy(true);
    setError(null);
    try {
      await api(`/approvals/${a.id}`, { method: "POST", body: JSON.stringify({ decision, comment: comment[a.id] || null }) });
      setComment((c) => ({ ...c, [a.id]: "" }));
      onDone();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="card" style={{ borderColor: pending.length ? "#f3d9ae" : undefined }}>
      <h2>{pending.length ? "Reviews waiting for you" : "Review history"}</h2>
      {error && <div className="alert alert-err" style={{ marginBottom: "0.5rem" }}>{error}</div>}
      {pending.map((a) => {
        const ev = a.evidence || {};
        const gates = Object.entries(ev.gates || {});
        return (
          <div key={a.id} className="stack" style={{ padding: "0.75rem 0", borderTop: "1px solid var(--border)" }}>
            <div className="row">
              <b>{a.title}</b>
              <span className="badge waiting">round {a.round}</span>
              <span className="small muted">approver role: {a.approver_role}</span>
            </div>
            {ev.review_guide && (
              <div className="alert" style={{ background: "#f6f8ff", borderColor: "#d6defa" }}>
                <b>What to check</b> <span className="small muted">(review guide: {ev.review_guide.id})</span>
                {ev.review_guide.note && <p className="small" style={{ margin: "0.25rem 0" }}>{ev.review_guide.note}</p>}
                <ul className="small" style={{ margin: "0.25rem 0 0", paddingLeft: "1.1rem" }}>
                  {ev.review_guide.checklist.map((c) => <li key={c}>{c}</li>)}
                </ul>
                {ev.review_guide.read.length > 0 && (
                  <div className="small muted" style={{ marginTop: "0.3rem" }}>
                    Read: {ev.review_guide.read.map((r) => <code key={r} style={{ marginRight: 6 }}>{r}</code>)}
                  </div>
                )}
              </div>
            )}
            <div className="grid grid-3 small">
              <div>
                <b>{(ev.files || []).length} file(s) changed</b> since the last approval
                <ul style={{ margin: "0.25rem 0 0", paddingLeft: "1rem", maxHeight: 120, overflow: "auto" }}>
                  {(ev.files || []).slice(0, 40).map((f) => (
                    <li key={f.file}>
                      <code>{f.file}</code> <span className="muted">+{f.added} −{f.removed}</span>
                    </li>
                  ))}
                </ul>
              </div>
              <div>
                <b>Spec files to read</b>
                <ul style={{ margin: "0.25rem 0 0", paddingLeft: "1rem" }}>
                  {(ev.spec_files || []).slice(0, 20).map((f) => (
                    <li key={f}><code>{f}</code></li>
                  ))}
                  {!(ev.spec_files || []).length && <li className="muted">none changed</li>}
                </ul>
              </div>
              <div>
                <b>Checks so far</b>
                <div className="row" style={{ marginTop: "0.25rem" }}>
                  {gates.slice(0, 16).map(([k, st]) => (
                    <span key={k} className={`badge ${st}`}>{k.replace("g.", "")}</span>
                  ))}
                </div>
                <div className="muted" style={{ marginTop: "0.4rem" }}>Spend so far: {money(ev.spent_usd || 0)}</div>
              </div>
            </div>
            <textarea
              placeholder="Comments for the team. Required for “Request changes” and “Reject”; the agents receive them word for word."
              value={comment[a.id] || ""}
              onChange={(e) => setComment((c) => ({ ...c, [a.id]: e.target.value }))}
              style={{ minHeight: 70 }}
            />
            <div className="row">
              <button className="btn btn-ok" disabled={busy} onClick={() => decide(a, "approved")}>
                ✓ Approve
              </button>
              {canSendBack(a) && (
                <button className="btn" disabled={busy || !(comment[a.id] || "").trim()} onClick={() => decide(a, "changes_requested")}>
                  ↩ Request changes
                </button>
              )}
              <button className="btn btn-danger" disabled={busy || !(comment[a.id] || "").trim()} onClick={() => decide(a, "rejected")}>
                Reject
              </button>
              <span className="small muted">
                “Request changes” sends your comments back to the tasks before this point; they redo the work and you are asked again.
              </span>
            </div>
          </div>
        );
      })}
      {history.length > 0 && (
        <details style={{ marginTop: "0.5rem" }}>
          <summary className="small" style={{ cursor: "pointer" }}>{history.length} earlier decision(s)</summary>
          <table className="tbl" style={{ marginTop: "0.5rem" }}>
            <tbody>
              {history.map((a) => (
                <tr key={a.id}>
                  <td>{a.title}</td>
                  <td>round {a.round}</td>
                  <td><span className={`badge ${a.status === "changes_requested" ? "waiting" : a.status}`}>{a.status.replace("_", " ")}</span></td>
                  <td className="small">{a.decided_by}</td>
                  <td className="small muted">{a.comment}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </details>
      )}
    </div>
  );
}
