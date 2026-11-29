"use client";

import Link from "next/link";

const SECTIONS = [
  ["what", "What SpecLoom does"],
  ["e2e", "From idea to live product"],
  ["first-run", "Your first run (5 minutes)"],
  ["tasks", "The 19 tasks and their loops"],
  ["reviews", "Reviews over time"],
  ["security", "How your code and keys are protected"],
  ["doors", "Choosing a door"],
  ["board", "Reading the live board"],
  ["approvals", "Approvals and autonomy"],
  ["governance", "Change requests, ledger & lessons"],
  ["cloud-later", "Choosing the cloud later"],
  ["outputs", "Where your product goes"],
  ["harness", "Choosing an AI harness"],
  ["company", "Making it follow your company's rules"],
  ["glossary", "Glossary"],
  ["faq", "FAQ & troubleshooting"],
] as const;

const TASKS: [string, string, string][] = [
  ["T01", "Clarified requirement + logged assumptions", "Business"],
  ["T02", "Business requirements (BRD): objectives, KPIs, constraints", "Business"],
  ["T03", "Features (F01…) and user stories with acceptance criteria", "Business"],
  ["T04", "UX flows and screen inventory", "Design"],
  ["T05", "Solution architecture + decision records (ADRs)", "Design"],
  ["T06", "Threat model (STRIDE) with mitigations", "Security"],
  ["T07", "Infrastructure plan checked against your guardrails", "Infrastructure"],
  ["T08", "API contract (OpenAPI 3.1)", "Contracts"],
  ["T09", "Data schema + migrations plan", "Contracts"],
  ["T10", "Design tokens + component list", "Contracts"],
  ["T11", "Infrastructure as code + CI pipeline skeleton", "Infrastructure"],
  ["T12", "Backend build — one task per group of 3 features", "Application"],
  ["T13", "Web build — one task per group of 3 features", "Application"],
  ["T14", "Mobile build (iOS + Android) — per feature group", "Application"],
  ["T15", "Code review per lane with a verdict", "Quality"],
  ["T16", "End-to-end tests per user story", "Quality"],
  ["T17", "Deployment (local docker compose)", "Release"],
  ["T18", "Smoke, scalability and latency tests (k6 thresholds)", "Quality"],
  ["T19", "Traceability matrix + release notes", "Release"],
];

const GLOSSARY: [string, string][] = [
  ["Spec", "The written description of the product in docs/spec/: PRD, architecture, contracts, threat model. The source of truth."],
  ["Door", "How work enters SpecLoom: New idea, Change request, or Adopt existing app."],
  ["Wave", "A column of work. Everything in a wave can run at the same time; the next wave waits for its gate."],
  ["Lane", "A row of work for one part of the product: backend, web, mobile, infra, docs."],
  ["Task", "One unit of work done by an AI agent, e.g. “Build web: Book slot, Cancel slot”."],
  ["Gate", "An automated check that must pass before work continues: tests, security scan, contract freeze."],
  ["Approval", "A gate that needs a person. Who approves what is set in the Org Profile."],
  ["Contract", "A frozen interface (API, data schema, design tokens). Lanes build against it, so they can work in parallel."],
  ["Harness", "The AI coding agent that does a task: Simulated, Claude Code, Codex, or a generic model."],
  ["Org Profile", "Your company's rulebook: approval chain, standards, default stack, budgets, allowed harnesses."],
  ["Guardrail pack", "Infra and security rules (clouds, regions, secrets, policies) that agents read and gates enforce."],
  ["Stack pack", "Your company standard technology stack and folder layout per lane."],
  ["Autonomy level", "L1 approve every wave · L2 approve spec and release · L3 no approvals inside budget."],
];

function go(id: string) {
  document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "start" });
}

