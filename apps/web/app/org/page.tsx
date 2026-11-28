"use client";

import { useEffect, useState } from "react";
import { api, Packs } from "@/lib/api";

export default function Org() {
  const [packs, setPacks] = useState<Packs | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api<Packs>("/packs").then(setPacks).catch((e: Error) => setError(e.message));
  }, []);

  return (
    <div className="stack">
      <div className="page-head">
        <div>
          <h1>Org Profile & packs</h1>
          <p>
            How your company works, written down once. Agents read these rules; gates enforce them. Edit the YAML files
            in <code>packs/</code> — changes appear here after a refresh.
          </p>
        </div>
      </div>
      {error && <div className="alert alert-err">{error}</div>}
      {packs?.org_profiles.map((o) => (
        <div className="card" key={o.id}>
          <div className="row">
            <h2 style={{ margin: 0 }}>{o.name}</h2>
            <span className="badge">org-profiles/{o.id}.yaml</span>
          </div>
          <p className="muted">{o.description}</p>
          <div className="grid grid-2">
            <div>
              <h3>Approval chain</h3>
              <table className="tbl">
                <thead><tr><th>Gate</th><th>Approver</th><th>Required at</th></tr></thead>
                <tbody>
                  {Object.entries(o.approval_chain || {}).map(([gate, rule]) => (
                    <tr key={gate}>
                      <td>{gate.replace("_", " ")}</td>
                      <td>{rule.role === "none" ? <i>none</i> : rule.role}</td>
                      <td className="small">{rule.rule || (rule.required_at || []).join(", ")}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div>
              <h3>Standards & budgets</h3>
              <table className="tbl">
                <tbody>
                  <tr><th>Default stack</th><td>{o.default_stack}</td></tr>
                  <tr><th>Default guardrails</th><td>{o.default_guardrails}</td></tr>
                  <tr><th>Default autonomy</th><td>{o.default_autonomy}</td></tr>
                  {Object.entries(o.standards || {}).map(([k, v]) => (
                    <tr key={k}><th>{k.replaceAll("_", " ")}</th><td>{String(v)}</td></tr>
                  ))}
                  {Object.entries(o.budgets || {}).map(([k, v]) => (
                    <tr key={k}><th>{k.replaceAll("_", " ")}</th><td>${v}</td></tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      ))}
      <div className="grid grid-2" style={{ alignItems: "start" }}>
        <div className="card">
          <h2>Guardrail packs</h2>
          <table className="tbl">
            <tbody>
              {packs?.guardrails.map((g) => (
                <tr key={g.id}>
                  <td><b>{g.name}</b><div className="small muted">{g.description}</div></td>
                  <td className="small">v{g.version}{g.extends ? ` · extends ${g.extends}` : ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="card">
          <h2>Company standard stacks</h2>
          {packs?.stacks.map((s) => (
            <div key={s.id} style={{ marginBottom: "1rem" }}>
              <b>{s.name}</b>
              <div className="small muted">{s.description}</div>
              <table className="tbl" style={{ marginTop: "0.4rem" }}>
                <tbody>
                  {Object.entries(s.layers).map(([layer, v]) => (
                    <tr key={layer}><th style={{ width: 90 }}>{layer}</th><td className="small">{Object.values(v).join(" · ")}</td></tr>
                  ))}
                </tbody>
              </table>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
