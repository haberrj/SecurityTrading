# Reuse and compatibility decisions

Run one application per product and environment. Maintain independent databases, signing boundaries, key stores, queue state and deployment projects. No central account lookup or shared user database is introduced. Use the audited aggregate endpoint for future operational integration.

| Component | Reuse decision |
|---|---|
| `research.platformkit` 1.0.0 | Dependency-free secret-file reads, environment checks, deterministic percentage cohorts and retry policy. Keep versioned source in this repository until another product needs it. |
| Auth and notifications | Reuse the storage interface and transaction patterns. Keep account keys, recovery sender, consent and templates per deployment. |
| Billing | Reuse hosted checkout and signature-verification patterns. Configure independent products, prices, webhook signing keys and live-mode approval. |
| Privacy and theme | Reuse first-party consent and semantic theme tokens. Keep obligations, legal copy, consent versions and disclosure text product-specific. |
| AI and data | Reuse typed responses and bounded calls. Prompts, authorized evidence and evaluation horizons stay with the domain. |
| Scheduling and monitoring | Reuse leases, status, redacted request IDs and aggregate reporting. Never share raw operations data with another product. |
| Release and recovery | The shell entry points accept environment-scoped images, secret directories, ports and offsite snapshot settings. Adapt service names and smoke assertions when reusing the pattern. |

Version 1 of the JSON API keeps report IDs and the existing status and report paths. Add optional fields compatibly and introduce a new major path before removing fields, changing units or changing authentication. Contract tests exercise both route generations and the OpenAPI version. The browser sends rates as fractions at the HTTP boundary and presents percentages in forms. Keep currency codes with each observation. Tool labels and form builders live in `web/panels.js` and `web/tools.js`. Use locale-aware formatting and translated strings for additional locales. The full interface is English, with bilingual risk information.

## Mobile and installation

Responsive web navigation, keyboard dialogs, the guided tour, local light/dark/system preference and touch-friendly forms are delivered from the same origin. The automated checks exercise desktop and phone layouts. An installable PWA was evaluated and deferred. Caching private notes on a shared device or showing cached prices without current freshness checks would need explicit offline state, purge-on-sign-out, a service-worker update policy and device-level privacy review. HTTP responses currently use no-store. There is no offline trade flow or native client.
