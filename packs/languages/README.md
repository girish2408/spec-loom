# Language packs

One file per language: the tools every generated product in that language must use, the commands the gates run,
the project layout and naming conventions, and the idioms the agents follow. Stack packs refer to a language
(`toolchain.<layer>.language`) and inherit everything here; a stack may override any field.

Required fields (checked by `specloom.stackspec.validate_language`): `formatter`, `linter`, `type_checker`, `unit`,
`coverage`, `sast`, `dependency_audit`, `layout`, `naming`, `commands`, `runtime`.
`runtime.eol` names the product on endoflife.date used by the end-of-life gate (`packs/standards.yaml` → `runtimes`).
