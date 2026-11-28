export const API_URL = (process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000").replace(/\/$/, "");

export type Harness = { id: string; label: string; available: boolean; note: string };
export type Meta = {
  version: string;
  workspace_root: string;
  sources_root: string | null;
  max_parallel: number;
  harnesses: Harness[];
  clouds: CloudReady[];
};
export type CloudReady = {
  id: string;
  name: string;
  ready: boolean;
  missing_env: string[];
  missing_cli: string[];
  note: string;
  default_region: string;
};
export type Deployment = {
  deployed: boolean;
  urls?: Record<string, string>;
  resources?: string[];
  mobile_builds?: string[];
  simulated?: boolean;
};
export type Stack = { id: string; name: string; description: string; layers: Record<string, Record<string, string>> };
export type Guardrail = {
  id: string;
  name: string;
  description: string;
  version?: string;
  extends?: string;
  cost?: { project_budget_usd?: number };
};
export type OrgProfile = {
  id: string;
  name: string;
  description: string;
  default_stack: string;
  default_guardrails: string;
  default_autonomy: string;
  approval_chain: Record<string, { role: string; required_at?: string[]; rule?: string }>;
  standards: Record<string, string | number>;
  budgets: Record<string, number>;
};
export type Packs = { stacks: Stack[]; guardrails: Guardrail[]; org_profiles: OrgProfile[] };

export type NodeStatus = "pending" | "running" | "waiting" | "passed" | "failed" | "skipped";
export type RunNode = {
  key: string;
  title: string;
  wave: number;
  lane: string;
  role: string;
  handler: "agent" | "gate" | "approval";
  tier: string;
  approver: string | null;
  required: boolean;
  depends_on: string[];
  owns: string[];
  status: NodeStatus;
  attempts: number;
  cost_usd: number;
  summary: string;
  task_no: string | null;
  task_loops: number;
  gate_loops: number;
  started_at: string | null;
  finished_at: string | null;
};
export type Run = {
  id: number;
  project_id: number;
  status: string;
  harness: string;
  autonomy: string;
  budget_usd: number;
  spent_usd: number;
  max_parallel: number;
  branch: string | null;
  error: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  active?: boolean;
};
export type Project = {
  id: number;
  name: string;
  door: "new" | "change" | "adopt";
  workspace_path: string;
  source: string | null;
  stack: string;
  guardrails: string;
  org_profile: string;
  intake: Record<string, unknown>;
  created_at: string;
  runs?: Run[];
};
export type Approval = {
  id: number;
  node_key: string;
  title: string;
  approver_role: string;
  status: "pending" | "approved" | "rejected";
  comment: string | null;
};
export type RunDetail = { run: Run; project: Project; nodes: RunNode[]; approvals: Approval[] };
export type LogEvent = { seq: number; node_key: string | null; level: string; message: string; created_at: string };

export class ApiError extends Error {}

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_URL}${path}`, {
      ...init,
      headers: { "Content-Type": "application/json", ...(init?.headers || {}) },
      cache: "no-store",
    });
  } catch {
    throw new ApiError(`Cannot reach the SpecLoom API at ${API_URL}. Is it running?`);
  }
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {
      /* not json */
    }
    throw new ApiError(detail);
  }
  const type = res.headers.get("content-type") || "";
  return (type.includes("application/json") ? res.json() : res.text()) as Promise<T>;
}

export const DOOR_LABEL: Record<string, string> = {
  new: "New idea",
  change: "Change request",
  adopt: "Adopt existing app",
};

export function money(n: number): string {
  return `$${n.toFixed(2)}`;
}

export function when(iso: string | null): string {
  if (!iso) return "—";
  return new Date(iso).toLocaleString();
}
