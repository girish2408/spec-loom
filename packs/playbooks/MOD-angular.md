---
id: MOD-angular
title: "Modernise: AngularJS (1.x) → Angular (current LTS)"
role: web-engineer
reads: ["docs/spec/changes/{{change_id}}-impact.md", docs/spec/ux.md, tests/characterization/]
done_when:
  - The app runs as a hybrid (ngUpgrade) during the migration, so every screen keeps working at every commit.
  - Each migrated screen is an Angular standalone component with TypeScript strict, replacing its AngularJS controller and template.
  - Shared services are Angular injectables; AngularJS $http calls are replaced by HttpClient with typed responses.
  - Every end-to-end and characterization test passes; screens look and behave the same (same routes, same labels).
  - When the last AngularJS piece is gone, angular.js and ngUpgrade are removed from the bundle.
exit_verification:
  - "test -f angular.json -o -f apps/web/angular.json"
  - "test -n \"$(grep -rl 'standalone: true\\|@Component' --include=*.ts . 2>/dev/null | head -1)\""
---

## Purpose
Replace an end-of-life AngularJS front end screen by screen, without a big-bang rewrite and without users noticing.

## Steps
1. Add Angular next to AngularJS with `@angular/upgrade/static` (UpgradeModule); bootstrap both.
2. Migrate leaf pieces first: services → injectables (downgradeInjectable for the AngularJS side), then
   components from the leaves of the screen tree upwards (downgradeComponent while parents are still AngularJS).
3. Move routing last: Angular Router owns routes once every screen is migrated; keep URLs identical.
4. Replace $scope events with inputs/outputs or a service with signals; replace filters with pipes.
5. After each screen: run the end-to-end and characterization tests. Visual differences are bugs.
6. Remove angular.js, ngUpgrade and leftover templates when nothing uses them.

## Common mistakes
- Rewriting the whole UI at once and losing behaviour nobody documented.
- Changing URLs or labels "while we are at it" — that is a feature change and needs its own CR.
