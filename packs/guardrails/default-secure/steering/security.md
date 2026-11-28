# Security steering (Default Secure Pack)

- Never hard-code secrets, tokens or passwords. Read them from environment variables; ship a `.env.example` with
  placeholder values only.
- Validate every input at the API boundary (schema validation). Reject unknown fields.
- Use parameterised queries or the ORM only. No string-built SQL.
- Hash passwords with Argon2id or bcrypt. Never log passwords, tokens or personal data.
- Enforce authentication on every non-public endpoint; deny by default.
- Set secure headers (CSP, HSTS, X-Content-Type-Options) on web responses.
- Pin dependency versions; no package with a known critical vulnerability.
- Databases are never exposed publicly; access only from the application network.
