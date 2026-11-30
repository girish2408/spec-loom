---
id: T17
title: Deploy to an environment
role: devops-engineer
reads: [docs/spec/infra-plan.md, infra/, docker-compose.yml, "deploy/<earlier environment>/outputs.json"]
done_when:
  - "The application is running in environment {{environment}} on the target, built from the current commit."
  - "deploy/{{environment}}/outputs.json has web_url and/or api_url (public URLs), resources and release."
  - The resources listed in outputs.json exist in the cloud (the infra-verify gate checks this).
  - The URLs answer within the time the live-health gate allows; `/health` returns 200.
  - README.md says how to redeploy, roll back and destroy this environment.
  - Every image shipped was scanned with Trivy (no unfixed high or critical) and has an SBOM in deploy/{{environment}}/.
exit_verification:
  - "test -s deploy/{{environment}}/outputs.json"
---

## Purpose
Code that is not running is not delivered. After you finish, three gates check your work against reality: the
resources exist, the URLs respond, and (in the first environment) the live API matches the contract.

## Read first
- The context above: the cloud, region, environment, deploy commands and state backend for this run.
- infra-plan.md and the infra code from T11.

## Steps
1. Build the images and tag them with the release (git tag or commit). Scan each image before it ships:
   `trivy image --severity HIGH,CRITICAL --ignore-unfixed --exit-code 1 <image>` and fix what it finds (base image
   update, package upgrade). Save `syft <image> -o cyclonedx-json` as deploy/{{environment}}/sbom-<service>.cdx.json.
2. Run the infra code for this environment only (`tofu init` with the remote state, then plan and apply), unless the
   infra team provisioned the resources from a request file — then deploy the application only.
3. Run database migrations as a separate, repeatable step before switching traffic.
4. Deploy the application, wait for health checks, then write outputs.json.
5. Update README.md with live URLs and the redeploy, rollback and destroy commands.

## If something fails
Read the error, fix the cause inside your owned paths, and try again. Never disable a policy, open a firewall to the
whole internet, or hard-code a secret to make a deploy pass.

## Common mistakes
- Deploying `latest` instead of the release tag: rollback then has nothing to go back to.
- Writing outputs.json before the app is actually healthy.
