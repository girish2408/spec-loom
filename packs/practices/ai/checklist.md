# AI / RAG review checklist

- [ ] Eval suite with thresholds in CI, including prompt-injection cases.
- [ ] Outputs schema-validated; no execution of model output.
- [ ] Retrieval filtered by the caller's permissions before ranking; sources cited.
- [ ] Model versions pinned; model, prompt version and cost traced.
- [ ] PII redacted before prompts leave; provider terms recorded.
- [ ] Human approval or safe fallback for high-impact actions.
