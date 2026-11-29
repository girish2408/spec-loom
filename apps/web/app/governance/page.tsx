"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { api, ApiError, GovProduct, Ledger, LessonRow } from "@/lib/api";

const CR_BADGE: Record<string, string> = {
  proposed: "waiting",
  in_progress: "running",
  approved: "running",
  delivered: "passed",
  failed: "failed",
  rejected: "failed",
  cancelled: "skipped",
};

/** Ledger (per product) and the lessons-learnt library (per company). See docs/specs/governance.md. */
export default function Governance() {
  const [tab, setTab] = useState<"ledger" | "lessons">("ledger");
  const [error, setError] = useState<string | null>(null);

  async function exportLessons() {
    try {
      const text = await api<string>("/lessons/export");
      const url = URL.createObjectURL(new Blob([text], { type: "text/markdown" }));
      const a = document.createElement("a");
      a.href = url;
      a.download = "lessons-learnt.md";
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    }
  }

  return (
    <div className="stack">
      <div className="page-head">
        <div>
          <h1>Ledger & lessons learnt</h1>
          <p>
            Approved requirements are <b>fixed</b>. Every later change is a numbered <b>change request</b>, every decision
            is written to the product&apos;s <b>ledger</b>, and every problem a run hits becomes a <b>lesson</b> that is
            applied to every future project once an architect activates it.
          </p>
        </div>
      </div>
      <div className="row">
        <button className={`btn ${tab === "ledger" ? "btn-primary" : ""}`} onClick={() => setTab("ledger")}>📒 Ledger & change requests</button>
        <button className={`btn ${tab === "lessons" ? "btn-primary" : ""}`} onClick={() => setTab("lessons")}>🎓 Lessons learnt</button>
        <span className="spacer" />
        <button className="btn" onClick={exportLessons}>Export lessons (markdown)</button>
      </div>
      {error && <div className="alert alert-err">{error}</div>}
      {tab === "ledger" ? <LedgerView onError={setError} /> : <LessonsView onError={setError} />}
    </div>
  );
}

