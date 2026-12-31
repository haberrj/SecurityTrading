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

## Security verification and release gate (tickets #16 / #17)

The repository's implementation is not an ASVS certification or a substitute for
an independent review. The detailed threat register and evidence checklist are
in [docs/threat-model.md](docs/threat-model.md).

Security checks run in a separate `Securities security` workflow so an
unrelated browser/test failure cannot suppress source, dependency, secret or
image scans. The image job generates an SPDX SBOM and fails on high/critical
vulnerabilities, including those without a vendor fix. The functional workflow
continues to exercise the API, isolation, recovery, load, browser and container
smoke tests. Enable both workflows as required checks before merging or
promoting a release. GitHub scheduled workflows and Dependabot configuration
must be present on the default branch to run automatically; until then trigger
the security workflow on the refactoring branch by pushing to it.

Review alerts weekly and whenever notified. Use a private vulnerability report
or restricted incident tracker containing affected commit/image digest,
severity, owner, due date, impact, mitigation, fixed version and test evidence.
Never store customer data, credentials or exploitable details in public issues.
For a false positive, record the exact scanner finding and rationale; never
disable an entire scanner or silently ignore unfixed findings. A critical or
high unresolved finding blocks public release. Rotate exposed credentials
immediately, revoke affected sessions and audit downstream exposure. Verify
patches against the lock and rebuilt image; keep the SBOM tied to the release
digest. Dependabot proposes updates; review the regenerated complete runtime
lock, tests and scans before merging. Do not deploy legacy scripts or legacy
dependencies.

**Outstanding:** independent architecture/implementation review, authorized
penetration test on an isolated staging deployment, remediation and retesting,
verification of production TLS, egress filtering and least-privilege
permissions, and successful hosted CI/container scans. Do not set
`SECURITY_REVIEW` or `PENTEST_REVIEW` to placeholders or self-attest. Use
actual review references only after findings are addressed.
