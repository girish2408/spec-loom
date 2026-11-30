"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { useLang } from "@/lib/i18n";

type Pack = { id: string; name: string; version: string; rules: number; required: number;
  standards: { id: string; version: string }[]; applies_to: Record<string, string[]> };
type Row = { id: string; name: string; tier: string; supported: boolean; problems: string[]; kind: string;
  layers: Record<string, string> };
type Data = { practices: Pack[]; languages: string[]; matrix: Row[] };

/** What every generated product is checked against, and which stacks are supported at which tier. */
export default function PracticesPage() {
  const { t } = useLang();
  const [data, setData] = useState<Data | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api<Data>("/practices").then(setData).catch((e: Error) => setError(e.message));
  }, []);
  return (
    <div className="stack">
      <div className="page-head">
        <div>
          <h1>{t("Best practices")}</h1>
          <p>
            Each practice pack tells the agents how to build, and comes with checks. The <b>practices gate</b> runs
            every check before release: a failed <i>required</i> rule sends the work back to be fixed, and the score
            goes into the client sign-off pack. <b>What to do next:</b> choose a stack below that is <i>supported</i>,
            or add your own with <code>specloom stack draft</code>.
          </p>
        </div>
      </div>
      {error && <div className="alert alert-err">{error}</div>}
      <div className="card">
        <h2>Practice packs</h2>
        <table className="tbl">
          <thead><tr><th>Pack</th><th>Rules (required)</th><th>Standards followed</th><th>Applies to</th></tr></thead>
          <tbody>
            {data?.practices.map((p) => (
              <tr key={p.id}>
                <td><b>{p.name}</b><br /><span className="muted">{p.id} · v{p.version}</span></td>
                <td>{p.rules} ({p.required})</td>
                <td>{p.standards.map((s) => `${s.id} ${s.version}`).join(", ")}</td>
                <td>{Object.entries(p.applies_to).map(([k, v]) => `${k}: ${v.join(", ")}`).join(" · ") || "every product"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="card">
        <h2>{t("Supported stacks")}</h2>
        <p className="muted">Certified: a golden project passes the conformance gate every week. Community: full
          toolchain declared. Experimental: a draft or incomplete pack.</p>
        <table className="tbl">
          <thead><tr><th>Stack</th><th>Tier</th><th>Supported</th><th>Layers</th></tr></thead>
          <tbody>
            {data?.matrix.map((r) => (
              <tr key={r.id}>
                <td><b>{r.name}</b><br /><span className="muted">{r.id} · {r.kind}</span></td>
                <td><span className={`badge ${r.tier === "certified" ? "passed" : r.tier === "community" ? "running" : "pending"}`}>{r.tier}</span></td>
                <td>{r.supported ? "✅" : `❌ ${r.problems.slice(0, 2).join("; ")}`}</td>
                <td>{Object.entries(r.layers).map(([k, v]) => `${k}: ${v}`).join(" · ")}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {data && <p className="muted">Languages with packs: {data.languages.join(", ")}</p>}
      </div>
    </div>
  );
}
