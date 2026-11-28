"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, API_URL, ApiError, Deployment, DOOR_LABEL, LogEvent, money, RunDetail, RunNode, when } from "@/lib/api";

const WAVE_NAMES: Record<number, string> = {
  0: "W0 · Intake",
  1: "W1 · Business · design · security",
  2: "W2 · Contracts",
  3: "W3 · Build + code review",
  4: "W4 · Quality",
  5: "W5 · Deploy + performance",
  6: "W6 · Converge",
};
const TERMINAL = new Set(["passed", "failed", "cancelled"]);

function Badge({ status }: { status: string }) {
  return (
    <span className={`badge ${status}`}>
      {(status === "running" || status === "waiting") && <span className="dot" />}
      {status}
    </span>
  );
}

function Guidance({ detail }: { detail: RunDetail }) {
  const s = detail.run.status;
  const pending = detail.approvals.filter((a) => a.status === "pending").length;
  const text: Record<string, string> = {
    draft: "The plan is ready. Review the board below, then press Start run.",
    running: "Agents are working. Cards turn blue while running and green when done. You can leave this page.",
    waiting: `Waiting for you: ${pending} approval${pending === 1 ? "" : "s"} in the Approvals panel.`,
    paused: "Paused. Press Resume to continue; passed work is kept.",
    interrupted: "SpecLoom restarted during this run. Press Resume to continue where it stopped.",
    failed: "A task or gate failed. Click the red card to see why, fix the cause, then press Resume.",
    passed: "Done. Open Spec files to read the output, or open the product folder shown above.",
    cancelled: "This run was cancelled.",
  };
  const cls = s === "failed" ? "alert-err" : s === "waiting" || s === "interrupted" || s === "paused" ? "alert-warn" : "alert-info";
  return <div className={`alert ${cls}`}>{text[s] || s}</div>;
}

