# Practice packs

Each folder is one enforced practice area. `pack.yaml` lists the standards (and versions) it follows, where it
applies (`applies_to`: tasks, layers, languages, deploy targets, options) and its rules. Every rule has a `check`
(`exists`, `contains`, `absent`, `command`, or `gate` — passes when another SpecLoom gate passed); a rule without one
is rejected when the pack loads. `steering.md` is what the agents follow; `checklist.md` is what human reviewers use.

The `g.practices` gate runs the checks before release. A failing `required` rule sends the work back to the build
tasks; `recommended` rules only lower the score. Organisations can exclude a rule in their Org Profile
(`practices.exclude: {RULE-ID: "reason"}`); the exclusion and its reason appear in the report and the sign-off pack.
