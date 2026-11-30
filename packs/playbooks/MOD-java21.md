---
id: MOD-java21
title: "Modernise: Java 8/11 → Java 21 (LTS)"
role: backend-engineer
reads: ["docs/spec/changes/{{change_id}}-impact.md", tests/characterization/]
done_when:
  - The build targets Java 21 (maven.compiler.release / Gradle toolchain 21) and every module compiles without warnings treated as errors being switched off.
  - Spring Boot 2.x is upgraded to 3.x where present, with javax.* moved to jakarta.*.
  - Removed or encapsulated JDK APIs (sun.*, javax.xml.bind, Nashorn, SecurityManager) are replaced, not suppressed with --add-opens.
  - All characterization tests and the existing test suite pass unchanged; no test is deleted or skipped.
  - Dependencies are on versions that support Java 21, with no known high or critical vulnerabilities.
exit_verification:
  - "test -f pom.xml -o -f build.gradle -o -f build.gradle.kts"
  - "! grep -rn --include=*.java -E 'import (javax\\.xml\\.bind|sun\\.misc)' ."
---

## Purpose
Move the application to the current Java LTS without changing what it does. The characterization tests written
first are the proof: they must pass before and after.

## Steps
1. Upgrade the build first: Maven `maven.compiler.release=21` (Gradle `java.toolchain.languageVersion = 21`),
   build plugins to versions that support 21.
2. Apply the OpenRewrite recipes rather than hand-editing: `org.openrewrite.java.migrate.UpgradeToJava21`, and for
   Spring Boot `org.openrewrite.java.spring.boot3.UpgradeSpringBoot_3_x` (includes javax → jakarta).
3. Replace removed APIs: JAXB → `jakarta.xml.bind` dependency; Nashorn → GraalJS or remove; `finalize()` →
   Cleaner/try-with-resources; SecurityManager uses → remove.
4. Upgrade libraries that break on 21 (Lombok, Mockito, ByteBuddy, ASM-based tools) to supporting versions.
5. Run the characterization tests and the full suite after each step; commit nothing that turns a test off.
6. Optional only when tests are green: adopt records, pattern matching for switch, virtual threads for blocking IO
   — each as its own small commit.

## Common mistakes
- `--add-opens` flags to silence encapsulation errors instead of fixing the call.
- Upgrading Spring Boot and Java in one big step with no tests run in between.
