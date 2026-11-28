"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api, DOOR_LABEL, money, Project, when } from "@/lib/api";

export default function Projects() {
  const [projects, setProjects] = useState<Project[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const load = () => api<Project[]>("/projects").then(setProjects).catch((e: Error) => setError(e.message));
    load();
    const t = setInterval(load, 4000);
    return () => clearInterval(t);
  }, []);

  return (
    <div>
      <div className="page-head">
        <div>
          <h1>Projects & runs</h1>
          <p>Every product SpecLoom has built, changed or adopted, with its runs. Click a run to open its live board.</p>
        </div>
        <Link className="btn btn-primary btn-lg" href="/new">
          Start a project →
        </Link>
      </div>
      {error && <div className="alert alert-err">{error}</div>}
      {projects && projects.length === 0 && (
        <div className="card empty">
          <h2>No projects yet</h2>
          <p>
            Start with <Link href="/new">a new idea</Link> using the Simulated harness to see the whole workflow, or read{" "}
            <Link href="/learn">the guide</Link>.
          </p>
        </div>
      )}
      {projects && projects.length > 0 && (
        <div className="card" style={{ padding: 0 }}>
          <table className="tbl">
            <thead>
              <tr>
                <th>Product</th>
                <th>Door</th>
                <th>Stack · guardrails</th>
                <th>Latest run</th>
                <th>Spend</th>
                <th>Created</th>
              </tr>
            </thead>
            <tbody>
              {projects.map((p) => {
                const run = p.runs?.[0];
                return (
                  <tr key={p.id}>
                    <td>
                      <b>{p.name}</b>
                      <div className="small muted">
                        <code>{p.workspace_path}</code>
                      </div>
                    </td>
                    <td>{DOOR_LABEL[p.door]}</td>
                    <td className="small">
                      {p.stack} · {p.guardrails}
                    </td>
                    <td>
                      {run ? (
                        <Link href={`/runs/${run.id}`}>
                          <span className={`badge ${run.status}`}>{run.status}</span> run #{run.id} →
                        </Link>
                      ) : (
                        "—"
                      )}
                    </td>
                    <td className="small">{run ? `${money(run.spent_usd)} / ${money(run.budget_usd)}` : "—"}</td>
                    <td className="small">{when(p.created_at)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
