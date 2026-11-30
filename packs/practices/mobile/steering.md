**Platform design.** Follow Apple's Human Interface Guidelines on iOS and Material 3 on Android; name both in
`docs/spec/ux.md`. Respect platform navigation (tab bar / navigation bar on iOS, navigation bar or rail on Android),
safe areas, system back behaviour and haptics. Support Dynamic Type / font scale up to the largest accessibility
sizes; every control has an accessibility label; test with VoiceOver and TalkBack; touch targets ≥ 44 pt (iOS) / 48 dp.

**Security (OWASP MASVS 2.1).** Tokens and keys only in Keychain / Android Keystore (EncryptedSharedPreferences,
flutter_secure_storage, expo-secure-store). Nothing secret in the bundle — the app is public. TLS only (ATS on, no
cleartext). Pin the product's own API certificate (with a backup pin and rotation plan) or record why not in the
threat model. Apps handling money or sensitive data add root/jailbreak and integrity checks (Play Integrity, App
Attest). Biometric unlock guards access to a Keychain item, not a boolean. Run MobSF in CI.

**Offline and background.** For the `offline` option: local database as the source of truth for the UI, a sync queue,
a stated conflict rule (last-write-wins per field, server-wins, or CRDT), retries with backoff. Background work
through the OS schedulers (BGTaskScheduler, WorkManager). Push: ask for permission in context, handle denial.
Deep and universal links with verified domains (apple-app-site-association, assetlinks.json).

**Release.** Fastlane (or EAS for Expo) builds, signs (match or CI secrets — never commit .p12/.jks) and uploads.
Every release goes to TestFlight / Play internal testing, then a staged rollout (1% → 10% → 50% → 100%) with a halt
rule on crash rate. Write the over-the-air update policy: OTA only for JavaScript/asset fixes that keep the store
review's described behaviour; native changes always go through the stores.

**Quality.** Crashlytics or Sentry with release health; budgets in `nfr.md` for cold start (e.g. ≤ 2 s on a mid-range
device) and download size. Maestro flows per user story; a device/OS matrix in `test-plan.md` (oldest supported and
latest iOS/Android, small and large screens), with an optional device-farm run.
