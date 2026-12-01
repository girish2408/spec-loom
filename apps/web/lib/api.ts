export const API_URL = (process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000").replace(/\/$/, "");

export type SignInMethod = { id: string; label: string; kind: "token" | "login"; ready: boolean; note: string; how: string;
  billing: string; env: string[]; works_in_docker: boolean };
export type Harness = { id: string; label: string; available: boolean; note: string; experimental?: boolean;
  signin?: SignInMethod[] };
export type Meta = {
  version: string;
  workspace_root: string;
  sources_root: string | null;
  max_parallel: number;
  auth_mode: "none" | "token" | "proxy";
  embedded_worker: boolean;
  worker_online: boolean;
  workers_online?: number;
  tenancy?: "single" | "multi";
  sandbox: { mode: string; secure: boolean; image?: string; engine?: string; runtime?: string; image_status?: string };
  webhook: boolean;
  harnesses: Harness[];
  clouds: CloudReady[];
};
export type Me = {
  subject: string;
  roles: string[];
  mode: string;
  tenant?: string;
  tenant_name?: string | null;
  tenancy?: "single" | "multi";
  platform_admin?: boolean;
};
export type TenantRow = {
  slug: string;
  name: string;
  org_profile: string;
  monthly_budget_usd: number | null;
  email_domains: string[];
  spent_this_month_usd: number;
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
export type EnvDeployment = {
  urls: Record<string, string>;
  resources: string[];
  mobile_builds: string[];
  release: string | null;
  destroyed: boolean;
  simulated: boolean;
};
export type Deployment = { deployed: boolean; environments: Record<string, EnvDeployment>; releases: string[] };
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
  playbook: string | null;
  playbook_source: string | null;
  done_when: string[];
  instructions: string;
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
  kind?: "delivery" | "ops";
  cost_estimated?: boolean;
  created_by?: string | null;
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
export type Evidence = {
  base?: string | null;
  head?: string;
  files?: { file: string; added: string; removed: string }[];
  spec_files?: string[];
  gates?: Record<string, string>;
  spent_usd?: number;
  review_guide?: ReviewGuide;
};
export type ReviewGuide = { id: string; title: string; checklist: string[]; read: string[]; note: string; source: string };
export type LibDoc = { id: string; title: string; file: string; source: string; body: string; meta: Record<string, unknown> };
export type PlaybookLibrary = { playbooks: LibDoc[]; templates: LibDoc[]; roles: LibDoc[]; review_guides: LibDoc[] };
export type Approval = {
  id: number;
  node_key: string;
  title: string;
  approver_role: string;
  status: "pending" | "approved" | "changes_requested" | "rejected";
  comment: string | null;
  round: number;
  decided_by: string | null;
  evidence: Evidence;
};
export type RunDetail = { run: Run; project: Project; nodes: RunNode[]; approvals: Approval[] };
export type LogEvent = { seq: number; node_key: string | null; level: string; message: string; created_at: string };

export class ApiError extends Error {
  status?: number;
}

const TOKEN_KEY = "specloom.token";

export function getToken(): string | null {
  if (typeof window === "undefined") return null;
  try {
    return window.sessionStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

export function setToken(token: string | null) {
  try {
    if (token) window.sessionStorage.setItem(TOKEN_KEY, token);
    else window.sessionStorage.removeItem(TOKEN_KEY);
  } catch {
    /* storage unavailable: token lives only for this page */
  }
}

export function authHeaders(): Record<string, string> {
  const token = getToken();
  return token ? { Authorization: `Bearer ${token}` } : {};
}

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_URL}${path}`, {
      ...init,
      credentials: "include",
      headers: { "Content-Type": "application/json", ...authHeaders(), ...(init?.headers || {}) },
      cache: "no-store",
    });
  } catch {
    throw new ApiError(`Cannot reach the SpecLoom API at ${API_URL}. Is it running?`);
  }
  if (res.status === 401 && typeof window !== "undefined" && !window.location.pathname.startsWith("/signin")) {
    window.location.href = `/signin?next=${encodeURIComponent(window.location.pathname)}`;
  }
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {
      /* not json */
    }
    const err = new ApiError(detail);
    err.status = res.status;
    throw err;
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

/** Server-sent events over fetch, so the Authorization header can be sent (EventSource cannot). */
export function streamEvents(path: string, onEvent: (data: string) => void): () => void {
  const controller = new AbortController();
  (async () => {
    while (!controller.signal.aborted) {
      try {
        const res = await fetch(`${API_URL}${path}`, {
          headers: authHeaders(),
          credentials: "include",
          signal: controller.signal,
        });
        if (!res.ok || !res.body) throw new Error(String(res.status));
        const reader = res.body.getReader();
        const decoder = new TextDecoder();
        let buffer = "";
        for (;;) {
          const { value, done } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true }).replace(/\r\n?/g, "\n");
          let idx;
          while ((idx = buffer.indexOf("\n\n")) >= 0) {
            const chunk = buffer.slice(0, idx);
            buffer = buffer.slice(idx + 2);
            const isLog = chunk.split("\n").some((l) => l.startsWith("event: log"));
            const data = chunk
              .split("\n")
              .filter((l) => l.startsWith("data:"))
              .map((l) => l.slice(5).trim())
              .join("\n");
            if (isLog && data) onEvent(data);
          }
        }
      } catch {
        if (controller.signal.aborted) return;
      }
      await new Promise((r) => setTimeout(r, 2000));
    }
  })();
  return () => controller.abort();
}

// ---- governance (docs/specs/governance.md)
export type LedgerRow = {
  seq: number;
  ref: string;
  kind: string;
  title: string;
  status: string | null;
  detail: Record<string, unknown>;
  actor: string;
  run_id: number | null;
  created_at: string;
  hash: string;
};
export type ChangeRequest = {
  ref: string;
  title: string;
  status: string;
  detail: { change_type?: string; description?: string };
  raised_by: string;
  raised_at: string;
  run_id?: number | null;
  history: { status: string; actor: string; at: string }[];
};
export type Ledger = {
  product: string;
  verify: { ok: boolean; entries: number; broken_at: number | null };
  entries: LedgerRow[];
  change_requests: ChangeRequest[];
};
export type GovProduct = { product: string; name: string; entries: number; open_change_requests: number; last_at?: string };
export type LessonRow = {
  id: number;
  ref: string;
  org_profile: string;
  source: string;
  title: string;
  guidance: string;
  evidence: { run_id?: number; product?: string; at?: string; text?: string }[];
  playbooks: string[];
  scope: Record<string, string>;
  status: "proposed" | "active" | "retired";
  occurrences: number;
  times_applied: number;
  recurrences: number;
  origin_product: string;
  decided_by: string | null;
  created_at: string;
  updated_at: string;
};

export type PackFreshness = {
  id: string;
  version: string;
  reviewed: string | null;
  review_every_days: number;
  due: string | null;
  overdue: boolean;
  path: string;
  standards: string[];
};
export type Proposal = {
  id: number;
  kind: string;
  title: string;
  rationale: string;
  change: string;
  targets: string[];
  evidence: Record<string, unknown>;
  weight: number;
  status: "open" | "accepted" | "rejected" | "done";
  decided_by: string | null;
  note: string | null;
  updated_at: string;
};
export type GateStat = { runs: number; failed_first: number; loops: number; rate: number; playbooks: Record<string, number> };
export type FrameworkHealth = {
  freshness: {
    today: string;
    packs: PackFreshness[];
    standards: {
      checked: string | null;
      due: string | null;
      overdue: boolean;
      items: { id: string; name: string; current: string; source: string }[];
      tools: { id: string; repo: string; arg?: string; pinned_in?: string; image?: string }[];
    };
  };
  gates: Record<string, GateStat>;
  proposals: Proposal[];
};
