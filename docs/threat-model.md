# SecurityTrading threat model and verification register

Scope: refactoring branch web dashboard, FastAPI API, market archive,
encrypted account database, provider/AI workers, Stripe callbacks, SMTP,
CI and container deployment. Android and legacy experimental scripts are not
in this release scope. Method: map assets, trust boundaries, attacker goals and
controls to OWASP ASVS and OWASP API Security Top 10 categories; validate with
synthetic data and explicit negative tests. This is a risk-based engineering
review, not an independent assessment.

## Assets and boundaries

Public reverse proxy → browser/API → account vault (sessions, email, password
hashes, MFA, portfolio and support) and market archive (public research).
Workers read operator-selected HTTPS providers and write research snapshots;
AI gets only selected public research evidence and user question, never vault
contents or tools. Hosted billing supplies signed events; SMTP sends account
and notification messages. Operators manage keys, backups and releases;
CI builds the same non-root image promoted to deployment.

| Threat / ASVS area / API risk | Impact | Implemented controls / evidence | Residual risk / release evidence |
|---|---|---|---|
| Broken object/function authorization (V4; API1/5) | Private account data, unauthorized global refresh/admin | Owner-bound vault reads/deletes, admin checks, scoped workspaces, signed billing and session checks; platform isolation tests | Independent account/admin role matrix; staging cross-account testing |
| Authentication abuse (V2/3; API2) | Credential stuffing, session theft | Argon2id, expiring hashed handles, MFA/recovery, Secure and HttpOnly cookies, rate limits by client and opaque email hash; failed-login regression | Verify proxy client identity, distributed brute force resistance, account recovery and operator MFA |
| Cross-origin writes and injection (V5/14) | State changes and browser code execution | Non-simple request header, configured origin including scheme/port, reject cross-site fetch, no CORS, CSP, output escaping, validated external links, CSV formula neutralization, parameterized DB queries | Browser security tests and manual stored/reflected/DOM injection review |
| Resource consumption (API4/6) | Denial of service, provider cost | Actual streamed request body limit, malformed framing rejection, provider budgets/timeouts, bounded provider responses, per-user collection caps | Configure proxy concurrent/slow request and connection limits; load test on actual VPS |
| SSRF/unsafe upstream (V12/13; API7/10) | Private services, cloud metadata, credentials | Fixed SEC/market hosts; public HTTPS endpoint DNS checks, no redirects/proxy env for configurable adapters, safe XML parsing, bounded downloads; DNS and framing regressions | DNS check is not connection pinning; enforce network egress at connection time (including IPv6) and test DNS rebinding in staging |
| Sensitive information and AI injection (V8; API3/10) | Private records, fabricated or malicious advice | Authenticated encrypted storage, scoped read-only AI inputs, no model tools, structured output validation, source ID checks, text rendering, owner-scoped cache and session recheck; platform tests | Evaluate adversarial licensed inputs and model outputs; never add arbitrary tools or vault fields; independent data leakage testing |
| Credential/config supply chain (V6/9/14; API8/9) | Compromised application or backups | Mounted keys, rotation support, PostgreSQL verified TLS, release prerequisites, read-only non-root container, dropped capabilities, pinned CI actions, audit/secret/image/SBOM jobs | Verify DB role, mounted key permissions, encrypted backup/restore, image digest and CI checks in target environment |
| Unrestricted file handling | Malware, traversal, exposure | No file-upload endpoints; avatar allowlist; static directory only; exports generated in browser | Reassess upon adding uploads or file import, including size, type, path and malware checks |

## Shared market data and private calculations

The API has no broker connection or provider token. Its market role reads research and may insert only the request columns of a pending calculation. Only the calculation worker fills results. The web service retains outbound access for approved account, payment and optional AI services. Enforce an egress allowlist at deployment and keep provider credentials outside the web secrets mount.

PostgreSQL jobs use leases and a per-attempt token. Publication checks the lease and latest complete batch transactionally. Beat sends fixed JSON wakeups. Redis credentials grant significant scheduling capabilities. Keep Redis on an isolated network with dedicated ACLs and verified TLS outside development. Reject arbitrary producers. A compromised worker or broker still requires incident response and key rotation.

Shared numeric cache keys include model version, full report identity and normalized assumptions. Account and development guest handles are random, owner-bound and stored separately. Numeric outputs can be reproduced by anyone authorized for that report. A cache hit can reveal that a parameter combination was computed recently. Do not put user IDs, portfolios, annotations, private filters or personal entitlements in these results. Partition by entitlement before introducing differentiated data licenses.

Use `tests.test_pipeline` to verify role denials, shared calculations, private cancellation, lease expiry, atomic reads, outage handling and encrypted recovery. The staging review must verify actual egress, broker permissions, access logs, restore roles and network isolation.

## Deployment validation

- Set exact HTTPS `PUBLIC_ORIGIN` for staging/production (no trailing slash).
  TLS is terminated by the trusted reverse proxy; bind app port to loopback,
  don't trust arbitrary forwarded headers, set appropriate proxy host/client
  identity and header/body/read timeout limits. Use HTTPS cookies outside dev.
- Restrict workload egress to authorized providers, DNS, SMTP and database.
  Block loopback, RFC1918, link-local, multicast, reserved and metadata
  addresses for provider HTTP, including IPv6; enforce at the connection
  boundary. Operator-configured provider URLs must use public HTTPS port 443.
- Confirm runtime DB role cannot create schemas/roles or access other
  environments; migrations run separately. Key files and backups should be
  accessible only to their designated runtime/operator. Test rotation and
  restore separately, with synthetic records.
- Run functional and security checks on the exact commit and deployed image.
  Preserve CI runs, SBOM, scanner findings and patch/retest decisions. Verify
  scheduled checks after default-branch integration.
- Independent reviewer and authorized pentester must be distinct from the
  implementation. Written scope: isolated staging, test users and provider
  sandbox credentials, no live trading or third-party targets. Test auth,
  isolation, session/MFA, CSRF, XSS, SSRF, injection, quotas, AI and billing.
  Record results and retest after fixes; do not populate release evidence
  variables until complete.

## Open-ticket audit

| Ticket | Repository evidence | Remaining acceptance requirement |
|---|---|---|
| #16 | Threat model, perimeter controls, account scoping, crypto and regression tests | Independent review and deployment security verification |
| #17 | Separate CI security workflow, dependency update policy, SBOM and SLAs | Hosted image/secret scans, authorized penetration test and retest |
| #3 | Consent, profile, export/delete endpoints and tests | Full processing inventory and qualified privacy/legal review |
| #7 | AI adapter, explicit evidence, cache/quotas and held-out evaluator | Provider/rollout decision and real out-of-sample evaluation |
| #9 | NASDAQ gateway, ticker, marks and fixture tests | Provider choice/display license and end-to-end live ingestion verification |
| #20 | Release gates and legal notice provision | Actual legal review/commercial launch evidence |
| #21 | Versioned API | Android out of scope |
| #29 | Web warning/version acknowledgement and disclosure mechanism | Android, bilingual coverage and qualified regulatory review |
| #37 | International/ETF adapter and fixture support | Licensed actual Canadian/European/ETF coverage and acceptance validation |

None of these open tickets are fully verified against every acceptance
condition at this time. Keep them open rather than equating a configured
release gate or test fixture with completed external review or live coverage.
