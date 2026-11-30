# <Product name> — Product Requirements

## Features
### F01: <feature name>
<What it does, who uses it.> Priority: Must. Serves objective 1.

## User stories
### US-01 (F01) As a <role> I can <outcome>
Acceptance criteria:
- Given <context>, when <action>, then <result>.
- Given <invalid input>, when <action>, then <error shown, nothing saved>.
- Given a <role without permission>, when <action>, then <403 / not visible>.

## Story map
One row per story. SpecLoom builds one task per story and lane from this table, in dependency order.
| Story | Feature | Depends on | Data model |
|-------|---------|------------|------------|
| US-01 | F01 | — | <Object>(<key fields>) |
| US-02 | F01 | US-01 | <Object> |

## Data
| Object | Key fields | Owner |
|--------|-----------|-------|

## Out of scope
- <item>
