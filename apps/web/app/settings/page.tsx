"use client";

import { useEffect, useState } from "react";
import { api, API_URL, ApiError, Me, Meta } from "@/lib/api";

type Token = { id: number; name: string; subject: string; roles: string[]; created_by: string; created_at: string; last_used_at: string | null; revoked: boolean };
const ROLES = ["viewer", "requester", "architect", "release-manager", "infra-team", "tech-lead", "product-owner", "admin"];

function Tokens() {
  const [tokens, setTokens] = useState<Token[]>([]);
  const [name, setName] = useState("");
  const [subject, setSubject] = useState("");
  const [roles, setRoles] = useState<string[]>(["viewer", "requester"]);
  const [created, setCreated] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = () => api<Token[]>("/auth/tokens").then(setTokens).catch((e: Error) => setError(e.message));
  useEffect(() => {
    load();
  }, []);
  async function create() {
    setError(null);
    try {
      const res = await api<{ token: string }>("/auth/tokens", { method: "POST", body: JSON.stringify({ name, subject, roles }) });
      setCreated(res.token);
      setName("");
      setSubject("");
      load();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    }
  }
  return (
    <div className="card stack">
      <h2>Access tokens</h2>
      <p className="muted small">For SPECLOOM_AUTH=token. Each person gets a token with the roles they need. Tokens are stored only as hashes.</p>
      {error && <div className="alert alert-err">{error}</div>}
      {created && (
        <div className="alert alert-warn">
          Copy this token now — it is shown only once: <code>{created}</code>
        </div>
      )}
      <div className="grid grid-2">
        <label className="field"><span>Name</span><input type="text" value={name} onChange={(e) => setName(e.target.value)} placeholder="Sara laptop" /></label>
        <label className="field"><span>Person (email)</span><input type="text" value={subject} onChange={(e) => setSubject(e.target.value)} placeholder="sara@company.com" /></label>
      </div>
      <div className="choices">
        {ROLES.map((r) => (
          <button key={r} className={`choice ${roles.includes(r) ? "on" : ""}`} onClick={() => setRoles(roles.includes(r) ? roles.filter((x) => x !== r) : [...roles, r])}>
            {roles.includes(r) ? "☑" : "☐"} {r}
          </button>
        ))}
      </div>
      <div><button className="btn btn-primary" onClick={create} disabled={name.length < 2 || subject.length < 2 || !roles.length}>Create token</button></div>
      <table className="tbl">
        <thead><tr><th>Name</th><th>Person</th><th>Roles</th><th>Last used</th><th /></tr></thead>
        <tbody>
          {tokens.map((t) => (
            <tr key={t.id}>
              <td>{t.name}</td>
              <td>{t.subject}</td>
              <td className="small">{t.roles.join(", ")}</td>
              <td className="small">{t.last_used_at ? new Date(t.last_used_at).toLocaleString() : "never"}</td>
              <td>{t.revoked ? <span className="badge failed">revoked</span> : <button className="btn btn-danger" onClick={() => api(`/auth/tokens/${t.id}/revoke`, { method: "POST" }).then(load)}>Revoke</button>}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export default function Settings() {
  const [meta, setMeta] = useState<Meta | null>(null);
  const [me, setMe] = useState<Me | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api<Meta>("/meta").then(setMeta).catch((e: Error) => setError(e.message));
    api<Me>("/auth/me").then(setMe).catch(() => undefined);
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
            <h2>Security posture</h2>
            <table className="tbl">
              <tbody>
                <tr><th>Sign-in</th><td><span className={`badge ${meta.auth_mode === "none" ? "failed" : "passed"}`}>{meta.auth_mode}</span> <span className="small muted">none = development · token = access tokens · proxy = company SSO</span></td></tr>
                <tr><th>Task sandbox</th><td><span className={`badge ${meta.sandbox.secure ? "passed" : "failed"}`}>{meta.sandbox.mode}</span> <span className="small muted">{meta.sandbox.secure ? "each task runs in its own locked-down container with only the credentials it needs" : "tasks run as processes on the worker — development only"}</span></td></tr>
                <tr><th>Worker</th><td><span className={`badge ${meta.worker_online ? "passed" : "failed"}`}>{meta.worker_online ? "online" : "offline"}</span> <span className="small muted">{meta.embedded_worker ? "embedded in the API (development)" : "separate process; the API holds no credentials"}</span></td></tr>
                <tr><th>Notifications</th><td>{meta.webhook ? <span className="badge passed">webhook on</span> : <span className="badge">off</span>} <span className="small muted">SPECLOOM_WEBHOOK_URL (Teams / Slack)</span></td></tr>
              </tbody>
            </table>
          </div>
          {me?.roles.includes("admin") && meta.auth_mode === "token" && <Tokens />}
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
                          {c.missing_cli.length > 0 && <div>Install the CLI in the sandbox image (INSTALL_*_CLI) or on the worker: <code>{c.missing_cli.join(", ")}</code></div>}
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
