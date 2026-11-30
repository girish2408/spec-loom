# For delivery leaders

## 1. Portfolio and DORA

`GET /portfolio` lists every product the caller can see. Each row shows:

- the number of runs, the cost, the active runs and the failed runs
- the four DORA measures over the last 90 days, taken from the ledger

| DORA measure | How it is calculated |
|---|---|
| Deployment frequency | `release` entries per week |
| Lead time | Hours from a change request's `proposed` entry to its `delivered` entry (median) |
| Change failure rate | `ops` entries plus failed change requests, divided by releases |
| Time to restore | Hours from a failure to the next release (median) |

The portal page is **Portfolio**.

## 2. Delivery board

`GET /delivery/board?product=` groups change requests by status. Each change request is labelled with its release. The release comes from `detail.release`, then `detail.sprint`, and otherwise the month it was raised.

## 3. Estimates for bids

`POST /estimate` takes a normal intake, compiles the graph, and creates nothing. It returns:

- the number of tasks, agent tasks, approvals and human tasks
- the critical path in hours, and calendar days
- the AI cost, with a range from 0.7× to 1.8×
- the hours of human review
- a breakdown per phase
- the assumptions used

The assumptions are 1.35 loops per task, 4 hours of waiting per approval, 8-hour working days, and the configured price for each model tier.

## 4. Editing spec files in the portal

`POST /runs/{id}/artifact` writes a file under `docs/spec/` and commits it.

- A file in the frozen requirements baseline returns 409. Change those through a change request.
- Paths outside `docs/spec/` are refused.
- After the edit, only the tasks whose evidence is now stale are reopened, together with everything that depends on them. Nothing upstream re-runs.
- The edit is recorded in the ledger as a Decision.

## 5. Client sign-off pack

`GET /runs/{id}/signoff.docx` returns a Word document with six sections:

1. **Scope delivered:** each story, with whether an end-to-end test covers it.
2. **Test and quality evidence:** the result of every gate.
3. **Security:** the findings summary.
4. **Approvals:** who decided, when, and their comment.
5. **Deviations and open items:** including waits that were confirmed manually but not proven by a check.
6. **Signature block.**

## 6. Per-client templates

An Org Profile can say `extends: <parent>`. The child's values win in a deep merge. `playbooks.overlay` points to a folder whose playbooks replace the defaults with the same id. See `packs/org-profiles/client-example.yaml`.

## 7. Languages and right-to-left

The portal has an English/العربية toggle. Choosing Arabic sets `dir="rtl"` on the document, and the styles use logical properties so the layout mirrors.

For generated products, Org Profile `standards.locales` adds language rules to every prompt:

- no hard-coded strings
- `dir="rtl"` and logical CSS properties for right-to-left languages
- isolated left-to-right runs inside right-to-left text
- formatting with Intl / ICU
- end-to-end tests in every locale
