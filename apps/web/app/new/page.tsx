"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { api, ApiError, Meta, Packs } from "@/lib/api";

type Door = "new" | "change" | "adopt";
type Question = { topic: string; question: string; assumption: string };
type LessonHint = { ref: string; title: string; playbooks: string[] };
type OpenCr = { ref: string; title: string; status: string; detail: { change_type?: string; description?: string } };

const DOORS: { id: Door; icon: string; title: string; text: string }[] = [
  { id: "new", icon: "💡", title: "New idea", text: "Build a new product from a description." },
  { id: "change", icon: "🛠", title: "Change request", text: "Fix a bug or add a feature to a SpecLoom product." },
  { id: "adopt", icon: "🏢", title: "Adopt existing app", text: "Bring any app up to your company standards." },
];
const PLATFORMS = [
  ["web", "Web app"],
  ["ios", "iOS"],
  ["android", "Android"],
  ["api", "API only"],
  ["desktop", "Desktop"],
] as const;
const LANES = ["backend", "web", "mobile", "infra"];
const CLOUD_ICON: Record<string, string> = { local: "💻", railway: "🚄", azure: "🔷", aws: "🟧", gcp: "🟦" };
const AUTONOMY = [
  ["L0", "Sign off every task"],
  ["L1", "Approve every wave"],
  ["L2", "Approve spec + release"],
  ["L3", "No approvals"],
] as const;

const PORTABLE_CLOUDS = ["railway", "azure", "aws", "gcp"];
const PRACTICE_OPTIONS: [string, string][] = [
  ["public", "Public website (SEO, WAF)"], ["pwa", "Works offline in the browser (PWA)"], ["offline", "Offline-first mobile"],
  ["events", "Events / messaging"], ["ai", "AI features (LLM / RAG)"], ["pii", "Personal or sensitive data"],
  ["payments", "Payments"], ["multi-tenant", "Many customer organisations (multi-tenant)"], ["feature-flags", "Feature flags"],
  ["gitops", "GitOps (Argo CD / Flux)"], ["chaos", "Fault-injection tests"], ["graphql", "GraphQL API"], ["grpc", "gRPC services"],
];

