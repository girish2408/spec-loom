---
id: CR-reproduce
title: "Change · bug: reproduce with a failing test"
role: qa-lead
reads: [docs/spec/prd.md, docs/spec/contracts/, "the bug report in the prompt"]
done_when:
  - A regression test in tests/regression/ fails on the current code for exactly the reported reason.
  - The test name and a comment quote the bug report and the story (US-..) it breaks.
  - The test is deterministic — it fails every time, not sometimes.
exit_verification:
  - "test -n \"$(ls tests/regression 2>/dev/null)\""
---

## Purpose
A bug fix without a failing test first is a guess. Your test is the definition of "fixed": the fix lane must make it
pass, and it stays in the suite forever so the bug cannot come back.

## Steps
1. Read the bug report. Find the story and contract operation it concerns.
2. Write the smallest test that shows the wrong behaviour, at the lowest level that can show it (unit before
   end-to-end).
3. Run it and confirm it fails for the right reason (not a typo or missing fixture).
4. In the test comment, write expected vs actual behaviour.

## Common mistakes
- A test that fails because of setup problems, which "passes" after any change.
- Fixing the bug yourself. This task only proves it exists.
