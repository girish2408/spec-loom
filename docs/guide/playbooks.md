# Playbook authoring

A playbook tells the agent how to do one kind of task the way your company wants it done. Playbooks are Markdown
files with a YAML header in `packs/playbooks/`. Templates live in `packs/templates/`, roles in `packs/roles/`.

```markdown
---
id: T11                       # unique; tasks refer to it
title: Infrastructure as code + CI
role: devops-engineer         # a file in packs/roles/
reads: [docs/spec/infra-plan.md, docs/spec/architecture.md]
templates:                    # output path: template file
  .github/workflows/security.yml: ci-security.yml
required_sections:            # headings your own check loop enforces
  docs/spec/architecture.md: ["## Context", "## Decisions"]
done_when:                    # the task's definition of done
  - Every resource has the required tags.
exit_verification:            # commands that must pass before the task may finish (evidence)
  - docker compose config -q
---

## Purpose
Why this task exists and who reads its output.

## Steps
1. …

## Common mistakes
- …
```

Rules that keep playbooks good
1. **Write for a new engineer.** Concrete steps, real file paths, one example of good output.
2. **`done_when` is checkable.** "Every endpoint has a test", not "high quality".
3. **`exit_verification` proves it.** Commands run in the sandbox after the agent finishes; a failure sends the task
   back. Every playbook has at least one (CI enforces it).
4. **Placeholders** use `{{name}}` (`{{environment}}`, `{{product}}`); unfilled ones are a test failure.
5. **No company names or secrets** in default packs.

Your own playbooks without forking: put them in a folder inside `packs/` and set `playbooks.overlay` in your Org
Profile. A file with the same `id` replaces the default; new ids add playbooks. The **Learn** page shows the merged
library. Lessons that keep recurring are proposed as new playbook rules on the **Framework health** page.
