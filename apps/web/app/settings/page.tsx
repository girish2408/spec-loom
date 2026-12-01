"use client";

import { useEffect, useState } from "react";
import { api, API_URL, ApiError, Me, Meta, TenantRow } from "@/lib/api";

type Token = { id: number; name: string; subject: string; roles: string[]; created_by: string; created_at: string; last_used_at: string | null; revoked: boolean };
const ROLES = ["viewer", "requester", "architect", "release-manager", "infra-team", "tech-lead", "product-owner", "admin", "platform-admin"];

/** Several companies on one install (SPECLOOM_TENANCY=multi): only platform admins see this. */
function Tenants() {
  const [rows, setRows] = useState<TenantRow[]>([]);
  const [form, setForm] = useState({ slug: "", name: "", budget: "", domains: "" });
  const [error, setError] = useState<string | null>(null);
  const load = () => api<TenantRow[]>("/tenants").then(setRows).catch((e: Error) => setError(e.message));
  useEffect(() => {
    load();
  }, []);
  async function create() {
    setError(null);
    try {
      await api("/tenants", {
        method: "POST",
        body: JSON.stringify({
          slug: form.slug,
          name: form.name,
          monthly_budget_usd: form.budget ? Number(form.budget) : null,
          email_domains: form.domains.split(",").map((d) => d.trim()).filter(Boolean),
        }),
      });
      setForm({ slug: "", name: "", budget: "", domains: "" });
      load();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    }
  }
  return (
    <div className="card stack">
      <h2>Organisations</h2>
      <p className="muted small">
        Each organisation has its own projects, product folder, keys, lessons, ledger, audit view and monthly budget.
        People join one through their token, or through single sign-on by email domain.
      </p>
      {error && <div className="alert alert-err">{error}</div>}
      <table className="tbl">
        <thead><tr><th>Id</th><th>Name</th><th>Email domains</th><th>Spent this month</th><th>Monthly budget</th></tr></thead>
        <tbody>
          {rows.map((t) => (
            <tr key={t.slug}>
              <td><code>{t.slug}</code></td>
              <td>{t.name}</td>
              <td className="small">{t.email_domains.join(", ") || "—"}</td>
              <td>${t.spent_this_month_usd.toFixed(2)}</td>
              <td>{t.monthly_budget_usd == null ? "no limit" : `$${t.monthly_budget_usd.toFixed(2)}`}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="grid grid-2">
        <label className="field"><span>Id</span><input type="text" value={form.slug} onChange={(e) => setForm({ ...form, slug: e.target.value.toLowerCase() })} placeholder="acme" /></label>
        <label className="field"><span>Name</span><input type="text" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="Acme Corp" /></label>
        <label className="field"><span>Monthly budget (USD, optional)</span><input type="text" value={form.budget} onChange={(e) => setForm({ ...form, budget: e.target.value })} placeholder="2000" /></label>
        <label className="field"><span>SSO email domains (comma separated)</span><input type="text" value={form.domains} onChange={(e) => setForm({ ...form, domains: e.target.value })} placeholder="acme.com" /></label>
      </div>
      <div><button className="btn btn-primary" onClick={create} disabled={form.slug.length < 3 || form.name.length < 2}>Add organisation</button></div>
    </div>
  );
}

type StoredKey = { name: string; hint: string; updated_by: string; updated_at: string };
const COMMON_KEYS = ["CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY", "CODEX_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY",
  "COPILOT_GITHUB_TOKEN", "CURSOR_API_KEY"];

/** Model and cloud keys typed here are sealed to the worker's public key: the API can store them, never read them. */
function Keys() {
  const [data, setData] = useState<{ stored: StoredKey[]; allowed: string[]; can_store: boolean; note: string | null } | null>(null);
  const [name, setName] = useState("ANTHROPIC_API_KEY");
  const [value, setValue] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = () => api<typeof data>("/settings/keys").then(setData).catch((e: Error) => setError(e.message));
  useEffect(() => {
    load();
  }, []);
  async function save() {
    setError(null);
    setMsg(null);
    try {
      await api(`/settings/keys/${encodeURIComponent(name)}`, { method: "PUT", body: JSON.stringify({ value }) });
      setValue("");
      setMsg(`${name} saved. The worker picks it up within about 10 seconds.`);
      load();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    }
  }
  async function remove(n: string) {
    setError(null);
    try {
      await api(`/settings/keys/${encodeURIComponent(n)}`, { method: "DELETE" });
      load();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    }
  }
  if (!data) return null;
  const others = data.allowed.filter((n) => !COMMON_KEYS.includes(n));
  return (
    <div className="card stack" id="keys">
      <h2>Keys</h2>
      <p className="muted small">
        Add your model key (and cloud deploy keys when you need them) here instead of editing files. Keys are encrypted
        to the worker&apos;s public key: the portal and API can save them but can never show or read them again. A key
        set in the worker&apos;s environment takes precedence.
      </p>
      {data.note && <div className="alert alert-warn small">{data.note}</div>}
      {error && <div className="alert alert-err">{error}</div>}
      {msg && <div className="alert alert-info small">{msg}</div>}
      <div className="grid grid-2">
        <label className="field">
          <span>Key</span>
          <select value={name} onChange={(e) => setName(e.target.value)}>
            <optgroup label="Models">
              {COMMON_KEYS.map((n) => <option key={n} value={n}>{n}</option>)}
            </optgroup>
            <optgroup label="Other model, cloud and deploy keys">
              {others.map((n) => <option key={n} value={n}>{n}</option>)}
            </optgroup>
          </select>
        </label>
        <label className="field">
          <span>Value</span>
          <input type="password" value={value} onChange={(e) => setValue(e.target.value)} placeholder="sk-ant-…" autoComplete="off" />
        </label>
      </div>
      <div><button className="btn btn-primary" onClick={save} disabled={!data.can_store || !value.trim()}>Save key</button></div>
      {data.stored.length > 0 && (
        <table className="tbl">
          <thead><tr><th>Key</th><th>Value</th><th>Set by</th><th>When</th><th /></tr></thead>
          <tbody>
            {data.stored.map((k) => (
              <tr key={k.name}>
                <td><code>{k.name}</code></td>
                <td className="muted">{k.hint}</td>
                <td className="small">{k.updated_by}</td>
                <td className="small muted">{new Date(k.updated_at).toLocaleString()}</td>
                <td><button className="btn btn-danger" onClick={() => remove(k.name)}>Remove</button></td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}

function Tokens() {
  const [tokens, setTokens] = useState<Token[]>([]);
  const [name, setName] = useState("");
  const [subject, setSubject] = useState("");
  const [roles, setRoles] = useState<string[]>(["viewer", "requester"]);
  const [tenant, setTenant] = useState("");
  const [created, setCreated] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = () => api<Token[]>("/auth/tokens").then(setTokens).catch((e: Error) => setError(e.message));
  useEffect(() => {
    load();
  }, []);
  async function create() {
    setError(null);
    try {
      const res = await api<{ token: string }>("/auth/tokens", { method: "POST", body: JSON.stringify({ name, subject, roles, tenant: tenant || null }) });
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
        <label className="field"><span>Organisation (multi-company installs; empty = yours)</span><input type="text" value={tenant} onChange={(e) => setTenant(e.target.value.toLowerCase())} placeholder="acme" /></label>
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
                {meta.sandbox.secure && (
                  <tr>
                    <th>Sandbox engine</th>
                    <td>
                      <span className={`badge ${meta.sandbox.engine === "isolated" ? "passed" : "waiting"}`}>{meta.sandbox.engine}</span>{" "}
                      <span className="small muted">
                        {meta.sandbox.engine === "isolated"
                          ? "SpecLoom's own Docker engine — this machine's Docker is not reachable from SpecLoom"
                          : "this machine's Docker (normal for a personal pip install; use docker compose for isolation)"}
                        {" · runtime "}{meta.sandbox.runtime}{" · image "}{meta.sandbox.image_status}
                      </span>
                    </td>
                  </tr>
                )}
                <tr><th>Task sandbox</th><td><span className={`badge ${meta.sandbox.secure ? "passed" : "failed"}`}>{meta.sandbox.mode}</span> <span className="small muted">{meta.sandbox.secure ? "each task runs in its own locked-down container with only the credentials it needs" : "tasks run as processes on the worker — development only"}</span></td></tr>
                <tr><th>Worker</th><td><span className={`badge ${meta.worker_online ? "passed" : "failed"}`}>{meta.worker_online ? `${meta.workers_online ?? 1} online` : "offline"}</span> <span className="small muted">{meta.embedded_worker ? "embedded in the API (one process)" : "separate process; the API holds no credentials. Runs move to another worker if one stops."}</span></td></tr>
                <tr><th>Notifications</th><td>{meta.webhook ? <span className="badge passed">webhook on</span> : <span className="badge">off</span>} <span className="small muted">SPECLOOM_WEBHOOK_URL (Teams / Slack)</span></td></tr>
              </tbody>
            </table>
          </div>
          {me?.tenancy === "multi" && me.platform_admin && <Tenants />}
          {me?.roles.includes("admin") && <Keys />}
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
            <h2>Coding agents and how to sign in</h2>
            <p className="muted small">
              Any one sign-in per agent is enough. <b>Token</b> options (a key or token added under Keys above) work
              everywhere, including the Docker sandbox. <b>Sign-in on this computer</b> options reuse the agent&apos;s
              own login (for example your Claude, ChatGPT, Google, GitHub or Cursor account) when agents run as local
              processes on the same machine.
            </p>
            <table className="tbl">
              <thead>
                <tr><th>Agent</th><th>Status</th><th>Sign-in options</th></tr>
              </thead>
              <tbody>
                {meta.harnesses.map((h) => (
                  <tr key={h.id}>
                    <td>
                      <b>{h.label}</b>
                      <div className="small muted"><code>{h.id}</code>{h.experimental ? " · experimental adapter" : ""}</div>
                    </td>
                    <td><span className={`badge ${h.available ? "passed" : "failed"}`}>{h.available ? "ready" : "not ready"}</span></td>
                    <td className="small">
                      {(h.signin ?? []).length === 0 ? h.note : (
                        <ul style={{ margin: 0, paddingInlineStart: "1.1rem" }}>
                          {(h.signin ?? []).map((m) => (
                            <li key={m.id}>
                              {m.ready ? "✅" : "▫️"} <b>{m.label}</b>{" "}
                              <span className="muted">({m.kind === "token" ? "token" : "sign-in on this computer"}; {m.billing})</span>
                              <br />
                              {m.ready ? m.note : m.how}
                            </li>
                          ))}
                        </ul>
                      )}
                    </td>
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
