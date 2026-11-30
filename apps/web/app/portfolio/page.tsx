"use client";

import { useEffect, useState } from "react";
import { api, money } from "@/lib/api";
import { useLang } from "@/lib/i18n";

type Dora = {
  deployments_per_week: number;
  lead_time_hours_median: number | null;
  change_failure_rate: number | null;
  time_to_restore_hours_median: number | null;
};
type Row = { product: string; path: string; runs: number; cost_usd: number; active: number; failed: number; dora: Dora };
type Portfolio = { window_days: number; total: { products: number; cost_usd: number; active_runs: number; deployments_per_week: number }; products: Row[] };

const dash = (v: number | null) => (v === null || v === undefined ? "—" : String(v));

/** Delivery leaders: every product with the four DORA keys (last 90 days) and what it cost. */
export default function PortfolioPage() {
  const { t } = useLang();
  const [data, setData] = useState<Portfolio | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api<Portfolio>("/portfolio").then(setData).catch((e: Error) => setError(e.message));
  }, []);
  return (
    <div className="stack">
      <div className="page-head">
        <div>
          <h1>{t("Portfolio and delivery metrics")}</h1>
          <p>
            The four DORA measures for every product over the last {data?.window_days ?? 90} days, from the ledger:
            how often it ships, how long a change takes from request to release, how often a change fails, and how
            fast it recovers. <b>What to do next:</b> open a product to see its change requests and quality.
          </p>
        </div>
      </div>
      {error && <div className="alert alert-err">{error}</div>}
      {data && (
        <div className="row">
          <div className="card"><b>{data.total.products}</b> products</div>
          <div className="card"><b>{money(data.total.cost_usd)}</b> spent</div>
          <div className="card"><b>{data.total.active_runs}</b> runs active</div>
          <div className="card"><b>{data.total.deployments_per_week}</b> deployments / week</div>
        </div>
      )}
      <div className="card">
        <table className="tbl">
          <thead>
            <tr>
              <th>{t("Product")}</th><th>{t("Runs")}</th><th>{t("Cost")}</th><th>{t("Deployments / week")}</th>
              <th>{t("Lead time (h)")}</th><th>{t("Change failure rate")}</th><th>{t("Time to restore (h)")}</th>
            </tr>
          </thead>
          <tbody>
            {data?.products.map((p) => (
              <tr key={p.path}>
                <td>{p.product}{p.active ? <span className="badge running" style={{ marginInlineStart: 6 }}>active</span> : null}</td>
                <td>{p.runs}</td>
                <td>{money(p.cost_usd)}</td>
                <td>{p.dora.deployments_per_week}</td>
                <td>{dash(p.dora.lead_time_hours_median)}</td>
                <td>{p.dora.change_failure_rate === null ? "—" : `${Math.round(p.dora.change_failure_rate * 100)}%`}</td>
                <td>{dash(p.dora.time_to_restore_hours_median)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {data && !data.products.length && <p className="muted">No products yet. Start one from “Start a project”.</p>}
      </div>
    </div>
  );
}
