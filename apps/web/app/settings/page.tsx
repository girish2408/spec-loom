"use client";

import { useEffect, useState } from "react";
import { api, API_URL, Meta } from "@/lib/api";

export default function Settings() {
  const [meta, setMeta] = useState<Meta | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api<Meta>("/meta").then(setMeta).catch((e: Error) => setError(e.message));
  }, []);

  return (
    <div className="stack">
      <div className="page-head">
        <div>
          <h1>Settings</h1>
          <p>
            Read-only view of how this SpecLoom installation is configured. An admin changes these in the{" "}
            <code>.env</code> file and restarts SpecLoom — secrets are never entered in the browser.
          </p>
        </div>
      </div>
      {error && <div className="alert alert-err">{error}</div>}
      {meta && (
        <>
          <div className="card">
            <h2>Installation</h2>
            <table className="tbl">
              <tbody>
                <tr><th>Version</th><td>{meta.version}</td></tr>
                <tr><th>API</th><td><code>{API_URL}</code></td></tr>
                <tr><th>Workspace (products are created here)</th><td><code>{meta.workspace_root}</code><div className="small muted">Host folder: <code>SPECLOOM_WORKSPACE_HOST</code> in .env</div></td></tr>
                <tr><th>Sources (existing apps to adopt)</th><td>{meta.sources_root ? <code>{meta.sources_root}</code> : <span className="muted">Not configured — use Git URLs, or set SPECLOOM_SOURCES_HOST</span>}</td></tr>
                <tr><th>Max parallel tasks</th><td>{meta.max_parallel} <span className="small muted">(SPECLOOM_MAX_PARALLEL)</span></td></tr>
              </tbody>
            </table>
          </div>
          <div className="card">
            <h2>Deployment targets</h2>
            <p className="muted small">A target must be ready before a real (non-simulated) run can deploy to it.</p>
            <table className="tbl">
              <thead>
                <tr><th>Target</th><th>Status</th><th>What is missing</th></tr>
              </thead>
              <tbody>
                {meta.clouds.map((c) => (
                  <tr key={c.id}>
                    <td><b>{c.name}</b><div className="small muted">default region {c.default_region}</div></td>
                    <td><span className={`badge ${c.ready ? "passed" : "failed"}`}>{c.ready ? "ready" : "not ready"}</span></td>
                    <td className="small">
                      {c.ready ? "—" : (
                        <>
                          {c.missing_env.length > 0 && <div>Set in .env: <code>{c.missing_env.join(", ")}</code></div>}
                          {c.missing_cli.length > 0 && <div>Install CLI in the API image: <code>{c.missing_cli.join(", ")}</code></div>}
                        </>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="card">
            <h2>AI harnesses</h2>
            <table className="tbl">
              <thead>
                <tr><th>Harness</th><th>Status</th><th>Notes</th></tr>
              </thead>
              <tbody>
                {meta.harnesses.map((h) => (
                  <tr key={h.id}>
                    <td><b>{h.label}</b><div className="small muted"><code>{h.id}</code></div></td>
                    <td><span className={`badge ${h.available ? "passed" : "failed"}`}>{h.available ? "ready" : "not ready"}</span></td>
                    <td className="small">{h.note}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </div>
  );
}