export default function NewProject() {
  const router = useRouter();
  const [step, setStep] = useState(1);
  const [meta, setMeta] = useState<Meta | null>(null);
  const [packs, setPacks] = useState<Packs | null>(null);
  const [products, setProducts] = useState<{ name: string; version: string }[]>([]);
  const [sources, setSources] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [questions, setQuestions] = useState<Question[] | null>(null);
  const [busy, setBusy] = useState(false);

  const [door, setDoor] = useState<Door>("new");
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [platforms, setPlatforms] = useState<string[]>(["web", "api"]);
  const [practiceOptions, setPracticeOptions] = useState<string[]>([]);
  const [referenceUrls, setReferenceUrls] = useState("");
  const [referencePermission, setReferencePermission] = useState(false);
  const [referenceCheck, setReferenceCheck] = useState<"enforce" | "report">("enforce");
  const refList = referenceUrls.split(/\s+/).map((u) => u.trim()).filter(Boolean);
  const [featuresText, setFeaturesText] = useState("");
  const [stack, setStack] = useState("standard");
  const [guardrails, setGuardrails] = useState("default-secure");
  const [orgProfile, setOrgProfile] = useState("default");
  const [autonomy, setAutonomy] = useState("L2");
  const [harness, setHarness] = useState("simulated");
  const [budget, setBudget] = useState(300);
  const [deployTarget, setDeployTarget] = useState("local");
  const [region, setRegion] = useState("");
  const [guidelines, setGuidelines] = useState("");
  const [guidelinesName, setGuidelinesName] = useState<string | null>(null);
  const [target, setTarget] = useState("");
  const [targetMode, setTargetMode] = useState<"workspace" | "git">("workspace");
  const [changeType, setChangeType] = useState<"bug" | "feature" | "replatform">("bug");
  const [lanes, setLanes] = useState<string[]>([]);
  const [sourceMode, setSourceMode] = useState<"folder" | "git">("folder");
  const [sourcePath, setSourcePath] = useState("");
  const [sourceGit, setSourceGit] = useState("");
  const [crRef, setCrRef] = useState("");
  const [cloudLater, setCloudLater] = useState(false);
  const [candidates, setCandidates] = useState<string[]>([]);
  const [openCrs, setOpenCrs] = useState<OpenCr[]>([]);
  const [lessons, setLessons] = useState<LessonHint[]>([]);

  useEffect(() => {
    // deep link from the Governance page: /new?door=change&target=<product>&cr=CR-002
    const q = new URLSearchParams(window.location.search);
    if (q.get("door") === "change") setDoor("change");
    if (q.get("target")) setTarget(q.get("target") || "");
    if (q.get("cr")) setCrRef(q.get("cr") || "");
  }, []);

  useEffect(() => {
    if (door !== "change" || targetMode !== "workspace" || !target) {
      setOpenCrs([]);
      return;
    }
    api<{ change_requests: OpenCr[] }>(`/governance/ledger?product=${encodeURIComponent(target)}`)
      .then((l) => setOpenCrs(l.change_requests.filter((c) => ["proposed", "failed", "cancelled"].includes(c.status))))
      .catch(() => setOpenCrs([]));
  }, [door, target, targetMode]);

  useEffect(() => {
    const cr = openCrs.find((c) => c.ref === crRef);
    if (!cr) return;
    setName((n) => n || cr.title);
    setDescription((d) => d || cr.detail.description || "");
    if (cr.detail.change_type === "bug" || cr.detail.change_type === "feature" || cr.detail.change_type === "replatform")
      setChangeType(cr.detail.change_type);
  }, [crRef, openCrs]);

  useEffect(() => {
    Promise.all([api<Meta>("/meta"), api<Packs>("/packs"), api<{ products: typeof products; sources: string[] }>("/workspace")])
      .then(([m, p, w]) => {
        setMeta(m);
        setPacks(p);
        setProducts(w.products);
        setSources(w.sources);
        const org = p.org_profiles[0];
        if (org) {
          setOrgProfile(org.id);
          setStack(org.default_stack);
          setGuardrails(org.default_guardrails);
          setAutonomy(org.default_autonomy || "L2");
        }
      })
      .catch((e: Error) => setError(e.message));
  }, []);

  const features = useMemo(
    () => featuresText.split("\n").map((f) => f.trim()).filter(Boolean),
    [featuresText],
  );

  const payload = () => ({
    door,
    name: name.trim(),
    description: description.trim(),
    platforms,
    features,
    stack,
    guardrails,
    org_profile: orgProfile,
    autonomy,
    harness,
    budget_usd: budget,
    deploy_target: deployTarget,
    practice_options: practiceOptions,
    reference_urls: refList,
    reference_permission: referencePermission,
    reference_check: referenceCheck,
    region: region.trim() || null,
    guidelines_text: guidelines,
    guidelines_name: guidelinesName,
    ...(door !== "change" && deployTarget === "local" && cloudLater
      ? { cloud_decision: "deferred", cloud_candidates: candidates }
      : {}),
    ...(door === "change"
      ? { target_product: target.trim(), change_type: changeType, affected_lanes: lanes, cr_ref: crRef || null }
      : {}),
    ...(door === "adopt"
      ? sourceMode === "folder"
        ? { source_path: sourcePath }
        : { source_git_url: sourceGit.trim() }
      : {}),
  });

  async function toReview() {
    setError(null);
    setBusy(true);
    try {
      const res = await api<{ questions: Question[]; lessons?: LessonHint[] }>("/intake/review", { method: "POST", body: JSON.stringify(payload()) });
      setQuestions(res.questions);
      setLessons(res.lessons || []);
      setStep(3);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function launch() {
    setError(null);
    setBusy(true);
    try {
      const res = await api<{ run_id: number }>("/projects", { method: "POST", body: JSON.stringify(payload()) });
      router.push(`/runs/${res.run_id}`);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
      setBusy(false);
    }
  }

  const toggle = (list: string[], set: (v: string[]) => void, v: string) =>
    set(list.includes(v) ? list.filter((x) => x !== v) : [...list, v]);

  const selectedHarness = meta?.harnesses.find((h) => h.id === harness);
  const cloud = meta?.clouds.find((c) => c.id === deployTarget);

  function onGuidelinesFile(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    if (file.size > 60000) {
      setError("Guidelines file is larger than 60 KB. Paste the relevant sections instead.");
      return;
    }
    file.text().then((text) => {
      setGuidelines(text);
      setGuidelinesName(file.name);
    });
    e.target.value = "";
  }
  const org = packs?.org_profiles.find((o) => o.id === orgProfile);
  const caps = [
    budget,
    door === "change" ? org?.budgets?.per_change_usd : org?.budgets?.per_project_usd,
    packs?.guardrails.find((g) => g.id === guardrails)?.cost?.project_budget_usd,
  ].filter(
    (x): x is number => typeof x === "number",
  );

  return (
    <div>
      <div className="page-head">
        <div>
          <h1>Start a project</h1>
          <p>Three short steps. Nothing runs until you press Start on the live board.</p>
        </div>
        <Link className="btn" href="/learn">
          📘 Guide
        </Link>
      </div>

      <div className="steps" aria-label="Progress">
        {["1 · Choose a door", "2 · Details", "3 · Review & launch"].map((label, i) => (
          <div key={label} className={`step ${step === i + 1 ? "on" : step > i + 1 ? "done" : ""}`}>
            {label}
          </div>
        ))}
      </div>

      {error && (
        <div className="alert alert-err" role="alert" style={{ marginBottom: "1rem" }}>
          {error}
        </div>
      )}

      {step === 1 && (
        <div className="stack">
          <div className="grid grid-3">
            {DOORS.map((d) => (
              <button key={d.id} className={`door ${door === d.id ? "on" : ""}`} onClick={() => setDoor(d.id)}>
                <div className="icon" aria-hidden>
                  {d.icon}
                </div>
                <h3>{d.title}</h3>
                <p className="muted small" style={{ margin: 0 }}>
                  {d.text}
                </p>
              </button>
            ))}
          </div>
          <div className="row">
            <span className="spacer" />
            <button className="btn btn-primary btn-lg" onClick={() => setStep(2)}>
              Next: details →
            </button>
          </div>
        </div>
      )}

      {step === 2 && (
        <div className="grid grid-2" style={{ alignItems: "start" }}>
          <div className="card stack">
            <h2>{DOORS.find((d) => d.id === door)?.title}</h2>
            <label className="field">
              <span>{door === "change" ? "Change title" : "Product name"}</span>
              <input
                type="text"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder={door === "change" ? "WhatsApp confirmation not sent" : "ClinicQ"}
              />
            </label>

            {door === "change" && (
              <>
                <div className="field">
                  <span style={{ fontWeight: 600, fontSize: "0.88rem" }}>Product to change</span>
                  <div className="row" style={{ margin: "0.3rem 0" }}>
                    <button className={`choice ${targetMode === "workspace" ? "on" : ""}`} onClick={() => setTargetMode("workspace")}>
                      From my workspace
                    </button>
                    <button className={`choice ${targetMode === "git" ? "on" : ""}`} onClick={() => setTargetMode("git")}>
                      Git URL
                    </button>
                  </div>
                  {targetMode === "workspace" ? (
                    <select value={target} onChange={(e) => setTarget(e.target.value)}>
                      <option value="">Select a product…</option>
                      {products.map((p) => (
                        <option key={p.name} value={p.name}>
                          {p.name} (spec v{p.version})
                        </option>
                      ))}
                    </select>
                  ) : (
                    <input type="text" value={target} onChange={(e) => setTarget(e.target.value)} placeholder="https://github.com/org/product.git" />
                  )}
                  {targetMode === "workspace" && products.length === 0 && (
                    <small className="muted">No products yet. Build one with “New idea” first, or use a Git URL.</small>
                  )}
                </div>
                <label className="field">
                  <span>Change request</span>
                  <select value={crRef} onChange={(e) => setCrRef(e.target.value)}>
                    <option value="">Open a new change request (next CR number)</option>
                    {openCrs.map((c) => (
                      <option key={c.ref} value={c.ref}>
                        {c.ref} · {c.title} ({c.status})
                      </option>
                    ))}
                  </select>
                  <small className="muted">
                    Approved requirements are fixed. Every change is a numbered CR in the product&apos;s ledger; pick one
                    that was raised earlier, or a new one is opened for you.
                  </small>
                </label>
                <div className="choices">
                  <button className={`choice ${changeType === "bug" ? "on" : ""}`} onClick={() => setChangeType("bug")}>
                    <b>🐞 Bug</b>
                    Auto-merges when all tests pass
                  </button>
                  <button className={`choice ${changeType === "feature" ? "on" : ""}`} onClick={() => setChangeType("feature")}>
                    <b>✨ Feature</b>
                    CR approval before any code, then merge approval
                  </button>
                  <button
                    className={`choice ${changeType === "replatform" ? "on" : ""}`}
                    onClick={() => {
                      setChangeType("replatform");
                      if (deployTarget === "local") setDeployTarget(meta?.clouds.find((c) => c.id !== "local")?.id || "azure");
                    }}
                  >
                    <b>☁ Move to cloud</b>
                    Take the deferred cloud decision: plan + cost approval, infra code, adapters, deploy
                  </button>
                </div>
              </>
            )}

            {door === "adopt" && (
              <div className="field">
                <span style={{ fontWeight: 600, fontSize: "0.88rem" }}>Existing app</span>
                <div className="row" style={{ margin: "0.3rem 0" }}>
                  <button className={`choice ${sourceMode === "folder" ? "on" : ""}`} onClick={() => setSourceMode("folder")}>
                    Local folder
                  </button>
                  <button className={`choice ${sourceMode === "git" ? "on" : ""}`} onClick={() => setSourceMode("git")}>
                    Git URL
                  </button>
                </div>
                {sourceMode === "folder" ? (
                  <>
                    <select value={sourcePath} onChange={(e) => setSourcePath(e.target.value)}>
                      <option value="">Select a folder…</option>
                      {sources.map((s) => (
                        <option key={s}>{s}</option>
                      ))}
                    </select>
                    <small className="muted">
                      Folders inside {meta?.sources_root || "your sources folder (SPECLOOM_SOURCES_HOST)"}. They are read-only; the
                      migrated app goes to a new folder.
                    </small>
                  </>
                ) : (
                  <input type="text" value={sourceGit} onChange={(e) => setSourceGit(e.target.value)} placeholder="https://github.com/me/vibe-app.git" />
                )}
              </div>
            )}

            <label className="field">
              <span>{door === "new" ? "Describe the idea" : door === "change" ? "Describe the bug or feature" : "Notes (optional)"}</span>
              <textarea
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                placeholder={
                  door === "new"
                    ? "Patients book clinic slots on web or phone and get WhatsApp reminders. Admins manage doctors and schedules."
                    : door === "change"
                      ? "Steps to reproduce, what you expected, what happened. Paste error messages."
                      : "Anything SpecLoom should know about this app."
                }
              />
              <small>{door === "new" ? "At least one full sentence. Who uses it, what they do, what matters most." : "Be specific; this becomes the spec delta."}</small>
            </label>

            {door !== "change" && (
              <div className="field">
                <span style={{ fontWeight: 600, fontSize: "0.88rem" }}>Platforms</span>
                <div className="choices" style={{ marginTop: "0.3rem" }}>
                  {PLATFORMS.map(([id, label]) => (
                    <button key={id} className={`choice ${platforms.includes(id) ? "on" : ""}`} onClick={() => toggle(platforms, setPlatforms, id)}>
                      {platforms.includes(id) ? "☑" : "☐"} {label}
                    </button>
                  ))}
                </div>
              </div>
            )}

            {door === "change" && (
              <div className="field">
                <span style={{ fontWeight: 600, fontSize: "0.88rem" }}>Affected parts (optional)</span>
                <div className="choices" style={{ marginTop: "0.3rem" }}>
                  {LANES.map((l) => (
                    <button key={l} className={`choice ${lanes.includes(l) ? "on" : ""}`} onClick={() => toggle(lanes, setLanes, l)}>
                      {lanes.includes(l) ? "☑" : "☐"} {l}
                    </button>
                  ))}
                </div>
              </div>
            )}

            {door === "new" && (
              <label className="field">
                <span>Main features (optional, one per line)</span>
                <textarea value={featuresText} onChange={(e) => setFeaturesText(e.target.value)} placeholder={"Book a slot\nCancel or reschedule\nWhatsApp reminders\nAdmin schedule management"} />
                <small>Each group of up to 3 features becomes a parallel build task per lane. {features.length} listed.</small>
              </label>
            )}
          </div>

          <div className="card stack">
            <h2>Where it runs &amp; your rules</h2>
            <div className="field">
              <span style={{ fontWeight: 600, fontSize: "0.88rem" }}>Deploy to</span>
              <div className="choices" style={{ marginTop: "0.3rem" }}>
                {meta?.clouds.map((c) => (
                  <button key={c.id} className={`choice ${deployTarget === c.id ? "on" : ""}`} onClick={() => setDeployTarget(c.id)}>
                    <b>{CLOUD_ICON[c.id] || "☁"} {c.name}</b>
                    <span className={`badge ${c.ready ? "passed" : harness === "simulated" ? "" : "failed"}`} style={{ marginTop: 4 }}>
                      {c.ready ? "ready" : harness === "simulated" ? "demo only" : "not ready"}
                    </span>
                  </button>
                ))}
              </div>
              {cloud && !cloud.ready && harness !== "simulated" && (
                <div className="alert alert-warn small" style={{ marginTop: "0.5rem" }}>
                  {cloud.note}. Ask your admin, or pick “This computer” to try it locally.
                </div>
              )}
            </div>
            {door !== "change" && (
              <div className="field">
                <span style={{ fontWeight: 600, fontSize: "0.88rem" }}>Learn from an existing system (optional)</span>
                <textarea rows={2} value={referenceUrls} onChange={(e) => setReferenceUrls(e.target.value)}
                  placeholder="https://old-app.yourcompany.com  (one address per line, up to 5)" />
                <small>
                  SpecLoom opens it like a visitor (nothing behind a login, no source code), records every screen at phone,
                  tablet and desktop width, drafts the spec from it for you to approve, and after deploying checks that the
                  new app has the same screens, actions and fields.
                </small>
                {refList.length > 0 && (
                  <>
                    <label className="row" style={{ gap: 8, alignItems: "flex-start" }}>
                      <input type="checkbox" checked={referencePermission} onChange={(e) => setReferencePermission(e.target.checked)} />
                      <span>We own this system, or have written permission to study it. (SpecLoom does not recreate other people&apos;s products.)</span>
                    </label>
                    <label className="row" style={{ gap: 8 }}>
                      <span>If the new app doesn&apos;t match:</span>
                      <select value={referenceCheck} onChange={(e) => setReferenceCheck(e.target.value as "enforce" | "report")}>
                        <option value="enforce">send it back to be fixed</option>
                        <option value="report">just report the differences</option>
                      </select>
                    </label>
                  </>
                )}
              </div>
            )}
            {door !== "change" && (
              <div className="field">
                <span style={{ fontWeight: 600, fontSize: "0.88rem" }}>What the product needs (turns on the matching best-practice checks)</span>
                <div className="choices" style={{ marginTop: "0.3rem" }}>
                  {PRACTICE_OPTIONS.map(([id, label]) => (
                    <button key={id} className={`choice ${practiceOptions.includes(id) ? "on" : ""}`}
                      onClick={() => toggle(practiceOptions, setPracticeOptions, id)}>
                      {practiceOptions.includes(id) ? "☑" : "☐"} {label}
                    </button>
                  ))}
                </div>
                <small>Everything else (security, accessibility, testing, observability…) is always checked. See <a href="/practices">Best practices</a>.</small>
              </div>
            )}
            {deployTarget === "local" && door !== "change" && (
              <div className="field">
                <label className="row" style={{ gap: "0.5rem", cursor: "pointer" }}>
                  <input type="checkbox" checked={cloudLater} onChange={(e) => setCloudLater(e.target.checked)} style={{ width: "auto" }} />
                  <b>I will choose the cloud later</b>
                </label>
                <small className="muted">
                  SpecLoom builds it portable: only building blocks every candidate cloud offers (PostgreSQL, Redis,
                  S3-style files, containers, OIDC, OpenTelemetry), cloud code only in adapters, and an infra plan that
                  compares the cost on each candidate. Moving later is one “☁ Move to cloud” change request.
                </small>
                {cloudLater && (
                  <div className="row" style={{ marginTop: "0.4rem" }}>
                    <span className="small">Candidates (none = all):</span>
                    {meta?.clouds.filter((c) => PORTABLE_CLOUDS.includes(c.id)).map((c) => (
                      <button
                        key={c.id}
                        className={`choice ${candidates.includes(c.id) ? "on" : ""}`}
                        onClick={() => setCandidates((x) => (x.includes(c.id) ? x.filter((y) => y !== c.id) : [...x, c.id]))}
                      >
                        {CLOUD_ICON[c.id] || "☁"} {c.name}
                      </button>
                    ))}
                  </div>
                )}
              </div>
            )}
            {deployTarget !== "local" && (
              <label className="field">
                <span>Region (optional)</span>
                <input type="text" value={region} onChange={(e) => setRegion(e.target.value.toLowerCase())} placeholder={cloud?.default_region || "e.g. uaenorth"} />
                <small>Leave empty: the first region your guidelines allow, else {cloud?.default_region}.</small>
              </label>
            )}
            <label className="field">
              <span>Your infra &amp; security guidelines (optional)</span>
              <textarea
                value={guidelines}
                onChange={(e) => {
                  setGuidelines(e.target.value);
                  setGuidelinesName(null);
                }}
                placeholder={"Paste your company's cloud, infrastructure and security rules here, e.g.\n- Only uaenorth / uaecentral\n- No public IPs on VMs\n- Tag owner and cost-center\n- Secrets only in Key Vault"}
                style={{ minHeight: 140 }}
              />
              <small>
                {guidelines.trim()
                  ? `${guidelinesName ? guidelinesName + " · " : ""}${guidelines.length.toLocaleString()} characters. Task T00 turns these into enforceable checks.`
                  : "Empty = your Org Profile's default guardrail pack applies."}
              </small>
            </label>
            <div className="row">
              <label className="btn" style={{ cursor: "pointer" }}>
                ⤒ Upload .md / .txt
                <input type="file" accept=".md,.markdown,.txt,.yaml,.yml" hidden onChange={onGuidelinesFile} />
              </label>
              {guidelines && (
                <button className="btn" onClick={() => { setGuidelines(""); setGuidelinesName(null); }}>
                  Clear
                </button>
              )}
            </div>
            <label className="field">
              <span>AI harness</span>
              <select value={harness} onChange={(e) => setHarness(e.target.value)}>
                {meta?.harnesses.map((h) => (
                  <option key={h.id} value={h.id} disabled={!h.available}>
                    {h.label}
                    {h.available ? "" : ` — not ready`}
                  </option>
                ))}
              </select>
              <small>{selectedHarness?.note}. Simulated shows the whole flow for free; a real agent builds and deploys for real.</small>
              {selectedHarness && (selectedHarness.signin ?? []).length > 0 && !selectedHarness.available && (
                <small>
                  Ways to sign in: {(selectedHarness.signin ?? []).map((m) => m.label).join(" · ")}. Set one up in{" "}
                  <a href="/settings">Settings</a>.
                </small>
              )}
            </label>

            <details>
              <summary style={{ cursor: "pointer", fontWeight: 600 }}>Advanced (optional — defaults come from your Org Profile)</summary>
              <div className="stack" style={{ marginTop: "0.75rem" }}>
                <label className="field">
                  <span>Org Profile</span>
                  <select value={orgProfile} onChange={(e) => setOrgProfile(e.target.value)}>
                    {packs?.org_profiles.map((o) => (
                      <option key={o.id} value={o.id}>
                        {o.name}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="field">
                  <span>Company standard stack</span>
                  <select value={stack} onChange={(e) => setStack(e.target.value)}>
                    {packs?.stacks.map((st) => (
                      <option key={st.id} value={st.id}>
                        {st.name}
                      </option>
                    ))}
                  </select>
                  <small>{packs?.stacks.find((st) => st.id === stack)?.description}</small>
                </label>
                <label className="field">
                  <span>Base guardrail pack</span>
                  <select value={guardrails} onChange={(e) => setGuardrails(e.target.value)}>
                    {packs?.guardrails.map((g) => (
                      <option key={g.id} value={g.id}>
                        {g.name}
                      </option>
                    ))}
                  </select>
                  <small>Your pasted guidelines are added on top of this pack.</small>
                </label>
                <div className="field">
                  <span style={{ fontWeight: 600, fontSize: "0.88rem" }}>Autonomy</span>
                  <div className="choices" style={{ marginTop: "0.3rem" }}>
                    {AUTONOMY.map(([id, label]) => (
                      <button key={id} className={`choice ${autonomy === id ? "on" : ""}`} onClick={() => setAutonomy(id)}>
                        <b>{id}</b>
                        {label}
                      </button>
                    ))}
                  </div>
                </div>
                <label className="field">
                  <span>Budget (USD)</span>
                  <input type="number" min={1} value={budget} onChange={(e) => setBudget(Number(e.target.value))} />
                  <small>The lowest of this, the Org Profile and the guardrail pack budget is enforced.</small>
                </label>
              </div>
            </details>
          </div>

          <div className="row" style={{ gridColumn: "1 / -1" }}>
            <button className="btn" onClick={() => setStep(1)}>
              ← Back
            </button>
            <span className="spacer" />
            <button className="btn btn-primary btn-lg" onClick={toReview} disabled={busy}>
              {busy ? "Checking…" : "Next: review →"}
            </button>
          </div>
        </div>
      )}

      {step === 3 && (
        <div className="grid grid-2" style={{ alignItems: "start" }}>
          <div className="card">
            <h2>Summary</h2>
            <table className="tbl">
              <tbody>
                <tr><th>Door</th><td>{DOORS.find((d) => d.id === door)?.title}</td></tr>
                <tr><th>Name</th><td>{name}</td></tr>
                {door === "change" && <tr><th>Product</th><td>{target} · {changeType}</td></tr>}
                {door === "adopt" && <tr><th>Source</th><td>{sourceMode === "folder" ? sourcePath : sourceGit}</td></tr>}
                {door !== "change" && <tr><th>Platforms</th><td>{platforms.join(", ")}</td></tr>}
                {door === "new" && <tr><th>Features</th><td>{features.length ? features.join(" · ") : "Derived from description"}</td></tr>}
                <tr><th>Stack</th><td>{packs?.stacks.find((s) => s.id === stack)?.name}</td></tr>
                <tr><th>Guardrails</th><td>{packs?.guardrails.find((g) => g.id === guardrails)?.name}</td></tr>
                <tr><th>Autonomy</th><td>{autonomy}</td></tr>
                <tr><th>Deploy to</th><td>{cloud?.name}{region ? ` · ${region}` : ""}{deployTarget === "local" && cloudLater && door !== "change" ? ` — cloud decided later (${candidates.length ? candidates.join(", ") : "any"}); built portable` : ""}</td></tr>
                <tr><th>Your guidelines</th><td>{guidelines.trim() ? `${guidelinesName || "Pasted text"} — becomes task T00 + checks` : "None — default guardrail pack"}</td></tr>
                <tr><th>Harness</th><td>{selectedHarness?.label}</td></tr>
                <tr><th>Budget cap</th><td>${Math.min(...caps)} <span className="small muted">(lowest of your budget, Org Profile and guardrail pack)</span></td></tr>
                <tr><th>Output folder</th><td><code>{meta?.workspace_root}</code></td></tr>
              </tbody>
            </table>
          </div>
          <div className="card stack">
            <h2>SpecLoom has {questions?.length || 0} question{questions?.length === 1 ? "" : "s"}</h2>
            <p className="muted small">
              Ask, don&apos;t guess: if you are happy with a default, leave it. Otherwise go back and add the answer to
              the description. Defaults are logged in <code>docs/spec/assumptions.md</code>.
            </p>
            {questions?.length === 0 && <div className="alert alert-info">No open questions. Ready to launch.</div>}
            {questions?.map((q) => (
              <div key={q.topic} className="alert alert-warn">
                <b>{q.question}</b>
                <div className="small">Default if unanswered: {q.assumption}</div>
              </div>
            ))}
            <h2 style={{ marginTop: "0.75rem" }}>Lessons from earlier projects: {lessons.length}</h2>
            {lessons.length === 0 ? (
              <p className="small muted">
                None active yet. Problems this run hits become proposed lessons on the{" "}
                <Link href="/governance">Governance</Link> page.
              </p>
            ) : (
              <ul className="small" style={{ margin: 0, paddingLeft: "1.1rem" }}>
                {lessons.slice(0, 8).map((l) => (
                  <li key={l.ref}>
                    <b>{l.ref}</b> {l.title} <span className="muted">→ {l.playbooks.join(", ")}</span>
                  </li>
                ))}
                {lessons.length > 8 && <li className="muted">… and {lessons.length - 8} more</li>}
              </ul>
            )}
          </div>
          <div className="row" style={{ gridColumn: "1 / -1" }}>
            <button className="btn" onClick={() => setStep(2)}>
              ← Edit details
            </button>
            <span className="spacer" />
            <button className="btn btn-primary btn-lg" onClick={launch} disabled={busy}>
              {busy ? "Creating…" : "🚀 Launch — create plan"}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
