# DS-<nn>: <decision in one line>

Status: proposed | accepted | superseded by DS-<nn>   ·   Decided by: <role>   ·   Date: <yyyy-mm-dd>

## Question
<What exactly must be decided, and by when. One paragraph.>

## Criteria (weights add up to 100)
| Criterion | Weight | Why it matters here |
|-----------|--------|---------------------|
| <e.g. meets NFR-03 p95 < 300 ms> | 30 | <link to nfr.md> |

## Options scored (1–5)
| Option | <criterion 1> | <criterion 2> | … | Weighted score |
|--------|---------------|---------------|---|----------------|
| A: <option> | | | | |
| B: <option> | | | | |

## Decision
<The chosen option and the one sentence that decided it.>

## Shortcuts rejected
| Shortcut | Why it was tempting | Why we rejected it |
|----------|--------------------|--------------------|
| <e.g. store sessions in memory> | <simpler, no Redis> | <breaks with 2 replicas; NFR-05 needs 2> |

## Grounding (official documentation only)
- <vendor doc title> — <URL> — <the fact relied on>

## Consequences
<What becomes easier, what becomes harder, what we must watch.>
