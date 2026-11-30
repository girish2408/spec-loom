---
id: MOD-dotnet8
title: "Modernise: .NET Framework → .NET 8 (LTS)"
role: backend-engineer
reads: ["docs/spec/changes/{{change_id}}-impact.md", tests/characterization/]
done_when:
  - Every project uses SDK-style csproj targeting net8.0 (or netstandard2.0 for libraries still shared with Framework during the move).
  - ASP.NET (System.Web) is replaced by ASP.NET Core; web.config settings moved to appsettings.json + environment variables (no secrets in files).
  - WCF services are replaced by ASP.NET Core Web API or gRPC (or CoreWCF where clients cannot change), as the impact analysis decided.
  - Entity Framework 6 is moved to EF Core with the same schema (no destructive migration).
  - All characterization tests and the existing test suite pass; no test deleted or skipped.
exit_verification:
  - "! grep -rln --include=*.csproj -E '<TargetFrameworkVersion>v4' ."
  - "! grep -rn --include=*.cs 'using System.Web;' ."
---

## Purpose
Move off .NET Framework to supported .NET without changing behaviour, so the app can run in containers on Linux.

## Steps
1. Run the .NET Upgrade Assistant analysis (`upgrade-assistant analyze`) and record the findings in the impact file.
2. Convert projects to SDK-style, libraries first (bottom of the dependency graph), then the host.
3. Host: new ASP.NET Core project; move controllers (System.Web.Http/Mvc → Microsoft.AspNetCore.Mvc), filters →
   middleware, Global.asax → Program.cs, web.config → appsettings + options pattern.
4. Data: EF6 → EF Core; generate the model from the existing database; verify queries with the characterization tests.
5. Replace Windows-only APIs (registry, System.Drawing on Linux, WMI) or isolate them behind an interface.
6. Containerise with the official `mcr.microsoft.com/dotnet/aspnet:8.0` base image, non-root.

## Common mistakes
- Rewriting business logic during the port; port first, improve in later CRs.
- Keeping secrets from web.config in appsettings.json — they belong in the vault.
