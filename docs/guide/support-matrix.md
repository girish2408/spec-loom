# Supported stacks

Generated from `packs/stacks/` by `scripts/gen_support_matrix.py` — do not edit by hand.

- **Certified**: a golden project for the stack passes the conformance gate in CI every week; scores are published by the *Conformance* workflow.
- **Community**: the stack pack declares the full toolchain and validates, but has no golden project.
- **Experimental**: drafts (for example from `specloom stack draft`) or packs still missing parts.

| Stack | Tier | Supported | Kind | Layers |
|---|---|---|---|---|
| `standard` Standard (recommended) | certified | ❌ standard: certified needs a golden project at benchmarks/golden-projects/standard/golden.yaml | fullstack | backend: FastAPI; web: Next.js; mobile: React Native + Expo |
| `ai-rag` AI / RAG application | community | ✅ | ai | backend: FastAPI + pgvector + provider-neutral LLM client (structured outputs); web: Next.js (chat UI, streaming) |
| `android-compose` Native Android (Jetpack Compose) + FastAPI | community | ✅ | mobile | mobile: Jetpack Compose (min SDK 26); backend: FastAPI |
| `angular-spring` Angular (standalone) + Spring Boot | community | ✅ | web | web: Angular 21 (standalone, signals); backend: Spring Boot 4.1 |
| `data-pipeline` Data / ETL pipelines (dbt + Dagster) | community | ✅ | data | backend: Dagster assets (or Airflow DAGs) + dbt Core; sql: dbt models |
| `dotnet-maui` .NET MAUI + ASP.NET Core | community | ✅ | mobile | mobile: .NET MAUI 10 (MVVM Community Toolkit); backend: ASP.NET Core 10 Web API |
| `dotnet-razor` ASP.NET Core Razor Pages (server-rendered) | community | ✅ | web | backend: ASP.NET Core 10 Razor Pages + htmx |
| `enterprise-dotnet` Enterprise .NET + Angular | community | ✅ | fullstack | backend: ASP.NET Core 10 Web API; web: Angular 21; mobile: SwiftUI (iOS) + Jetpack Compose (Android, see android layer); android: Jetpack Compose |
| `event-driven` Event-driven services (Kafka or Azure Service Bus) | community | ✅ | event-driven | backend: Spring Boot 4.1 + Spring Cloud Stream |
| `flutter` Flutter + FastAPI | community | ✅ | mobile | mobile: Flutter (Riverpod, go_router); backend: FastAPI |
| `go-chi` Go (chi) + React | community | ✅ | backend | backend: Go chi router (gin acceptable); web: React 19 + Vite (SPA) |
| `ios-swiftui` Native iOS (SwiftUI) + FastAPI | community | ✅ | mobile | mobile: SwiftUI (iOS 17+); backend: FastAPI |
| `java-spring` Java 21 + Spring Boot | community | ✅ | fullstack | backend: Spring Boot 4.1; web: React (Vite); mobile: React Native + Expo |
| `java-thymeleaf` Spring Boot + Thymeleaf (server-rendered) | community | ✅ | web | backend: Spring Boot 4.1 MVC + Thymeleaf + htmx |
| `kotlin-spring` Kotlin Spring Boot (or Ktor) + React | community | ✅ | backend | backend: Spring Boot 4.1 with Kotlin (Ktor 3 for small services); web: React 19 + Vite (SPA) |
| `node-nestjs` Node.js + NestJS | community | ✅ | fullstack | backend: NestJS 11; web: Next.js; mobile: React Native + Expo |
| `php-laravel` PHP Laravel + Vue (Inertia) | community | ✅ | backend | backend: Laravel 12; web: Vue 3 + Inertia (Vite) |
| `python-django` Python Django + DRF + React | community | ✅ | backend | backend: Django 5.2 LTS + Django REST Framework; web: React 19 + Vite (SPA) |
| `react-spa` React (Vite) SPA + FastAPI | community | ✅ | web | web: React 19 + Vite (SPA); backend: FastAPI |
| `ruby-rails` Ruby on Rails (Hotwire) | community | ✅ | backend | backend: Rails 8.1 + Hotwire |
| `rust-axum` Rust (Axum) + React | community | ✅ | backend | backend: Axum + Tokio + SQLx; web: React 19 + Vite (SPA) |
| `serverless` Serverless functions (Lambda, Azure Functions, Cloud Run functions) | community | ✅ | serverless | backend: Function handlers (AWS Lambda / Azure Functions v4 / Cloud Run functions) with Middy or the platform SDK |
| `vue-nuxt` Vue / Nuxt | community | ✅ | web | web: Nuxt 4 (Vue 3, Nitro server routes) |
