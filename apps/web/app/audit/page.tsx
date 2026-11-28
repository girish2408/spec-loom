"use client";

import { useEffect, useState } from "react";
import { api, when } from "@/lib/api";

type Entry = { id: number; ts: string; actor: string; action: string; target: string; details: Record<string, unknown>; hash: string };

export default function Audit() {
  const [rows, setRows] = useState<Entry[]>([]);
  const [verify, setVerify] = useState<{ ok: boolean; entries: number; broken_at: number | null } | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api<Entry[]>("/audit").then(setRows).catch((e: Error) => setError(e.message));
  }, []);

  return (
    <div className="stack">
      <div className="page-head">
        <div>
          <h1>Audit log</h1>
          <p>
            Every state-changing action: who did it, when, to what. Entries are hash-chained, so any edit to history is
            detected by <b>Verify</b>.
          </p>
        </div>
        <button className="btn btn-primary" onClick={() => api<typeof verify>("/audit/verify").then(setVerify)}>
          Verify chain
        </button>
      </div>
      {error && <div className="alert alert-err">{error}</div>}
      {verify && (
        <div className={`alert ${verify.ok ? "alert-info" : "alert-err"}`}>
          {verify.ok ? `Chain intact: ${verify.entries} entries verified.` : `Chain broken at entry #${verify.broken_at} — history was altered.`}
        </div>
      )}
      <div className="card" style={{ padding: 0 }}>
        <table className="tbl">
          <thead>
            <tr><th>#</th><th>When</th><th>Who</th><th>Action</th><th>Target</th><th>Details</th></tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id}>
                <td className="small">{r.id}</td>
                <td className="small">{when(r.ts)}</td>
                <td>{r.actor}</td>
                <td><code>{r.action}</code></td>
                <td className="small">{r.target}</td>
                <td className="small muted" style={{ maxWidth: 380, wordBreak: "break-word" }}>{JSON.stringify(r.details)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
