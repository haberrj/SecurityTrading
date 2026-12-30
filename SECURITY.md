# Security and disclosure

Use GitHub private vulnerability reporting if enabled or contact the maintainer privately. Include affected versions and a minimal reproduction using synthetic accounts. Do not share production secrets, customer data or unredacted logs in public issues. Test only deployments for which you have authorization.

## Controls and trust boundaries

| Boundary | Risk | Controls and required checks |
|---|---|---|
| Browser to API | Session theft, forged requests, script injection | Cookie-only random sessions with hashed server handles, HttpOnly, SameSite Strict, Secure outside local development, exact configured origin, non-simple write header, strict CSP, escaped output and bounded bodies. Keep TLS and proxy limits in place. |
| Accounts to storage | Cross-user reads, credential reuse, untrusted uploads | Owner-filtered records, opaque identifiers, authenticated encryption, Argon2id defaults, separate lookup key, least-privilege DB role and per-environment storage. Avatars use initials or an allowlist with no uploads or remote URLs. |
| Provider to worker | Untrusted markup, redirected requests, unreliable time stamps | Fixed HTTPS hosts or operator-defined HTTPS endpoints. No user-defined URLs, no redirects, bounded responses, safe XML parsing, source timestamps, validation and retry limits. Enforce egress restrictions at the network layer. |
| Model to dashboard | Prompt injection, unsupported statements and privacy leakage | Read-only context, scoped typed inputs, no model tools, no account fields, schema and evidence-ID validation, abstention, text-only rendering, account-specific cache and separate experimental outputs. Human source checks remain essential. |
| Billing to application | Spoofed callbacks, duplicate credit and abuse | Hosted collection, official signature verification, environment separation, event IDs, subscription owner and price checks, server-side entitlements and checkout throttling. Inspect failed payment and duplicate subscription audits. |
| Operators and supply chain | Privilege escalation, leaked backups, compromised dependencies | Console-only admin grant, audited admin actions, encrypted backups, restore drill, digest-pinned releases, restricted runners, minimum workflow permissions and generated SBOM. |

Review controls against [OWASP ASVS](https://owasp.org/www-project-application-security-verification-standard/) and the [API security risks](https://owasp.org/API-Security/). Prioritize exposed and actively exploited flaws. Triage critical incidents immediately and mitigate within 24 hours, high severity within 7 days, medium within 30 days and low within 90 days. Record ownership, any temporary mitigation, evidence and retest. Run the quality workflow on changes and weekly. Review monthly dependency refreshes, pinned action commits and container digests. Upgrade by regenerating the lock in a clean Python 3.12 environment, then rerun the gates.

Before a public release, arrange an independent architecture and implementation review and a separately authorized penetration test. Record scope, remediation and retest references. Automated checks provide only part of that evidence.
