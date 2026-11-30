**Threats (OWASP Top 10 for LLM Applications 2025).** Treat every retrieved document, tool result and user message as
untrusted data: it can carry prompt injection. Keep instructions in the system prompt, wrap data in clear delimiters,
give the model the fewest tools and permissions it needs, and require human approval (or a safe fallback) for actions
that move money, change permissions or send messages. Validate every model output against a schema (structured
output / tool calls + pydantic or zod) before using it; never `eval` or execute it.

**RAG.** Chunk by document structure, store source ids and access-control fields with every chunk, and filter by the
caller's tenant/user permissions *before* ranking. Cite sources in answers. Re-index on document change; delete
embeddings when the document is deleted.

**Evaluation.** An `evals/` suite of golden questions (answer quality, groundedness, refusal, injection cases) runs in
CI with thresholds; a model or prompt change must not lower the scores. Pin exact model versions; record the model,
prompt version, latency and token cost per request in traces (OpenTelemetry `gen_ai.*` attributes).

**Data.** Redact personal data before it leaves the trust boundary (`pii` option); state the provider's retention and
training terms in the threat model; keys come only from the secret store.
