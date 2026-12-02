"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import DeploymentPanel from "@/components/DeploymentPanel";
import ReviewPanel from "@/components/ReviewPanel";
import { api, API_URL, ApiError, authHeaders, Deployment, DOOR_LABEL, LogEvent, money, RunDetail, RunNode, streamEvents, when } from "@/lib/api";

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
    <span className={`badge ${status === "held" ? "waiting" : status}`}
      title={status === "held" ? "Finished earlier; re-runs only if a file it reads changes in the current fix loop" : undefined}>
      {(status === "running" || status === "waiting") && <span className="dot" />}
      {status === "held" ? "on hold" : status}
    </span>
  );
}

function Guidance({ detail, events, onShow }: { detail: RunDetail; events: LogEvent[]; onShow: (key: string) => void }) {
  const s = detail.run.status;
  const failed = detail.nodes.filter((n) => n.status === "failed");
  if (failed.length > 0 && (s === "failed" || s === "paused" || s === "interrupted")) {
    return (
      <div className="alert alert-err" role="alert">
        <b>{failed.length === 1 ? "This task failed" : `${failed.length} tasks failed`}.</b>{" "}
        {failed.some((n) => (n.summary || "").startsWith("Budget governor"))
          ? <>The run reached its AI budget. Use <b>Change</b> under Spend to raise it, then press <b>Resume</b> (work that passed is kept).</>
          : <>Fix the cause below, then press <b>Resume</b> (work that passed is kept).</>}
        {failed.slice(0, 3).map((n) => {
          const errs = events.filter((e) => e.node_key === n.key && (e.level === "error" || e.level === "warn")).slice(-6);
          return (
            <div key={n.key} style={{ marginTop: "0.6rem" }}>
              <div className="row" style={{ gap: 8 }}>
                <b>{n.title}</b> <code className="small">{n.key}</code>
                <button className="btn" onClick={() => onShow(n.key)}>Show details</button>
              </div>
              <pre style={{ whiteSpace: "pre-wrap", margin: "0.35rem 0 0", maxHeight: 260, overflow: "auto" }}>
                {(n.summary || "No result was recorded.").trim()}
                {errs.length > 0 ? "\n\nLast errors in the log:\n" + errs.map((e) => `• ${e.message}`).join("\n") : ""}
              </pre>
            </div>
          );
        })}
      </div>
    );
  }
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
  // Read the id from the URL: the exported portal serves one page for every /runs/<id> (see specloom/portal.py)
  const pathname = usePathname() || "";
  const id = pathname.split("/").filter(Boolean)[1] || "";
  const [detail, setDetail] = useState<RunDetail | null>(null);
  const [events, setEvents] = useState<LogEvent[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [crOpen, setCrOpen] = useState(false);
  const [files, setFiles] = useState<string[] | null>(null);
  const [fileView, setFileView] = useState<{ path: string; text: string } | null>(null);
  const [draft, setDraft] = useState<string | null>(null);
  const [editNote, setEditNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [budgetOpen, setBudgetOpen] = useState(false);
  const [newBudget, setNewBudget] = useState("");
  const [budgetReason, setBudgetReason] = useState("");
  const [deployment, setDeployment] = useState<Deployment | null>(null);
  const logRef = useRef<HTMLDivElement>(null);
  const detailRef = useRef<HTMLDivElement>(null);
  // Selecting a card opens its details below the board: bring them into view (scrollIntoView, not #anchors).
  const show = useCallback((key: string) => {
    setSelected(key);
    window.setTimeout(() => detailRef.current?.scrollIntoView({ behavior: "smooth", block: "start" }), 50);
  }, []);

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

  const practicesDone = detail?.nodes.find((n) => n.key === "g.practices")?.status;
  const productPath = detail?.project.workspace_path;
  const [conformance, setConformance] = useState<{ score: number | null; counts: Record<string, number>;
    by_pack: Record<string, number | null> } | null>(null);
  useEffect(() => {
    if (!productPath || (practicesDone !== "passed" && practicesDone !== "failed")) return;
    api<{ score: number | null; counts: Record<string, number>; by_pack: Record<string, number | null> }>(
      `/products/practices?product=${encodeURIComponent(productPath)}`).then(setConformance).catch(() => undefined);
  }, [productPath, practicesDone]);

  const deployed = detail?.nodes.some((n) => n.key.includes(".deploy") && n.status === "passed");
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
    return streamEvents(`/runs/${id}/events`, (data) => {
      const ev = JSON.parse(data) as LogEvent;
      setEvents((prev) => (prev.some((p) => p.seq === ev.seq) ? prev : [...prev.slice(-1500), ev]));
    });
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

  async function downloadDot() {
    const text = await api<string>(`/runs/${id}/dot`);
    const url = URL.createObjectURL(new Blob([text], { type: "text/vnd.graphviz" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = `specloom-run-${id}.dot`;
    a.click();
    URL.revokeObjectURL(url);
  }


  async function saveBudget() {
    setBusy(true);
    try {
      await api(`/runs/${id}/budget`, { method: "POST", body: JSON.stringify({ budget_usd: Number(newBudget), reason: budgetReason }) });
      setBudgetOpen(false);
      setBudgetReason("");
      await load();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function downloadSignoff() {
    const res = await fetch(`${API_URL}/runs/${id}/signoff.docx`, { headers: authHeaders() });
    if (!res.ok) throw new Error(`Sign-off pack failed (${res.status})`);
    const url = URL.createObjectURL(await res.blob());
    const a = document.createElement("a");
    a.href = url;
    a.download = `signoff-run-${id}.docx`;
    a.click();
    URL.revokeObjectURL(url);
  }

  async function saveDraft() {
    if (!fileView || draft === null) return;
    try {
      const r = await api<{ reopened: string[] }>(`/runs/${id}/artifact`, {
        method: "POST",
        body: JSON.stringify({ path: fileView.path, content: draft }),
      });
      setFileView({ path: fileView.path, text: draft });
      setDraft(null);
      setEditNote(r.reopened.length ? `Saved. Re-running only: ${r.reopened.join(", ")}` : "Saved. No task depended on it.");
      await load();
    } catch (e) {
      setEditNote(e instanceof ApiError ? e.message : String(e));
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
            {run.kind === "ops" ? "Operations run" : DOOR_LABEL[project.door]}{run.created_by ? ` · by ${run.created_by}` : ""} · harness <b>{run.harness}</b> · autonomy <b>{run.autonomy}</b>
            {run.branch && (
              <>
                {" "}
                · branch <code>{run.branch}</code>
              </>
            )}
            <br />
            Product folder: <code>{project.workspace_path}</code>
            {conformance && (
              <>
                <br />
                Best-practice conformance: <b>{conformance.score ?? "n/a"} / 100</b> ({conformance.counts.passed} passed,{" "}
                {conformance.counts.failed} failed) · see <code>docs/quality/practices.md</code> and{" "}
                <Link href="/practices">what is checked</Link>
              </>
            )}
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
          <button className="btn" onClick={() => setCrOpen(!crOpen)}>
            ✎ Raise change request
          </button>
          <button className="btn" onClick={downloadDot}>
            ⤓ Graph (DOT)
          </button>
          <button className="btn" onClick={() => downloadSignoff().catch((e: Error) => setError(e.message))}>
            ⤓ Sign-off pack (Word)
          </button>
        </div>
      </div>

      {error && <div className="alert alert-err">{error}</div>}
      {crOpen && <RaiseCr runId={detail.run.id} onClose={() => setCrOpen(false)} />}
      <Guidance detail={detail} events={events} onShow={show} />

      {deployment?.deployed && <DeploymentPanel runId={detail.run.id} deployment={deployment} />}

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
          <div className="v">{money(run.spent_usd)}{run.cost_estimated && <span className="badge waiting" title="A harness did not report usage; tier estimates were charged" style={{ marginLeft: 6 }}>est.</span>}</div>
          <div className="small muted">
            of {money(run.budget_usd)} budget{" "}
            <button className="btn" style={{ padding: "0.1rem 0.5rem", fontSize: "0.8rem" }}
              onClick={() => { setNewBudget(String(Math.ceil(run.budget_usd * 2))); setBudgetOpen(!budgetOpen); }}>Change</button>
          </div>
          {budgetOpen && (
            <div className="stack" style={{ marginTop: "0.4rem", gap: "0.3rem" }}>
              <input type="number" min={Math.ceil(run.spent_usd)} step={5} value={newBudget}
                onChange={(e) => setNewBudget(e.target.value)} aria-label="New budget in US dollars" />
              <input type="text" value={budgetReason} onChange={(e) => setBudgetReason(e.target.value)}
                placeholder="Why (recorded in the ledger)" aria-label="Reason" />
              <button className="btn btn-primary" disabled={busy || !(Number(newBudget) > 0)} onClick={saveBudget}>
                Save budget
              </button>
            </div>
          )}
        </div>
        <div className="kpi">
          <div className="l">Started</div>
          <div className="v small" style={{ fontSize: "0.95rem" }}>
            {when(run.started_at)}
          </div>
          {run.finished_at && <div className="small muted">finished {when(run.finished_at)}</div>}
        </div>
      </div>

      <ReviewPanel
        approvals={approvals}
        onDone={load}
        canSendBack={(a) => (detail.nodes.find((n) => n.key === a.node_key)?.handler === "approval" && a.node_key !== "a.provisioned")}
      />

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
              <button key={n.key} className={`node ${n.status} ${selected === n.key ? "sel" : ""}`} onClick={() => (selected === n.key ? setSelected(null) : show(n.key))}>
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

      <div className="grid grid-2" style={{ alignItems: "start" }} ref={detailRef}>
        <div className="card">
          {node ? (
            <div className="stack">
              <div className="row">
                <h2 style={{ margin: 0 }}>{node.title}</h2>
                <Badge status={node.status} />
              </div>
              {node.status === "failed" && (
                <div className="alert alert-err">
                  <b>Why it failed</b>
                  <pre style={{ whiteSpace: "pre-wrap", margin: "0.35rem 0 0" }}>{(node.summary || "No result was recorded — see the live log on the right.").trim()}</pre>
                </div>
              )}
              <table className="tbl">
                <tbody>
                  <tr><th>Key</th><td><code>{node.key}</code></td></tr>
                  <tr><th>Type</th><td>{node.handler}{node.handler === "approval" && !node.required ? " (auto at this autonomy)" : ""}</td></tr>
                  <tr><th>Role · lane</th><td>{node.role} · {node.lane}</td></tr>
                  {node.handler === "agent" && <tr><th>Model tier</th><td>{node.tier}</td></tr>}
                  <tr><th>Depends on</th><td>{node.depends_on.join(", ") || "—"}</td></tr>
                  <tr><th>Owns</th><td>{node.owns.map((o) => <code key={o} style={{ marginRight: 6 }}>{o}</code>)}{node.owns.length === 0 && "—"}</td></tr>
                  {node.playbook && (
                    <tr><th>Playbook</th><td><code>packs/playbooks · {node.playbook}</code> <span className="small muted">({node.playbook_source})</span></td></tr>
                  )}
                  {node.handler === "agent" && <tr><th>Task loops</th><td>{node.task_loops} of 3 used (do → check → fix)</td></tr>}
                  {node.handler === "gate" && <tr><th>Fix loops</th><td>{node.gate_loops} of 3 used</td></tr>}
                  <tr><th>Cost</th><td>{money(node.cost_usd)}</td></tr>
                  <tr><th>Started / finished</th><td>{when(node.started_at)} / {when(node.finished_at)}</td></tr>
                </tbody>
              </table>
              {node.done_when.length > 0 && (
                <div>
                  <b>Definition of done</b> <span className="small muted">— the task&apos;s own loop checks this before it passes</span>
                  <ul className="small" style={{ margin: "0.25rem 0 0", paddingLeft: "1.1rem" }}>
                    {node.done_when.map((d) => <li key={d}>{d}</li>)}
                  </ul>
                </div>
              )}
              {node.instructions && (
                <details>
                  <summary className="small" style={{ cursor: "pointer" }}>Full instructions the agent received</summary>
                  <pre style={{ whiteSpace: "pre-wrap", maxHeight: 420, overflow: "auto" }}>{node.instructions}</pre>
                </details>
              )}
              {node.summary && node.status !== "failed" && (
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
              {fileView && fileView.path.startsWith("docs/spec/") && draft === null && (
                <button className="btn" onClick={() => { setDraft(fileView.text); setEditNote(null); }}>
                  ✎ Edit
                </button>
              )}
              {draft !== null && (
                <>
                  <button className="btn btn-primary" onClick={saveDraft}>Save and re-run affected tasks</button>
                  <button className="btn" onClick={() => setDraft(null)}>Cancel</button>
                </>
              )}
              {fileView && (
                <button className="btn" onClick={() => { setFileView(null); setDraft(null); setEditNote(null); }}>
                  ← All files
                </button>
              )}
              <button className="btn" onClick={() => { setFiles(null); setFileView(null); }}>
                Close
              </button>
            </div>
            {editNote && <div className="alert">{editNote}</div>}
            {fileView && draft !== null ? (
              <textarea value={draft} onChange={(e) => setDraft(e.target.value)} dir="auto"
                style={{ width: "100%", minHeight: 420, fontFamily: "monospace" }} aria-label="Edit file" />
            ) : fileView ? (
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


/** Requirements are fixed after the baseline: scope changes are recorded as change requests (governance.md §2). */
function RaiseCr({ runId, onClose }: { runId: number; onClose: () => void }) {
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [type, setType] = useState<"feature" | "bug">("feature");
  const [done, setDone] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  async function submit() {
    setErr(null);
    try {
      const res = await api<{ ref: string }>(`/runs/${runId}/change-requests`, {
        method: "POST",
        body: JSON.stringify({ title, description, change_type: type }),
      });
      setDone(res.ref);
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : String(e));
    }
  }

  return (
    <div className="card stack">
      <h2 style={{ margin: 0 }}>Raise a change request</h2>
      <p className="small muted" style={{ margin: 0 }}>
        The approved requirements are fixed. A new or different requirement is recorded as a numbered change request in
        this product&apos;s ledger. Nothing changes in this run; implement it later from{" "}
        <Link href="/governance">Ledger &amp; lessons</Link>.
      </p>
      {done ? (
        <div className="alert alert-info">
          <b>{done}</b> recorded as <i>proposed</i>. <Link href="/governance">Open the ledger →</Link>
        </div>
      ) : (
        <>
          {err && <div className="alert alert-err">{err}</div>}
          <input type="text" placeholder="Title, e.g. Add Arabic right-to-left support" value={title} onChange={(e) => setTitle(e.target.value)} />
          <textarea placeholder="What should change and why" value={description} onChange={(e) => setDescription(e.target.value)} />
          <div className="row">
            <button className={`choice ${type === "feature" ? "on" : ""}`} onClick={() => setType("feature")}>✨ Feature</button>
            <button className={`choice ${type === "bug" ? "on" : ""}`} onClick={() => setType("bug")}>🐞 Bug</button>
            <span className="spacer" />
            <button className="btn" onClick={onClose}>Close</button>
            <button className="btn btn-primary" disabled={title.trim().length < 3 || description.trim().length < 10} onClick={submit}>
              Record CR
            </button>
          </div>
        </>
      )}
    </div>
  );
}
