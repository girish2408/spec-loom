---
id: feature_merge
title: Approve the feature merge
applies_to: [a.merge]
read: ["docs/spec/changes/"]
checklist:
  - Does the spec delta (ADDED / MODIFIED / REMOVED) match what was requested?
  - Is the impact analysis complete, and did the named regression tests pass?
  - Are contract changes backwards compatible, or are clients informed?
---
Merging puts the change on main and releases it through the same environments as a new product.