function LedgerView({ onError }: { onError: (e: string | null) => void }) {
  const [products, setProducts] = useState<GovProduct[]>([]);
  const [product, setProduct] = useState("");
  const [ledger, setLedger] = useState<Ledger | null>(null);

  useEffect(() => {
    api<GovProduct[]>("/governance/products")
      .then((p) => {
        setProducts(p);
        if (p[0]) setProduct(p[0].product);
      })
      .catch((e: Error) => onError(e.message));
  }, [onError]);

  useEffect(() => {
    if (!product) return;
    api<Ledger>(`/governance/ledger?product=${encodeURIComponent(product)}`).then(setLedger).catch((e: Error) => onError(e.message));
  }, [product, onError]);

  if (!products.length) {
    return (
      <div className="card empty">
        No ledger yet. A product gets one when its requirements are baselined (right after you approve the specification).
      </div>
    );
  }
  return (
    <>
      <div className="card row">
        <label className="field" style={{ margin: 0, minWidth: 320 }}>
          <span>Product</span>
          <select value={product} onChange={(e) => setProduct(e.target.value)}>
            {products.map((p) => (
              <option key={p.product} value={p.product}>
                {p.name} ({p.product}) · {p.entries} entries · {p.open_change_requests} open CR
              </option>
            ))}
          </select>
        </label>
        {ledger && (
          <span className={`badge ${ledger.verify.ok ? "passed" : "failed"}`}>
            {ledger.verify.ok ? `✓ chain intact (${ledger.verify.entries} entries)` : `✗ chain broken at #${ledger.verify.broken_at}`}
          </span>
        )}
        <span className="spacer" />
        <Link className="btn btn-primary" href={`/new?door=change&target=${encodeURIComponent(product)}`}>
          ＋ New change request
        </Link>
      </div>
      {ledger && (
        <>
          <div className="card">
            <h2>Change requests</h2>
            {ledger.change_requests.length === 0 ? (
              <p className="muted small">None yet. Raise one from a run page, or start one with “New change request”.</p>
            ) : (
              <table className="tbl">
                <thead><tr><th>CR</th><th>Title</th><th>Type</th><th>Status</th><th>Raised by</th><th>History</th><th /></tr></thead>
                <tbody>
                  {ledger.change_requests.map((c) => (
                    <tr key={c.ref}>
                      <td><b>{c.ref}</b></td>
                      <td>{c.title}<div className="small muted">{c.detail.description}</div></td>
                      <td>{c.detail.change_type || "—"}</td>
                      <td><span className={`badge ${CR_BADGE[c.status] || ""}`}>{c.status.replace("_", " ")}</span></td>
                      <td className="small">{c.raised_by}</td>
                      <td className="small muted">{c.history.map((h) => h.status.replace("_", " ")).join(" → ")}</td>
                      <td>
                        {["proposed", "failed", "cancelled"].includes(c.status) ? (
                          <Link className="btn" href={`/new?door=change&target=${encodeURIComponent(ledger.product)}&cr=${c.ref}`}>
                            Implement →
                          </Link>
                        ) : c.run_id ? (
                          <Link className="btn" href={`/runs/${c.run_id}`}>Run #{c.run_id}</Link>
                        ) : null}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
          <div className="card">
            <h2>All entries</h2>
            <p className="small muted">
              Append-only and hash-chained: nothing is edited or deleted. The same ledger is written into the product as{" "}
              <code>docs/governance/ledger.md</code> at every release.
            </p>
            <table className="tbl">
              <thead><tr><th>#</th><th>Ref</th><th>Kind</th><th>Title</th><th>Status</th><th>By</th><th>When</th></tr></thead>
              <tbody>
                {ledger.entries.map((e) => (
                  <tr key={e.seq}>
                    <td className="small muted">{e.seq}</td>
                    <td><b>{e.ref}</b></td>
                    <td className="small">{e.kind.replace("_", " ")}</td>
                    <td>
                      {e.title}
                      {typeof e.detail.comment === "string" && e.detail.comment && <div className="small muted">“{e.detail.comment}”</div>}
                    </td>
                    <td className="small">{e.status || ""}</td>
                    <td className="small">{e.actor}</td>
                    <td className="small muted">{new Date(e.created_at).toLocaleString()}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </>
  );
}

function LessonsView({ onError }: { onError: (e: string | null) => void }) {
  const [status, setStatus] = useState<"proposed" | "active" | "retired">("proposed");
  const [lessons, setLessons] = useState<LessonRow[]>([]);
  const [draft, setDraft] = useState<Record<number, string>>({});
  const [adding, setAdding] = useState({ title: "", guidance: "", playbooks: "" });

  const load = useCallback(() => {
    api<LessonRow[]>(`/lessons?status=${status}`).then(setLessons).catch((e: Error) => onError(e.message));
  }, [status, onError]);
  useEffect(load, [load]);

  async function update(l: LessonRow, body: Record<string, unknown>) {
    onError(null);
    try {
      await api(`/lessons/${l.id}`, { method: "PATCH", body: JSON.stringify(body) });
      load();
    } catch (e) {
      onError(e instanceof ApiError ? e.message : String(e));
    }
  }

  async function add() {
    onError(null);
    try {
      await api("/lessons", {
        method: "POST",
        body: JSON.stringify({
          title: adding.title,
          guidance: adding.guidance,
          playbooks: adding.playbooks.split(",").map((p) => p.trim()).filter(Boolean),
        }),
      });
      setAdding({ title: "", guidance: "", playbooks: "" });
      setStatus("active");
      load();
    } catch (e) {
      onError(e instanceof ApiError ? e.message : String(e));
    }
  }

  return (
    <>
      <div className="card">
        <p className="small muted" style={{ marginTop: 0 }}>
          Lessons are raised automatically when a check fails and sends work back, when a reviewer requests changes, or
          when a task&apos;s first attempt misses its own checks. <b>Proposed</b> lessons wait for an architect.{" "}
          <b>Active</b> lessons are added to every matching task of every new project. If an active lesson&apos;s problem
          comes back (<i>recurred</i>), turn it into a rule in the task&apos;s playbook.
        </p>
        <div className="row">
          {(["proposed", "active", "retired"] as const).map((s) => (
            <button key={s} className={`btn ${status === s ? "btn-primary" : ""}`} onClick={() => setStatus(s)}>
              {s}
            </button>
          ))}
        </div>
      </div>
      {lessons.length === 0 && <div className="card empty">No {status} lessons.</div>}
      {lessons.map((l) => (
        <div className="card stack" key={l.id}>
          <div className="row">
            <b>{l.ref}</b>
            <span>{l.title}</span>
            <span className="spacer" />
            <span className="badge">{l.source.replace("_", " ")}</span>
            <span className="small muted">
              seen {l.occurrences}× · applied {l.times_applied}× ·{" "}
              <span style={{ color: l.recurrences ? "var(--err, #b42318)" : undefined }}>recurred {l.recurrences}×</span>
            </span>
          </div>
          <div className="small muted">
            Applies to playbooks <code>{l.playbooks.join(", ")}</code> ·{" "}
            {Object.keys(l.scope).length ? Object.entries(l.scope).map(([k, v]) => `${k}: ${v}`).join(", ") : "all projects"} · first seen in{" "}
            {l.origin_product || "manual entry"}
          </div>
          <textarea
            value={draft[l.id] ?? l.guidance}
            onChange={(e) => setDraft((d) => ({ ...d, [l.id]: e.target.value }))}
            style={{ minHeight: 80 }}
          />
          <div className="row">
            {l.status !== "active" && (
              <button className="btn btn-ok" onClick={() => update(l, { status: "active", guidance: draft[l.id] ?? undefined })}>
                ✓ Activate
              </button>
            )}
            {draft[l.id] !== undefined && draft[l.id] !== l.guidance && (
              <button className="btn" onClick={() => update(l, { guidance: draft[l.id] })}>Save wording</button>
            )}
            {l.status !== "retired" && (
              <button className="btn btn-danger" onClick={() => update(l, { status: "retired" })}>Retire</button>
            )}
            <span className="small muted">
              {l.evidence.slice(-1).map((ev) => `Last: ${ev.product || ""} run #${ev.run_id ?? "—"} ${ev.at ? new Date(ev.at).toLocaleDateString() : ""}`)}
            </span>
          </div>
        </div>
      ))}
      <div className="card stack">
        <h2>Add a lesson yourself</h2>
        <input type="text" placeholder="Short title, e.g. Always plan Arabic right-to-left layouts" value={adding.title}
          onChange={(e) => setAdding({ ...adding, title: e.target.value })} />
        <textarea placeholder="What every future project must do, in one or two sentences." value={adding.guidance}
          onChange={(e) => setAdding({ ...adding, guidance: e.target.value })} />
        <input type="text" placeholder="Playbooks it applies to, e.g. T04, build, T16" value={adding.playbooks}
          onChange={(e) => setAdding({ ...adding, playbooks: e.target.value })} />
        <div><button className="btn btn-primary" onClick={add}>Add and activate</button></div>
      </div>
    </>
  );
}