export default function Learn() {
  return (
    <div>
      <div className="page-head">
        <div>
          <h1>Learn SpecLoom</h1>
          <p>Everything a first-time user needs. Read top to bottom once (about 5 minutes), then keep it as a reference.</p>
        </div>
        <Link className="btn btn-primary btn-lg" href="/new">
          Start a project →
        </Link>
      </div>

      <div className="learn">
        <aside className="toc" aria-label="On this page">
          {SECTIONS.map(([id, label]) => (
            <button key={id} onClick={() => go(id)}>
              {label}
            </button>
          ))}
        </aside>

        <div className="stack">
          <section id="what" className="card">
            <h2>What SpecLoom does</h2>
            <p>
              SpecLoom is like a delivery team that never sleeps. You describe what you need; a team of AI agents writes
              the specification, agrees the contracts, builds every part of the product in parallel and checks it against
              your company&apos;s rules. You stay in control through approvals.
            </p>
            <div className="alert alert-info">
              <b>Simple picture:</b> a restaurant kitchen. The waiter takes your order and asks “spicy or mild?”
              (Clarify). The head chef writes the recipe (Spec). Six cooks then work at the same time — rice, curry,
              bread (Lanes) — because the recipe already fixed plate size and timing (Contracts). The inspector checks
              every dish before it leaves (Gates).
            </div>
          </section>

          <section id="e2e" className="card">
            <h2>From idea to live product</h2>
            <p>The minimum you give is <b>your idea and where it should run</b>. Everything else has a default.</p>
            <table className="tbl">
              <thead><tr><th>You give</th><th>Required?</th><th>If you leave it out</th></tr></thead>
              <tbody>
                <tr><td>Idea (name + a sentence or two)</td><td>Yes</td><td>—</td></tr>
                <tr><td>Deploy to: This computer, Railway, Azure, AWS, Google Cloud</td><td>Yes</td><td>This computer</td></tr>
                <tr><td>Your infra &amp; security guidelines (paste or upload)</td><td>No</td><td>Your Org Profile&apos;s default guardrail pack</td></tr>
                <tr><td>Region</td><td>No</td><td>First region your guidelines allow, else the cloud&apos;s default</td></tr>
                <tr><td>Platforms, features, stack, budget, autonomy</td><td>No</td><td>Org Profile defaults</td></tr>
              </tbody>
            </table>
            <p style={{ marginTop: "0.75rem" }}>What happens with your guidelines and cloud:</p>
            <ol>
              <li><b>T00</b> reads your guidelines and turns them into a checklist (<code>docs/spec/guardrails.yaml</code>): allowed regions and services, forbidden services, required tags, security controls. Every agent also reads the original text.</li>
              <li><b>T11</b> writes infrastructure code for your cloud. A gate checks it against your checklist (wrong region, forbidden service, missing tags) and sends violations back to be fixed.</li>
              <li>If your rules say an <b>infra team provisions</b> resources, the run writes the request and waits for their approval.</li>
              <li><b>T17</b> deploys. Gates then confirm the resources exist in the cloud and that every URL answers.</li>
              <li><b>T18</b> runs smoke, scalability and latency tests against the live URL.</li>
              <li>The run board shows <b>🚀 Live product</b> with the URLs, mobile build links and resources.</li>
            </ol>
            <div className="alert alert-warn small">
              Before a real run can deploy to a cloud, an admin adds that cloud&apos;s credentials to <code>.env</code>.{" "}
              <Link href="/settings">Settings</Link> shows exactly what is missing. SpecLoom refuses to start a real run
              to a cloud that is not ready, so you never pay for work that cannot be deployed.
            </div>
          </section>

          <section id="first-run" className="card">
            <h2>Your first run (5 minutes)</h2>
            <ol className="stack" style={{ paddingLeft: "1.2rem" }}>
              <li>
                Go to <Link href="/new">Start a project</Link> and choose <b>New idea</b>.
              </li>
              <li>
                Type a name (e.g. <i>ClinicQ</i>) and a description of at least one sentence, e.g. “Clinic booking app
                where patients book slots on web or phone and get WhatsApp reminders.”
              </li>
              <li>Pick platforms (Web, iOS, Android). Optionally list features, one per line — each becomes parallel work.</li>
              <li>
                Under <b>Where it runs</b>, pick a deploy target (keep <b>This computer</b> for a first try) and
                optionally paste or upload your infra &amp; security guidelines.
              </li>
              <li>
                Keep <b>Harness = Simulated</b>. It runs the whole workflow with placeholder content and costs nothing.
              </li>
              <li>
                On the <b>Review</b> step, read the questions SpecLoom has. Anything you leave unanswered uses the shown
                default and is logged as an assumption.
              </li>
              <li>
                Click <b>Launch</b>. You land on the live board. Click <b>Start run</b>.
              </li>
              <li>
                When the board shows <span className="badge waiting">waiting</span>, open the <b>Approvals</b> panel and
                approve. This happens twice at the default autonomy (spec and release).
              </li>
              <li>
                When the run shows <span className="badge passed">passed</span>, open <b>Spec files</b> to read what was
                produced, or open the product folder on your machine.
              </li>
            </ol>
          </section>

          <section id="tasks" className="card">
            <h2>The 19 tasks and their loops</h2>
            <p>
              A new idea runs through 19 numbered tasks, like a full delivery team. You type the problem once; the
              tasks run <b>by themselves</b>, in order where one needs another&apos;s output and <b>in parallel</b> where
              they don&apos;t. You only step in at approvals (two at the default autonomy).
            </p>
            <table className="tbl">
              <thead>
                <tr><th>Task</th><th>What it produces</th><th>Phase</th></tr>
              </thead>
              <tbody>
                {TASKS.map(([no, what, phase]) => (
                  <tr key={no}><td><b>{no}</b></td><td>{what}</td><td className="small muted">{phase}</td></tr>
                ))}
              </tbody>
            </table>
            <h3 style={{ marginTop: "1rem" }}>Two kinds of loop</h3>
            <div className="grid grid-2">
              <div className="alert alert-info">
                <b>🔁 Task loop (inside every task)</b>
                <div className="small">
                  The agent does the work → SpecLoom checks it (required files and sections present, only its own
                  files touched, lint and tests pass for code) → anything wrong goes back to the same agent with the
                  exact problems → repeat, up to 3 times. Cards show “🔁 2 loops” when this happened.
                </div>
              </div>
              <div className="alert alert-info">
                <b>↩ Fix loop (at every gate)</b>
                <div className="small">
                  When a gate fails — spec consistency, code review, tests, security scan, smoke or performance — the
                  exact findings go back to the tasks that can fix them, which re-run, then the gate checks again. Up
                  to 3 times before the run stops and asks for you.
                </div>
              </div>
            </div>
          </section>

          <section id="reviews" className="card">
            <h2>Reviews over time</h2>
            <p>
              Deep products are reviewed step by step. Every approval shows <b>evidence</b>: the files changed since the
              last approval, the spec documents to read, the checks so far and the spend. You then choose:
            </p>
            <table className="tbl">
              <tbody>
                <tr><td><b>✓ Approve</b></td><td>The run continues.</td></tr>
                <tr><td><b>↩ Request changes</b></td><td>Your comment goes word for word to the tasks before this point. They redo the work and you are asked again (round 2, 3 …, up to 5).</td></tr>
                <tr><td><b>Reject</b></td><td>The run stops. Resume later asks you again in a new round.</td></tr>
              </tbody>
            </table>
            <p style={{ marginTop: "0.75rem" }}>
              Who may decide is set per approval in the Org Profile (architect, release manager, infra team …). With a
              webhook configured, Teams or Slack is notified when a review is waiting, when a run fails and when it is
              delivered. Products are deployed to <b>staging</b> first; <b>production</b> needs a promotion approval.
              Every delivered environment can be <b>rolled back</b> to an earlier release or <b>destroyed</b>.
            </p>
          </section>

          <section id="security" className="card">
            <h2>How your code and keys are protected</h2>
            <ul>
              <li><b>Separate planes.</b> The portal and API never hold AI or cloud keys and never run generated code. A separate worker does.</li>
              <li><b>One sandbox per task.</b> Every agent task and every check runs in a throw-away, locked-down container (no root, no extra privileges, read-only system, CPU/memory limits).</li>
              <li><b>Only the keys a task needs.</b> Builders get the AI model key only. Only deploy tasks get the cloud deploy identity. Tests get nothing secret.</li>
              <li><b>Your own model endpoint.</b> Claude can run through Amazon Bedrock or Google Vertex AI, and any OpenAI-compatible endpoint (e.g. Azure OpenAI) through the Generic harness.</li>
              <li><b>Sign-in and roles.</b> Company SSO or access tokens; every approval checks the approver&apos;s role.</li>
              <li><b>Tamper-evident audit log.</b> Every action is recorded and hash-chained; admins can verify it.</li>
              <li><b>No secrets in Git.</b> Infrastructure state and variable files are ignored, and the security gate fails if one is ever committed.</li>
            </ul>
          </section>

          <section id="doors" className="card">
            <h2>Choosing a door</h2>
            <table className="tbl">
              <thead>
                <tr>
                  <th>Door</th>
                  <th>Use it when</th>
                  <th>You provide</th>
                  <th>What happens</th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <td>💡 New idea</td>
                  <td>Nothing exists yet</td>
                  <td>Name, description, platforms, optional features</td>
                  <td>Full pipeline W0–W6 into a brand-new folder</td>
                </tr>
                <tr>
                  <td>🛠 Change request</td>
                  <td>A SpecLoom-built product needs a fix or a new feature</td>
                  <td>Pick the product, bug or feature, describe it</td>
                  <td>
                    New branch → failing test first → spec delta → only affected lanes rebuilt → full test suite. Bugs
                    auto-merge when all tests pass; features need the approver from the Org Profile.
                  </td>
                </tr>
                <tr>
                  <td>🏢 Adopt existing app</td>
                  <td>You have an app built elsewhere (even vibe-coded) that must meet company standards</td>
                  <td>A folder from your sources folder, or a Git URL</td>
                  <td>
                    Assess → reverse-spec → characterization tests → migration plan (you approve) → migrate to the
                    company standard stack in a <b>new folder</b> → compliance score. The original is never modified.
                  </td>
                </tr>
              </tbody>
            </table>
            <p className="muted small" style={{ marginTop: "0.75rem" }}>
              An app not built by SpecLoom goes through <b>Adopt</b> once. After that, every change uses <b>Change
              request</b>.
            </p>
          </section>

          <section id="board" className="card">
            <h2>Reading the live board</h2>
            <p>The board shows the plan as columns (waves). Cards move through these states:</p>
            <div className="row" style={{ marginBottom: "0.75rem" }}>
              <span className="badge">pending — waiting for earlier work</span>
              <span className="badge running">
                <span className="dot" />
                running — an agent is working
              </span>
              <span className="badge waiting">waiting — needs your approval</span>
              <span className="badge passed">passed</span>
              <span className="badge failed">failed — after 3 loops</span>
              <span className="badge">skipped — an earlier task failed</span>
            </div>
            <ul>
              <li>Click any card to see its role, the files it owns, attempts, cost and its result summary.</li>
              <li>The log on the right streams every step live. Filter it by clicking a card.</li>
              <li>
                <b>Pause</b> lets running tasks finish and starts no new ones. <b>Resume</b> re-runs anything that did
                not pass. <b>Cancel</b> stops immediately.
              </li>
              <li>The cost meter shows spend against the budget. SpecLoom refuses to start a task that would exceed it.</li>
              <li>
                <b>Fix loops:</b> when a check fails (tests, security scan, spec consistency, smoke test), SpecLoom
                sends the exact failure back to the tasks that can fix it and re-runs them and the check — up to 3
                times. You will see cards go back to pending and a “Fix loop 1/3” line in the log. Only after 3
                failed loops does the run stop and ask for you.
              </li>
            </ul>
          </section>

          <section id="approvals" className="card">
            <h2>Approvals and autonomy</h2>
            <table className="tbl">
              <thead>
                <tr>
                  <th>Level</th>
                  <th>You approve</th>
                  <th>Good for</th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <td>L0</td>
                  <td>Every single task (19+ sign-offs)</td>
                  <td>Fully supervised delivery, audits, first adoption in a regulated team</td>
                </tr>
                <tr>
                  <td>L1</td>
                  <td>Every wave (spec, contracts, build, release)</td>
                  <td>First projects, regulated work</td>
                </tr>
                <tr>
                  <td>L2 (default)</td>
                  <td>The spec and the release</td>
                  <td>Most projects</td>
                </tr>
                <tr>
                  <td>L3</td>
                  <td>Nothing — failures still stop the run</td>
                  <td>Demos, small changes, trusted pipelines</td>
                </tr>
              </tbody>
            </table>
            <p className="muted small" style={{ marginTop: "0.75rem" }}>
              Rejecting an approval fails that gate. Add a comment explaining why, fix the spec, then press Resume.
            </p>
          </section>

          <section id="governance" className="card">
            <h2>Change requests, ledger &amp; lessons learnt</h2>
            <ol>
              <li>
                <b>Requirements are fixed when you approve them.</b> Right after “Approve the specification”, SpecLoom
                takes a <i>baseline</i> (<code>docs/spec/baseline.json</code>). If anyone edits a baselined file later
                without a change request, the release is refused.
              </li>
              <li>
                <b>Every change is a change request.</b> Use <i>✎ Raise change request</i> on a run page to record one
                (CR-001, CR-002 …) without starting work, then <i>Implement</i> it from{" "}
                <Link href="/governance">Ledger &amp; lessons</Link>. A feature CR is approved <i>before any code</i>,
                then again at merge; a bug CR only needs green tests. When it ships, the requirements are re-baselined
                under the CR number.
              </li>
              <li>
                <b>The ledger records everything.</b> Baselines, CRs and their status, every approval decision with its
                comment, lessons applied, releases with their URLs, rollbacks and destroys. It is append-only and
                hash-chained, and each release writes it into the product as <code>docs/governance/ledger.md</code>.
              </li>
              <li>
                <b>Lessons make the next project right first time.</b> When a check sends work back, a reviewer requests
                changes, or a task&apos;s first attempt misses its checks, SpecLoom records a lesson. An architect
                activates the good ones; from then on they are added to the matching task of every new project. The
                wizard tells you how many will be applied before you launch.
              </li>
            </ol>
          </section>

          <section id="cloud-later" className="card">
            <h2>Choosing the cloud later</h2>
            <p>
              Not sure yet whether it goes to Azure, AWS or Google Cloud? Pick <b>This computer</b> and tick{" "}
              <b>I will choose the cloud later</b>. SpecLoom then decides everything that does not depend on the cloud
              now, and keeps the cloud decision cheap:
            </p>
            <ol>
              <li>Only building blocks every candidate offers as a managed service: PostgreSQL, Redis, S3-style files, containers, OIDC sign-in, OpenTelemetry.</li>
              <li>Files, queues and messaging sit behind small interfaces with a local adapter; cloud code is allowed only in <code>adapters/</code> folders, and a gate checks it.</li>
              <li>The infra plan compares the same resources and their monthly cost on each candidate, so you choose on numbers.</li>
              <li>When you decide, start a <b>☁ Move to cloud</b> change request: approve the plan and cost, SpecLoom writes the infrastructure code and the cloud adapters, deploys, and records the decision in the ledger. Features, data and APIs stay the same.</li>
            </ol>
          </section>

          <section id="outputs" className="card">
            <h2>Where your product goes</h2>
            <p>
              Every product is created in its own folder in the <b>workspace</b> (shown on the{" "}
              <Link href="/settings">Settings</Link> page), as its own Git repository. It contains <b>no SpecLoom code</b> —
              only your product, its tests, CI, infrastructure files and its specification in <code>docs/spec/</code>.
              You can push it to your own GitHub or GitLab and run it without SpecLoom.
            </p>
            <pre>{`SpecLoomProjects/
  clinicq/                 ← a New idea product (its own git repo)
    docs/spec/             ← intake, assumptions, BRD, NFR, PRD, UX, architecture + ADRs, threat model,
                             infra plan, contracts, reviews, test plan, traceability, release notes, runbook
    services/api/  apps/web/  apps/mobile/  infra/
  vibe-app-adopted/        ← an Adopted app, migrated to the company stack`}</pre>
          </section>

          <section id="harness" className="card">
            <h2>Choosing an AI harness</h2>
            <table className="tbl">
              <thead>
                <tr>
                  <th>Harness</th>
                  <th>When to use</th>
                  <th>Setup (one time, by an admin)</th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <td>Simulated</td>
                  <td>Learning, demos, checking the workflow</td>
                  <td>None</td>
                </tr>
                <tr>
                  <td>Claude Code</td>
                  <td>Production work; strongest at large multi-file changes</td>
                  <td>
                    <code>ANTHROPIC_API_KEY</code> in <code>.env</code>
                  </td>
                </tr>
                <tr>
                  <td>Codex</td>
                  <td>Production work with OpenAI models</td>
                  <td>
                    <code>OPENAI_API_KEY</code> in <code>.env</code>
                  </td>
                </tr>
                <tr>
                  <td>Generic</td>
                  <td>Azure OpenAI, Ollama, Phi or any OpenAI-compatible endpoint</td>
                  <td>
                    <code>GENERIC_BASE_URL</code>, <code>GENERIC_MODEL</code>, <code>GENERIC_API_KEY</code>
                  </td>
                </tr>
              </tbody>
            </table>
            <p className="muted small" style={{ marginTop: "0.75rem" }}>
              Keys are never typed into the portal or stored in the database. The <Link href="/settings">Settings</Link>{" "}
              page shows which harnesses are ready.
            </p>
          </section>

          <section id="company" className="card">
            <h2>Making it follow your company&apos;s rules</h2>
            <p>Three kinds of files in the <code>packs/</code> folder define how your company works:</p>
            <ul>
              <li>
                <b>Org Profile</b> (<code>packs/org-profiles/</code>) — approval chain, standards, default stack and
                guardrails, budgets, allowed harnesses.
              </li>
              <li>
                <b>Guardrail packs</b> (<code>packs/guardrails/</code>) — allowed clouds and regions, security standard,
                secrets policy, policy rules that gates enforce, and steering text that every agent reads.
              </li>
              <li>
                <b>Stack packs</b> (<code>packs/stacks/</code>) — the company standard stack, folder layout and the test
                command per lane.
              </li>
              <li>
                <b>Playbooks</b> (<code>packs/playbooks/</code>, <code>templates/</code>, <code>roles/</code>,{" "}
                <code>review-guides/</code>) — plain markdown that tells every task how to do its job: the steps, the
                template for each document, the headings its loop checks and its definition of done, plus a checklist for
                every human review. Change how SpecLoom works by editing markdown; see them on the{" "}
                <Link href="/org">Org Profile</Link> page.
              </li>
            </ul>
            <p>
              Copy the default files, rename them and edit them. They appear in the portal automatically. Projects can
              tighten rules, never loosen them: the lowest budget among intake, Org Profile and guardrail pack wins.
            </p>
          </section>

          <section id="glossary" className="card">
            <h2>Glossary</h2>
            <table className="tbl">
              <tbody>
                {GLOSSARY.map(([term, def]) => (
                  <tr key={term}>
                    <td className="term" style={{ width: 170 }}>
                      {term}
                    </td>
                    <td>{def}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>

          <section id="faq" className="card">
            <h2>FAQ & troubleshooting</h2>
            <div className="stack">
              <div>
                <b>“Cannot reach the SpecLoom API”</b>
                <p className="muted">The API container is not running. Ask your admin to run <code>docker compose up</code>.</p>
              </div>
              <div>
                <b>A harness shows “not ready”</b>
                <p className="muted">Its API key is missing in <code>.env</code>. Restart SpecLoom after adding it.</p>
              </div>
              <div>
                <b>A task failed</b>
                <p className="muted">
                  Click the red card to read why. SpecLoom already retried once. Fix the cause (e.g. clarify the spec),
                  then press <b>Resume</b> — passed work is kept.
                </p>
              </div>
              <div>
                <b>Why are tests “skipped” in a simulated run?</b>
                <p className="muted">
                  Simulated runs produce placeholder documents, not runnable code, so the test gate reports “skipped
                  (simulated)”. With a real harness the gate runs your stack&apos;s test commands and fails closed.
                </p>
              </div>
              <div>
                <b>My existing app folder is not in the list</b>
                <p className="muted">
                  Folders must be inside the sources folder configured as <code>SPECLOOM_SOURCES_HOST</code>. Or use a
                  Git URL instead.
                </p>
              </div>
              <div>
                <b>The computer restarted in the middle of a run</b>
                <p className="muted">The run shows <span className="badge interrupted">interrupted</span>. Press Resume.</p>
              </div>
            </div>
          </section>
        </div>
      </div>
    </div>
  );
}
