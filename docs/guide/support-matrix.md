# Supported stacks

Generated from `packs/stacks/` by `scripts/gen_support_matrix.py` — do not edit by hand.

- **Certified**: a golden project for the stack passes the conformance gate in CI every week; scores are published by the *Conformance* workflow.
- **Community**: the stack pack declares the full toolchain and validates, but has no golden project.
- **Experimental**: drafts (for example from `specloom stack draft`) or packs still missing parts.

| Stack | Tier | Supported | Kind | Layers |
|---|---|---|---|---|
| `standard` Standard (recommended) | certified | ❌ standard: certified needs a golden project at benchmarks/golden-projects/standard/golden.yaml | fullstack | backend: FastAPI; web: Next.js; mobile: React Native + Expo |
| `enterprise-dotnet` Enterprise .NET + Angular | community | ✅ | fullstack | backend: ASP.NET Core 10 Web API; web: Angular 21; mobile: SwiftUI (iOS) + Jetpack Compose (Android, see android layer); android: Jetpack Compose |
| `java-spring` Java 21 + Spring Boot | community | ✅ | fullstack | backend: Spring Boot 4.1; web: React (Vite); mobile: React Native + Expo |
| `node-nestjs` Node.js + NestJS | community | ✅ | fullstack | backend: NestJS 11; web: Next.js; mobile: React Native + Expo |
