"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { api, ApiError, Deployment } from "@/lib/api";

/** Live product per environment, with rollback and destroy (release-manager / admin). */
export default function DeploymentPanel({ runId, deployment }: { runId: number; deployment: Deployment }) {
  const router = useRouter();
  const [tag, setTag] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);
  const envs = Object.entries(deployment.environments);
  if (!envs.length) return null;

  async function ops(op: "rollback" | "destroy", environment: string) {
    setError(null);
    const body = op === "rollback" ? { op, environment, tag: tag[environment] || deployment.releases[1] || deployment.releases[0] } : { op, environment };
    const msg =
      op === "destroy"
        ? `Destroy every resource of '${environment}'? This cannot be undone.`
        : `Roll '${environment}' back to ${body.tag}?`;
    if (!window.confirm(msg)) return;
    try {
      const res = await api<{ run_id: number }>(`/runs/${runId}/ops`, { method: "POST", body: JSON.stringify(body) });
      router.push(`/runs/${res.run_id}`);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    }
  }

  return (
    <div className="card" style={{ borderColor: "#b7dfc3" }}>
      <h2>🚀 Live product</h2>
      {error && <div className="alert alert-err" style={{ marginBottom: "0.5rem" }}>{error}</div>}
      <table className="tbl">
        <thead>
          <tr><th>Environment</th><th>Links</th><th>Release</th><th>Operations</th></tr>
        </thead>
        <tbody>
          {envs.map(([name, env]) => (
            <tr key={name}>
              <td>
                <b>{name}</b>
                {env.simulated && <div><span className="badge waiting">simulated</span></div>}
                {env.destroyed && <div><span className="badge failed">destroyed</span></div>}
              </td>
              <td className="small">
                {Object.entries(env.urls).map(([k, url]) => (
                  <div key={k}>
                    {k.replace("_url", "")}: {env.simulated ? <code>{url}</code> : <a href={url} target="_blank" rel="noreferrer">{url}</a>}
                  </div>
                ))}
                {env.mobile_builds.map((u) => (
                  <div key={u}>mobile build: <a href={u} target="_blank" rel="noreferrer">{u}</a></div>
                ))}
                {env.resources.length > 0 && <div className="muted">{env.resources.join(" · ")}</div>}
              </td>
              <td>{env.release || "—"}</td>
              <td>
                <div className="row">
                  <select value={tag[name] || ""} onChange={(e) => setTag((t) => ({ ...t, [name]: e.target.value }))} style={{ maxWidth: 120 }}>
                    <option value="">release…</option>
                    {deployment.releases.map((r) => (
                      <option key={r}>{r}</option>
                    ))}
                  </select>
                  <button className="btn" onClick={() => ops("rollback", name)} disabled={!deployment.releases.length}>↶ Roll back</button>
                  <button className="btn btn-danger" onClick={() => ops("destroy", name)} disabled={env.destroyed}>Destroy</button>
                </div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="small muted" style={{ margin: "0.5rem 0 0" }}>
        Roll back and destroy start an audited operations run and need the release-manager or admin role.
      </p>
    </div>
  );
}
