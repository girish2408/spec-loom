# Mobile review checklist

- [ ] HIG / Material 3 patterns; Dynamic Type and largest font sizes; VoiceOver and TalkBack walk-through.
- [ ] Secure storage for tokens; no secrets in the bundle; ATS / no cleartext; pinning or a recorded exception.
- [ ] MASVS level chosen; integrity / root checks where required; MobSF findings triaged.
- [ ] Offline: conflict rule written and tested; background tasks via OS schedulers; push permission in context.
- [ ] Fastlane/EAS pipeline; signing from CI secrets; TestFlight / internal track; staged rollout with halt rule; OTA policy.
- [ ] Crash and performance monitoring; cold-start and app-size budgets met; device matrix run.