export default function RunBoard() {
  const { id } = useParams<{ id: string }>();
  const [detail, setDetail] = useState<RunDetail | null>(null);
  const [events, setEvents] = useState<LogEvent[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [comment, setComment] = useState("");
  const [files, setFiles] = useState<string[] | null>(null);
  const [fileView, setFileView] = useState<{ path: string; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [deployment, setDeployment] = useState<Deployment | null>(null);
  const logRef = useRef<HTMLDivElement>(null);

  const load = useCallback(async () => {
    try {
      setDetail(await api<RunDetail>(`/runs/${id}`));
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, [id]);

  useEffect(() => {
    load();
  }, [load]);

  const deployed = detail?.nodes.some((n) => n.key.endsWith(".deploy") && n.status === "passed");
  useEffect(() => {
    if (deployed) api<Deployment>(`/runs/${id}/deployment`).then(setDeployment).catch(() => undefined);
  }, [deployed, id, detail?.run.status]);

  const status = detail?.run.status;
  useEffect(() => {
    if (!status || TERMINAL.has(status) && !detail?.run.active) return;
    const t = setInterval(load, 1500);
    return () => clearInterval(t);
  }, [status, load, detail?.run.active]);

  useEffect(() => {
    const es = new EventSource(`${API_URL}/runs/${id}/events`);
    es.addEventListener("log", (msg) => {
      const ev = JSON.parse((msg as MessageEvent).data) as LogEvent;
      setEvents((prev) => (prev.some((p) => p.seq === ev.seq) ? prev : [...prev.slice(-1500), ev]));
    });
    return () => es.close();
  }, [id]);

  useEffect(() => {
    logRef.current?.scrollTo({ top: logRef.current.scrollHeight });
  }, [events, selected]);

  const waves = useMemo(() => {
    const map = new Map<number, RunNode[]>();
    const order = { agent: 0, gate: 1, approval: 2 } as const;
    detail?.nodes.forEach((n) => map.set(n.wave, [...(map.get(n.wave) || []), n]));
    map.forEach((list) => list.sort((a, b) => order[a.handler] - order[b.handler] || a.key.localeCompare(b.key)));
    return [...map.entries()].sort((a, b) => a[0] - b[0]);
  }, [detail]);

  async function act(action: string) {
    setBusy(true);
    try {
      await api(`/runs/${id}/actions`, { method: "POST", body: JSON.stringify({ action }) });
      await load();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function decide(approvalId: number, decision: "approved" | "rejected") {
    setBusy(true);
    try {
      await api(`/approvals/${approvalId}`, { method: "POST", body: JSON.stringify({ decision, comment: comment || null }) });
      setComment("");
      await load();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function openFiles() {
    const res = await api<{ files: string[] }>(`/runs/${id}/files`);
    setFiles(res.files);
  }

  async function openFile(path: string) {
    const text = await api<string>(`/runs/${id}/file?path=${encodeURIComponent(path)}`);
    setFileView({ path, text });
  }

  if (error && !detail) {
    return <div className="alert alert-err">{error}</div>;
  }
  if (!detail) return <div className="empty">Loading run…</div>;

  const { run, project, nodes, approvals } = detail;
  const done = nodes.filter((n) => n.status === "passed" || n.status === "skipped").length;
  const runningCount = nodes.filter((n) => n.status === "running").length;
  const pct = Math.round((100 * done) / Math.max(1, nodes.length));
  const node = nodes.find((n) => n.key === selected) || null;
  const pendingApprovals = approvals.filter((a) => a.status === "pending");
  const shownEvents = selected ? events.filter((e) => e.node_key === selected) : events;

  return (
    <div className="stack">
      <div className="page-head">
        <div>
          <div className="row small muted">
            <Link href="/projects">Projects</Link> / run #{run.id}
          </div>
          <h1 className="row">
            {project.name} <Badge status={run.status} />
          </h1>
          <p className="small">
            {DOOR_LABEL[project.door]} · harness <b>{run.harness}</b> · autonomy <b>{run.autonomy}</b>
            {run.branch && (
              <>
                {" "}
                · branch <code>{run.branch}</code>
              </>
            )}
            <br />
            Product folder: <code>{project.workspace_path}</code>
          </p>
        </div>
        <div className="row">
          {run.status === "draft" && (
            <button className="btn btn-primary btn-lg" disabled={busy} onClick={() => act("start")}>
              ▶ Start run
            </button>
          )}
          {(run.status === "running" || run.status === "waiting") && run.active && (
            <button className="btn" disabled={busy} onClick={() => act("pause")}>
              ❚❚ Pause
            </button>
          )}
          {["paused", "failed", "interrupted", "cancelled"].includes(run.status) && !run.active && (
            <button className="btn btn-primary" disabled={busy} onClick={() => act("resume")}>
              ↻ Resume
            </button>
          )}
          {!TERMINAL.has(run.status) && (
            <button className="btn btn-danger" disabled={busy} onClick={() => confirmCancel() && act("cancel")}>
              ✕ Cancel
            </button>
          )}
          <button className="btn" onClick={openFiles}>
            📄 Spec files
          </button>
          <a className="btn" href={`${API_URL}/runs/${run.id}/dot`} target="_blank" rel="noreferrer">
            ⤓ Graph (DOT)
          </a>
        </div>
      </div>

      {error && <div className="alert alert-err">{error}</div>}
      <Guidance detail={detail} />

      {deployment?.deployed && (
        <div className="card" style={{ borderColor: "#b7dfc3" }}>
          <div className="row">
            <h2 style={{ margin: 0 }}>🚀 Live product</h2>
            {deployment.simulated && <span className="badge waiting">simulated — placeholder URLs</span>}
          </div>
          <table className="tbl" style={{ marginTop: "0.5rem" }}>
            <tbody>
              {Object.entries(deployment.urls || {}).map(([k, url]) => (
                <tr key={k}>
                  <th style={{ width: 160 }}>{k.replace("_url", "").toUpperCase()}</th>
                  <td>{deployment.simulated ? <code>{url}</code> : <a href={url} target="_blank" rel="noreferrer">{url}</a>}</td>
                </tr>
              ))}
              {(deployment.mobile_builds || []).map((url) => (
                <tr key={url}><th>MOBILE BUILD</th><td><a href={url} target="_blank" rel="noreferrer">{url}</a></td></tr>
              ))}
              {(deployment.resources || []).length > 0 && (
                <tr><th>RESOURCES</th><td className="small">{(deployment.resources || []).join(" · ")}</td></tr>
              )}
            </tbody>
          </table>
        </div>
      )}

      <div className="kpis">
        <div className="kpi">
          <div className="l">Progress</div>
          <div className="v">{pct}%</div>
          <div className="progress">
            <i style={{ width: `${pct}%` }} />
          </div>
        </div>
        <div className="kpi">
          <div className="l">Tasks</div>
          <div className="v">
            {done}/{nodes.length}
          </div>
        </div>
        <div className="kpi">
          <div className="l">Running now</div>
          <div className="v">
            {runningCount} <span className="small muted">/ {run.max_parallel} max</span>
          </div>
        </div>
        <div className="kpi">
          <div className="l">Spend</div>
          <div className="v">{money(run.spent_usd)}</div>
          <div className="small muted">of {money(run.budget_usd)} budget</div>
        </div>
        <div className="kpi">
          <div className="l">Started</div>
          <div className="v small" style={{ fontSize: "0.95rem" }}>
            {when(run.started_at)}
          </div>
          {run.finished_at && <div className="small muted">finished {when(run.finished_at)}</div>}
        </div>
      </div>

      {pendingApprovals.length > 0 && (
        <div className="card" style={{ borderColor: "#f3d9ae" }}>
          <h2>Approvals waiting for you</h2>
          {pendingApprovals.map((a) => (
            <div key={a.id} className="row" style={{ padding: "0.5rem 0", borderTop: "1px solid var(--border)" }}>
              <div>
                <b>{a.title}</b>
                <div className="small muted">
                  Approver role: {a.approver_role} · gate <code>{a.node_key}</code>. Read the Spec files before approving.
                </div>
              </div>
              <span className="spacer" />
              <input type="text" style={{ maxWidth: 260 }} placeholder="Comment (optional)" value={comment} onChange={(e) => setComment(e.target.value)} />
              <button className="btn btn-danger" disabled={busy} onClick={() => decide(a.id, "rejected")}>
                Reject
              </button>
              <button className="btn btn-ok" disabled={busy} onClick={() => decide(a.id, "approved")}>
                ✓ Approve
              </button>
            </div>
          ))}
        </div>
      )}

      <div className="board" aria-label="Task board">
        {waves.map(([wave, items]) => (
          <div className="col" key={wave}>
            <h4>
              {WAVE_NAMES[wave] || `W${wave}`}
              <span>
                {items.filter((n) => n.status === "passed").length}/{items.length}
              </span>
            </h4>
            {items.map((n) => (
              <button key={n.key} className={`node ${n.status} ${selected === n.key ? "sel" : ""}`} onClick={() => setSelected(selected === n.key ? null : n.key)}>
                <div className="t">{n.title}</div>
                <div className="m">
                  <Badge status={n.status} />
                  <span>{n.handler === "agent" ? n.lane : n.handler}</span>
                  {n.task_loops > 1 && <span title="Times this task re-did its work until its own checks passed">🔁 {n.task_loops} loops</span>}
                  {n.gate_loops > 0 && <span title="Times this check sent work back to be fixed">↩ {n.gate_loops} fix loop{n.gate_loops > 1 ? "s" : ""}</span>}
                  {n.cost_usd > 0 && <span>{money(n.cost_usd)}</span>}
                </div>
              </button>
            ))}
          </div>
        ))}
      </div>

      <div className="grid grid-2" style={{ alignItems: "start" }}>
        <div className="card">
          {node ? (
            <div className="stack">
              <div className="row">
                <h2 style={{ margin: 0 }}>{node.title}</h2>
                <Badge status={node.status} />
              </div>
              <table className="tbl">
                <tbody>
                  <tr><th>Key</th><td><code>{node.key}</code></td></tr>
                  <tr><th>Type</th><td>{node.handler}{node.handler === "approval" && !node.required ? " (auto at this autonomy)" : ""}</td></tr>
                  <tr><th>Role · lane</th><td>{node.role} · {node.lane}</td></tr>
                  {node.handler === "agent" && <tr><th>Model tier</th><td>{node.tier}</td></tr>}
                  <tr><th>Depends on</th><td>{node.depends_on.join(", ") || "—"}</td></tr>
                  <tr><th>Owns</th><td>{node.owns.map((o) => <code key={o} style={{ marginRight: 6 }}>{o}</code>)}{node.owns.length === 0 && "—"}</td></tr>
                  {node.handler === "agent" && <tr><th>Task loops</th><td>{node.task_loops} of 3 used (do → check → fix)</td></tr>}
                  {node.handler === "gate" && <tr><th>Fix loops</th><td>{node.gate_loops} of 3 used</td></tr>}
                  <tr><th>Cost</th><td>{money(node.cost_usd)}</td></tr>
                  <tr><th>Started / finished</th><td>{when(node.started_at)} / {when(node.finished_at)}</td></tr>
                </tbody>
              </table>
              {node.summary && (
                <div>
                  <b>Result</b>
                  <pre style={{ whiteSpace: "pre-wrap" }}>{node.summary}</pre>
                </div>
              )}
            </div>
          ) : (
            <div className="empty">
              <b>Click a card</b> to see what that task does, which files it owns, its cost and result. The log filters to
              that task.
            </div>
          )}
        </div>
        <div className="card">
          <div className="row" style={{ marginBottom: "0.5rem" }}>
            <h2 style={{ margin: 0 }}>Live log</h2>
            {selected && (
              <button className="btn" onClick={() => setSelected(null)}>
                Show all
              </button>
            )}
            <span className="spacer" />
            <span className="small muted">{shownEvents.length} events</span>
          </div>
          <div className="log" ref={logRef} aria-live="polite">
            {shownEvents.map((e) => (
              <div key={e.seq} className={e.level}>
                <span className="muted">{new Date(e.created_at).toLocaleTimeString()} </span>
                {e.node_key && <span className="k">[{e.node_key}] </span>}
                {e.message}
              </div>
            ))}
            {shownEvents.length === 0 && <div className="debug">No events yet.</div>}
          </div>
        </div>
      </div>

      {files && (
        <div className="modal-bg" onClick={() => { setFiles(null); setFileView(null); }}>
          <div className="modal" onClick={(e) => e.stopPropagation()} role="dialog" aria-label="Spec files">
            <div className="row" style={{ marginBottom: "0.75rem" }}>
              <h2 style={{ margin: 0 }}>{fileView ? fileView.path : "Spec files"}</h2>
              <span className="spacer" />
              {fileView && (
                <button className="btn" onClick={() => setFileView(null)}>
                  ← All files
                </button>
              )}
              <button className="btn" onClick={() => { setFiles(null); setFileView(null); }}>
                Close
              </button>
            </div>
            {fileView ? (
              <pre style={{ whiteSpace: "pre-wrap" }}>{fileView.text}</pre>
            ) : files.length ? (
              <table className="tbl">
                <tbody>
                  {files.map((f) => (
                    <tr key={f}>
                      <td>
                        <button className="btn" onClick={() => openFile(f)}>
                          {f}
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <div className="empty">No spec files yet. They appear as Wave 1 tasks finish.</div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

function confirmCancel(): boolean {
  return typeof window !== "undefined" && window.confirm("Cancel this run? Running tasks are stopped immediately.");
}
